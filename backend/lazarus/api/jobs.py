"""Job management endpoints and SSE event stream."""

import json
import uuid
from datetime import datetime
from typing import AsyncGenerator

import asyncio
from datetime import timezone

import anyio
from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import StreamingResponse

from lazarus.models.api import (
    JobCreatedResponse,
    JobRequest,
    JobResponse,
    PipelineEvent,
    ProgressDetail,
    SampleInfo,
)
from lazarus.models.common import ErrorResponse, EventType, PipelineStage
from lazarus.store.database import get_session
from lazarus.store.job_store import JobStore

router = APIRouter(tags=["jobs"])

# ---------------------------------------------------------------------------
# Bundled samples
# ---------------------------------------------------------------------------

SAMPLES: list[SampleInfo] = [
    SampleInfo(
        sample_id="inventory-orders",
        name="Inventory & Orders",
        description=(
            "A Python 2 inventory management system with SQL injection vulnerabilities, "
            "unsafe direct database access, and missing input validation."
        ),
        language="Python 2 + SQLite",
        features=[
            "SQL injection via string interpolation",
            "Missing input validation",
            "Python 2 integer division semantics",
            "Implicit type coercion",
        ],
        is_controlled_demonstration=False,
    ),
    SampleInfo(
        sample_id="inventory-orders-defective",
        name="Inventory & Orders - Controlled Demonstration (Seeded Defect)",
        description=(
            "The same legacy inventory-orders source, verified against a hand-written Python 3 port "
            "with a deliberately seeded integer-division defect. Demonstrates detection, "
            "minimization and bounded repair. The defect is seeded, not discovered."
        ),
        language="Python 2 + SQLite",
        features=[
            "Seeded Python 2 -> 3 division defect",
            "Counterexample minimization",
            "Bounded repair with regression gate",
        ],
        is_controlled_demonstration=True,
    ),
    SampleInfo(
        sample_id="legacy-auth",
        name="Legacy Authentication",
        description=(
            "A legacy authentication handler using MD5 password hashing, "
            "insecure session tokens, and hardcoded administrative credentials."
        ),
        language="Python 2 + SQLite",
        features=[
            "MD5 password hashing",
            "Hardcoded credentials",
            "Insecure session token generation",
            "No account lockout",
        ],
        is_controlled_demonstration=False,
    ),
    SampleInfo(
        sample_id="order-reporting",
        name="Order Reporting",
        description=(
            "A legacy SQL reporting system with Python 2 integer division bugs, "
            "unparameterized queries, and missing NULL handling."
        ),
        language="Python 2 + SQLite",
        features=[
            "Python 2 integer division in financial calculations",
            "Unparameterized SQL queries",
            "Missing NULL handling",
            "Incorrect rounding behavior",
        ],
        is_controlled_demonstration=False,
    ),
]

_SAMPLE_IDS = {s.sample_id for s in SAMPLES}


# ---------------------------------------------------------------------------
# Routes
# ---------------------------------------------------------------------------


def _raise_if_not_performed(result) -> None:
    """A skipped or failed stage is a clear 404 carrying the recorded reason, never a payload."""
    if result is not None and result.status != "completed" and result.artifact_json:
        try:
            reason = json.loads(result.artifact_json).get("reason")
        except (ValueError, AttributeError):
            reason = None
        if reason:
            raise _error(404, "STAGE_NOT_PERFORMED", reason)


def _error(status: int, code: str, message: str) -> HTTPException:
    return HTTPException(status_code=status, detail=ErrorResponse(code=code, message=message).model_dump())


