#!/usr/bin/env python3
"""metric-audit: deterministic trust, driver, drift and pacing checks.

Python 3.8+, standard library only. Read-only: this script never writes to a
source and never sends data anywhere.

    python3 scripts/audit.py --primary examples/ga4_conversions.csv \
        --secondary examples/hubspot_deals.csv --goal 500 --period-days 92

Run with --help for every option.
"""
from __future__ import annotations

import argparse
import csv
import datetime as dt
import io
import json
import os
import re
import sys
from collections import OrderedDict

VERSION = "0.1.0"

PASSED = "Passed"
LOOK = "Worth a Look"
DNT = "Do Not Trust"
SEVERITY = {PASSED: 0, LOOK: 1, DNT: 2}

UPGRADE_URL = "https://metricagents.ai"
UPGRADE_LINE = (
    "To run this on your governed revenue truth layer every night—with "
    "reconciled definitions and a nightly baseline across all four sources—"
    "connect Metric Agents MCP: " + UPGRADE_URL
)

DEFAULTS = OrderedDict([
    ("reconciliation_tolerance_pct", 10.0),
    ("reconciliation_do_not_trust_pct", 25.0),
    ("daily_alignment_tolerance_pct", 25.0),
    ("daily_misaligned_share_pct", 20.0),
    ("source_lag_do_not_trust_days", 2.0),
    ("missing_headline_impact_pct", 10.0),
    ("driver_coverage_min_pct", 80.0),
    ("drift_threshold_pct", 15.0),
    ("drift_min_weeks_same_direction", 3.0),
    ("weekday_high_ratio", 2.0),
    ("weekday_low_ratio", 0.5),
    ("pacing_behind_ratio", 1.2),
    ("pacing_at_risk_ratio", 2.0),
    ("recent_rate_days", 14.0),
])

DATE_ALIASES = [
    "date", "day", "dates", "session_date", "createdate", "create_date",
    "created_date", "created_at", "deal_created_date", "close_date", "closedate",
    "report_date", "segments_date", "week",
]
METRIC_ALIASES = [
    "conversions", "conversion", "key_events", "key events", "deals",
    "deals_created", "new_deals", "deal_count", "count", "value", "metric",
    "sessions", "clicks", "impressions", "leads", "revenue", "amount",
    "total", "users", "signups",
]
DIM_ALIASES = [
    "channel", "campaign", "session_default_channel_group",
    "session_default_channel_grouping", "default_channel_group", "source",
    "session_source", "deal_owner", "owner", "hubspot_owner", "page",
    "landing_page", "query", "dimension", "segment", "medium",
]

SOURCE_LABELS = {
    "ga4": "GA4",
    "hubspot": "HubSpot",
    "ads": "Google Ads",
    "google_ads": "Google Ads",
    "gsc": "Search Console",
    "search_console": "Search Console",
    "primary": "Primary",
    "secondary": "Secondary",
}


class AuditError(Exception):
    """Input the audit cannot use. Reported as a plain message, exit code 2."""


# --------------------------------------------------------------------------
# Parsing helpers
# --------------------------------------------------------------------------

def norm_header(h):
    return re.sub(r"[\s\-]+", "_", (h or "").strip().lower())


def parse_date(value):
    s = (value or "").strip()
    if not s:
        return None
    s = s.split("T")[0].split(" ")[0] if re.match(r"^\d{4}-\d{2}-\d{2}[T ]", s) else s
    for fmt in ("%Y-%m-%d", "%Y/%m/%d", "%Y%m%d", "%m/%d/%Y", "%m/%d/%y",
                "%d-%b-%Y", "%b %d, %Y", "%B %d, %Y"):
        try:
            return dt.datetime.strptime(s, fmt).date()
        except ValueError:
            continue
    return None


def parse_number(value):
    s = (value or "").strip()
    if s == "":
        return None
    neg = s.startswith("(") and s.endswith(")")
    s = s.strip("()").replace(",", "").replace("$", "").replace("%", "").strip()
    if s == "":
        return None
    try:
        n = float(s)
    except ValueError:
        raise AuditError("could not read number %r" % value)
    return -n if neg else n


def sniff_dialect(sample):
    try:
        return csv.Sniffer().sniff(sample, delimiters=",\t;|")
    except csv.Error:
        return csv.excel


def read_table(path, label):
    """Return (headers, rows) from a CSV/TSV file, or stdin when path is '-'."""
    if path == "-":
        text = sys.stdin.read()
    else:
        if not os.path.exists(path):
            raise AuditError("%s file not found: %s" % (label, path))
        with open(path, "r", encoding="utf-8-sig", newline="") as fh:
            text = fh.read()
    if not text.strip():
        raise AuditError("%s input is empty" % label)
    dialect = sniff_dialect(text[:4096])
    reader = csv.reader(io.StringIO(text), dialect)
    rows = [r for r in reader if any((c or "").strip() for c in r)]
    # Drop markdown table separator rows like |---|---|
    rows = [r for r in rows if not all(re.match(r"^\s*:?-{2,}:?\s*$", c or "") for c in r)]
    if len(rows) < 2:
        raise AuditError("%s input has a header but no data rows" % label)
    headers = [h.strip() for h in rows[0]]
    return headers, rows[1:]


def pick_column(headers, explicit, aliases, kind, label, required=True):
    normed = [norm_header(h) for h in headers]
    if explicit:
        want = norm_header(explicit)
        if want in normed:
            return normed.index(want)
        raise AuditError("%s: %s column %r not found. Columns: %s"
                         % (label, kind, explicit, ", ".join(headers)))
    for alias in aliases:
        a = norm_header(alias)
        if a in normed:
            return normed.index(a)
    if required:
        raise AuditError("%s: could not find a %s column. Columns: %s. "
                         "Pass --%s-col." % (label, kind, ", ".join(headers),
                                             "date" if kind == "date" else "metric"))
    return None


class Source(object):
    def __init__(self, key, label, path):
        self.key = key
        self.label = label
        self.path = path
        self.daily = {}          # date -> float (sum of rows)
        self.by_dim = {}         # date -> {dim -> float}
        self.dim_name = None
        self.metric_name = None
        self.rows = 0
        self.bad_dates = 0
        self.blank_values = 0

    @property
    def first_date(self):
        return min(self.daily) if self.daily else None

    @property
    def last_date(self):
        return max(self.daily) if self.daily else None


def load_source(key, label, path, date_col=None, metric_col=None, dim_col=None):
    headers, rows = read_table(path, label)
    di = pick_column(headers, date_col, DATE_ALIASES, "date", label)
    mi = pick_column(headers, metric_col, METRIC_ALIASES, "metric", label)
    xi = pick_column(headers, dim_col, DIM_ALIASES, "dimension", label, required=bool(dim_col))
    src = Source(key, label, path)
    src.metric_name = headers[mi].strip()
    if xi is not None and xi not in (di, mi):
        src.dim_name = headers[xi].strip()
    else:
        xi = None
    for r in rows:
        if len(r) <= max(di, mi):
            continue
        d = parse_date(r[di])
        if d is None:
            src.bad_dates += 1
            continue
        v = parse_number(r[mi])
        if v is None:
            # A row that exists with a blank value is not a zero and not a
            # missing day; count it as present with no value recorded.
            src.blank_values += 1
            v = 0.0
            src.daily.setdefault(d, 0.0)
            src.rows += 1
            continue
        src.daily[d] = src.daily.get(d, 0.0) + v
        src.rows += 1
        if xi is not None:
            dim = (r[xi] if len(r) > xi else "").strip() or "(not set)"
            bucket = src.by_dim.setdefault(d, {})
            bucket[dim] = bucket.get(dim, 0.0) + v
    if not src.daily:
        raise AuditError("%s: no rows with a readable date" % label)
    return src


