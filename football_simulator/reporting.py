from __future__ import annotations

import re
from pathlib import Path

from football_simulator.models import (
    Competition,
    EloData,
    FixtureOutcomeSummary,
    Outcome,
    Scenario,
    TeamResult,
)
from football_simulator.predictions import league_goal_baseline


_OUTCOME_ORDER = (Outcome.HOME_WIN, Outcome.DRAW, Outcome.AWAY_WIN)


def _scenario_name(results: tuple[TeamResult, ...]) -> str:
    return "_".join(result.value for result in results)


def _safe_folder_name(team: str) -> str:
    return re.sub(r"[^A-Za-z0-9._-]+", "_", team).strip("._-") or "team"


def _percent(value: float | None) -> str:
    return "n/a" if value is None else f"{value:.1%}"


def _format_impact(value: float | None) -> str:
    return "n/a" if value is None else f"{value:+.1f}"


def _range(value: tuple[int, int]) -> str:
    return str(value[0]) if value[0] == value[1] else f"{value[0]} to {value[1]}"


def _score_distribution(counts: dict[tuple[int, int], int], total: int) -> str:
    most_common = sorted(counts.items(), key=lambda item: (-item[1], item[0]))[:6]
    return ", ".join(
        f"{home}-{away} ({count / total:.1%})"
        for (home, away), count in most_common
    )


def _fixture_result(
    result: Outcome,
    outcome_summary: FixtureOutcomeSummary,
    selected_fixture: bool,
) -> str:
    probability = _percent(outcome_summary.model_probability)
    label = {
        Outcome.HOME_WIN: "Home win",
        Outcome.DRAW: "Draw",
        Outcome.AWAY_WIN: "Away win",
    }[result]
    if selected_fixture:
        return f"{label}: {probability} (forced scenario)"
    return (
        f"{label}: {probability}; "
        f"qualify {_percent(outcome_summary.qualification_probability)}; "
        f"impact {_format_impact(outcome_summary.impact_score)}"
    )


def _fixture_impact_extremes(scenario: Scenario) -> tuple[str, str]:
    scored = [
        (outcome_summary.impact_score, fixture.fixture, outcome)
        for fixture in scenario.fixtures
        if fixture.fixture not in {selected.fixture for selected in scenario.selected_fixtures}
        for outcome, outcome_summary in fixture.outcomes.items()
        if outcome_summary.impact_score is not None
    ]
    if not scored:
        return "No non-selected fixtures to compare.", "No non-selected fixtures to compare."
    if all(score == 0 for score, _, _ in scored):
        message = "No result changes the estimated qualification probability."
        return message, message
    most_helpful = max(scored, key=lambda row: row[0])
    most_harmful = min(scored, key=lambda row: row[0])
    return (
        f"{most_helpful[1].home_team} vs {most_helpful[1].away_team}: "
        f"{most_helpful[2].short_name} ({most_helpful[0]:+.1f})",
        f"{most_harmful[1].home_team} vs {most_harmful[1].away_team}: "
        f"{most_harmful[2].short_name} ({most_harmful[0]:+.1f})",
    )


