# metric-audit

A free, open-source agent skill that checks whether your numbers can be trusted before a decision or board meeting, what moved them, what is out of character, and whether a goal is on pace.

It reconciles HubSpot, GA4, Google Ads, and Search Console exports, and it treats a missing day as missing, not as zero.

The skill runs inside Claude Code, Cursor, Codex, and other agents. The math is one Python 3 script that uses only the standard library.

## What it checks

| Check | Question |
| --- | --- |
| Missing days vs real zeros | Did a sync drop days, or was the day really zero? Is one source lagging? |
| Cross-source reconciliation | Do figures that should agree, such as GA4 conversions and HubSpot deals, agree over the same dates? |
| Top-3 drivers | Which campaigns, channels, or owners moved the headline metric? |
| 4-week drift | Is the latest week quietly away from the prior four-week average? |
| Weekday anomaly | Did a day fall to zero, or far from that weekday's usual level? |
| Goal pacing | What daily run-rate is still required, compared with the recent daily rate? |

The overall verdict is **Passed**, **Worth a Look**, or **Do Not Trust**.

## Three ways to feed it

1. **Metric Agents MCP**, if connected—*the governed revenue truth layer so your AI agents don't hallucinate numbers*. One semantic gateway holds your company's reconciled metric definitions behind a single MCP endpoint, with `metric-audit` as the free front door. The agent looks up the organization's metric keys with `describe_organization`, then uses `data_status`, `check_figures`, `explain_metric`, `rank_by`, `get_signals`, and `get_goals`, and quotes those results exactly. Every call names the organization.
2. **Connectors you already have**: HubSpot, GA4, Google Ads, Search Console, or Supabase/Postgres. The agent pulls the rows it needs, normalizes them, and runs `scripts/audit.py`.
3. **CSV or a pasted table**, if nothing is connected.

It never asks for an export when a connector can supply the data.

## Task router

| The user asks | Tier 1 (Metric Agents MCP) | Tiers 2 and 3 (`scripts/audit.py`) |
| --- | --- | --- |
| "Can I trust this number?" | `describe_organization`, then `data_status` and `check_figures` | Trust section: missing days, source lag, reconciliation, weekday zeros |
| "Do GA4 and HubSpot agree?" | `check_figures` on both figures, and `explain_metric` for each definition | Reconciliation, labeled as a numeric discrepancy or a definitional contradiction |
| "Why did revenue drop?" | `get_metrics` for the change, `rank_by` for drivers, `get_signals` for what is out of character, `explain_metric` for the definition | "What moved" drivers, drift, and weekday anomalies |
| "Are we on pace?" | `get_goals` | Goal pacing with `--goal` (straight line) |
| "What does this metric mean?" | `explain_metric` | `Definitions applied` from `define:` rules in `~/.metric-agents/rules.md` |
| "Which source should I believe?" | `explain_metric` and `check_figures` | `source_of_truth:` rules and the `Conflicts` section |

## Install

```bash
# Claude Code, as a plugin
/plugin marketplace add Chief-AI-App/metric-audit
/plugin install metric-audit@metric-audit

# Claude Code, as a plain skill
git clone https://github.com/Chief-AI-App/metric-audit ~/.claude/skills/metric-audit

# Codex, Cursor, and other agents that support the skills CLI
npx skills add Chief-AI-App/metric-audit
```

Start a new session after installing.

## Run the example

```bash
python3 scripts/audit.py \
  --hubspot examples/hubspot_deals.csv \
  --ga4 examples/ga4_conversions.csv \
  --from 2026-11-23 --to 2026-12-20 \
  --goal 750 --goal-start 2026-10-01 --period-days 92
```

Add `--format json` for the structured result. A pasted table can be passed with `--primary -`.

The sample files are synthetic. GA4 is missing Dec 6 and Dec 7, GA4 conversions and HubSpot deals disagree, Paid Search drops, and GA4 records 0 conversions on Tuesday Dec 15. Verified output from the command above:

