"""Stages 5 and 6 as one synchronous unit of work.

Runs in a worker thread (blocking Docker calls). Used by the pipeline executor
and by the CLI. Writes every artifact under <work_dir>; returns paths and the
final pipeline state. Never edits the baseline, counterexamples or the
original modern target.
"""
from __future__ import annotations

import json
import shutil
from pathlib import Path
from typing import Callable, Literal, Optional

from pydantic import BaseModel, Field

from lazarus.engine.baseline import sha256_tree
from lazarus.engine.invariants import InvariantSummary
from lazarus.engine.proposers import DivisionRuleProposer, Proposer
from lazarus.engine.repair import RepairLoop
from lazarus.engine.runner import DockerSandboxRunner
from lazarus.engine.targets import VerificationTarget
from lazarus.engine.verifier import DifferentialVerifier, DivergenceRecord
from lazarus.models.dna import SoftwareDNA
from lazarus.models.repair import RepairReport
from lazarus.models.specs import TraceabilityMap
from lazarus.models.verification import VerificationReport

FINAL_EVALUATION_SEED_OFFSET = 7_919  # held-out seed = search seed + offset; never passed to proposers
Event = Callable[[str, str, int, Optional[int]], None]   # (phase, message, completed, total)


class EngineResult(BaseModel):
    target_id: str
    is_controlled_demonstration: bool
    label: str
    modern_dir: str = ""
    modern_description: str = ""
    final_state: Literal["VERIFIED", "PARTIALLY_VERIFIED"]
    state_reasons: list[str]
    initial_report: VerificationReport
    final_report: VerificationReport
    divergences: list[DivergenceRecord] = Field(default_factory=list)
    invariants: list[InvariantSummary] = Field(default_factory=list)
    repair: Optional[RepairReport] = None
    proposer: Optional[str] = None
    repaired_dir: Optional[str] = None
    artifact_hashes: dict[str, str] = Field(default_factory=dict)


def rule_lookup_from_dna(dna: Optional[SoftwareDNA]) -> Callable[[str], Optional[str]]:
    """Map an operation name to the business rule whose evidence mentions it."""
    def lookup(op: str) -> Optional[str]:
        if dna is None:
            return None
        for rule in dna.business_rules:
            haystack = " ".join([rule.name, rule.description] + [e.snippet for e in rule.source_evidence])
            if "def %s(" % op in haystack or op in haystack:
                return rule.rule_id
        return None
    return lookup


def _state(report: VerificationReport, repair: Optional[RepairReport]) -> tuple[str, list[str]]:
    reasons = []
    if report.unexpected_divergences:
        reasons.append("%d unexpected divergence(s) remain" % report.unexpected_divergences)
    if report.inconclusive:
        reasons.append("%d inconclusive case(s)" % report.inconclusive)
    if report.operations_untested:
        reasons.append("untested operations: %s" % ", ".join(report.operations_untested))
    if report.budget_exhausted:
        reasons.append("time budget exhausted before all planned cases ran")
    if repair is not None:
        if repair.protocol_violations:
            reasons.append("repair protocol violation(s): %s" % "; ".join(repair.protocol_violations))
        if repair.final_evaluation_divergences or repair.final_evaluation_inconclusive:
            reasons.append("held-out evaluation: %d unexpected, %d inconclusive" % (
                repair.final_evaluation_divergences, repair.final_evaluation_inconclusive))
    return ("PARTIALLY_VERIFIED" if reasons else "VERIFIED"), reasons


def run_engine(target: VerificationTarget, work_dir: str | Path, *, mode: str = "quick", seed: int = 20251031,
               per_operation: Optional[int] = None, proposer: Optional[Proposer] = None, max_attempts: int = 3,
               dna: Optional[SoftwareDNA] = None, traceability: Optional[TraceabilityMap] = None,
               emit: Optional[Event] = None, runner: Optional[DockerSandboxRunner] = None) -> EngineResult:
    emit = emit or (lambda phase, msg, done, total: None)
    owns_runner = runner is None
    runner = runner or DockerSandboxRunner(target.fixture_db_dir, modern_runtime=target.modern_runtime)
    try:
        return _run(target, Path(work_dir), runner, mode, seed, per_operation, proposer, max_attempts,
                    dna, traceability, emit)
    finally:
        if owns_runner:
            runner.close()