def _build_report(
    competition: Competition,
    team: str,
    scenario: Scenario,
    ratings: EloData,
) -> str:
    selected_key = team.casefold()
    selected_fixtures = {item.fixture for item in scenario.selected_fixtures}
    probability_qualifies = scenario.qualifying / scenario.simulations
    helpful, harmful = _fixture_impact_extremes(scenario)
    lines = [
        f"Qualification scenario: {' + '.join(result.value for result in scenario.selected_results)}",
        "=" * 92,
        "",
        f"Selected team: {team}",
        f"Selected team Elo: {ratings.ratings[selected_key]:.1f} "
        f"({ratings.sources[selected_key]})",
        f"Elo ratings date: {ratings.rating_date}",
        f"Elo source: {ratings.source}",
        f"Competition files: {competition.table_path}, {competition.fixtures_path}",
        "",
        "SIMULATION SUMMARY",
        "-" * 92,
        "Mode: Elo-weighted Poisson Monte Carlo (estimates, not guarantees)",
        f"Simulations: {scenario.simulations:,}",
        f"Probability of qualifying: {_percent(probability_qualifies)}",
        f"Probability of elimination: {_percent(1.0 - probability_qualifies)}",
        f"Average final position: {scenario.average_position:.2f} of {len(competition.teams)}",
        f"Most common positions: "
        + ", ".join(
            f"{position} ({count / scenario.simulations:.1%})"
            for position, count in sorted(
                scenario.position_counts.items(),
                key=lambda row: (-row[1], row[0]),
            )[:5]
        ),
        "",
        "FORCED SELECTED-TEAM RESULTS",
        "-" * 92,
    ]
    for selected in scenario.selected_fixtures:
        opponent = (
            selected.fixture.away_team
            if selected.fixture.home_team.casefold() == selected_key
            else selected.fixture.home_team
        )
        opponent_key = opponent.casefold()
        lines.extend([
            f"Matchday {selected.fixture.matchday}: "
            f"{selected.fixture.home_team} vs {selected.fixture.away_team}",
            f"  Assumed result: {selected.assumed_result.value}",
            f"  Elo: {selected.fixture.home_team} {selected.home_elo:.1f} "
            f"vs {selected.fixture.away_team} {selected.away_elo:.1f}",
            f"  Expected goals: {selected.expected_home_goals:.2f}-"
            f"{selected.expected_away_goals:.2f}",
            f"  Opponent rating/source: {ratings.ratings[opponent_key]:.1f} "
            f"({ratings.sources[opponent_key]})",
            f"  Most sampled scorelines: "
            f"{_score_distribution(selected.scoreline_counts, scenario.simulations)}",
        ])
    lines.extend([
        "",
        "SELECTED TEAM'S FINAL POINTS AND GOAL STAT DISTRIBUTIONS",
        "-" * 92,
    ])
    for stat, label in (
        ("points", "Points"),
        ("goals_for", "Goals for (GF)"),
        ("goals_against", "Goals against (GA)"),
        ("goal_difference", "Goal difference (GD)"),
    ):
        distribution = scenario.selected_stat_distributions[stat]
        lines.append(
            f"{label}: "
            + ", ".join(
                f"{value}: {count / scenario.simulations:.1%}"
                for value, count in sorted(distribution.items())
            )
        )
    lines.extend([
        "",
        "PROJECTED TABLE RANGES",
        "-" * 92,
        f"{'Team':<22} {'Elo':>8} {'Positions':<14} {'Points':<11} "
        f"{'GF':<9} {'GA':<9} {'GD':<9}",
        "-" * 92,
    ])
    for projection in scenario.teams:
        positions = sorted(projection.position_counts)
        position_range = (
            str(positions[0]) if len(positions) == 1
            else f"{positions[0]}-{positions[-1]}"
        )
        key = projection.team.casefold()
        lines.append(
            f"{projection.team:<22} {ratings.ratings[key]:>8.1f} "
            f"{position_range:<14} "
            f"{_range(projection.points_range):<11} "
            f"{_range(projection.goals_for_range):<9} "
            f"{_range(projection.goals_against_range):<9} "
            f"{_range(projection.goal_difference_range)}"
        )
    lines.append("Per-team rating sources:")
    lines.extend(
        f"  {projection.team}: {ratings.sources[projection.team.casefold()]}"
        for projection in scenario.teams
    )
    lines.extend([
        "",
        "ALL FIXTURES ON THE RELEVANT MATCHDAYS",
        "-" * 92,
        "Match probabilities come from the Elo-adjusted scoreline model. "
        "Qualification rates are conditional Monte Carlo estimates.",
        "Impact score = 10 x (qualification probability given that result - "
        "the overall qualification probability in this scenario), "
        "so +1.0 is a 10 percentage-point improvement.",
        "",
    ])
    for summary in scenario.fixtures:
        fixture = summary.fixture
        lines.extend([
            f"Matchday {fixture.matchday}: {fixture.home_team} vs {fixture.away_team}",
            f"  Elo: {fixture.home_team} {summary.home_elo:.1f} "
            f"vs {fixture.away_team} {summary.away_elo:.1f}",
            f"  Expected goals: {summary.expected_home_goals:.2f}-"
            f"{summary.expected_away_goals:.2f}",
        ])
        for outcome in _OUTCOME_ORDER:
            lines.append(
                "  " + _fixture_result(
                    outcome,
                    summary.outcomes[outcome],
                    fixture in selected_fixtures,
                )
            )
        lines.append("")

    lines.extend([
        "MOST HELPFUL / HARMFUL OTHER-MATCH RESULTS",
        "-" * 92,
        f"Most helpful for qualification: {helpful}",
        f"Most harmful for qualification: {harmful}",
        "",
        "MODEL AND ASSUMPTIONS",
        "-" * 92,
        f"Home advantage: {competition.simulation.home_advantage_elo:.1f} Elo points.",
        f"Goals baseline: {league_goal_baseline(competition):.2f} per team per match "
        "(estimated from current table GF / team appearances).",
        f"Poisson scoreline cap: 0-{competition.simulation.max_goals_per_team} goals per team.",
        "Elo-adjusted scoring rates: lambda_home = baseline * exp((Elo_home - Elo_away + "
        "home_advantage) / 800); lambda_away uses the negative exponent. Independent Poisson "
        "goal counts are truncated to the configured cap and renormalized.",
        "Forced W/D/L scorelines are sampled from the model's scoreline probabilities "
        "conditional on that result.",
        "Outcome impact is a qualification-probability change, not the match-result probability.",
        "Ratings are used only to sample results; league positions still depend on points and configured tiebreakers.",
    ])
    if ratings.warnings:
        lines.extend(["", "RATING WARNINGS", "-" * 92])
        lines.extend(f"- {warning}" for warning in ratings.warnings)
    if scenario.limitations:
        lines.extend(["", "LIMITATIONS", "-" * 92])
        lines.extend(f"- {limitation}" for limitation in scenario.limitations)
    lines.extend([
        "",
        "These model-based frequencies depend on the rating source, score model, goal cap, and sample size. "
        "They are estimates, not certainties or statistically calibrated forecasts.",
        "",
    ])
    return "\n".join(lines)


def write_reports(
    competition: Competition,
    team: str,
    scenarios: tuple[Scenario, ...],
    ratings: EloData,
    output_root: Path,
) -> Path:
    report_dir = output_root / _safe_folder_name(team)
    report_dir.mkdir(parents=True, exist_ok=True)
    for scenario in scenarios:
        name = _scenario_name(scenario.selected_results)
        (report_dir / f"{name}.txt").write_text(
            _build_report(competition, team, scenario, ratings),
            encoding="utf-8",
        )
    return report_dir
