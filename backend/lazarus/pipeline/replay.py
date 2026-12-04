"""Recorded replay of completed resurrection jobs (REPLAY execution mode).

A recording holds a finished job's persisted events, stage results and
verification files. Replaying copies them into a new job and re-emits the
recorded events (each marked "[replay]") with the recorded gaps capped at
one second. Nothing is executed and no AI provider is called.

    python -m lazarus.pipeline.replay export   # run deterministic jobs and record them
    python -m lazarus.pipeline.replay record --job-id <id> --sample <sample>   # record a finished job
"""
from __future__ import annotations

import argparse
import asyncio
import json
import shutil
import sys
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Optional

from pydantic import BaseModel

from lazarus.config import settings
from lazarus.models.api import PipelineEvent
from lazarus.models.common import EventType, PipelineStage

RECORDINGS_DIR = Path(__file__).resolve().parents[3] / "replays"
RECORDED_FILES = ("verification", "generated")   # sub-directories of the job dir worth keeping
SKIP_PARTS = ("__pycache__", "repair")      # repair/ holds transient candidate copies
MAX_GAP_S = 1.0
TERMINAL = {"VERIFIED", "PARTIALLY_VERIFIED", "FAILED"}


class RecordingMeta(BaseModel):
    sample_id: str
    source_job_id: str
    source_execution_mode: str
    final_stage: str
    recorded_at: str
    event_count: int


JOB_PLACEHOLDER = "<job>"


def portable(text: str, job_dir: str) -> str:
    """Replace this machine's job directory and checkout path so a recording can be committed and
    replayed anywhere: <job>/... is relocated on replay, fixture paths resolve against the checkout."""
    from lazarus.engine.targets import FIXTURES

    root = str(FIXTURES.parent)
    return text.replace(job_dir.rstrip("/"), JOB_PLACEHOLDER).replace(root + "/", "").replace(root, ".")


SEALED = {"baseline.json"}      # hash-sealed legacy results: never rewritten, they hold no paths


def rewrite_portable(root: Path, job_dir: str) -> int:
    """Make copied artifacts portable. Only files whose text actually changes are rewritten."""
    changed = 0
    for path in root.rglob("*.json"):
        if path.name in SEALED or path.parent.name == "regressions":
            continue
        text = path.read_text(encoding="utf-8")
        new = portable(text, job_dir)
        if new != text:
            path.chmod(path.stat().st_mode | 0o200)
            path.write_text(new, encoding="utf-8")
            changed += 1
    return changed


def recording_dir(sample_id: str) -> Path:
    return RECORDINGS_DIR / sample_id


def load_meta(sample_id: str) -> Optional[RecordingMeta]:
    path = recording_dir(sample_id) / "recording.json"
    if not path.exists():
        return None
    return RecordingMeta(**json.loads(path.read_text())["meta"])


def record(job_id: str, sample_id: str, store, out_dir: Path | None = None) -> RecordingMeta:
    from lazarus.pipeline.executor import read_events

    job = store.get_job(job_id)
    if job is None or job.stage not in TERMINAL:
        raise ValueError("job %s is not finished" % job_id)
    out = out_dir or recording_dir(sample_id)
    if out.exists():
        shutil.rmtree(out)
    (out / "files").mkdir(parents=True)
    job_dir = Path(settings.jobs_root) / job_id
    for name in RECORDED_FILES:
        src = job_dir / name
        if src.exists():
            shutil.copytree(src, out / "files" / name,
                            ignore=lambda d, names: [n for n in names if n in SKIP_PARTS])
    results = {r.stage: {"status": r.status, "artifact_json": r.artifact_json}
               for r in store.list_stage_results(job_id)}
    meta = RecordingMeta(sample_id=sample_id, source_job_id=job_id,
                         source_execution_mode=str(job.execution_mode), final_stage=job.stage,
                         recorded_at=datetime.now(timezone.utc).isoformat(), event_count=0)
    events = read_events(job_id)
    meta.event_count = len(events)
    payload = {"meta": meta.model_dump(), "job_dir": JOB_PLACEHOLDER, "events": events,
               "stage_results": json.loads(portable(json.dumps(results), str(job_dir)))}
    payload["events"] = [portable(e, str(job_dir)) for e in events]
    (out / "recording.json").write_text(json.dumps(payload, indent=1))
    rewrite_portable(out / "files", str(job_dir))
    return meta