def resolve_mode(source_type: str, sample_id: str | None, requested: str | None) -> str:
    """Validate the requested execution mode against configuration and policy."""
    from lazarus.config import settings
    from lazarus.engine.targets import get_target
    from lazarus.pipeline.replay import load_meta

    restricted = settings.demo_mode == "restricted"
    ai = bool(settings.ai_api_key)
    mode = (requested or "").strip().lower() or ("replay" if restricted and source_type == "sample"
                                                 else "live" if ai else "deterministic")
    if mode not in ("live", "deterministic", "replay"):
        raise _error(422, "INVALID_MODE", "execution_mode must be live, deterministic or replay")
    if restricted:
        if source_type == "upload":
            raise _error(403, "RESTRICTED", "Uploads are disabled in the restricted public demo.")
        if source_type == "sample" and mode != "replay":
            raise _error(403, "RESTRICTED", "The restricted public demo only replays recorded runs of the samples.")
        if source_type == "paste" and mode == "live":
            raise _error(403, "RESTRICTED", "The restricted public demo does not send pasted code to an AI provider.")
    if mode == "live" and not ai:
        raise _error(422, "AI_NOT_CONFIGURED",
                     "Live mode needs an AI provider (set LAZARUS_AI_API_KEY). Use deterministic or replay mode.")
    if mode == "replay":
        if source_type != "sample" or load_meta(sample_id or "") is None:
            raise _error(409, "NO_RECORDING", "No recorded run exists for %r." % (sample_id or source_type))
    if mode == "deterministic" and source_type == "sample" and get_target(sample_id or "") is None:
        pass  # deterministic still performs static analysis; verification reports not-performed
    return mode.upper()


def _start(job_id: str) -> None:
    import os

    if os.environ.get("LAZARUS_PIPELINE_AUTOSTART", "1") == "1":
        from lazarus.pipeline.executor import start_job
        start_job(job_id)


@router.post("/jobs", response_model=JobCreatedResponse)
async def create_job(request: JobRequest) -> JobCreatedResponse:
    """Create a resurrection job and start it."""
    if request.source_type == "upload":
        raise _error(422, "USE_UPLOAD_ENDPOINT", "Upload archives with POST /jobs/upload.")
    if request.source_type == "sample":
        if not request.sample_id:
            raise HTTPException(status_code=422, detail="sample_id is required when source_type is 'sample'")
        if request.sample_id not in _SAMPLE_IDS:
            raise HTTPException(status_code=404, detail=f"Unknown sample_id '{request.sample_id}'. "
                                                        f"Valid options: {sorted(_SAMPLE_IDS)}")
    if request.source_type == "paste" and not request.source_text:
        raise HTTPException(status_code=422, detail="source_text is required when source_type is 'paste'")
    if request.source_type == "paste" and len(request.source_text.encode()) > 1024 * 1024:
        raise _error(413, "TOO_LARGE", "Pasted source is limited to 1 MB.")
    mode = resolve_mode(request.source_type, request.sample_id, request.execution_mode)
    job_id = str(uuid.uuid4())
    with get_session() as session:
        store = JobStore(session)
        store.create_job(job_id=job_id, source_type=request.source_type, sample_id=request.sample_id,
                         execution_mode=mode)
        if request.source_type == "paste":
            from lazarus.pipeline.ingestion import SourceBundleBuilder
            name = "pasted_source.sql" if request.source_text.lstrip()[:6].lower() in ("create", "select", "insert") \
                else "pasted_source.py"
            bundle = SourceBundleBuilder().from_text(request.source_text, job_id, filename=name)
            store.save_stage_result(job_id, "SOURCE", "completed", bundle.model_dump_json())
    _start(job_id)
    return JobCreatedResponse(job_id=job_id, status=PipelineStage.QUEUED.value)


@router.get("/jobs", response_model=list[JobResponse])
def list_jobs() -> list[JobResponse]:
    """Return the most recent 20 jobs."""
    with get_session() as session:
        store = JobStore(session)
        records = store.list_jobs(limit=20)
    return [_record_to_response(r) for r in records]


@router.get("/jobs/{job_id}", response_model=JobResponse)
def get_job(job_id: str) -> JobResponse:
    """Return a single job by ID, including per-stage status."""
    with get_session() as session:
        store = JobStore(session)
        record = store.get_job(job_id)
        results = store.list_stage_results(job_id) if record else []

    if record is None:
        raise HTTPException(
            status_code=404,
            detail=ErrorResponse(
                code="JOB_NOT_FOUND",
                message=f"Job '{job_id}' not found",
                detail=None,
            ).model_dump(),
        )
    return _record_to_response(record, results)


