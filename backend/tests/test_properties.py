"""Property-based tests for the eight correctness properties in design.md section 11.

Deterministic: derandomized Hypothesis, no Docker. Each class names the property it checks."""
from __future__ import annotations

import asyncio
import io
import uuid
import zipfile
from datetime import datetime, timezone
from pathlib import Path
from unittest.mock import AsyncMock, MagicMock

import pytest
from hypothesis import HealthCheck, assume, given, settings, strategies as st

from lazarus.engine.baseline import BaselineIntegrityError, BaselineStore
from lazarus.engine.compare import Policy, compare_case
from lazarus.engine.targets import FIXTURES
from lazarus.engine.types import Case, CaseResult, Step, StepResult
from lazarus.models.verification import DivergenceClassification as DC
from lazarus.pipeline.ingestion import ArchiveValidator, SourceBundleBuilder, unsafe_member_name

PROFILE = dict(derandomize=True, deadline=None, database=None,
               suppress_health_check=[HealthCheck.function_scoped_fixture, HealthCheck.too_slow])
POLICY = Policy.load(FIXTURES / "differential" / "inventory-orders" / "policy.json")

# ---- P1 / P2: archive extraction never escapes the job root; validation rejects up front ----
segment = st.sampled_from(["a", "b", "src", "x.py", "..", ".", "...", "C:", "", "dir name", "é", "%2e%2e", "~"])
member_name = st.tuples(st.lists(segment, min_size=1, max_size=5), st.sampled_from(["/", "\\"]),
                        st.booleans()).map(lambda t: ("/" if t[2] else "") + t[1].join(t[0]) + ".py")


def _zip(names: list[str]) -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as zf:
        for n in names:
            info = zipfile.ZipInfo(n)
            info.compress_type = zipfile.ZIP_DEFLATED
            zf.writestr(info, b"x = 1\n")
    return buf.getvalue()


class TestP1P2Archives:
    @settings(max_examples=150, **PROFILE)
    @given(names=st.lists(member_name, min_size=1, max_size=6))
    def test_accepted_archives_contain_only_confined_relative_paths(self, names, tmp_path):
        data = _zip(names)
        errors = ArchiveValidator().validate(data, tmp_path)
        for f in SourceBundleBuilder().from_archive(data, "j", tmp_path).files:   # P1 even if validation is skipped
            parts = f.path.replace("\\", "/").split("/")
            assert ".." not in parts and not f.path.startswith(("/", "\\")) and f.path[1:2] != ":", f.path
        if not errors:                                                            # P2: accepted => all names safe
            assert all(unsafe_member_name(n) is None for n in zipfile.ZipFile(io.BytesIO(data)).namelist())

    @settings(max_examples=120, **PROFILE)
    @given(names=st.lists(member_name, min_size=1, max_size=5), position=st.integers(0, 4),
           hostile=st.sampled_from(["../evil.py", "a/../../evil.py", "/etc/evil.py", "C:/evil.py", "..\\evil.py"]))
    def test_one_hostile_member_rejects_the_whole_archive(self, names, position, hostile, tmp_path):
        names = list(names)
        names.insert(min(position, len(names)), hostile)
        assert ArchiveValidator().validate(_zip(names), tmp_path), "hostile member %r accepted" % hostile


# ---- P3: rule IDs are stable for identical source and change when the source changes ----
from lazarus.models.common import ConfidenceLevel  # noqa: E402
from lazarus.models.dna import BusinessRule, RuleCategory, SoftwareDNA, SourceEvidence, VerificationStatus  # noqa: E402
from lazarus.models.source import DetectedLanguage, SourceBundle, SourceFile  # noqa: E402
from lazarus.pipeline.dna import _assign_rule_ids  # noqa: E402


def _rules(files: list[str]) -> list[BusinessRule]:
    return [BusinessRule(
        rule_id="PLACEHOLDER", name="r%d" % i, description="d", category=RuleCategory.BUSINESS_LOGIC, inputs=[], outputs=[],
        preconditions=[], postconditions=[], invariants=[], error_behavior=[],
        source_evidence=[SourceEvidence(file_path=f, line_start=1, line_end=2, snippet="s")],
        confidence=ConfidenceLevel.HIGH, verification_status=VerificationStatus.PENDING, unresolved_ambiguities=[],
        inference_basis="code_behavior") for i, f in enumerate(files)]


