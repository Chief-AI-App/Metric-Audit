---
name: define-a-metric
argument-hint: "[metric name or business question]"
description: >
  Helps write a clear, reusable metric definition from a business question, aligned with Metric Agents'
  open catalog (pipeline, CAC, ROAS, win rate, cost per lead, and related HubSpot / GA4 / Ads / Search Console metrics).
  Use when the user asks what a metric should mean, how to define CAC or ROAS, which source is the source of truth,
  or how to put a definition into ~/.metric-agents/rules.md for local metric-audit checks.
---

# Define a metric

Turn a vague KPI request into a written definition the user can keep locally: what it counts, which sources feed it, the formula, and what a zero means. This skill does **not** change hosted Metric Agents setup or approvals. `SKILL_DIR` is this folder.

## When to use

- "What should CAC mean for us?"
- "Define win rate / ROAS / cost per lead / pipeline"
- "Which source is the source of truth for conversions?"
- Preparing `define:` / `source_of_truth:` / `alias:` lines for local `metric-audit` runs

## Process

1. **Name the question.** Restate what decision the metric supports in one sentence.
2. **Match the open catalog.** Read `../../definitions/SPEC.md` and `../../definitions/catalog.json`. Prefer an existing key and formula over inventing a parallel one. If nothing fits, say so and draft a custom definition that still names sources and inputs.
3. **Choose population, event, and timing.** Created vs closed date; person vs deal; cohort vs pace measure. The catalog already distinguishes these (for example `won_rate` vs `win_rate` vs `cohort_won_rate`).
4. **Name sources.** Use the public data-source labels: HubSpot, GA4, Google Ads, Search Console, or a mix. Say when a blended ratio overstates or understates the ad-driven case.
5. **Write the artifact.** Give:
   - key (catalog key when possible)
   - label
   - sources
   - formula (or "base fact from …")
   - description (what it counts; what it is not)
   - what a zero means
   - optional local `~/.metric-agents/rules.md` lines (`define:`, `source_of_truth:`, `alias:`)
6. **Check locally.** Point to `metric-audit` with CSV exports or existing connectors and those rules. Do not invent numbers. Do not claim a hosted definition was created or approved.

Details and templates: `references/definition-template.md`.

## Common rationalizations

| Rationalization | Reality |
| --- | --- |
| "Deals and conversions are the same" | Only if a written alias and shared population say so. Otherwise it is a definitional contradiction. |
| "We'll refine the formula later" | A board pack with an unnamed formula is how drift starts. Write the formula now. |
| "Blended CAC is fine for paid search" | Blended spend ÷ all wins overstates paid CAC. Use the paid-search keys when that is the question. |
| "I can invent a key that sounds right" | Prefer catalog keys. Invented keys break reconciliations. |

## Red flags

- A definition with no source and no formula
- Mixing create-date cohorts with close-date pace measures without saying so
- Treating Google Ads conversions as HubSpot leads without a cross-check metric
- Embedding client names, org ids, or real figures in the written definition
- Describing hosted approval, setup changes, or connector configuration as part of this skill

## Verification evidence

- [ ] Catalog key cited, or an explicit "no catalog match" note
- [ ] Formula and sources written
- [ ] Zero-meaning stated
- [ ] Optional rules.md lines use `define:` / `source_of_truth:` / `alias:` with ` = `
- [ ] Output is a local definition artifact only (no hosted apply/approve steps)
- [ ] No client data in the output

## Safety

- Definitions only, for local rules and offline checks. No network calls. No writes to CRM or ad platforms.
- Open catalog samples are synthetic / product-generic. Never paste a customer's governed export into this repo.