@router.get("/jobs/{job_id}/autopsy")
def get_autopsy(job_id: str):
    """Return the AutopsyReport for a completed Stage 1."""
    from lazarus.models.autopsy import AutopsyReport

    with get_session() as session:
        store = JobStore(session)
        record = store.get_job(job_id)
        if record is None:
            raise HTTPException(
                status_code=404,
                detail=ErrorResponse(
                    code="JOB_NOT_FOUND",
                    message=f"Job '{job_id}' not found",
                ).model_dump(),
            )
        result = store.get_stage_result(job_id, "AUTOPSY")

    if result is None or not result.artifact_json or result.status != "completed":
        _raise_if_not_performed(result)
        raise HTTPException(
            status_code=404,
            detail=ErrorResponse(
                code="STAGE_NOT_COMPLETE",
                message=f"Autopsy not yet complete for job '{job_id}'",
            ).model_dump(),
        )

    return json.loads(result.artifact_json)


@router.get("/jobs/{job_id}/dna")
def get_dna(job_id: str):
    """Return the SoftwareDNA for a completed Stage 2."""
    from lazarus.models.dna import SoftwareDNA

    with get_session() as session:
        store = JobStore(session)
        record = store.get_job(job_id)
        if record is None:
            raise HTTPException(
                status_code=404,
                detail=ErrorResponse(
                    code="JOB_NOT_FOUND",
                    message=f"Job '{job_id}' not found",
                ).model_dump(),
            )
        result = store.get_stage_result(job_id, "EXTRACTING_DNA")

    if result is None or not result.artifact_json or result.status != "completed":
        _raise_if_not_performed(result)
        raise HTTPException(
            status_code=404,
            detail=ErrorResponse(
                code="STAGE_NOT_COMPLETE",
                message=f"DNA extraction not yet complete for job '{job_id}'",
            ).model_dump(),
        )

    return json.loads(result.artifact_json)


@router.get("/jobs/{job_id}/source")
def list_source_files(job_id: str):
    """Return metadata for each source file (path, language, size) — no content."""
    from lazarus.models.source import SourceBundle

    with get_session() as session:
        store = JobStore(session)
        record = store.get_job(job_id)
        if record is None:
            raise HTTPException(
                status_code=404,
                detail=ErrorResponse(
                    code="JOB_NOT_FOUND",
                    message=f"Job '{job_id}' not found",
                ).model_dump(),
            )
        result = store.get_stage_result(job_id, "SOURCE")

    if result is None or not result.artifact_json or result.status != "completed":
        _raise_if_not_performed(result)
        raise HTTPException(
            status_code=404,
            detail=ErrorResponse(
                code="STAGE_NOT_COMPLETE",
                message=f"Source files not available for job '{job_id}'",
            ).model_dump(),
        )

    bundle = SourceBundle.model_validate_json(result.artifact_json)
    return {
        "job_id": job_id,
        "file_count": bundle.file_count,
        "files": [
            {
                "path": sf.path,
                "language": sf.language.value if sf.language else None,
                "size_bytes": sf.size_bytes,
            }
            for sf in bundle.files
        ],
    }


@router.get("/jobs/{job_id}/source/{file_path:path}")
def get_source_file(job_id: str, file_path: str):
    """Return the content of a single source file for Monaco editor display."""
    from lazarus.models.source import SourceBundle

    with get_session() as session:
        store = JobStore(session)
        record = store.get_job(job_id)
        if record is None:
            raise HTTPException(
                status_code=404,
                detail=ErrorResponse(
                    code="JOB_NOT_FOUND",
                    message=f"Job '{job_id}' not found",
                ).model_dump(),
            )
        result = store.get_stage_result(job_id, "SOURCE")

    if result is None or not result.artifact_json or result.status != "completed":
        _raise_if_not_performed(result)
        raise HTTPException(
            status_code=404,
            detail=ErrorResponse(
                code="STAGE_NOT_COMPLETE",
                message=f"Source files not available for job '{job_id}'",
            ).model_dump(),
        )

    bundle = SourceBundle.model_validate_json(result.artifact_json)
    matched = next((sf for sf in bundle.files if sf.path == file_path), None)

    if matched is None:
        raise HTTPException(
            status_code=404,
            detail=ErrorResponse(
                code="FILE_NOT_FOUND",
                message=f"File '{file_path}' not found in job '{job_id}'",
            ).model_dump(),
        )

    return {
        "job_id": job_id,
        "path": matched.path,
        "language": matched.language.value if matched.language else None,
        "size_bytes": matched.size_bytes,
        "content": matched.content,
    }