def _bundle(contents: dict[str, str]) -> SourceBundle:
    files = [SourceFile(path=p, content=c, size_bytes=len(c), language=DetectedLanguage.PYTHON3) for p, c in contents.items()]
    return SourceBundle(job_id="j", root_hash="root", file_count=len(files), files=files,
                        detected_primary_language=DetectedLanguage.PYTHON3)


class TestP3RuleIds:
    @settings(max_examples=120, **PROFILE)
    @given(st.dictionaries(st.sampled_from(["a.py", "b.py", "c.py"]), st.text(min_size=1, max_size=40), min_size=1),
           st.lists(st.sampled_from(["a.py", "b.py", "c.py"]), min_size=1, max_size=8))
    def test_same_source_same_ids_and_ids_are_unique(self, files, evidence):
        evidence = [f for f in evidence if f in files]
        assume(evidence)
        first = [r.rule_id for r in _assign_rule_ids(_rules(evidence), _bundle(files))]
        second = [r.rule_id for r in _assign_rule_ids(_rules(evidence), _bundle(files))]
        assert first == second and len(set(first)) == len(first)

    @settings(max_examples=120, **PROFILE)
    @given(st.text(min_size=1, max_size=40), st.text(min_size=1, max_size=40))
    def test_changed_content_changes_the_id(self, before, after):
        assume(before != after)
        a = _assign_rule_ids(_rules(["a.py"]), _bundle({"a.py": before}))[0].rule_id
        b = _assign_rule_ids(_rules(["a.py"]), _bundle({"a.py": after}))[0].rule_id
        assert a != b


# ---- P4: the sealed baseline hash never changes silently ----
class TestP4Baseline:
    @settings(max_examples=60, **PROFILE)
    @given(label=st.text(max_size=30), seed=st.integers(0, 10_000), data=st.data())
    def test_any_single_byte_change_is_detected(self, label, seed, data, tmp_path):
        case = Case.generated("p", [Step(op="round_currency", args={"amount": seed / 100})])
        store = BaselineStore(tmp_path / ("b%s.json" % uuid.uuid4().hex))
        digest = store.write([case], {case.case_id: CaseResult(case_id=case.case_id)}, {"label": label})
        assert store.read(digest)[0][0].case_id == case.case_id          # untouched: always readable
        raw = bytearray(store.path.read_bytes())
        index = data.draw(st.integers(0, len(raw) - 1))
        raw[index] = (raw[index] + data.draw(st.integers(1, 255))) % 256
        store.path.chmod(0o644)
        store.path.write_bytes(bytes(raw))
        with pytest.raises(BaselineIntegrityError):
            store.read(digest)

    @settings(max_examples=20, **PROFILE)
    @given(n=st.integers(0, 1000))
    def test_a_second_write_never_replaces_the_baseline(self, n, tmp_path):
        store = BaselineStore(tmp_path / ("b%s.json" % uuid.uuid4().hex))
        store.write([], {}, {"n": n})
        with pytest.raises(BaselineIntegrityError):
            store.write([], {}, {"n": n + 1})


# ---- P5: accepted repairs never reduce the set of agreeing cases ----
from lazarus.engine.proposers import Patch  # noqa: E402
from lazarus.engine.repair import RepairLoop  # noqa: E402
from lazarus.engine.verifier import DifferentialVerifier  # noqa: E402
from tests.test_engine_unit import FIX, FakeRunner, ScriptedProposer, pricing_target  # noqa: E402,F401

POOL = [
    FIX,
    Patch(file="pricing.py", search="elif quantity < 25:", replace="elif quantity < 24:", rationale="moves a tier edge"),
    Patch(file="pricing.py", search="if quantity < 10:", replace="if quantity < 11:", rationale="moves another edge"),
    Patch(file="pricing.py", search="no such text anywhere", replace="x", rationale="not found"),
    Patch(file="test_pricing.py", search="x", replace="y", rationale="tests are off limits"),
    Patch(file="pricing.py", search="return 0", replace="return 0", rationale="no change"),
]


