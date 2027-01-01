# Metric Agents — free skills (open core)

Open-source agent skills that check whether your numbers can be trusted, help you write metric definitions, and reconcile HubSpot against GA4 — without requiring the hosted product.

MIT licensed. **No telemetry by default.** Network behavior is documented in [NETWORK.md](NETWORK.md).

## Open vs hosted

| Open in this repo | Hosted (Metric Agents) |
| --- | --- |
| Skill playbooks (`metric-audit`, `define-a-metric`, `reconcile-hubspot-ga4`) | MCP gateway with live tools |
| Deterministic `audit.py` checks on CSV / connector exports | Connectors that keep sources loaded |
| Sample metric definitions (`definitions/`) | Each org's governed definitions and approvals |
| Local rules file `~/.metric-agents/rules.md` | Nightly monitoring, signals, goals with busy/quiet weeks |

The free skills are the front door. The governed revenue truth layer — one semantic gateway per organization — stays hosted: https://metricagents.ai

## Skills

| Skill | Use when |
| --- | --- |
| [`metric-audit`](skills/metric-audit/SKILL.md) | Can I trust this number? What moved? Are we on pace? |
| [`define-a-metric`](skills/define-a-metric/SKILL.md) | What should CAC / ROAS / win rate / pipeline mean? |
| [`reconcile-hubspot-ga4`](skills/reconcile-hubspot-ga4/SKILL.md) | Why don't CRM and GA4/Ads agree? |

`metric-audit` still supports three data tiers: Metric Agents MCP (if connected), existing raw connectors, or CSV / pasted tables. The math for tiers 2 and 3 is one Python 3 script (standard library only).

## Install

Skills are installable **individually** and **pinnable to a commit**.

### One skill, pinned (any agent via skills CLI)

```bash
npx skills@latest add https://github.com/Chief-AI-App/Metric-Audit/tree/<full-sha>/skills/metric-audit --copy
npx skills@latest add https://github.com/Chief-AI-App/Metric-Audit/tree/<full-sha>/skills/define-a-metric --copy
npx skills@latest add https://github.com/Chief-AI-App/Metric-Audit/tree/<full-sha>/skills/reconcile-hubspot-ga4 --copy
```

Replace `<full-sha>` with a commit from this repository. A lockfile from the installer records the commit.

### Whole plugin (Claude Code)

```bash
/plugin marketplace add Chief-AI-App/Metric-Audit
/plugin install metric-agents-free@metric-agents
```

Or clone:

```bash
git clone https://github.com/Chief-AI-App/Metric-Audit ~/.claude/skills/metric-agents-free
```

### Codex / other hosts

```bash
npx skills@latest add Chief-AI-App/Metric-Audit
```

Start a new session after installing.

## Open metric definitions

[`definitions/`](definitions/) holds a documented catalog format ([SPEC.md](definitions/SPEC.md)) and [`catalog.json`](definitions/catalog.json): pipeline, CAC, ROAS, win rate, cost per lead, and related HubSpot / GA4 / Google Ads / Search Console metrics, aligned with Metric Agents' analytics catalog (pinned commit in the file). **No client data.**

Stay in sync: [definitions/SYNC.md](definitions/SYNC.md). This repo CI runs:

```bash
python3 scripts/check_definitions.py
```

## Run the audit example

```bash
python3 skills/metric-audit/scripts/audit.py \
  --hubspot skills/metric-audit/examples/hubspot_deals.csv \
  --ga4 skills/metric-audit/examples/ga4_conversions.csv \
  --from 2026-11-23 --to 2026-12-20 \
  --goal 750 --goal-start 2026-10-01 --period-days 92
```

Sample files are synthetic. Verified output: [`skills/metric-audit/examples/sample-output.txt`](skills/metric-audit/examples/sample-output.txt).

## Layout

```text
Metric-Audit/
├── .claude-plugin/          # optional Claude Code plugin + marketplace
├── NETWORK.md
├── LICENSE                  # MIT
├── definitions/             # open sample metric catalog + sync notes
├── scripts/check_definitions.py
└── skills/
    ├── metric-audit/
    ├── define-a-metric/
    └── reconcile-hubspot-ga4/
```

## Tests

```bash
python3 -m unittest discover -s skills/metric-audit/tests -v
python3 scripts/check_definitions.py
```

## License

MIT. See [LICENSE](LICENSE).
