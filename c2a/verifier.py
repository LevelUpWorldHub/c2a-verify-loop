# SPDX-License-Identifier: MIT
# Copyright (c) 2026 Level Up World LLC
"""Two-stage verifier.

Stage A  Execution gate: did it run, inside limits, and is the output a parseable artifact of the declared type?
Stage B  Requirement verifier: does the artifact satisfy every contract requirement (independent of the generator)?

The paper's central point (arXiv 2612.11844, Sec. 2.4, 3.5, 4.2): clearing Stage A does not establish task
completion. Acceptance here = Stage A pass AND Stage B pass. Per-requirement results are pass | fail | unresolved;
an unresolved mandatory requirement fails closed.
"""
from __future__ import annotations

import json
import re
from dataclasses import dataclass, field, asdict
from typing import Any, Dict, List, Optional, Tuple

from .contract import BASELINE_FORBIDDEN, Contract, Forbidden, Requirement
from .dom import Node, XmlRejected, parse_html, parse_svg, select
from .sandbox import ExecResult

PASS, FAIL, UNRESOLVED = "pass", "fail", "unresolved"


@dataclass
class CheckResult:
    id: str
    status: str
    observation: str
    entity: str = ""
    mandatory: bool = True
    group: str = "new"
    kind: str = ""


@dataclass
class StageA:
    passed: bool
    category: str                       # ok | timeout | sandbox_violation | runtime_error | output_too_large | unparseable | empty
    checks: List[CheckResult] = field(default_factory=list)


@dataclass
class StageB:
    ran: bool
    passed: bool
    results: List[CheckResult] = field(default_factory=list)

    def failed_ids(self) -> List[str]:
        return [r.id for r in self.results if r.status != PASS and r.mandatory]


# ---------------------------------------------------------------- artifact parsing
def parse_artifact(text: str, artifact_type: str):
    if artifact_type == "json":
        return json.loads(text)
    if artifact_type == "svg":
        return parse_svg(text)
    return parse_html(text)


# ---------------------------------------------------------------- Stage A
def execution_gate(contract: Contract, ex: ExecResult) -> Tuple[StageA, Any]:
    checks: List[CheckResult] = []

    def add(i, ok, obs):
        checks.append(CheckResult(i, PASS if ok else FAIL, obs))

    cat = "ok"
    if ex.status == "sandbox_violation":
        add("A1_runs_in_sandbox", False, "; ".join(ex.violations)[:300])
        cat = "sandbox_violation"
    elif ex.status == "timeout":
        add("A1_within_time_limit", False, ex.stderr)
        cat = "timeout"
    elif ex.status == "output_too_large":
        add("A1_output_within_limit", False, "output exceeded %d bytes" % contract.limits.max_output_bytes)
        cat = "output_too_large"
    elif ex.status in ("exit_nonzero", "spawn_error"):
        add("A1_exit_zero", False, "exit=%s stderr=%s" % (ex.exit_code, ex.stderr.strip().splitlines()[-1:] or [""]))
        cat = "runtime_error"
    else:
        add("A1_exit_zero", True, "ok")
    if cat != "ok":
        return StageA(False, cat, checks), None
    out = ex.stdout
    if not out.strip():
        add("A2_nonempty_output", False, "no output")
        return StageA(False, "empty", checks), None
    add("A2_nonempty_output", True, "%d bytes" % len(out.encode("utf-8")))
    if len(out.encode("utf-8")) > contract.limits.max_output_bytes:
        add("A3_size_limit", False, "artifact too large")
        return StageA(False, "output_too_large", checks), None
    try:
        parsed = parse_artifact(out, contract.artifact_type)
        if contract.artifact_type == "html" and not any(n.tag != "#root" for n in parsed.iter()):
            raise ValueError("no elements found")
        if contract.artifact_type == "svg" and parsed.children[0].tag != "svg":
            raise ValueError("root element is <%s>, not <svg>" % parsed.children[0].tag)
        add("A3_parses_as_%s" % contract.artifact_type, True, "parsed")
    except (ValueError, XmlRejected) as ex2:
        add("A3_parses_as_%s" % contract.artifact_type, False, str(ex2)[:200])
        return StageA(False, "unparseable", checks), None
    return StageA(True, "ok", checks), parsed


