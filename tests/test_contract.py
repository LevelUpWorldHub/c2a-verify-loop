# SPDX-License-Identifier: MIT
# Copyright (c) 2026 Level Up World LLC
import copy
import unittest

from tests.helpers import *  # noqa
from c2a.contract import ContractError, contract_from_dict, HARD_MAX_REPAIR_ITERATIONS


def base():
    return {"id": "abc", "artifact_type": "html", "generator_language": "python",
            "requirements": [{"id": "r1", "kind": "element_count", "params": {"selector": "h1"}}]}


class ContractTests(unittest.TestCase):
    def test_minimal_valid(self):
        c = contract_from_dict(base())
        self.assertEqual(c.max_attempts, 3)
        self.assertEqual(c.ext, "html")

    def bad(self, mutate, needle):
        d = base()
        mutate(d)
        with self.assertRaises(ContractError) as cm:
            contract_from_dict(d)
        self.assertIn(needle, " ".join(cm.exception.problems))

    def test_bad_id(self):
        self.bad(lambda d: d.update(id="Bad ID!"), "id must match")

    def test_bad_artifact_type(self):
        self.bad(lambda d: d.update(artifact_type="pdf"), "artifact_type")

    def test_unknown_kind(self):
        self.bad(lambda d: d["requirements"][0].update(kind="magic"), "unknown")

    def test_kind_wrong_artifact_type(self):
        self.bad(lambda d: d["requirements"][0].update(kind="json_keys_present", params={"paths": ["a"]}), "does not apply")

    def test_missing_required_param(self):
        self.bad(lambda d: d["requirements"][0].update(params={}), "params.selector is required")

    def test_duplicate_ids(self):
        self.bad(lambda d: d["requirements"].append(copy.deepcopy(d["requirements"][0])), "duplicate")

    def test_repair_cap_enforced(self):
        self.bad(lambda d: d.update(max_repair_iterations=HARD_MAX_REPAIR_ITERATIONS + 1), "max_repair_iterations")

    def test_negative_repair(self):
        self.bad(lambda d: d.update(max_repair_iterations=-1), "max_repair_iterations")

    def test_bool_repair_rejected(self):
        self.bad(lambda d: d.update(max_repair_iterations=True), "max_repair_iterations")

    def test_bad_regex(self):
        self.bad(lambda d: d.update(forbidden=[{"id": "x", "pattern": "([", "target": "artifact"}]), "invalid regex")

    def test_banned_import_in_allowlist(self):
        self.bad(lambda d: d.update(limits={"allowed_imports": ["math", "os"]}), "never include")

    def test_limits_out_of_range(self):
        self.bad(lambda d: d.update(limits={"timeout_s": 999}), "out of policy range")

    def test_empty_requirements(self):
        self.bad(lambda d: d.update(requirements=[]), "non-empty")

    def test_unknown_dataset_ref(self):
        d = base()
        d["artifact_type"] = "svg"
        d["requirements"] = [{"id": "r", "kind": "svg_bar_chart_matches", "params": {"bar_selector": "rect", "dataset": "nope"}}]
        with self.assertRaises(ContractError):
            contract_from_dict(d)

    def test_all_problems_reported_together(self):
        d = base()
        d.update(id="X", artifact_type="zip")
        with self.assertRaises(ContractError) as cm:
            contract_from_dict(d)
        self.assertGreaterEqual(len(cm.exception.problems), 2)

    def test_scenario_contracts_all_valid(self):
        for f in (page_contract("p1", keep=True), svg_contract("s1"), json_contract("j1")):
            contract_from_dict(f)

    def test_non_object(self):
        with self.assertRaises(ContractError):
            contract_from_dict([])


if __name__ == "__main__":
    unittest.main()