@router.get("/jobs/{job_id}/specs")
def get_specs(job_id: str):
    """Return the SpecArtifacts for a completed Stage 3."""
    from lazarus.models.specs import SpecArtifacts

    with get_session() as session:
        store = JobStore(session)
        record = store.get_job(job_id)
        if record is None:
            raise HTTPException(
                status_code=404,
                detail=ErrorResponse(
                    code="JOB_NOT_FOUND",
                    message=f"Job '{job_id}' not found",
                ).model_dump(),
            )
        result = store.get_stage_result(job_id, "RECONSTRUCTING_SPECS")

    if result is None or not result.artifact_json or result.status != "completed":
        _raise_if_not_performed(result)
        raise HTTPException(
            status_code=404,
            detail=ErrorResponse(
                code="STAGE_NOT_COMPLETE",
                message=f"Specification reconstruction not yet complete for job '{job_id}'",
            ).model_dump(),
        )

    return json.loads(result.artifact_json)


@router.get("/jobs/{job_id}/traceability")
def get_traceability(job_id: str):
    """Return the TraceabilityMap for a completed Stage 3."""
    from lazarus.models.specs import SpecArtifacts

    with get_session() as session:
        store = JobStore(session)
        record = store.get_job(job_id)
        if record is None:
            raise HTTPException(
                status_code=404,
                detail=ErrorResponse(
                    code="JOB_NOT_FOUND",
                    message=f"Job '{job_id}' not found",
                ).model_dump(),
            )
        result = store.get_stage_result(job_id, "RECONSTRUCTING_SPECS")

    if result is None or not result.artifact_json or result.status != "completed":
        _raise_if_not_performed(result)
        raise HTTPException(
            status_code=404,
            detail=ErrorResponse(
                code="STAGE_NOT_COMPLETE",
                message=f"Specification reconstruction not yet complete for job '{job_id}'",
            ).model_dump(),
        )

    with get_session() as session:
        annotated = JobStore(session).get_stage_result(job_id, "TRACEABILITY")
    if annotated is not None and annotated.artifact_json:
        return json.loads(annotated.artifact_json)   # includes verification evidence
    specs = SpecArtifacts.model_validate_json(result.artifact_json)
    return specs.traceability_map.model_dump()


@router.get("/jobs/{job_id}/synthesis")
def get_synthesis(job_id: str):
    """Return SynthesisResult metadata (file list and changes, not file contents)."""
    from lazarus.models.synthesis import SynthesisResult

    with get_session() as session:
        store = JobStore(session)
        record = store.get_job(job_id)
        if record is None:
            raise HTTPException(
                status_code=404,
                detail=ErrorResponse(
                    code="JOB_NOT_FOUND",
                    message=f"Job '{job_id}' not found",
                ).model_dump(),
            )
        result = store.get_stage_result(job_id, "SYNTHESIZING")

    if result is None or not result.artifact_json or result.status != "completed":
        _raise_if_not_performed(result)
        raise HTTPException(
            status_code=404,
            detail=ErrorResponse(
                code="STAGE_NOT_COMPLETE",
                message=f"Application synthesis not yet complete for job '{job_id}'",
            ).model_dump(),
        )

    synthesis = SynthesisResult.model_validate_json(result.artifact_json)
    # Return metadata only — omit file contents (they can be large)
    return {
        "job_id": synthesis.job_id,
        "completed_at": synthesis.completed_at.isoformat(),
        "generation_model": synthesis.generation_model,
        "docker_compose_valid": synthesis.docker_compose_valid,
        "baseline_hash": synthesis.baseline_hash,
        "file_count": len(synthesis.files),
        "synthesis_changes": [c.model_dump() for c in synthesis.synthesis_changes],
        "file_paths": [f.path for f in synthesis.files],
    }


