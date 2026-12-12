from __future__ import annotations

import math
import random
from bisect import bisect_left
from dataclasses import dataclass

from football_simulator.models import (
    Competition,
    EloData,
    Fixture,
    Outcome,
    SimulationSettings,
    TeamResult,
)


@dataclass(frozen=True)
class ScorelineDistribution:
    scorelines: tuple[tuple[int, int, float], ...]
    cumulative: tuple[float, ...]


@dataclass(frozen=True)
class MatchPrediction:
    fixture: Fixture
    home_elo: float
    away_elo: float
    expected_home_goals: float
    expected_away_goals: float
    scoreline_distribution: ScorelineDistribution
    outcome_probabilities: dict[Outcome, float]


def _poisson_probabilities(mean: float, maximum: int) -> tuple[float, ...]:
    probabilities = [math.exp(-mean)]
    for goals in range(1, maximum + 1):
        probabilities.append(probabilities[-1] * mean / goals)
    total = sum(probabilities)
    return tuple(probability / total for probability in probabilities)


def league_goal_baseline(competition: Competition) -> float:
    appearances = sum(team.matches_played for team in competition.teams.values())
    goals = sum(team.goals_for for team in competition.teams.values())
    if appearances == 0:
        return competition.simulation.default_goals_per_team
    return goals / appearances


def _distribution(
    scorelines: list[tuple[int, int, float]],
) -> ScorelineDistribution:
    total = sum(probability for _, _, probability in scorelines)
    if total <= 0:
        raise ValueError("A scoreline distribution must have positive probability.")
    normalized = tuple(
        (home, away, probability / total)
        for home, away, probability in scorelines
    )
    cumulative = []
    running = 0.0
    for _, _, probability in normalized:
        running += probability
        cumulative.append(running)
    cumulative[-1] = 1.0
    return ScorelineDistribution(normalized, tuple(cumulative))


def predict_match(
    fixture: Fixture,
    ratings: EloData,
    settings: SimulationSettings,
    base_goals: float,
) -> MatchPrediction:
    home_key, away_key = fixture.home_team.casefold(), fixture.away_team.casefold()
    try:
        home_elo, away_elo = ratings.ratings[home_key], ratings.ratings[away_key]
    except KeyError as error:
        raise ValueError(f"Missing Elo rating for '{error.args[0]}'.") from error

    effective_difference = (
        home_elo - away_elo + settings.home_advantage_elo
    )
    goal_strength = effective_difference / 800.0
    expected_home_goals = base_goals * math.exp(goal_strength)
    expected_away_goals = base_goals * math.exp(-goal_strength)
    goal_cap = settings.max_goals_per_team
    home_probabilities = _poisson_probabilities(expected_home_goals, goal_cap)
    away_probabilities = _poisson_probabilities(expected_away_goals, goal_cap)
    scorelines = [
        (home_goals, away_goals, home_probabilities[home_goals] * away_probabilities[away_goals])
        for home_goals in range(goal_cap + 1)
        for away_goals in range(goal_cap + 1)
    ]
    scoreline_distribution = _distribution(scorelines)

    outcome_probabilities = {outcome: 0.0 for outcome in Outcome}
    for home_goals, away_goals, probability in scoreline_distribution.scorelines:
        if home_goals > away_goals:
            outcome_probabilities[Outcome.HOME_WIN] += probability
        elif home_goals == away_goals:
            outcome_probabilities[Outcome.DRAW] += probability
        else:
            outcome_probabilities[Outcome.AWAY_WIN] += probability
    return MatchPrediction(
        fixture=fixture,
        home_elo=home_elo,
        away_elo=away_elo,
        expected_home_goals=expected_home_goals,
        expected_away_goals=expected_away_goals,
        scoreline_distribution=scoreline_distribution,
        outcome_probabilities=outcome_probabilities,
    )


def conditional_scorelines(
    prediction: MatchPrediction,
    team_result: TeamResult,
    team_is_home: bool,
) -> ScorelineDistribution:
    expected_outcome = {
        TeamResult.WIN: Outcome.HOME_WIN if team_is_home else Outcome.AWAY_WIN,
        TeamResult.DRAW: Outcome.DRAW,
        TeamResult.LOSS: Outcome.AWAY_WIN if team_is_home else Outcome.HOME_WIN,
    }[team_result]
    matching = []
    for home_goals, away_goals, probability in prediction.scoreline_distribution.scorelines:
        if home_goals == away_goals:
            outcome = Outcome.DRAW
        elif home_goals > away_goals:
            outcome = Outcome.HOME_WIN
        else:
            outcome = Outcome.AWAY_WIN
        if outcome is expected_outcome:
            matching.append((home_goals, away_goals, probability))
    if sum(probability for _, _, probability in matching) <= 0:
        raise ValueError(f"No valid scorelines found for the forced result {team_result.value}.")
    return _distribution(matching)


def sample_scoreline(
    distribution: ScorelineDistribution,
    rng: random.Random,
) -> tuple[int, int]:
    index = bisect_left(distribution.cumulative, rng.random())
    home_goals, away_goals, _ = distribution.scorelines[index]
    return home_goals, away_goals
