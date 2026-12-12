from __future__ import annotations

import unittest
from pathlib import Path

from football_simulator.models import EloData
from football_simulator.parsing import load_competition
from football_simulator.simulation import analyze_team


class ConferenceLeagueDataTests(unittest.TestCase):
    def test_snapshot_loads_and_analyzes_cska_for_final_matchday(self) -> None:
        competition_dir = (
            Path(__file__).resolve().parents[1]
            / "competitions"
            / "uefa_conference_league_2026_27"
        )
        competition = load_competition(
            competition_dir / "league_table.txt",
            competition_dir / "upcoming_matches.txt",
            competition_dir / "qualification_rules.json",
        )

        self.assertEqual(len(competition.teams), 36)
        cska = competition.teams["cska sofia"]
        self.assertEqual((cska.matches_played, cska.points, cska.goal_difference), (5, 4, -2))
        self.assertEqual(len(competition.fixtures), 18)
        self.assertEqual(
            [
                (fixture.matchday, fixture.home_team, fixture.away_team)
                for fixture in competition.fixtures
                if "cska sofia" in (
                    fixture.home_team.casefold(),
                    fixture.away_team.casefold(),
                )
            ],
            [("6", "CSKA Sofia", "Thun")],
        )

        ratings = EloData(
            ratings={name: 1500 for name in competition.teams},
            sources={name: "test ratings" for name in competition.teams},
            rating_date="test date",
            source="test source",
        )
        scenarios = analyze_team(
            competition,
            "CSKA Sofia",
            ratings,
            samples=50,
        )

        self.assertEqual(len(scenarios), 3)
        self.assertTrue(all(scenario.simulations == 50 for scenario in scenarios))


if __name__ == "__main__":
    unittest.main()
