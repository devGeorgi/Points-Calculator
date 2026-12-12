from __future__ import annotations

import random
from collections import Counter
from itertools import product

from football_simulator.impact import apply_scoreline, outcome_for_scoreline
from football_simulator.models import (
    ALL_TEAM_RESULTS,
    Competition,
    EloData,
    Fixture,
    FixtureOutcomeSummary,
    FixtureSimulationSummary,
    Outcome,
    Scenario,
    SelectedFixtureSummary,
    TeamProjectionSummary,
    TeamResult,
)
from football_simulator.predictions import (
    MatchPrediction,
    conditional_scorelines,
    league_goal_baseline,
    predict_match,
    sample_scoreline,
)
from football_simulator.qualification import phase_for_position, ranked_teams


def matchday_sort_key(matchday: str) -> tuple[int, int | str]:
    try:
        return 0, int(matchday.strip())
    except ValueError:
        return 1, matchday.casefold()


def _selected_fixtures(competition: Competition, team_key: str) -> tuple[Fixture, ...]:
    return tuple(sorted(
        (
            fixture for fixture in competition.fixtures
            if fixture.status == "scheduled"
            and team_key in (fixture.home_team.casefold(), fixture.away_team.casefold())
        ),
        key=lambda fixture: matchday_sort_key(fixture.matchday),
    )[:2])


def _empty_fixture_counts() -> dict[Outcome, list[int]]:
    return {outcome: [0, 0] for outcome in Outcome}


def _update_range(values: list[int | None], value: int) -> None:
    low, high = values
    values[0] = value if low is None else min(low, value)
    values[1] = value if high is None else max(high, value)


def _finish_range(values: list[int | None]) -> tuple[int, int]:
    low, high = values
    if low is None or high is None:
        raise ValueError("No simulation results were collected.")
    return low, high


def _fixture_summary(
    prediction: MatchPrediction,
    counts: dict[Outcome, list[int]],
    baseline_qualification: float,
    is_forced: bool,
) -> FixtureSimulationSummary:
    outcome_summaries = {}
    for outcome, (sample_count, qualified_count) in counts.items():
        if is_forced or sample_count == 0:
            qualification_probability = None
            impact_score = None
        else:
            qualification_probability = qualified_count / sample_count
            impact_score = round(
                (qualification_probability - baseline_qualification) * 10, 1
            )
        outcome_summaries[outcome] = FixtureOutcomeSummary(
            model_probability=prediction.outcome_probabilities[outcome],
            qualification_probability=qualification_probability,
            impact_score=impact_score,
        )
    return FixtureSimulationSummary(
        fixture=prediction.fixture,
        home_elo=prediction.home_elo,
        away_elo=prediction.away_elo,
        expected_home_goals=prediction.expected_home_goals,
        expected_away_goals=prediction.expected_away_goals,
        outcomes=outcome_summaries,
    )


