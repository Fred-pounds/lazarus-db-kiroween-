"""
Pipeline executor: runs stages sequentially, persists results, emits SSE events.
"""
import asyncio
import json
import logging
import traceback
from datetime import datetime, timezone
from typing import Optional

from lazarus.models.common import EventType, PipelineStage, StructuredError
from lazarus.models.api import PipelineEvent, ProgressDetail
from lazarus.store.job_store import JobStore
from lazarus.pipeline.ingestion import SampleLoader, SourceBundleBuilder
from lazarus.pipeline.autopsy import AutopsyAnalyzer

logger = logging.getLogger(__name__)


def normalize_mode(value) -> str:
    text = str(getattr(value, "value", value) or "").upper()
    for mode in ("LIVE", "DETERMINISTIC", "REPLAY"):
        if text.endswith(mode):
            return mode
    return "LIVE"


_tasks: set = set()


def start_job(job_id: str) -> None:
    """Run a job in the background on the current event loop."""
    task = asyncio.get_running_loop().create_task(PipelineExecutor(SessionJobStore()).run_job(job_id))
    _tasks.add(task)
    task.add_done_callback(_tasks.discard)


class PipelineStageError(Exception):
    def __init__(self, stage: str, message: str, cause: str = "") -> None:
        self.stage = stage
        self.message = message
        self.cause = cause
        super().__init__(message)


class EventEmitter:
    """Per-job event publisher.

    Every event is appended to {JOBS_ROOT}/{job_id}/events.jsonl with a
    sequence number, so SSE clients can reconnect (Last-Event-ID) and replay
    recordings can be made. Live subscribers receive (seq, json) tuples.
    """

    def __init__(self, job_id: str) -> None:
        self.job_id = job_id
        self._queues: list[asyncio.Queue] = []
        self._seq = len(read_events(job_id))

    @property
    def path(self):
        from pathlib import Path

        from lazarus.config import settings
        return Path(settings.jobs_root) / self.job_id / "events.jsonl"

    _stage_started: dict[str, float]

    def _log(self, event: PipelineEvent) -> None:
        """One structured log line per stage transition: job_id, stage, event_type, duration_ms."""
        import time
        starts = self.__dict__.setdefault("_stage_started", {})
        key = event.stage.value
        now = time.monotonic()
        extra: dict = {"job_id": self.job_id, "stage": key, "event_type": event.event_type.value}
        if event.event_type == EventType.STAGE_START:
            starts[key] = now
        elif event.event_type in (EventType.STAGE_COMPLETE, EventType.STAGE_FAILED):
            extra["duration_ms"] = round((now - starts.pop(key, now)) * 1000, 1)
        if event.error is not None:
            extra["error_code"] = event.error.code
        level = (logging.ERROR if event.event_type == EventType.STAGE_FAILED
                 else logging.DEBUG if event.event_type == EventType.PROGRESS else logging.INFO)
        logger.log(level, event.message, extra=extra)

    def subscribe(self) -> asyncio.Queue:
        q: asyncio.Queue = asyncio.Queue(maxsize=1000)
        self._queues.append(q)
        return q

    def unsubscribe(self, q: asyncio.Queue) -> None:
        self._queues = [x for x in self._queues if x is not q]

    def emit(
        self,
        stage: PipelineStage,
        event_type: EventType,
        message: str,
        progress: Optional[ProgressDetail] = None,
        error: Optional[StructuredError] = None,
    ) -> None:
        from lazarus.security import redact
        if error is not None:
            error = error.model_copy(update={"message": redact(error.message),
                                             "detail": redact(error.detail) if error.detail else None})
        event = PipelineEvent(job_id=self.job_id, timestamp=datetime.now(timezone.utc), stage=stage,
                              event_type=event_type, message=redact(message), progress=progress, error=error)
        data = event.model_dump_json()
        self._seq += 1
        self._log(event)
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            with open(self.path, "a", encoding="utf-8") as handle:
                handle.write(data + "\n")
        except OSError:
            logger.warning("could not persist event for job %s", self.job_id)
        for q in self._queues:
            try:
                q.put_nowait((self._seq, data))
            except asyncio.QueueFull:
                pass


