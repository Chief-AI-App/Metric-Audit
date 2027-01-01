---
name: reconcile-hubspot-ga4
argument-hint: "[period] [CRM metric] [GA4 or Ads metric]"
description: >
  Reconciles HubSpot (CRM) counts against GA4 or Google Ads for leads, conversions, or outcomes.
  Starts from freshness, compares like with like, classifies the gap, and never guesses a cause.
  Works with Metric Agents MCP when connected, or with CSV / existing connectors via metric-audit's audit script.
---

# Reconcile HubSpot and GA4

Work a cross-source reconciliation: CRM against GA4 or Google Ads. Freshness first, then figures, then where the gap sits. Never invent a metric key or guess a cause. `SKILL_DIR` is this folder.

## When to use

- "Do HubSpot and GA4 agree?"
- "Why don't leads match conversions / key events?"
- "CRM vs Google Ads conversion gap"
- Board prep when two dashboards disagree

## Process

### A. Metric Agents MCP connected

Follow the same cross-source path the hosted product uses (no invented keys):

1. **Freshness.** Call `data_status`. Say `waitingOn` and `loadedThrough` as given. A waiting figure is unknown, not zero. If CRM is waiting, compare only GA4 vs Ads and say CRM unlocks later.
2. **Validate.** Call `check_figures` on each side you will compare so a receipt fault is not mistaken for a business gap.
3. **Compare.** Call `get_metrics` for the org's own CRM lead/outcome keys beside GA4 key-event keys and Ads reconciliation keys (only keys `describe_organization` lists). Say which dates every figure is for.
4. **Locate.** `rank_by` with compare so each row carries its change. `get_annotations` and `get_signals` around the days the gap opened. Annotations are data, not the reason by themselves.
5. **Classify.** See classification below. Say "likely" for an inferred cause; say plainly when the numbers do not say why.

Details: `references/classification.md`.

### B. CSV or existing connectors (no hosted product)

1. Export (or pull) daily tables for the same dates: HubSpot side (deals created, leads, or wins) and GA4/Ads side (key events, conversions, or clicks). Missing days omitted; real zeros written as 0.
2. Align definitions with `define-a-metric` and `definitions/catalog.json`. If the two columns are different metrics, say so before treating the gap as an error.
3. Run the metric-audit script (sibling skill) as Tier 2 or 3:

```bash
python3 ../metric-audit/scripts/audit.py \
  --hubspot hubspot.csv --ga4 ga4.csv \
  --from YYYY-MM-DD --to YYYY-MM-DD \
  --rules ~/.metric-agents/rules.md \
  --tier 3
```

4. Read the Trust / Conflicts sections. Add the classification label from `references/classification.md` in your prose. Do not redo the script's math.

## Classification (required)

Label the gap as one of:

1. Source lag or freshness  
2. Waiting source  
3. Filter or scope mismatch  
4. Attribution window  
5. Tracking gap  
6. Definition difference  

## Common rationalizations

| Rationalization | Reality |
| --- | --- |
| "They're both 'conversions'" | Labels lie. Check population, timing, and source. |
| "CRM is behind so I'll use zero" | Waiting is unknown. Say what it waits on. |
| "The bigger number is the truth" | Without a source-of-truth rule, that is a guess. |
| "Annotations explain it" | Annotations are colleague notes: cite them, do not treat them as proof alone. |

## Red flags

- Inventing HubSpot or GA4 metric keys
- Comparing different date bases (create vs close) without saying so
- Filling missing CRM days with 0
- Declaring a winner between sources without `source_of_truth:` or user direction

## Verification evidence

- [ ] Freshness checked before blame
- [ ] Both sides validated or scripted for the same dates
- [ ] Gap classified with one of the six labels
- [ ] Every figure has dates and definition
- [ ] Cause marked "likely" or "unknown", never asserted without evidence

## Safety

- Read-only. No writes to HubSpot, GA4, Ads, or Metric Agents.
- CSV path: local only; `audit.py` makes no network calls (`NETWORK.md`).
- MCP path: uses the user's Metric Agents connection only.
