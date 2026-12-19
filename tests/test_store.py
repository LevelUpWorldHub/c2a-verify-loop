# SPDX-License-Identifier: MIT
# Copyright (c) 2026 Level Up World LLC
import json
import os
import tempfile
import unittest

from tests.helpers import *  # noqa
from c2a.store import ArtifactStore, sha256


class StoreTests(unittest.TestCase):
    def setUp(self):
        self.td = tempfile.TemporaryDirectory()
        self.s = ArtifactStore(self.td.name)

    def tearDown(self):
        self.td.cleanup()

    def test_promote_writes_manifest_and_history(self):
        info = self.s.promote("c", "html", "<p>1</p>\n", {"a": 1})
        self.assertEqual(info["version"], 1)
        m = self.s.manifest("c")
        self.assertEqual((m["current"], len(m["versions"])), (1, 1))
        self.assertEqual(m["versions"][0]["sha256"], sha256("<p>1</p>\n"))

    def test_diff_between_versions(self):
        self.s.promote("c", "html", "a\nb\n", {})
        info = self.s.promote("c", "html", "a\nB\n", {})
        self.assertIn("-b", info["diff"])
        self.assertIn("+B", info["diff"])
        self.assertTrue(os.path.exists(os.path.join(self.td.name, "history", "c", "v2.diff")))

    def test_rollback_restores_previous(self):
        self.s.promote("c", "html", "one\n", {})
        self.s.promote("c", "html", "two\n", {})
        self.assertEqual(self.s.rollback("c", "html"), 1)
        self.assertEqual(self.s.current_text("c"), "one\n")
        with open(os.path.join(self.td.name, "promoted", "c", "artifact.html")) as f:
            self.assertEqual(f.read(), "one\n")

    def test_rollback_with_nothing_promoted(self):
        self.assertIsNone(self.s.rollback("none", "html"))

    def test_rollback_to_specific_and_missing_version(self):
        for t in ("a\n", "b\n", "c\n"):
            self.s.promote("c", "html", t, {})
        self.assertEqual(self.s.rollback("c", "html", 1), 1)
        self.assertIsNone(self.s.rollback("c", "html", 99))

    def test_history_is_immutable_append_only(self):
        self.s.promote("c", "html", "one\n", {})
        self.s.promote("c", "html", "two\n", {})
        self.s.rollback("c", "html")
        self.assertEqual(len(self.s.manifest("c")["versions"]), 2)

    def test_no_tmp_files_left(self):
        self.s.promote("c", "html", "x\n", {})
        for d, _, fs in os.walk(self.td.name):
            self.assertFalse([f for f in fs if f.endswith(".tmp")])

    def test_stage_path(self):
        p = self.s.stage("c", 2, "svg", "<svg/>")
        self.assertTrue(p.endswith(os.path.join("staging", "c", "attempt-2.svg")))


if __name__ == "__main__":
    unittest.main()
