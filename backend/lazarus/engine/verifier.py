"""Stage 5: differential behavioural verification (Doppelgänger engine).

Flow: build the case set (hand-written known cases + boundary analysis +
seeded Hypothesis cases) -> execute legacy (pinned CPython 2.7) and modern in
the sandbox -> seal the legacy baseline -> compare deterministically ->
evaluate independent invariants -> minimize and persist counterexamples.
"""
from __future__ import annotations

import json
import re
import time
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path
from typing import Callable, Literal, Optional

from pydantic import BaseModel, Field

from lazarus.engine import generators
from lazarus.engine.baseline import BaselineStore, sha256_file, sha256_tree
from lazarus.engine.compare import CaseVerdict, Policy, compare_case, load_cases
from lazarus.engine.invariants import InvariantSummary, evaluate
from lazarus.engine.minimize import minimize, size
from lazarus.engine.targets import VerificationTarget
from lazarus.engine.types import Case, CaseResult, CaseRunner, StepResult
from lazarus.models.verification import (
    DivergenceClassification, ExecutionResult, TestCase, VerificationReport,
)

Mode = Literal["quick", "deep"]
BUDGETS = {"quick": 100, "deep": 1000}
BATCH = 200

ProgressFn = Callable[[int, int, str], None]
RuleLookup = Callable[[str], Optional[str]]


class DivergenceRecord(BaseModel):
    target_op: str
    original_case: Case
    minimized_case: Case
    legacy_step: StepResult
    modern_step: StepResult
    legacy_result: CaseResult
    verdict: CaseVerdict
    associated_rule_id: Optional[str] = None
    regression_file: str
    occurrences: int
    minimization_rounds: int


class VerificationOutcome(BaseModel):
    report: VerificationReport
    divergences: list[DivergenceRecord] = Field(default_factory=list)
    invariants: list[InvariantSummary] = Field(default_factory=list)
    verdicts: dict[str, CaseVerdict] = Field(default_factory=dict)


def _first_unexplained(verdict: CaseVerdict) -> Optional[int]:
    diff = next((d for d in verdict.diffs if d.approved_change_id is None), None)
    return diff.step_index if diff else None


def _exec(step: StepResult | None, duration: float) -> ExecutionResult:
    step = step or StepResult()
    return ExecutionResult(return_value=step.return_value, db_mutations=[], db_state=step.db_state,
                           exception_type=step.exception_type, exception_message=step.exception_message,
                           duration_ms=duration, timed_out=step.timed_out)


def _operation_results(cases: list[Case], verdicts: dict[str, CaseVerdict]) -> dict[str, dict[str, int]]:
    out: dict[str, dict[str, int]] = {}

    def tally(op: str) -> dict[str, int]:
        return out.setdefault(op, {"cases": 0, "agreed": 0, "unexpected": 0, "inconclusive": 0})

    for case in cases:
        v = verdicts[case.case_id]
        ops = {s.op for s in case.steps}
        if v.classification == DivergenceClassification.UNEXPECTED_DIVERGENCE:
            idx = _first_unexplained(v)
            culprit = case.steps[idx].op if idx is not None else None
            for op in ops:
                t = tally(op)
                t["cases"] += 1
                if op == culprit:
                    t["unexpected"] += 1
        elif v.classification == DivergenceClassification.INCONCLUSIVE:
            for op in ops:
                t = tally(op)
                t["cases"] += 1
                t["inconclusive"] += 1
        else:   # agreed, or differed only by an approved change
            for op in ops:
                t = tally(op)
                t["cases"] += 1
                t["agreed"] += 1
    return dict(sorted(out.items()))


def legacy_public_functions(legacy_dir: str) -> list[str]:
    names = set()
    for path in Path(legacy_dir).glob("*.py"):
        names.update(re.findall(r"^def ([a-z][a-zA-Z0-9_]*)\(", path.read_text(), flags=re.M))
    return sorted(names)


