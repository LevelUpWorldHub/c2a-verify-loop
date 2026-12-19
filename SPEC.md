# 03 Spec: c2a-verify-loop

Project: Coding2Anything (item 3 of 7) | Stage 3 of 6 | Tracks: **Software/Product** + **Operational Playbook** | Autonomy L0 (spec and offline prototype only) | 2026-12-12 (PST)

## 0. Legend: what is from the paper vs what is ours
| Tag | Meaning |
|---|---|
| **[PAPER]** | Idea stated in arXiv 2612.11844 (section cited). Verified in the text; its numbers are secondary and unused |
| **[OURS]** | Design choice made by us. Not a finding, not claimed by the paper |
| **[POLICY]** | A threshold or target set as policy by this OS. Not a measurement |

## 1. Deliverable
**`c2a-verify-loop`**: a sandboxed "code-as-deliverable" generation loop with **post-execution requirement verification and bounded repair** for Level Up World LLC A structured brief becomes generated HTML or SVG storefront sections, charts and dashboard JSON; nothing is promoted because it *ran*, only because it *runs and meets every mandatory requirement*. **[PAPER]** execution is not task completion (Fig. 5 caption, Sec 4.2). **[OURS]** the concrete loop, contract schema, sandbox layers and promotion mechanics below.

Prototype: `prototype/` (stdlib-only Python, dry-run by default, zero network calls, 154 tests). Not wired to any LLM and not wired to Wondelle.store.

## 2. Architecture
```
 Spec Contract  ->  Sandboxed Generator  ->  Execution Gate (Stage A)  ->  Requirement Verifier (Stage B)
 (JSON, validated)   (candidate program)      exit 0 / limits / parses     R_new + R_keep + holdout + forbidden
        ^                    ^                         | fail                       | fail
        |                    +---- Bounded Repair Loop-+----------------------------+
        |                          (requirement-indexed feedback, caps, no-progress guard)
        |                                                         | all mandatory pass
        +-------------------------------------------------- Artifact Promotion (diff, history, rollback)
                                                     local store only; publishing is a separate L1 action
```
| Component | File | Responsibility |
|---|---|---|
| Spec Contract | `c2a/contract.py` | Schema, validation, hard caps. Rejects unknown kinds, kind/artifact mismatches, bad regex, banned imports in the allow-list, repair cap over 5 |
| Sandboxed Generator runner | `c2a/sandbox.py`, `c2a/sandbox_child.py` | AST screen, subprocess with rlimits, import allow-list, reduced builtins, timeout kill, output cap |
| Execution Gate (Stage A) | `c2a/verifier.py` `execution_gate` | Did it run within limits and is the output a parseable artifact of the declared type |
| Requirement Verifier (Stage B) | `c2a/verifier.py` `requirement_verifier` | 11 requirement kinds plus always-on forbidden patterns; pass/fail/unresolved with observation and entity |
| Bounded Repair Loop | `c2a/loop.py`, `c2a/generator.py` | Attempts capped, no-progress guard, cost cap, holdout-aware feedback |
| Artifact Promotion | `c2a/store.py` | Staging, atomic promote, unified diff, append-only history, rollback |
| LLM adapter | `c2a/llm_adapter.py` | Interface only. **Refuses live mode** without an owner L1 reference and an injected backend; contains no transport |
| Report | `c2a/report.py` | JSON + Markdown contrasting Execution Pass Rate with True Requirement Pass Rate |

## 3. Spec Contract (the definition of "done")
Fields: `id`, `title`, `artifact_type` (`html|svg|json`), `generator_language` (`python|static`), `brief` (treated as data), `requirements[]`, `forbidden[]`, `max_repair_iterations` (0 to 5), `max_cost_usd`, `limits{timeout_s, cpu_s, memory_mb, max_output_bytes, allowed_imports}`, `datasets{}` (independent ground truth for checks).

Requirement fields: `id`, `kind`, `params`, `mandatory` (default true), `group` (`new` = requested change, `keep` = protected requirement **[PAPER]** R_new / R_keep), `holdout` (reserved acceptance check, **[PAPER]** Sec 3.5 "reserved" evidence), `description`.

| Kind | Applies to | Checks |
|---|---|---|
| `element_count` | html, svg | selector matches within min/max |
| `attr_required` | html, svg | every match has a non-empty attribute (alt, lang, href, aria-label) |
| `text_present` | html, svg | regex or literal found N times, optionally scoped |
| `heading_order` | html | one h1 (configurable), no skipped levels |
| `contrast_min` | html | WCAG contrast ratio from inline colours, inherited backgrounds; unparseable colours are unresolved |
| `svg_within_viewbox` | svg | rect, circle, ellipse, line, text inside viewBox; transforms are unresolved |
| `svg_bar_chart_matches` | svg | bar count, bar-height ratios and labels match a dataset in the contract |
| `json_keys_present` | json | dotted paths exist |
| `json_matches_computed` | json | value equals sum/mean/max/min/count recomputed from a contract dataset |
| `json_value_range` | json | numeric value within bounds (catches percent vs fraction slips) |
| `preserve_element` | html, svg | selector's normalised markup identical to the last promoted version (protected requirement) |

