from __future__ import annotations

import ast
import csv
import json
import math
import re
import unicodedata
from datetime import datetime, timedelta, timezone
from html import unescape
from pathlib import Path
from urllib.parse import unquote, urlparse
from urllib.error import URLError
from urllib.request import Request, urlopen

from football_simulator.models import EloData, EloSettings

_USER_AGENT = "FootballQualificationSimulator/1.0"
_TIMEOUT_SECONDS = 12


def normalize_team_name(name: str) -> str:
    decomposed = unicodedata.normalize("NFKD", name.casefold())
    decomposed = decomposed.translate(str.maketrans({
        "ø": "o",
        "æ": "ae",
        "œ": "oe",
        "ł": "l",
        "đ": "d",
        "ð": "d",
        "þ": "th",
        "ı": "i",
        "ß": "ss",
    }))
    return "".join(
        character for character in decomposed
        if character.isalnum() and not unicodedata.combining(character)
    )


def parse_clubelo_ranking(html: str) -> tuple[dict[str, float], str]:
    assignment = re.search(r"\bconst\s+eloData\s*=\s*", html)
    if assignment is None:
        raise ValueError("ClubElo Ranking page did not contain its public ratings data.")
    start = html.find("[", assignment.end())
    end = html.find("];", start)
    if start < 0 or end < 0:
        raise ValueError("ClubElo Ranking page contained an invalid ratings data block.")
    data_block = html[start:end + 1]
    row_pattern = re.compile(
        r"\[\s*('(?:\\.|[^'\\])*')\s*,\s*'([^']+)'\s*,\s*'[^']*'\s*,\s*'[^']*'\s*\]"
    )
    candidates: dict[str, list[float]] = {}
    for row in row_pattern.finditer(data_block):
        try:
            cell_html = ast.literal_eval(row.group(1))
            rating = float(row.group(2))
        except (SyntaxError, ValueError):
            continue
        anchors = re.findall(
            r"<a\b[^>]*href=[\"']([^\"']+)[\"'][^>]*>(.*?)</a>",
            cell_html,
            re.IGNORECASE | re.DOTALL,
        )
        if not anchors:
            continue
        if not 0 < rating < 4000:
            continue
        raw_name = re.sub(r"<[^>]*>", "", anchors[-1][1]).strip()
        raw_name = unescape(raw_name)
        if not raw_name:
            continue
        keys = [normalize_team_name(raw_name)]
        slug = unquote(urlparse(anchors[-1][0]).path.rsplit("/", 1)[-1])
        if slug:
            keys.append(normalize_team_name(slug))
        for key in set(keys):
            candidates.setdefault(key, []).append(rating)
    ratings = {
        key: values[0]
        for key, values in candidates.items()
        if len(values) == 1
    }
    if not ratings:
        raise ValueError("ClubElo Ranking page contained no usable team ratings.")

    date_match = re.search(r"/(\d{4}-\d{2}-\d{2})/Ranking", html)
    if date_match is None:
        date_match = re.search(r"Page created on (\d{4}-\d{2}-\d{2})", html)
    rating_date = date_match.group(1) if date_match else "unknown"
    return ratings, rating_date


def _fetch_clubelo(url: str) -> tuple[dict[str, float], str]:
    request = Request(
        url,
        headers={
            "User-Agent": _USER_AGENT,
            "Accept": "text/html",
        },
    )
    with urlopen(request, timeout=_TIMEOUT_SECONDS) as response:
        if response.status != 200:
            raise OSError(f"ClubElo returned HTTP {response.status}.")
        html = response.read().decode("utf-8-sig")
    return parse_clubelo_ranking(html)


def _read_cache(path: Path) -> tuple[dict[str, float], str, datetime] | None:
    if not path.is_file():
        return None
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        ratings = data["ratings"]
        rating_date = str(data["rating_date"])
        fetched_at = datetime.fromisoformat(data["fetched_at"])
        if fetched_at.tzinfo is None:
            fetched_at = fetched_at.replace(tzinfo=timezone.utc)
        if not isinstance(ratings, dict) or not ratings:
            raise ValueError("cached ratings are missing")
        normalized = {}
        for name, raw_rating in ratings.items():
            rating = float(raw_rating)
            if not math.isfinite(rating) or not 0 < rating < 4000:
                raise ValueError("cached Elo rating is out of range")
            normalized[normalize_team_name(str(name))] = rating
        return normalized, rating_date, fetched_at.astimezone(timezone.utc)
    except (OSError, KeyError, TypeError, ValueError, json.JSONDecodeError):
        return None


