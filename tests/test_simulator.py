from __future__ import annotations

import json
import tempfile
import unittest
from dataclasses import replace
from pathlib import Path

from football_simulator.impact import apply_scoreline
from football_simulator.models import EloData, Outcome, TeamResult
from football_simulator.parsing import load_competition
from football_simulator.predictions import predict_match
from football_simulator.qualification import ranked_teams
from football_simulator.reporting import write_reports
from football_simulator.simulation import analyze_team


class SimulatorTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temp_dir = tempfile.TemporaryDirectory()
        self.root = Path(self.temp_dir.name)
        self.table = self.root / "table.txt"
        self.fixtures = self.root / "fixtures.txt"
        self.rules = self.root / "rules.json"
        self.table.write_text(
            "team,matches_played,wins,draws,losses,goals_for,goals_against,goal_difference,points\n"
            "Leader,6,4,0,2,10,6,4,12\n"
            "Selected,6,3,1,2,8,7,1,10\n"
            "Rival,6,3,0,3,7,7,0,9\n"
            "Bottom,6,0,0,6,2,7,-5,0\n",
            encoding="utf-8",
        )
        self.fixtures.write_text(
            "matchday,home_team,away_team\n"
            "7,Selected,Bottom\n"
            "7,Leader,Rival\n"
            "8,Rival,Selected\n"
            "8,Leader,Bottom\n"
            "9,Selected,Leader\n",
            encoding="utf-8",
        )
        self.rules.write_text(json.dumps({
            "phases": [
                {"name": "Direct", "start": 1, "end": 1, "qualifies": True},
                {"name": "Playoff", "start": 2, "end": 2, "qualifies": True},
                {"name": "Eliminated", "start": 3, "end": None, "qualifies": False},
            ],
            "tiebreakers": ["goals_for"],
            "simulation": {
                "max_goals_per_team": 3,
                "monte_carlo_samples": 100,
                "random_seed": 17,
                "home_advantage_elo": 65,
            },
            "elo": {"fallback_rating": 1500},
        }), encoding="utf-8")
        self.competition = load_competition(self.table, self.fixtures, self.rules)
        self.ratings = EloData(
            ratings={
                "leader": 1800,
                "selected": 1600,
                "rival": 1550,
                "bottom": 1400,
            },
            sources={name: "test fixture" for name in ("leader", "selected", "rival", "bottom")},
            rating_date="2026-12-12",
            source="test ratings",
        )

    def tearDown(self) -> None:
        self.temp_dir.cleanup()

    def test_scenarios_simulate_all_fixtures_on_next_two_matchdays(self) -> None:
        scenarios = analyze_team(self.competition, "Selected", self.ratings)

        self.assertEqual(len(scenarios), 9)
        self.assertEqual(scenarios[0].selected_results, (TeamResult.WIN, TeamResult.WIN))
        self.assertEqual(scenarios[0].simulations, 100)
        self.assertEqual(len(scenarios[0].fixtures), 4)
        self.assertEqual(scenarios[0].teams[1].team, "Selected")
        self.assertNotIn("9", {item.fixture.matchday for item in scenarios[0].fixtures})

    def test_forced_results_only_sample_compatible_scorelines(self) -> None:
        scenarios = analyze_team(self.competition, "Selected", self.ratings)

        for scenario in scenarios:
            for selection in scenario.selected_fixtures:
                for home_goals, away_goals in selection.scoreline_counts:
                    if selection.assumed_result is TeamResult.WIN:
                        team_won = (
                            home_goals > away_goals
                            if selection.fixture.home_team == "Selected"
                            else away_goals > home_goals
                        )
                        self.assertTrue(team_won)
                    elif selection.assumed_result is TeamResult.DRAW:
                        self.assertEqual(home_goals, away_goals)
                    else:
                        team_lost = (
                            home_goals < away_goals
                            if selection.fixture.home_team == "Selected"
                            else away_goals < home_goals
                        )
                        self.assertTrue(team_lost)

    def test_scorelines_update_gf_ga_gd_points_and_records(self) -> None:
        table = self.competition.teams.copy()
        fixture = self.competition.fixtures[0]
        apply_scoreline(table, fixture, 2, 2)
        selected = table["selected"]

        self.assertEqual((selected.goals_for, selected.goals_against), (10, 9))
        self.assertEqual(selected.goal_difference, 1)
        self.assertEqual((selected.points, selected.draws, selected.matches_played), (11, 2, 7))
        self.assertEqual(table["bottom"].goals_for, 4)
        self.assertEqual(table["bottom"].goals_against, 9)
        self.assertEqual(table["bottom"].goal_difference, -5)
        self.assertEqual(table["bottom"].points, 1)

    def test_goal_difference_is_a_mandatory_tiebreaker(self) -> None:
        teams = self.competition.teams.copy()
        teams["selected"] = replace(
            teams["selected"], points=10, goals_for=9, goals_against=7, goal_difference=2
        )
        teams["rival"] = replace(
            teams["rival"], points=10, goals_for=12, goals_against=11, goal_difference=1
        )

        ranking = ranked_teams(teams, self.competition.rules)

        self.assertLess(
            next(index for index, team in enumerate(ranking) if team.name == "Selected"),
            next(index for index, team in enumerate(ranking) if team.name == "Rival"),
        )

    def test_other_fixture_results_change_qualification_probability(self) -> None:
        self.fixtures.write_text(
            "matchday,home_team,away_team\n"
            "7,Selected,Bottom\n"
            "7,Rival,Leader\n",
            encoding="utf-8",
        )
        self.rules.write_text(json.dumps({
            "phases": [
                {"name": "Qualifies", "start": 1, "end": 2, "qualifies": True},
                {"name": "Eliminated", "start": 3, "end": None, "qualifies": False},
            ],
            "tiebreakers": ["goal_difference", "goals_for"],
            "simulation": {"max_goals_per_team": 3, "monte_carlo_samples": 500},
            "elo": {},
        }), encoding="utf-8")
        competition = load_competition(self.table, self.fixtures, self.rules)
        scenario = analyze_team(competition, "Selected", self.ratings)[2]
        rival_match = next(
            item for item in scenario.fixtures
            if item.fixture.home_team == "Rival"
        )

        home_win = rival_match.outcomes[Outcome.HOME_WIN]
        away_win = rival_match.outcomes[Outcome.AWAY_WIN]
        self.assertIsNotNone(home_win.qualification_probability)
        self.assertIsNotNone(away_win.qualification_probability)
        self.assertGreater(
            away_win.qualification_probability,
            home_win.qualification_probability,
        )
        self.assertAlmostEqual(
            away_win.impact_score,
            (away_win.qualification_probability - scenario.qualifying / scenario.simulations) * 10,
            places=1,
        )

    def test_seed_reproduces_qualification_and_stat_distributions(self) -> None:
        first = analyze_team(self.competition, "Selected", self.ratings, samples=75, seed=7)
        second = analyze_team(self.competition, "Selected", self.ratings, samples=75, seed=7)

        self.assertEqual(first[0].qualifying, second[0].qualifying)
        self.assertEqual(first[0].position_counts, second[0].position_counts)
        self.assertEqual(
            first[0].selected_stat_distributions,
            second[0].selected_stat_distributions,
        )

    def test_reports_distinguish_match_probabilities_from_qualification_impact(self) -> None:
        scenarios = analyze_team(self.competition, "Selected", self.ratings, samples=40, seed=2)

        report_directory = write_reports(
            self.competition,
            "Selected",
            scenarios,
            self.ratings,
            self.root / "output",
        )
        report = (report_directory / "WIN_WIN.txt").read_text(encoding="utf-8")

        self.assertIn("Elo-weighted Poisson Monte Carlo", report)
        self.assertIn("Probability of qualifying:", report)
        self.assertIn("Home win:", report)
        self.assertIn("impact +", report)
        self.assertIn("Goals against (GA)", report)
        self.assertEqual(len(list(report_directory.glob("*.txt"))), 9)

    def test_home_advantage_changes_probabilities_without_changing_ratings(self) -> None:
        fixture = self.competition.fixtures[0]
        baseline = predict_match(
            fixture, self.ratings, self.competition.simulation, 1.3
        )
        no_home_advantage = predict_match(
            fixture,
            self.ratings,
            replace(self.competition.simulation, home_advantage_elo=0),
            1.3,
        )

        self.assertGreater(
            baseline.outcome_probabilities[Outcome.HOME_WIN],
            no_home_advantage.outcome_probabilities[Outcome.HOME_WIN],
        )
        self.assertEqual(baseline.home_elo, no_home_advantage.home_elo)

    def test_postponed_and_played_fixtures_are_excluded(self) -> None:
        self.fixtures.write_text(
            "matchday,home_team,away_team,status,home_goals,away_goals\n"
            "7,Selected,Bottom,played,0,0\n"
            "7,Leader,Rival,postponed,,\n"
            "8,Selected,Bottom,scheduled,,\n",
            encoding="utf-8",
        )
        competition = load_competition(self.table, self.fixtures, self.rules)

        scenarios = analyze_team(competition, "Selected", self.ratings)

        self.assertEqual(len(scenarios), 3)
        self.assertEqual(len(scenarios[0].fixtures), 1)
        self.assertEqual(scenarios[0].fixtures[0].fixture.matchday, "8")

    def test_goal_difference_is_calculated_when_column_is_missing(self) -> None:
        self.table.write_text(
            "team,matches_played,wins,draws,losses,goals_for,goals_against,points\n"
            "Selected,6,3,1,2,8,7,10\n"
            "Bottom,6,0,0,6,2,7,0\n",
            encoding="utf-8",
        )
        self.fixtures.write_text(
            "matchday,home_team,away_team\n7,Selected,Bottom\n",
            encoding="utf-8",
        )
        self.rules.write_text(json.dumps({
            "phases": [{"name": "All", "start": 1, "end": None, "qualifies": True}],
            "elo": {},
        }), encoding="utf-8")
        competition = load_competition(self.table, self.fixtures, self.rules)

        self.assertEqual(competition.teams["selected"].goal_difference, 1)


if __name__ == "__main__":
    unittest.main()
