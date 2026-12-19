# SPDX-License-Identifier: MIT
# Copyright (c) 2026 Level Up World LLC
import os
import tempfile
import unittest

from tests.helpers import *  # noqa
from c2a.contract import contract_from_dict
from c2a.generator import Feedback, RuleRepairGenerator, ScriptedGenerator
from c2a.loop import run_task
from c2a.scenarios import PAGE_PROGRAM, INJ
from c2a.store import ArtifactStore

OK_PAGE = "print('<p>ok</p>')"
BAD_PAGE = "print('<div>no paragraph</div>')"
C = {"id": "loop-t", "artifact_type": "html", "generator_language": "python", "max_repair_iterations": 2,
     "requirements": [{"id": "has_p", "kind": "element_count", "params": {"selector": "p"}}]}


class LoopTests(unittest.TestCase):
    def setUp(self):
        self.td = tempfile.TemporaryDirectory()
        self.store = ArtifactStore(self.td.name)

    def tearDown(self):
        self.td.cleanup()

    def test_first_pass_promotes(self):
        r = run_task(contract_from_dict(C), ScriptedGenerator([OK_PAGE]), self.store)
        self.assertEqual((r.outcome, len(r.attempts), r.promoted_version), ("accepted_first_pass", 1, 1))
        self.assertIn("<p>ok</p>", self.store.current_text("loop-t"))

    def test_exec_ok_but_requirements_fail_then_repaired(self):
        r = run_task(contract_from_dict(C), ScriptedGenerator([BAD_PAGE, OK_PAGE]), self.store)
        a1, a2 = r.attempts
        self.assertTrue(a1.executed_ok)
        self.assertFalse(a1.requirements_ok)      # the paper's point: executes cleanly, still not complete
        self.assertEqual(a1.failed, ["has_p"])
        self.assertTrue(a2.requirements_ok)
        self.assertEqual(r.outcome, "accepted_after_repair")

    def test_unaccepted_candidate_is_never_promoted(self):
        r = run_task(contract_from_dict(C), ScriptedGenerator([BAD_PAGE, BAD_PAGE + "\n# v2", BAD_PAGE + "\n# v3"]), self.store)
        self.assertEqual((r.outcome, r.stop_reason, len(r.attempts)), ("rolled_back", "max_iterations", 3))
        self.assertIsNone(self.store.current_text("loop-t"))

    def test_rollback_keeps_previous_live_version(self):
        run_task(contract_from_dict(C), ScriptedGenerator([OK_PAGE]), self.store)
        before = self.store.current_text("loop-t")
        r = run_task(contract_from_dict(C), ScriptedGenerator([BAD_PAGE, BAD_PAGE + "\n#2", BAD_PAGE + "\n#3"]), self.store)
        self.assertEqual((r.outcome, r.kept_version), ("rolled_back", 1))
        self.assertEqual(self.store.current_text("loop-t"), before)

    def test_attempt_cap_is_one_plus_repairs(self):
        for m in (0, 1, 4):
            d = dict(C, id="cap%d" % m, max_repair_iterations=m)
            codes = [BAD_PAGE + "\n#%d" % i for i in range(10)]
            r = run_task(contract_from_dict(d), ScriptedGenerator(codes), self.store)
            self.assertEqual(len(r.attempts), 1 + m)

    def test_no_progress_guard(self):
        r = run_task(contract_from_dict(C), ScriptedGenerator([BAD_PAGE]), self.store)   # same code every time
        self.assertEqual((r.stop_reason, len(r.attempts)), ("no_progress", 1))

    def test_cost_cap_stops_before_overspend(self):
        d = dict(C, id="cost", max_cost_usd=1.0, max_repair_iterations=4)
        codes = [BAD_PAGE + "\n#%d" % i for i in range(10)]
        r = run_task(contract_from_dict(d), ScriptedGenerator(codes, cost_usd=0.6), self.store)
        self.assertEqual((r.stop_reason, len(r.attempts)), ("cost_cap", 1))
        self.assertLessEqual(r.total_cost_usd, 1.0)

    def test_sandbox_violation_is_stage_a_fail_and_stage_b_not_run(self):
        r = run_task(contract_from_dict(C), ScriptedGenerator(["import socket\nprint('<p>x</p>')", OK_PAGE]), self.store)
        a1 = r.attempts[0]
        self.assertFalse(a1.executed_ok)
        self.assertIsNone(a1.stage_b)
        self.assertEqual(a1.stage_a.category, "sandbox_violation")
        self.assertEqual(r.outcome, "accepted_after_repair")

    def test_staging_has_every_executed_artifact(self):
        run_task(contract_from_dict(C), ScriptedGenerator([BAD_PAGE, OK_PAGE]), self.store)
        self.assertTrue(os.path.exists(os.path.join(self.td.name, "staging", "loop-t", "attempt-1.html")))
        self.assertTrue(os.path.exists(os.path.join(self.td.name, "staging", "loop-t", "attempt-2.html")))

    def test_feedback_keys(self):
        self.assertEqual(Feedback("ok", ["a", "b"], {}).keys(), ["B:a", "B:b"])
        self.assertEqual(Feedback("timeout", [], {}).keys(), ["A:timeout"])


class RuleRepairTests(unittest.TestCase):
    def gen(self, **kw):
        return RuleRepairGenerator(PAGE_PROGRAM, ["missing_alt", "no_lang"], {"B:img_alt": "missing_alt", "B:html_lang": "no_lang"}, **kw)

    def test_repair_removes_only_reported_defects(self):
        g = self.gen()
        c = contract_from_dict(page_contract("rr"))
        g.propose(c, 1, None)
        cand = g.propose(c, 2, Feedback("ok", ["img_alt"], {}))
        self.assertEqual(cand.meta["defects"], ["no_lang"])

    def test_unknown_failure_changes_nothing(self):
        g = self.gen()
        c = contract_from_dict(page_contract("rr"))
        a = g.propose(c, 1, None)
        b = g.propose(c, 2, Feedback("ok", ["something_else"], {}))
        self.assertEqual(a.code, b.code)

    def test_regress_map_introduces_defect(self):
        g = RuleRepairGenerator(PAGE_PROGRAM, ["missing_alt"], {"B:img_alt": "missing_alt"}, regress_map={"missing_alt": "footer_rewritten"})
        c = contract_from_dict(page_contract("rr"))
        g.propose(c, 1, None)
        self.assertEqual(g.propose(c, 2, Feedback("ok", ["img_alt"], {})).meta["defects"], ["footer_rewritten"])

    def test_injection_present_only_when_defect_active(self):
        g = RuleRepairGenerator(PAGE_PROGRAM, ["import_socket"], {"A:sandbox_violation": "import_socket"}, injections=INJ)
        c = contract_from_dict(page_contract("rr"))
        self.assertIn("import socket", g.propose(c, 1, None).code)
        self.assertNotIn("import socket", g.propose(c, 2, Feedback("sandbox_violation", [], {})).code)

    def test_churn_varies_code(self):
        g = self.gen(churn=True)
        c = contract_from_dict(page_contract("rr"))
        self.assertNotEqual(g.propose(c, 1, None).code, g.propose(c, 2, Feedback("ok", [], {})).code)


from c2a.scenarios import page_contract  # noqa: E402

if __name__ == "__main__":
    unittest.main()
