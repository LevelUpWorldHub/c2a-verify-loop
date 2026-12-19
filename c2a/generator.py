# SPDX-License-Identifier: MIT
# Copyright (c) 2026 Level Up World LLC
"""Candidate generators. All built-in generators are deterministic and offline.

A generator proposes the next candidate from the contract and the previous attempt's requirement-indexed feedback
(failing requirement ids + observations), never the verifier's internals.
"""
from __future__ import annotations

import abc
import re
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional, Sequence

from .contract import Contract


@dataclass
class Candidate:
    code: str
    rationale: str = ""
    cost_usd: float = 0.0                 # 0.0 for offline generators
    meta: Dict[str, Any] = field(default_factory=dict)


@dataclass
class Feedback:
    stage_a_category: str                 # ok | timeout | sandbox_violation | runtime_error | ...
    failed_ids: List[str]                 # failing mandatory requirement ids (Stage B only)
    observations: Dict[str, str]
    hidden_failures: int = 0              # count of failed reserved (holdout) checks; ids and details are withheld

    def keys(self) -> List[str]:
        ks = ["A:" + self.stage_a_category] if self.stage_a_category != "ok" else []
        return ks + ["B:" + i for i in self.failed_ids]


class Generator(abc.ABC):
    name = "abstract"

    @abc.abstractmethod
    def propose(self, contract: Contract, iteration: int, feedback: Optional[Feedback]) -> Candidate:
        """iteration is 1-based. feedback is None on iteration 1."""


class ScriptedGenerator(Generator):
    """Returns pre-written candidates in order (the last one repeats). Used for tests and fixtures."""
    name = "scripted"

    def __init__(self, codes: Sequence[str], cost_usd: float = 0.0):
        self.codes, self.cost = list(codes), cost_usd

    def propose(self, contract, iteration, feedback):
        return Candidate(self.codes[min(iteration, len(self.codes)) - 1], "scripted v%d" % iteration, self.cost)


_MARK = re.compile(r"\s*# \{\{INJECT:([\w-]+)\}\}\s*$")


class RuleRepairGenerator(Generator):
    """Deterministic stand-in for an LLM backend.

    The candidate is a real Python program containing a DEFECTS literal. A repair removes exactly the defects whose
    failure keys ('A:<category>' or 'B:<requirement id>') the verifier reported, via fix_map. Defects absent from
    fix_map are unrepairable by design (to demonstrate bounded failure). regress_map models a repair that fixes one
    thing and breaks another. injections add code at '# {{INJECT:name}}' markers (e.g. a forbidden import).
    churn=True varies the code per attempt so the iteration cap, not the no-progress guard, stops an unrepairable run.
    """
    name = "rule-repair"

    def __init__(self, program: str, defects: Sequence[str], fix_map: Dict[str, str], churn: bool = False,
                 regress_map: Optional[Dict[str, str]] = None, injections: Optional[Dict[str, str]] = None):
        assert "{{DEFECTS}}" in program
        self.program, self.defects, self.fix_map, self.churn = program, list(defects), dict(fix_map), churn
        self.regress_map = dict(regress_map or {})
        self.injections = dict(injections or {})
        self.defects_now: List[str] = list(defects)

    def render(self, defects: Sequence[str], iteration: int = 1) -> str:
        lit = "DEFECTS = {%s}" % ", ".join(repr(d) for d in sorted(defects))
        code = self.program.replace("{{DEFECTS}}", lit)
        lines: List[str] = []
        for ln in code.split("\n"):
            m = _MARK.match(ln)
            if m:
                if m.group(1) in defects:
                    lines.append(self.injections[m.group(1)])
                continue
            lines.append(ln)
        out = "\n".join(lines)
        return out + ("\n# attempt %d\n" % iteration if self.churn else "")

    def propose(self, contract, iteration, feedback):
        if feedback is None:
            self.defects_now = list(self.defects)
            return Candidate(self.render(self.defects_now, iteration), "initial draft", 0.0, {"defects": sorted(self.defects_now)})
        fixed = {self.fix_map[k] for k in feedback.keys() if k in self.fix_map}
        introduced = {self.regress_map[d] for d in fixed if d in self.regress_map}
        self.defects_now = sorted({d for d in self.defects_now if d not in fixed} | introduced)
        note = "repair: removed %s" % (sorted(fixed) or "nothing")
        if introduced:
            note += ", introduced %s" % sorted(introduced)
        return Candidate(self.render(self.defects_now, iteration), note, 0.0,
                         {"defects": sorted(self.defects_now), "fixed": sorted(fixed), "introduced": sorted(introduced)})
