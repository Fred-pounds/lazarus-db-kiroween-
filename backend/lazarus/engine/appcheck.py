"""Checks of a synthesized application: static claims on the host, execution in the sandbox.

A synthesized app is untrusted model output. Nothing here runs it inside the API process; the
sandbox checks run in a hardened container with an internal-only PostgreSQL."""
from __future__ import annotations

import re
from pathlib import Path

from lazarus.engine.runner import DockerSandboxRunner, SandboxError
from lazarus.models.autopsy import VulnerabilitySeverity
from lazarus.models.source import DetectedLanguage, SourceBundle, SourceFile
from lazarus.models.synthesis import AppCheck, SynthesisChange, SynthesisChangeType
from lazarus.pipeline.autopsy import AutopsyAnalyzer

WEAK_HASH = re.compile(r"hashlib\.(md5|sha1)\s*\(|\b(md5|sha1)\s*\(\s*(password|pw|passwd)", re.I)


def _python_files(root: Path) -> dict[str, str]:
    return {str(p.relative_to(root)): p.read_text(encoding="utf-8", errors="replace")
            for p in sorted(root.rglob("*.py")) if ".kiro" not in p.parts and "__pycache__" not in p.parts}


def static_checks(root: Path, changes: list[SynthesisChange]) -> list[AppCheck]:
    """Deterministic claims about the generated source."""
    files = _python_files(root)
    out: list[AppCheck] = []

    bundle = SourceBundle(
        job_id="app-check", root_hash="-", file_count=len(files), detected_primary_language=DetectedLanguage.PYTHON3,
        files=[SourceFile(path=p, content=c, size_bytes=len(c), language=DetectedLanguage.PYTHON3) for p, c in files.items()])
    findings = [f for f in AutopsyAnalyzer().analyze(bundle).vulnerability_findings if f.category == "SQL_INJECTION"]
    out.append(AppCheck(
        name="generated code builds no SQL by string interpolation", ok=not findings,
        detail=("%d files scanned" % len(files)) if not findings else
        "; ".join("%s:%d" % (f.file_path, f.line_start) for f in findings[:5])))

    claims_argon = [c for c in changes if c.change_type == SynthesisChangeType.INTENTIONAL_SECURITY_IMPROVEMENT
                    and "argon2" in c.modern_pattern.lower()]
    weak = [p for p, c in files.items() if not p.startswith("tests/") and WEAK_HASH.search(c)]
    if claims_argon:
        uses_argon = any("argon2" in c.lower() for p, c in files.items() if p.startswith("app/"))
        out.append(AppCheck(
            name="the recorded Argon2id replacement is really in the generated code", ok=uses_argon and not weak,
            detail=("Argon2id is used and no MD5/SHA-1 password hashing remains" if uses_argon and not weak else
                    ("argon2 is never imported under app/" if not uses_argon else "weak hashing remains in " + ", ".join(weak)))))
    elif weak:
        out.append(AppCheck(name="no weak password hashing in generated code", ok=False,
                            detail="MD5/SHA-1 hashing found in " + ", ".join(weak)))
    return out


def run_app_checks(app_dir: str | Path, changes: list[SynthesisChange], fixture_db_dir: str,
                   runner: DockerSandboxRunner | None = None) -> list[AppCheck]:
    """Static claims plus the sandboxed compile/import/migration/test run. Never raises for a bad app."""
    root = Path(app_dir)
    checks = static_checks(root, changes)
    owns = runner is None
    runner = runner or DockerSandboxRunner(fixture_db_dir, modern_runtime="postgres-app")
    try:
        checks += [AppCheck(**c) for c in runner.run_appcheck(str(root))]
    except SandboxError as exc:
        checks.append(AppCheck(name="sandboxed application checks", ok=False,
                               detail="not performed, the sandbox is unavailable: %s" % str(exc)[:300]))
    finally:
        if owns:
            runner.close()
    return checks


def summary_line(detail: str) -> str:
    """The most informative line of a check's detail: a pytest assertion (`E  ...`) over a banner."""
    lines = [l.strip() for l in detail.strip().splitlines() if l.strip()]
    asserts = [l[1:].strip() for l in lines if l.startswith("E ") and len(l[1:].strip()) > 1]
    return ((asserts or lines or [""])[0])[:200]


def failures(checks: list[AppCheck]) -> list[str]:
    return ["generated application check failed - %s: %s" % (c.name, summary_line(c.detail))
            for c in checks if not c.ok]