# ---------------------------------------------------------------- colour / contrast helpers
_NAMED = {"white": (255, 255, 255), "black": (0, 0, 0), "red": (255, 0, 0), "gray": (128, 128, 128), "grey": (128, 128, 128),
          "silver": (192, 192, 192), "yellow": (255, 255, 0), "navy": (0, 0, 128), "blue": (0, 0, 255), "green": (0, 128, 0)}


def parse_color(s: str) -> Optional[Tuple[int, int, int]]:
    s = s.strip().lower()
    if s in _NAMED:
        return _NAMED[s]
    m = re.fullmatch(r"#([0-9a-f]{3}|[0-9a-f]{6})", s)
    if m:
        h = m.group(1)
        if len(h) == 3:
            h = "".join(c * 2 for c in h)
        return int(h[0:2], 16), int(h[2:4], 16), int(h[4:6], 16)
    m = re.fullmatch(r"rgb\(\s*(\d+)\s*,\s*(\d+)\s*,\s*(\d+)\s*\)", s)
    if m:
        t = tuple(int(x) for x in m.groups())
        return t if all(0 <= x <= 255 for x in t) else None  # type: ignore[return-value]
    return None


def _lin(c: int) -> float:
    c = c / 255.0
    return c / 12.92 if c <= 0.03928 else ((c + 0.055) / 1.055) ** 2.4


def luminance(rgb: Tuple[int, int, int]) -> float:
    return 0.2126 * _lin(rgb[0]) + 0.7152 * _lin(rgb[1]) + 0.0722 * _lin(rgb[2])


def contrast_ratio(a: Tuple[int, int, int], b: Tuple[int, int, int]) -> float:
    la, lb = luminance(a), luminance(b)
    hi, lo = max(la, lb), min(la, lb)
    return (hi + 0.05) / (lo + 0.05)


def _style(n: Node) -> Dict[str, str]:
    out = {}
    for part in n.attrs.get("style", "").split(";"):
        if ":" in part:
            k, v = part.split(":", 1)
            out[k.strip().lower()] = v.strip()
    return out


def _inherited(n: Node, props: Tuple[str, ...]) -> Optional[str]:
    cur: Optional[Node] = n
    while cur is not None and cur.tag != "#root":
        st = _style(cur)
        for p in props:
            if p in st:
                return st[p]
        cur = cur.parent
    return None


# ---------------------------------------------------------------- Stage B requirement checks
class Ctx:
    def __init__(self, contract: Contract, parsed: Any, text: str, baseline_text: Optional[str], source: str):
        self.c, self.parsed, self.text, self.baseline_text, self.source = contract, parsed, text, baseline_text, source


def _num(x: Any) -> Optional[float]:
    return float(x) if isinstance(x, (int, float)) and not isinstance(x, bool) else None


def _json_path(obj: Any, path: str) -> Any:
    cur = obj
    for tok in path.split("."):
        if isinstance(cur, dict) and tok in cur:
            cur = cur[tok]
        elif isinstance(cur, list) and tok.isdigit() and int(tok) < len(cur):
            cur = cur[int(tok)]
        else:
            raise KeyError(path)
    return cur


def chk_element_count(x: Ctx, p) -> Tuple[str, str, str]:
    n = len(select(x.parsed, p["selector"]))
    lo, hi = p.get("min", 1), p.get("max")
    ok = n >= lo and (hi is None or n <= hi)
    return (PASS if ok else FAIL), "%d match(es) for %r, expected min=%s max=%s" % (n, p["selector"], lo, hi), p["selector"]


