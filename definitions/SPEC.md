# Open metric definitions — format

This folder is the **open** sample metric catalog for Metric Agents free skills. It mirrors the *shape* of Metric Agents' product metric definitions (keys, formulas, sources) without any organization's data, terms, or credentials. Alignment is pinned only by `analytics_pin.commit` on `Chief-AI-App/analytics`.

## File

`catalog.json` is a JSON document:

| Field | Type | Meaning |
| --- | --- | --- |
| `format` | string | Always `metric-agents.open-catalog` |
| `version` | number | Catalog schema version (integer) |
| `analytics_pin` | object | `{ "repo", "commit", "note" }` — which analytics revision these formulas were read from |
| `about` | string | Human summary |
| `metrics` | array | Metric entries (see below) |

### Metric entry

| Field | Required | Meaning |
| --- | --- | --- |
| `key` | yes | Stable id (same as analytics when possible) |
| `label` | yes | Display name; `{Created}` / `{Won}` / `{site}` are placeholders for an account's words |
| `category` | yes | `traffic` \| `search` \| `funnel` \| `advertising` \| `sales` |
| `sources` | yes | Subset of the public data-source labels: `ga4`, `hubspot`, `google-ads`, `search-console` |
| `format` | yes | `number` \| `currency` \| `currency2` \| `percent1` \| `percent2` \| `decimal1` \| `decimal2` \| `ratio` \| `days` \| `duration` |
| `higher_is_better` | yes | `true` \| `false` \| `null` |
| `kind` | yes | `base` \| `derived` |
| `formula` | no | Human formula for derived metrics; null for base facts |
| `inputs` | no | Input keys for derived metrics |
| `description` | yes | What it counts; what it is not |
| `zero_means` | yes | How to read a recorded zero |

No figures, org ids, site ids, emails, or customer names belong in this file.

## Sync with analytics

See `SYNC.md`. **No silent drift:** the open catalog must either be generated from analytics or checked against a pinned analytics commit.

## Examples

Worked board-pack style notes (still no client data): `examples/`.