@router.get("/jobs/{job_id}/generated")
def list_generated_files(job_id: str):
    """Return the list of generated file paths for a completed synthesis."""
    from lazarus.models.synthesis import SynthesisResult

    with get_session() as session:
        store = JobStore(session)
        record = store.get_job(job_id)
        if record is None:
            raise HTTPException(
                status_code=404,
                detail=ErrorResponse(
                    code="JOB_NOT_FOUND",
                    message=f"Job '{job_id}' not found",
                ).model_dump(),
            )
        result = store.get_stage_result(job_id, "SYNTHESIZING")

    if result is None or not result.artifact_json or result.status != "completed":
        _raise_if_not_performed(result)
        raise HTTPException(
            status_code=404,
            detail=ErrorResponse(
                code="STAGE_NOT_COMPLETE",
                message=f"Application synthesis not yet complete for job '{job_id}'",
            ).model_dump(),
        )

    synthesis = SynthesisResult.model_validate_json(result.artifact_json)
    return {
        "job_id": job_id,
        "files": [
            {"path": f.path, "file_type": f.file_type, "rule_ids": f.rule_ids}
            for f in synthesis.files
        ],
    }


def _stage_artifact(job_id: str, stage: str, label: str) -> dict:
    with get_session() as session:
        store = JobStore(session)
        if store.get_job(job_id) is None:
            raise HTTPException(status_code=404, detail=ErrorResponse(
                code="JOB_NOT_FOUND", message=f"Job '{job_id}' not found").model_dump())
        result = store.get_stage_result(job_id, stage)
        if result is None and stage == "ENGINE":
            result = store.get_stage_result(job_id, "VERIFYING")   # carries the not-performed reason
    if result is None or not result.artifact_json or result.status != "completed":
        _raise_if_not_performed(result)
        raise HTTPException(status_code=404, detail=ErrorResponse(
            code="STAGE_NOT_COMPLETE", message=f"{label} not available for job '{job_id}'").model_dump())
    return json.loads(result.artifact_json)


@router.get("/jobs/{job_id}/verification")
def get_verification(job_id: str):
    """Initial and final (post-repair) verification reports, invariants and scope.

    final_state is the JOB's state. engine_state is the verification engine's own verdict,
    which can be stronger than the job's when earlier stages were not performed."""
    engine = _stage_artifact(job_id, "ENGINE", "Verification")
    with get_session() as session:
        job = JobStore(session).get_job(job_id)
    out = {k: engine[k] for k in ("target_id", "label", "is_controlled_demonstration", "state_reasons",
                                  "initial_report", "final_report", "invariants", "artifact_hashes")}
    out["engine_state"] = engine["final_state"]
    out["final_state"] = job.stage if job else engine["final_state"]
    return out


@router.get("/jobs/{job_id}/counterexamples")
def get_counterexamples(job_id: str):
    """Minimized counterexamples preserved as regression cases."""
    from lazarus.pipeline.report import scrub_paths

    engine = _stage_artifact(job_id, "ENGINE", "Verification")
    divergences = json.loads(scrub_paths(json.dumps(engine["divergences"]), job_id))
    for d in divergences:
        steps = [d.get("legacy_step"), d.get("modern_step")] + list((d.get("legacy_result") or {}).get("steps") or [])
        for step in steps:
            if isinstance(step, dict) and "return_value" in step:
                step["return_value_repr"] = _typed_repr(step["return_value"])
    return divergences


def _typed_repr(value) -> str:
    """Python repr of a recorded value. JSON parsing in the browser turns 0.0 into 0, which hides exactly
    the int-vs-float divergences the verifier reports; the repr keeps the type visible."""
    return repr(value)


@router.get("/jobs/{job_id}/repairs")
def get_repairs(job_id: str):
    """Repair history: every attempt, accepted or rejected, with its diff."""
    engine = _stage_artifact(job_id, "ENGINE", "Verification")
    if engine.get("repair") is None:
        return {"performed": False, "reason": "no unexpected divergences required repair"}
    return {"performed": True, "proposer": engine["proposer"], **engine["repair"]}