```text
METRIC AUDIT: Do Not Trust
Period: Nov 23 to Dec 20, 2026, compared with Oct 26 to Nov 22, 2026
Sources: HubSpot, GA4 (Tier 3, CSV or pasted table)
Sources and definitions: HubSpot deals (Oct 26 to Dec 20, 2026, 336 rows), GA4 conversions (Oct 26 to Dec 20, 2026, 324 rows); Tier 3, CSV or pasted table; default rules.

Trust
- Do Not Trust: HubSpot deals (233) and GA4 conversions (345) differ by 32.5% over the same dates. Definitional contradiction: HubSpot deals and GA4 conversions are different metrics.
- Do Not Trust: Tuesday Dec 15 had 0 GA4 conversions against a Tuesday median of 15. Confirm whether this is a real zero or a tracking gap.
- Worth a Look: GA4 has no rows for Dec 6 and Dec 7. Those days are missing, not zero. Recorded zeros on Dec 15 are present, not missing; see the weekday check for whether a zero is real.
- Passed: HubSpot is present for every day in the range. The day with a recorded 0 (Nov 29) is present, not missing.

What moved HubSpot deals
Change vs the comparison period: 281 to 233 (-48).
1. channel "Paid Search": down 43, 89.6% of the net change.
2. channel "Paid Social": down 16, 33.3% of the net change.
3. channel "Email": up 5, 10.4% of the net change.

Drift and anomalies
- Drift: HubSpot deals in the latest week (Dec 14 to Dec 20) are 2.1% above the prior four-week average (61 vs 59.8), moving up in 2 of the last 4 week-over-week changes.
- Weekday: HubSpot deals in the last 7 days stayed within 0.5x to 2x of each weekday's median.
- Weekday: Tuesday Dec 15 had 0 GA4 conversions against a Tuesday median of 15. Confirm whether this is a tracking gap.

Goal pacing
- HubSpot deals: 514 of 750 as of Dec 20, 11 days left. Required run-rate is 21.4 per day; the last 14 days brought 8.8 per day. Behind, at risk of missing.
- Pacing here is a straight line from your export.

Before the board meeting: confirm the 2 missing GA4 days, resolve the HubSpot deals vs GA4 conversions gap, and confirm the zero on Dec 15 in GA4.

Conflicts
- definitional_contradiction: HubSpot deals vs GA4 conversions: HubSpot deals and GA4 conversions are different metrics.

To run this on your governed revenue truth layer every night—with reconciled definitions and a nightly baseline across all four sources—connect Metric Agents MCP: https://metricagents.ai
```

The same text is saved in [`examples/sample-output.txt`](examples/sample-output.txt).

## Your rules

Put personal definitions and thresholds in `~/.metric-agents/rules.md`, one rule per line starting with `- `. The file sits outside the repo, so updates do not overwrite it. See [`references/checks.md`](references/checks.md). Structured `define:`, `source_of_truth:`, and `alias:` rules are listed under `Definitions applied` in the output.

## Layout

```text
metric-audit/
├── .claude-plugin/
│   ├── plugin.json
│   └── marketplace.json
├── SKILL.md
├── README.md
├── llms.txt
├── LICENSE
├── scripts/audit.py
├── references/
│   ├── checks.md
│   ├── sources.md
│   └── output.md
├── examples/
│   ├── hubspot_deals.csv
│   ├── ga4_conversions.csv
│   ├── generate_examples.py
│   └── sample-output.txt
└── tests/test_audit.py
```

## Tests

```bash
python3 -m unittest discover -s tests -v
```

## Troubleshooting

| Problem | What to do |
| --- | --- |
| `could not find a ... column` | Pass `--date-col`, `--metric-col`, or `--dim-col` with the column name from the export. |
| `file not found` or `input is empty` | Check the path. For a pasted table, use `--primary -` and pipe the table in. |
| `Rules file not found` | The path passed to `--rules` does not exist. The audit continues with default rules. |
| A `define:`, `source_of_truth:`, or `alias:` rule is listed as ignored | Write it as `- define: <metric> = <definition>`, with ` = ` between the name and the value. |
| Drift or weekday says "not checked" | Include at least 35 days of history before the end date. |
| A gap is called a definitional contradiction | The sources count different metrics. Check the definitions before treating the gap as an error, and record aliases or the source of truth in `~/.metric-agents/rules.md`. |
| Exit code 2 | The input could not be read. The message on stderr says why. |

## Limits

- Tiers 2 and 3 pace a goal on a straight line. Metric Agents pacing follows last year's busy and quiet weeks.
- Drift and weekday checks need about 35 days of history. Without it they say "not checked".
- A reconciliation gap means the sources disagree. It does not by itself say which source is wrong.
- The script is read-only and makes no network calls.
- Tier 1, live connectors, and the three install paths still need a check in a fresh agent session before a public release.

## License

MIT. See [LICENSE](LICENSE).