class TestP5RepairNonRegression:
    @settings(max_examples=14, **PROFILE)
    @given(picks=st.lists(st.integers(0, len(POOL) - 1), min_size=1, max_size=3))
    def test_every_accepted_patch_leaves_no_previously_agreeing_case_failing(self, picks, pricing_target, tmp_path):
        verifier = DifferentialVerifier(FakeRunner(), pricing_target, tmp_path / ("w" + uuid.uuid4().hex[:8]))
        outcome = verifier.verify(per_operation=6)
        assume(outcome.divergences)
        result = RepairLoop(verifier, ScriptedProposer([POOL[i] for i in picks])).run(
            outcome, pricing_target.modern_dir, outcome.report.baseline_hash, final_evaluation_seed=7)
        for attempt in result.report.attempts:
            if attempt.rejected:
                assert attempt.rejection_reason
            else:
                assert attempt.regressions_introduced == [] and attempt.target_test_passed
        loop = RepairLoop(verifier, ScriptedProposer([]))
        suite, legacy = loop._suite(outcome.report.baseline_hash)
        before, _ = loop._agreeing(suite, legacy, Path(pricing_target.modern_dir))
        if result.repaired_dir:
            after, _ = loop._agreeing(suite, legacy, Path(result.repaired_dir))
            assert before <= after, "an accepted repair broke previously agreeing cases"


# ---- P6: classification is deterministic, reflexive and type-strict ----
scalar = st.one_of(st.none(), st.booleans(), st.integers(-5, 5), st.floats(-5, 5, allow_nan=False), st.text(max_size=4))
value = st.recursive(scalar, lambda c: st.lists(c, max_size=3) | st.dictionaries(st.text(max_size=3), c, max_size=3), max_leaves=6)
step_result = st.builds(StepResult, return_value=value, exception_type=st.none() | st.sampled_from(["ValueError", "TypeError"]),
                        exception_message=st.none() | st.text(max_size=6), db_state=st.none() | st.just({"products": []}))


def _pair(a: StepResult, b: StepResult):
    case = Case.generated("p", [Step(op="calculate_discount", args={"quantity": 1, "unit_price": 1.0})])
    return case, CaseResult(case_id=case.case_id, steps=[a]), CaseResult(case_id=case.case_id, steps=[b])


class TestP6Classification:
    @settings(max_examples=200, **PROFILE)
    @given(step_result, step_result)
    def test_same_inputs_same_verdict(self, a, b):
        case, l, m = _pair(a, b)
        assert compare_case(case, l, m, POLICY) == compare_case(case, l, m, POLICY)

    @settings(max_examples=200, **PROFILE)
    @given(step_result)
    def test_identical_results_always_agree(self, a):
        case, l, m = _pair(a, a.model_copy(deep=True))
        assert compare_case(case, l, m, POLICY).agreed

    @settings(max_examples=100, **PROFILE)
    @given(st.integers(-1000, 1000))
    def test_int_versus_float_of_equal_value_is_never_agreement(self, n):
        case, l, m = _pair(StepResult(return_value=[10, n]), StepResult(return_value=[10, float(n)]))
        assert compare_case(case, l, m, POLICY).classification == DC.UNEXPECTED_DIVERGENCE

    @settings(max_examples=100, **PROFILE)
    @given(step_result, st.sampled_from(["timed_out", "unavailable", "short"]))
    def test_missing_or_timed_out_evidence_is_inconclusive_never_agreement(self, a, how):
        case = Case.generated("p", [Step(op="calculate_discount", args={})])
        ok = CaseResult(case_id=case.case_id, steps=[a])
        bad = {"timed_out": CaseResult(case_id=case.case_id, steps=[StepResult(timed_out=True)]),
               "unavailable": CaseResult(case_id=case.case_id, unavailable_reason="killed"),
               "short": CaseResult(case_id=case.case_id, steps=[])}[how]
        assert compare_case(case, ok, bad, POLICY).classification == DC.INCONCLUSIVE


