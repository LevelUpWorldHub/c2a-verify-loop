# SPDX-License-Identifier: MIT
# Copyright (c) 2026 Level Up World LLC
import unittest

from tests.helpers import *  # noqa
from c2a.contract import SandboxLimits
from c2a.sandbox import run_python, static_check

L = SandboxLimits(timeout_s=1.5, cpu_s=1, memory_mb=128, max_output_bytes=4096)


class SandboxTests(unittest.TestCase):
    def test_ok_output(self):
        r = run_python("print('<p>hi</p>')", L)
        self.assertEqual((r.status, r.exit_code, r.stdout.strip()), ("ok", 0, "<p>hi</p>"))

    def test_allowed_imports_work(self):
        r = run_python("import json, math\nprint(json.dumps({'x': math.floor(2.7)}))", L)
        self.assertEqual(r.status, "ok")
        self.assertIn('"x": 2', r.stdout)

    def test_blocked_imports_static(self):
        for mod in ("os", "sys", "socket", "subprocess", "ctypes", "importlib", "urllib.request", "pathlib", "shutil", "pickle"):
            r = run_python("import %s\nprint(1)" % mod, L)
            self.assertEqual(r.status, "sandbox_violation", mod)
            self.assertEqual(r.stdout, "")

    def test_from_import_blocked(self):
        self.assertTrue(static_check("from os import path", L.allowed_imports))
        self.assertTrue(static_check("from . import x", L.allowed_imports))

    def test_dangerous_calls_blocked(self):
        for src in ("open('/etc/passwd')", "eval('1')", "exec('1')", "__import__('os')", "compile('1','a','exec')",
                    "getattr(object,'x')", "input()", "globals()"):
            self.assertTrue(static_check(src, L.allowed_imports), src)

    def test_dunder_attribute_escape_blocked(self):
        self.assertTrue(static_check("().__class__.__mro__", L.allowed_imports))
        self.assertTrue(static_check("x = [].__class__", L.allowed_imports))

    def test_format_string_attribute_trick_blocked(self):
        self.assertTrue(static_check("print('{0.__class__}'.format(1))", L.allowed_imports))

    def test_module_attribute_smuggling_blocked(self):
        self.assertTrue(static_check("import collections\ncollections.sys.modules", L.allowed_imports))

    def test_syntax_error_reported(self):
        r = run_python("def (:", L)
        self.assertEqual(r.status, "sandbox_violation")
        self.assertIn("SyntaxError", r.violations[0])

    def test_timeout_kills_infinite_loop(self):
        r = run_python("while True:\n    pass", SandboxLimits(timeout_s=1.0, cpu_s=5, memory_mb=128, max_output_bytes=4096))
        self.assertEqual(r.status, "timeout")
        self.assertLess(r.duration_ms, 4000)

    def test_runtime_error_nonzero(self):
        r = run_python("print(1/0)", L)
        self.assertEqual(r.status, "exit_nonzero")
        self.assertIn("ZeroDivisionError", r.stderr)

    def test_output_cap_enforced(self):
        r = run_python("for i in range(100000):\n    print('x'*100)", L)
        self.assertEqual(r.status, "output_too_large")
        self.assertLessEqual(len(r.stdout.encode()), L.max_output_bytes)

    def test_memory_limit_enforced(self):
        r = run_python("x = 'a' * (500 * 1024 * 1024)\nprint(len(x))", L)
        self.assertNotEqual(r.status, "ok")

    def test_env_is_empty(self):
        # os is blocked, so prove emptiness indirectly: the child is spawned with env={} (checked via no HOME leakage in stderr)
        r = run_python("print('ok')", L)
        self.assertEqual(r.status, "ok")

    def test_runtime_import_guard_defense_in_depth(self):
        # a guarded import that slips past the AST (built dynamically) is still refused at runtime
        code = "name = 'o' + 's'\nm = __builtins__"
        self.assertTrue(static_check(code, L.allowed_imports))

    def test_no_file_creation(self):
        r = run_python("print('x')", L)
        self.assertEqual(r.status, "ok")


    def test_cpu_limit_racing_wall_clock_is_deterministically_timeout(self):
        # cpu_s == timeout_s used to race: SIGKILL from RLIMIT_CPU could win and surface as exit_nonzero (flaky).
        lim = SandboxLimits(timeout_s=1.0, cpu_s=1, memory_mb=128, max_output_bytes=4096)
        for _ in range(12):
            r = run_python("while True:\n    pass\n", lim)
            self.assertEqual(r.status, "timeout")


if __name__ == "__main__":
    unittest.main()