**Always-on forbidden patterns** for html/svg (a contract can add, never remove): script tags, `javascript:` URLs, inline event handlers, iframe/object/embed/foreignObject, external `src/href` resources, DOCTYPE/ENTITY declarations. Extra forbidden patterns can target the raw artifact, its visible text, or the generator source.

## 4. Acceptance rule
- **Stage A (execution gate)**: exit code 0; no timeout; no sandbox violation; output within cap; output non-empty; output parses as the declared type (HTML has elements; SVG is well-formed XML with an svg root and no DTD/entities; JSON loads).
- **Stage B (requirements)**: runs only if Stage A passed. Every **mandatory** requirement must be `pass`; `fail` and `unresolved` both block (fail closed); any forbidden pattern blocks; a verifier exception becomes `unresolved`.
- **Accept = Stage A pass AND Stage B pass.** Stage A alone never promotes. **[PAPER]** Sec 3.5: mandatory requirements alongside any aggregate score; **[OURS]** binary gate, no aggregate score.

## 5. Bounded repair loop
1. Attempts allowed = 1 + `max_repair_iterations` (**[POLICY]** hard ceiling 5 repairs; a contract may only lower it).
2. Feedback is **requirement-indexed**: failing requirement ids with observation and entity, or the Stage-A category (`timeout`, `sandbox_violation`, ...). **[PAPER]** Sec 3.5: repair identifies the affected entity and checks both the requested and protected properties.
3. **Holdout** requirements are verified for acceptance but only a *count* of hidden failures is returned to the generator and prompt. **[PAPER]** Sec 3.5: independent acceptance evidence when the same verifier guides selection. **[OURS]** the withheld-details mechanism.
4. **No-progress guard**: if the next candidate is byte-identical to the previous one, stop (a deterministic run cannot differ). **[OURS]**
5. **Cost cap**: a candidate whose cost would exceed `max_cost_usd` is not run. Cost counts failed attempts. **[PAPER]** Sec 4.1 (count failed attempts); **[OURS]** enforcement.
6. On exhaustion nothing is promoted; the previously promoted version stays live (rollback by construction).

## 6. Security sandbox rules
Layers (all **[OURS]**, motivated by **[PAPER]** Sec 3.4):
1. **Static AST screen before any execution**: imports must be on the allow-list (default: math, json, re, textwrap, string, itertools, collections, datetime, html, decimal, statistics, functools); calls to eval, exec, compile, open, input, __import__, globals, locals, vars, getattr, setattr, delattr are rejected; any dunder attribute or name; string literals containing a double underscore (blocks format-string attribute tricks); attributes such as `sys`, `os`, `modules`, `subprocess`, `socket`.
2. **Separate process**: `python3 -I -S -B`, empty environment, temp working directory, stdin closed, new session so the whole group can be killed.
3. **Resource limits** set in the child: CPU seconds, address space, file size (1 MB), open files (32), core dumps off, process count 0.
4. **Runtime import guard and reduced builtins** (defence in depth if the AST screen is bypassed).
5. **Wall-clock timeout** kills the process group; **stdout cap** aborts oversize output.
6. **Allow-list can never include** os, sys, subprocess, socket, ctypes, importlib, builtins, shutil, pathlib, urllib, http, ssl, pickle, marshal, multiprocessing, threading, signal, resource, io (contract validation rejects it).
7. **Artifact-level**: always-on forbidden patterns; SVG parsed as XML with DTD/entities refused.
8. **Briefs are data**: they are placed in the prompt as quoted content and can never relax any rule above.

**Honest limit:** CPython cannot be sandboxed from the inside; layers 1, 4 and 7 reduce risk but are not a security boundary. **Before any live LLM output runs, an OS-level boundary is required (L1):** container or microVM, no network namespace, read-only root, non-root user, seccomp, cgroup limits. The prototype only ever runs deterministic, locally authored programs.

