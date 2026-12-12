from __future__ import annotations

import argparse
import sys
from pathlib import Path

from football_simulator.models import Competition, Fixture
from football_simulator.parsing import load_competition
from football_simulator.reporting import write_reports
from football_simulator.ratings import EloRatingsMissingError, load_elo_ratings
from football_simulator.simulation import analyze_team, matchday_sort_key


def _find_competitions(data_dir: Path) -> list[Path]:
    required = ("league_table.txt", "upcoming_matches.txt", "qualification_rules.json")
    if not data_dir.is_dir():
        return []
    return sorted(
        (folder for folder in data_dir.iterdir()
         if folder.is_dir() and all((folder / name).is_file() for name in required)),
        key=lambda folder: folder.name.casefold(),
    )


def _get_input_paths(args: argparse.Namespace) -> tuple[Path, Path, Path]:
    explicit = (args.table, args.fixtures, args.rules)
    if any(explicit):
        if not all(explicit):
            raise ValueError("Provide --table, --fixtures, and --rules together.")
        return Path(explicit[0]), Path(explicit[1]), Path(explicit[2])

    folders = _find_competitions(Path(args.data_dir))
    if args.competition:
        selected = next(
            (folder for folder in folders if folder.name.casefold() == args.competition.casefold()),
            None,
        )
        if selected is None:
            choices = ", ".join(folder.name for folder in folders) or "none found"
            raise ValueError(f"Competition '{args.competition}' not found in {args.data_dir}. Available: {choices}.")
    else:
        if not folders:
            raise ValueError(
                f"No competition folders found in {args.data_dir}. "
                "Provide --table, --fixtures, and --rules, or add a configured competition folder."
            )
        print("Available competitions:")
        for index, folder in enumerate(folders, start=1):
            print(f"  {index}. {folder.name}")
        try:
            choice = int(input("Choose a competition: ").strip())
            if not 1 <= choice <= len(folders):
                raise ValueError
            selected = folders[choice - 1]
        except (ValueError, IndexError):
            raise ValueError("Invalid competition selection.") from None

    return (
        selected / "league_table.txt",
        selected / "upcoming_matches.txt",
        selected / "qualification_rules.json",
    )


def _choose_team(competition: Competition, requested: str | None) -> str:
    if requested:
        for team in competition.teams.values():
            if team.name.casefold() == requested.casefold():
                return team.name
        raise ValueError(f"Team '{requested}' is not in the loaded league table.")

    print("Teams:")
    team_names = [team.name for team in competition.teams.values()]
    for index, name in enumerate(team_names, start=1):
        print(f"  {index}. {name}")
    try:
        choice = int(input("Choose a team: ").strip())
        if not 1 <= choice <= len(team_names):
            raise ValueError
        return team_names[choice - 1]
    except (ValueError, IndexError):
        raise ValueError("Invalid team selection.") from None


def _validate_fixtures(fixtures: tuple[Fixture, ...], team: str) -> None:
    team_fixtures = sorted(
        (fixture for fixture in fixtures if fixture.status == "scheduled" and team.casefold() in
         (fixture.home_team.casefold(), fixture.away_team.casefold())),
        key=lambda fixture: matchday_sort_key(fixture.matchday),
    )
    if not team_fixtures:
        raise ValueError(f"No upcoming fixtures found for '{team}'.")


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Create text reports comparing football qualification scenarios."
    )
    parser.add_argument("--competition", help="Competition folder name under --data-dir.")
    parser.add_argument("--data-dir", default="competitions", help="Folder containing competition subfolders.")
    parser.add_argument("--table", help="Path to a standings text/CSV file.")
    parser.add_argument("--fixtures", help="Path to an upcoming fixtures text/CSV file.")
    parser.add_argument("--rules", help="Path to a qualification rules JSON file.")
    parser.add_argument("--team", help="Team name; if omitted, choose interactively.")
    parser.add_argument("--output", default="output", help="Root folder for generated reports.")
    parser.add_argument("--samples", type=int, help="Monte Carlo simulations per selected-team result scenario.")
    parser.add_argument("--seed", type=int, help="Random seed for reproducible results.")
    parser.add_argument("--elo-file", help="Override the local elo_ratings.csv fallback path.")
    parser.add_argument("--elo-aliases", help="Override the manual Elo team-alias JSON path.")
    args = parser.parse_args()

    try:
        table_path, fixtures_path, rules_path = _get_input_paths(args)
        print("Loading competition files...")
        competition = load_competition(table_path, fixtures_path, rules_path)
        team = _choose_team(competition, args.team)
        _validate_fixtures(competition.fixtures, team)
        ratings = load_elo_ratings(
            [stats.name for stats in competition.teams.values()],
            competition.elo,
            Path(rules_path).parent,
            aliases_path=Path(args.elo_aliases) if args.elo_aliases else None,
            local_path=Path(args.elo_file) if args.elo_file else None,
        )
        for warning in ratings.warnings:
            print(f"Warning: {warning}", file=sys.stderr)
        print(f"Analyzing {team} (at most the next two fixtures)...")
        scenarios = analyze_team(
            competition,
            team,
            ratings=ratings,
            samples=args.samples,
            seed=args.seed,
        )
        print(f"Simulation mode: Elo-weighted Monte Carlo ({scenarios[0].simulations:,} runs per scenario)")
        report_dir = write_reports(competition, team, scenarios, ratings, Path(args.output))
        print(f"Reports saved to: {report_dir.resolve()}")
        return 0
    except EloRatingsMissingError as error:
        for warning in error.warnings:
            print(f"Warning: {warning}", file=sys.stderr)
        return 2
    except (OSError, ValueError) as error:
        print(f"Error: {error}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