def read_events(job_id: str) -> list[str]:
    """Persisted events for a job, oldest first (seq = index + 1)."""
    from pathlib import Path

    from lazarus.config import settings
    path = Path(settings.jobs_root) / job_id / "events.jsonl"
    if not path.exists():
        return []
    return [line for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]


class SessionJobStore:
    """JobStore facade opening one short session per call.

    Background pipeline tasks outlive request sessions, so they must not hold
    a session open across awaits."""

    def __getattr__(self, name: str):
        from lazarus.store.database import get_session

        method = getattr(JobStore, name)

        def call(*args, **kwargs):
            with get_session() as session:
                return method(JobStore(session), *args, **kwargs)
        return call


# Global registry of emitters keyed by job_id.
_emitters: dict[str, EventEmitter] = {}


def get_emitter(job_id: str) -> EventEmitter:
    if job_id not in _emitters:
        _emitters[job_id] = EventEmitter(job_id)
    return _emitters[job_id]


class PipelineExecutor:
    def __init__(self, job_store: JobStore) -> None:
        self.job_store = job_store

    async def run_job(self, job_id: str) -> None:
        emitter = get_emitter(job_id)
        job = self.job_store.get_job(job_id)
        if job is None:
            return

        mode = normalize_mode(job.execution_mode)
        try:
            if mode == "REPLAY":
                from lazarus.pipeline.replay import run_replay
                await run_replay(job, self.job_store, emitter)
                return
            bundle = self._load_bundle(job, job_id)

            # Persist source bundle so the /source endpoints can serve it
            self.job_store.save_stage_result(
                job_id,
                "SOURCE",
                "completed",
                bundle.model_dump_json(),
            )

            # Stage 1: Autopsy
            self.job_store.update_job_stage(job_id, PipelineStage.AUTOPSY)
            emitter.emit(
                PipelineStage.AUTOPSY,
                EventType.STAGE_START,
                "Starting static autopsy",
            )

            analyzer = AutopsyAnalyzer()
            autopsy_report = analyzer.analyze(bundle)

            self.job_store.save_stage_result(
                job_id,
                PipelineStage.AUTOPSY.value,
                "completed",
                autopsy_report.model_dump_json(),
            )

            emitter.emit(
                PipelineStage.AUTOPSY,
                EventType.STAGE_COMPLETE,
                (
                    f"Autopsy complete: "
                    f"{len(autopsy_report.vulnerability_findings)} findings, "
                    f"{len(autopsy_report.schema_items)} tables"
                ),
                progress=ProgressDetail(completed=1, total=6, unit="stages"),
            )

            if mode != "LIVE":
                reasons = self._skip_ai_stages(job_id, emitter)
                await self._verify_and_repair(job, job_id, None, None, None, emitter, extra_reasons=reasons)
                return

            # Stage 2: DNA Extraction
            self.job_store.update_job_stage(job_id, PipelineStage.EXTRACTING_DNA)
            emitter.emit(
                PipelineStage.EXTRACTING_DNA,
                EventType.STAGE_START,
                "Starting software DNA extraction",
            )

            provider = self._build_provider()

            from lazarus.pipeline.dna import DNAExtractor
            from lazarus.models.dna import SoftwareDNA

            async def _dna_progress(msg: str) -> None:
                emitter.emit(PipelineStage.EXTRACTING_DNA, EventType.PROGRESS, msg)

            dna_extractor = DNAExtractor(provider, progress_callback=_dna_progress)
            dna = await dna_extractor.extract(bundle, autopsy_report, job_id)

            self.job_store.save_stage_result(
                job_id,
                PipelineStage.EXTRACTING_DNA.value,
                "completed",
                dna.model_dump_json(),
            )

            emitter.emit(
                PipelineStage.EXTRACTING_DNA,
                EventType.STAGE_COMPLETE,
                (
                    f"DNA extraction complete: "
                    f"{len(dna.business_rules)} business rules, "
                    f"{len(dna.database_entities)} entities"
                ),
                progress=ProgressDetail(completed=2, total=6, unit="stages"),
            )

            # Stage 3: Specification Reconstruction
            self.job_store.update_job_stage(job_id, PipelineStage.RECONSTRUCTING_SPECS)
            emitter.emit(
                PipelineStage.RECONSTRUCTING_SPECS,
                EventType.STAGE_START,
                "Starting specification reconstruction",
            )

            from lazarus.pipeline.specs import SpecReconstructor
            from lazarus.models.specs import SpecArtifacts

            async def _specs_progress(msg: str) -> None:
                emitter.emit(PipelineStage.RECONSTRUCTING_SPECS, EventType.PROGRESS, msg)

            spec_reconstructor = SpecReconstructor(provider, progress_callback=_specs_progress)
            specs = await spec_reconstructor.reconstruct(dna, job_id)

            self.job_store.save_stage_result(
                job_id,
                PipelineStage.RECONSTRUCTING_SPECS.value,
                "completed",
                specs.model_dump_json(),
            )

            import re as _re
            req_count = len(_re.findall(r'REQ-\d+', specs.requirements_md))
            emitter.emit(
                PipelineStage.RECONSTRUCTING_SPECS,
                EventType.STAGE_COMPLETE,
                f"Specification reconstruction complete: {req_count} requirements generated",
                progress=ProgressDetail(completed=3, total=6, unit="stages"),
            )

            # Stage 4: Modern Application Synthesis
            self.job_store.update_job_stage(job_id, PipelineStage.SYNTHESIZING)
            emitter.emit(
                PipelineStage.SYNTHESIZING,
                EventType.STAGE_START,
                "Starting modern application synthesis",
            )

            from lazarus.pipeline.synthesis import ApplicationSynthesizer
            from lazarus.models.synthesis import SynthesisResult
            from lazarus.config import settings

            async def _synth_progress(msg: str) -> None:
                emitter.emit(PipelineStage.SYNTHESIZING, EventType.PROGRESS, msg)

            synthesizer = ApplicationSynthesizer(provider, progress_callback=_synth_progress)
            synthesis = await synthesizer.synthesize(dna, specs, job_id, settings.jobs_root, bundle=bundle)

            self.job_store.save_stage_result(
                job_id,
                PipelineStage.SYNTHESIZING.value,
                "completed",
                synthesis.model_dump_json(),
            )
            # Stage 4 completes the chain rule -> requirement -> implementation file.
            from lazarus.pipeline.traceability import link_implementations
            specs.traceability_map = link_implementations(specs.traceability_map, dna, synthesis.files)
            self.job_store.save_stage_result(job_id, "TRACEABILITY", "completed",
                                             specs.traceability_map.model_dump_json())

            # Run what was generated: compile, import, migrate, and execute its own HTTP contract tests.
            app_check_reasons = await self._check_application(job_id, synthesis, emitter)

            emitter.emit(
                PipelineStage.SYNTHESIZING,
                EventType.STAGE_COMPLETE,
                (
                    f"Synthesis complete: "
                    f"{len(synthesis.files)} files generated, "
                    f"{len(synthesis.synthesis_changes)} intentional changes documented"
                ),
                progress=ProgressDetail(completed=4, total=6, unit="stages"),
            )

            # Stages 5 + 6: differential verification and bounded repair
            from pathlib import Path as _Path
            await self._verify_and_repair(job, job_id, dna, specs, provider, emitter,
                                          synthesis_dir=str(_Path(settings.jobs_root) / job_id / "generated"),
                                          app_reasons=app_check_reasons, synthesis=synthesis)

        except PipelineStageError as exc:
            self.job_store.update_job_stage(
                job_id,
                PipelineStage.FAILED,
                error={
                    "code": "STAGE_ERROR",
                    "message": exc.message,
                    "detail": exc.cause,
                },
            )
            emitter.emit(
                PipelineStage.FAILED,
                EventType.STAGE_FAILED,
                exc.message,
                error=StructuredError(
                    code="STAGE_ERROR",
                    message=exc.message,
                    detail=exc.cause or None,
                ),
            )

        except Exception as exc:
            from lazarus.ai.base import AIProviderError, AIQuotaError
            from lazarus.pipeline.dna import DNAExtractionError

            # Full detail goes to the server log only; clients get a code and a short message.
            logger.exception("job %s failed", job_id)
            cause = exc.__cause__ if isinstance(exc, DNAExtractionError) else exc
            from lazarus.engine.runner import SandboxError
            if isinstance(exc, SandboxError):
                code, message = "SANDBOX_UNAVAILABLE", "The verification sandbox is unavailable on this server: %s" % exc
            elif isinstance(exc, (AIQuotaError, DNAExtractionError, AIProviderError)):
                quota = next((e for e in (exc, exc.__cause__, getattr(exc.__cause__, "__cause__", None))
                              if isinstance(e, AIQuotaError)), None)
                code = "AI_QUOTA_EXCEEDED" if quota else "AI_PROVIDER_ERROR"
                message = str(quota) if quota else str(exc)
                if quota and not isinstance(exc, AIQuotaError):
                    message = "%s (%s)" % (str(exc).split(":")[0], quota)
            else:
                code, message = "UNEXPECTED_ERROR", "Unexpected internal error; see server logs."
            from lazarus.security import redact
            message = redact(message)
            self.job_store.update_job_stage(job_id, PipelineStage.FAILED,
                                            error={"code": code, "message": message, "detail": None})
            emitter.emit(PipelineStage.FAILED, EventType.STAGE_FAILED, message,
                         error=StructuredError(code=code, message=message, detail=None))

    # ------------------------------------------------------------------
    # Stages 5 + 6
    # ------------------------------------------------------------------
    async def _check_application(self, job_id: str, synthesis, emitter, app_dir=None,
                                 stage: PipelineStage = PipelineStage.SYNTHESIZING) -> list[str]:
        """Execute the app's checks in the sandbox; returns reasons for any that failed.

        Called on the synthesized code, and again on the repaired copy when repair changed it:
        the final checks must describe the application that is exported, not an earlier version."""
        from pathlib import Path as _P

        from lazarus.config import settings
        from lazarus.engine.appcheck import failures, run_app_checks
        from lazarus.engine.targets import get_target

        repaired = app_dir is not None
        label = "repaired application" if repaired else "generated application"
        emitter.emit(stage, EventType.PROGRESS,
                     "Checking the %s in the sandbox (compile, import, migration, HTTP contract tests)..." % label)
        job = self.job_store.get_job(job_id)
        target = get_target(job.sample_id) if job is not None and job.sample_id else None
        fixture_db = target.fixture_db_dir if target else str(_P(settings.jobs_root))
        root = _P(app_dir) if repaired else _P(settings.jobs_root) / job_id / "generated"
        checks = await asyncio.to_thread(run_app_checks, root, synthesis.synthesis_changes, fixture_db)
        if repaired:
            synthesis.checks_as_synthesized = synthesis.checks
            synthesis.checks_target = "after repair"
        synthesis.checks = checks
        self.job_store.save_stage_result(job_id, PipelineStage.SYNTHESIZING.value, "completed",
                                         synthesis.model_dump_json())
        for c in checks:
            emitter.emit(stage, EventType.PROGRESS, "%s: %s" % ("PASS" if c.ok else "FAIL", c.name))
        bad = failures(checks)
        emitter.emit(stage, EventType.PROGRESS, "%d/%d %s checks passed" % (len(checks) - len(bad), len(checks), label))
        return ["%s%s" % ("(after repair) " if repaired else "", b) for b in bad]

    def _skip_ai_stages(self, job_id: str, emitter) -> list[str]:
        reason = ("Not performed: deterministic mode makes no AI calls, so DNA extraction, "
                  "specification reconstruction and synthesis were skipped.")
        for stage in (PipelineStage.EXTRACTING_DNA, PipelineStage.RECONSTRUCTING_SPECS, PipelineStage.SYNTHESIZING):
            self.job_store.save_stage_result(job_id, stage.value, "skipped", json.dumps({"reason": reason}))
            emitter.emit(stage, EventType.STAGE_COMPLETE, reason)
        return ["Stages 2-4 (DNA, specifications, synthesis) not performed in deterministic mode"]

    def _save_meta(self, job_id: str, **meta) -> None:
        current = {}
        existing = self.job_store.get_stage_result(job_id, "JOB_META")
        if existing is not None and existing.artifact_json:
            current = json.loads(existing.artifact_json)
        current.update(meta)
        self.job_store.save_stage_result(job_id, "JOB_META", "completed", json.dumps(current))

    async def _verify_and_repair(self, job, job_id: str, dna, specs, provider, emitter,
                                 synthesis_dir: Optional[str] = None,
                                 extra_reasons: Optional[list[str]] = None,
                                 app_reasons: Optional[list[str]] = None, synthesis=None) -> None:
        import asyncio
        import json as _json
        from pathlib import Path

        from lazarus.config import settings
        from lazarus.engine.compare import Policy
        from lazarus.engine.contract import check_contract
        from lazarus.engine.proposers import AIPatchProposer, DivisionRuleProposer
        from lazarus.engine.stage import annotate_traceability, run_engine
        from lazarus.engine.targets import get_target

        app_reasons = list(app_reasons or [])
        reasons = list(extra_reasons or []) + app_reasons
        self.job_store.update_job_stage(job_id, PipelineStage.VERIFYING)
        target = get_target(job.sample_id) if job.source_type == "sample" else None

        def not_performed(reason: str, **extra) -> None:
            self.job_store.save_stage_result(job_id, PipelineStage.VERIFYING.value, "skipped",
                                             _json.dumps({"status": "not_performed", "reason": reason, **extra}))
            self._save_meta(job_id, state_reasons=reasons + [reason])
            self.job_store.update_job_stage(job_id, PipelineStage.PARTIALLY_VERIFIED)
            emitter.emit(PipelineStage.PARTIALLY_VERIFIED, EventType.STAGE_COMPLETE, reason)

        if target is None:
            not_performed("Dynamic verification is restricted to approved sample applications; "
                          "this job received static analysis%s only." % (
                              "" if reasons else ", DNA, specifications and synthesis"))
            return

        # A live job verifies the application it synthesized. The seeded-defect
        # demonstration and deterministic jobs verify the hand-written target.
        if synthesis_dir and not target.is_controlled_demonstration:
            policy = Policy.load(target.policy_path)
            contract = check_contract(synthesis_dir, target.legacy_dir, policy.infrastructure_functions)
            self._save_meta(job_id, contract=contract.model_dump())
            if not contract.satisfied:
                not_performed("The synthesized application does not satisfy verification contract v1, so it "
                              "cannot be executed differentially: " + "; ".join(contract.problems[:6]),
                              contract=contract.model_dump())
                return
            target = target.model_copy(update={
                "target_id": target.target_id + "@generated", "modern_dir": synthesis_dir,
                "is_controlled_demonstration": False, "label": "AI-synthesized application (Stage 4 output)",
                "modern_description": "Application synthesized by %s in Stage 4 of this job (contract v1 layer "
                                      "app/core/*). Its HTTP routes are not differentially verified." % (
                                          getattr(provider, "model_name", "the configured AI provider"))})

        loop = asyncio.get_running_loop()
        entered_repair = {"done": False}

        def emit(phase: str, message: str, done: int, total) -> None:
            stage = PipelineStage[phase]
            progress = ProgressDetail(completed=done, total=total, unit="cases") if total else None

            def _publish() -> None:
                if stage == PipelineStage.REPAIRING and not entered_repair["done"]:
                    entered_repair["done"] = True
                    self.job_store.update_job_stage(job_id, PipelineStage.REPAIRING)
                emitter.emit(stage, EventType.PROGRESS, message, progress=progress)
            loop.call_soon_threadsafe(_publish)

        proposer = AIPatchProposer(provider) if provider is not None else DivisionRuleProposer()
        work = Path(settings.jobs_root) / job_id / "verification"
        emitter.emit(PipelineStage.VERIFYING, EventType.STAGE_START,
                     "Differential verification of %s (%s)" % (target.target_id, target.label))
        result = await asyncio.to_thread(
            run_engine, target, work, mode="quick", dna=dna,
            traceability=specs.traceability_map if specs is not None else None,
            proposer=proposer, max_attempts=settings.repair_max_attempts, emit=emit)

        self.job_store.save_stage_result(job_id, PipelineStage.VERIFYING.value, "completed",
                                         result.initial_report.model_dump_json())
        if result.repair is not None:
            self.job_store.save_stage_result(job_id, PipelineStage.REPAIRING.value, "completed",
                                             result.repair.model_dump_json())
        self.job_store.save_stage_result(job_id, "ENGINE", "completed", result.model_dump_json())
        if specs is not None:
            self.job_store.save_stage_result(job_id, "TRACEABILITY", "completed",
                                             annotate_traceability(specs.traceability_map, result).model_dump_json())
        if dna is not None:
            from lazarus.engine.stage import rule_lookup_from_dna
            from lazarus.pipeline.traceability import apply_statuses, rule_statuses
            statuses = rule_statuses(dna, result.final_report, rule_lookup_from_dna(dna))
            self.job_store.save_stage_result(job_id, PipelineStage.EXTRACTING_DNA.value, "completed",
                                             apply_statuses(dna, statuses).model_dump_json())
        if synthesis is not None and result.repaired_dir:
            # Repair changed the code, and the repaired copy is what gets exported: check that one.
            app_reasons = await self._check_application(job_id, synthesis, emitter, app_dir=result.repaired_dir,
                                                        stage=PipelineStage.REPAIRING)
        reasons = list(extra_reasons or []) + app_reasons + result.state_reasons
        final_state = "PARTIALLY_VERIFIED" if (extra_reasons or app_reasons) else result.final_state
        self._save_meta(job_id, state_reasons=reasons, verification_target=target.label,
                        is_controlled_demonstration=target.is_controlled_demonstration)
        final = PipelineStage[final_state]
        self.job_store.update_job_stage(job_id, final)
        r = result.final_report
        emitter.emit(final, EventType.STAGE_COMPLETE,
                     "%s: %d/%d cases agreed, %d intentional security changes, %d unexpected, %d inconclusive" % (
                         final_state, r.agreed, r.total_examples, r.intentional_improvements,
                         r.unexpected_divergences, r.inconclusive),
                     progress=ProgressDetail(completed=6, total=6, unit="stages"))

    # ------------------------------------------------------------------
    # Private helpers
    # ------------------------------------------------------------------

    def _build_provider(self):
        """Construct the AI provider from application settings."""
        from lazarus.config import settings
        from lazarus.ai.base import build_provider
        return build_provider(
            provider_name=settings.ai_provider,
            api_key=settings.ai_api_key,
            model=settings.ai_model,
            max_rpm=settings.ai_max_rpm,
        )

    def _load_bundle(self, job, job_id: str):
        from lazarus.models.source import SourceBundle

        if job.source_type == "sample":
            loader = SampleLoader()
            return loader.load(job.sample_id, job_id)

        if job.source_type == "paste":
            result = self.job_store.get_stage_result(job_id, "SOURCE")
            if result:
                return SourceBundle.model_validate_json(result.artifact_json)
            raise PipelineStageError("AUTOPSY", "No source text available for paste job")

        raise PipelineStageError(
            "AUTOPSY",
            "Upload execution not yet supported in this mode",
        )