def label_from_path(path, fallback):
    base = os.path.basename(path or "").lower()
    for key, lab in (("hubspot", "HubSpot"), ("ga4", "GA4"), ("google_ads", "Google Ads"),
                     ("google-ads", "Google Ads"), ("ads", "Google Ads"),
                     ("search_console", "Search Console"), ("search-console", "Search Console"),
                     ("gsc", "Search Console")):
        if key in base:
            return lab
    return fallback


# --------------------------------------------------------------------------
# Rules file (~/.metric-agents/rules.md)
# --------------------------------------------------------------------------

RULE_KEYS = {
    "reconciliation_tolerance": "reconciliation_tolerance_pct",
    "reconciliation_tolerance_pct": "reconciliation_tolerance_pct",
    "reconciliation_do_not_trust": "reconciliation_do_not_trust_pct",
    "reconciliation_do_not_trust_pct": "reconciliation_do_not_trust_pct",
    "daily_alignment_tolerance": "daily_alignment_tolerance_pct",
    "daily_alignment_tolerance_pct": "daily_alignment_tolerance_pct",
    "source_lag_do_not_trust_days": "source_lag_do_not_trust_days",
    "missing_headline_impact_pct": "missing_headline_impact_pct",
    "driver_coverage_min_pct": "driver_coverage_min_pct",
    "drift_threshold": "drift_threshold_pct",
    "drift_threshold_pct": "drift_threshold_pct",
    "weekday_high_ratio": "weekday_high_ratio",
    "weekday_low_ratio": "weekday_low_ratio",
    "pacing_behind_ratio": "pacing_behind_ratio",
    "pacing_at_risk_ratio": "pacing_at_risk_ratio",
}


SEMANTIC_KEYS = ("define", "source_of_truth", "alias")


def empty_semantic():
    return OrderedDict([
        ("definitions", []),
        ("sources_of_truth", []),
        ("aliases", []),
    ])


def has_semantic(sem):
    return bool(sem["definitions"] or sem["sources_of_truth"] or sem["aliases"])


def parse_semantic_rule(key, val, body, sem):
    """Parse 'define:', 'source_of_truth:' and 'alias:' rules of the form '<left> = <right>'.

    Returns True when the rule was read, False when it is malformed.
    """
    if "=" not in val:
        return False
    left, right = val.split("=", 1)
    left, right = left.strip(), right.strip()
    if not left or not right:
        return False
    if key == "define":
        sem["definitions"].append(OrderedDict([("metric", left), ("definition", right)]))
    elif key == "source_of_truth":
        sem["sources_of_truth"].append(OrderedDict([("metric", left), ("source", right)]))
    else:
        sem["aliases"].append(OrderedDict([("alias", left), ("metric", right)]))
    return True


def parse_rules(path):
    """Read '- key: value' lines.

    Returns (thresholds, extras, notes). Structured semantic rules are kept in
    extras["semantic"], counts of applied rules in extras["rule_counts"], and
    extras["rules_loaded"] is the expanded path when the file was read.
    """
    thresholds = dict(DEFAULTS)
    extras = {"semantic": empty_semantic(),
              "rule_counts": OrderedDict([("thresholds", 0), ("goals", 0), ("definitions", 0),
                                          ("sources_of_truth", 0), ("aliases", 0)]),
              "rules_loaded": None}
    notes = []
    counts = extras["rule_counts"]
    sem = extras["semantic"]
    if not path:
        return thresholds, extras, notes
    path = os.path.expanduser(path)
    if not os.path.exists(path):
        notes.append("Rules file not found: %s. Defaults used." % path)
        return thresholds, extras, notes
    extras["rules_loaded"] = path
    with open(path, "r", encoding="utf-8") as fh:
        for raw in fh:
            line = raw.strip()
            if not line.startswith("- "):
                continue
            body = line[2:].strip()
            if ":" not in body:
                notes.append(body)
                continue
            k, v = body.split(":", 1)
            key = norm_header(k)
            val = v.strip()
            if key in SEMANTIC_KEYS:
                if parse_semantic_rule(key, val, body, sem):
                    counts[{"define": "definitions", "source_of_truth": "sources_of_truth",
                            "alias": "aliases"}[key]] += 1
                else:
                    notes.append("Ignored %s rule without '<name> = <value>': %s" % (key, body))
            elif key in RULE_KEYS:
                try:
                    thresholds[RULE_KEYS[key]] = float(val.rstrip("%").strip())
                    counts["thresholds"] += 1
                except ValueError:
                    notes.append("Ignored rule with non-numeric value: %s" % body)
            elif key in ("goal", "target"):
                try:
                    extras["goal"] = float(val.replace(",", ""))
                    counts["goals"] += 1
                except ValueError:
                    notes.append("Ignored rule with non-numeric value: %s" % body)
            elif key in ("goal_period_days", "period_days"):
                try:
                    extras["period_days"] = int(float(val))
                    counts["goals"] += 1
                except ValueError:
                    notes.append("Ignored rule with non-numeric value: %s" % body)
            elif key in ("goal_start", "period_start"):
                d = parse_date(val)
                if d:
                    extras["goal_start"] = d
                    counts["goals"] += 1
            elif key in ("goal_end", "period_end"):
                d = parse_date(val)
                if d:
                    extras["goal_end"] = d
                    counts["goals"] += 1
            elif key in ("goal_label", "target_label"):
                extras["goal_label"] = val
                counts["goals"] += 1
            else:
                notes.append(body)
    return thresholds, extras, notes


# --------------------------------------------------------------------------
# Definitions, aliases, and typed conflicts
# --------------------------------------------------------------------------

DEFINITIONAL = "definitional_contradiction"
STRUCTURAL = "structural_duplicate"
NEAR = "near_duplicate"
NUMERIC = "numeric_discrepancy"


def norm_name(name):
    """Lowercase, drop punctuation, and collapse spaces: 'Key-Events' -> 'key events'."""
    s = re.sub(r"[^a-z0-9]+", " ", (name or "").lower())
    return " ".join(s.split())


def singular(word):
    if len(word) > 4 and word.endswith("ies"):
        return word[:-3] + "y"
    if len(word) > 3 and word.endswith(("ses", "xes", "zes", "ches", "shes")):
        return word[:-2]
    if len(word) > 3 and word.endswith("s") and not word.endswith("ss"):
        return word[:-1]
    return word


def stem_name(name):
    return " ".join(singular(w) for w in norm_name(name).split())


def name_relation(a, b):
    """'same' when identical, 'near' when equal after case, punctuation, or plural folding, else None."""
    if (a or "").strip() == (b or "").strip():
        return "same"
    if norm_name(a) == norm_name(b) or stem_name(a) == stem_name(b):
        return "near"
    return None


def source_names(src):
    """Names a source answers to: its metric column, and '<label> <metric>'."""
    metric = src.metric_name or ""
    names = [metric]
    full = ("%s %s" % (src.label, metric)).strip()
    if norm_name(full) != norm_name(metric):
        names.append(full)
    return names


def matches_any(name, candidates):
    return any(name_relation(name, c) is not None for c in candidates)


