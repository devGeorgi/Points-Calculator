from __future__ import annotations

import csv
import json
import math
from pathlib import Path
from typing import Any

from football_simulator.models import (
    Competition,
    EloSettings,
    Fixture,
    QualificationPhase,
    QualificationRules,
    SimulationSettings,
    TeamStats,
)

_TABLE_FIELDS = (
    "team", "matches_played", "wins", "draws", "losses",
    "goals_for", "goals_against", "goal_difference", "points",
)
_TABLE_REQUIRED_FIELDS = tuple(field for field in _TABLE_FIELDS if field != "goal_difference")
_TABLE_ALIASES = {
    "club": "team",
    "name": "team",
    "played": "matches_played",
    "matches": "matches_played",
    "mp": "matches_played",
    "gf": "goals_for",
    "ga": "goals_against",
    "gd": "goal_difference",
    "pts": "points",
}
_FIXTURE_ALIASES = {
    "round": "matchday",
    "match_day": "matchday",
    "home": "home_team",
    "away": "away_team",
    "home_score": "home_goals",
    "away_score": "away_goals",
}
_ALLOWED_TIEBREAKERS = {
    "goal_difference", "goals_for", "goals_against", "wins", "head_to_head",
}


def _read_delimited(path: Path) -> list[dict[str, str]]:
    try:
        text = path.read_text(encoding="utf-8-sig")
    except OSError as error:
        raise OSError(f"Cannot read '{path}': {error}") from error
    lines = [line for line in text.splitlines() if line.strip()]
    if not lines:
        raise ValueError(f"Input file '{path}' is empty.")
    try:
        dialect = csv.Sniffer().sniff("\n".join(lines[:5]), delimiters=",;\t|")
    except csv.Error:
        dialect = csv.excel
    reader = csv.DictReader(lines, dialect=dialect)
    if reader.fieldnames is None:
        raise ValueError(f"Input file '{path}' must have a header row.")
    normalized_headers = [
        header.strip().casefold().replace(" ", "_") for header in reader.fieldnames
    ]
    if len(set(normalized_headers)) != len(normalized_headers):
        raise ValueError(f"Input file '{path}' contains duplicate column headers.")
    reader.fieldnames = normalized_headers
    rows = []
    for row_number, row in enumerate(reader, start=2):
        if None in row:
            raise ValueError(f"Too many fields in '{path}' on line {row_number}.")
        rows.append({
            str(key): (value or "").strip()
            for key, value in row.items()
            if key is not None
        })
    return rows


def _canonicalize(row: dict[str, str], aliases: dict[str, str]) -> dict[str, str]:
    canonical: dict[str, str] = {}
    for key, value in row.items():
        field = aliases.get(key, key)
        if field in canonical:
            raise ValueError(f"Multiple input columns map to the same field '{field}'.")
        canonical[field] = value
    return canonical


def _required_fields(row: dict[str, str], required: tuple[str, ...], path: Path) -> None:
    missing = [field for field in required if field not in row]
    if missing:
        raise ValueError(f"'{path}' is missing required column(s): {', '.join(missing)}.")


def parse_table(path: str | Path) -> dict[str, TeamStats]:
    table_path = Path(path)
    rows = _read_delimited(table_path)
    teams: dict[str, TeamStats] = {}
    for row_number, raw_row in enumerate(rows, start=2):
        row = _canonicalize(raw_row, _TABLE_ALIASES)
        _required_fields(row, _TABLE_REQUIRED_FIELDS, table_path)
        name = row["team"].strip()
        if not name:
            raise ValueError(f"Team name is empty in '{table_path}' on line {row_number}.")
        key = name.casefold()
        if key in teams:
            raise ValueError(f"Duplicate team '{name}' in '{table_path}'.")
        try:
            values = {field: int(row[field]) for field in _TABLE_FIELDS[1:] if field != "goal_difference"}
            values["goal_difference"] = (
                int(row["goal_difference"])
                if row.get("goal_difference", "")
                else values["goals_for"] - values["goals_against"]
            )
        except ValueError as error:
            raise ValueError(
                f"Expected whole-number standings values for '{name}' on line {row_number}."
            ) from error
        if any(value < 0 for key, value in values.items() if key != "goal_difference"):
            raise ValueError(f"Negative standings value for '{name}' on line {row_number}.")
        stats = TeamStats(name=name, **values)
        if stats.matches_played != stats.wins + stats.draws + stats.losses:
            raise ValueError(f"Played/W-D-L totals do not match for '{name}'.")
        if stats.goal_difference != stats.goals_for - stats.goals_against:
            raise ValueError(f"Goal difference does not match goals for '{name}'.")
        if stats.points != 3 * stats.wins + stats.draws:
            raise ValueError(f"Points do not match the standard 3/1/0 system for '{name}'.")
        teams[key] = stats
    if not teams:
        raise ValueError(f"No teams found in '{table_path}'.")
    return teams


