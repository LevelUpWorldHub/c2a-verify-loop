#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
# Copyright (c) 2026 Level Up World LLC
"""c2a-verify-loop CLI. Dry-run by default; zero network calls; stdlib only.

  python3 c2a_loop.py run [--scenario all|s2|name] [--out out/run]
  python3 c2a_loop.py verify --contract C.json --artifact A.html [--baseline B.html]
  python3 c2a_loop.py validate-contract C.json
  python3 c2a_loop.py export-contracts --out out/contracts
  python3 c2a_loop.py gate --record RECORD.json --rules RULES.json [--out out/gate.json]
  python3 c2a_loop.py rollback --store out/run/store --contract-id ID --ext html [--to N]

Exit codes: 0 ok/PASS, 2 verification failed, 3 invalid contract, 5 BLOCKED or live mode refused (L1 approval needed).
"""
import argparse
import json
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

from c2a.contract import ContractError, contract_from_dict, load_contract  # noqa: E402
from c2a.gate_eval import evaluate, load_rules  # noqa: E402
from c2a.llm_adapter import LiveModeRefused, build_generator  # noqa: E402
from c2a.report import run_suite  # noqa: E402
from c2a.sandbox import ExecResult  # noqa: E402
from c2a.scenarios import all_scenarios, scenario_by_name  # noqa: E402
from c2a.store import ArtifactStore  # noqa: E402
from c2a.verifier import execution_gate, requirement_verifier, to_dict  # noqa: E402

OS_ROOT = os.path.abspath(os.path.join(HERE, "..", "..", ".."))


def cmd_run(a) -> int:
    if a.mode == "live":
        try:
            build_generator("live", None, a.l1_approval_ref)
        except LiveModeRefused as ex:
            print("REFUSED (L1): %s" % ex, file=sys.stderr)
            return 5
        print("REFUSED (L1): this CLI ships no LLM transport; wire a backend in your own code after approval.", file=sys.stderr)
        return 5
    scs = all_scenarios() if a.scenario == "all" else [scenario_by_name(a.scenario)]
    rep = run_suite(a.out, scs)
    m = rep["metrics"]
    print("mode: dry-run (offline). out: %s" % a.out)
    print("first attempt: execution pass %s%% vs TRUE requirement pass %s%% (gap %s pp)" % (
        m["first_attempt"]["execution_pass_rate_pct"], m["first_attempt"]["true_requirement_pass_rate_pct"], m["first_attempt"]["gap_pp"]))
    print("after bounded repair: promoted %d/%d, rolled back %d; repair convergence %s%%" % (
        m["final"]["accepted_and_promoted"], m["tasks"], m["final"]["rolled_back"], m["repair"]["convergence_rate_pct"]))
    bad = 0
    for s in rep["scenarios"]:
        print("  %-52s %-22s attempts=%d stop=%-14s expectation=%s" % (s["scenario"], s["outcome"], len(s["attempts"]), s["stop_reason"], "OK" if s["matches_expectation"] else "MISMATCH"))
        bad += 0 if s["matches_expectation"] else 1
    return 0 if bad == 0 else 2


def cmd_verify(a) -> int:
    c = load_contract(a.contract)
    text = open(a.artifact, encoding="utf-8").read()
    base = open(a.baseline, encoding="utf-8").read() if a.baseline else None
    sa, parsed = execution_gate(c, ExecResult("static", 0, text))
    sb = requirement_verifier(c, parsed, text, "", base) if sa.passed else None
    out = {"stage_a": to_dict(sa), "stage_b": to_dict(sb) if sb else None, "accepted": bool(sa.passed and sb and sb.passed)}
    print(json.dumps(out, indent=2))
    return 0 if out["accepted"] else 2


def cmd_validate(a) -> int:
    try:
        c = load_contract(a.path)
    except ContractError as ex:
        print("INVALID: " + "\n  ".join(ex.problems), file=sys.stderr)
        return 3
    print("valid: %s (%d requirements, max %d attempts)" % (c.id, len(c.requirements), c.max_attempts))
    return 0


def cmd_export(a) -> int:
    os.makedirs(a.out, exist_ok=True)
    for sc in all_scenarios():
        with open(os.path.join(a.out, sc.contract["id"] + ".contract.json"), "w", encoding="utf-8") as f:
            json.dump(sc.contract, f, indent=2, sort_keys=True)
    print("exported %d contracts to %s" % (len(all_scenarios()), a.out))
    return 0


def cmd_gate(a) -> int:
    rules = load_rules(a.rules or os.path.join(OS_ROOT, "schemas", "IMPACT_GATE_RULES.json"))
    rec = json.load(open(a.record, encoding="utf-8"))
    res = evaluate(rec, rules)
    if a.out:
        os.makedirs(os.path.dirname(os.path.abspath(a.out)), exist_ok=True)
        json.dump(res, open(a.out, "w", encoding="utf-8"), indent=2, sort_keys=True)
    print("verdict: %s failed_checks: %s" % (res["verdict"], ",".join(res["failed_checks"]) or "none"))
    return 0 if res["verdict"] == "PASS" else 5


def cmd_rollback(a) -> int:
    v = ArtifactStore(a.store).rollback(a.contract_id, a.ext, a.to)
    print("live version is now: %s" % v)
    return 0 if v is not None else 2


def main(argv=None) -> int:
    p = argparse.ArgumentParser(prog="c2a_loop.py", description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sp = p.add_subparsers(dest="cmd", required=True)
    r = sp.add_parser("run")
    r.add_argument("--scenario", default="all")
    r.add_argument("--out", default=os.path.join(HERE, "out", "run"))
    r.add_argument("--mode", choices=("dry-run", "live"), default="dry-run")
    r.add_argument("--l1-approval-ref", default=None)
    r.set_defaults(fn=cmd_run)
    v = sp.add_parser("verify")
    v.add_argument("--contract", required=True)
    v.add_argument("--artifact", required=True)
    v.add_argument("--baseline")
    v.set_defaults(fn=cmd_verify)
    vc = sp.add_parser("validate-contract")
    vc.add_argument("path")
    vc.set_defaults(fn=cmd_validate)
    ex = sp.add_parser("export-contracts")
    ex.add_argument("--out", required=True)
    ex.set_defaults(fn=cmd_export)
    g = sp.add_parser("gate")
    g.add_argument("--record", required=True)
    g.add_argument("--rules")
    g.add_argument("--out")
    g.set_defaults(fn=cmd_gate)
    rb = sp.add_parser("rollback")
    rb.add_argument("--store", required=True)
    rb.add_argument("--contract-id", required=True)
    rb.add_argument("--ext", required=True)
    rb.add_argument("--to", type=int)
    rb.set_defaults(fn=cmd_rollback)
    a = p.parse_args(argv)
    try:
        return a.fn(a)
    except ContractError as ex2:
        print("INVALID CONTRACT: " + "; ".join(ex2.problems), file=sys.stderr)
        return 3


if __name__ == "__main__":
    sys.exit(main())