def canonical_metric(name, sem):
    """Follow alias rules to a canonical metric name (a few hops at most)."""
    seen = set()
    cur = name
    for _ in range(5):
        hit = None
        for a in sem["aliases"]:
            if name_relation(cur, a["alias"]) is not None:
                hit = a["metric"]
                break
        if hit is None or norm_name(hit) in seen:
            break
        seen.add(norm_name(cur))
        cur = hit
    return cur


def source_metric_keys(src, sem):
    return set(stem_name(canonical_metric(n, sem)) for n in source_names(src))


def definitions_for_name(name, sem):
    return [d for d in sem["definitions"] if name_relation(d["metric"], name) is not None]


def definitions_for_source(src, sem):
    """Definitions that name this source's metric, preferring '<label> <metric>'."""
    full = definitions_for_name("%s %s" % (src.label, src.metric_name), sem)
    if full:
        return full
    return definitions_for_name(src.metric_name, sem)


def conflict(kind, where, detail, **extra):
    c = OrderedDict([("type", kind), ("where", where), ("detail", detail)])
    for k, v in extra.items():
        c[k] = v
    return c


def distinct_norm(values):
    out = []
    for v in values:
        if not any(norm_name(v) == norm_name(x) for x in out):
            out.append(v)
    return out


def rules_conflicts(sem):
    """Conflicts inside the rules file itself."""
    out = []
    for field, value_key, label in (("definitions", "definition", "definition"),
                                    ("sources_of_truth", "source", "source of truth")):
        groups = OrderedDict()
        for item in sem[field]:
            groups.setdefault(stem_name(item["metric"]), []).append(item)
        for items in groups.values():
            values = [it[value_key] for it in items]
            distinct = distinct_norm(values)
            if len(distinct) > 1:
                out.append(conflict(
                    DEFINITIONAL, "rules",
                    "The %s for %s is declared %d different ways: %s." % (
                        label, items[0]["metric"], len(distinct),
                        "; ".join('"%s"' % v for v in distinct)),
                    metric=items[0]["metric"]))
            elif len(values) > 1:
                out.append(conflict(
                    STRUCTURAL, "rules",
                    "The %s for %s is declared %d times with the same value." % (
                        label, items[0]["metric"], len(values)),
                    metric=items[0]["metric"]))
    by_alias = OrderedDict()
    for a in sem["aliases"]:
        by_alias.setdefault(norm_name(a["alias"]), []).append(a)
    for items in by_alias.values():
        targets = []
        for it in items:
            if not any(stem_name(it["metric"]) == stem_name(t) for t in targets):
                targets.append(it["metric"])
        if len(targets) > 1:
            out.append(conflict(
                STRUCTURAL, "rules",
                "Alias %s points to %d different metrics: %s." % (
                    items[0]["alias"], len(targets), ", ".join(targets)),
                alias=items[0]["alias"]))
        elif len(items) > 1:
            out.append(conflict(
                STRUCTURAL, "rules",
                "Alias %s is declared %d times for the same metric." % (items[0]["alias"], len(items)),
                alias=items[0]["alias"]))
    aliases = sem["aliases"]
    for i in range(len(aliases)):
        for j in range(i + 1, len(aliases)):
            a, b = aliases[i], aliases[j]
            if norm_name(a["alias"]) != norm_name(b["alias"]) and stem_name(a["alias"]) == stem_name(b["alias"]):
                out.append(conflict(
                    NEAR, "rules",
                    "Aliases %s and %s differ only by case, punctuation, or plural (%s and %s)." % (
                        a["alias"], b["alias"], a["metric"], b["metric"])))
    return out


def input_conflicts(objs):
    """Inputs that are the same source and metric, or whose metric names nearly match."""
    out = []
    for i in range(len(objs)):
        for j in range(i + 1, len(objs)):
            a, b = objs[i], objs[j]
            same_label = norm_name(a.label) == norm_name(b.label)
            rel = name_relation(a.metric_name, b.metric_name)
            if same_label and rel == "same":
                out.append(conflict(
                    STRUCTURAL, "inputs",
                    "%s %s and %s %s are the same source and metric, loaded twice." % (
                        a.label, a.metric_name, b.label, b.metric_name)))
            elif rel == "near":
                out.append(conflict(
                    NEAR, "inputs",
                    "Metric names %s (%s) and %s (%s) differ only by case, punctuation, or plural." % (
                        a.metric_name, a.label, b.metric_name, b.label)))
    return out


def source_of_truth_conflicts(primary, objs, sem):
    """A declared source of truth that names a source other than the headline source."""
    out = []
    for st in sem["sources_of_truth"]:
        applies = any(matches_any(st["metric"], source_names(s)) for s in objs) or \
            any(stem_name(canonical_metric(st["metric"], sem)) in source_metric_keys(s, sem) for s in objs)
        if not applies:
            continue
        want = norm_name(st["source"])
        prim = norm_name(primary.label)
        if want == prim or want.startswith(prim + " ") or prim.startswith(want + " "):
            continue
        out.append(conflict(
            DEFINITIONAL, "source_of_truth",
            "Your source of truth for %s is %s, but the headline source is %s." % (
                st["metric"], st["source"], primary.label),
            metric=st["metric"]))
    return out


def classify_reconciliation(c, primary, other, sem):
    """Label a reconciliation gap as a numeric discrepancy or a definitional contradiction.

    Adds 'discrepancy_type' and 'discrepancy_detail' to the check and returns a
    conflict entry when there is a gap. Status and severity are not changed.
    """
    rel = name_relation(primary.metric_name, other.metric_name)
    aliased_same = rel is None and bool(source_metric_keys(primary, sem) & source_metric_keys(other, sem))
    reasons = []
    if rel is not None or aliased_same:
        dp = definitions_for_source(primary, sem)
        do = definitions_for_source(other, sem)
        if dp and do and set(norm_name(d["definition"]) for d in dp) != set(norm_name(d["definition"]) for d in do):
            kind = DEFINITIONAL
            reasons.append("%s %s is defined as \"%s\", but %s %s is defined as \"%s\"" % (
                primary.label, primary.metric_name, dp[0]["definition"],
                other.label, other.metric_name, do[0]["definition"]))
        else:
            kind = NEAR
            if rel == "same":
                reasons.append("both sources measure %s" % primary.metric_name)
            elif rel == "near":
                reasons.append("the metric names %s and %s differ only by case, punctuation, or plural" % (
                    primary.metric_name, other.metric_name))
            else:
                reasons.append("your alias rules map %s and %s to the same metric" % (
                    primary.metric_name, other.metric_name))
    else:
        kind = DEFINITIONAL
        reasons.append("%s %s and %s %s are different metrics" % (
            primary.label, primary.metric_name, other.label, other.metric_name))
        for src in (primary, other):
            ds = definitions_for_source(src, sem)
            if ds:
                reasons.append("%s is defined as \"%s\"" % (ds[0]["metric"], ds[0]["definition"]))
    gap = c.get("gap_pct")
    has_gap = gap is not None and gap > 0
    c["discrepancy_type"] = (NUMERIC if kind == NEAR else DEFINITIONAL) if has_gap else None
    c["conflict_type"] = kind if has_gap else None
    c["discrepancy_detail"] = "; ".join(reasons) + "." if has_gap else None
    if not has_gap:
        return None
    return conflict(kind, "reconciliation", "%s: %s." % (c["pair"], "; ".join(reasons)),
                    pair=c["pair"], gap_pct=gap, discrepancy_type=c["discrepancy_type"])


# --------------------------------------------------------------------------
# Date helpers
# --------------------------------------------------------------------------