def parse_fixtures(path: str | Path, teams: dict[str, TeamStats]) -> tuple[Fixture, ...]:
    fixtures_path = Path(path)
    rows = _read_delimited(fixtures_path)
    fixtures: list[Fixture] = []
    seen: set[tuple[str, str, str]] = set()
    for row_number, raw_row in enumerate(rows, start=2):
        row = _canonicalize(raw_row, _FIXTURE_ALIASES)
        required = ("matchday", "home_team", "away_team")
        _required_fields(row, required, fixtures_path)
        matchday = row["matchday"].strip()
        home, away = row["home_team"].strip(), row["away_team"].strip()
        status = row.get("status", "scheduled").strip().casefold() or "scheduled"
        if not matchday or not home or not away:
            raise ValueError(f"Matchday and team names are required on line {row_number} of '{fixtures_path}'.")
        if home.casefold() == away.casefold():
            raise ValueError(f"A team cannot play itself on line {row_number} of '{fixtures_path}'.")
        if status not in {"scheduled", "postponed", "played"}:
            raise ValueError(
                f"Unsupported fixture status '{status}' on line {row_number}; "
                "use scheduled, postponed, or played."
            )
        if home.casefold() not in teams or away.casefold() not in teams:
            missing = home if home.casefold() not in teams else away
            raise ValueError(f"Fixture team '{missing}' is absent from the standings table.")
        identity = (matchday.casefold(), *sorted((home.casefold(), away.casefold())))
        if identity in seen:
            raise ValueError(f"Duplicate fixture '{home} vs {away}' on matchday {matchday}.")
        seen.add(identity)
        home_goals = away_goals = None
        if status == "played":
            if not row.get("home_goals") or not row.get("away_goals"):
                raise ValueError(
                    f"Played fixture '{home} vs {away}' must include home_goals and away_goals."
                )
            try:
                home_goals, away_goals = int(row["home_goals"]), int(row["away_goals"])
            except ValueError as error:
                raise ValueError(
                    f"Invalid played score for '{home} vs {away}' on line {row_number}."
                ) from error
            if home_goals < 0 or away_goals < 0:
                raise ValueError(f"Played scores cannot be negative on line {row_number}.")
        fixtures.append(Fixture(
            matchday,
            teams[home.casefold()].name,
            teams[away.casefold()].name,
            status,
            home_goals,
            away_goals,
        ))
    return tuple(fixtures)


def parse_rules(path: str | Path) -> QualificationRules:
    rules_path = Path(path)
    try:
        data: Any = json.loads(rules_path.read_text(encoding="utf-8-sig"))
    except OSError as error:
        raise OSError(f"Cannot read '{rules_path}': {error}") from error
    except json.JSONDecodeError as error:
        raise ValueError(f"Invalid JSON in '{rules_path}': {error}") from error
    if not isinstance(data, dict) or not isinstance(data.get("phases"), list):
        raise ValueError(f"'{rules_path}' must define a 'phases' array.")
    phases: list[QualificationPhase] = []
    for index, entry in enumerate(data["phases"], start=1):
        if not isinstance(entry, dict):
            raise ValueError(f"Phase {index} in '{rules_path}' must be an object.")
        try:
            phase = QualificationPhase(
                name=str(entry["name"]),
                start=int(entry["start"]),
                end=None if entry.get("end") is None else int(entry["end"]),
                qualifies=entry["qualifies"] if isinstance(entry["qualifies"], bool) else
                _invalid_bool(),
            )
        except (KeyError, TypeError, ValueError) as error:
            raise ValueError(f"Invalid phase {index} in '{rules_path}': {error}") from error
        if not phase.name.strip() or phase.start < 1:
            raise ValueError(f"Phase {index} must have a name and a positive start position.")
        if phase.end is not None and phase.end < phase.start:
            raise ValueError(f"Phase '{phase.name}' has an end before its start.")
        phases.append(phase)
    if not phases or phases[-1].end is not None:
        raise ValueError("Qualification phases must end with an open-ended phase (\"end\": null).")
    expected_start = 1
    for phase in phases:
        if phase.start != expected_start:
            raise ValueError("Qualification phases must be contiguous, ordered, and start at position 1.")
        if phase.end is None:
            if phase is not phases[-1]:
                raise ValueError("Only the final qualification phase may have an open-ended range.")
            break
        expected_start = phase.end + 1
    tiebreakers = data.get("tiebreakers", ["goal_difference", "goals_for"])
    if not isinstance(tiebreakers, list) or not all(isinstance(item, str) for item in tiebreakers):
        raise ValueError("'tiebreakers' must be an array of supported field names.")
    normalized_tiebreakers = tuple(item.casefold() for item in tiebreakers)
    if any(item not in _ALLOWED_TIEBREAKERS for item in normalized_tiebreakers):
        raise ValueError(f"Supported tiebreakers are: {', '.join(sorted(_ALLOWED_TIEBREAKERS))}.")
    return QualificationRules(tuple(phases), normalized_tiebreakers)


