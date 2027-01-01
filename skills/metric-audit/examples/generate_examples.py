#!/usr/bin/env python3
"""Generate the synthetic example CSVs. Standard library only. Deterministic."""
import csv, datetime as dt, os, random

random.seed(7)
HERE = os.path.dirname(os.path.abspath(__file__))
start = dt.date(2026, 10, 26)
end = dt.date(2026, 12, 20)
cur_start = dt.date(2026, 11, 23)
channels = ["Organic Search", "Paid Search", "Paid Social", "Email", "Direct", "Referral"]

# HubSpot deals created per day, by channel. Current period shifts away from Paid Search.
hub_base_prior = {"Organic Search": 3.0, "Paid Search": 4.2, "Paid Social": 1.6, "Email": 1.4, "Direct": 1.2, "Referral": 0.8}
hub_base_cur = {"Organic Search": 3.1, "Paid Search": 2.3, "Paid Social": 1.1, "Email": 1.5, "Direct": 1.2, "Referral": 0.7}
# GA4 key events run higher than HubSpot deals (different definition) and the gap widens in December.
ga4_mult_prior = 1.12
ga4_mult_cur = 1.62

hub_rows, ga4_rows = [], []
d = start
while d <= end:
    cur = d >= cur_start
    weekend = d.weekday() >= 5
    for ch in channels:
        base = (hub_base_cur if cur else hub_base_prior)[ch]
        v = base * (0.45 if weekend else 1.0)
        v = max(0, int(round(v + random.uniform(-0.6, 0.6))))
        hub_rows.append((d.isoformat(), ch, v))
        g = v * (ga4_mult_cur if cur else ga4_mult_prior)
        g = max(0, int(round(g + random.uniform(-0.5, 0.5))))
        ga4_rows.append((d.isoformat(), ch, g))
    d += dt.timedelta(days=1)

# Deliberate issues
missing = {"2026-12-06", "2026-12-07"}          # GA4 sync gap: rows absent entirely
ga4_rows = [r for r in ga4_rows if r[0] not in missing]

# A real zero: HubSpot recorded 0 deals on Sunday Nov 29 (rows present, value 0)
hub_rows = [(a, b, 0 if a == "2026-11-29" else c) for a, b, c in hub_rows]

# Weekday anomaly: GA4 key events collapse on Tuesday Dec 15 (tracking gap candidate)
ga4_rows = [(a, b, 0 if a == "2026-12-15" else c) for a, b, c in ga4_rows]

# Keep the last Sunday inside its normal range so the only weekday finding is the Dec 15 zero.
ga4_rows = [(a, b, c + 1 if a == "2026-12-20" else c) for a, b, c in ga4_rows]

with open(os.path.join(HERE, "hubspot_deals.csv"), "w", newline="") as fh:
    w = csv.writer(fh); w.writerow(["date", "channel", "deals"]); w.writerows(hub_rows)
with open(os.path.join(HERE, "ga4_conversions.csv"), "w", newline="") as fh:
    w = csv.writer(fh); w.writerow(["date", "channel", "conversions"]); w.writerows(ga4_rows)
print("wrote", len(hub_rows), len(ga4_rows))
