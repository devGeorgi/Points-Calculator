from __future__ import annotations

from dataclasses import dataclass
from enum import Enum


class Outcome(Enum):
    HOME_WIN = "HOME_WIN"
    DRAW = "DRAW"
    AWAY_WIN = "AWAY_WIN"

    @property
    def short_name(self) -> str:
        return {
            Outcome.HOME_WIN: "HOME WIN",
            Outcome.DRAW: "DRAW",
            Outcome.AWAY_WIN: "AWAY WIN",
        }[self]


class TeamResult(Enum):
    WIN = "WIN"
    DRAW = "DRAW"
    LOSS = "LOSS"


ALL_TEAM_RESULTS = (TeamResult.WIN, TeamResult.DRAW, TeamResult.LOSS)


@dataclass(frozen=True)
class TeamStats:
    name: str
    matches_played: int
    wins: int
    draws: int
    losses: int
    goals_for: int
    goals_against: int
    goal_difference: int
    points: int


@dataclass(frozen=True)
class Fixture:
    matchday: str
    home_team: str
    away_team: str
    status: str = "scheduled"
    home_goals: int | None = None
    away_goals: int | None = None


@dataclass(frozen=True)
class QualificationPhase:
    name: str
    start: int
    end: int | None
    qualifies: bool


@dataclass(frozen=True)
class QualificationRules:
    phases: tuple[QualificationPhase, ...]
    tiebreakers: tuple[str, ...]


@dataclass(frozen=True)
class SimulationSettings:
    max_goals_per_team: int = 8
    monte_carlo_samples: int = 10_000
    random_seed: int = 42
    home_advantage_elo: float = 65.0
    default_goals_per_team: float = 1.35


@dataclass(frozen=True)
class EloSettings:
    ranking_url: str = "https://clubelo.com/Ranking"
    cache_file: str = "clubelo_ratings_cache.json"
    local_file: str = "elo_ratings.csv"
    aliases_file: str = "elo_aliases.json"
    refresh_days: int = 7
    fallback_rating: float | None = None


@dataclass(frozen=True)
class EloData:
    ratings: dict[str, float]
    sources: dict[str, str]
    rating_date: str
    source: str
    warnings: tuple[str, ...] = ()


@dataclass(frozen=True)
class Competition:
    teams: dict[str, TeamStats]
    fixtures: tuple[Fixture, ...]
    rules: QualificationRules
    table_path: str
    fixtures_path: str
    rules_path: str
    simulation: SimulationSettings
    elo: EloSettings


@dataclass(frozen=True)
class SelectedFixtureSummary:
    fixture: Fixture
    assumed_result: TeamResult
    scoreline_counts: dict[tuple[int, int], int]
    home_elo: float
    away_elo: float
    expected_home_goals: float
    expected_away_goals: float


@dataclass(frozen=True)
class FixtureOutcomeSummary:
    model_probability: float
    qualification_probability: float | None
    impact_score: float | None


@dataclass(frozen=True)
class FixtureSimulationSummary:
    fixture: Fixture
    home_elo: float
    away_elo: float
    expected_home_goals: float
    expected_away_goals: float
    outcomes: dict[Outcome, FixtureOutcomeSummary]


@dataclass(frozen=True)
class TeamProjectionSummary:
    team: str
    position_counts: dict[int, int]
    points_range: tuple[int, int]
    goals_for_range: tuple[int, int]
    goals_against_range: tuple[int, int]
    goal_difference_range: tuple[int, int]


@dataclass(frozen=True)
class Scenario:
    selected_team: str
    selected_results: tuple[TeamResult, ...]
    simulations: int
    qualifying: int
    average_position: float
    position_counts: dict[int, int]
    teams: tuple[TeamProjectionSummary, ...]
    selected_fixtures: tuple[SelectedFixtureSummary, ...]
    fixtures: tuple[FixtureSimulationSummary, ...]
    selected_stat_distributions: dict[str, dict[int, int]]
    limitations: tuple[str, ...]

    @property
    def projected_points(self) -> int:
        selected = next(
            team for team in self.teams
            if team.team.casefold() == self.selected_team.casefold()
        )
        return selected.points_range[1]
