"""Report and export built from persisted stage results (no Docker needed)."""
from __future__ import annotations

import hashlib
import io
import json
import zipfile
from datetime import datetime, timezone
from types import SimpleNamespace

import pytest

from lazarus.pipeline.report import build_export, build_report, render_markdown
from lazarus.store.database import get_session
from lazarus.store.job_store import JobStore


def _job(mode="DETERMINISTIC", stage="PARTIALLY_VERIFIED"):
    return SimpleNamespace(job_id="job-r1", execution_mode=mode, stage=stage, sample_id="inventory-orders",
                           source_type="sample")


def _result(stage, status, payload):
    return SimpleNamespace(stage=stage, status=status, artifact_json=json.dumps(payload),
                           completed_at=datetime.now(timezone.utc))


@pytest.mark.parametrize("mode", ["LIVE", "DETERMINISTIC", "REPLAY", "live", "ExecutionMode.REPLAY"])
def test_every_mode_spelling_builds_a_report(mode):
    report = build_report(_job(mode), {})
    assert report.execution_mode.name == mode.upper().split(".")[-1]


def test_report_without_verification_says_not_performed_and_claims_nothing():
    results = {"VERIFYING": _result("VERIFYING", "skipped", {"status": "not_performed", "reason": "restricted"})}
    report = build_report(_job(), results)
    assert not report.verification_performed
    assert report.verification_summary.agreement_description.startswith("Not performed: restricted")
    assert report.verification_summary.is_complete_equivalence_claimed is False
    assert any("No dynamic verification evidence" in x for x in report.known_limitations)
    assert "Not performed" in render_markdown(report)


def test_export_without_artifacts_is_valid_and_manifest_matches(tmp_path, monkeypatch):
    from lazarus.config import settings
    monkeypatch.setattr(settings, "jobs_root", str(tmp_path))
    job = _job()
    data = build_export(job, {}, build_report(job, {}))
    zf = zipfile.ZipFile(io.BytesIO(data))
    names = set(zf.namelist())
    assert {"MANIFEST.txt", "README.md", "report/resurrection_report.json", "report/resurrection_report.md"} <= names
    for line in zf.read("MANIFEST.txt").decode().splitlines():
        digest, name = line.split("  ", 1)
        assert hashlib.sha256(zf.read(name)).hexdigest() == digest, name
    assert "MANIFEST.txt" not in zf.read("MANIFEST.txt").decode()
    assert not any(n.endswith(".env") or n.endswith("store.db") for n in names)


def test_scrub_paths_removes_job_and_repo_prefixes(tmp_path, monkeypatch):
    from lazarus.config import settings
    from lazarus.engine.targets import FIXTURES
    from lazarus.pipeline.report import scrub_paths

    monkeypatch.setattr(settings, "jobs_root", str(tmp_path))
    text = '{"a": "%s/j1/verification/regressions/r.json", "b": "%s/fixtures/x.py"}' % (tmp_path, FIXTURES.parent)
    out = scrub_paths(text, "j1")
    assert str(tmp_path) not in out and str(FIXTURES.parent) not in out
    assert "verification/regressions/r.json" in out and "fixtures/x.py" in out


# --- .env loading ---------------------------------------------------------------------------
def test_env_file_loads_without_overriding_real_environment(tmp_path, monkeypatch):
    from lazarus.config import load_env_file

    env = tmp_path / ".env"
    env.write_text('# comment\n\nLZ_A=plain\nexport LZ_B="quoted value"\nLZ_C=\'single\'\nLZ_D=x # trailing\n'
                   "LZ_E=already-in-env\nnot a pair\n")
    monkeypatch.setenv("LZ_E", "from-shell")
    for name in ("LZ_A", "LZ_B", "LZ_C", "LZ_D"):
        monkeypatch.delenv(name, raising=False)
    loaded = load_env_file(env)
    import os
    assert (os.environ["LZ_A"], os.environ["LZ_B"], os.environ["LZ_C"], os.environ["LZ_D"]) == \
        ("plain", "quoted value", "single", "x")
    assert os.environ["LZ_E"] == "from-shell" and "LZ_E" not in loaded
    for name in ("LZ_A", "LZ_B", "LZ_C", "LZ_D"):
        monkeypatch.delenv(name, raising=False)


def test_loader_reports_names_only_never_values(tmp_path, monkeypatch):
    from lazarus.config import load_env_file

    monkeypatch.delenv("LZ_SECRET", raising=False)
    env = tmp_path / ".env"
    env.write_text("LZ_SECRET=super-secret-value\n")
    loaded = load_env_file(env)
    assert loaded == ["LZ_SECRET"] and "super-secret-value" not in repr(loaded)
    monkeypatch.delenv("LZ_SECRET", raising=False)


def test_example_env_has_no_secret_and_dotenv_is_ignored_by_git_and_docker():
    from pathlib import Path
    root = Path(__file__).resolve().parents[2]
    example = (root / ".env.example").read_text()
    key_line = next(l for l in example.splitlines() if l.startswith("LAZARUS_AI_API_KEY="))
    assert key_line == "LAZARUS_AI_API_KEY="
    assert ".env" in (root / ".gitignore").read_text().split()
    assert ".env" in (root / ".dockerignore").read_text().split()


def test_recorded_machine_paths_are_resolved_and_scrubbed(tmp_path, monkeypatch):
    from lazarus.config import settings
    from lazarus.engine.targets import FIXTURES
    from lazarus.pipeline.report import resolve_modern_dir, scrub_paths

    monkeypatch.setattr(settings, "jobs_root", str(tmp_path))
    foreign = "/home/someone/projects/lazarus-db/fixtures/modern/inventory-orders-fastapi"
    assert resolve_modern_dir(foreign) == FIXTURES.parent / "fixtures/modern/inventory-orders-fastapi"
    assert resolve_modern_dir("/nowhere/at/all") is None
    out = scrub_paths('{"modern_dir": "%s", "x": "/data/other/fixtures/y"}' % foreign, "j1")
    assert "/home/" not in out and "/data/" not in out
    assert '"fixtures/modern/inventory-orders-fastapi"' in out


def test_foreign_job_directories_are_scrubbed(tmp_path, monkeypatch):
    from lazarus.config import settings
    from lazarus.pipeline.report import scrub_paths

    monkeypatch.setattr(settings, "jobs_root", str(tmp_path))
    text = '{"regression_file": "/home/ricky/.cache/lazarus/replay-jobs/35aeb210-893a-4707-a18c-e9ada2c5d968/verification/regressions/r.json"}'
    out = scrub_paths(text, "another-job")
    assert "/home/" not in out and "35aeb210" not in out and "verification/regressions/r.json" in out


def test_recordings_are_made_portable_and_scrubbed_on_export(tmp_path):
    from lazarus.engine.targets import FIXTURES
    from lazarus.pipeline.replay import JOB_PLACEHOLDER, portable
    from lazarus.pipeline.report import scrub_paths

    job_dir = "/home/ricky/.cache/lazarus/replay-jobs/35aeb210-893a-4707-a18c-e9ada2c5d968"
    raw = '{"a": "%s/verification/r.json", "b": "%s/fixtures/modern/x"}' % (job_dir, FIXTURES.parent)
    out = portable(raw, job_dir)
    assert "/home/" not in out and JOB_PLACEHOLDER + "/verification/r.json" in out and '"fixtures/modern/x"' in out
    assert "<job>" not in scrub_paths(out, "j")
