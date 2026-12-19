# SPDX-License-Identifier: MIT
# Copyright (c) 2026 Level Up World LLC
import tempfile
import unittest

from tests.helpers import *  # noqa
from c2a.contract import contract_from_dict
from c2a.generator import ScriptedGenerator
from c2a.llm_adapter import CannedBackend, LLMGenerator, build_prompt
from c2a.loop import run_task
from c2a.store import ArtifactStore

C = {"id": "ho", "artifact_type": "html", "generator_language": "python", "max_repair_iterations": 2, "brief": "b",
     "requirements": [
         {"id": "has_p", "kind": "element_count", "params": {"selector": "p"}, "description": "visible requirement"},
         {"id": "secret_check", "kind": "text_present", "holdout": True, "params": {"pattern": "SKU-\\d+"}, "description": "hidden acceptance requirement"}]}
SEES_ONLY_VISIBLE = "print('<p>hello</p>')"
PASSES_BOTH = "print('<p>hello SKU-123</p>')"


class HoldoutTests(unittest.TestCase):
    def run_it(self, gen, contract=None):
        with tempfile.TemporaryDirectory() as td:
            return run_task(contract_from_dict(contract or C), gen, ArtifactStore(td))

    def test_holdout_failure_blocks_acceptance(self):
        r = self.run_it(ScriptedGenerator([SEES_ONLY_VISIBLE, SEES_ONLY_VISIBLE + "\n#2", SEES_ONLY_VISIBLE + "\n#3"]))
        self.assertEqual(r.outcome, "rolled_back")
        self.assertEqual(r.attempts[0].failed, ["secret_check"])
        self.assertTrue(r.attempts[0].executed_ok)

    def test_holdout_pass_allows_acceptance(self):
        self.assertEqual(self.run_it(ScriptedGenerator([PASSES_BOTH])).outcome, "accepted_first_pass")

    def test_holdout_details_never_reach_feedback(self):
        seen = []

        class Spy(ScriptedGenerator):
            def propose(self, contract, iteration, feedback):
                seen.append(feedback)
                return super().propose(contract, iteration, feedback)
        self.run_it(Spy([SEES_ONLY_VISIBLE, PASSES_BOTH]))
        fb = seen[1]
        self.assertEqual(fb.failed_ids, [])
        self.assertNotIn("secret_check", fb.observations)
        self.assertNotIn("secret_check", " ".join(fb.keys()))
        self.assertEqual(fb.hidden_failures, 1)

    def test_prompt_hides_holdout_requirement_and_details(self):
        c = contract_from_dict(C)
        p = build_prompt(c, None)
        self.assertIn("visible requirement", p)
        self.assertNotIn("hidden acceptance requirement", p)
        self.assertIn("reserved acceptance checks exist", p)

    def test_repair_signal_counts_only(self):
        be = CannedBackend([SEES_ONLY_VISIBLE, PASSES_BOTH])
        with tempfile.TemporaryDirectory() as td:
            r = run_task(contract_from_dict(C), LLMGenerator(be), ArtifactStore(td))
        self.assertEqual(r.outcome, "accepted_after_repair")
        self.assertIn("1 reserved acceptance check(s) also failed", be.prompts[1])
        self.assertNotIn("SKU", be.prompts[1])


if __name__ == "__main__":
    unittest.main()
