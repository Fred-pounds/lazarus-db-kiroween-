"""Docker-backed engine tests (marker: integration).

Skipped when Docker is unavailable. On hosts that cannot enforce
no-new-privileges (e.g. snap-packaged Docker) they are skipped unless
LAZARUS_SANDBOX_ALLOW_NO_NNP=1 is set explicitly; the runner then records
the missing control in every report.
"""
from __future__ import annotations

import json
import shutil
import textwrap
from pathlib import Path

import pytest
from types import SimpleNamespace

from lazarus.engine.baseline import sha256_tree
from lazarus.engine.runner import DockerSandboxRunner, SandboxError
from lazarus.engine.stage import run_engine
from lazarus.engine.targets import get_target
from lazarus.engine.types import Case, Step

pytestmark = pytest.mark.integration


@pytest.fixture(scope="module")
def runner():
    target = get_target("inventory-orders")
    r = DockerSandboxRunner(target.fixture_db_dir)
    try:
        r._docker()
    except SandboxError as exc:
        pytest.skip(str(exc)[:200])
    return r


PROBE = {
    "db.py": "DB_PATH = None\n",
    "pricing.py": "",
    "inventory.py": '''
        import os, socket, time
        def get_product(product_id):
            try:
                socket.create_connection(("1.1.1.1", 53), timeout=3)
                return "connected"
            except Exception as exc:
                return "blocked:" + type(exc).__name__
        def get_all_products():
            return {"uid": os.getuid(), "env": dict(os.environ)}
        def update_stock(product_id, delta_qty):
            time.sleep(delta_qty)
            return "woke"
        def add_product(name, unit_price, stock_qty, description=""):
            return len(bytearray(stock_qty * 1024 * 1024))
    ''',
    "orders.py": '''
        import os
        def list_orders():
            try:
                open("/source/written.txt", "w").write("x")
                return "writable"
            except Exception as exc:
                return "readonly:" + type(exc).__name__
        def get_order(order_id):
            return [os.path.exists(p) for p in ("/var/run/docker.sock", "/run/docker.sock")]
    ''',
}


@pytest.fixture
def probe_dir(tmp_path):
    for name, body in PROBE.items():
        (tmp_path / name).write_text(textwrap.dedent(body))
    return tmp_path


def _one(runner, src, op, **args):
    case = Case.generated("probe", [Step(op=op, args=args)])
    return runner.run("modern", str(src), [case])[case.case_id]


class TestSandboxControls:
    def test_network_is_disabled(self, runner, probe_dir):
        assert _one(runner, probe_dir, "get_product", product_id=1).steps[0].return_value.startswith("blocked:")

    def test_runs_as_non_root_without_host_secrets(self, runner, probe_dir, monkeypatch):
        monkeypatch.setenv("LAZARUS_AI_API_KEY", "sk-test-should-not-leak")
        out = _one(runner, probe_dir, "get_all_products").steps[0].return_value
        assert out["uid"] == 1001
        assert not any(k.startswith("LAZARUS") for k in out["env"])
        assert not any("sk-test-should-not-leak" in v for v in out["env"].values())

    def test_source_mount_is_read_only_and_no_docker_socket(self, runner, probe_dir):
        assert _one(runner, probe_dir, "list_orders").steps[0].return_value.startswith("readonly:")
        assert _one(runner, probe_dir, "get_order", order_id=1).steps[0].return_value == [False, False]
        assert not (probe_dir / "written.txt").exists()

    def test_per_case_timeout(self, runner, probe_dir):
        step = _one(runner, probe_dir, "update_stock", product_id=1, delta_qty=30).steps[0]
        assert step.timed_out and step.exception_type == "CaseTimeout"

    def test_memory_limit(self, runner, probe_dir):
        res = _one(runner, probe_dir, "add_product", name="x", unit_price=1.0, stock_qty=600)
        assert (res.unavailable_reason and ("OOM" in res.unavailable_reason or "137" in res.unavailable_reason)) \
            or res.steps[0].exception_type == "MemoryError"

    def test_legacy_runtime_is_python27_with_py2_division(self, runner):
        target = get_target("inventory-orders")
        case = Case.generated("probe", [Step(op="calculate_discount", args={"quantity": 25, "unit_price": 1.99})])
        legacy = runner.run("legacy", target.legacy_dir, [case])[case.case_id].steps[0]
        assert legacy.return_value == [10, 45] and isinstance(legacy.return_value[1], int)