def daterange(start, end):
    d = start
    while d <= end:
        yield d
        d += dt.timedelta(days=1)


def fmt_day(d):
    return "%s %d" % (d.strftime("%b"), d.day)


def fmt_period(a, b):
    if a.year == b.year:
        return "%s to %s, %d" % (fmt_day(a), fmt_day(b), b.year)
    return "%s, %d to %s, %d" % (fmt_day(a), a.year, fmt_day(b), b.year)


def fmt_num(x, digits=None):
    if x is None:
        return "n/a"
    if digits is None:
        if abs(x - round(x)) < 1e-9:
            return "{:,}".format(int(round(x)))
        return "{:,.1f}".format(x)
    return ("{:,.%df}" % digits).format(x)


def fmt_pct(x):
    return "n/a" if x is None else "%.1f%%" % abs(x)


def join_days(days):
    labels = [fmt_day(d) for d in days]
    if len(labels) <= 1:
        return "".join(labels)
    if len(labels) == 2:
        return labels[0] + " and " + labels[1]
    return ", ".join(labels[:-1]) + " and " + labels[-1]


def median(values):
    vals = sorted(values)
    n = len(vals)
    if n == 0:
        return None
    mid = n // 2
    if n % 2:
        return vals[mid]
    return (vals[mid - 1] + vals[mid]) / 2.0


def worst(statuses):
    out = PASSED
    for s in statuses:
        if SEVERITY.get(s, 0) > SEVERITY[out]:
            out = s
    return out


# --------------------------------------------------------------------------
# Checks
# --------------------------------------------------------------------------

def window_sum(src, start, end):
    """Sum observed values and list missing days inside [start, end]."""
    total = 0.0
    missing = []
    for d in daterange(start, end):
        if d in src.daily:
            total += src.daily[d]
        else:
            missing.append(d)
    return total, missing


def check_missing_days(src, start, end, th, reference_last):
    days = list(daterange(start, end))
    missing = [d for d in days if d not in src.daily]
    zeros = [d for d in days if d in src.daily and src.daily[d] == 0]
    observed, _ = window_sum(src, start, end)
    last_in_range = max([d for d in src.daily if d <= end], default=None)
    lag = 0
    if reference_last is not None:
        lag = (reference_last - last_in_range).days if last_in_range else len(days)
        lag = max(lag, 0)

    # Estimate what the missing days would have held, from the same weekday's
    # median over the source's own history, to judge whether the headline moves.
    est_missing = 0.0
    for d in missing:
        same = [src.daily[x] for x in src.daily
                if x.weekday() == d.weekday() and x != d and abs((x - d).days) <= 35]
        m = median(same)
        est_missing += m if m is not None else 0.0
    impact_pct = None
    if missing and (observed + est_missing) > 0:
        impact_pct = est_missing / (observed + est_missing) * 100.0

    status = PASSED
    reasons = []
    if missing:
        status = LOOK
        reasons.append("missing days")
    if lag > th["source_lag_do_not_trust_days"]:
        status = DNT
        reasons.append("source lags by %d days" % lag)
    if missing and impact_pct is not None and impact_pct >= th["missing_headline_impact_pct"] \
            and len(missing) > th["source_lag_do_not_trust_days"]:
        status = DNT
        reasons.append("missing days would move the headline by about %.1f%%" % impact_pct)

    return OrderedDict([
        ("check", "missing_days"),
        ("source", src.label),
        ("status", status),
        ("missing_days", [d.isoformat() for d in missing]),
        ("zero_days", [d.isoformat() for d in zeros]),
        ("last_day_loaded", last_in_range.isoformat() if last_in_range else None),
        ("lag_days", lag),
        ("estimated_missing_value", round(est_missing, 2) if missing else 0),
        ("estimated_headline_impact_pct", round(impact_pct, 1) if impact_pct is not None else None),
        ("observed_total", round(observed, 4)),
        ("reasons", reasons),
    ])


def check_reconciliation(primary, secondary, start, end, th):
    p_total, p_missing = window_sum(primary, start, end)
    s_total, s_missing = window_sum(secondary, start, end)
    pair = "%s %s vs %s %s" % (primary.label, primary.metric_name, secondary.label, secondary.metric_name)
    result = OrderedDict([
        ("check", "reconciliation"),
        ("pair", pair),
        ("primary_total", round(p_total, 4)),
        ("secondary_total", round(s_total, 4)),
    ])
    if not any(start <= d <= end for d in primary.daily) or not any(start <= d <= end for d in secondary.daily):
        result["status"] = DNT
        result["gap_pct"] = None
        result["note"] = "one side has no rows in the range"
        return result
    denom = max(abs(p_total), abs(s_total))
    gap = abs(p_total - s_total) / denom * 100.0 if denom else 0.0
    status = PASSED
    if gap > th["reconciliation_do_not_trust_pct"]:
        status = DNT
    elif gap > th["reconciliation_tolerance_pct"]:
        status = LOOK

    # Daily alignment on days both sources loaded. Two sources can differ by a
    # steady definition gap, so a day counts as misaligned only when its own gap
    # departs from the period's overall gap by more than the tolerance.
    compared = 0
    misaligned = []
    for d in daterange(start, end):
        if d in primary.daily and d in secondary.daily:
            compared += 1
            a, b = primary.daily[d], secondary.daily[d]
            dd = max(abs(a), abs(b))
            g = abs(a - b) / dd * 100.0 if dd else 0.0
            if abs(g - gap) > th["daily_alignment_tolerance_pct"]:
                misaligned.append(d)
    share = (len(misaligned) / compared * 100.0) if compared else 0.0
    daily_status = PASSED
    if compared and share > th["daily_misaligned_share_pct"]:
        daily_status = LOOK
    result["status"] = worst([status, daily_status])
    result["gap_pct"] = round(gap, 1)
    result["difference"] = round(p_total - s_total, 4)
    result["days_compared"] = compared
    result["days_misaligned"] = [d.isoformat() for d in misaligned]
    result["days_misaligned_share_pct"] = round(share, 1)
    result["daily_alignment_status"] = daily_status
    result["totals_status"] = status
    return result


def driver_source(primary, secondary):
    if primary.dim_name:
        return primary
    if secondary is not None and secondary.dim_name:
        return secondary
    return None


def check_drivers(src, start, end, prior_start, prior_end, th):
    if src is None:
        return OrderedDict([("check", "drivers"), ("status", "not checked"),
                            ("note", "no breakdown dimension column found")])
    cur, prev = {}, {}
    for d, bucket in src.by_dim.items():
        target = cur if start <= d <= end else (prev if prior_start <= d <= prior_end else None)
        if target is None:
            continue
        for k, v in bucket.items():
            target[k] = target.get(k, 0.0) + v
    cur_total = sum(cur.values())
    headline_total, _ = window_sum(src, start, end)
    coverage = (cur_total / headline_total * 100.0) if headline_total else 100.0
    prior_days_present = any(prior_start <= d <= prior_end for d in src.daily)
    rows = []
    for k in set(cur) | set(prev):
        c, p = cur.get(k, 0.0), prev.get(k, 0.0)
        rows.append((k, c, p, c - p))
    total_change = sum(r[3] for r in rows)
    rows.sort(key=lambda r: (-abs(r[3]), r[0]))
    top = []
    for k, c, p, ch in rows[:3]:
        share = (ch / total_change * 100.0) if total_change else None
        top.append(OrderedDict([
            ("dimension", src.dim_name),
            ("value", k),
            ("current", round(c, 4)),
            ("prior", round(p, 4)),
            ("change", round(ch, 4)),
            ("share_of_change_pct", round(share, 1) if share is not None else None),
        ]))
    incomplete = coverage < th["driver_coverage_min_pct"]
    return OrderedDict([
        ("check", "drivers"),
        ("status", "incomplete" if incomplete else "informational"),
        ("source", src.label),
        ("metric", src.metric_name),
        ("dimension", src.dim_name),
        ("current_total", round(cur_total, 4)),
        ("prior_total", round(sum(prev.values()), 4)),
        ("total_change", round(total_change, 4)),
        ("coverage_pct", round(coverage, 1)),
        ("prior_period_available", prior_days_present),
        ("top", top),
    ])


