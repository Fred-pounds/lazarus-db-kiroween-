"""Quota handling, throttling and safe job errors. Messages are copied from real Gemini 429s."""
from __future__ import annotations

import asyncio
import time
from unittest.mock import MagicMock

import pytest

from lazarus.ai.base import AIProviderError, AIQuotaError, GeminiProvider, parse_quota_error

PER_MINUTE = ("429 You exceeded your current quota ... limit: 5, model: gemini-4-hydrogen, description: Generate "
              "content requests per minute limit exceeded on Free Tier. Please retry in 42.369618139s. [links {")
PER_DAY = ("429 You exceeded your current quota ... quota_id: \"GenerateRequestsPerDayPerProjectPerModel-FreeTier\" "
           "... limit: 20, model: gemini-4-hydrogen ... Please retry in 19h35m42.21364566s. [links {")


def test_daily_quota_is_flagged_daily_with_hours_and_advice():
    e = parse_quota_error(PER_DAY, "gemini-4-hydrogen")
    assert e.daily and e.retry_after_s == pytest.approx(19 * 3600 + 35 * 60 + 42.2, abs=1)
    assert "Daily quota exceeded for model gemini-4-hydrogen (limit 20)" in str(e)
    assert "19.6 h" in str(e) and "LAZARUS_AI_MODEL" in str(e)


def test_per_minute_quota_is_not_daily_and_has_short_wait():
    e = parse_quota_error(PER_MINUTE, "gemini-4-hydrogen")
    assert not e.daily and e.retry_after_s == pytest.approx(42.37, abs=0.1)
    assert "Per-minute quota exceeded" in str(e) and "42 s" in str(e)


def _provider(side_effects, **kw) -> GeminiProvider:
    p = GeminiProvider(api_key="k", model="m", **kw)
    client = MagicMock()
    client.generate_content.side_effect = side_effects
    p._client = client
    p._calls = client.generate_content
    return p


def _ok(text="hi"):
    r = MagicMock()
    r.text = text
    return r


def test_daily_quota_fails_fast_without_retrying_or_waiting():
    p = _provider([Exception(PER_DAY)] * 3)
    t = time.monotonic()
    with pytest.raises(AIQuotaError) as info:
        asyncio.run(p.complete_text("x", max_retries=3, timeout_s=5))
    assert info.value.daily and p._calls.call_count == 1 and time.monotonic() - t < 2


def test_per_minute_quota_waits_then_succeeds(monkeypatch):
    sleeps = []

    async def fake_sleep(s):
        sleeps.append(s)
    monkeypatch.setattr("lazarus.ai.base.asyncio.sleep", fake_sleep)
    p = _provider([Exception(PER_MINUTE), _ok("done")])
    assert asyncio.run(p.complete_text("x", max_retries=3, timeout_s=5)) == "done"
    assert p._calls.call_count == 2 and sleeps and 43 <= sleeps[0] <= 45


def test_sdk_is_told_not_to_retry_internally():
    p = _provider([_ok()])
    asyncio.run(p.complete_text("x", timeout_s=7))
    assert p._calls.call_args.kwargs["request_options"] == {"retry": None, "timeout": 7}


def test_throttle_spaces_calls_by_rpm():
    p = _provider([_ok(), _ok(), _ok()], max_rpm=600)   # 0.1 s apart
    t = time.monotonic()

    async def go():
        for _ in range(3):
            await p.complete_text("x", timeout_s=5)
    asyncio.run(go())
    assert time.monotonic() - t >= 0.19


def test_dna_extractor_fails_fast_on_daily_quota_with_provider_message():
    from lazarus.pipeline.dna import DNAExtractionError, DNAExtractor
    from tests.test_ai_provider import _make_bundle, _make_minimal_autopsy

    calls = {"n": 0}

    class Provider:
        model_name = "gemini-4-hydrogen"

        async def complete_json(self, prompt, **kw):
            calls["n"] += 1
            raise parse_quota_error(PER_DAY, "gemini-4-hydrogen")

    with pytest.raises(DNAExtractionError) as info:
        asyncio.run(DNAExtractor(Provider()).extract(_make_bundle(), _make_minimal_autopsy(), "j"))
    assert calls["n"] == 1 and "Daily quota exceeded" in str(info.value)


def test_job_failure_exposes_code_and_message_but_no_traceback_or_paths(tmp_jobs_dir, monkeypatch):
    from lazarus.models.common import PipelineStage
    from lazarus.pipeline.executor import PipelineExecutor, SessionJobStore
    import json

    store = SessionJobStore()
    store.create_job(job_id="q1", source_type="sample", sample_id="inventory-orders", execution_mode="LIVE")

    class Down:
        model_name = "gemini-4-hydrogen"

        async def complete_json(self, prompt, **kw):
            raise parse_quota_error(PER_DAY, "gemini-4-hydrogen")

    monkeypatch.setattr(PipelineExecutor, "_build_provider", lambda self: Down())
    asyncio.run(PipelineExecutor(store).run_job("q1"))
    job = store.get_job("q1")
    err = json.loads(job.error_json)
    assert job.stage == PipelineStage.FAILED.value
    assert err["code"] == "AI_QUOTA_EXCEEDED" and "Daily quota exceeded" in err["message"]
    assert err["detail"] is None
    assert "Traceback" not in job.error_json and "/home/" not in job.error_json


def test_unexpected_errors_are_generic_to_the_client(tmp_jobs_dir, monkeypatch):
    from lazarus.pipeline.executor import PipelineExecutor, SessionJobStore
    import json

    store = SessionJobStore()
    store.create_job(job_id="q2", source_type="sample", sample_id="inventory-orders", execution_mode="LIVE")
    monkeypatch.setattr(PipelineExecutor, "_build_provider",
                        lambda self: (_ for _ in ()).throw(RuntimeError("secret path /home/x/y")))
    asyncio.run(PipelineExecutor(store).run_job("q2"))
    err = json.loads(store.get_job("q2").error_json)
    assert err["code"] == "UNEXPECTED_ERROR" and "secret path" not in json.dumps(err)


# --- JSON handling for real model output ------------------------------------------------------
def test_json_mode_is_requested_and_raw_newlines_in_strings_are_accepted():
    patch = '{"file": "a.py", "search": "x = 1\nreturn x", "replace": "x = 2\nreturn x", "rationale": "r"}'
    p = _provider([_ok(patch)])
    out = asyncio.run(p.complete_json("x", timeout_s=5))
    assert out["search"] == "x = 1\nreturn x"          # strict json.loads would raise "Invalid control character"
    assert p._calls.call_args.kwargs["generation_config"] == {"response_mime_type": "application/json"}


def test_plain_text_calls_do_not_force_json_mode():
    p = _provider([_ok("# markdown")])
    asyncio.run(p.complete_text("x", timeout_s=5))
    assert "generation_config" not in p._calls.call_args.kwargs


def test_fenced_json_is_still_unwrapped():
    p = _provider([_ok('```json\n{"a": 1}\n```')])
    assert asyncio.run(p.complete_json("x", timeout_s=5)) == {"a": 1}


def test_patch_without_rationale_is_valid_and_empty_search_is_not():
    from pydantic import ValidationError
    from lazarus.engine.proposers import Patch
    assert Patch(file="a.py", search="x", replace="y").rationale
    with pytest.raises(ValidationError):
        Patch(file="a.py", search="", replace="y")