def parse_model_settings(
    path: str | Path,
) -> tuple[SimulationSettings, EloSettings]:
    settings_path = Path(path)
    try:
        document = json.loads(settings_path.read_text(encoding="utf-8-sig"))
    except OSError as error:
        raise OSError(f"Cannot read '{settings_path}': {error}") from error
    except json.JSONDecodeError as error:
        raise ValueError(f"Invalid JSON in '{settings_path}': {error}") from error
    if not isinstance(document, dict):
        raise ValueError(f"'{settings_path}' must contain a JSON object.")
    raw = document.get("simulation", {})
    if not isinstance(raw, dict):
        raise ValueError("'simulation' must be an object.")
    try:
        home_advantage = float(raw.get("home_advantage_elo", 65.0))
        default_goals = float(raw.get("default_goals_per_team", 1.35))
        settings = SimulationSettings(
            max_goals_per_team=_integer_setting(
                raw.get("max_goals_per_team", 8), "max_goals_per_team"
            ),
            monte_carlo_samples=_integer_setting(
                raw.get("monte_carlo_samples", 10_000), "monte_carlo_samples"
            ),
            random_seed=_integer_setting(raw.get("random_seed", 42), "random_seed"),
            home_advantage_elo=home_advantage,
            default_goals_per_team=default_goals,
        )
    except (TypeError, ValueError) as error:
        raise ValueError(f"Invalid simulation settings: {error}") from error
    if not 1 <= settings.max_goals_per_team <= 20:
        raise ValueError("'max_goals_per_team' must be an integer from 1 to 20.")
    if settings.monte_carlo_samples < 1:
        raise ValueError("'monte_carlo_samples' must be a positive whole number.")
    if (
        not math.isfinite(settings.home_advantage_elo)
        or settings.home_advantage_elo < 0
    ):
        raise ValueError("'home_advantage_elo' must be a finite non-negative number.")
    if (
        not math.isfinite(settings.default_goals_per_team)
        or settings.default_goals_per_team <= 0
    ):
        raise ValueError("'default_goals_per_team' must be a finite positive number.")

    raw_elo = document.get("elo", {})
    if not isinstance(raw_elo, dict):
        raise ValueError("'elo' must be an object.")
    try:
        refresh_days = _integer_setting(raw_elo.get("refresh_days", 7), "elo.refresh_days")
        fallback = raw_elo.get("fallback_rating")
        fallback_rating = None if fallback is None else float(fallback)
        elo_settings = EloSettings(
            ranking_url=str(raw_elo.get("ranking_url", "https://clubelo.com/Ranking")),
            cache_file=str(raw_elo.get("cache_file", "clubelo_ratings_cache.json")),
            local_file=str(raw_elo.get("local_file", "elo_ratings.csv")),
            aliases_file=str(raw_elo.get("aliases_file", "elo_aliases.json")),
            refresh_days=refresh_days,
            fallback_rating=fallback_rating,
        )
    except (TypeError, ValueError) as error:
        raise ValueError(f"Invalid Elo settings: {error}") from error
    if refresh_days < 0:
        raise ValueError("'elo.refresh_days' must be zero or a positive whole number.")
    for key in ("ranking_url", "cache_file", "local_file", "aliases_file"):
        if not getattr(elo_settings, key).strip():
            raise ValueError(f"'elo.{key}' must not be empty.")
    if fallback_rating is not None and (
        not math.isfinite(fallback_rating) or fallback_rating <= 0
    ):
        raise ValueError("'elo.fallback_rating' must be a finite positive number.")
    return settings, elo_settings


def _invalid_bool() -> bool:
    raise ValueError("'qualifies' must be true or false.")


def _integer_setting(value: Any, name: str) -> int:
    if isinstance(value, bool):
        raise ValueError(f"'{name}' must be an integer.")
    try:
        numeric = float(value)
    except (TypeError, ValueError) as error:
        raise ValueError(f"'{name}' must be an integer.") from error
    if not math.isfinite(numeric) or not numeric.is_integer():
        raise ValueError(f"'{name}' must be an integer.")
    return int(numeric)


def load_competition(
    table_path: str | Path,
    fixtures_path: str | Path,
    rules_path: str | Path,
) -> Competition:
    teams = parse_table(table_path)
    fixtures = parse_fixtures(fixtures_path, teams)
    rules = parse_rules(rules_path)
    simulation, elo = parse_model_settings(rules_path)
    if rules.phases[-1].start > len(teams):
        raise ValueError(
            "Qualification rules do not cover the number of teams in the standings."
        )
    return Competition(
        teams=teams,
        fixtures=fixtures,
        rules=rules,
        table_path=str(table_path),
        fixtures_path=str(fixtures_path),
        rules_path=str(rules_path),
        simulation=simulation,
        elo=elo,
    )