async def run_replay(job, store, emitter) -> None:
    sample_id = job.sample_id or ""
    path = recording_dir(sample_id) / "recording.json"
    if not path.exists():
        raise ValueError("no recording available for sample %r" % sample_id)
    payload = json.loads(path.read_text())
    meta = RecordingMeta(**payload["meta"])
    new_dir = Path(settings.jobs_root) / job.job_id
    if (recording_dir(sample_id) / "files").exists():
        shutil.copytree(recording_dir(sample_id) / "files", new_dir, dirs_exist_ok=True)
    old_dir = payload["job_dir"]

    def relocate(text: Optional[str]) -> Optional[str]:
        return text.replace(old_dir, str(new_dir)) if text else text

    results = {stage: dict(r, artifact_json=relocate(r["artifact_json"])) for stage, r in payload["stage_results"].items()}
    store.save_stage_result(job.job_id, "JOB_META", "completed", json.dumps({
        **json.loads(results.get("JOB_META", {}).get("artifact_json") or "{}"),
        "replay_of": meta.source_job_id, "recorded_at": meta.recorded_at,
        "notes": ["Recorded replay of job %s (%s mode, recorded %s). Nothing was executed for this job."
                  % (meta.source_job_id, meta.source_execution_mode, meta.recorded_at)]}))
    for stage in ("SOURCE", "AUTOPSY"):
        if stage in results:
            store.save_stage_result(job.job_id, stage, results[stage]["status"], results[stage]["artifact_json"])

    saved: set[str] = {"SOURCE", "AUTOPSY", "JOB_META"}
    previous: Optional[datetime] = None
    current_stage = None
    for raw in payload["events"]:
        event = PipelineEvent.model_validate_json(raw)
        if previous is not None:
            await asyncio.sleep(min(max((event.timestamp - previous).total_seconds(), 0.0), MAX_GAP_S))
        previous = event.timestamp
        stage = event.stage.value
        if stage != current_stage and stage not in TERMINAL:
            store.update_job_stage(job.job_id, stage)
            current_stage = stage
        if event.event_type in (EventType.STAGE_COMPLETE, EventType.STAGE_FAILED):
            for name in [stage] + (["REPAIRING", "VERIFYING", "ENGINE", "TRACEABILITY"] if stage in TERMINAL else []):
                if name in results and name not in saved:
                    store.save_stage_result(job.job_id, name, results[name]["status"], results[name]["artifact_json"])
                    saved.add(name)
        emitter.emit(event.stage, event.event_type, "[replay] " + event.message,
                     progress=event.progress, error=event.error)
    for name, r in results.items():
        if name not in saved:
            store.save_stage_result(job.job_id, name, r["status"], r["artifact_json"])
    store.update_job_stage(job.job_id, meta.final_stage)


def export(samples: list[str]) -> int:
    """Run deterministic jobs for the given samples and record them."""
    from lazarus.pipeline.executor import PipelineExecutor, SessionJobStore
    from lazarus.store.database import create_tables

    create_tables()
    store = SessionJobStore()
    for sample in samples:
        job_id = str(uuid.uuid4())
        store.create_job(job_id=job_id, source_type="sample", sample_id=sample, execution_mode="DETERMINISTIC")
        print("running deterministic job %s for %s" % (job_id, sample), flush=True)
        asyncio.run(PipelineExecutor(store).run_job(job_id))
        job = store.get_job(job_id)
        if job.stage == PipelineStage.FAILED.value:
            print("job failed: %s" % job.error_json, file=sys.stderr)
            return 1
        meta = record(job_id, sample, store)
        print("recorded %s: %s, %d events -> %s" % (sample, meta.final_stage, meta.event_count, recording_dir(sample)))
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m lazarus.pipeline.replay")
    sub = parser.add_subparsers(dest="command", required=True)
    e = sub.add_parser("export", help="run deterministic jobs for approved samples and record them")
    e.add_argument("--samples", nargs="+", default=["inventory-orders", "inventory-orders-defective"])
    r = sub.add_parser("record", help="record an already finished job (for example a LIVE run) as a sample's replay")
    r.add_argument("--job-id", required=True)
    r.add_argument("--sample", required=True)
    args = parser.parse_args(argv)
    if args.command == "record":
        return record_existing(args.job_id, args.sample)
    return export(args.samples)


def record_existing(job_id: str, sample: str) -> int:
    from lazarus.pipeline.executor import SessionJobStore

    store = SessionJobStore()
    job = store.get_job(job_id)
    if job is None:
        print("no job %s under JOBS_ROOT=%s" % (job_id, settings.jobs_root), file=sys.stderr)
        return 1
    if job.sample_id and job.sample_id != sample:
        print("job %s is a run of %r, not %r" % (job_id, job.sample_id, sample), file=sys.stderr)
        return 1
    meta = record(job_id, sample, store)
    print("recorded %s: %s (%s), %d events -> %s" % (sample, meta.final_stage, meta.source_execution_mode,
                                                     meta.event_count, recording_dir(sample)))
    return 0


if __name__ == "__main__":
    sys.exit(main())
