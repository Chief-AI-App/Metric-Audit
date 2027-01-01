# Checks, thresholds, and verdict rules

All math in Tiers 2 and 3 is done by `scripts/audit.py`. Thresholds below are defaults. Override them in `~/.metric-agents/rules.md`.

## Rules file

`~/.metric-agents/rules.md` lives outside the repo, so updates never overwrite it. One rule per line, starting with `- `.

Recognized threshold keys:

| Key | Default | Meaning |
| --- | --- | --- |
| `reconciliation_tolerance_pct` | 10 | Gap above this is Worth a Look |
| `reconciliation_do_not_trust_pct` | 25 | Gap above this is Do Not Trust |
| `daily_alignment_tolerance_pct` | 25 | A day's gap may differ from the period gap by this many points |
| `source_lag_do_not_trust_days` | 2 | A source ending more than this many days before the others is Do Not Trust |
| `missing_headline_impact_pct` | 10 | Estimated share of the headline sitting in missing days |
| `driver_coverage_min_pct` | 80 | Dimension coverage below this marks drivers incomplete |
| `drift_threshold_pct` | 15 | Latest week vs prior four-week average |
| `weekday_high_ratio` | 2.0 | Day above this multiple of its weekday median |
| `weekday_low_ratio` | 0.5 | Day below this multiple of its weekday median |
| `pacing_behind_ratio` | 1.2 | Required daily run-rate vs recent daily run-rate |
| `pacing_at_risk_ratio` | 2.0 | Required run-rate above this multiple is at risk of missing |

Goal overrides: `goal`, `goal_period_days`, `goal_start`, `goal_end`, `goal_label`. Command-line flags win over the rules file.

Any other `- ` line is kept as a note (for example a free-text KPI definition or a source-of-truth choice) and printed under "Rules applied from your rules file". The script does not reinterpret free-text notes; the agent reading the skill should follow them when choosing sources and labels.

### Structured definitions

Three keys are read as structured semantic rules. Each takes `<name> = <value>`:

| Rule | Meaning |
| --- | --- |
| `define: <metric> = <definition text>` | What the metric counts |
| `source_of_truth: <metric> = <source>` | Which source decides the metric |
| `alias: <alias_name> = <canonical_metric>` | Another name for a metric |

When any of these are read, the Markdown output adds a `Definitions applied` section listing them, and the JSON output adds a `definitions` object with `definitions`, `sources_of_truth`, and `aliases`. A structured rule without ` = ` is ignored and listed under "Rules applied from your rules file".

Names are matched loosely: case, punctuation, and plurals are ignored, and a source answers to its metric column name and to `<source> <metric>` (for example `deals` and `HubSpot deals`).

Example:

```markdown
- reconciliation_tolerance_pct: 8
- goal: 750
- goal_start: 2026-10-01
- goal_period_days: 92
- Source of truth for new deals: HubSpot deals created
- define: HubSpot deals = Qualified deals created with amount > 0
- source_of_truth: deals = HubSpot
- alias: conversions = HubSpot deals
```

## Date range

- `--to` defaults to the latest date in any input. `--from` defaults to 28 days ending on `--to`.
- The comparison period is the same number of days immediately before `--from`.

## 1. Missing days vs real zeros

For each source, build every calendar day from `--from` to `--to`.

- A day with no row is **missing**.
- A day with a row whose value is 0 is a **real recorded zero**. It is present, not missing. Whether that zero is genuine or a tracking gap is decided by the weekday check.
- A blank metric value on an existing row is counted as present, and noted as a blank, not as a missing day.

Source lag: compare each source's last loaded day on or before `--to` with the latest such day among the sources.

Estimated headline impact: for each missing day, take the median of the same weekday in that source within 35 days, sum those estimates, and divide by observed total plus the estimate.

| Condition | Status |
| --- | --- |
| No missing days, lag of 2 days or less | Passed |
| One or more missing days | Worth a Look |
| Source lag more than 2 days | Do Not Trust |
| More than 2 missing days and estimated headline impact at least 10% | Do Not Trust |

## 2. Cross-source reconciliation

Compare the primary source with each other source over the same dates.

`gap_pct = abs(primary_total - other_total) / max(primary_total, other_total) * 100`

| Condition | Status |
| --- | --- |
| Gap at or below 10% | Passed |
| Gap above 10% and at or below 25% | Worth a Look |
| Gap above 25% | Do Not Trust |
| Either side has no rows in the range | Do Not Trust |

Each reconciliation with a gap above 0 is labeled by what kind of gap it is. The label does not change the status or the verdict.

