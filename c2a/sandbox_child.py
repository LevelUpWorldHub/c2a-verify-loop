# SPDX-License-Identifier: MIT
# Copyright (c) 2026 Level Up World LLC
"""Child process entry point. Runs generated Python under rlimits, an import allow-list and reduced builtins.

NOT a hard security boundary (CPython cannot be sandboxed in-process). It is defense in depth on top of the
parent's static AST check, process isolation (-I -S), empty environment, temp cwd, timeout kill and rlimits.
Any live (L1) deployment must add OS-level isolation (container / nsjail / gVisor) and a no-network namespace.
"""
import builtins
import json
import sys


def main() -> int:
    limits = json.loads(sys.argv[1])
    code_path = sys.argv[2]
    allowed = set(limits["allowed_imports"])
    try:
        import resource
        mb = 1024 * 1024
        for name, val in (("RLIMIT_CPU", limits["cpu_s"]), ("RLIMIT_AS", limits["memory_mb"] * mb),
                          ("RLIMIT_FSIZE", 1 * mb), ("RLIMIT_NOFILE", 32), ("RLIMIT_CORE", 0), ("RLIMIT_NPROC", 0)):
            try:
                resource.setrlimit(getattr(resource, name), (val, val))
            except (ValueError, OSError):
                pass
    except ImportError:
        pass
    with open(code_path, "r", encoding="utf-8") as f:
        src = f.read()
    real_import = builtins.__import__

    def guarded_import(name, globals=None, locals=None, fromlist=(), level=0):
        if level != 0 or name.split(".")[0] not in allowed:
            raise ImportError("import of %r blocked by sandbox allow-list" % name)
        return real_import(name, globals, locals, fromlist, level)

    deny = {"open", "eval", "exec", "compile", "input", "breakpoint", "globals", "locals", "vars", "getattr",
            "setattr", "delattr", "help", "exit", "quit", "memoryview", "__loader__", "__spec__"}
    safe = {k: v for k, v in vars(builtins).items() if k not in deny}
    safe["__import__"] = guarded_import
    cap = limits["max_output_bytes"]

    class Capped:
        def __init__(self):
            self.n = 0

        def write(self, s):
            self.n += len(s.encode("utf-8", "replace"))
            if self.n > cap:
                raise OutputLimit("output exceeds %d bytes" % cap)
            return sys.__stdout__.write(s)

        def flush(self):
            sys.__stdout__.flush()

    class OutputLimit(Exception):
        pass

    code = builtins.compile(src, "<generated>", "exec")
    sys.stdout = Capped()
    try:
        builtins.exec(code, {"__builtins__": safe, "__name__": "__generated__"})
    except OutputLimit as ex:
        sys.stderr.write("OUTPUT_LIMIT: %s\n" % ex)
        return 3
    finally:
        sys.stdout.flush()
    return 0


if __name__ == "__main__":
    sys.exit(main())