# ---- P7: every business rule appears in the traceability map ----
from lazarus.models.synthesis import GeneratedFile  # noqa: E402
from lazarus.pipeline.specs import SpecReconstructor  # noqa: E402
from lazarus.pipeline.traceability import link_implementations  # noqa: E402


def _dna(ids: list[str]) -> SoftwareDNA:
    rules = _rules(["pricing.py"] * len(ids))
    for rule, rid in zip(rules, ids):
        rule.rule_id = rid
    return SoftwareDNA(job_id="j", completed_at=datetime.now(timezone.utc), source_hash="h", business_rules=rules,
                       database_entities=[], state_transitions=[], business_invariants=[], extraction_model="m",
                       extraction_confidence=ConfidenceLevel.HIGH)


class TestP7Traceability:
    @settings(max_examples=60, **PROFILE)
    @given(st.lists(st.from_regex(r"BR-[0-9a-f]{8}-[0-9]{4}", fullmatch=True), min_size=1, max_size=8, unique=True))
    def test_every_rule_is_a_key_of_the_map_and_linking_keeps_all_keys(self, ids):
        provider = MagicMock()
        provider.complete_text = AsyncMock(return_value="### REQ-001\n<!-- rule: %s -->\nThe system shall do x.\n" % ids[0])
        specs = asyncio.run(SpecReconstructor(provider).reconstruct(_dna(ids), "j"))
        assert set(specs.traceability_map.links) == set(ids)
        assert specs.traceability_map.links[ids[0]].requirement_ids == ["REQ-001"]
        files = [GeneratedFile(path="app/core/pricing.py", content="", file_type="endpoint", rule_ids=[])]
        assert set(link_implementations(specs.traceability_map, _dna(ids), files).links) == set(ids)


# ---- P8: the report never claims equivalence it cannot support ----
from lazarus.models.verification import VerificationReport  # noqa: E402
from lazarus.pipeline.report import build_report, render_markdown  # noqa: E402


def _results(total, agreed, unexpected, security, inconclusive, untested):
    final = VerificationReport.model_construct(
        job_id="j", completed_at=datetime.now(timezone.utc), mode="quick", random_seed=1, total_examples=total,
        agreed=agreed, unexpected_divergences=unexpected, intentional_improvements=security, approved_modernizations=0,
        inconclusive=inconclusive, test_cases=[], operations_tested=["a"], operations_untested=untested, baseline_hash="h",
        runtime_seconds=1.0, budget_exhausted=False, total_steps=total, input_categories={}, examples_per_operation={},
        operation_results={}, modern_target="t", scope_notes=[], environment={})
    engine = {"label": "Benchmark fixture", "initial_report": final.model_dump(mode="json"),
              "final_report": final.model_dump(mode="json"), "divergences": [], "invariants": [], "artifact_hashes": {},
              "repair": None, "final_state": "VERIFIED", "state_reasons": []}
    return {"ENGINE": MagicMock(stage="ENGINE", status="completed", artifact_json=json.dumps(engine, default=str))}


import json  # noqa: E402


class TestP8Honesty:
    @settings(max_examples=150, **PROFILE)
    @given(st.integers(1, 5000), st.integers(0, 50), st.integers(0, 50), st.integers(0, 50), st.lists(st.sampled_from(["x", "y"]), max_size=2))
    def test_equivalence_is_never_claimed_and_gaps_are_always_stated(self, total, unexpected, security, inconclusive, untested):
        agreed = max(total - unexpected - security - inconclusive, 0)
        job = MagicMock(job_id="j", execution_mode="DETERMINISTIC", stage="VERIFIED")
        report = build_report(job, _results(total, agreed, unexpected, security, inconclusive, untested))
        text = report.verification_summary.agreement_description + render_markdown(report)
        assert report.verification_summary.is_complete_equivalence_claimed is False
        assert "100%" not in text and "equivalent" not in text.lower() and "proof" in text.lower()
        assert "%d unexpected divergence" % unexpected in text
        if untested:
            assert "Untested operations" in text
        if unexpected or inconclusive or untested:
            assert report.verification_summary.unexpected_divergences == unexpected