## 7. Diff, promotion, rollback
- Each executed artifact is written to `staging/<id>/attempt-N.<ext>` for audit (promoted or not).
- Promotion is an atomic local write: `history/<id>/vN-<sha8>.<ext>` (append-only), `promoted/<id>/artifact.<ext>`, `manifest.json` (version, sha256, bytes, attempt metadata), and `vN.diff` (unified diff against the previous promoted version). **[PAPER]** Sec 3.4: isolate candidate changes in a copy, record the diff, run checks, commit only the accepted state.
- Rollback: automatic on exhaustion (previous version stays live); manual `python3 c2a_loop.py rollback --store ... --contract-id ... --ext ... [--to N]` repoints to an earlier version without deleting history.
- **Promotion here means a local file pointer only.** Publishing to Wondelle.store or anywhere external is a separate L1 action. **[PAPER]** external side effects may not be reversible, so publish needs confirmation.

## 8. KPIs
Definitions follow **[PAPER]** Sec 4.1 (unit = task; acceptance = (1/N) sum d_i q_i; count failed attempts). Targets are **[POLICY]**; **no baseline exists yet** and no measured value is claimed.
| ID | KPI | Definition | Target |
|---|---|---|---|
| K1 | **First-pass execution rate vs semantic requirement pass rate** | per task, attempt 1: Stage A passes vs (A and B) passes; report both and the gap in pp | No numeric target until baseline measured on Level Up tasks. The gap itself is the diagnostic |
| K2 | **False-green escape rate** | promoted artifacts that fail an independent human or held-out audit / promoted artifacts | 0 **[POLICY]** |
| K3 | **Repair convergence rate** | tasks accepted after repair / tasks needing repair | Set after baseline; report mean attempts to accept alongside |
| K4 | **Cost and iteration cap compliance** | cost per accepted artifact including failed attempts; attempts per task; cap breaches | 0 cap breaches **[POLICY]**; dollar cap set by the owner at L1 |
| K5 | **Rollback success rate** | failed tasks that leave the previous version live and byte-identical | 100% **[POLICY]** (verified locally by tests) |
| K6 (playbook) | **Human review minutes per promoted artifact** | sampled audit time | Measure first; no target |

Dry-run numbers in `out/run/report.md` are **SYNTHETIC** (eight hand-built scenarios). They show the gap mechanism works (75.0% execute vs 12.5% truly pass on first attempt in those fixtures); they predict nothing about a real generator.

## 9. Operational playbook (Level Up World LLC)
1. **Author the contract first.** A human writes or approves requirements (and at least one holdout and one `keep` requirement for revisions) *before* generation. No contract, no run.
2. **Tier by blast radius.** Tier 0: local files only (this prototype). Tier 1: staged preview, human click to publish. Tier 2: auto-publish (not authorised; needs explicit owner approval per asset class).
3. **Audit sampling.** Human-review a sample of promoted artifacts each week; log disagreements as K2 escapes and add a requirement or holdout for each one.
4. **Rollback trigger.** Any escape, any cap breach, or any sandbox violation from a *trusted* generator pauses promotion for that contract until reviewed.
5. **Change control.** Contract edits are versioned; a contract change re-runs the suite and compares K1 before and after.
6. **Incident response.** Revert with the rollback command, keep staging artifacts, record the failing requirement id and whether it was visible or holdout.
7. **Ownership.** One named owner per contract. Wondelle.store publishing is coordinated with the store's separate operations assistant.

## 10. Level Up use cases mapped to the prototype
| Use case | Artifact type | Prototype coverage |
|---|---|---|
| Wondelle.store storefront sections from a structured brief | html | Covered (synthetic fixtures: cards, alt text, heading order, contrast, lang, CTA link, promo text, protected header/footer) |
| Revenue charts | svg | Covered (bars vs dataset, labels, viewBox bounds, aria-label, title) |
| KPI dashboards | json | Covered (independent recomputation, ranges, keys) |
| Procedural 3D or scene specs | json DSL | **Not built.** Would be a JSON scene DSL plus kinds like object counts, bounds, no unrelated change (**[PAPER]** Code4Scene preservation point) |
| Live LLM generation | any | Interface only, refused without L1 |

## 11. Limitations and non-goals
- Verification proves only the stated requirements; incomplete contracts pass incomplete artifacts. Not a design-quality or brand-fit judge.
- Contrast uses inline styles only (no stylesheet cascade); SVG bounds ignore transforms (unresolved); HTML parsing is the stdlib tolerant parser, not a browser. Rendered-pixel checks are not included.
- The sandbox is not a security boundary (section 6).
- Offline generators are deterministic stand-ins; they do not predict LLM behaviour.
- No network, no publishing, no secrets, no spend in this stage.

## 12. Path to live use
Live use requires owner approval covering: the LLM backend, a spend cap, data scope, an OS-level sandbox, a baseline experiment, and per-destination publishing. Until then the prototype stays offline (dry-run only).
