from __future__ import annotations

from football_simulator.models import QualificationPhase, QualificationRules, TeamStats


def _team_sort_key(team: TeamStats, tiebreakers: tuple[str, ...]) -> tuple[object, ...]:
    key: list[object] = [-team.points]
    ordered_tiebreakers = (
        "goal_difference",
        *(criterion for criterion in tiebreakers if criterion != "goal_difference"),
    )
    for criterion in ordered_tiebreakers:
        if criterion == "goal_difference":
            key.append(-team.goal_difference)
        elif criterion == "goals_for":
            key.append(-team.goals_for)
        elif criterion == "goals_against":
            key.append(team.goals_against)
        elif criterion == "wins":
            key.append(-team.wins)
        # Head-to-head cannot be ordered without the required match results.
    key.append(team.name.casefold())
    return tuple(key)


def ranked_teams(
    teams: dict[str, TeamStats], rules: QualificationRules
) -> list[TeamStats]:
    return sorted(teams.values(), key=lambda team: _team_sort_key(team, rules.tiebreakers))


def phase_for_position(
    position: int, team_count: int, rules: QualificationRules
) -> QualificationPhase:
    for phase in rules.phases:
        end = team_count if phase.end is None else phase.end
        if phase.start <= position <= end:
            return phase
    raise ValueError(f"No qualification phase covers position {position}.")