def weekly_windows(end, n=5):
    """n consecutive 7-day windows ending at end, oldest first."""
    out = []
    for i in range(n - 1, -1, -1):
        w_end = end - dt.timedelta(days=7 * i)
        out.append((w_end - dt.timedelta(days=6), w_end))
    return out


def check_drift(src, end, th):
    windows = weekly_windows(end, 5)
    totals, missing_counts = [], []
    for a, b in windows:
        if src.first_date is None or a < src.first_date:
            return OrderedDict([("check", "drift"), ("source", src.label), ("status", "not checked"),
                                ("note", "needs 35 days of history; data starts %s"
                                 % (src.first_date.isoformat() if src.first_date else "n/a"))])
        t, miss = window_sum(src, a, b)
        totals.append(t)
        missing_counts.append(len(miss))
    latest = totals[-1]
    prior = totals[:-1]
    avg = sum(prior) / len(prior)
    pct = ((latest - avg) / avg * 100.0) if avg else None
    direction = 0
    if pct is not None:
        direction = -1 if pct < 0 else (1 if pct > 0 else 0)
    moves = [totals[i] - totals[i - 1] for i in range(1, len(totals))]
    same = sum(1 for m in moves if (m < 0 and direction < 0) or (m > 0 and direction > 0))
    status = PASSED
    if pct is not None and abs(pct) > th["drift_threshold_pct"] and same >= th["drift_min_weeks_same_direction"]:
        status = LOOK
    return OrderedDict([
        ("check", "drift"),
        ("source", src.label),
        ("metric", src.metric_name),
        ("status", status),
        ("latest_week", [windows[-1][0].isoformat(), windows[-1][1].isoformat()]),
        ("latest_week_total", round(latest, 4)),
        ("prior_4w_average", round(avg, 4)),
        ("latest_week_vs_prior_4w_pct", round(pct, 1) if pct is not None else None),
        ("weekly_totals", [round(t, 4) for t in totals]),
        ("weeks_moved_same_direction", same),
        ("direction", "down" if direction < 0 else ("up" if direction > 0 else "flat")),
        ("missing_days_in_windows", sum(missing_counts)),
    ])


def check_weekday(src, end, th):
    start = end - dt.timedelta(days=6)
    history_start = start - dt.timedelta(days=28)
    if src.first_date is None or history_start < src.first_date:
        return OrderedDict([("check", "weekday_anomaly"), ("source", src.label), ("status", "not checked"),
                            ("note", "needs 35 days of history")])
    findings = []
    status = PASSED
    for d in daterange(start, end):
        if d not in src.daily:
            continue  # missing days are handled by the missing-days check
        base = []
        for k in range(1, 5):
            x = d - dt.timedelta(days=7 * k)
            if x in src.daily:
                base.append(src.daily[x])
        if len(base) < 2:
            continue
        med = median(base)
        val = src.daily[d]
        if med is None or med <= 0:
            continue
        ratio = val / med
        flag = None
        if val == 0:
            flag = DNT
        elif ratio > th["weekday_high_ratio"] or ratio < th["weekday_low_ratio"]:
            flag = LOOK
        if flag:
            status = worst([status, flag])
            findings.append(OrderedDict([
                ("date", d.isoformat()),
                ("weekday", d.strftime("%A")),
                ("value", round(val, 4)),
                ("weekday_median", round(med, 4)),
                ("ratio", round(ratio, 2)),
                ("status", flag),
            ]))
    return OrderedDict([
        ("check", "weekday_anomaly"),
        ("source", src.label),
        ("metric", src.metric_name),
        ("status", status),
        ("findings", findings),
    ])


def check_pacing(src, goal, goal_start, goal_end, as_of, th, label=None):
    if goal is None or goal_start is None or goal_end is None:
        return None
    as_of = min(as_of, goal_end)
    total_days = (goal_end - goal_start).days + 1
    elapsed = max(0, (as_of - goal_start).days + 1)
    elapsed = min(elapsed, total_days)
    remaining_days = total_days - elapsed
    so_far, missing = window_sum(src, goal_start, as_of)
    expected = goal * elapsed / total_days if total_days else None
    remaining = goal - so_far
    n = int(th["recent_rate_days"])
    recent_start = as_of - dt.timedelta(days=n - 1)
    recent_total, recent_missing = window_sum(src, recent_start, as_of)
    observed_recent_days = n - len(recent_missing)
    recent_rate = recent_total / observed_recent_days if observed_recent_days else None
    required = None
    if remaining_days > 0:
        required = max(remaining, 0.0) / remaining_days
    if so_far >= goal:
        status = "Reached"
    elif remaining_days <= 0:
        status = "Missed"
    elif recent_rate is None or recent_rate <= 0:
        status = "Behind"
    else:
        ratio = required / recent_rate
        if ratio > th["pacing_at_risk_ratio"]:
            status = "Behind, at risk of missing"
        elif ratio > th["pacing_behind_ratio"]:
            status = "Behind"
        else:
            status = "On track"
    return OrderedDict([
        ("check", "goal_pacing"),
        ("source", src.label),
        ("metric", src.metric_name),
        ("label", label),
        ("status", status),
        ("goal", goal),
        ("period", [goal_start.isoformat(), goal_end.isoformat()]),
        ("as_of", as_of.isoformat()),
        ("figure_so_far", round(so_far, 4)),
        ("expected_so_far", round(expected, 2) if expected is not None else None),
        ("remaining", round(remaining, 4)),
        ("elapsed_days", elapsed),
        ("remaining_days", remaining_days),
        ("required_per_day", round(required, 2) if required is not None else None),
        ("recent_per_day", round(recent_rate, 2) if recent_rate is not None else None),
        ("recent_rate_days", n),
        ("missing_days_in_period", [d.isoformat() for d in missing]),
        ("method", "straight line"),
    ])


# --------------------------------------------------------------------------
# Orchestration
# --------------------------------------------------------------------------

def resolve_range(args, sources):
    last = max(s.last_date for s in sources)
    end = parse_date(args.to) if args.to else last
    if args.to and end is None:
        raise AuditError("could not read --to date %r" % args.to)
    if args.from_:
        start = parse_date(args.from_)
        if start is None:
            raise AuditError("could not read --from date %r" % args.from_)
    else:
        span = args.period_days_range or 28
        start = end - dt.timedelta(days=span - 1)
    if start > end:
        raise AuditError("--from is after --to")
    return start, end


