from __future__ import annotations

from dataclasses import replace

from football_simulator.models import Fixture, Outcome, TeamStats


def outcome_for_scoreline(home_goals: int, away_goals: int) -> Outcome:
    if home_goals > away_goals:
        return Outcome.HOME_WIN
    if home_goals < away_goals:
        return Outcome.AWAY_WIN
    return Outcome.DRAW


def apply_scoreline(
    teams: dict[str, TeamStats],
    fixture: Fixture,
    home_goals: int,
    away_goals: int,
) -> None:
    home_key, away_key = fixture.home_team.casefold(), fixture.away_team.casefold()
    home, away = teams[home_key], teams[away_key]
    home_points = 3 if home_goals > away_goals else 1 if home_goals == away_goals else 0
    away_points = 3 if away_goals > home_goals else 1 if home_goals == away_goals else 0
    home = replace(
        home,
        matches_played=home.matches_played + 1,
        wins=home.wins + int(home_points == 3),
        draws=home.draws + int(home_points == 1),
        losses=home.losses + int(home_points == 0),
        goals_for=home.goals_for + home_goals,
        goals_against=home.goals_against + away_goals,
        goal_difference=home.goal_difference + home_goals - away_goals,
        points=home.points + home_points,
    )
    away = replace(
        away,
        matches_played=away.matches_played + 1,
        wins=away.wins + int(away_points == 3),
        draws=away.draws + int(away_points == 1),
        losses=away.losses + int(away_points == 0),
        goals_for=away.goals_for + away_goals,
        goals_against=away.goals_against + home_goals,
        goal_difference=away.goal_difference + away_goals - home_goals,
        points=away.points + away_points,
    )
    teams[home_key], teams[away_key] = home, away