class DifferentialVerifier:
    def __init__(self, runner: CaseRunner, target: VerificationTarget, work_dir: str | Path,
                 rule_lookup: RuleLookup | None = None, progress: ProgressFn | None = None,
                 environment: dict[str, str] | None = None) -> None:
        self.runner = runner
        self.target = target
        self.work = Path(work_dir)
        self.work.mkdir(parents=True, exist_ok=True)
        self.policy = Policy.load(target.policy_path)
        self.rule_lookup = rule_lookup or (lambda op: None)
        self.progress = progress or (lambda done, total, msg: None)
        self.environment = environment if environment is not None else {}
        self.baseline = BaselineStore(self.work / "baseline.json")
        self.regressions_dir = self.work / "regressions"

    # ------------------------------------------------------------------
    def build_cases(self, mode: Mode, seed: int, per_operation: int | None = None) -> list[Case]:
        n = per_operation if per_operation is not None else BUDGETS[mode]
        known = load_cases(self.target.cases_path)
        merged: dict[str, Case] = {}
        for case in known + generators.boundary_cases() + generators.generated_cases(n, seed):
            merged.setdefault(case.case_id, case)
        return list(merged.values())

    def regression_cases(self) -> list[tuple[Case, CaseResult]]:
        out = []
        for path in sorted(self.regressions_dir.glob("regression_*.json")):
            raw = json.loads(path.read_text())
            out.append((Case(**raw["case"]), CaseResult(**raw["legacy_result"])))
        return out

    # ------------------------------------------------------------------
    def verify(self, modern_dir: str | None = None, mode: Mode = "quick", seed: int = 20251031,
               budget_s: float | None = None, per_operation: int | None = None,
               minimize_divergences: bool = True, baseline_hash: str | None = None) -> VerificationOutcome:
        """First call seals a new baseline. Later calls (re-verification after
        repair) must pass the sealed hash; the baseline is re-read, never re-run."""
        modern_dir = modern_dir or self.target.modern_dir
        started = time.monotonic()
        budget_s = budget_s if budget_s is not None else (60.0 if mode == "quick" else 300.0)
        budget_exhausted = False

        if self.baseline.path.exists():
            if baseline_hash is None:
                raise ValueError("a sealed baseline exists; pass its hash to re-verify against it")
            cases, legacy = self.baseline.read(baseline_hash)
            modern = self._run_batched("modern", modern_dir, cases, started, budget_s)
            budget_exhausted = len(modern) < len(cases)
        else:
            planned = self.build_cases(mode, seed, per_operation)
            legacy, modern = {}, {}
            for i in range(0, len(planned), BATCH):
                if time.monotonic() - started > budget_s:
                    budget_exhausted = True
                    break
                chunk = planned[i:i + BATCH]
                legacy.update(self.runner.run("legacy", self.target.legacy_dir, chunk))
                modern.update(self.runner.run("modern", modern_dir, chunk))
                self.progress(len(modern), len(planned),
                              "executed %d/%d cases on both runtimes" % (len(modern), len(planned)))
            cases = [c for c in planned if c.case_id in legacy]
            baseline_hash = self.baseline.write(cases, legacy, {
                "target": self.target.target_id, "legacy_dir_sha256": sha256_tree(self.target.legacy_dir),
                "seed": seed, "mode": mode, "created_at": datetime.now(timezone.utc).isoformat(),
            })

        executed = [c for c in cases if c.case_id in modern]
        # Regression counterexamples always run, using their stored legacy result.
        for case, legacy_result in self.regression_cases():
            if case.case_id not in legacy:
                legacy[case.case_id] = legacy_result
                executed.append(case)
        missing = [c for c in executed if c.case_id not in modern]
        if missing:
            modern.update(self.runner.run("modern", modern_dir, missing))

        verdicts = {c.case_id: compare_case(c, legacy[c.case_id], modern[c.case_id], self.policy) for c in executed}
        divergences = self._divergences(executed, verdicts, legacy, modern, modern_dir) if minimize_divergences else []
        invariants = evaluate(executed, legacy, modern)
        report = self._report(executed, verdicts, legacy, modern, mode, seed, baseline_hash,
                              time.monotonic() - started, budget_exhausted, modern_dir)
        return VerificationOutcome(report=report, divergences=divergences, invariants=invariants, verdicts=verdicts)

    def _run_batched(self, side: str, source: str, cases: list[Case], started: float, budget_s: float) -> dict[str, CaseResult]:
        out: dict[str, CaseResult] = {}
        for i in range(0, len(cases), BATCH):
            if time.monotonic() - started > budget_s:
                break
            out.update(self.runner.run(side, source, cases[i:i + BATCH]))
            self.progress(len(out), len(cases), "re-executed %d/%d cases on %s runtime" % (len(out), len(cases), side))
        return out

    # ------------------------------------------------------------------
    def _divergences(self, cases: list[Case], verdicts: dict[str, CaseVerdict], legacy: dict[str, CaseResult],
                     modern: dict[str, CaseResult], modern_dir: str) -> list[DivergenceRecord]:
        by_op: dict[str, list[Case]] = {}
        for case in cases:
            v = verdicts[case.case_id]
            if v.classification == DivergenceClassification.UNEXPECTED_DIVERGENCE:
                by_op.setdefault(case.steps[_first_unexplained(v)].op, []).append(case)
        records = []
        existing = {c.case_id for c, _ in self.regression_cases()}
        for op, group in sorted(by_op.items()):
            smallest = min(group, key=size)
            self.progress(0, 0, "minimizing counterexample for %s (%d divergent cases)" % (op, len(group)))
            result = minimize(smallest, op, self.runner, self.target.legacy_dir, modern_dir, self.policy)
            mini = result.minimized
            lres = self.runner.run("legacy", self.target.legacy_dir, [mini])[mini.case_id]
            mres = self.runner.run("modern", modern_dir, [mini])[mini.case_id]
            verdict = compare_case(mini, lres, mres, self.policy)
            idx = _first_unexplained(verdict)
            if idx is None:  # minimizer guarantees divergence; fall back to the original if not
                mini, lres, mres = smallest, legacy[smallest.case_id], modern[smallest.case_id]
                verdict = verdicts[smallest.case_id]
                idx = _first_unexplained(verdict) or 0
            rule_id = self.rule_lookup(op)
            path = self._save_regression(mini, lres, mres, verdict, op, rule_id, existing)
            records.append(DivergenceRecord(
                target_op=op, original_case=smallest, minimized_case=mini,
                legacy_step=lres.steps[idx], modern_step=mres.steps[idx], legacy_result=lres, verdict=verdict,
                associated_rule_id=rule_id, regression_file=str(path), occurrences=len(group),
                minimization_rounds=result.rounds))
        return records

    def _save_regression(self, case: Case, lres: CaseResult, mres: CaseResult, verdict: CaseVerdict,
                         op: str, rule_id: str | None, existing: set[str]) -> Path:
        self.regressions_dir.mkdir(parents=True, exist_ok=True)
        if case.case_id in existing:
            return next(p for p in self.regressions_dir.glob("regression_*.json")
                        if json.loads(p.read_text())["case"]["case_id"] == case.case_id)
        stem = re.sub(r"[^A-Za-z0-9_-]", "_", rule_id or op)
        seq = len(list(self.regressions_dir.glob("regression_%s_*.json" % stem))) + 1
        path = self.regressions_dir / ("regression_%s_%03d.json" % (stem, seq))
        path.write_text(json.dumps({
            "case": case.model_dump(), "legacy_result": lres.model_dump(),
            "modern_result_at_discovery": mres.model_dump(), "verdict": verdict.model_dump(),
            "operation": op, "associated_rule_id": rule_id,
            "discovered_at": datetime.now(timezone.utc).isoformat(),
            "note": "Preserved counterexample. Never delete or edit; expected behaviour is the legacy_result.",
        }, indent=2, sort_keys=True, default=repr))
        path.chmod(0o444)
        existing.add(case.case_id)
        return path

    def _test_case(self, case: Case, v: CaseVerdict, l: CaseResult, m: CaseResult) -> TestCase:
        """Record one case. Agreeing generated cases are counted, not listed."""
        idx = _first_unexplained(v)
        if idx is None:
            idx = v.diffs[0].step_index if v.diffs else max(len(case.steps) - 1, 0)
        op = case.steps[idx].op if case.steps else ""
        return TestCase(
            test_id=case.case_id, operation=op,
            input_data={"category": case.category, "description": case.description,
                        "steps": [s.model_dump() for s in case.steps],
                        "reason": v.reason or "agreed", "approved_change_ids": v.approved_change_ids},
            legacy_result=_exec(l.steps[idx] if idx < len(l.steps) else None, l.duration_ms),
            modern_result=_exec(m.steps[idx] if idx < len(m.steps) else None, m.duration_ms),
            classification=v.classification,
            associated_rule_id=self.rule_lookup(op) if op else None)

    # ------------------------------------------------------------------
    def _report(self, cases, verdicts, legacy, modern, mode, seed, baseline_hash, runtime, budget_exhausted,
                modern_dir) -> VerificationReport:
        counts = Counter(v.classification for v in verdicts.values())
        comparable = [c for c in cases if verdicts[c.case_id].classification != DivergenceClassification.INCONCLUSIVE]
        tested_ops = sorted({s.op for c in comparable for s in c.steps})
        infra = self.policy.infrastructure_functions
        untested = [f for f in legacy_public_functions(self.target.legacy_dir)
                    if f not in tested_ops and f not in infra]
        test_cases = [self._test_case(c, verdicts[c.case_id], legacy[c.case_id], modern[c.case_id])
                      for c in cases
                      if not verdicts[c.case_id].agreed or c.category not in ("property", "stateful", "boundary")]
        notes = [
            "Modern target: %s" % self.target.modern_description,
            "Agreement is empirical over the executed cases only; it is not a proof of equivalence.",
            "Not exercised directly (infrastructure): %s." % (
                "; ".join("%s - %s" % kv for kv in sorted(infra.items())) or "none"),
            "Normalizations applied: %s." % "; ".join("%s (%s)" % (n.id, ", ".join(n.keys)) for n in self.policy.normalizations),
        ]
        if self.target.is_controlled_demonstration:
            notes.insert(0, "CONTROLLED DEMONSTRATION: the modern target contains a deliberately seeded defect.")
        return VerificationReport(
            job_id=self.work.name, completed_at=datetime.now(timezone.utc), mode=mode, random_seed=seed,
            total_examples=len(cases), agreed=counts.get(None, 0),
            unexpected_divergences=counts.get(DivergenceClassification.UNEXPECTED_DIVERGENCE, 0),
            intentional_improvements=counts.get(DivergenceClassification.INTENTIONAL_SECURITY_IMPROVEMENT, 0),
            approved_modernizations=counts.get(DivergenceClassification.APPROVED_MODERNIZATION, 0),
            inconclusive=counts.get(DivergenceClassification.INCONCLUSIVE, 0),
            test_cases=test_cases, operations_tested=tested_ops, operations_untested=untested,
            baseline_hash=baseline_hash, runtime_seconds=round(runtime, 3), budget_exhausted=budget_exhausted,
            total_steps=sum(len(c.steps) for c in cases), input_categories=dict(Counter(c.category for c in cases)),
            examples_per_operation=dict(sorted(Counter(op for c in comparable for op in {s.op for s in c.steps}).items())),
            operation_results=_operation_results(cases, verdicts),
            modern_target=self.target.target_id + " @ " + sha256_tree(modern_dir)[:16], scope_notes=notes,
            environment=dict(self.environment))
