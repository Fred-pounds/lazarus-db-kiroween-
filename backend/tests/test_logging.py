"""Structured logging (LDB-103): valid JSON per line, stage fields, redaction, no user content."""
from __future__ import annotations

import asyncio
import io
import json
import logging

import pytest

from lazarus.config import settings
from lazarus.logging_config import JsonFormatter, configure_logging

CANARY = "AIzaSyCANARY0123456789abcdefghijklmnopqr"


@pytest.fixture
def log_lines():
    stream = io.StringIO()
    handler = logging.StreamHandler(stream)
    handler.setFormatter(JsonFormatter())
    root = logging.getLogger()
    old_level = root.level
    root.addHandler(handler)
    root.setLevel(logging.DEBUG)
    yield lambda: [l for l in stream.getvalue().splitlines() if l.strip()]
    root.removeHandler(handler)
    root.setLevel(old_level)


def _record(msg, **extra):
    r = logging.LogRecord("t", logging.INFO, __file__, 1, msg, (), None)
    r.__dict__.update(extra)
    return r


def test_each_entry_is_one_json_line_even_for_multiline_messages():
    line = JsonFormatter().format(_record("first\nsecond\r\nthird"))
    assert "\n" not in line and json.loads(line)["message"] == "first\nsecond\r\nthird"


def test_required_fields_and_extras_are_present():
    entry = json.loads(JsonFormatter().format(_record("x", job_id="j1", stage="AUTOPSY", event_type="STAGE_COMPLETE", duration_ms=12.5)))
    assert {"ts", "level", "logger", "message", "job_id", "stage", "event_type", "duration_ms"} <= set(entry)
    assert entry["level"] == "INFO" and entry["duration_ms"] == 12.5


def test_secrets_paths_and_long_values_are_removed(monkeypatch):
    monkeypatch.setattr(settings, "ai_api_key", CANARY)
    entry = json.loads(JsonFormatter().format(_record(
        "failed with key=%s reading /home/ricky/secret/app.py" % CANARY, note="x" * 500,
        nested={"auth": "Bearer abcdefghijklmnop1234", "n": 3})))
    blob = json.dumps(entry)
    assert CANARY not in blob and "/home/ricky" not in blob and "Bearer abcdefghijklmnop1234" not in blob
    assert entry["note"] == "[REDACTED: 500 chars]" and entry["nested"]["n"] == 3
    assert all(len(v) <= 200 for v in entry.values() if isinstance(v, str))


def test_exceptions_log_type_and_redacted_message_but_no_frames(monkeypatch):
    monkeypatch.setattr(settings, "ai_api_key", CANARY)
    try:
        raise RuntimeError("boom key=%s in /home/ricky/x.py" % CANARY)
    except RuntimeError:
        import sys
        record = logging.LogRecord("t", logging.ERROR, __file__, 1, "job failed", (), sys.exc_info())
    line = JsonFormatter().format(record)
    entry = json.loads(line)
    assert entry["error_type"] == "RuntimeError" and CANARY not in line and "/home/ricky" not in line
    assert "Traceback" not in line and "File \"" not in line


def test_structlog_startup_events_go_through_the_same_json_and_redaction(capfd):
    configure_logging()
    import structlog
    structlog.get_logger("lazarus.test").info("lazarus.startup", static_dir="/home/ricky/proj/backend/static", ok=True)
    err = capfd.readouterr().err
    entry = json.loads([l for l in err.splitlines() if "lazarus.startup" in l][-1])
    assert entry["static_dir"] == "<path>" and entry["ok"] is True


def _run_job(client, source, mode="deterministic"):
    from lazarus.pipeline.executor import PipelineExecutor, SessionJobStore
    job_id = client.post("/jobs", json={"source_type": "paste", "source_text": source, "execution_mode": mode}).json()["job_id"]
    asyncio.run(PipelineExecutor(SessionJobStore()).run_job(job_id))
    return job_id


def test_stage_transitions_are_logged_with_job_stage_event_and_duration(test_client, log_lines, monkeypatch):
    monkeypatch.setattr(settings, "ai_api_key", CANARY)
    marker = "UNIQUE_USER_SOURCE_MARKER"
    source = "# %s\n" % marker + "x = 1\n" * 400                 # > 200 chars of user content
    job_id = _run_job(test_client, source)
    entries = [json.loads(l) for l in log_lines()]                # every line must parse
    mine = [e for e in entries if e.get("job_id") == job_id]
    by = {(e["stage"], e["event_type"]): e for e in mine}
    assert ("AUTOPSY", "STAGE_START") in by and ("AUTOPSY", "STAGE_COMPLETE") in by
    assert by[("AUTOPSY", "STAGE_COMPLETE")]["duration_ms"] >= 0
    assert "duration_ms" not in by[("AUTOPSY", "STAGE_START")]
    assert any(e["stage"] == "PARTIALLY_VERIFIED" and e["event_type"] == "STAGE_COMPLETE" for e in mine)
    everything = "\n".join(log_lines())
    assert CANARY not in everything and marker not in everything and "/home/" not in everything
    assert all(len(v) <= 200 for e in entries for v in e.values() if isinstance(v, str))


def test_failed_stage_logs_error_level_with_error_code_and_no_secret(tmp_jobs_dir, log_lines, monkeypatch):
    from lazarus.pipeline.executor import PipelineExecutor, SessionJobStore
    monkeypatch.setattr(settings, "ai_api_key", CANARY)

    class Down:
        model_name = "m"

        async def complete_json(self, prompt, **kw):
            raise RuntimeError("401 key=%s" % CANARY)

    monkeypatch.setattr(PipelineExecutor, "_build_provider", lambda self: Down())
    store = SessionJobStore()
    store.create_job(job_id="lg-1", source_type="sample", sample_id="inventory-orders", execution_mode="LIVE")
    asyncio.run(PipelineExecutor(store).run_job("lg-1"))
    entries = [json.loads(l) for l in log_lines()]
    failed = [e for e in entries if e.get("job_id") == "lg-1" and e.get("event_type") == "STAGE_FAILED"]
    assert failed and failed[0]["level"] == "ERROR" and failed[0]["error_code"] == "AI_PROVIDER_ERROR"
    assert CANARY not in "\n".join(log_lines())
