from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from urllib.error import URLError

from football_simulator.models import (
    EloData,
    EloSettings,
    Fixture,
    Outcome,
    SimulationSettings,
    TeamResult,
)
from football_simulator.predictions import conditional_scorelines, predict_match
from football_simulator.ratings import (
    EloRatingsMissingError,
    load_elo_ratings,
    normalize_team_name,
    parse_clubelo_ranking,
)


class RatingTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temp_dir = tempfile.TemporaryDirectory()
        self.root = Path(self.temp_dir.name)

    def tearDown(self) -> None:
        self.temp_dir.cleanup()

    def test_clubelo_page_rating_data_and_date_are_parsed(self) -> None:
        html = """
        <h1><a href="/2026-12-12/Ranking">Ranking</a></h1>
        <script>
        const eloData = [
          ['<td><a href="/Milan">Milan<span></span></a></td>', '1900', '+1', '1.2'],
          ['<td><a href="/Levski">Levski Sofia<span></span></a></td>', '1650', '-1', '1.0']
        ];
        </script>
        """

        ratings, rating_date = parse_clubelo_ranking(html)

        self.assertEqual(rating_date, "2026-12-12")
        self.assertEqual(ratings["milan"], 1900)
        self.assertEqual(ratings["levski"], 1650)

    def test_alias_mapping_and_fresh_cache_avoid_repeated_download(self) -> None:
        aliases_path = self.root / "aliases.json"
        aliases_path.write_text(json.dumps({
            "AC Milan": "Milan",
            "PFC Levski Sofia": "Levski",
        }), encoding="utf-8")
        settings = EloSettings(
            cache_file="cache.json",
            aliases_file="aliases.json",
            local_file="local.csv",
        )
        online = ({"milan": 1900.0, "levski": 1650.0}, "2026-12-12")

        with patch("football_simulator.ratings._fetch_clubelo", return_value=online) as fetch:
            first = load_elo_ratings(
                ["AC Milan", "PFC Levski Sofia"], settings, self.root
            )
        with patch("football_simulator.ratings._fetch_clubelo") as fetch:
            second = load_elo_ratings(
                ["AC Milan", "PFC Levski Sofia"], settings, self.root
            )

        self.assertEqual(fetch.call_count, 0)
        self.assertEqual(first.ratings, {"ac milan": 1900.0, "pfc levski sofia": 1650.0})
        self.assertEqual(second.ratings, first.ratings)
        self.assertIn("cached", second.source)

    def test_local_csv_is_used_when_online_and_cache_are_unavailable(self) -> None:
        aliases_path = self.root / "aliases.json"
        aliases_path.write_text(json.dumps({"Levski Sofia": "Levski"}), encoding="utf-8")
        local_path = self.root / "elo_ratings.csv"
        local_path.write_text(
            "team,elo,date\nLevski,1650,2026-12-10\n",
            encoding="utf-8",
        )
        settings = EloSettings(
            cache_file="missing-cache.json",
            aliases_file="aliases.json",
            local_file="elo_ratings.csv",
        )

        with patch(
            "football_simulator.ratings._fetch_clubelo",
            side_effect=URLError("offline"),
        ):
            result = load_elo_ratings(
                ["Levski Sofia"], settings, self.root, local_path=local_path
            )

        self.assertEqual(result.ratings["levski sofia"], 1650)
        self.assertEqual(result.rating_date, "2026-12-10")
        self.assertTrue(result.sources["levski sofia"].startswith("local Elo file"))
        self.assertTrue(any("could not be reached" in item for item in result.warnings))

    def test_stale_cache_is_used_when_refresh_fails(self) -> None:
        (self.root / "cache.json").write_text(json.dumps({
            "fetched_at": "2000-01-01T00:00:00+00:00",
            "rating_date": "1999-12-31",
            "ratings": {"Club": 1600},
        }), encoding="utf-8")
        settings = EloSettings(
            cache_file="cache.json",
            aliases_file="missing-aliases.json",
            local_file="missing-ratings.csv",
        )

        with patch(
            "football_simulator.ratings._fetch_clubelo",
            side_effect=URLError("offline"),
        ):
            result = load_elo_ratings(["Club"], settings, self.root)

        self.assertEqual(result.ratings["club"], 1600)
        self.assertIn("stale", result.source)
        self.assertTrue(any("using cached ratings" in item for item in result.warnings))

    def test_unknown_team_requires_alias_local_rating_or_explicit_fallback(self) -> None:
        settings = EloSettings(
            cache_file="cache.json",
            aliases_file="missing-aliases.json",
            local_file="missing-ratings.csv",
        )
        with patch(
            "football_simulator.ratings._fetch_clubelo",
            return_value=({"knownclub": 1500}, "2026-12-12"),
        ):
            with self.assertRaises(EloRatingsMissingError):
                load_elo_ratings(["Potentially Different Name"], settings, self.root)

            fallback = load_elo_ratings(
                ["Potentially Different Name"],
                EloSettings(
                    cache_file="cache.json",
                    aliases_file="missing-aliases.json",
                    local_file="missing-ratings.csv",
                    fallback_rating=1450,
                ),
                self.root,
            )

        self.assertEqual(fallback.ratings["potentially different name"], 1450)
        self.assertIn("fallback", fallback.sources["potentially different name"])

    def test_normalization_is_accent_insensitive_but_not_fuzzy(self) -> None:
        self.assertEqual(normalize_team_name("Lillestrøm"), normalize_team_name("Lillestrom"))
        self.assertNotEqual(normalize_team_name("Milan"), normalize_team_name("AC Milan"))

    def test_poisson_scorelines_are_normalized_and_elo_changes_result_probabilities(self) -> None:
        fixture = Fixture("1", "Milan", "Levski")
        ratings = EloData(
            ratings={"milan": 1900, "levski": 1650},
            sources={},
            rating_date="test",
            source="test",
        )
        settings = SimulationSettings(max_goals_per_team=8, home_advantage_elo=65)

        prediction = predict_match(fixture, ratings, settings, base_goals=1.35)

        self.assertAlmostEqual(
            sum(probability for _, _, probability in prediction.scoreline_distribution.scorelines),
            1.0,
        )
        self.assertAlmostEqual(sum(prediction.outcome_probabilities.values()), 1.0)
        self.assertGreater(
            prediction.outcome_probabilities[Outcome.HOME_WIN],
            prediction.outcome_probabilities[Outcome.AWAY_WIN],
        )
        self.assertGreater(prediction.expected_home_goals, prediction.expected_away_goals)

    def test_home_advantage_increases_home_win_probability(self) -> None:
        fixture = Fixture("1", "Milan", "Levski")
        ratings = EloData(
            ratings={"milan": 1650, "levski": 1650},
            sources={},
            rating_date="test",
            source="test",
        )
        neutral = predict_match(
            fixture, ratings, SimulationSettings(max_goals_per_team=8, home_advantage_elo=0), 1.35
        )
        home_advantage = predict_match(
            fixture, ratings, SimulationSettings(max_goals_per_team=8, home_advantage_elo=65), 1.35
        )

        self.assertGreater(
            home_advantage.outcome_probabilities[Outcome.HOME_WIN],
            neutral.outcome_probabilities[Outcome.HOME_WIN],
        )

    def test_stronger_team_is_favored_at_home_or_away(self) -> None:
        ratings = EloData(
            ratings={"milan": 1900, "levski": 1650},
            sources={},
            rating_date="test",
            source="test",
        )
        settings = SimulationSettings(max_goals_per_team=8, home_advantage_elo=65)
        milan_home = predict_match(
            Fixture("1", "Milan", "Levski"), ratings, settings, 1.35
        )
        milan_away = predict_match(
            Fixture("2", "Levski", "Milan"), ratings, settings, 1.35
        )

        self.assertGreater(
            milan_home.outcome_probabilities[Outcome.HOME_WIN],
            milan_home.outcome_probabilities[Outcome.AWAY_WIN],
        )
        self.assertGreater(
            milan_away.outcome_probabilities[Outcome.AWAY_WIN],
            milan_away.outcome_probabilities[Outcome.HOME_WIN],
        )

    def test_conditional_scoreline_distribution_obeys_forced_result(self) -> None:
        fixture = Fixture("1", "Milan", "Levski")
        prediction = predict_match(
            fixture,
            EloData(
                ratings={"milan": 1900, "levski": 1650},
                sources={},
                rating_date="test",
                source="test",
            ),
            SimulationSettings(max_goals_per_team=5),
            base_goals=1.3,
        )
        forced_draws = conditional_scorelines(prediction, TeamResult.DRAW, team_is_home=True)

        self.assertAlmostEqual(sum(probability for _, _, probability in forced_draws.scorelines), 1)
        self.assertTrue(all(home == away for home, away, _ in forced_draws.scorelines))


if __name__ == "__main__":
    unittest.main()
