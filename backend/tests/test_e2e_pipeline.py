"""End-to-end: the full LIVE pipeline, driven through PipelineExecutor with a scripted AI.

IMPORTANT - what is and is not real here:
  real:     static autopsy, contract-v1 check, the sandboxed legacy (CPython 2.7) and
            modern (CPython 3.11 + PostgreSQL) execution, comparison, minimization,
            repair gate, held-out evaluation, report and export.
  scripted: the LLM. ScriptedModel stands in for a provider and returns pre-written
            answers. The "AI mistake" in the defective case is written by us, not
            produced by a model. This proves the pipeline wiring and the verification
            of GENERATED code; it says nothing about how well a real model performs.
"""
from __future__ import annotations

import asyncio
import io
import json
import zipfile
from pathlib import Path

import pytest

from lazarus.ai.base import AIProvider
from lazarus.config import settings
from lazarus.engine.targets import FIXTURES
from lazarus.pipeline.executor import PipelineExecutor, SessionJobStore, get_emitter
from lazarus.store.database import get_session
from lazarus.store.job_store import JobStore
from tests.test_dna import MOCK_DNA_RESPONSE

pytestmark = pytest.mark.integration
REFERENCE = FIXTURES / "modern" / "inventory-orders-fastapi" / "app" / "core"
DEFECT_OLD = "discount_cents = (unit_price_cents * discount_pct) // 100"
DEFECT_NEW = "discount_cents = (unit_price_cents * discount_pct) / 100"


ROUTER = """from fastapi import APIRouter, HTTPException, Query
from app.core import inventory, orders, pricing
router = APIRouter()


@router.get("/products")
def list_products():
    return inventory.get_all_products()


@router.get("/products/{product_id}")
def get_product(product_id: int):
    product = inventory.get_product(product_id)
    if product is None:
        raise HTTPException(status_code=404, detail="not found")
    return product


@router.get("/orders")
def list_orders():
    return orders.list_orders()


@router.get("/quote")
def quote(quantity: int = Query(ge=0), unit_price: float = Query(gt=0)):
    pct, total = pricing.calculate_discount(quantity, unit_price)
    return {"discount_pct": pct, "total_amount": total}


@router.get("/tier")
def tier(quantity: int = Query(ge=0)):
    return {"discount_pct": pricing.get_discount_tier(quantity)}
"""
ROUTER_COERCING = ROUTER.replace('{"discount_pct": pct, "total_amount": total}',
                                 '{"discount_pct": pct, "total_amount": float(total)}')


class ScriptedModel(AIProvider):
    """Test double for an LLM provider (see module docstring)."""

    def __init__(self, defective_pricing: bool = False, bad_first_patch: bool = False,
                 coercing_router: bool = False):
        self.coercing_router = coercing_router
        self.defective_pricing = defective_pricing
        self.bad_first_patch = bad_first_patch
        self.patch_prompts: list[str] = []
        self.sent_to_model: list[str] = []

    @property
    def model_name(self) -> str:
        return "scripted-test-double"

    async def complete_json(self, prompt, *, max_retries=3, timeout_s=60.0):
        self.sent_to_model.append(prompt)
        if "FAILING OPERATION" in prompt:
            self.patch_prompts.append(prompt)
            if self.bad_first_patch and len(self.patch_prompts) == 1:
                # Compiles, fixes nothing: the counterexample must still diverge.
                return {"file": "app/core/pricing.py", "search": "if quantity < 0:", "replace": "if quantity < -0:",
                        "rationale": "scripted wrong patch"}
            return {"file": "app/core/pricing.py", "search": DEFECT_NEW, "replace": DEFECT_OLD,
                    "rationale": "Python 2 integer division floored; restore floor division."}
        return MOCK_DNA_RESPONSE

    async def complete_text(self, prompt, *, max_retries=3, timeout_s=60.0):
        self.sent_to_model.append(prompt)
        if prompt.startswith("Generate a FastAPI router"):
            return ROUTER_COERCING if self.coercing_router else ROUTER
        for module in ("inventory", "orders", "pricing"):
            if "as `app/core/%s.py`" % module in prompt:
                code = (REFERENCE / (module + ".py")).read_text()
                if module == "pricing" and self.defective_pricing:
                    assert DEFECT_OLD in code
                    code = code.replace(DEFECT_OLD, DEFECT_NEW)
                return "```python\n" + code + "```"
        if "requirements.md" in prompt:
            import re
            ids = list(dict.fromkeys(re.findall(r'"rule_id": "(BR-[0-9a-f]+-\d+)"', prompt)))
            body = "".join("### REQ-%03d\n<!-- rule: %s -->\nThe system shall preserve rule %s.\n" % (i, rid, rid)
                           for i, rid in enumerate(ids, 1))
            return "<!-- AI-generated -->\n" + body
        return "# scripted output\n"


