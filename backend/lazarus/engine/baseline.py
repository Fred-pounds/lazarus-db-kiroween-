"""Write-once legacy baseline and protected-artifact integrity checks (LDB-072)."""
from __future__ import annotations

import hashlib
import json
import os
import stat
from pathlib import Path

from lazarus.engine.types import Case, CaseResult


class BaselineIntegrityError(Exception):
    """A protected artifact changed after it was sealed."""


def sha256_file(path: str | Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as handle:
        for block in iter(lambda: handle.read(65536), b""):
            h.update(block)
    return h.hexdigest()


def sha256_tree(root: str | Path) -> str:
    """Hash of every regular file under root (relative path + content)."""
    root = Path(root)
    h = hashlib.sha256()
    for path in sorted(p for p in root.rglob("*") if p.is_file() and "__pycache__" not in p.parts):
        h.update(str(path.relative_to(root)).encode())
        h.update(b"\0")
        h.update(path.read_bytes())
        h.update(b"\0")
    return h.hexdigest()


def _seal(path: Path) -> None:
    os.chmod(path, stat.S_IRUSR | stat.S_IRGRP | stat.S_IROTH)  # 0444


class BaselineStore:
    """Legacy results, written once per job and then only ever read."""

    def __init__(self, path: str | Path) -> None:
        self.path = Path(path)

    def write(self, cases: list[Case], results: dict[str, CaseResult], meta: dict) -> str:
        if self.path.exists():
            raise BaselineIntegrityError("baseline already exists at %s; it is write-once" % self.path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        payload = {
            "meta": meta,
            "cases": [c.model_dump() for c in cases],
            "results": {cid: r.model_dump() for cid, r in sorted(results.items())},
        }
        self.path.write_text(json.dumps(payload, sort_keys=True, default=repr))
        _seal(self.path)
        return sha256_file(self.path)

    def read(self, expected_hash: str) -> tuple[list[Case], dict[str, CaseResult]]:
        self.verify(expected_hash)
        payload = json.loads(self.path.read_text())
        cases = [Case(**c) for c in payload["cases"]]
        results = {cid: CaseResult(**r) for cid, r in payload["results"].items()}
        return cases, results

    def verify(self, expected_hash: str) -> None:
        actual = sha256_file(self.path)
        if actual != expected_hash:
            raise BaselineIntegrityError(
                "baseline hash changed: expected %s, found %s" % (expected_hash, actual))


class ProtectedArtifacts:
    """Hashes of everything the repair agent must not touch."""

    def __init__(self, paths: dict[str, Path]) -> None:
        self.paths = paths
        self.hashes = self._measure()

    def _measure(self) -> dict[str, str]:
        out = {}
        for name, path in self.paths.items():
            if path.is_dir():
                out[name] = sha256_tree(path)
            elif path.exists():
                out[name] = sha256_file(path)
            else:
                out[name] = "absent"
        return out

    def violations(self) -> list[str]:
        now = self._measure()
        return ["%s changed (%s -> %s)" % (n, self.hashes[n][:12], now[n][:12])
                for n in self.hashes if now[n] != self.hashes[n]]

    def reseal(self, name: str) -> None:
        """Called only by the verifier itself when it appends a new counterexample."""
        self.hashes[name] = self._measure()[name]