def chk_attr_required(x: Ctx, p):
    els = select(x.parsed, p["selector"])
    if not els:
        return FAIL, "no elements match %r" % p["selector"], p["selector"]
    bad = [e for e in els if not e.attrs.get(p["attr"].lower(), "").strip()]
    if bad:
        return FAIL, "%d of %d %r elements lack non-empty %r" % (len(bad), len(els), p["selector"], p["attr"]), bad[0].label()
    return PASS, "all %d %r elements have %r" % (len(els), p["selector"], p["attr"]), ""


def chk_text_present(x: Ctx, p):
    scope = select(x.parsed, p["scope"]) if p.get("scope") and not isinstance(x.parsed, (dict, list)) else None
    if scope is not None and not scope:
        return FAIL, "scope %r matched nothing" % p["scope"], p["scope"]
    txt = " ".join(n.text() for n in scope) if scope else x.parsed.text() if hasattr(x.parsed, "text") else ""
    flags = 0 if p.get("case_sensitive") else re.I
    pat = re.escape(p["pattern"]) if p.get("literal") else p["pattern"]
    n = len(re.findall(pat, txt, flags))
    need = p.get("min_count", 1)
    return (PASS if n >= need else FAIL), "pattern %r found %d time(s), need >= %d" % (p["pattern"], n, need), p.get("scope", "")


def chk_heading_order(x: Ctx, p):
    hs = [n for n in x.parsed.iter() if re.fullmatch(r"h[1-6]", n.tag)]
    h1 = [h for h in hs if h.tag == "h1"]
    if p.get("require_h1", True) and not h1:
        return FAIL, "no <h1>", "h1"
    if len(h1) > p.get("max_h1", 1):
        return FAIL, "%d <h1> elements, max %d" % (len(h1), p.get("max_h1", 1)), h1[1].label()
    prev = 0
    for h in hs:
        lvl = int(h.tag[1])
        if prev and lvl > prev + 1:
            return FAIL, "heading level jumps h%d -> h%d" % (prev, lvl), h.label()
        prev = lvl
    return PASS, "%d headings, no skipped levels" % len(hs), ""


def chk_contrast(x: Ctx, p):
    worst, who, unresolved = 99.0, "", ""
    checked = 0
    for n in x.parsed.iter():
        if n.tag in ("#root", "style") or not n.direct_text():
            continue
        fg_s = _inherited(n, ("color",))
        bg_s = _inherited(n, ("background-color", "background"))
        fg = parse_color(fg_s) if fg_s else (0, 0, 0)
        bg = parse_color(bg_s) if bg_s else (255, 255, 255)
        if fg is None or bg is None:
            unresolved = unresolved or n.label()
            continue
        checked += 1
        r = contrast_ratio(fg, bg)
        if r < worst:
            worst, who = r, n.label()
    need = float(p["ratio"])
    if checked and worst < need:
        return FAIL, "lowest contrast %.2f:1 < %.1f:1" % (worst, need), who
    if unresolved and not checked:
        return UNRESOLVED, "colours not parseable (only #hex, rgb(), few names supported)", unresolved
    return PASS, "lowest contrast %.2f:1 over %d text elements (need >= %.1f)" % (worst if checked else 21.0, checked, need), ""


def _viewbox(root: Node) -> Optional[Tuple[float, float, float, float]]:
    vb = root.attrs.get("viewbox")
    if vb:
        try:
            a = [float(t) for t in re.split(r"[ ,]+", vb.strip())]
            return (a[0], a[1], a[2], a[3]) if len(a) == 4 else None
        except ValueError:
            return None
    try:
        return 0.0, 0.0, float(root.attrs["width"]), float(root.attrs["height"])
    except (KeyError, ValueError):
        return None