@pytest.fixture
def pipeline(tmp_jobs_dir, monkeypatch):
    from lazarus.engine.runner import SandboxError  # noqa: F401  (import check)
    monkeypatch.setattr(settings, "jobs_root", str(tmp_jobs_dir))
    monkeypatch.setattr(settings, "ai_api_key", "scripted")
    store = SessionJobStore()

    def run(model: ScriptedModel, sample="inventory-orders", mode="LIVE"):
        monkeypatch.setattr(PipelineExecutor, "_build_provider", lambda self: model)
        job_id = "e2e-%s-%d" % (sample, abs(hash(model)) % 10_000)
        store.create_job(job_id=job_id, source_type="sample", sample_id=sample, execution_mode=mode)
        asyncio.run(PipelineExecutor(store).run_job(job_id))
        return job_id

    return run, store


def _runner_ok():
    from lazarus.engine.runner import DockerSandboxRunner, SandboxError
    try:
        DockerSandboxRunner(str(FIXTURES / "inventory-orders"), modern_runtime="postgres-app")._docker()
    except SandboxError as exc:
        pytest.skip(str(exc)[:150])


def _report(job_id):
    from lazarus.pipeline.report import build_report
    with get_session() as s:
        store = JobStore(s)
        job = store.get_job(job_id)
        return job, build_report(job, {r.stage: r for r in store.list_stage_results(job_id)})


def test_correct_generated_application_is_verified_differentially(pipeline):
    _runner_ok()
    run, store = pipeline
    model = ScriptedModel()
    job_id = run(model)
    job, report = _report(job_id)
    assert job.stage == "VERIFIED", (job.stage, report.state_reasons, job.error_json)
    assert report.verification_target == "AI-synthesized application (Stage 4 output)"
    assert "scripted-test-double" in report.verification_target_description
    assert report.verification_summary.unexpected_divergences == 0 and report.repair_history == []
    assert report.business_rules, "DNA from stage 2 is in the report"
    assert report.verification_summary.is_complete_equivalence_claimed is False
    # The synthesized application itself was built and exercised in the sandbox.
    assert report.application_checks and all(c["ok"] for c in report.application_checks), report.application_checks
    # Traceability chain is complete: rule -> requirement -> implementation -> tests, and statuses moved off PENDING.
    links = report.traceability_map.links
    assert all(l.requirement_ids for l in links.values())
    assert any(p.startswith("app/core/") for l in links.values() for p in l.implementation_paths)
    assert any(l.verification_test_ids for l in links.values())
    assert {r.verification_status.value for r in report.business_rules} <= {"VERIFIED", "PENDING"}
    assert any(r.verification_status.value == "VERIFIED" for r in report.business_rules)
    # The verified directory is the synthesized one, not a fixture.
    generated = Path(settings.jobs_root) / job_id / "generated" / "app" / "core" / "pricing.py"
    assert generated.is_file() and DEFECT_OLD in generated.read_text()
    # Untrusted legacy source reached the model only inside data-only tags.
    assert all("<source_data" in p for p in model.sent_to_model if "LEGACY SOURCE" in p)


