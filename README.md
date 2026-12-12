# Football League Qualification Simulator

A dependency-free Python CLI that models Elo-weighted scorelines for every scheduled fixture on the matchdays containing a selected team's next one or two fixtures. It updates the whole league table and writes a detailed `.txt` report for each selected-team W/D/L combination.

## Run

Python 3.10 or later:

```text
python main.py
python main.py --competition uefa_europa_league_2026_27 --team "Levski Sofia"
python main.py --competition uefa_conference_league_2026_27 --team "CSKA Sofia"
python main.py --competition sample_competition --team "Blue United" --samples 20000 --seed 123
```

Reports are written under `output/<Team_Name>/`, with files such as `WIN_WIN.txt`. Successful terminal output is limited to loading/analysis status, warnings, and the report destination. For custom inputs, use `--table`, `--fixtures`, and `--rules` together. `--elo-file` and `--elo-aliases` can override the competition's local Elo fallback and alias paths.

The included Conference League data is a snapshot after Matchday 5 (10 December 2026). CSKA Sofia's next fixture is against Thun on Matchday 6, scheduled for 17 December 2026. Like the Europa League data, these standings and fixtures are local files and must be refreshed manually. Sources: [UEFA fixtures and results](https://www.uefa.com/uefaconferenceleague/news/02a8-2174cb200f25-b94693ddff4e-1000--202627-conference-league-all-league-phase-fixtures/) and [Conference League standings](https://www.skysports.com/football/kups-kuopio-vs-cska-sofia/table/6634812398833636232).

## ClubElo ratings

At the start of each analysis, the program retrieves the **full current public ranking page** from [ClubElo Ranking](https://clubelo.com/Ranking). It reads the ranking data embedded in the page itself; it does not depend on the older CSV endpoint. The page's ranking date and the resolved rating source are included in each report. No request is made per fixture or per simulation.

Downloaded data is cached beside the competition rules file for seven days by default. When the cache expires, the program attempts a refresh. If the site is unavailable, it uses an existing stale cache; if no cache is available, it falls back to the local ratings CSV. The cache file is ignored by Git.

Names are matched exactly after case, punctuation, and common accent normalization. **There is no fuzzy name matching.** Add known differences in the competition's `elo_aliases.json`, mapping the exact competition team name to ClubElo's display name or unique club URL slug:

```json
{
  "AC Milan": "Milan",
  "Levski Sofia": "Levski"
}
```

The included Europa League example contains explicit aliases for names that differ on the ranking page. If a team still has no unambiguous match, analysis stops and lists the unresolved teams. Add an alias, provide a local rating, or configure an explicit fallback:

```json
"elo": {
  "fallback_rating": 1500
}
```

A fallback is never applied silently: reports identify the affected clubs and state the limitation.

When online ratings are unavailable, `elo_ratings.csv` can supply ratings:

```csv
team,elo,date
Levski,1576,2026-12-12
Milan,1844,2026-12-12
```

`date` is optional. The sample competition's CSV values are illustrative placeholders, not actual ClubElo ratings. A live/cache value takes precedence over a local value when both resolve to the same team.

## Match prediction model

The program estimates each team's goals-per-match baseline from the current standings:

```text
baseline goals = total goals for / total team appearances
```

If the table has no played matches, `default_goals_per_team` is used (default 1.35). Elo affects scoring rates using the home team's Elo, away team's Elo, and configurable home advantage:

```text
difference = home Elo - away Elo + home_advantage_elo
lambda_home = baseline * exp(difference / 800)
lambda_away = baseline * exp(-difference / 800)
```

Each side's goals are sampled independently from a Poisson distribution with the corresponding expected goals. The allowed scorelines run from 0 to `max_goals_per_team` (default 8) for each side; the probabilities are truncated to that range and renormalized to sum to one. The selected team's forced W/D/L scenarios sample only scorelines compatible with that result, weighted by the same model probabilities.

This is a configurable, transparent approximation, not a statistically calibrated forecast. It uses Elo as a strength signal and a league-level scoring baseline; it does not fit attack/defence strengths, estimate a Dixon-Coles correction, or account for player availability. Elo influences match sampling only, never league points or ranking directly.

## Full-league Monte Carlo

The default is 10,000 Monte Carlo runs for each selected-team W/D/L combination; set `monte_carlo_samples`, `--samples`, or `--seed` to change the run count or make the sampling repeatable.

For each run, the simulator starts from a fresh copy of the input standings, forces scorelines for the selected team's chosen results, samples scorelines for **every other scheduled match on those matchdays**, updates all involved teams' W/D/L, points, GF, GA, and GD, then ranks the entire table by points, GD, and configured tiebreakers. Only the next one or two scheduled selected-team fixtures are considered. Fixtures marked `played` or `postponed` are excluded; played results must already be reflected in the input table.

These are probability-weighted simulations, not exhaustive enumeration. Qualification/elimination rates and position/stat distributions are Monte Carlo estimates; the random seed provides reproducibility but does not make them guarantees.

## Qualification and simulation configuration

Each competition folder contains `league_table.txt`, `upcoming_matches.txt`, and `qualification_rules.json`. Position bands must be contiguous and the final band's `end` must be `null`.

```json
{
  "phases": [
    {"name": "Direct", "start": 1, "end": 8, "qualifies": true},
    {"name": "Playoffs", "start": 9, "end": 24, "qualifies": true},
    {"name": "Eliminated", "start": 25, "end": null, "qualifies": false}
  ],
  "tiebreakers": ["goals_for", "head_to_head"],
  "simulation": {
    "max_goals_per_team": 8,
    "monte_carlo_samples": 10000,
    "random_seed": 42,
    "home_advantage_elo": 65,
    "default_goals_per_team": 1.35
  },
  "elo": {
    "ranking_url": "https://clubelo.com/Ranking",
    "cache_file": "clubelo_ratings_cache.json",
    "local_file": "elo_ratings.csv",
    "aliases_file": "elo_aliases.json",
    "refresh_days": 7,
    "fallback_rating": null
  }
}
```

Goal difference is always the primary tiebreaker after points. Supported additional tiebreakers are `goals_for`, `goals_against`, `wins`, and `head_to_head`. Head-to-head results are not supplied, so if a tie reaches that rule the report identifies the limitation and uses a deterministic team-name fallback.

The table requires `team,matches_played,wins,draws,losses,goals_for,goals_against,points`; `goal_difference` is optional and is calculated from GF minus GA when missing. Input aliases and comma/semicolon/tab/pipe-delimited text remain supported.

For each other fixture, reports show Elo-based home/draw/away probabilities and estimated qualification rates conditioned on each result. The signed impact score is:

```text
10 * (qualification probability given that result - scenario's overall qualification probability)
```

It ranges from -10 to +10; +1.0 is a ten-percentage-point improvement. This is a different metric from match-result probability. The selected team's own results are forced in each report, so counterfactual qualification impacts for those selected fixtures are shown as unavailable.

## Tests

```text
python -m unittest discover -s tests -v
```