class TestEndToEnd:
    def test_correct_port_has_no_unexpected_divergence(self, runner, tmp_path):
        result = run_engine(get_target("inventory-orders"), tmp_path / "w", per_operation=15)
        r = result.final_report
        assert r.unexpected_divergences == 0 and r.inconclusive == 0 and r.total_examples > 250
        assert r.intentional_improvements > 0          # SEC-001 cases are exercised, not skipped
        assert result.repair is None

    def test_seeded_defect_is_detected_minimized_and_repaired(self, runner, tmp_path):
        target = get_target("inventory-orders-defective")
        before = sha256_tree(target.modern_dir)
        result = run_engine(target, tmp_path / "w", per_operation=15)
        assert result.is_controlled_demonstration and "Seeded Defect" in result.label
        assert result.initial_report.unexpected_divergences > 0
        ops = {d.target_op for d in result.divergences}
        assert "calculate_discount" in ops
        for d in result.divergences:
            saved = json.loads(Path(d.regression_file).read_text())
            assert saved["case"]["case_id"] == d.minimized_case.case_id and saved["legacy_result"]["steps"]
        accepted = [a for a in result.repair.attempts if not a.rejected]
        assert len(accepted) == 1 and "// 100" in accepted[0].patch_diff
        assert len(result.repair.attempts) <= 3 * len(result.divergences)
        assert result.repair.baseline_integrity_verified and result.repair.final_evaluation_divergences == 0
        assert result.final_report.unexpected_divergences == 0
        assert result.final_report.baseline_hash == result.initial_report.baseline_hash
        assert sha256_tree(target.modern_dir) == before, "original defective fixture must not be modified"


class _RecordingStore:
    def __init__(self):
        self.stages, self.results = [], {}

    def update_job_stage(self, job_id, stage, error=None):
        self.stages.append(str(getattr(stage, "value", stage)))

    def save_stage_result(self, job_id, stage, status, artifact_json=None):
        self.results[stage] = (status, artifact_json)

    def get_stage_result(self, job_id, stage):
        if stage not in self.results:
            return None
        status, artifact_json = self.results[stage]
        return SimpleNamespace(stage=stage, status=status, artifact_json=artifact_json)


async def test_executor_runs_stage5_and_stage6_for_demo_sample(runner, tmp_path, monkeypatch):
    from types import SimpleNamespace

    from lazarus.config import settings
    from lazarus.models.specs import TraceabilityMap
    from lazarus.pipeline.executor import PipelineExecutor, get_emitter

    monkeypatch.setattr(settings, "jobs_root", str(tmp_path))
    store = _RecordingStore()
    job = SimpleNamespace(source_type="sample", sample_id="inventory-orders-defective",
                          execution_mode="DETERMINISTIC")
    specs = SimpleNamespace(traceability_map=TraceabilityMap(job_id="j1", links={}, generated_at="2025-01-01T00:00:00Z"))
    emitter = get_emitter("j1")
    queue = emitter.subscribe()
    await PipelineExecutor(store)._verify_and_repair(job, "j1", None, specs, None, emitter)

    assert store.stages[0] == "VERIFYING" and "REPAIRING" in store.stages
    assert store.stages[-1] in ("VERIFIED", "PARTIALLY_VERIFIED")
    assert {"VERIFYING", "REPAIRING", "ENGINE", "TRACEABILITY"} <= set(store.results)
    events = []
    while not queue.empty():
        events.append(json.loads(queue.get_nowait()[1]))   # queue items are (sequence, json)
    assert any(e["stage"] == "REPAIRING" for e in events)
    assert events[-1]["event_type"] == "STAGE_COMPLETE" and "0 unexpected" in events[-1]["message"]


async def test_executor_skips_dynamic_verification_for_unapproved_input(tmp_path):
    from types import SimpleNamespace

    from lazarus.pipeline.executor import PipelineExecutor, get_emitter

    store = _RecordingStore()
    job = SimpleNamespace(source_type="paste", sample_id=None, execution_mode="LIVE")
    await PipelineExecutor(store)._verify_and_repair(job, "j2", None, None, None, get_emitter("j2"))
    assert store.stages == ["VERIFYING", "PARTIALLY_VERIFIED"]
    status, payload = store.results["VERIFYING"]
    assert status == "skipped" and "restricted to approved sample applications" in json.loads(payload)["reason"]