def test_model_division_mistake_is_detected_in_generated_code_and_repaired(pipeline):
    _runner_ok()
    run, store = pipeline
    model = ScriptedModel(defective_pricing=True)
    job_id = run(model)
    job, report = _report(job_id)
    assert report.verification_initial["unexpected_divergences"] > 0
    assert any(c["target_op"] == "calculate_discount" for c in report.counterexamples)
    accepted = [a for a in report.repair_history if not a.rejected]
    assert len(accepted) == 1 and DEFECT_OLD in accepted[0].patch_diff
    assert report.repair_summary["repair_model"].startswith("ai:scripted-test-double")
    assert report.verification_summary.unexpected_divergences == 0
    assert report.repair_summary["final_evaluation_divergences"] == 0
    assert job.stage == "VERIFIED"
    # The application checks describe the exported (repaired) code; the as-synthesized run is kept as evidence.
    assert report.application_checks_target == "after repair"
    assert report.application_checks and all(c["ok"] for c in report.application_checks)
    assert len(report.application_checks_as_synthesized) == len(report.application_checks)
    # After repair the rule that owned the defect is VERIFIED again (status reflects the final result).
    discount = next(r for r in report.business_rules if any("pricing.py" in e.file_path for e in r.source_evidence))
    assert discount.verification_status.value == "VERIFIED"
    # The AI never saw the held-out seed, and the repair prompt carried the evidence.
    assert model.patch_prompts and "<source_data" in model.patch_prompts[0]
    assert "20251031" not in model.patch_prompts[0] and "27150" not in model.patch_prompts[0]
    # Export contains the repaired application and passes its own manifest.
    from lazarus.pipeline.report import build_export
    with get_session() as s:
        results = {r.stage: r for r in JobStore(s).list_stage_results(job_id)}
    zf = zipfile.ZipFile(io.BytesIO(build_export(job, results, report)))
    assert DEFECT_OLD in zf.read("application/app/core/pricing.py").decode()
    assert DEFECT_NEW in zf.read("generated_before_repair/app/core/pricing.py").decode()
    assert not any("/home/" in zf.read(n).decode("utf-8", "ignore") for n in zf.namelist() if n.endswith(".json"))


def test_rejected_ai_patch_is_recorded_then_second_attempt_accepted(pipeline):
    _runner_ok()
    run, store = pipeline
    job_id = run(ScriptedModel(defective_pricing=True, bad_first_patch=True))
    _, report = _report(job_id)
    first, second = report.repair_history[0], report.repair_history[1]
    assert first.rejected and "still diverges" in first.rejection_reason
    assert not second.rejected and len(report.repair_history) == 2


def test_contract_violation_means_not_verified_and_says_why(pipeline, monkeypatch):
    _runner_ok()
    run, store = pipeline

    class Broken(ScriptedModel):
        async def complete_text(self, prompt, **kw):
            text = await super().complete_text(prompt, **kw)
            return text.replace("def calculate_discount(quantity, unit_price)", "def calculate_discount(q, p)") \
                if "as `app/core/pricing.py`" in prompt else text

    job_id = run(Broken())
    job, report = _report(job_id)
    assert job.stage == "PARTIALLY_VERIFIED" and not report.verification_performed
    assert "does not satisfy verification contract v1" in report.verification_summary.agreement_description
    assert "calculate_discount" in report.verification_summary.agreement_description


def test_ai_failure_fails_the_job_without_fabricating_results(pipeline):
    run, store = pipeline

    class Down(ScriptedModel):
        async def complete_json(self, prompt, **kw):
            raise RuntimeError("provider unavailable")

    job_id = run(Down())
    with get_session() as s:
        job = JobStore(s).get_job(job_id)
        assert job.stage == "FAILED"
        assert JobStore(s).get_stage_result(job_id, "EXTRACTING_DNA") is None
        assert JobStore(s).get_stage_result(job_id, "ENGINE") is None
    assert "DNA extraction failed" in job.error_json


def test_router_that_retypes_core_numbers_is_flagged_by_app_checks(pipeline):
    _runner_ok()
    run, store = pipeline
    job_id = run(ScriptedModel(coercing_router=True))
    job, report = _report(job_id)
    assert job.stage == "PARTIALLY_VERIFIED", (job.stage, report.state_reasons)
    failed = [c for c in report.application_checks if not c["ok"]]
    assert failed and any("generated tests" in c["name"].lower() for c in failed), report.application_checks
