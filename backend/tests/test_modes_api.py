"""Execution modes, restricted demo policy, upload safety, SSE resume (no Docker)."""
from __future__ import annotations

import io
import json
import zipfile

import pytest

from lazarus.config import settings


@pytest.fixture
def restricted(monkeypatch):
    monkeypatch.setattr(settings, "demo_mode", "restricted")


@pytest.fixture
def with_ai(monkeypatch):
    monkeypatch.setattr(settings, "ai_api_key", "test-key-not-used")


def _post(client, **body):
    return client.post("/jobs", json=body)


def _zip(entries: dict[str, bytes]) -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        for name, data in entries.items():
            zf.writestr(name, data)
    return buf.getvalue()


def test_live_without_ai_key_is_refused_not_faked(test_client, monkeypatch):
    monkeypatch.setattr(settings, "ai_api_key", "")
    r = _post(test_client, source_type="sample", sample_id="inventory-orders", execution_mode="live")
    assert r.status_code == 422 and r.json()["detail"]["code"] == "AI_NOT_CONFIGURED"


def test_default_mode_is_deterministic_without_key_and_live_with_key(test_client, monkeypatch):
    monkeypatch.setattr(settings, "ai_api_key", "")
    job = _post(test_client, source_type="sample", sample_id="inventory-orders").json()["job_id"]
    assert test_client.get("/jobs/%s" % job).json()["execution_mode"] == "DETERMINISTIC"
    monkeypatch.setattr(settings, "ai_api_key", "k")
    job = _post(test_client, source_type="sample", sample_id="inventory-orders").json()["job_id"]
    assert test_client.get("/jobs/%s" % job).json()["execution_mode"] == "LIVE"


def test_replay_without_recording_is_refused(test_client, monkeypatch):
    monkeypatch.setattr("lazarus.pipeline.replay.load_meta", lambda sample_id: None)
    r = _post(test_client, source_type="sample", sample_id="inventory-orders", execution_mode="replay")
    assert r.status_code == 409 and r.json()["detail"]["code"] == "NO_RECORDING"


def test_invalid_mode_is_rejected(test_client):
    assert _post(test_client, source_type="sample", sample_id="inventory-orders",
                 execution_mode="turbo").status_code == 422


class TestRestrictedDemo:
    def test_config_advertises_restriction(self, test_client, restricted):
        cfg = test_client.get("/config").json()
        modes = {m["mode"]: m for m in cfg["execution_modes"]}
        assert cfg["demo_mode"] == "restricted"
        assert not modes["LIVE"]["available"] and not modes["DETERMINISTIC"]["available"]
        assert any("Restricted" in r for r in cfg["restrictions"])

    def test_upload_is_forbidden(self, test_client, restricted):
        r = test_client.post("/jobs/upload", files={"file": ("a.zip", _zip({"a.py": b"x=1"}))})
        assert r.status_code == 403 and r.json()["detail"]["code"] == "RESTRICTED"

    def test_sample_must_be_replay(self, test_client, restricted):
        r = _post(test_client, source_type="sample", sample_id="inventory-orders", execution_mode="deterministic")
        assert r.status_code == 403

    def test_paste_never_goes_to_ai(self, test_client, restricted, with_ai):
        r = _post(test_client, source_type="paste", source_text="x = 1", execution_mode="live")
        assert r.status_code == 403


class TestUpload:
    def test_path_traversal_and_symlink_rejected(self, test_client, monkeypatch):
        monkeypatch.setattr(settings, "ai_api_key", "")
        r = test_client.post("/jobs/upload", data={"execution_mode": "deterministic"},
                             files={"file": ("a.zip", _zip({"../../etc/evil.py": b"x=1"}))})
        assert r.status_code == 422 and r.json()["detail"]["code"] == "ARCHIVE_REJECTED"
        assert "traversal" in r.json()["detail"]["message"].lower()

    def test_valid_archive_creates_static_only_job(self, test_client, monkeypatch):
        monkeypatch.setattr(settings, "ai_api_key", "")
        r = test_client.post("/jobs/upload", data={"execution_mode": "deterministic"},
                             files={"file": ("a.zip", _zip({"app/db.py": b"import sqlite3\nx = 'select * from t where a=%s' % y\n"}))})
        assert r.status_code == 200
        job = test_client.get("/jobs/%s" % r.json()["job_id"]).json()
        assert job["source_type"] == "upload" and job["sample_id"] is None
        assert test_client.get("/jobs/%s/source" % r.json()["job_id"]).status_code in (200, 404)

    def test_archive_without_source_files_rejected(self, test_client, monkeypatch):
        monkeypatch.setattr(settings, "ai_api_key", "")
        r = test_client.post("/jobs/upload", data={"execution_mode": "deterministic"},
                             files={"file": ("a.zip", _zip({"logo.png": b"\x89PNG"}))})
        assert r.status_code == 422 and r.json()["detail"]["code"] == "NO_SUPPORTED_FILES"


