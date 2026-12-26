#!/usr/bin/env python3
"""Tests for scripts/audit.py. Standard library only."""
import csv
import datetime as dt
import json
import os
import subprocess
import sys
import tempfile
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SCRIPT = os.path.join(ROOT, "scripts", "audit.py")
EXAMPLES = os.path.join(ROOT, "examples")
sys.path.insert(0, os.path.join(ROOT, "scripts"))
import audit  # noqa: E402


def write_csv(path, rows, header=("date", "channel", "value")):
    with open(path, "w", newline="", encoding="utf-8") as fh:
        w = csv.writer(fh)
        w.writerow(header)
        w.writerows(rows)


def series(start, days, value_fn, channels=("A", "B")):
    rows = []
    for i in range(days):
        d = start + dt.timedelta(days=i)
        for ch in channels:
            rows.append((d.isoformat(), ch, value_fn(d, ch)))
    return rows


def run_cli(args, stdin=None):
    proc = subprocess.run(
        [sys.executable, SCRIPT] + args,
        input=stdin,
        text=True,
        capture_output=True,
        cwd=ROOT,
    )
    return proc


class TempDir(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.dir = self.tmp.name

    def tearDown(self):
        self.tmp.cleanup()

    def path(self, name):
        return os.path.join(self.dir, name)


START = dt.date(2026, 10, 26)
END = dt.date(2026, 12, 20)
DAYS = (END - START).days + 1


class TestParsing(TempDir):
    def test_date_formats(self):
        self.assertEqual(audit.parse_date("2026-12-06"), dt.date(2026, 12, 6))
        self.assertEqual(audit.parse_date("12/06/2026"), dt.date(2026, 12, 6))
        self.assertEqual(audit.parse_date("2026-12-06T10:00:00"), dt.date(2026, 12, 6))
        self.assertIsNone(audit.parse_date("not a date"))
        self.assertIsNone(audit.parse_date(""))

    def test_numbers(self):
        self.assertEqual(audit.parse_number("1,234"), 1234.0)
        self.assertEqual(audit.parse_number("$12.5"), 12.5)
        self.assertEqual(audit.parse_number("(3)"), -3.0)
        self.assertIsNone(audit.parse_number(""))

    def test_header_aliases(self):
        p = self.path("aliased.csv")
        write_csv(p, [("2026-12-01", "Search", "4"), ("2026-12-02", "Search", "5")],
                  header=("Session Date", "Channel", "Key Events"))
        src = audit.load_source("primary", "GA4", p)
        self.assertEqual(src.daily[dt.date(2026, 12, 1)], 4.0)
        self.assertEqual(src.dim_name, "Channel")


class TestMissingDays(TempDir):
    def test_missing_day_is_not_zero(self):
        rows = series(START, DAYS, lambda d, ch: 5)
        rows = [r for r in rows if r[0] not in ("2026-12-06", "2026-12-07")]
        rows = [(a, b, 0 if a == "2026-12-10" else c) for a, b, c in rows]
        p = self.path("primary.csv")
        write_csv(p, rows)
        src = audit.load_source("primary", "GA4", p)
        result = audit.check_missing_days(src, dt.date(2026, 11, 23), END, dict(audit.DEFAULTS), END)
        self.assertEqual(result["missing_days"], ["2026-12-06", "2026-12-07"])
        self.assertEqual(result["zero_days"], ["2026-12-10"])
        self.assertEqual(result["status"], audit.LOOK)
        self.assertNotIn("2026-12-10", result["missing_days"])

    def test_real_zero_alone_passes_missing_check(self):
        rows = series(START, DAYS, lambda d, ch: 0 if d == dt.date(2026, 12, 10) else 4)
        p = self.path("zeros.csv")
        write_csv(p, rows)
        src = audit.load_source("primary", "HubSpot", p)
        result = audit.check_missing_days(src, dt.date(2026, 11, 23), END, dict(audit.DEFAULTS), END)
        self.assertEqual(result["missing_days"], [])
        self.assertEqual(result["zero_days"], ["2026-12-10"])
        self.assertEqual(result["status"], audit.PASSED)

    def test_source_lag_over_two_days_is_do_not_trust(self):
        rows = series(START, DAYS, lambda d, ch: 3)
        rows = [r for r in rows if r[0] <= "2026-12-16"]
        p = self.path("lag.csv")
        write_csv(p, rows)
        src = audit.load_source("primary", "Google Ads", p)
        result = audit.check_missing_days(src, dt.date(2026, 11, 23), END, dict(audit.DEFAULTS), END)
        self.assertEqual(result["lag_days"], 4)
        self.assertEqual(result["status"], audit.DNT)

    def test_many_missing_days_that_move_headline_are_do_not_trust(self):
        rows = series(START, DAYS, lambda d, ch: 5)
        drop = {"2026-12-01", "2026-12-02", "2026-12-03", "2026-12-04"}
        rows = [r for r in rows if r[0] not in drop]
        p = self.path("many.csv")
        write_csv(p, rows)
        src = audit.load_source("primary", "GA4", p)
        result = audit.check_missing_days(src, dt.date(2026, 11, 23), END, dict(audit.DEFAULTS), END)
        self.assertEqual(len(result["missing_days"]), 4)
        self.assertEqual(result["status"], audit.DNT)


class TestReconciliation(TempDir):
    def load_pair(self, primary_value, secondary_value, drop_secondary=False):
        a = self.path("a.csv")
        b = self.path("b.csv")
        write_csv(a, series(START, DAYS, lambda d, ch: primary_value))
        rows = series(START, DAYS, lambda d, ch: secondary_value)
        if drop_secondary:
            rows = [r for r in rows if not ("2026-11-23" <= r[0] <= "2026-12-20")]
        write_csv(b, rows)
        return (audit.load_source("primary", "GA4", a),
                audit.load_source("secondary", "HubSpot", b))

    def test_small_gap_passes(self):
        p, s = self.load_pair(10, 10)
        r = audit.check_reconciliation(p, s, dt.date(2026, 11, 23), END, dict(audit.DEFAULTS))
        self.assertEqual(r["gap_pct"], 0.0)
        self.assertEqual(r["status"], audit.PASSED)

    def test_gap_above_tolerance_is_worth_a_look(self):
        # 10 vs 8.5 per channel-day => 15% gap
        p, s = self.load_pair(10, 8.5)
        r = audit.check_reconciliation(p, s, dt.date(2026, 11, 23), END, dict(audit.DEFAULTS))
        self.assertAlmostEqual(r["gap_pct"], 15.0, places=1)
        self.assertEqual(r["totals_status"], audit.LOOK)

    def test_gap_above_25_is_do_not_trust(self):
        p, s = self.load_pair(10, 6)
        r = audit.check_reconciliation(p, s, dt.date(2026, 11, 23), END, dict(audit.DEFAULTS))
        self.assertAlmostEqual(r["gap_pct"], 40.0, places=1)
        self.assertEqual(r["status"], audit.DNT)

    def test_one_side_missing_is_do_not_trust(self):
        p, s = self.load_pair(10, 10, drop_secondary=True)
        r = audit.check_reconciliation(p, s, dt.date(2026, 11, 23), END, dict(audit.DEFAULTS))
        self.assertEqual(r["status"], audit.DNT)
        self.assertIsNone(r["gap_pct"])

    def test_rules_override_tolerance(self):
        p, s = self.load_pair(10, 8.5)
        th = dict(audit.DEFAULTS)
        th["reconciliation_tolerance_pct"] = 20
        r = audit.check_reconciliation(p, s, dt.date(2026, 11, 23), END, th)
        self.assertEqual(r["totals_status"], audit.PASSED)


class TestDrivers(TempDir):
    def test_top_three_and_share(self):
        def val(d, ch):
            cur = d >= dt.date(2026, 11, 23)
            table_prior = {"Paid": 10, "Organic": 5, "Email": 4, "Direct": 2}
            table_cur = {"Paid": 4, "Organic": 6, "Email": 4, "Direct": 2}
            return (table_cur if cur else table_prior)[ch]
        p = self.path("drivers.csv")
        write_csv(p, series(START, DAYS, val, channels=("Paid", "Organic", "Email", "Direct")))
        src = audit.load_source("primary", "HubSpot", p)
        start, end = dt.date(2026, 11, 23), END
        prior_end = start - dt.timedelta(days=1)
        prior_start = prior_end - dt.timedelta(days=27)
        r = audit.check_drivers(src, start, end, prior_start, prior_end, dict(audit.DEFAULTS))
        self.assertEqual(len(r["top"]), 3)
        self.assertEqual(r["top"][0]["value"], "Paid")
        self.assertLess(r["top"][0]["change"], 0)
        self.assertEqual(r["status"], "informational")
        self.assertAlmostEqual(r["coverage_pct"], 100.0, places=1)

    def test_no_dimension_is_not_checked(self):
        p = self.path("nodim.csv")
        write_csv(p, [((START + dt.timedelta(days=i)).isoformat(), 3) for i in range(DAYS)],
                  header=("date", "deals"))
        src = audit.load_source("primary", "HubSpot", p)
        self.assertIsNone(audit.driver_source(src, None))
        r = audit.check_drivers(None, dt.date(2026, 11, 23), END, START, dt.date(2026, 11, 22), dict(audit.DEFAULTS))
        self.assertEqual(r["status"], "not checked")


class TestDriftAndWeekday(TempDir):
    def test_steady_series_has_no_drift(self):
        p = self.path("steady.csv")
        write_csv(p, series(START, DAYS, lambda d, ch: 5))
        src = audit.load_source("primary", "HubSpot", p)
        r = audit.check_drift(src, END, dict(audit.DEFAULTS))
        self.assertEqual(r["status"], audit.PASSED)
        self.assertAlmostEqual(r["latest_week_vs_prior_4w_pct"], 0.0, places=1)

    def test_silent_decline_is_worth_a_look(self):
        # Step down each week across the last five weeks.
        def val(d, ch):
            weeks_from_end = (END - d).days // 7
            level = {4: 10, 3: 9, 2: 8, 1: 7, 0: 5}.get(weeks_from_end, 10)
            return level
        p = self.path("drift.csv")
        write_csv(p, series(START, DAYS, val))
        src = audit.load_source("primary", "HubSpot", p)
        r = audit.check_drift(src, END, dict(audit.DEFAULTS))
        self.assertEqual(r["direction"], "down")
        self.assertLess(r["latest_week_vs_prior_4w_pct"], -15)
        self.assertGreaterEqual(r["weeks_moved_same_direction"], 3)
        self.assertEqual(r["status"], audit.LOOK)

    def test_short_history_not_checked(self):
        p = self.path("short.csv")
        write_csv(p, series(dt.date(2026, 12, 10), 11, lambda d, ch: 4))
        src = audit.load_source("primary", "HubSpot", p)
        r = audit.check_drift(src, END, dict(audit.DEFAULTS))
        self.assertEqual(r["status"], "not checked")

    def test_zero_on_normally_busy_weekday_is_do_not_trust(self):
        rows = series(START, DAYS, lambda d, ch: 6)
        rows = [(a, b, 0 if a == "2026-12-15" else c) for a, b, c in rows]
        p = self.path("zero.csv")
        write_csv(p, rows)
        src = audit.load_source("primary", "GA4", p)
        r = audit.check_weekday(src, END, dict(audit.DEFAULTS))
        self.assertEqual(r["status"], audit.DNT)
        self.assertEqual(r["findings"][0]["date"], "2026-12-15")
        self.assertEqual(r["findings"][0]["value"], 0)

    def test_weekday_outlier_is_worth_a_look(self):
        rows = series(START, DAYS, lambda d, ch: 6)
        rows = [(a, b, 1 if a == "2026-12-16" else c) for a, b, c in rows]
        p = self.path("low.csv")
        write_csv(p, rows)
        src = audit.load_source("primary", "GA4", p)
        r = audit.check_weekday(src, END, dict(audit.DEFAULTS))
        self.assertEqual(r["status"], audit.LOOK)
        self.assertTrue(any(f["date"] == "2026-12-16" for f in r["findings"]))

    def test_missing_day_is_not_a_weekday_zero(self):
        rows = series(START, DAYS, lambda d, ch: 6)
        rows = [r for r in rows if r[0] != "2026-12-15"]
        p = self.path("gap.csv")
        write_csv(p, rows)
        src = audit.load_source("primary", "GA4", p)
        r = audit.check_weekday(src, END, dict(audit.DEFAULTS))
        self.assertFalse(any(f["date"] == "2026-12-15" for f in r["findings"]))


class TestPacing(TempDir):
    def test_behind_and_at_risk(self):
        p = self.path("pace.csv")
        write_csv(p, series(START, DAYS, lambda d, ch: 2))
        src = audit.load_source("primary", "HubSpot", p)
        r = audit.check_pacing(src, 2000, dt.date(2026, 10, 1), dt.date(2026, 12, 31), END, dict(audit.DEFAULTS))
        self.assertTrue(r["status"].startswith("Behind"))
        self.assertGreater(r["required_per_day"], r["recent_per_day"])
        self.assertEqual(r["method"], "straight line")
        self.assertEqual(r["remaining_days"], 11)

    def test_reached(self):
        p = self.path("reached.csv")
        write_csv(p, series(START, DAYS, lambda d, ch: 20))
        src = audit.load_source("primary", "HubSpot", p)
        r = audit.check_pacing(src, 100, dt.date(2026, 10, 26), dt.date(2026, 12, 31), END, dict(audit.DEFAULTS))
        self.assertEqual(r["status"], "Reached")

    def test_on_track(self):
        p = self.path("track.csv")
        write_csv(p, series(START, DAYS, lambda d, ch: 10))
        src = audit.load_source("primary", "HubSpot", p)
        so_far = sum(src.daily.values())
        # Goal close to current pace through the end of the period.
        goal = so_far + 11 * 20 * 0.9
        r = audit.check_pacing(src, goal, START, dt.date(2026, 12, 31), END, dict(audit.DEFAULTS))
        self.assertEqual(r["status"], "On track")


class TestVerdictsAndCli(TempDir):
    def clean_pair(self):
        a = self.path("hubspot_deals.csv")
        b = self.path("ga4_conversions.csv")
        write_csv(a, series(START, DAYS, lambda d, ch: 5), header=("date", "channel", "deals"))
        write_csv(b, series(START, DAYS, lambda d, ch: 5), header=("date", "channel", "conversions"))
        return a, b

    def test_clean_pass(self):
        a, b = self.clean_pair()
        proc = run_cli(["--primary", a, "--secondary", b, "--from", "2026-11-23", "--to", "2026-12-20"])
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertIn("METRIC AUDIT: Passed", proc.stdout)
        self.assertNotIn("connect the Metric Agents MCP server", proc.stdout)

    def test_example_is_do_not_trust(self):
        proc = run_cli([
            "--hubspot", os.path.join(EXAMPLES, "hubspot_deals.csv"),
            "--ga4", os.path.join(EXAMPLES, "ga4_conversions.csv"),
            "--from", "2026-11-23", "--to", "2026-12-20",
            "--goal", "750", "--goal-start", "2026-10-01", "--period-days", "92",
        ])
        self.assertEqual(proc.returncode, 0, proc.stderr)
        out = proc.stdout
        self.assertIn("METRIC AUDIT: Do Not Trust", out)
        self.assertIn("Dec 6 and Dec 7", out)
        self.assertIn("missing, not zero", out)
        self.assertIn("Paid Search", out)
        self.assertIn("Goal pacing", out)
        self.assertIn("connect the Metric Agents MCP server", out)
        self.assertIn("Tier 3", out)

    def test_json_format(self):
        proc = run_cli([
            "--primary", os.path.join(EXAMPLES, "hubspot_deals.csv"),
            "--secondary", os.path.join(EXAMPLES, "ga4_conversions.csv"),
            "--from", "2026-11-23", "--to", "2026-12-20",
            "--format", "json",
        ])
        self.assertEqual(proc.returncode, 0, proc.stderr)
        data = json.loads(proc.stdout)
        self.assertEqual(data["verdict"], "Do Not Trust")
        self.assertEqual(data["tier"], 3)
        self.assertIn("checks", data)
        self.assertIn("drivers", data)
        self.assertIn("drift", data)
        self.assertIn("pacing", data)
        names = {c["check"] for c in data["checks"]}
        self.assertIn("missing_days", names)
        self.assertIn("reconciliation", names)

    def test_json_flag_alias_and_audit_subcommand(self):
        proc = run_cli([
            "audit",
            "--primary", os.path.join(EXAMPLES, "hubspot_deals.csv"),
            "--secondary", os.path.join(EXAMPLES, "ga4_conversions.csv"),
            "--json",
        ])
        self.assertEqual(proc.returncode, 0, proc.stderr)
        data = json.loads(proc.stdout)
        self.assertIn(data["verdict"], ("Passed", "Worth a Look", "Do Not Trust"))

    def test_tier_2_label_and_tier_1_has_no_upgrade(self):
        args = [
            "--primary", os.path.join(EXAMPLES, "hubspot_deals.csv"),
            "--secondary", os.path.join(EXAMPLES, "ga4_conversions.csv"),
            "--from", "2026-11-23", "--to", "2026-12-20",
        ]
        tier2 = run_cli(args + ["--tier", "2"])
        self.assertIn("Tier 2, your connected sources", tier2.stdout)
        self.assertIn("connect the Metric Agents MCP server", tier2.stdout)
        tier1 = run_cli(args + ["--tier", "1"])
        self.assertNotIn("connect the Metric Agents MCP server", tier1.stdout)

    def test_worth_a_look_from_missing_days_only(self):
        a = self.path("hubspot_deals.csv")
        b = self.path("ga4_conversions.csv")
        write_csv(a, series(START, DAYS, lambda d, ch: 5), header=("date", "channel", "deals"))
        rows = series(START, DAYS, lambda d, ch: 5)
        rows = [r for r in rows if r[0] != "2026-12-06"]
        write_csv(b, rows, header=("date", "channel", "conversions"))
        proc = run_cli(["--primary", a, "--secondary", b, "--from", "2026-11-23", "--to", "2026-12-20", "--format", "json"])
        self.assertEqual(proc.returncode, 0, proc.stderr)
        data = json.loads(proc.stdout)
        self.assertEqual(data["verdict"], "Worth a Look")

    def test_pasted_table_stdin(self):
        rows = ["date,channel,deals"]
        for i in range(DAYS):
            d = START + dt.timedelta(days=i)
            rows.append("%s,Search,4" % d.isoformat())
        proc = run_cli(["--primary", "-", "--from", "2026-11-23", "--to", "2026-12-20"], stdin="\n".join(rows))
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertIn("METRIC AUDIT:", proc.stdout)

    def test_empty_input_errors(self):
        p = self.path("empty.csv")
        with open(p, "w") as fh:
            fh.write("")
        proc = run_cli(["--primary", p])
        self.assertEqual(proc.returncode, 2)
        self.assertIn("empty", proc.stderr)

    def test_missing_file_errors(self):
        proc = run_cli(["--primary", self.path("nope.csv")])
        self.assertEqual(proc.returncode, 2)
        self.assertIn("not found", proc.stderr)

    def test_no_input_errors(self):
        proc = run_cli([])
        self.assertEqual(proc.returncode, 2)

    def test_header_without_rows_errors(self):
        p = self.path("header.csv")
        with open(p, "w") as fh:
            fh.write("date,channel,deals\n")
        proc = run_cli(["--primary", p])
        self.assertEqual(proc.returncode, 2)

    def test_rules_file_changes_threshold(self):
        a, b = self.clean_pair()
        # Make secondary about 15% lower.
        rows = series(START, DAYS, lambda d, ch: 4.25)
        write_csv(b, rows, header=("date", "channel", "conversions"))
        rules = self.path("rules.md")
        with open(rules, "w") as fh:
            fh.write("- reconciliation_tolerance_pct: 20\n- Prefer HubSpot for deals\n")
        base = run_cli(["--primary", a, "--secondary", b, "--from", "2026-11-23", "--to", "2026-12-20", "--format", "json"])
        changed = run_cli(["--primary", a, "--secondary", b, "--from", "2026-11-23", "--to", "2026-12-20",
                           "--format", "json", "--rules", rules])
        self.assertEqual(json.loads(base.stdout)["verdict"], "Worth a Look")
        self.assertEqual(json.loads(changed.stdout)["verdict"], "Passed")
        md = run_cli(["--primary", a, "--secondary", b, "--from", "2026-11-23", "--to", "2026-12-20", "--rules", rules])
        self.assertIn("Prefer HubSpot for deals", md.stdout)

    def test_markdown_sections_in_order(self):
        proc = run_cli([
            "--primary", os.path.join(EXAMPLES, "hubspot_deals.csv"),
            "--secondary", os.path.join(EXAMPLES, "ga4_conversions.csv"),
            "--from", "2026-11-23", "--to", "2026-12-20",
            "--goal", "750", "--goal-start", "2026-10-01", "--period-days", "92",
        ])
        out = proc.stdout
        positions = [out.index(s) for s in ("METRIC AUDIT:", "Trust", "What moved", "Drift and anomalies", "Goal pacing", "Before the board meeting")]
        self.assertEqual(positions, sorted(positions))


if __name__ == "__main__":
    unittest.main()
