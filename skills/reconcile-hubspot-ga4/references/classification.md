# Cross-source gap classification

Use exactly one primary label. Add a second only if both are evidenced.

| Label | What it means | Typical evidence |
| --- | --- | --- |
| Source lag or freshness | One source's last loaded day is behind the other | `data_status` / loaded-through dates; script source-lag check |
| Waiting source | A figure has not landed yet | `waitingOn`; script missing days on one side only |
| Filter or scope mismatch | Different sites, pipelines, channels, or date filters | Scope differs; one side filtered to Paid Search |
| Attribution window | Ads/GA4 still revising, or CRM closes weeks after the click | Recent ranges; Google revising conversions; cohort still settling |
| Tracking gap | Clicks or sessions fail to appear as CRM records (or the reverse) | `click_to_session`, organic capture, tag/consent issues |
| Definition difference | The metrics are not the same population | Deals vs key events; Google conversions vs HubSpot leads; script `definitional_contradiction` |

## Honest pairing examples (open catalog)

These are common comparisons, not proof that the counts must match:

| CRM / HubSpot | Marketing side | Notes |
| --- | --- | --- |
| `created_count` / deals created | `keyEvents` | Often a definition difference unless aliased |
| `paid_leads` | `google_conversions` | Use `conversions_per_paid_lead` when available in the hosted product |
| `ad_spend` (via GA4 link) | `google_ads_cost` | `ad_cost_difference` is the agreement check |
| `paid_sessions` | `ad_clicks` | `click_to_session` is a tracking health check |

Never invent a key the account (or the open catalog) does not have.
