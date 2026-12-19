# SPDX-License-Identifier: MIT
# Copyright (c) 2026 Level Up World LLC
"""Deliverable contract: the machine-checkable definition of 'done' for one generated artifact."""
from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional

HARD_MAX_REPAIR_ITERATIONS = 5          # policy ceiling: a contract may ask for fewer, never more
ARTIFACT_TYPES = ("html", "svg", "json")
LANGUAGES = ("python", "static")        # python = sandboxed script that prints the artifact; static = the code IS the artifact
DEFAULT_ALLOWED_IMPORTS = ("math", "json", "re", "textwrap", "string", "itertools", "collections", "datetime",
                           "html", "decimal", "statistics", "functools")

# requirement kind -> artifact types it can be evaluated on, and required params
KINDS: Dict[str, Dict[str, Any]] = {
    "element_count": {"types": ("html", "svg"), "required": ("selector",)},
    "attr_required": {"types": ("html", "svg"), "required": ("selector", "attr")},
    "text_present": {"types": ("html", "svg"), "required": ("pattern",)},
    "heading_order": {"types": ("html",), "required": ()},
    "contrast_min": {"types": ("html",), "required": ("ratio",)},
    "svg_within_viewbox": {"types": ("svg",), "required": ()},
    "svg_bar_chart_matches": {"types": ("svg",), "required": ("bar_selector", "dataset")},
    "json_keys_present": {"types": ("json",), "required": ("paths",)},
    "json_matches_computed": {"types": ("json",), "required": ("path", "op", "dataset", "field")},
    "json_value_range": {"types": ("json",), "required": ("path",)},
    "preserve_element": {"types": ("html", "svg"), "required": ("selector",)},
}

# Always-on forbidden patterns for markup artifacts (safe-by-default; a contract can add, never remove).
BASELINE_FORBIDDEN = (
    {"id": "no_script_tag", "pattern": r"<\s*script", "target": "artifact", "ignore_case": True},
    {"id": "no_js_url", "pattern": r"javascript\s*:", "target": "artifact", "ignore_case": True},
    {"id": "no_inline_handler", "pattern": r"\son[a-z]+\s*=", "target": "artifact", "ignore_case": True},
    {"id": "no_embed_frames", "pattern": r"<\s*(iframe|object|embed|foreignobject)", "target": "artifact", "ignore_case": True},
    {"id": "no_external_resource", "pattern": r"""(src|href|xlink:href)\s*=\s*["']\s*(https?:)?//""", "target": "artifact", "ignore_case": True},
    {"id": "no_doctype_entity", "pattern": r"<!\s*(entity|doctype\s+[^>]*\[)", "target": "artifact", "ignore_case": True},
)


class ContractError(ValueError):
    def __init__(self, problems: List[str]):
        super().__init__("; ".join(problems))
        self.problems = problems


@dataclass(frozen=True)
class Requirement:
    id: str
    kind: str
    params: Dict[str, Any] = field(default_factory=dict)
    mandatory: bool = True
    holdout: bool = False       # reserved acceptance check: verified, but its details are never shown to the generator
    group: str = "new"          # "new" = requested change, "keep" = protected requirement that must survive revisions
    description: str = ""


@dataclass(frozen=True)
class Forbidden:
    id: str
    pattern: str
    target: str = "artifact"    # artifact | text | source
    ignore_case: bool = False


@dataclass(frozen=True)
class SandboxLimits:
    timeout_s: float = 3.0
    cpu_s: int = 2
    memory_mb: int = 256
    max_output_bytes: int = 262144
    allowed_imports: tuple = DEFAULT_ALLOWED_IMPORTS


@dataclass(frozen=True)
class Contract:
    id: str
    title: str
    artifact_type: str
    generator_language: str
    requirements: tuple
    forbidden: tuple
    max_repair_iterations: int
    max_cost_usd: float
    limits: SandboxLimits
    datasets: Dict[str, Any]
    brief: str = ""

    @property
    def max_attempts(self) -> int:
        return 1 + self.max_repair_iterations

    @property
    def ext(self) -> str:
        return {"html": "html", "svg": "svg", "json": "json"}[self.artifact_type]


def _check_regex(p: str, where: str, problems: List[str]) -> None:
    try:
        re.compile(p)
    except re.error as ex:
        problems.append("%s: invalid regex (%s)" % (where, ex))


