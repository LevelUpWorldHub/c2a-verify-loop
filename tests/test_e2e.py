# SPDX-License-Identifier: MIT
# Copyright (c) 2026 Level Up World LLC
import json
import os
import socket
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

from tests.helpers import *  # noqa
from tests.helpers import ROOT
from c2a.report import metrics, run_scenario, run_suite
from c2a.scenarios import all_scenarios, scenario_by_name
from c2a.store import ArtifactStore

CLI = os.path.join(ROOT, "c2a_loop.py")


def cli(*args):
    return subprocess.run([sys.executable, CLI, *args], capture_output=True, text=True, timeout=120)


class ScenarioTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.td = tempfile.TemporaryDirectory()
        cls.rep = run_suite(os.path.join(cls.td.name, "run"))
        cls.by = {s["scenario"]: s for s in cls.rep["scenarios"]}

    @classmethod
    def tearDownClass(cls):
        cls.td.cleanup()

    def test_eight_scenarios_all_match_expectations(self):
        self.assertEqual(len(self.by), 8)
        for s in self.by.values():
            self.assertTrue(s["matches_expectation"], s["scenario"])

    def test_s1_pass_on_v1(self):
        s = self.by["s1_pass_first_try"]
        self.assertEqual((s["outcome"], len(s["attempts"])), ("accepted_first_pass", 1))

    def test_s2_core_insight_executes_but_fails_requirements(self):
        a1 = self.by["s2_executes_but_misses_requirements"]["attempts"][0]
        self.assertTrue(a1["stage_a_passed"])
        self.assertFalse(a1["stage_b_passed"])
        self.assertEqual(set(a1["failed_requirements"]), {"img_alt", "heading_order", "cta_contrast", "html_lang"})
        self.assertTrue(self.by["s2_executes_but_misses_requirements"]["attempts"][1]["true_requirement_pass"])

    def test_s3_svg_and_s4_json_silent_defects_caught(self):
        for n, ids in (("s3_svg_chart_wrong_data_binding", {"chart_bars_match_data", "in_viewbox"}),
                       ("s4_json_dashboard_wrong_aggregation", {"total_revenue_matches", "total_orders_matches", "avg_matches", "conv_range"})):
            a1 = self.by[n]["attempts"][0]
            self.assertTrue(a1["stage_a_passed"], n)
            self.assertEqual(set(a1["failed_requirements"]), ids, n)
            self.assertEqual(self.by[n]["outcome"], "accepted_after_repair")

    def test_s5_regressing_repair_is_caught_by_keep_requirement(self):
        s = self.by["s5_repair_regresses_protected_element"]
        self.assertEqual([a["failed_requirements"] for a in s["attempts"]], [["img_alt"], ["keep_footer"], []])
        self.assertEqual(s["live_version_after"], 2)

    def test_s6_blocked_import_never_executed(self):
        a1 = self.by["s6_sandbox_violation_then_repaired"]["attempts"][0]
        self.assertEqual((a1["stage_a_passed"], a1["stage_a_category"], a1["stage_b_ran"]), (False, "sandbox_violation", False))

    def test_s7_rollback_after_max_iterations_keeps_prior_version(self):
        s = self.by["s7_unrepairable_rollback_after_max_iterations"]
        self.assertEqual((s["outcome"], s["stop_reason"], len(s["attempts"]), s["live_version_after"], s["promoted_version"]), ("rolled_back", "max_iterations", 3, 1, None))
        self.assertTrue(all(a["stage_a_passed"] and not a["true_requirement_pass"] for a in s["attempts"]))

    def test_s8_timeout_then_no_progress(self):
        s = self.by["s8_infinite_loop_no_progress"]
        self.assertEqual((s["outcome"], s["stop_reason"], s["attempts"][0]["stage_a_category"]), ("rolled_back", "no_progress", "timeout"))

    def test_headline_metrics(self):
        m = self.rep["metrics"]
        self.assertEqual(m["first_attempt"]["execution_pass_rate_pct"], 75.0)
        self.assertEqual(m["first_attempt"]["true_requirement_pass_rate_pct"], 12.5)
        self.assertEqual(m["first_attempt"]["gap_pp"], 62.5)
        self.assertEqual(m["final"]["accepted_and_promoted"], 6)
        self.assertEqual(m["repair"]["convergence_rate_pct"], 71.4)
        self.assertEqual(m["all_attempts"]["executes_but_fails_requirements"], 8)
        self.assertEqual(m["cost"]["total_usd"], 0.0)

    def test_execution_rate_never_below_true_rate(self):
        m = self.rep["metrics"]
        self.assertGreaterEqual(m["first_attempt"]["execution_pass_rate_pct"], m["first_attempt"]["true_requirement_pass_rate_pct"])
        self.assertGreaterEqual(m["all_attempts"]["execution_pass_rate_pct"], m["all_attempts"]["true_requirement_pass_rate_pct"])

    def test_reports_written(self):
        base = os.path.join(self.td.name, "run")
        j = json.load(open(os.path.join(base, "report.json")))
        md = open(os.path.join(base, "report.md")).read()
        self.assertIn("SYNTHETIC", j["synthetic_notice"])
        self.assertIn("Execution Pass Rate vs True Requirement Pass Rate", md)
        self.assertIn("62.5 pp", md)

    def test_promoted_files_only_inside_out_dir(self):
        base = os.path.join(self.td.name, "run", "store", "promoted")
        self.assertTrue(os.path.isdir(base))
        self.assertEqual(len(os.listdir(base)), 7)       # s8 never promoted anything and had no prior version: no directory

    def test_unaccepted_artifacts_not_in_promoted(self):
        art = os.path.join(self.td.name, "run", "store", "promoted", "s7-storefront-hardfail", "artifact.html")
        self.assertNotIn("<script", open(art).read())

    def test_deterministic_rerun_identical_metrics(self):
        with tempfile.TemporaryDirectory() as t2:
            r2 = run_suite(os.path.join(t2, "r"))
        self.assertEqual(r2["metrics"], self.rep["metrics"])

    def test_run_single_scenario(self):
        with tempfile.TemporaryDirectory() as t:
            r = run_scenario(scenario_by_name("s2"), ArtifactStore(t))
            self.assertEqual(r.outcome, "accepted_after_repair")

    def test_metrics_empty_safe(self):
        self.assertEqual(metrics([])["tasks"], 0)


