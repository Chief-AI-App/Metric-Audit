# Keeping open definitions in sync with analytics

## Problem

Metric Agents' real catalog lives in private `Chief-AI-App/analytics` (`src/analytics/core/metric-catalog.ts`, `deal-metrics.ts`, `google-ads-metrics.ts`, `search-metrics.ts`, …). This public repo ships a **subset** for agents that only have CSV exports or raw connectors. If the two drift, free skills teach the wrong formulas.

## Recommendation (analytics owns the source of truth)

1. **Generate** the open subset from analytics (a small export of key, label, category, sources, format, formula, description for an allowlisted set of keys), committed here as `definitions/catalog.json`.
2. **Pin** the analytics commit in `catalog.json` → `analytics_pin.commit`.
3. **CI in analytics** (proposed; not in this PR): on changes to metric-catalog / deal-metrics / google-ads-metrics / search-metrics, fail if the allowlisted keys' formulas/descriptions disagree with the pinned Metric-Audit `catalog.json` **or** bump the pin and open a Metric-Audit PR with a regenerated file.
4. **CI in Metric-Audit** (implemented here): `scripts/check_definitions.py` validates schema, required keys, and formula fingerprints so a bad edit cannot merge quietly.

Preferred long-term: one generated source, two consumers (hosted app + this file). Until generation is automated, treat `catalog.json` as hand-curated from a pinned analytics commit and require the pin note in every catalog PR.

## This repo's check

```bash
python3 scripts/check_definitions.py
```

Exit code 0 only when `definitions/catalog.json` matches `SPEC.md` and the expected formula fingerprints in `scripts/definition_fingerprints.json`.

## What stays closed

Per-organization governed definitions, connectors, approvals, monitoring, and live MCP skills remain hosted. The open file is educational and for offline `metric-audit` / `define-a-metric` use, not a replacement for an org's source of truth.