def _run(target, work, runner, mode, seed, per_operation, proposer, max_attempts, dna, traceability,
         emit) -> EngineResult:
    lookup = rule_lookup_from_dna(dna)
    rules = {r.rule_id: r for r in (dna.business_rules if dna else [])}
    verifier = DifferentialVerifier(runner, target, work, rule_lookup=lookup, environment=runner.environment,
                                    progress=lambda d, t, m: emit("VERIFYING", m, d, t or None))
    emit("VERIFYING", "building cases and executing legacy (CPython 2.7) and modern (CPython 3.11)", 0, None)
    first = verifier.verify(mode=mode, seed=seed, per_operation=per_operation)
    (work / "verification_initial.json").write_text(first.report.model_dump_json(indent=2))
    emit("VERIFYING", "%d cases: %d agreed, %d unexpected, %d intentional security changes, %d inconclusive" % (
        first.report.total_examples, first.report.agreed, first.report.unexpected_divergences,
        first.report.intentional_improvements, first.report.inconclusive),
        first.report.total_examples, first.report.total_examples)

    repair_report, repaired_dir, final = None, None, first
    proposer = proposer or DivisionRuleProposer()
    if first.divergences:
        loop = RepairLoop(
            verifier, proposer, max_attempts=max_attempts,
            rule_details=lambda rid: rules[rid].model_dump(mode="json") if rid in rules else None,
            requirement_ids=lambda rid: (traceability.links[rid].requirement_ids
                                         if traceability and rid in traceability.links else []),
            progress=lambda m: emit("REPAIRING", m, 0, None))
        emit("REPAIRING", "%d minimized counterexample(s); proposer: %s" % (len(first.divergences), proposer.name), 0, None)
        outcome = loop.run(first, target.modern_dir, first.report.baseline_hash,
                           final_evaluation_seed=seed + FINAL_EVALUATION_SEED_OFFSET)
        repair_report = outcome.report
        (work / "repair_report.json").write_text(repair_report.model_dump_json(indent=2))
        if outcome.repaired_dir:
            repaired_dir = str(work / "repaired")
            shutil.copytree(outcome.repaired_dir, repaired_dir, dirs_exist_ok=True,
                            ignore=shutil.ignore_patterns("__pycache__"))
            emit("VERIFYING", "re-verifying repaired implementation against the sealed baseline", 0, None)
            final = verifier.verify(modern_dir=repaired_dir, baseline_hash=first.report.baseline_hash,
                                    minimize_divergences=False)
    (work / "verification_final.json").write_text(final.report.model_dump_json(indent=2))

    state, reasons = _state(final.report, repair_report)
    reasons.append("Modern target is %s" % target.modern_description)
    hashes = {"legacy_source": sha256_tree(target.legacy_dir), "modern_target": sha256_tree(target.modern_dir),
              "baseline.json": first.report.baseline_hash}
    if repaired_dir:
        hashes["repaired"] = sha256_tree(repaired_dir)
    result = EngineResult(
        target_id=target.target_id, is_controlled_demonstration=target.is_controlled_demonstration,
        label=target.label, modern_dir=target.modern_dir, modern_description=target.modern_description,
        final_state=state, state_reasons=reasons, initial_report=first.report,
        final_report=final.report, divergences=first.divergences, invariants=final.invariants,
        repair=repair_report, proposer=proposer.name if repair_report else None, repaired_dir=repaired_dir,
        artifact_hashes=hashes)
    (work / "engine_result.json").write_text(result.model_dump_json(indent=2))
    return result


def annotate_traceability(traceability: TraceabilityMap, result: EngineResult) -> TraceabilityMap:
    """Attach verification evidence (test ids, regression files) to the rules they exercised."""
    updated = traceability.model_copy(deep=True)
    for case in result.final_report.test_cases:
        rid = case.associated_rule_id
        if rid and rid in updated.links and case.test_id not in updated.links[rid].verification_test_ids:
            updated.links[rid].verification_test_ids.append(case.test_id)
    for d in result.divergences:
        rid = d.associated_rule_id
        if rid and rid in updated.links:
            ids = updated.links[rid].verification_test_ids
            for tid in (d.minimized_case.case_id, Path(d.regression_file).name):
                if tid not in ids:
                    ids.append(tid)
    return updated


def summary_line(result: EngineResult) -> str:
    r = result.final_report
    return json.dumps({"state": result.final_state, "cases": r.total_examples, "agreed": r.agreed,
                       "unexpected": r.unexpected_divergences, "security": r.intentional_improvements,
                       "inconclusive": r.inconclusive})