class NoNetworkTests(unittest.TestCase):
    def test_full_suite_with_sockets_disabled(self):
        def boom(*a, **k):
            raise AssertionError("network access attempted")
        with tempfile.TemporaryDirectory() as t, mock.patch.object(socket, "socket", boom), mock.patch.object(socket, "create_connection", boom), \
                mock.patch.object(socket, "getaddrinfo", boom):
            rep = run_suite(os.path.join(t, "r"))
        self.assertTrue(all(s["matches_expectation"] for s in rep["scenarios"]))

    def test_package_source_has_no_network_imports(self):
        bad = {"socket", "ssl", "http", "urllib", "ftplib", "smtplib", "requests", "httpx", "aiohttp", "asyncio", "webbrowser"}
        import ast
        for d, _, fs in os.walk(os.path.join(ROOT, "c2a")):
            for f in fs:
                if f.endswith(".py"):
                    for n in ast.walk(ast.parse(open(os.path.join(d, f)).read())):
                        mods = [x.name for x in n.names] if isinstance(n, ast.Import) else [n.module or ""] if isinstance(n, ast.ImportFrom) else []
                        for m in mods:
                            self.assertNotIn(m.split(".")[0], bad, "%s imports %s" % (f, m))


class CliTests(unittest.TestCase):
    def test_run_single_exit0(self):
        with tempfile.TemporaryDirectory() as t:
            p = cli("run", "--scenario", "s1", "--out", os.path.join(t, "o"))
            self.assertEqual(p.returncode, 0, p.stderr)
            self.assertIn("dry-run", p.stdout)

    def test_live_mode_refused_exit5(self):
        p = cli("run", "--mode", "live")
        self.assertEqual(p.returncode, 5)
        self.assertIn("REFUSED", p.stderr)

    def test_live_mode_still_refused_with_approval_ref(self):
        p = cli("run", "--mode", "live", "--l1-approval-ref", "L1-2026-12-owner-ok")
        self.assertEqual(p.returncode, 5)
        self.assertIn("ships no transport", p.stderr)

    def test_export_validate_verify_roundtrip(self):
        with tempfile.TemporaryDirectory() as t:
            self.assertEqual(cli("export-contracts", "--out", t).returncode, 0)
            cf = os.path.join(t, "s2-storefront-grid.contract.json")
            self.assertEqual(cli("validate-contract", cf).returncode, 0)
            good = os.path.join(t, "good.html")
            bad = os.path.join(t, "bad.html")
            open(bad, "w").write("<html><body><h1>x</h1></body></html>")
            p = cli("verify", "--contract", cf, "--artifact", bad)
            self.assertEqual(p.returncode, 2)
            self.assertIn('"accepted": false', p.stdout)

    def test_validate_bad_contract_exit3(self):
        with tempfile.TemporaryDirectory() as t:
            f = os.path.join(t, "c.json")
            json.dump({"id": "Bad"}, open(f, "w"))
            self.assertEqual(cli("validate-contract", f).returncode, 3)

    def test_rollback_cli(self):
        with tempfile.TemporaryDirectory() as t:
            s = ArtifactStore(os.path.join(t, "st"))
            s.promote("c", "html", "one\n", {})
            s.promote("c", "html", "two\n", {})
            p = cli("rollback", "--store", os.path.join(t, "st"), "--contract-id", "c", "--ext", "html")
            self.assertEqual(p.returncode, 0)
            self.assertIn("now: 1", p.stdout)


if __name__ == "__main__":
    unittest.main()
