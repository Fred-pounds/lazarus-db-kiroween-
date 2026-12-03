"""Configuration, upload, report, export and modern-file endpoints."""
from __future__ import annotations

import uuid
from pathlib import Path

from fastapi import APIRouter, File, Form, HTTPException, UploadFile
from fastapi.responses import PlainTextResponse, Response

from lazarus.api.jobs import _error, _start, resolve_mode
from lazarus.config import settings
from lazarus.models.api import JobCreatedResponse
from lazarus.models.common import PipelineStage
from lazarus.pipeline.report import build_export, build_report, modern_variants, render_markdown
from lazarus.store.database import get_session
from lazarus.store.job_store import JobStore

router = APIRouter(tags=["artifacts"])
TEXT_SUFFIXES = {".py", ".sql", ".md", ".txt", ".json", ".toml", ".ini", ".cfg", ".yml", ".yaml"}
MAX_VIEW_BYTES = 512 * 1024


@router.get("/config")
def get_config() -> dict:
    """Execution modes available on this deployment and why."""
    from lazarus.pipeline.replay import load_meta

    restricted = settings.demo_mode == "restricted"
    ai = bool(settings.ai_api_key)
    recorded = [s for s in ("inventory-orders", "inventory-orders-defective") if load_meta(s)]
    return {
        "demo_mode": "restricted" if restricted else "live",
        "ai_configured": ai,
        "ai_provider": settings.ai_provider if ai else None,
        "execution_modes": [
            {"mode": "LIVE", "available": ai and not restricted,
             "reason": "AI-assisted stages use %s." % settings.ai_provider if ai and not restricted else
             "Disabled in the restricted demo." if restricted else "No AI provider configured (LAZARUS_AI_API_KEY)."},
            {"mode": "DETERMINISTIC", "available": not restricted,
             "reason": "No AI calls. Static analysis plus sandboxed differential verification of approved samples "
                       "(needs Docker on the server)." if not restricted else
             "Disabled in the restricted demo: nothing is executed here."},
            {"mode": "REPLAY", "available": bool(recorded),
             "reason": ("Recorded runs available for: %s." % ", ".join(recorded)) if recorded else
             "No recordings found (run `make export-replay`)."},
        ],
        "restrictions": [
            "Uploaded and pasted code is analysed statically only; dynamic verification is restricted to "
            "approved sample applications.",
        ] + (["Restricted public demo: uploads are disabled and samples are shown as recorded replays."]
             if restricted else []),
    }


@router.post("/jobs/upload", response_model=JobCreatedResponse)
async def upload_job(file: UploadFile = File(...), execution_mode: str | None = Form(None)) -> JobCreatedResponse:
    """Create a job from a ZIP archive (static analysis; AI stages only in live mode)."""
    from lazarus.pipeline.ingestion import ArchiveValidator, SourceBundleBuilder

    mode = resolve_mode("upload", None, execution_mode)
    limit = settings.max_upload_mb * 1024 * 1024
    data = await file.read(limit + 1)
    job_id = str(uuid.uuid4())
    job_root = Path(settings.jobs_root) / job_id
    errors = ArchiveValidator(max_mb=settings.max_upload_mb, max_files=settings.max_upload_files).validate(data, job_root)
    if errors:
        raise _error(422, "ARCHIVE_REJECTED", "; ".join(errors[:10]))
    bundle = SourceBundleBuilder().from_archive(data, job_id, job_root)
    if not bundle.files:
        raise _error(422, "NO_SUPPORTED_FILES", "The archive contains no supported source files (.py, .sql, ...).")
    with get_session() as session:
        store = JobStore(session)
        store.create_job(job_id=job_id, source_type="upload", sample_id=None, execution_mode=mode)
        store.save_stage_result(job_id, "SOURCE", "completed", bundle.model_dump_json())
    _start(job_id)
    return JobCreatedResponse(job_id=job_id, status=PipelineStage.QUEUED.value)


def _job_and_results(job_id: str):
    with get_session() as session:
        store = JobStore(session)
        job = store.get_job(job_id)
        if job is None:
            raise _error(404, "JOB_NOT_FOUND", f"Job '{job_id}' not found")
        results = {r.stage: r for r in store.list_stage_results(job_id)}
    return job, results


def _finished(job) -> None:
    if job.stage not in ("VERIFIED", "PARTIALLY_VERIFIED", "FAILED"):
        raise _error(409, "JOB_RUNNING", "The job is still running (stage %s)." % job.stage)


@router.get("/jobs/{job_id}/report")
def get_report(job_id: str) -> Response:
    job, results = _job_and_results(job_id)
    _finished(job)
    report = build_report(job, results)
    return Response(report.model_dump_json(indent=2), media_type="application/json",
                    headers={"Content-Disposition": 'inline; filename="resurrection_report_%s.json"' % job_id[:8]})


@router.get("/jobs/{job_id}/report.md", response_class=PlainTextResponse)
def get_report_markdown(job_id: str) -> PlainTextResponse:
    job, results = _job_and_results(job_id)
    _finished(job)
    return PlainTextResponse(render_markdown(build_report(job, results)), media_type="text/markdown")


@router.get("/jobs/{job_id}/export")
def export_job(job_id: str) -> Response:
    job, results = _job_and_results(job_id)
    _finished(job)
    data = build_export(job, results, build_report(job, results))
    return Response(data, media_type="application/zip",
                    headers={"Content-Disposition": 'attachment; filename="lazarus_resurrection_%s.zip"' % job_id[:8]})


def _variant_files(root: Path) -> list[str]:
    return sorted(str(p.relative_to(root)) for p in root.rglob("*")
                  if p.is_file() and p.suffix in TEXT_SUFFIXES and "__pycache__" not in p.parts)


@router.get("/jobs/{job_id}/modern")
def list_modern(job_id: str) -> dict:
    _, results = _job_and_results(job_id)
    return {"variants": [{"id": v["id"], "label": v["label"], "description": v["description"],
                          "files": _variant_files(v["root"])} for v in modern_variants(job_id, results)]}


@router.get("/jobs/{job_id}/modern/{variant}/{file_path:path}")
def get_modern_file(job_id: str, variant: str, file_path: str) -> dict:
    _, results = _job_and_results(job_id)
    found = next((v for v in modern_variants(job_id, results) if v["id"] == variant), None)
    if found is None:
        raise _error(404, "NO_VARIANT", "No %r implementation for this job." % variant)
    root = found["root"].resolve()
    path = (root / file_path).resolve()
    if root not in path.parents or not path.is_file() or path.suffix not in TEXT_SUFFIXES:
        raise _error(404, "FILE_NOT_FOUND", "File not found")
    if path.stat().st_size > MAX_VIEW_BYTES:
        raise _error(413, "TOO_LARGE", "File too large to display")
    return {"path": file_path, "content": path.read_text(encoding="utf-8", errors="replace")}