def test_report_for_running_job_is_409_and_unknown_is_404(test_client):
    job = _post(test_client, source_type="sample", sample_id="inventory-orders", execution_mode="deterministic").json()["job_id"]
    assert test_client.get("/jobs/%s/report" % job).status_code == 409
    assert test_client.get("/jobs/%s/export" % job).status_code == 409
    assert test_client.get("/jobs/nope/report").status_code == 404


def test_modern_file_endpoint_blocks_traversal(test_client, tmp_path, monkeypatch):
    job = _post(test_client, source_type="sample", sample_id="inventory-orders", execution_mode="deterministic").json()["job_id"]
    gen = tmp_path / "jobs" / job / "generated"
    gen.mkdir(parents=True)
    (gen / "ok.py").write_text("x = 1\n")
    (tmp_path / "jobs" / job / "secret.txt").write_text("nope")
    assert test_client.get("/jobs/%s/modern/generated/ok.py" % job).json()["content"] == "x = 1\n"
    assert test_client.get("/jobs/%s/modern/generated/../secret.txt" % job).status_code == 404
    assert test_client.get("/jobs/%s/modern/generated/%%2e%%2e/secret.txt" % job).status_code == 404
    assert test_client.get("/jobs/%s/modern/nonsense/ok.py" % job).status_code == 404


async def test_sse_resumes_after_last_event_id(tmp_jobs_dir):
    from lazarus.api.jobs import _event_generator
    from lazarus.models.common import EventType, PipelineStage
    from lazarus.pipeline.executor import get_emitter
    from lazarus.store.database import get_session
    from lazarus.store.job_store import JobStore

    with get_session() as s:
        JobStore(s).create_job("sse-1", "sample", "inventory-orders", "DETERMINISTIC")
        JobStore(s).update_job_stage("sse-1", "FAILED")
    em = get_emitter("sse-1")
    for i in range(3):
        em.emit(PipelineStage.AUTOPSY, EventType.PROGRESS, "step %d" % i)
    frames = [f async for f in _event_generator("sse-1", after=1)]
    ids = [f.split("\n")[0] for f in frames]
    assert ids == ["id: 2", "id: 3"]
    assert [json.loads(f.split("data: ")[1])["message"] for f in frames] == ["step 1", "step 2"]


@pytest.mark.parametrize("path", ["dna", "specs", "traceability", "synthesis", "generated", "verification",
                                  "counterexamples", "repairs"])
def test_skipped_stage_endpoints_return_404_with_reason_not_a_payload(test_client, path):
    from lazarus.store.database import get_session
    from lazarus.store.job_store import JobStore

    reason = "Not performed: deterministic mode makes no AI calls"
    with get_session() as s:
        store = JobStore(s)
        store.create_job("skip-1", "sample", "inventory-orders", "DETERMINISTIC")
        for stage in ("EXTRACTING_DNA", "RECONSTRUCTING_SPECS", "SYNTHESIZING", "VERIFYING"):
            store.save_stage_result("skip-1", stage, "skipped", json.dumps({"reason": reason}))
    r = test_client.get("/jobs/skip-1/%s" % path)
    assert r.status_code == 404, r.text
    assert r.json()["detail"]["code"] == "STAGE_NOT_PERFORMED" and reason in r.json()["detail"]["message"]


def test_unknown_api_path_is_json_404_even_with_frontend_built(test_client):
    r = test_client.get("/jobs/whatever/not-a-route")
    assert r.status_code == 404 and "<html" not in r.text.lower()


def test_counterexamples_keep_int_and_float_apart(test_client):
    """0 and 0.0 are the same after JSON parsing in a browser; the typed repr must keep them apart."""
    from lazarus.store.database import get_session
    from lazarus.store.job_store import JobStore

    step = lambda v: {"return_value": v, "exception_type": None, "exception_message": None, "timed_out": False}
    engine = {"divergences": [{"target_op": "calculate_discount", "legacy_step": step([0, 0]),
                               "modern_step": step([0, 0.0]), "legacy_result": {"steps": [step([0, 0])]}}]}
    with get_session() as s:
        store = JobStore(s)
        store.create_job("cex-1", "sample", "inventory-orders", "DETERMINISTIC")
        store.save_stage_result("cex-1", "ENGINE", "completed", json.dumps(engine))
    d = test_client.get("/jobs/cex-1/counterexamples").json()[0]
    assert d["legacy_step"]["return_value_repr"] == "[0, 0]"
    assert d["modern_step"]["return_value_repr"] == "[0, 0.0]"
    assert d["legacy_result"]["steps"][0]["return_value_repr"] == "[0, 0]"
