"""Traceability links and per-rule verification status, derived from recorded facts."""
from __future__ import annotations

from datetime import datetime, timezone

from lazarus.engine.compare import CaseVerdict
from lazarus.engine.stage import rule_lookup_from_dna
from lazarus.engine.types import Case, Step
from lazarus.engine.verifier import _operation_results
from lazarus.models.common import ConfidenceLevel
from lazarus.models.dna import BusinessRule, RuleCategory, SoftwareDNA, SourceEvidence, VerificationStatus
from lazarus.models.specs import TraceabilityLink, TraceabilityMap
from lazarus.models.synthesis import GeneratedFile
from lazarus.models.verification import DivergenceClassification as DC, VerificationReport
from lazarus.pipeline.traceability import apply_statuses, link_implementations, rule_statuses
from lazarus.engine.compare import StepDiff


def _rule(rid, name, file, snippet):
    return BusinessRule(
        rule_id=rid, name=name, description=name, category=RuleCategory.BUSINESS_LOGIC, inputs=[], outputs=[],
        preconditions=[], postconditions=[], invariants=[], error_behavior=[],
        source_evidence=[SourceEvidence(file_path=file, line_start=1, line_end=9, snippet=snippet)],
        confidence=ConfidenceLevel.HIGH, verification_status=VerificationStatus.PENDING,
        unresolved_ambiguities=[], inference_basis="code_behavior")


DNA = SoftwareDNA(
    job_id="j", completed_at=datetime.now(timezone.utc), source_hash="h", database_entities=[],
    state_transitions=[], business_invariants=[], extraction_model="m", extraction_confidence=ConfidenceLevel.HIGH,
    business_rules=[_rule("BR-1", "Discount tiers", "pricing.py", "def calculate_discount(quantity, unit_price):"),
                    _rule("BR-2", "Order creation", "orders.py", "def create_order(product_id, quantity, unit_price):"),
                    _rule("BR-3", "Never exercised", "reports.py", "def monthly_totals():")])


def _tmap():
    return TraceabilityMap(job_id="j", generated_at=datetime.now(timezone.utc), links={
        r.rule_id: TraceabilityLink(rule_id=r.rule_id, requirement_ids=["REQ-1"], implementation_paths=[],
                                    verification_test_ids=[]) for r in DNA.business_rules})


def _file(path, rule_ids=()):
    return GeneratedFile(path=path, content="", file_type="endpoint", rule_ids=list(rule_ids))


def test_implementation_is_the_ported_module_of_the_evidence_file():
    files = [_file("app/core/pricing.py"), _file("app/core/orders.py"), _file("app/main.py", ["BR-1", "BR-2", "BR-3"])]
    links = link_implementations(_tmap(), DNA, files).links
    assert links["BR-1"].implementation_paths == ["app/core/pricing.py"]
    assert links["BR-2"].implementation_paths == ["app/core/orders.py"]
    # no ported module: fall back to files that declare the rule, never invent a path
    assert links["BR-3"].implementation_paths == ["app/main.py"]


def test_no_files_means_no_paths_rather_than_guesses():
    assert link_implementations(_tmap(), DNA, []).links["BR-1"].implementation_paths == []


def test_input_map_is_not_mutated():
    original = _tmap()
    link_implementations(original, DNA, [_file("app/core/pricing.py")])
    assert original.links["BR-1"].implementation_paths == []


def _case(*ops):
    return Case.generated("t", [Step(op=o, args={"n": i}) for i, o in enumerate(ops)])


def test_operation_results_blame_only_the_operation_that_diverged():
    seq = _case("create_order", "calculate_discount")
    ok = _case("create_order")
    bad = _case("calculate_discount")
    inconc = _case("get_product")
    verdicts = {
        seq.case_id: CaseVerdict(case_id=seq.case_id, classification=DC.UNEXPECTED_DIVERGENCE,
                                 diffs=[StepDiff(step_index=1, op="calculate_discount", fields=["return_value"])]),
        ok.case_id: CaseVerdict(case_id=ok.case_id, classification=None),
        bad.case_id: CaseVerdict(case_id=bad.case_id, classification=DC.UNEXPECTED_DIVERGENCE,
                                 diffs=[StepDiff(step_index=0, op="calculate_discount", fields=["return_value"])]),
        inconc.case_id: CaseVerdict(case_id=inconc.case_id, classification=DC.INCONCLUSIVE),
    }
    res = _operation_results([seq, ok, bad, inconc], verdicts)
    assert res["calculate_discount"] == {"cases": 2, "agreed": 0, "unexpected": 2, "inconclusive": 0}
    assert res["create_order"] == {"cases": 2, "agreed": 1, "unexpected": 0, "inconclusive": 0}
    assert res["get_product"] == {"cases": 1, "agreed": 0, "unexpected": 0, "inconclusive": 1}


def _report(results):
    return VerificationReport.model_construct(operation_results=results)


def test_rule_statuses_cover_all_four_outcomes():
    lookup = rule_lookup_from_dna(DNA)
    report = _report({"calculate_discount": {"cases": 5, "agreed": 3, "unexpected": 2, "inconclusive": 0},
                      "create_order": {"cases": 4, "agreed": 4, "unexpected": 0, "inconclusive": 0}})
    st = rule_statuses(DNA, report, lookup)
    assert st == {"BR-1": VerificationStatus.DIVERGENT, "BR-2": VerificationStatus.VERIFIED,
                  "BR-3": VerificationStatus.PENDING}
    only_inconclusive = _report({"create_order": {"cases": 2, "agreed": 0, "unexpected": 0, "inconclusive": 2}})
    assert rule_statuses(DNA, only_inconclusive, lookup)["BR-2"] == VerificationStatus.INCONCLUSIVE


def test_divergence_wins_over_agreement_and_apply_does_not_mutate_input():
    lookup = rule_lookup_from_dna(DNA)
    st = rule_statuses(DNA, _report({"calculate_discount": {"cases": 9, "agreed": 8, "unexpected": 1,
                                                            "inconclusive": 0}}), lookup)
    assert st["BR-1"] == VerificationStatus.DIVERGENT
    updated = apply_statuses(DNA, st)
    assert updated.business_rules[0].verification_status == VerificationStatus.DIVERGENT
    assert DNA.business_rules[0].verification_status == VerificationStatus.PENDING