def chk_svg_within_viewbox(x: Ctx, p):
    svg = x.parsed.children[0]
    vb = _viewbox(svg)
    if vb is None:
        return FAIL, "svg has no usable viewBox or width/height", "svg"
    x0, y0, w, h = vb
    for n in svg.iter():
        if n.tag not in ("rect", "circle", "text", "line", "ellipse"):
            continue
        if "transform" in n.attrs:
            return UNRESOLVED, "transform attribute: bounds not statically computable", n.label()
        try:
            f = lambda k, d=0.0: float(n.attrs.get(k, d))
            if n.tag == "rect":
                bx = (f("x"), f("y"), f("x") + f("width"), f("y") + f("height"))
            elif n.tag == "circle":
                bx = (f("cx") - f("r"), f("cy") - f("r"), f("cx") + f("r"), f("cy") + f("r"))
            elif n.tag == "ellipse":
                bx = (f("cx") - f("rx"), f("cy") - f("ry"), f("cx") + f("rx"), f("cy") + f("ry"))
            elif n.tag == "line":
                bx = (min(f("x1"), f("x2")), min(f("y1"), f("y2")), max(f("x1"), f("x2")), max(f("y1"), f("y2")))
            else:
                bx = (f("x"), f("y"), f("x"), f("y"))
        except ValueError:
            return UNRESOLVED, "non-numeric geometry (units/percentages unsupported)", n.label()
        if bx[0] < x0 - 1e-6 or bx[1] < y0 - 1e-6 or bx[2] > x0 + w + 1e-6 or bx[3] > y0 + h + 1e-6:
            return FAIL, "%s extends outside viewBox %s" % (n.label(), vb), n.label()
    return PASS, "all shapes inside viewBox %s" % (vb,), ""


def chk_bar_chart(x: Ctx, p):
    data = x.c.datasets[p["dataset"]]
    vals = [float(r[p.get("value_field", "value")]) for r in data]
    labels = [str(r[p.get("label_field", "label")]) for r in data]
    bars = select(x.parsed, p["bar_selector"])
    if len(bars) != len(vals):
        return FAIL, "%d bars for %d data rows" % (len(bars), len(vals)), p["bar_selector"]
    try:
        hs = [float(b.attrs["height"]) for b in bars]
    except (KeyError, ValueError):
        return UNRESOLVED, "bar without numeric height attribute", p["bar_selector"]
    mx_v, mx_h = max(vals), max(hs)
    if mx_h <= 0 or mx_v <= 0:
        return FAIL, "degenerate bar heights or data", p["bar_selector"]
    tol = float(p.get("tolerance", 0.02))
    for i, (v, h) in enumerate(zip(vals, hs)):
        if abs(h / mx_h - v / mx_v) > tol:
            return FAIL, "bar %d (%s): height ratio %.3f vs data ratio %.3f (tol %.2f)" % (i, labels[i], h / mx_h, v / mx_v, tol), bars[i].label()
    if p.get("label_selector"):
        got = [t.text() for t in select(x.parsed, p["label_selector"])]
        if got != labels:
            return FAIL, "labels %s != expected %s" % (got, labels), p["label_selector"]
    return PASS, "%d bars proportional to dataset %r (tol %.2f)" % (len(bars), p["dataset"], tol), ""


def chk_json_keys(x: Ctx, p):
    for path in p["paths"]:
        try:
            _json_path(x.parsed, path)
        except KeyError:
            return FAIL, "missing path %r" % path, path
    return PASS, "all %d paths present" % len(p["paths"]), ""


def chk_json_computed(x: Ctx, p):
    rows = x.c.datasets[p["dataset"]]
    series = [float(r[p["field"]]) for r in rows]
    op = p["op"]
    ops = {"sum": sum(series), "mean": sum(series) / len(series) if series else 0.0, "max": max(series) if series else 0.0,
           "min": min(series) if series else 0.0, "count": float(len(series))}
    if op not in ops:
        return UNRESOLVED, "unknown op %r" % op, p["path"]
    exp = ops[op]
    try:
        got = _num(_json_path(x.parsed, p["path"]))
    except KeyError:
        return FAIL, "missing path %r" % p["path"], p["path"]
    if got is None:
        return FAIL, "value at %r is not a number" % p["path"], p["path"]
    tol = float(p.get("tolerance", 1e-6))
    ok = abs(got - exp) <= tol * max(1.0, abs(exp))
    return (PASS if ok else FAIL), "artifact %s=%s, independently computed %s(%s)=%s" % (p["path"], got, op, p["field"], round(exp, 6)), p["path"]


