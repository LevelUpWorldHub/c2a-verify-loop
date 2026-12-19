# SPDX-License-Identifier: MIT
# Copyright (c) 2026 Level Up World LLC
"""Spec Contract -> Generator -> Sandbox -> Stage A -> Stage B -> Bounded Repair -> Promote | Rollback."""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional

from .contract import Contract
from .generator import Candidate, Feedback, Generator
from .sandbox import execute
from .store import ArtifactStore, sha256
from .verifier import PASS, StageA, StageB, execution_gate, requirement_verifier


@dataclass
class Attempt:
    n: int
    code_sha: str
    rationale: str
    cost_usd: float
    exec_status: str
    stage_a: StageA
    stage_b: Optional[StageB]
    executed_ok: bool                       # Stage A passed
    requirements_ok: bool                   # Stage A AND Stage B passed (true acceptance)
    artifact_sha: Optional[str] = None
    failed: List[str] = field(default_factory=list)


@dataclass
class TaskResult:
    contract_id: str
    generator: str
    attempts: List[Attempt]
    outcome: str        # accepted_first_pass | accepted_after_repair | rolled_back
    stop_reason: str    # accepted | max_iterations | no_progress | cost_cap
    promoted_version: Optional[int]
    kept_version: Optional[int]             # version live after the task (== previous version on rollback)
    total_cost_usd: float


def run_task(contract: Contract, generator: Generator, store: ArtifactStore) -> TaskResult:
    attempts: List[Attempt] = []
    feedback: Optional[Feedback] = None
    baseline = store.current_text(contract.id)
    version_before = store.manifest(contract.id)["current"]
    spent, stop = 0.0, "max_iterations"
    for n in range(1, contract.max_attempts + 1):
        cand: Candidate = generator.propose(contract, n, feedback)
        if attempts and sha256(cand.code) == attempts[-1].code_sha:
            stop = "no_progress"             # identical program + identical verdict: further runs cannot differ
            break
        if spent + cand.cost_usd > contract.max_cost_usd + 1e-12 and cand.cost_usd > 0:
            stop = "cost_cap"
            break
        spent += cand.cost_usd
        ex = execute(cand.code, contract)
        a, parsed = execution_gate(contract, ex)
        b: Optional[StageB] = None
        if a.passed:
            b = requirement_verifier(contract, parsed, ex.stdout, cand.code, baseline)
        ok = a.passed and b is not None and b.passed
        failed = (b.failed_ids() if b else [c.id for c in a.checks if c.status != PASS])
        att = Attempt(n, sha256(cand.code), cand.rationale, cand.cost_usd, ex.status, a, b, a.passed, ok,
                      sha256(ex.stdout) if a.passed else None, failed)
        attempts.append(att)
        if a.passed:
            store.stage(contract.id, n, contract.ext, ex.stdout)
        if ok:
            info = store.promote(contract.id, contract.ext, ex.stdout, {"attempt": n, "generator": generator.name, "code_sha": att.code_sha})
            return TaskResult(contract.id, generator.name, attempts, "accepted_first_pass" if n == 1 else "accepted_after_repair",
                              "accepted", info["version"], info["version"], spent)
        obs = {c.id: c.observation for c in a.checks if c.status != PASS}
        if b:
            obs.update({c.id: c.observation for c in b.results if c.status != PASS and c.mandatory})
        hold = {r.id for r in contract.requirements if r.holdout}
        hidden = [i for i in failed if i in hold] if b else []
        vis = [i for i in failed if i not in hold] if b else []
        feedback = Feedback(a.category, vis, {k: v for k, v in obs.items() if k not in hold}, len(hidden))
    # Nothing promoted: the previously promoted version (if any) stays live = rollback by construction.
    return TaskResult(contract.id, generator.name, attempts, "rolled_back", stop, None, version_before, spent)
