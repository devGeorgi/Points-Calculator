from __future__ import annotations

import unittest
from pathlib import Path

from football_simulator.models import EloData
from football_simulator.parsing import load_competition
from football_simulator.simulation import analyze_team


class EuropaLeagueDataTests(unittest.TestCase):
    def test_snapshot_loads_and_analyzes_levski_through_its_next_two_fixtures(self) -> None:
        competition_dir = (
            Path(__file__).resolve().parents[1]
            / "competitions"
            / "uefa_europa_league_2026_27"
        )
        competition = load_competition(
            competition_dir / "league_table.txt",
            competition_dir / "upcoming_matches.txt",
            competition_dir / "qualification_rules.json",
        )

        self.assertEqual(len(competition.teams), 36)
        levski = competition.teams["levski sofia"]
        self.assertEqual((levski.points, levski.goal_difference), (8, 0))
        levski_fixtures = [
            fixture for fixture in competition.fixtures
            if "levski sofia" in (
                fixture.home_team.casefold(),
                fixture.away_team.casefold(),
            )
        ]
        self.assertEqual(
            [(fixture.matchday, fixture.home_team, fixture.away_team) for fixture in levski_fixtures],
            [
                ("7", "Levski Sofia", "AC Milan"),
                ("8", "Sunderland", "Levski Sofia"),
            ],
        )

        ratings = EloData(
            ratings={name: 1500 for name in competition.teams},
            sources={name: "test ratings" for name in competition.teams},
            rating_date="test date",
            source="test source",
        )
        scenarios = analyze_team(
            competition,
            "Levski Sofia",
            ratings,
            samples=50,
        )

        self.assertEqual(len(scenarios), 9)
        self.assertEqual(max(scenario.projected_points for scenario in scenarios), 14)


if __name__ == "__main__":
    unittest.main()