def contract_from_dict(d: Dict[str, Any]) -> Contract:
    problems: List[str] = []
    if not isinstance(d, dict):
        raise ContractError(["contract must be an object"])
    cid = d.get("id")
    if not isinstance(cid, str) or not re.fullmatch(r"[a-z0-9][a-z0-9_-]{1,63}", cid or ""):
        problems.append("id must match [a-z0-9][a-z0-9_-]{1,63}")
    at = d.get("artifact_type")
    if at not in ARTIFACT_TYPES:
        problems.append("artifact_type must be one of %s" % (ARTIFACT_TYPES,))
    lang = d.get("generator_language", "python")
    if lang not in LANGUAGES:
        problems.append("generator_language must be one of %s" % (LANGUAGES,))
    mri = d.get("max_repair_iterations", 2)
    if not isinstance(mri, int) or isinstance(mri, bool) or mri < 0 or mri > HARD_MAX_REPAIR_ITERATIONS:
        problems.append("max_repair_iterations must be an integer in [0, %d]" % HARD_MAX_REPAIR_ITERATIONS)
    mc = d.get("max_cost_usd", 0.0)
    if not isinstance(mc, (int, float)) or isinstance(mc, bool) or mc < 0:
        problems.append("max_cost_usd must be a number >= 0")
    reqs_raw = d.get("requirements")
    if not isinstance(reqs_raw, list) or not reqs_raw:
        problems.append("requirements must be a non-empty list")
        reqs_raw = []
    seen = set()
    reqs: List[Requirement] = []
    for i, r in enumerate(reqs_raw):
        w = "requirements[%d]" % i
        if not isinstance(r, dict):
            problems.append(w + " must be an object")
            continue
        rid, kind = r.get("id"), r.get("kind")
        if not isinstance(rid, str) or not re.fullmatch(r"[A-Za-z0-9_.-]{1,64}", rid or ""):
            problems.append(w + ".id invalid")
            continue
        if rid in seen:
            problems.append("duplicate requirement id %r" % rid)
        seen.add(rid)
        if kind not in KINDS:
            problems.append("%s.kind %r unknown (known: %s)" % (w, kind, ", ".join(sorted(KINDS))))
            continue
        params = r.get("params", {})
        if not isinstance(params, dict):
            problems.append(w + ".params must be an object")
            continue
        if at in ARTIFACT_TYPES and at not in KINDS[kind]["types"]:
            problems.append("%s: kind %r does not apply to artifact_type %r" % (w, kind, at))
        for rp in KINDS[kind]["required"]:
            if rp not in params:
                problems.append("%s.params.%s is required for kind %r" % (w, rp, kind))
        if "pattern" in params and not params.get("literal"):
            _check_regex(str(params["pattern"]), w + ".params.pattern", problems)
        grp = r.get("group", "new")
        if grp not in ("new", "keep"):
            problems.append(w + ".group must be 'new' or 'keep'")
        reqs.append(Requirement(rid, kind, dict(params), bool(r.get("mandatory", True)), bool(r.get("holdout", False)), grp, str(r.get("description", ""))))
    forb: List[Forbidden] = []
    for i, f in enumerate(d.get("forbidden", [])):
        w = "forbidden[%d]" % i
        if not isinstance(f, dict) or "id" not in f or "pattern" not in f:
            problems.append(w + " needs id and pattern")
            continue
        if f.get("target", "artifact") not in ("artifact", "text", "source"):
            problems.append(w + ".target must be artifact|text|source")
        _check_regex(str(f["pattern"]), w, problems)
        forb.append(Forbidden(str(f["id"]), str(f["pattern"]), f.get("target", "artifact"), bool(f.get("ignore_case", False))))
    lim_raw = d.get("limits", {}) or {}
    try:
        lim = SandboxLimits(
            timeout_s=float(lim_raw.get("timeout_s", 3.0)), cpu_s=int(lim_raw.get("cpu_s", 2)),
            memory_mb=int(lim_raw.get("memory_mb", 256)), max_output_bytes=int(lim_raw.get("max_output_bytes", 262144)),
            allowed_imports=tuple(lim_raw.get("allowed_imports", DEFAULT_ALLOWED_IMPORTS)))
        if not (0 < lim.timeout_s <= 30 and 1 <= lim.cpu_s <= 30 and 16 <= lim.memory_mb <= 1024
                and 1024 <= lim.max_output_bytes <= 2_000_000):
            problems.append("limits out of policy range (timeout<=30s, cpu<=30s, 16<=memory_mb<=1024, 1KB<=output<=2MB)")
        banned = {"os", "sys", "subprocess", "socket", "ctypes", "importlib", "builtins", "shutil", "pathlib", "urllib",
                  "http", "ssl", "pickle", "marshal", "multiprocessing", "threading", "signal", "resource", "io"}
        bad = sorted(set(lim.allowed_imports) & banned)
        if bad:
            problems.append("limits.allowed_imports may never include %s" % bad)
    except (TypeError, ValueError) as ex:
        problems.append("limits invalid: %s" % ex)
        lim = SandboxLimits()
    datasets = d.get("datasets", {})
    if not isinstance(datasets, dict):
        problems.append("datasets must be an object")
        datasets = {}
    for r in reqs:
        ds = r.params.get("dataset")
        if ds is not None and ds not in datasets:
            problems.append("requirement %r references unknown dataset %r" % (r.id, ds))
    if problems:
        raise ContractError(problems)
    return Contract(cid, str(d.get("title", cid)), at, lang, tuple(reqs), tuple(forb), mri, float(mc), lim, datasets,
                    str(d.get("brief", "")))


def load_contract(path: str) -> Contract:
    with open(path, "r", encoding="utf-8") as f:
        return contract_from_dict(json.load(f))
