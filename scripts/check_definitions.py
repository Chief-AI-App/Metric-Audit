#!/usr/bin/env python3
"""Validate definitions/catalog.json against SPEC.md rules and formula fingerprints.

Standard library only. No network calls.
Exit 0 on success; 1 on drift or schema errors.
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
CATALOG = ROOT / "definitions" / "catalog.json"
FINGERPRINTS = Path(__file__).resolve().parent / "definition_fingerprints.json"

FORMAT = "metric-agents.open-catalog"
CATEGORIES = {"traffic", "search", "funnel", "advertising", "sales"}
SOURCES = {"ga4", "hubspot", "google-ads", "search-console"}
FORMATS = {
    "number", "currency", "currency2", "percent1", "percent2",
    "decimal1", "decimal2", "ratio", "days", "duration",
}
REQUIRED_KEYS = {
    "sessions", "keyEvents", "created_count", "won_count", "win_rate",
    "open_deals", "open_value", "weighted_pipeline",
    "ad_spend", "paid_leads", "cost_per_paid_lead", "paid_cac",
    "won_sum_amount_per_ad_dollar", "search_clicks", "organic_capture",
}

FORBIDDEN_PATTERNS = (
    "org_",
    "arrivia",
    "bon voyage",
    "sk_live",
    "sk_test",
    "@",
)


def fail(msg: str) -> None:
    print("check_definitions: %s" % msg, file=sys.stderr)
    raise SystemExit(1)


def main() -> None:
    if not CATALOG.is_file():
        fail("missing %s" % CATALOG)
    if not FINGERPRINTS.is_file():
        fail("missing %s" % FINGERPRINTS)

    try:
        doc = json.loads(CATALOG.read_text(encoding="utf-8"))
        expected = json.loads(FINGERPRINTS.read_text(encoding="utf-8"))
    except json.JSONDecodeError as e:
        fail("invalid JSON: %s" % e)

    if doc.get("format") != FORMAT:
        fail("format must be %s" % FORMAT)
    if not isinstance(doc.get("version"), int):
        fail("version must be an int")
    pin = doc.get("analytics_pin") or {}
    if not pin.get("commit") or len(str(pin["commit"])) < 7:
        fail("analytics_pin.commit required")
    metrics = doc.get("metrics")
    if not isinstance(metrics, list) or not metrics:
        fail("metrics must be a non-empty list")

    by_key = {}
    for i, m in enumerate(metrics):
        if not isinstance(m, dict):
            fail("metrics[%d] must be an object" % i)
        for field in ("key", "label", "category", "sources", "format", "kind", "description", "zero_means"):
            if field not in m:
                fail("metrics[%d] missing %s" % (i, field))
        key = m["key"]
        if key in by_key:
            fail("duplicate key %s" % key)
        if m["category"] not in CATEGORIES:
            fail("%s: bad category" % key)
        if m["format"] not in FORMATS:
            fail("%s: bad format" % key)
        if m["kind"] not in ("base", "derived"):
            fail("%s: bad kind" % key)
        if m["higher_is_better"] not in (True, False, None):
            fail("%s: higher_is_better must be bool or null" % key)
        if not isinstance(m["sources"], list) or not m["sources"]:
            fail("%s: sources required" % key)
        for s in m["sources"]:
            if s not in SOURCES:
                fail("%s: unknown source %s" % (key, s))
        if m["kind"] == "derived":
            if not m.get("formula"):
                fail("%s: derived metrics need formula" % key)
            if not m.get("inputs"):
                fail("%s: derived metrics need inputs" % key)
        blob = json.dumps(m).lower()
        for pat in FORBIDDEN_PATTERNS:
            if pat in blob:
                fail("%s: forbidden pattern %r in catalog entry" % (key, pat))
        by_key[key] = m

    missing = sorted(REQUIRED_KEYS - set(by_key))
    if missing:
        fail("missing required keys: %s" % ", ".join(missing))

    # Fingerprints: every expected key must match; catalog may only add keys if fingerprints updated.
    if set(expected) != set(by_key):
        only_cat = sorted(set(by_key) - set(expected))
        only_fp = sorted(set(expected) - set(by_key))
        fail("fingerprint key set drift; catalog-only=%s fingerprints-only=%s" % (only_cat, only_fp))

    drifted = []
    for key, exp in expected.items():
        got = by_key[key].get("formula") or "__base__"
        if got != exp:
            drifted.append(key)
    if drifted:
        fail("formula drift for: %s" % ", ".join(sorted(drifted)))

    print("check_definitions: ok (%d metrics, pin %s)" % (len(by_key), pin["commit"][:12]))


if __name__ == "__main__":
    main()
