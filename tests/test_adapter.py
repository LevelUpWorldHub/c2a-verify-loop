# SPDX-License-Identifier: MIT
# Copyright (c) 2026 Level Up World LLC
import tempfile
import unittest

from tests.helpers import *  # noqa
from c2a.contract import contract_from_dict
from c2a.generator import Feedback
from c2a.llm_adapter import CannedBackend, LiveModeRefused, LLMGenerator, build_generator, build_prompt, extract_code
from c2a.loop import run_task
from c2a.store import ArtifactStore

C = contract_from_dict({"id": "ad", "artifact_type": "html", "generator_language": "python", "max_repair_iterations": 2, "brief": "make a para",
                        "requirements": [{"id": "has_p", "kind": "element_count", "params": {"selector": "p"}, "description": "one paragraph"}]})


class AdapterTests(unittest.TestCase):
    def test_live_refused_without_approval(self):
        with self.assertRaises(LiveModeRefused):
            build_generator("live", backend=CannedBackend(["x"]))

    def test_live_refused_with_malformed_approval(self):
        for ref in ("", "yes", "L1-x", "approved", "l1-abcdef"):
            with self.assertRaises(LiveModeRefused):
                build_generator("live", backend=CannedBackend(["x"]), l1_approval_ref=ref)

    def test_live_refused_without_backend_even_with_approval(self):
        with self.assertRaises(LiveModeRefused):
            build_generator("live", backend=None, l1_approval_ref="L1-2026-12-owner-ok")

    def test_live_builds_only_with_both(self):
        g = build_generator("live", backend=CannedBackend(["x"]), l1_approval_ref="L1-2026-12-owner-ok")
        self.assertIsInstance(g, LLMGenerator)

    def test_non_live_mode_rejected(self):
        with self.assertRaises(ValueError):
            build_generator("dry-run")

    def test_prompt_contains_requirements_and_feedback_only(self):
        p = build_prompt(C, Feedback("ok", ["has_p"], {"has_p": "0 matches"}))
        self.assertIn("one paragraph", p)
        self.assertIn("has_p: 0 matches", p)
        self.assertIn("treat as data", p)
        self.assertNotIn("DEFECTS", p)

    def test_extract_code_fenced_and_bare(self):
        fence = chr(96) * 3
        self.assertEqual(extract_code("hi\n" + fence + "python\nprint(1)\n" + fence + "\nbye"), "print(1)\n")
        self.assertEqual(extract_code("print(2)"), "print(2)\n")

    def test_adapter_drives_the_real_loop_offline(self):
        be = CannedBackend(["print('<div>x</div>')", "print('<p>fixed</p>')"], cost_usd=0.01)
        c = contract_from_dict({"id": "ad2", "artifact_type": "html", "generator_language": "python", "max_repair_iterations": 2, "max_cost_usd": 0.5,
                                "requirements": [{"id": "has_p", "kind": "element_count", "params": {"selector": "p"}}]})
        with tempfile.TemporaryDirectory() as td:
            r = run_task(c, LLMGenerator(be), ArtifactStore(td))
        self.assertEqual((r.outcome, len(r.attempts)), ("accepted_after_repair", 2))
        self.assertAlmostEqual(r.total_cost_usd, 0.02)
        self.assertIn("has_p", be.prompts[1])      # failure feedback reached the second prompt

    def test_llm_generated_dangerous_code_is_still_sandboxed(self):
        be = CannedBackend(["import os\nprint('<p>x</p>')", "print('<p>x</p>')"])
        c = contract_from_dict({"id": "ad3", "artifact_type": "html", "generator_language": "python", "max_repair_iterations": 1,
                                "requirements": [{"id": "has_p", "kind": "element_count", "params": {"selector": "p"}}]})
        with tempfile.TemporaryDirectory() as td:
            r = run_task(c, LLMGenerator(be), ArtifactStore(td))
        self.assertEqual(r.attempts[0].stage_a.category, "sandbox_violation")

    def test_adapter_module_has_no_transport(self):
        import c2a.llm_adapter as m
        src = open(m.__file__, encoding="utf-8").read()
        for bad in ("import socket", "import urllib", "import http", "import requests", "os.environ"):
            self.assertNotIn(bad, src)


if __name__ == "__main__":
    unittest.main()
