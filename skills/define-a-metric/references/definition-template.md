# Definition template

Use this shape when writing a metric for the user. Prefer keys from `definitions/catalog.json` at the repo root.

```markdown
## <Label> (`<key>`)

- **Decision it supports:** …
- **Sources:** HubSpot | GA4 | Google Ads | Search Console
- **Kind:** base fact | derived
- **Formula:** …   (or "loaded from …")
- **Population:** deals / contacts / sessions / clicks …
- **Timing:** create date | close date | snapshot "as of today"
- **What a zero means:** …
- **What it is not:** …
```

## Rules file lines for metric-audit

```markdown
- define: <metric> = <definition text>
- source_of_truth: <metric> = <source>
- alias: <alias_name> = <canonical_metric>
```

Example:

```markdown
- define: HubSpot deals = Deals created in HubSpot on create date (created_count)
- source_of_truth: created_count = HubSpot
- alias: conversions = keyEvents
```

## Catalog families to reach for first

| Business ask | Start with |
| --- | --- |
| Pipeline | `open_deals`, `open_value`, `weighted_pipeline` |
| Win rate | `win_rate` (closed deals), or `won_rate` / `cohort_won_rate` if they mean pace or cohort close |
| CAC | `paid_cac`, `cost_per_new_paid_customer`, not blended `cost_per_won` unless they asked for blended |
| Cost per lead | `cost_per_paid_lead`, `cost_per_new_paid_lead` |
| ROAS / return | `won_sum_amount_per_ad_dollar` (blended), `paid_won_sum_amount_per_ad_dollar`, or `return_on_traced_ads` (campaign-tied) |
| Traffic / search | `sessions`, `search_clicks`, `organic_capture` |
| Ads health | `ctr`, `cpc`, `click_to_session`, `ad_cost_difference` |

Placeholders like `{Created}`, `{Won}`, `{site}` in catalog descriptions are product terms the hosted app fills per organization. In the open catalog they mean "the account's word for a created deal / won deal / site".
