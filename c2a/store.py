# SPDX-License-Identifier: MIT
# Copyright (c) 2026 Level Up World LLC
"""Local artifact store: staging, promotion with diff, history, rollback. Local files only; never publishes."""
from __future__ import annotations

import difflib
import hashlib
import json
import os
from typing import Any, Dict, List, Optional


def sha256(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


class ArtifactStore:
    def __init__(self, root: str):
        self.root = root

    def _d(self, *p: str) -> str:
        path = os.path.join(self.root, *p)
        os.makedirs(path, exist_ok=True)
        return path

    def _atomic(self, path: str, text: str) -> None:
        tmp = path + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            f.write(text)
        os.replace(tmp, path)

    def stage(self, cid: str, attempt: int, ext: str, text: str) -> str:
        p = os.path.join(self._d("staging", cid), "attempt-%d.%s" % (attempt, ext))
        self._atomic(p, text)
        return p

    def manifest(self, cid: str) -> Dict[str, Any]:
        mp = os.path.join(self.root, "promoted", cid, "manifest.json")  # read-only: never creates directories
        if os.path.exists(mp):
            with open(mp, "r", encoding="utf-8") as f:
                return json.load(f)
        return {"contract_id": cid, "current": None, "versions": []}

    def current_text(self, cid: str) -> Optional[str]:
        m = self.manifest(cid)
        if not m["current"]:
            return None
        v = next(v for v in m["versions"] if v["version"] == m["current"])
        with open(v["path"], "r", encoding="utf-8") as f:
            return f.read()

    def promote(self, cid: str, ext: str, text: str, meta: Dict[str, Any]) -> Dict[str, Any]:
        m = self.manifest(cid)
        prev = self.current_text(cid)
        n = len(m["versions"]) + 1
        hd = self._d("history", cid)
        path = os.path.join(hd, "v%d-%s.%s" % (n, sha256(text)[:8], ext))
        self._atomic(path, text)
        diff = "".join(difflib.unified_diff((prev or "").splitlines(True), text.splitlines(True),
                                            "v%d" % (n - 1 if prev else 0), "v%d" % n))
        entry = {"version": n, "sha256": sha256(text), "path": path, "bytes": len(text.encode("utf-8")),
                 "diff_lines": len(diff.splitlines()), "meta": meta}
        m["versions"].append(entry)
        m["current"] = n
        self._atomic(os.path.join(self._d("promoted", cid), "artifact." + ext), text)
        self._atomic(os.path.join(self._d("promoted", cid), "manifest.json"), json.dumps(m, indent=2, sort_keys=True))
        self._atomic(os.path.join(hd, "v%d.diff" % n), diff)
        return {**entry, "diff": diff}

    def rollback(self, cid: str, ext: str, to_version: Optional[int] = None) -> Optional[int]:
        """Point 'current' at an earlier version (default: previous). Returns the new current version or None."""
        m = self.manifest(cid)
        if not m["current"]:
            return None
        target = to_version if to_version is not None else m["current"] - 1
        v = next((v for v in m["versions"] if v["version"] == target), None)
        if v is None:
            return None
        with open(v["path"], "r", encoding="utf-8") as f:
            self._atomic(os.path.join(self._d("promoted", cid), "artifact." + ext), f.read())
        m["current"] = target
        self._atomic(os.path.join(self._d("promoted", cid), "manifest.json"), json.dumps(m, indent=2, sort_keys=True))
        return target
