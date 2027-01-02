# Definition examples

Short, synthetic illustrations of how open catalog keys map to board questions. No client data.

| Question | Prefer |
| --- | --- |
| "What's in the pipeline?" | `open_deals`, `open_value`, `weighted_pipeline` |
| "What's our win rate?" | `win_rate` (finished deals); ask before using `won_rate` or `cohort_won_rate` |
| "What's CAC?" | `paid_cac` or `cost_per_new_paid_customer`; not blended `cost_per_won` unless they asked for blended |
| "Cost per lead?" | `cost_per_paid_lead` / `cost_per_new_paid_lead` |
| "What's ROAS?" | `paid_won_sum_amount_per_ad_dollar` or `return_on_traced_ads`; blended `won_sum_amount_per_ad_dollar` only when they want all revenue over Ads spend |
| "Do Search and GA4 agree?" | `organic_capture` |
| "Do Ads link and Ads API agree on spend?" | `ad_cost_difference` |

Write the chosen definition into `~/.metric-agents/rules.md` with `define-a-metric`, then check figures with `metric-audit` or `reconcile-hubspot-ga4`.