| Label | When |
| --- | --- |
| `definitional_contradiction` | The two sides count different metrics (for example `HubSpot deals` vs `GA4 conversions`), or both sides measure the same metric but your `define:` rules define each side differently |
| `numeric_discrepancy` | Both sides measure the same metric: the same metric name, names that differ only by case, punctuation, or plural, or names your `alias:` rules map to the same metric |

The Markdown reconciliation line ends with "Definitional contradiction: ..." or "Numeric discrepancy: ...", and the JSON reconciliation check carries `discrepancy_type`, `conflict_type`, and `discrepancy_detail`.

Daily alignment: on days both sources loaded, compute that day's gap the same way. A day is misaligned when its gap differs from the period gap by more than 25 percentage points. This ignores a steady definition difference between sources. If more than 20% of compared days are misaligned, daily alignment is Worth a Look, and the reconciliation status becomes the worse of the totals status and the daily status.

## Conflicts

Conflicts are listed in a `Conflicts` section in Markdown and in the `conflicts` array in JSON, each with a `type`, a `where` (`rules`, `inputs`, `source_of_truth`, or `reconciliation`), and a plain-language `detail`. They are reported, not scored: they never change a check status or the overall verdict.

| Type | When |
| --- | --- |
| `definitional_contradiction` | Two `define:` or two `source_of_truth:` rules for the same metric give different values; a declared `source_of_truth` names a source other than the headline (primary) source; or a reconciliation gap between different metrics or differently defined metrics |
| `structural_duplicate` | Two inputs are the same source and the same metric, loaded twice; one `alias:` is mapped to two different metrics; or the same `define:`, `source_of_truth:`, or `alias:` rule is repeated |
| `near_duplicate` | Two metric names, or two alias names, differ only by case, punctuation, or plural (for example `Deals` and `deal`); or two sources measure the same metric name and their totals differ, which is a numeric discrepancy rather than a definitional one |

## 3. Top-3 driver decomposition

Informational. Uses the first input that has a dimension column.

For each dimension value, `change = current_period_total - prior_period_total`. Rank by absolute change and report the top 3. `share_of_change_pct = change / net_change * 100`. When a share is larger than 100% in absolute value, the Markdown says the driver moved by more than the net change because other values moved the other way.

If the dimension covers less than 80% of the headline total, the breakdown is marked incomplete.

Drivers never raise the overall verdict.

## 4. Silent 4-week drift

Five consecutive 7-day windows ending on `--to`: the latest week and the four weeks before it.

`pct = (latest_week_total - average of the prior four weekly totals) / that average * 100`

Count how many of the four week-over-week changes among those five windows moved in the same direction as `pct`.

Worth a Look when `abs(pct) > 15` and at least 3 of those 4 changes moved in that direction. Otherwise Passed. Not checked when fewer than 35 days of history exist.

Drift is reported and does not raise the overall verdict by itself.

Missing days inside the windows are counted as absent from the sums, and the Markdown notes that the drift figure is understated.

## 5. Weekday anomaly

For each day in the last 7 days ending on `--to`, compare the value with the median of the same weekday over the prior four weeks. Days with no row are skipped here; they belong to the missing-days check. At least two prior same-weekday observations are required. A weekday median of 0 is skipped.

| Condition | Status |
| --- | --- |
| Value is 0 and the weekday median is above 0 | Do Not Trust, until confirmed as a real zero |
| Value above 2x or below 0.5x the weekday median | Worth a Look |
| Otherwise | Passed |

A zero-day Do Not Trust is a trust check and raises the overall verdict.

## 6. Goal pacing

Straight-line pacing, used in Tiers 2 and 3. Tier 1 reports Metric Agents' own pacing instead.

- Goal period: `--goal-start` and `--goal-end`, or `--goal-start` plus `--period-days`, or the calendar quarter containing `--to` when none of those are given.
- `figure_so_far`: sum from goal start through `--to`.
- `expected_so_far = goal * elapsed_days / total_days`.
- `remaining_days = total_days - elapsed_days`.
- `required_per_day = max(goal - figure_so_far, 0) / remaining_days`.
- `recent_per_day`: average per observed day over the last 14 days.

| Condition | Status |
| --- | --- |
| Figure so far at least the goal | Reached |
| No days left and goal not reached | Missed |
| Required per day above 2x the recent daily rate | Behind, at risk of missing |
| Required per day above 1.2x the recent daily rate | Behind |
| Otherwise | On track |

Pacing does not raise the overall verdict.

## Overall verdict

The overall verdict is the worst status among:

- missing days and source lag, for every source
- reconciliation, including daily alignment
- weekday anomalies

Passed < Worth a Look < Do Not Trust.