def chk_json_range(x: Ctx, p):
    try:
        v = _num(_json_path(x.parsed, p["path"]))
    except KeyError:
        return FAIL, "missing path %r" % p["path"], p["path"]
    if v is None:
        return FAIL, "value not numeric", p["path"]
    lo, hi = p.get("min"), p.get("max")
    ok = (lo is None or v >= lo) and (hi is None or v <= hi)
    return (PASS if ok else FAIL), "%s=%s expected in [%s, %s]" % (p["path"], v, lo, hi), p["path"]


def chk_preserve(x: Ctx, p):
    if not x.baseline_text:
        return UNRESOLVED, "no accepted baseline artifact to compare against", p["selector"]
    base = parse_artifact(x.baseline_text, x.c.artifact_type)
    b = select(base, p["selector"])
    n = select(x.parsed, p["selector"])
    if not b:
        return UNRESOLVED, "baseline has no %r" % p["selector"], p["selector"]
    if [e.outer() for e in b] != [e.outer() for e in n]:
        return FAIL, "protected %r changed vs accepted baseline (%d -> %d element(s))" % (p["selector"], len(b), len(n)), p["selector"]
    return PASS, "protected %r byte-identical (normalised) to baseline" % p["selector"], ""


CHECKS = {
    "element_count": chk_element_count, "attr_required": chk_attr_required, "text_present": chk_text_present,
    "heading_order": chk_heading_order, "contrast_min": chk_contrast, "svg_within_viewbox": chk_svg_within_viewbox,
    "svg_bar_chart_matches": chk_bar_chart, "json_keys_present": chk_json_keys, "json_matches_computed": chk_json_computed,
    "json_value_range": chk_json_range, "preserve_element": chk_preserve,
}


def _visible_text(parsed: Any, artifact_type: str) -> str:
    return parsed.text() if artifact_type != "json" else json.dumps(parsed)


def requirement_verifier(contract: Contract, parsed: Any, artifact_text: str, source: str = "",
                         baseline_text: Optional[str] = None) -> StageB:
    x = Ctx(contract, parsed, artifact_text, baseline_text, source)
    results: List[CheckResult] = []
    for r in contract.requirements:
        try:
            st, obs, ent = CHECKS[r.kind](x, r.params)
        except Exception as ex:  # a verifier bug must fail closed, never pass
            st, obs, ent = UNRESOLVED, "verifier error: %s: %s" % (type(ex).__name__, str(ex)[:120]), ""
        results.append(CheckResult(r.id, st, obs, ent, r.mandatory, r.group, r.kind))
    forb: List[Forbidden] = []
    if contract.artifact_type in ("html", "svg"):
        forb += [Forbidden(f["id"], f["pattern"], f["target"], f["ignore_case"]) for f in BASELINE_FORBIDDEN]
    forb += list(contract.forbidden)
    for f in forb:
        hay = {"artifact": artifact_text, "source": source, "text": _visible_text(parsed, contract.artifact_type)}[f.target]
        m = re.search(f.pattern, hay, re.I if f.ignore_case else 0)
        results.append(CheckResult("forbidden:" + f.id, FAIL if m else PASS,
                                   ("forbidden pattern matched: %r" % m.group(0)[:60]) if m else "absent", f.target, True, "new", "forbidden"))
    passed = all(r.status == PASS for r in results if r.mandatory)
    return StageB(True, passed, results)


def to_dict(o) -> Dict[str, Any]:
    return asdict(o)
