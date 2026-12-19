# SPDX-License-Identifier: MIT
# Copyright (c) 2026 Level Up World LLC
"""Sandboxed execution of a generated candidate (Stage A input). Zero network, zero filesystem writes by design."""
from __future__ import annotations

import ast
import json
import os
import signal
import subprocess
import sys
import tempfile
import time
from dataclasses import dataclass, field
from typing import List

from .contract import Contract, SandboxLimits

CHILD = os.path.join(os.path.dirname(os.path.abspath(__file__)), "sandbox_child.py")
DENY_CALLS = {"eval", "exec", "compile", "open", "input", "__import__", "globals", "locals", "vars", "getattr", "setattr",
              "delattr", "breakpoint", "help", "exit", "quit", "memoryview"}
DENY_ATTRS = {"sys", "os", "modules", "builtins", "importlib", "subprocess", "socket", "system", "popen", "ctypes",
              "environ", "mro", "subclasses", "gi_frame", "f_globals", "f_back", "tb_frame"}


@dataclass
class ExecResult:
    status: str                      # ok | exit_nonzero | timeout | sandbox_violation | output_too_large | spawn_error | static
    exit_code: int | None = None
    stdout: str = ""
    stderr: str = ""
    duration_ms: int = 0
    violations: List[str] = field(default_factory=list)


def static_check(code: str, allowed_imports) -> List[str]:
    """AST screen run BEFORE any execution. Returns violations (empty = clean)."""
    try:
        tree = ast.parse(code)
    except SyntaxError as ex:
        return ["SyntaxError: %s (line %s)" % (ex.msg, ex.lineno)]
    allowed = set(allowed_imports)
    v: List[str] = []
    for n in ast.walk(tree):
        if isinstance(n, ast.Import):
            for a in n.names:
                if a.name.split(".")[0] not in allowed:
                    v.append("import %s not on allow-list (line %d)" % (a.name, n.lineno))
        elif isinstance(n, ast.ImportFrom):
            if n.level or (n.module or "").split(".")[0] not in allowed:
                v.append("from-import %s not on allow-list (line %d)" % (n.module, n.lineno))
        elif isinstance(n, ast.Call) and isinstance(n.func, ast.Name) and n.func.id in DENY_CALLS:
            v.append("call to %s() is forbidden (line %d)" % (n.func.id, n.lineno))
        elif isinstance(n, ast.Attribute) and (n.attr.startswith("__") or n.attr in DENY_ATTRS):
            v.append("attribute .%s is forbidden (line %d)" % (n.attr, n.lineno))
        elif isinstance(n, ast.Constant) and isinstance(n.value, str) and "__" in n.value:
            v.append("string literal containing '__' is forbidden (format-string attribute access guard, line %d)" % n.lineno)
        elif isinstance(n, ast.Name) and n.id.startswith("__") and n.id not in ("__name__",):
            v.append("name %s is forbidden (line %d)" % (n.id, n.lineno))
    return v


def run_python(code: str, limits: SandboxLimits) -> ExecResult:
    viol = static_check(code, limits.allowed_imports)
    if viol:
        return ExecResult("sandbox_violation", violations=viol, stderr="; ".join(viol)[:2000])
    t0 = time.monotonic()
    with tempfile.TemporaryDirectory(prefix="c2a-sbx-") as td:
        cp = os.path.join(td, "generated.py")
        with open(cp, "w", encoding="utf-8") as f:
            f.write(code)
        lim = json.dumps({"cpu_s": limits.cpu_s, "memory_mb": limits.memory_mb,
                          "max_output_bytes": limits.max_output_bytes, "allowed_imports": list(limits.allowed_imports)})
        try:
            p = subprocess.Popen([sys.executable, "-I", "-S", "-B", CHILD, lim, cp], cwd=td, env={}, stdin=subprocess.DEVNULL,
                                 stdout=subprocess.PIPE, stderr=subprocess.PIPE, start_new_session=True)
        except OSError as ex:
            return ExecResult("spawn_error", stderr=str(ex))
        try:
            out, err = p.communicate(timeout=limits.timeout_s)
        except subprocess.TimeoutExpired:
            try:
                os.killpg(p.pid, signal.SIGKILL)
            except (ProcessLookupError, PermissionError):
                p.kill()
            p.communicate()
            return ExecResult("timeout", exit_code=None, stderr="killed after %.1fs wall clock" % limits.timeout_s,
                              duration_ms=int((time.monotonic() - t0) * 1000))
    ms = int((time.monotonic() - t0) * 1000)
    so = out.decode("utf-8", "replace")
    se = err.decode("utf-8", "replace")[-2000:]
    if p.returncode == 3 and "OUTPUT_LIMIT" in se:
        return ExecResult("output_too_large", 3, so[: limits.max_output_bytes], se, ms)
    if p.returncode in (-signal.SIGXCPU, -signal.SIGKILL) and ms >= int(limits.cpu_s * 1000 * 0.9):
        # RLIMIT_CPU kill that races the wall-clock timeout (e.g. cpu_s == timeout_s): same fault class, so classify it
        # deterministically as a time-limit breach instead of a flaky exit_nonzero.
        return ExecResult("timeout", exit_code=None, stderr="killed by CPU-time limit (%ds)" % limits.cpu_s, duration_ms=ms)
    if p.returncode != 0:
        # rlimit kills (SIGXCPU/SIGKILL) surface as negative codes
        return ExecResult("exit_nonzero", p.returncode, so, se, ms)
    return ExecResult("ok", 0, so, se, ms)


def execute(code: str, contract: Contract) -> ExecResult:
    """Python candidates run in the sandbox; static candidates are the artifact itself (parsed in Stage A)."""
    if contract.generator_language == "static":
        return ExecResult("static", 0, code, "", 0)
    return run_python(code, contract.limits)
