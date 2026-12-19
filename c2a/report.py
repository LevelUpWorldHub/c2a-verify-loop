# SPDX-License-Identifier: MIT
# Copyright (c) 2026 Level Up World LLC
"""Suite runner + JSON/Markdown report contrasting Execution Pass Rate with True Requirement Pass Rate."""
from __future__ import annotations

import json
import os
import shutil
import tempfile
from typing import Any, Dict, List, Optional, Sequence

from .contract import contract_from_dict
from .loop import TaskResult, run_task
from .sandbox import execute
from .scenarios import Scenario, all_scenarios
from .store import ArtifactStore
from .verifier import PASS

SYNTH = ("SYNTHETIC: deterministic fixtures with invented data. These rates describe this scenario set only; "
         "they are NOT measurements of any LLM, any real storefront, or any KPI.")


def run_scenario(sc: Scenario, store: ArtifactStore) -> TaskResult:
    contract = contract_from_dict(sc.contract)
    gen = sc.make_generator()
    if sc.seed_defects is not None:
        # a previously accepted version (prior revision) is already live; it is seeded, not re-verified
        ex = execute(gen.render(sc.seed_defects), contract)
        assert ex.status == "ok", "seed program failed: %s" % ex.stderr
        store.promote(contract.id, contract.ext, ex.stdout, {"seeded_prior_version": True})
    return run_task(contract, gen, store)


def metrics(results: Sequence[TaskResult]) -> Dict[str, Any]:
    n = len(results)
    first = [r.attempts[0] for r in results]
    all_att = [a for r in results for a in r.attempts]
    first_exec = sum(a.executed_ok for a in first)
    first_true = sum(a.requirements_ok for a in first)
    needs_repair = [r for r in results if r.outcome != "accepted_first_pass"]
    repaired = [r for r in needs_repair if r.outcome == "accepted_after_repair"]
    accepted = [r for r in results if r.outcome != "rolled_back"]
    att_exec = sum(a.executed_ok for a in all_att)
    att_true = sum(a.requirements_ok for a in all_att)
    false_green = sum(1 for a in all_att if a.executed_ok and not a.requirements_ok)

    def pct(x, d):
        return round(100.0 * x / d, 1) if d else None
    return {
        "tasks": n, "attempts_total": len(all_att),
        "first_attempt": {"execution_pass_rate_pct": pct(first_exec, n), "true_requirement_pass_rate_pct": pct(first_true, n),
                          "gap_pp": round(pct(first_exec, n) - pct(first_true, n), 1) if n else None,
                          "executed_ok": first_exec, "requirements_ok": first_true},
        "all_attempts": {"execution_pass_rate_pct": pct(att_exec, len(all_att)), "true_requirement_pass_rate_pct": pct(att_true, len(all_att)),
                         "executes_but_fails_requirements": false_green,
                         "false_green_share_of_executed_pct": pct(false_green, att_exec)},
        "final": {"accepted_and_promoted": len(accepted), "true_requirement_pass_rate_pct": pct(len(accepted), n),
                  "rolled_back": n - len(accepted)},
        "repair": {"tasks_needing_repair": len(needs_repair), "converged": len(repaired),
                   "convergence_rate_pct": pct(len(repaired), len(needs_repair)),
                   "mean_attempts_to_accept": round(sum(len(r.attempts) for r in accepted) / len(accepted), 2) if accepted else None},
        "cost": {"total_usd": round(sum(r.total_cost_usd for r in results), 6), "note": "0.0 because offline generators make no paid calls"},
    }


def _attempt_dict(a) -> Dict[str, Any]:
    return {"n": a.n, "rationale": a.rationale, "exec_status": a.exec_status, "stage_a_passed": a.stage_a.passed,
            "stage_a_category": a.stage_a.category, "stage_b_ran": a.stage_b is not None,
            "stage_b_passed": a.stage_b.passed if a.stage_b else None, "true_requirement_pass": a.requirements_ok,
            "failed_requirements": a.failed,
            "observations": {c.id: c.observation for c in (a.stage_b.results if a.stage_b else []) if c.status != PASS and c.mandatory}}


