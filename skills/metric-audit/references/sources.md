# Sources and normalized input

`scripts/audit.py` reads CSV or TSV exports, or a table pasted on stdin (`--primary -`). It detects comma, tab, semicolon, and pipe delimiters.

## Normalized table

One row per day, or one row per day and dimension value.

| Column | Required | Notes |
| --- | --- | --- |
| date | yes | `YYYY-MM-DD` preferred. Also accepts `YYYY/MM/DD`, `YYYYMMDD`, `MM/DD/YYYY`, and a time suffix. |
| metric | yes | Numeric. Commas, currency symbols, and parentheses for negatives are accepted. |
| dimension | no | One breakdown: channel, campaign, deal owner, page, or query. |

Leave a day out of the file when the source has no data for it. Write `0` only for a real zero. Do not write 0 for a day that failed to sync.

## Header aliases

Date: `date`, `day`, `session_date`, `createdate`, `create_date`, `created_date`, `created_at`, `deal_created_date`, `report_date`, `segments_date`.

Metric: `conversions`, `key_events`, `deals`, `deals_created`, `new_deals`, `count`, `value`, `metric`, `sessions`, `clicks`, `impressions`, `leads`, `revenue`, `amount`.

Dimension: `channel`, `campaign`, `session_default_channel_group`, `source`, `deal_owner`, `owner`, `page`, `landing_page`, `query`.

Override detection with `--date-col`, `--metric-col`, and `--dim-col`.

## Typical pairs

| Question | Primary | Secondary |
| --- | --- | --- |
| Do deals and conversions agree? | HubSpot deals created | GA4 conversions or key events |
| Do paid clicks and paid sessions agree? | Google Ads clicks | GA4 paid sessions |
| Did organic demand move? | Search Console clicks | GA4 organic sessions |

Definitions differ across sources. A GA4 conversion is not a HubSpot deal. A gap is a prompt to check definitions and tracking, not proof that either system is wrong. Record the user's source of truth in `~/.metric-agents/rules.md`.

## Tier 2 pulls

Pull daily rows, not lifetime totals. Include the audit range, the comparison period, and at least 35 days before the end date so drift and weekday medians can be computed. Pull one breakdown dimension only.