def _simulate_scenario(
    competition: Competition,
    selected_team: str,
    selected_fixtures: tuple[Fixture, ...],
    predictions: dict[Fixture, MatchPrediction],
    forced_results: tuple[TeamResult, ...],
    ratings: EloData,
    rng: random.Random,
    sample_count: int,
) -> Scenario:
    team_key = selected_team.casefold()
    forced = dict(zip(selected_fixtures, forced_results))
    distributions = {
        fixture: (
            conditional_scorelines(
                prediction,
                forced[fixture],
                fixture.home_team.casefold() == team_key,
            )
            if fixture in forced
            else prediction.scoreline_distribution
        )
        for fixture, prediction in predictions.items()
    }

    positions: Counter[int] = Counter()
    position_sums = 0
    qualification_count = 0
    team_positions = {key: Counter() for key in competition.teams}
    team_ranges = {
        key: {
            stat: [None, None]
            for stat in ("points", "goals_for", "goals_against", "goal_difference")
        }
        for key in competition.teams
    }
    selected_stats = {
        stat: Counter()
        for stat in ("points", "goals_for", "goals_against", "goal_difference")
    }
    fixture_counts = {
        fixture: _empty_fixture_counts()
        for fixture in predictions
    }
    selected_scorelines = {fixture: Counter() for fixture in selected_fixtures}

    for _ in range(sample_count):
        table = competition.teams.copy()
        outcomes_for_run = {}
        scorelines_for_run = {}
        for fixture in predictions:
            home_goals, away_goals = sample_scoreline(distributions[fixture], rng)
            apply_scoreline(table, fixture, home_goals, away_goals)
            outcome = outcome_for_scoreline(home_goals, away_goals)
            outcomes_for_run[fixture] = outcome
            scorelines_for_run[fixture] = (home_goals, away_goals)
            sample_count_for_outcome, _ = fixture_counts[fixture][outcome]
            fixture_counts[fixture][outcome][0] = sample_count_for_outcome + 1
        ranking = ranked_teams(table, competition.rules)
        team_positions_for_run = {
            stats.name.casefold(): position
            for position, stats in enumerate(ranking, start=1)
        }
        selected_position = team_positions_for_run[team_key]
        qualification = phase_for_position(
            selected_position, len(ranking), competition.rules
        ).qualifies
        positions[selected_position] += 1
        position_sums += selected_position
        qualification_count += int(qualification)

        for key, stats in table.items():
            team_positions[key][team_positions_for_run[key]] += 1
            for stat in team_ranges[key]:
                _update_range(team_ranges[key][stat], getattr(stats, stat))
        selected = table[team_key]
        for stat in selected_stats:
            selected_stats[stat][getattr(selected, stat)] += 1
        for fixture, outcome in outcomes_for_run.items():
            if qualification:
                fixture_counts[fixture][outcome][1] += 1
        for fixture in selected_fixtures:
            selected_scorelines[fixture][scorelines_for_run[fixture]] += 1

    qualification_probability = qualification_count / sample_count
    team_summaries = tuple(
        TeamProjectionSummary(
            team=competition.teams[key].name,
            position_counts=dict(team_positions[key]),
            points_range=_finish_range(team_ranges[key]["points"]),
            goals_for_range=_finish_range(team_ranges[key]["goals_for"]),
            goals_against_range=_finish_range(team_ranges[key]["goals_against"]),
            goal_difference_range=_finish_range(team_ranges[key]["goal_difference"]),
        )
        for key in competition.teams
    )
    fixture_summaries = tuple(
        _fixture_summary(
            predictions[fixture],
            fixture_counts[fixture],
            qualification_probability,
            fixture in forced,
        )
        for fixture in predictions
    )
    selected_summaries = tuple(
        SelectedFixtureSummary(
            fixture=fixture,
            assumed_result=forced[fixture],
            scoreline_counts=dict(selected_scorelines[fixture]),
            home_elo=predictions[fixture].home_elo,
            away_elo=predictions[fixture].away_elo,
            expected_home_goals=predictions[fixture].expected_home_goals,
            expected_away_goals=predictions[fixture].expected_away_goals,
        )
        for fixture in selected_fixtures
    )
    limitations = [
        "Qualification rates are model-based Monte Carlo estimates, not guaranteed outcomes."
    ]
    if "head_to_head" in competition.rules.tiebreakers:
        limitations.append(
            "Head-to-head data is unavailable; team-name order is the deterministic fallback "
            "after configured statistical tiebreakers."
        )
    if any(source.startswith("explicit configured fallback") for source in ratings.sources.values()):
        limitations.append(
            "One or more teams use the explicitly configured fallback Elo rating."
        )
    if any(source.startswith("local Elo file") for source in ratings.sources.values()):
        limitations.append(
            "One or more teams use ratings from the local Elo CSV fallback."
        )
    return Scenario(
        selected_team=selected_team,
        selected_results=forced_results,
        simulations=sample_count,
        qualifying=qualification_count,
        average_position=position_sums / sample_count,
        position_counts=dict(positions),
        teams=team_summaries,
        selected_fixtures=selected_summaries,
        fixtures=fixture_summaries,
        selected_stat_distributions={
            stat: dict(values) for stat, values in selected_stats.items()
        },
        limitations=tuple(limitations),
    )


def analyze_team(
    competition: Competition,
    selected_team: str,
    ratings: EloData,
    samples: int | None = None,
    seed: int | None = None,
) -> tuple[Scenario, ...]:
    team_key = selected_team.casefold()
    if team_key not in competition.teams:
        raise ValueError(f"Team '{selected_team}' is not in the league table.")
    selected_fixtures = _selected_fixtures(competition, team_key)
    if not selected_fixtures:
        raise ValueError(f"No scheduled upcoming fixtures found for '{selected_team}'.")
    relevant_matchdays = {fixture.matchday.casefold() for fixture in selected_fixtures}
    fixtures = tuple(
        fixture for fixture in competition.fixtures
        if fixture.status == "scheduled"
        and fixture.matchday.casefold() in relevant_matchdays
    )
    sample_count = samples if samples is not None else competition.simulation.monte_carlo_samples
    if sample_count < 1:
        raise ValueError("Monte Carlo sample count must be positive.")
    if len(ratings.ratings) != len(competition.teams):
        raise ValueError("Elo ratings must be resolved for every team before simulation.")
    base_goals = league_goal_baseline(competition)
    predictions = {
        fixture: predict_match(
            fixture, ratings, competition.simulation, base_goals
        )
        for fixture in fixtures
    }
    rng = random.Random(seed if seed is not None else competition.simulation.random_seed)
    return tuple(
        _simulate_scenario(
            competition,
            selected_team,
            selected_fixtures,
            predictions,
            tuple(forced_results),
            ratings,
            rng,
            sample_count,
        )
        for forced_results in product(ALL_TEAM_RESULTS, repeat=len(selected_fixtures))
    )