def _write_cache(path: Path, ratings: dict[str, float], rating_date: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary_path = path.with_suffix(path.suffix + ".tmp")
    document = {
        "source": "https://clubelo.com/Ranking",
        "fetched_at": datetime.now(timezone.utc).isoformat(),
        "rating_date": rating_date,
        "ratings": ratings,
    }
    temporary_path.write_text(json.dumps(document, indent=2), encoding="utf-8")
    temporary_path.replace(path)


def _read_aliases(path: Path) -> dict[str, str]:
    if not path.is_file():
        return {}
    try:
        document = json.loads(path.read_text(encoding="utf-8-sig"))
    except (OSError, json.JSONDecodeError) as error:
        raise ValueError(f"Cannot read Elo aliases from '{path}': {error}") from error
    if not isinstance(document, dict) or not all(
        isinstance(team, str) and isinstance(alias, str)
        for team, alias in document.items()
    ):
        raise ValueError(f"'{path}' must map competition team names to ClubElo names.")
    return {
        normalize_team_name(team): alias
        for team, alias in document.items()
    }


def _read_local_ratings(path: Path) -> tuple[dict[str, float], str]:
    if not path.is_file():
        return {}, "unknown"
    try:
        with path.open(encoding="utf-8-sig", newline="") as file:
            reader = csv.DictReader(file)
            if not reader.fieldnames or not {"team", "elo"}.issubset(
                {name.strip().casefold() for name in reader.fieldnames}
            ):
                raise ValueError(f"'{path}' must include team and elo columns.")
            ratings: dict[str, float] = {}
            dates: set[str] = set()
            for row_number, row in enumerate(reader, start=2):
                normalized = {
                    key.strip().casefold(): value.strip()
                    for key, value in row.items()
                    if key is not None and value is not None
                }
                name = normalized.get("team", "")
                if not name:
                    continue
                try:
                    rating = float(normalized["elo"])
                except (KeyError, ValueError) as error:
                    raise ValueError(f"Invalid Elo value in '{path}' line {row_number}.") from error
                if not 0 < rating < 4000:
                    raise ValueError(f"Elo value out of range in '{path}' line {row_number}.")
                key = normalize_team_name(name)
                if key in ratings:
                    raise ValueError(f"Duplicate team '{name}' in '{path}'.")
                ratings[key] = rating
                if normalized.get("date"):
                    dates.add(normalized["date"])
    except OSError as error:
        raise OSError(f"Cannot read local Elo ratings '{path}': {error}") from error
    rating_date = ", ".join(sorted(dates)) if dates else "not specified"
    return ratings, rating_date


def load_elo_ratings(
    team_names: tuple[str, ...] | list[str],
    settings: EloSettings,
    config_directory: Path,
    aliases_path: Path | None = None,
    local_path: Path | None = None,
) -> EloData:
    cache_path = config_directory / settings.cache_file
    alias_file = aliases_path or config_directory / settings.aliases_file
    local_file = local_path or config_directory / settings.local_file
    aliases = _read_aliases(alias_file)
    local_ratings, local_date = _read_local_ratings(local_file)
    cached = _read_cache(cache_path)
    warnings: list[str] = []
    if cache_path.is_file() and cached is None:
        warnings.append("The existing ClubElo cache is invalid; attempting a fresh download.")

    now = datetime.now(timezone.utc)
    cache_is_fresh = (
        cached is not None
        and now - cached[2] <= timedelta(days=settings.refresh_days)
    )
    live_ratings: dict[str, float] | None = None
    live_date = ""
    if cache_is_fresh:
        live_ratings, live_date = cached[0], cached[1]
        primary_source = f"ClubElo cached ranking (as of {live_date})"
    else:
        try:
            live_ratings, live_date = _fetch_clubelo(settings.ranking_url)
            primary_source = f"ClubElo Ranking (as of {live_date})"
            try:
                _write_cache(cache_path, live_ratings, live_date)
            except OSError as error:
                warnings.append(f"Could not save the ClubElo cache: {error}")
        except (OSError, URLError, TimeoutError, UnicodeDecodeError, ValueError) as error:
            if cached is not None:
                live_ratings, live_date = cached[0], cached[1]
                primary_source = f"stale ClubElo cache (as of {live_date})"
                warnings.append(f"ClubElo refresh failed; using cached ratings: {error}")
            else:
                live_ratings = {}
                primary_source = "local Elo ratings"
                warnings.append(f"ClubElo could not be reached: {error}")

    merged = dict(live_ratings or {})
    sources_by_rating = {name: primary_source for name in merged}
    for name, rating in local_ratings.items():
        if name not in merged:
            merged[name] = rating
            sources_by_rating[name] = f"local Elo file (date {local_date})"

    ratings: dict[str, float] = {}
    sources: dict[str, str] = {}
    missing: list[str] = []
    for team in team_names:
        key = team.casefold()
        search_names = [aliases.get(normalize_team_name(team), team), team]
        match = next(
            (
                (merged[normalized], sources_by_rating[normalized])
                for candidate in search_names
                if (normalized := normalize_team_name(candidate)) in merged
            ),
            None,
        )
        if match is not None:
            ratings[key], sources[key] = match
        elif settings.fallback_rating is not None:
            ratings[key] = settings.fallback_rating
            sources[key] = "explicit configured fallback rating"
            warnings.append(
                f"No exact Elo match for '{team}'; using configured fallback "
                f"{settings.fallback_rating:.0f}."
            )
        else:
            missing.append(team)

    if missing:
        warnings.append(
            "No unambiguous Elo ratings for: "
            + ", ".join(missing)
            + f". Add exact entries to '{alias_file.name}' and/or '{local_file.name}', "
            "or configure elo.fallback_rating explicitly."
        )
        raise EloRatingsMissingError(warnings[-1], tuple(warnings))
    if not live_date:
        dates = [local_date] if local_ratings else []
        live_date = ", ".join(dates) or "unknown"
    if all(source.startswith("local Elo file") for source in sources.values()):
        primary_source = f"local Elo ratings file ({local_file.name})"
        live_date = local_date
    return EloData(
        ratings=ratings,
        sources=sources,
        rating_date=live_date,
        source=primary_source,
        warnings=tuple(dict.fromkeys(warnings)),
    )


class EloRatingsMissingError(ValueError):
    def __init__(self, message: str, warnings: tuple[str, ...]) -> None:
        super().__init__(message)
        self.warnings = warnings