def run_audit(args):
    rules_path = args.rules
    if rules_path is None:
        default_rules = os.path.expanduser("~/.metric-agents/rules.md")
        if os.path.exists(default_rules):
            rules_path = default_rules
    th, extras, rule_notes = parse_rules(rules_path)

    sources = OrderedDict()
    named = [("hubspot", args.hubspot), ("ga4", args.ga4), ("ads", args.ads), ("gsc", args.gsc)]
    loaded = []
    if args.primary:
        loaded.append(("primary", args.primary, args.primary_label or label_from_path(args.primary, "Primary")))
    if args.secondary:
        loaded.append(("secondary", args.secondary, args.secondary_label or label_from_path(args.secondary, "Secondary")))
    for key, path in named:
        if path:
            loaded.append((key, path, SOURCE_LABELS[key]))
    if not loaded:
        raise AuditError("no input. Pass --primary (and optionally --secondary), or --ga4/--hubspot/--ads/--gsc.")
    if sum(1 for _, p, _ in loaded if p == "-") > 1:
        raise AuditError("only one input can be read from stdin")

    objs = []
    for key, path, label in loaded:
        objs.append(load_source(key, label, path, args.date_col, args.metric_col, args.dim_col))
    primary = objs[0]
    secondary = objs[1] if len(objs) > 1 else None

    start, end = resolve_range(args, objs)
    length = (end - start).days + 1
    prior_end = start - dt.timedelta(days=1)
    prior_start = prior_end - dt.timedelta(days=length - 1)

    reference_last = max(min(s.last_date, end) for s in objs)
    checks = []
    missing = [check_missing_days(s, start, end, th, reference_last) for s in objs]
    checks.extend(missing)
    recon = []
    sem = extras["semantic"]
    conflicts = rules_conflicts(sem) + input_conflicts(objs) + source_of_truth_conflicts(primary, objs, sem)
    for other in objs[1:]:
        rc = check_reconciliation(primary, other, start, end, th)
        found = classify_reconciliation(rc, primary, other, sem)
        if found is not None:
            conflicts.append(found)
        recon.append(rc)
    checks.extend(recon)

    dsrc = driver_source(primary, secondary)
    drivers = check_drivers(dsrc, start, end, prior_start, prior_end, th)
    drift = check_drift(primary, end, th)
    weekday = [check_weekday(s, end, th) for s in objs]

    goal = args.goal if args.goal is not None else extras.get("goal")
    pacing = None
    if goal is not None:
        g_start = parse_date(args.goal_start) if args.goal_start else extras.get("goal_start")
        g_end = parse_date(args.goal_end) if args.goal_end else extras.get("goal_end")
        pdays = args.period_days if args.period_days else extras.get("period_days")
        if g_start is None:
            # Calendar quarter containing the range end, unless period days given.
            if pdays:
                g_start = start
            else:
                q_month = 3 * ((end.month - 1) // 3) + 1
                g_start = dt.date(end.year, q_month, 1)
        if g_end is None:
            if pdays:
                g_end = g_start + dt.timedelta(days=int(pdays) - 1)
            else:
                m = g_start.month + 3
                y = g_start.year + (m - 1) // 12
                m = (m - 1) % 12 + 1
                g_end = dt.date(y, m, 1) - dt.timedelta(days=1)
        pacing_src = primary
        if args.goal_source:
            for s in objs:
                if s.label.lower() == args.goal_source.lower() or s.key == args.goal_source.lower():
                    pacing_src = s
        pacing = check_pacing(pacing_src, goal, g_start, g_end, end, th, extras.get("goal_label"))

    trust_statuses = [c["status"] for c in missing] + [c["status"] for c in recon] \
        + [w["status"] for w in weekday if w["status"] in SEVERITY]
    verdict = worst(trust_statuses)

    tier = args.tier
    result = OrderedDict([
        ("tool", "metric-audit"),
        ("version", VERSION),
        ("tier", tier),
        ("range", OrderedDict([("from", start.isoformat()), ("to", end.isoformat())])),
        ("comparison_range", OrderedDict([("from", prior_start.isoformat()), ("to", prior_end.isoformat())])),
        ("sources", [s.label for s in objs]),
        ("verdict", verdict),
        ("checks", checks),
        ("drivers", drivers),
        ("drift", drift),
        ("weekday_anomalies", weekday),
        ("pacing", pacing),
        ("thresholds", th),
        ("rules_notes", rule_notes),
        ("conflicts", conflicts),
        ("provenance", build_provenance(tier, objs, start, end, prior_start, prior_end, extras)),
    ])
    if has_semantic(sem):
        result["definitions"] = sem
    result["upgrade_line"] = upgrade_applies(result, tier)
    result["markdown"] = render_markdown(result, objs)
    return result


def build_provenance(tier, objs, start, end, prior_start, prior_end, extras):
    counts = extras["rule_counts"]
    applied = OrderedDict((k, counts[k]) for k in counts)
    applied["total"] = sum(counts.values())
    return OrderedDict([
        ("tier", tier),
        ("sources", [OrderedDict([
            ("name", s.label),
            ("metric", s.metric_name),
            ("date_range", OrderedDict([
                ("from", s.first_date.isoformat() if s.first_date else None),
                ("to", s.last_date.isoformat() if s.last_date else None),
            ])),
            ("row_count", s.rows),
        ]) for s in objs]),
        ("period", OrderedDict([("from", start.isoformat()), ("to", end.isoformat())])),
        ("comparison_period", OrderedDict([("from", prior_start.isoformat()), ("to", prior_end.isoformat())])),
        ("rules_file", extras.get("rules_loaded")),
        ("applied_rules", applied),
    ])


def sources_and_definitions_line(r):
    prov = r["provenance"]
    tier_text = {1: "Tier 1, Metric Agents MCP", 2: "Tier 2, your connected sources",
                 3: "Tier 3, CSV or pasted table"}[prov["tier"]]
    parts = []
    for s in prov["sources"]:
        if s["date_range"]["from"] and s["date_range"]["to"]:
            span = fmt_period(dt.date.fromisoformat(s["date_range"]["from"]), dt.date.fromisoformat(s["date_range"]["to"]))
        else:
            span = "no dates"
        parts.append("%s %s (%s, %s rows)" % (s["name"], s["metric"], span, fmt_num(s["row_count"])))
    a = prov["applied_rules"]
    if not prov["rules_file"] or a["total"] == 0:
        rules = "default rules"
        if prov["rules_file"] and r["rules_notes"]:
            rules = "default rules, plus notes from your rules file"
    else:
        bits = []
        for key, one, many in (("thresholds", "threshold", "thresholds"), ("goals", "goal override", "goal overrides"),
                               ("definitions", "definition", "definitions"),
                               ("sources_of_truth", "source of truth", "sources of truth"),
                               ("aliases", "alias", "aliases")):
            if a[key]:
                bits.append("%d %s" % (a[key], one if a[key] == 1 else many))
        rules = "%d applied %s from your rules file (%s)" % (
            a["total"], "rule" if a["total"] == 1 else "rules", ", ".join(bits))
    return "Sources and definitions: %s; %s; %s." % (", ".join(parts), tier_text, rules)


def upgrade_applies(result, tier):
    if tier == 1:
        return False
    if result["verdict"] != PASSED:
        return True
    if result["drift"].get("status") == LOOK:
        return True
    p = result.get("pacing")
    if p and str(p.get("status", "")).startswith("Behind"):
        return True
    return False


# --------------------------------------------------------------------------
# Markdown rendering (fixed template)
# --------------------------------------------------------------------------

def render_markdown(r, objs):
    start = dt.date.fromisoformat(r["range"]["from"])
    end = dt.date.fromisoformat(r["range"]["to"])
    pstart = dt.date.fromisoformat(r["comparison_range"]["from"])
    pend = dt.date.fromisoformat(r["comparison_range"]["to"])
    tier = r["tier"]
    tier_text = {1: "Tier 1, Metric Agents MCP", 2: "Tier 2, your connected sources",
                 3: "Tier 3, CSV or pasted table"}[tier]
    lines = []
    lines.append("METRIC AUDIT: %s" % r["verdict"])
    lines.append("Period: %s, compared with %s" % (fmt_period(start, end), fmt_period(pstart, pend)))
    lines.append("Sources: %s (%s)" % (", ".join(r["sources"]), tier_text))
    lines.append(sources_and_definitions_line(r))
    lines.append("")
    lines.append("Trust")
    trust_lines = []
    for c in r["checks"]:
        if c["check"] == "reconciliation":
            trust_lines.append((SEVERITY[c["status"]], recon_line(c)))
            if c.get("daily_alignment_status") == LOOK:
                trust_lines.append((1, "- Worth a Look: daily alignment: on %d of %d days where both sources loaded, the daily gap differs from the period gap of %s by more than %s (%s)." % (
                    len(c["days_misaligned"]), c["days_compared"], fmt_pct(c["gap_pct"]), fmt_pct(r["thresholds"]["daily_alignment_tolerance_pct"]),
                    join_days([dt.date.fromisoformat(x) for x in c["days_misaligned"][:6]])
                    + (", ..." if len(c["days_misaligned"]) > 6 else ""))))
        elif c["check"] == "missing_days":
            trust_lines.append((SEVERITY[c["status"]], missing_line(c, r["thresholds"])))
    for w in r["weekday_anomalies"]:
        for f in w["findings"]:
            if f["status"] == DNT:
                d = dt.date.fromisoformat(f["date"])
                trust_lines.append((2, "- Do Not Trust: %s %s had 0 %s %s against a %s median of %s. Confirm whether this is a real zero or a tracking gap." % (
                    f["weekday"], fmt_day(d), w["source"], w["metric"], f["weekday"], fmt_num(f["weekday_median"]))))
    trust_lines.sort(key=lambda t: -t[0])
    lines.extend(t[1] for t in trust_lines)
    lines.append("")

    dv = r["drivers"]
    metric_label = dv.get("metric") or "the headline metric"
    lines.append("What moved %s %s" % (dv.get("source", ""), metric_label) if dv.get("source") else "What moved the headline metric")
    if dv.get("status") == "not checked":
        lines.append("- Not checked: %s." % dv.get("note"))
    elif not dv.get("prior_period_available"):
        lines.append("- Not checked: no data in the comparison period %s." % fmt_period(pstart, pend))
    else:
        lines.append("Change vs the comparison period: %s to %s (%s%s)." % (
            fmt_num(dv["prior_total"]), fmt_num(dv["current_total"]),
            "+" if dv["total_change"] > 0 else "", fmt_num(dv["total_change"])))
        for i, t in enumerate(dv["top"], 1):
            direction = "up" if t["change"] > 0 else ("down" if t["change"] < 0 else "unchanged")
            share = ""
            if t["share_of_change_pct"] is not None:
                if abs(t["share_of_change_pct"]) <= 100:
                    share = ", %s of the net change" % fmt_pct(t["share_of_change_pct"])
                else:
                    share = ", larger than the net change of %s%s because other %s values moved the other way" % (
                        "+" if dv["total_change"] > 0 else "", fmt_num(dv["total_change"]), t["dimension"])
            lines.append("%d. %s \"%s\": %s %s%s." % (
                i, t["dimension"], t["value"], direction, fmt_num(abs(t["change"])), share))
        if dv.get("status") == "incomplete":
            lines.append("- Incomplete: the %s breakdown covers %s of the total (below %s)." % (
                dv["dimension"], fmt_pct(dv["coverage_pct"]), fmt_pct(r["thresholds"]["driver_coverage_min_pct"])))
    lines.append("")

    lines.append("Drift and anomalies")
    dr = r["drift"]
    if dr.get("status") == "not checked":
        lines.append("- Drift: not checked (%s)." % dr.get("note"))
    else:
        pct = dr["latest_week_vs_prior_4w_pct"]
        rel = "in line with"
        if pct is not None and pct < 0:
            rel = "%s below" % fmt_pct(pct)
        elif pct is not None and pct > 0:
            rel = "%s above" % fmt_pct(pct)
        streak = ""
        if dr["weeks_moved_same_direction"] >= 2 and dr["direction"] != "flat":
            streak = ", moving %s in %d of the last 4 week-over-week changes" % (
                "down" if dr["direction"] == "down" else "up", dr["weeks_moved_same_direction"])
        flag = "Worth a Look: " if dr["status"] == LOOK else ""
        lines.append("- Drift: %s%s %s in the latest week (%s) are %s the prior four-week average (%s vs %s)%s." % (
            flag, dr["source"], dr["metric"], fmt_period(dt.date.fromisoformat(dr["latest_week"][0]), dt.date.fromisoformat(dr["latest_week"][1])).split(",")[0],
            rel, fmt_num(dr["latest_week_total"]), fmt_num(dr["prior_4w_average"]), streak))
        if dr.get("missing_days_in_windows"):
            lines.append("- Drift note: %d missing day(s) fall inside the five weekly windows, so the drift figure is understated." % dr["missing_days_in_windows"])
    any_wd = False
    for w in r["weekday_anomalies"]:
        if w.get("status") == "not checked":
            lines.append("- Weekday: %s not checked (%s)." % (w["source"], w.get("note")))
            continue
        for f in w["findings"]:
            any_wd = True
            d = dt.date.fromisoformat(f["date"])
            if f["status"] == DNT:
                lines.append("- Weekday: %s %s had 0 %s %s against a %s median of %s. Confirm whether this is a tracking gap." % (
                    f["weekday"], fmt_day(d), w["source"], w["metric"], f["weekday"], fmt_num(f["weekday_median"])))
            else:
                lines.append("- Weekday: Worth a Look: %s %s had %s %s %s against a %s median of %s." % (
                    f["weekday"], fmt_day(d), fmt_num(f["value"]), w["source"], w["metric"], f["weekday"], fmt_num(f["weekday_median"])))
        if not w["findings"]:
            lines.append("- Weekday: %s %s in the last 7 days stayed within 0.5x to 2x of each weekday's median." % (w["source"], w["metric"]))
    lines.append("")

    lines.append("Goal pacing")
    p = r.get("pacing")
    if not p:
        lines.append("- No goal given. Pass --goal (and --period-days or --goal-start/--goal-end) to check pacing.")
    else:
        label = p.get("label") or ("%s %s" % (p["source"], p["metric"]))
        if p["status"] == "Reached":
            lines.append("- %s: %s of %s. Reached." % (label, fmt_num(p["figure_so_far"]), fmt_num(p["goal"])))
        elif p["required_per_day"] is None:
            lines.append("- %s: %s of %s. %s." % (label, fmt_num(p["figure_so_far"]), fmt_num(p["goal"]), p["status"]))
        else:
            lines.append("- %s: %s of %s as of %s, %d days left. Required run-rate is %s per day; the last %d days brought %s per day. %s." % (
                label, fmt_num(p["figure_so_far"]), fmt_num(p["goal"]), fmt_day(dt.date.fromisoformat(p["as_of"])),
                p["remaining_days"], fmt_num(p["required_per_day"], 1), p["recent_rate_days"],
                fmt_num(p["recent_per_day"], 1) if p["recent_per_day"] is not None else "n/a", p["status"]))
        lines.append("- Pacing here is a straight line from your export.")
    lines.append("")

    lines.append(next_step(r))
    if r.get("definitions"):
        sem = r["definitions"]
        lines.append("")
        lines.append("Definitions applied")
        for d in sem["definitions"]:
            lines.append("- define: %s = %s" % (d["metric"], d["definition"]))
        for d in sem["sources_of_truth"]:
            lines.append("- source_of_truth: %s = %s" % (d["metric"], d["source"]))
        for d in sem["aliases"]:
            lines.append("- alias: %s = %s" % (d["alias"], d["metric"]))
    if r.get("conflicts"):
        lines.append("")
        lines.append("Conflicts")
        for c in r["conflicts"]:
            lines.append("- %s: %s" % (c["type"], c["detail"]))
    if r["rules_notes"]:
        lines.append("")
        lines.append("Rules applied from your rules file:")
        for n in r["rules_notes"]:
            lines.append("- %s" % n)
    if r["upgrade_line"]:
        lines.append("")
        lines.append(UPGRADE_LINE)
    return "\n".join(lines)


def recon_line(c):
    if c.get("gap_pct") is None:
        return "- %s: %s could not be compared because %s." % (c["status"], c["pair"], c.get("note", "one side is missing"))
    a, b = c["pair"].split(" vs ")
    line = "- %s: %s (%s) and %s (%s) differ by %s over the same dates." % (
        c["status"], a, fmt_num(c["primary_total"]), b, fmt_num(c["secondary_total"]), fmt_pct(c["gap_pct"]))
    if c.get("discrepancy_type") == DEFINITIONAL:
        line += " Definitional contradiction: %s" % c["discrepancy_detail"]
    elif c.get("discrepancy_type") == NUMERIC:
        line += " Numeric discrepancy: %s" % c["discrepancy_detail"]
    return line


def missing_line(c, th):
    src = c["source"]
    missing = [dt.date.fromisoformat(x) for x in c["missing_days"]]
    zeros = [dt.date.fromisoformat(x) for x in c["zero_days"]]
    if not missing and c["status"] == PASSED:
        z = ""
        if zeros:
            z = " %s with a recorded 0 (%s) %s present, not missing." % (
                "The day" if len(zeros) == 1 else "The %d days" % len(zeros), join_days(zeros),
                "is" if len(zeros) == 1 else "are")
        return "- Passed: %s is present for every day in the range.%s" % (src, z)
    parts = []
    if missing:
        parts.append("%s has no rows for %s. %s missing, not zero." % (
            src, join_days(missing), "That day is" if len(missing) == 1 else "Those days are"))
    if c["lag_days"] > th["source_lag_do_not_trust_days"]:
        parts.append("%s last loaded %s, %d days behind the other sources." % (
            src, fmt_day(dt.date.fromisoformat(c["last_day_loaded"])) if c["last_day_loaded"] else "never", c["lag_days"]))
    if c["status"] == DNT and c.get("estimated_headline_impact_pct") is not None and len(missing) > th["source_lag_do_not_trust_days"]:
        parts.append("Filling them from the same weekdays suggests the total is understated by about %s." % fmt_pct(c["estimated_headline_impact_pct"]))
    if zeros:
        parts.append("Recorded zeros on %s are present, not missing; see the weekday check for whether a zero is real." % join_days(zeros))
    return "- %s: %s" % (c["status"], " ".join(parts))


def next_step(r):
    todo = []
    for c in r["checks"]:
        if c["check"] == "reconciliation" and c["status"] != PASSED:
            todo.append("resolve the %s gap" % c["pair"])
        if c["check"] == "missing_days" and c["status"] != PASSED:
            n = len(c["missing_days"])
            if n:
                todo.append("confirm the %d missing %s day%s" % (n, c["source"], "" if n == 1 else "s"))
            else:
                todo.append("refresh %s" % c["source"])
    for w in r["weekday_anomalies"]:
        for f in w["findings"]:
            if f["status"] == DNT:
                todo.append("confirm the zero on %s in %s" % (fmt_day(dt.date.fromisoformat(f["date"])), w["source"]))
    if not todo:
        return "Before the board meeting: nothing in the trust checks blocks using these figures."
    if len(todo) > 1:
        text = ", ".join(todo[:-1]) + ", and " + todo[-1]
    else:
        text = todo[0]
    return "Before the board meeting: %s." % text


# --------------------------------------------------------------------------
# CLI
# --------------------------------------------------------------------------

def build_parser():
    p = argparse.ArgumentParser(
        prog="audit.py",
        description="Deterministic metric trust audit: missing days, reconciliation, drivers, drift, weekday anomalies, goal pacing.",
    )
    p.add_argument("--primary", help="Primary source CSV/TSV (use '-' for a pasted table on stdin)")
    p.add_argument("--secondary", help="Secondary source CSV/TSV to reconcile against the primary")
    p.add_argument("--hubspot", help="HubSpot export (alias for a source input)")
    p.add_argument("--ga4", help="GA4 export (alias for a source input)")
    p.add_argument("--ads", help="Google Ads export (alias for a source input)")
    p.add_argument("--gsc", help="Search Console export (alias for a source input)")
    p.add_argument("--primary-label", help="Display name for the primary source")
    p.add_argument("--secondary-label", help="Display name for the secondary source")
    p.add_argument("--date-col", help="Date column name (auto-detected by default)")
    p.add_argument("--metric-col", help="Metric column name (auto-detected by default)")
    p.add_argument("--dim-col", help="Breakdown dimension column (auto-detected by default)")
    p.add_argument("--from", dest="from_", help="Start of the audit range (YYYY-MM-DD)")
    p.add_argument("--to", help="End of the audit range (YYYY-MM-DD). Default: last date in the data")
    p.add_argument("--goal", type=float, help="Goal target for pacing")
    p.add_argument("--period-days", type=int, help="Length of the goal period in days")
    p.add_argument("--goal-start", help="Goal period start (YYYY-MM-DD)")
    p.add_argument("--goal-end", help="Goal period end (YYYY-MM-DD)")
    p.add_argument("--goal-source", help="Which source the goal is measured on (default: primary)")
    p.add_argument("--rules", default=None, help="Rules file, e.g. ~/.metric-agents/rules.md")
    p.add_argument("--tier", type=int, choices=[1, 2, 3], default=3, help="Tier the data came from (2 = raw connectors, 3 = CSV). Default 3")
    p.add_argument("--format", choices=["markdown", "json"], default="markdown", help="Output format. Default markdown")
    p.add_argument("--json", action="store_true", help="Same as --format json")
    p.add_argument("--version", action="version", version="metric-audit " + VERSION)
    return p


def main(argv=None):
    argv = list(sys.argv[1:] if argv is None else argv)
    if argv and argv[0] == "audit":
        argv = argv[1:]
    args = build_parser().parse_args(argv)
    # --period-days doubles as the default audit window only when no goal is set
    # and no explicit range is given; otherwise the audit window defaults to 28 days.
    args.period_days_range = None
    try:
        result = run_audit(args)
    except AuditError as e:
        sys.stderr.write("metric-audit: %s\n" % e)
        return 2
    if args.json or args.format == "json":
        out = OrderedDict((k, v) for k, v in result.items() if k != "markdown")
        sys.stdout.write(json.dumps(out, indent=2) + "\n")
    else:
        sys.stdout.write(result["markdown"] + "\n")
    return 0


if __name__ == "__main__":
    sys.exit(main())