@router.get("/samples", response_model=list[SampleInfo])
def list_samples() -> list[SampleInfo]:
    """Return metadata for all bundled sample applications."""
    return SAMPLES


TERMINAL_STAGES = {PipelineStage.VERIFIED.value, PipelineStage.PARTIALLY_VERIFIED.value, PipelineStage.FAILED.value}
HEARTBEAT_S = 15


@router.get("/jobs/{job_id}/events")
async def job_events(job_id: str, request: Request) -> StreamingResponse:
    """SSE stream: persisted events first (honouring Last-Event-ID), then live events."""
    with get_session() as session:
        if JobStore(session).get_job(job_id) is None:
            raise _error(404, "JOB_NOT_FOUND", f"Job '{job_id}' not found")
    try:
        after = int(request.headers.get("last-event-id", "0"))
    except ValueError:
        after = 0
    return StreamingResponse(_event_generator(job_id, after), media_type="text/event-stream",
                             headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"})


def _record_to_response(record, results: list | None = None) -> JobResponse:
    """Convert a JobRecord (plus its stage results, if given) to a JobResponse."""
    from lazarus.pipeline.report import stage_rows

    meta: dict = {}
    by_stage = {r.stage: r for r in (results or [])}
    if "JOB_META" in by_stage and by_stage["JOB_META"].artifact_json:
        meta = json.loads(by_stage["JOB_META"].artifact_json)
    return JobResponse(
        job_id=record.job_id, stage=record.stage, execution_mode=record.execution_mode,
        source_type=record.source_type, sample_id=record.sample_id, created_at=record.created_at,
        updated_at=record.updated_at, error=json.loads(record.error_json) if record.error_json else None,
        stages=stage_rows(by_stage), replay_of=meta.get("replay_of"),
        is_controlled_demonstration=meta.get("is_controlled_demonstration",
                                             record.sample_id == "inventory-orders-defective"),
        notes=meta.get("notes", []), state_reasons=meta.get("state_reasons", []),
        verification_target=meta.get("verification_target"))


async def _event_generator(job_id: str, after: int = 0) -> AsyncGenerator[str, None]:
    from lazarus.pipeline.executor import get_emitter, read_events

    emitter = get_emitter(job_id)
    queue = emitter.subscribe()        # subscribe before reading history: no gap
    try:
        sent = after
        for seq, data in enumerate(read_events(job_id), start=1):
            if seq > sent:
                sent = seq
                yield _frame(seq, data)
        with get_session() as session:
            record = JobStore(session).get_job(job_id)
        current = record.stage if record else PipelineStage.FAILED.value
        if current in TERMINAL_STAGES:
            return
        if sent == after:   # nothing persisted yet: tell the client where the job is
            yield _frame(None, PipelineEvent(job_id=job_id, timestamp=datetime.now(timezone.utc),
                                             stage=PipelineStage(current), event_type=EventType.HEARTBEAT,
                                             message="current stage: %s" % current).model_dump_json())
        while True:
            try:
                seq, data = await asyncio.wait_for(queue.get(), timeout=HEARTBEAT_S)
            except asyncio.TimeoutError:
                with get_session() as session:
                    record = JobStore(session).get_job(job_id)
                stage = record.stage if record else PipelineStage.FAILED.value
                yield _frame(None, PipelineEvent(job_id=job_id, timestamp=datetime.now(timezone.utc),
                                                 stage=PipelineStage(stage), event_type=EventType.HEARTBEAT,
                                                 message="heartbeat").model_dump_json())
                if stage in TERMINAL_STAGES:
                    return
                continue
            if seq <= sent:
                continue
            sent = seq
            yield _frame(seq, data)
            if json.loads(data)["stage"] in TERMINAL_STAGES:
                return
    finally:
        emitter.unsubscribe(queue)


def _frame(seq: int | None, data: str) -> str:
    return ("id: %d\n" % seq if seq is not None else "") + "data: %s\n\n" % data


def _sse(event: PipelineEvent) -> str:
    """Encode a PipelineEvent as an SSE data frame."""
    return f"data: {event.model_dump_json()}\n\n"
