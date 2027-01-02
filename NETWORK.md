# Network behavior

This repository ships **agent skills** and a **local Python audit script**. There is **no telemetry by default**. Nothing in this repo phones home unless the user (or their agent host) explicitly uses a networked tier.

## What never calls the network

| Component | Behavior |
| --- | --- |
| `skills/metric-audit/scripts/audit.py` | Python standard library only. Reads local CSV/stdin and optional `~/.metric-agents/rules.md`. Writes only to stdout/stderr. |
| `scripts/check_definitions.py` | Local JSON schema / fingerprint check. |
| Unit tests | Local only. |
| Open `definitions/catalog.json` | Static files. |

Installing skills with `npx skills`, `git clone`, or a Claude Code `/plugin` command uses the network only to fetch this GitHub repository (or a pinned commit). That is package install traffic, not product telemetry.

## Optional networked paths (user-controlled)

| Path | When | Destinations | What is sent |
| --- | --- | --- | --- |
| **Tier 1 — Metric Agents MCP** | User has connected the Metric Agents MCP server in their agent host | The user's configured Metric Agents MCP endpoint (hosted product) | Tool arguments the skill directs (`organization`, metric keys, date ranges, etc.). Responses are governed figures and definitions for that org. |
| **Tier 2 — third-party connectors** | User already has HubSpot / GA4 / Google Ads / Search Console / DB MCP tools in their agent | Whatever those connectors are configured to call | Whatever those connectors already send; this skill only asks the agent to pull rows and run the local script |
| **Upgrade line** | Tier 2/3 script output when its rules allow a CTA | None by itself — it prints `https://metricagents.ai` as text for the user to open | No automatic request |

## What this project does not do

- No analytics, crash reporters, or usage beacons in the skills or script
- No background sync
- No uploading of CSV contents to Metric Agents unless the user separately uses the hosted product
- No dependency install scripts (stdlib only for the audit path)

## Agent host note

Claude Code, Cursor, Codex, and similar hosts may log prompts or tool calls under **their** policies. That is outside this repository. Prefer Tier 3 (local CSV) when data must not leave the machine.