def run_suite(out_dir: str, scenarios: Optional[Sequence[Scenario]] = None) -> Dict[str, Any]:
    scs = list(scenarios or all_scenarios())
    if os.path.isdir(out_dir):
        shutil.rmtree(out_dir)
    os.makedirs(out_dir)
    store = ArtifactStore(os.path.join(out_dir, "store"))
    results, rows = [], []
    for sc in scs:
        r = run_scenario(sc, store)
        results.append(r)
        rows.append({"scenario": sc.name, "title": sc.title, "story": sc.story, "outcome": r.outcome, "stop_reason": r.stop_reason,
                     "expected_outcome": sc.expect_outcome, "expected_attempts": sc.expect_attempts, "matches_expectation":
                     (r.outcome == sc.expect_outcome and len(r.attempts) == sc.expect_attempts and r.stop_reason == sc.expect_stop),
                     "promoted_version": r.promoted_version, "live_version_after": r.kept_version,
                     "attempts": [_attempt_dict(a) for a in r.attempts]})
    rep = {"report": "c2a-verify-loop dry-run", "mode": "dry-run (offline, no network, no publish)", "synthetic_notice": SYNTH,
           "metrics": metrics(results), "scenarios": rows}
    with open(os.path.join(out_dir, "report.json"), "w", encoding="utf-8") as f:
        json.dump(rep, f, indent=2, sort_keys=True)
    with open(os.path.join(out_dir, "report.md"), "w", encoding="utf-8") as f:
        f.write(render_md(rep))
    return rep


def render_md(rep: Dict[str, Any]) -> str:
    m = rep["metrics"]
    fa, aa, fin, rp = m["first_attempt"], m["all_attempts"], m["final"], m["repair"]
    L = ["# c2a-verify-loop dry-run report", "", "> " + rep["synthetic_notice"], "",
         "Mode: " + rep["mode"], "",
         "## Execution Pass Rate vs True Requirement Pass Rate", "",
         "| View | Execution pass (Stage A) | True requirement pass (A and B) | Gap |", "|---|---|---|---|",
         "| First attempt (%d tasks) | %s%% (%d/%d) | %s%% (%d/%d) | **%s pp** |" % (m["tasks"], fa["execution_pass_rate_pct"], fa["executed_ok"], m["tasks"], fa["true_requirement_pass_rate_pct"], fa["requirements_ok"], m["tasks"], fa["gap_pp"]),
         "| All %d attempts | %s%% | %s%% | %s attempts executed cleanly but failed requirements (%s%% of executed) |" % (m["attempts_total"], aa["execution_pass_rate_pct"], aa["true_requirement_pass_rate_pct"], aa["executes_but_fails_requirements"], aa["false_green_share_of_executed_pct"]),
         "| After bounded repair | n/a | %s%% (%d/%d promoted) | %d rolled back |" % (fin["true_requirement_pass_rate_pct"], fin["accepted_and_promoted"], m["tasks"], fin["rolled_back"]),
         "", "Repair convergence: %s%% (%d of %d tasks that needed repair); mean attempts to accept: %s. Paid cost: $%s (%s)." % (rp["convergence_rate_pct"], rp["converged"], rp["tasks_needing_repair"], rp["mean_attempts_to_accept"], m["cost"]["total_usd"], m["cost"]["note"]),
         "", "## Scenarios", ""]
    for s in rep["scenarios"]:
        L.append("### %s: %s" % (s["scenario"], s["title"]))
        L.append(s["story"])
        L.append("")
        L.append("Outcome: **%s** (stop: %s, live version after: %s, expectation met: %s)" % (s["outcome"], s["stop_reason"], s["live_version_after"], s["matches_expectation"]))
        L.append("")
        L.append("| Attempt | Stage A (execution) | Stage B (requirements) | Failed requirements |")
        L.append("|---|---|---|---|")
        for a in s["attempts"]:
            b = "not run" if not a["stage_b_ran"] else ("PASS" if a["stage_b_passed"] else "FAIL")
            L.append("| v%d | %s (%s) | %s | %s |" % (a["n"], "PASS" if a["stage_a_passed"] else "FAIL", a["stage_a_category"], b, ", ".join(a["failed_requirements"]) or "none"))
        L.append("")
        for a in s["attempts"]:
            for k, v in sorted(a["observations"].items()):
                L.append("- v%d, %s: %s" % (a["n"], k, v))
        L.append("")
    return "\n".join(L) + "\n"
