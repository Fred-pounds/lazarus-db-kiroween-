"""Stage 6: bounded, counterexample-driven repair (LDB-070..073).

Gate for every proposed patch, all executed in the sandbox:
  1. Protected artifacts (baseline, counterexamples, cases, policy, legacy
     source) must be byte-identical before and after the attempt.
  2. The patch must be a small, unique search/replace inside a non-test .py
     file of the modern implementation.
  3. The target counterexample must now agree with the stored legacy result.
  4. Every case that agreed before the patch must still agree (no regressions).
After the loop, a held-out evaluation set generated from a seed the proposer
never sees is executed on both runtimes and reported separately.
"""
from __future__ import annotations

import difflib
import shutil
from datetime import datetime, timezone
from pathlib import Path
from typing import Callable, Optional

from pydantic import BaseModel, Field

from lazarus.engine import generators
from lazarus.engine.baseline import ProtectedArtifacts
from lazarus.engine.compare import compare_case
from lazarus.engine.proposers import Patch, PreviousAttempt, Proposer, RepairContext
from lazarus.engine.types import Case, CaseResult
from lazarus.engine.verifier import DifferentialVerifier, DivergenceRecord, VerificationOutcome
from lazarus.models.repair import RepairAttempt, RepairReport
from lazarus.models.verification import DivergenceClassification

MAX_CHANGED_LINES = 12
ProgressFn = Callable[[str], None]


class RepairOutcome(BaseModel):
    report: RepairReport
    repaired_dir: Optional[str] = None      # None when no patch was accepted
    proposer_kind: str
    final_evaluation_seed: int
    final_evaluation_unexpected_case_ids: list[str] = Field(default_factory=list)


def _read_tree(root: Path) -> dict[str, str]:
    return {str(p.relative_to(root)): p.read_text() for p in sorted(root.rglob("*.py"))
            if "__pycache__" not in p.parts}


def validate_patch(patch: Patch, root: Path) -> str | None:
    """Return a rejection reason, or None when the patch is structurally acceptable."""
    rel = Path(patch.file)
    if rel.is_absolute() or ".." in rel.parts:
        return "patch path escapes the modern implementation"
    target = (root / rel).resolve()
    if root.resolve() not in target.parents or not target.is_file():
        return "patch target %s is not a file of the modern implementation" % patch.file
    if target.suffix != ".py" or target.name.startswith("test") or "tests" in rel.parts:
        return "only non-test .py files of the modern implementation may be patched"
    source = target.read_text()
    occurrences = source.count(patch.search)
    if occurrences != 1:
        return "search text occurs %d times (must be exactly once)" % occurrences
    changed = sum(1 for line in difflib.ndiff(patch.search.splitlines(), patch.replace.splitlines())
                  if line[:1] in "+-")
    if changed == 0:
        return "patch makes no change"
    if changed > MAX_CHANGED_LINES:
        return "patch changes %d lines (limit %d)" % (changed, MAX_CHANGED_LINES)
    return None


def apply_patch(patch: Patch, root: Path) -> str:
    target = root / patch.file
    before = target.read_text()
    after = before.replace(patch.search, patch.replace, 1)
    target.write_text(after)
    return "".join(difflib.unified_diff(before.splitlines(keepends=True), after.splitlines(keepends=True),
                                        fromfile="a/" + patch.file, tofile="b/" + patch.file))


class RepairLoop:
    def __init__(self, verifier: DifferentialVerifier, proposer: Proposer, max_attempts: int = 3,
                 rule_details: Callable[[Optional[str]], Optional[dict]] | None = None,
                 requirement_ids: Callable[[Optional[str]], list[str]] | None = None,
                 progress: ProgressFn | None = None) -> None:
        self.v = verifier
        self.proposer = proposer
        self.max_attempts = max_attempts
        self.rule_details = rule_details or (lambda rid: None)
        self.requirement_ids = requirement_ids or (lambda rid: [])
        self.progress = progress or (lambda msg: None)

    # ------------------------------------------------------------------
    def _suite(self, baseline_hash: str) -> tuple[list[Case], dict[str, CaseResult]]:
        cases, legacy = self.v.baseline.read(baseline_hash)
        for case, lres in self.v.regression_cases():
            if case.case_id not in legacy:
                cases.append(case)
                legacy[case.case_id] = lres
        return cases, legacy

    def _agreeing(self, cases: list[Case], legacy: dict[str, CaseResult], modern_dir: Path) -> tuple[set[str], set[str]]:
        modern = self.v.runner.run("modern", str(modern_dir), cases)
        agreed, unexpected = set(), set()
        for c in cases:
            verdict = compare_case(c, legacy[c.case_id], modern[c.case_id], self.v.policy)
            if verdict.classification is None or verdict.classification in (
                    DivergenceClassification.INTENTIONAL_SECURITY_IMPROVEMENT,
                    DivergenceClassification.APPROVED_MODERNIZATION):
                agreed.add(c.case_id)
            elif verdict.classification == DivergenceClassification.UNEXPECTED_DIVERGENCE:
                unexpected.add(c.case_id)
        return agreed, unexpected

    def _target_verdict(self, record: DivergenceRecord, modern_dir: Path):
        case = record.minimized_case
        mres = self.v.runner.run("modern", str(modern_dir), [case])[case.case_id]
        return compare_case(case, record.legacy_result, mres, self.v.policy)

    # ------------------------------------------------------------------
    def run(self, outcome: VerificationOutcome, modern_dir: str, baseline_hash: str,
            final_evaluation_seed: int, final_evaluation_per_operation: int = 30) -> RepairOutcome:
        work = self.v.work / "repair"
        if work.exists():
            shutil.rmtree(work)
        current = work / "current"
        shutil.copytree(modern_dir, current, ignore=shutil.ignore_patterns("__pycache__"))
        protected = ProtectedArtifacts({
            "baseline": self.v.baseline.path, "regressions": self.v.regressions_dir,
            "cases": Path(self.v.target.cases_path), "policy": Path(self.v.target.policy_path),
            "legacy_source": Path(self.v.target.legacy_dir)})

        suite, legacy = self._suite(baseline_hash)
        agreed, _ = self._agreeing(suite, legacy, current)
        attempts: list[RepairAttempt] = []
        resolved: list[str] = []
        unresolved: list[str] = []
        violations: list[str] = []
        accepted_any = False
        number = 0

        for record in sorted(outcome.divergences, key=lambda r: -r.occurrences):
            target_id = record.minimized_case.case_id
            if self._target_verdict(record, current).agreed:
                resolved.append(target_id)
                self.progress("%s already resolved by an earlier accepted patch" % target_id)
                continue
            history: list[PreviousAttempt] = []
            fixed = False
            for _ in range(self.max_attempts):
                number += 1
                violations += protected.violations()
                if violations:
                    break
                ctx = RepairContext(
                    job_id=self.v.work.name, target_op=record.target_op,
                    counterexample=record.minimized_case.model_dump(), legacy_step=record.legacy_step,
                    modern_step=record.modern_step, rule=self.rule_details(record.associated_rule_id),
                    requirement_ids=self.requirement_ids(record.associated_rule_id),
                    modern_files=_read_tree(current),
                    legacy_files={p.name: p.read_text() for p in sorted(Path(self.v.target.legacy_dir).glob("*.py"))},
                    previous_attempts=history)
                attempt = RepairAttempt(attempt_number=number, target_test_id=target_id,
                                        associated_rule_id=record.associated_rule_id, patch_diff="",
                                        patch_applied=False, target_test_passed=False,
                                        regressions_introduced=[], rejected=True)
                try:
                    patch = self.proposer.propose(ctx)
                except Exception as exc:  # provider failure is recorded, never papered over
                    patch, attempt.rejection_reason = None, "proposer failed: %s" % str(exc)[:300]
                if patch is None:
                    attempt.rejection_reason = attempt.rejection_reason or "proposer returned no applicable patch"
                    attempts.append(attempt)
                    history.append(PreviousAttempt(patch=None, rejection_reason=attempt.rejection_reason))
                    if self.proposer.kind == "rule-based":
                        break   # a deterministic proposer will not produce anything new
                    continue
                reason = validate_patch(patch, current)
                if reason is None:
                    candidate = work / ("candidate-%d" % number)
                    shutil.copytree(current, candidate)
                    attempt.patch_diff = apply_patch(patch, candidate)
                    attempt.patch_applied = True
                    self.progress("attempt %d: running counterexample %s" % (number, target_id))
                    target_verdict = self._target_verdict(record, candidate)
                    attempt.target_test_passed = target_verdict.agreed
                    if target_verdict.classification == DivergenceClassification.INCONCLUSIVE:
                        reason = "target counterexample inconclusive: %s" % target_verdict.reason[:200]
                    elif not attempt.target_test_passed:
                        reason = "target counterexample still diverges: %s" % target_verdict.reason[:200]
                    else:
                        self.progress("attempt %d: running full regression suite (%d cases)" % (number, len(suite)))
                        now_agreed, _ = self._agreeing(suite, legacy, candidate)
                        attempt.regressions_introduced = sorted(agreed - now_agreed)
                        if attempt.regressions_introduced:
                            reason = "introduced %d regression(s)" % len(attempt.regressions_introduced)
                    post = protected.violations()
                    if post:
                        violations += post
                        reason = "protocol violation: protected artifacts changed"
                    if reason is None:
                        attempt.rejected = False
                        shutil.rmtree(current)
                        candidate.rename(current)
                        agreed = now_agreed
                        accepted_any = fixed = True
                    else:
                        shutil.rmtree(candidate, ignore_errors=True)
                attempt.rejection_reason = reason
                attempts.append(attempt)
                if fixed:
                    resolved.append(target_id)
                    break
                history.append(PreviousAttempt(patch=patch, rejection_reason=reason or ""))
            if not fixed and target_id not in resolved:
                unresolved.append(target_id)
            if violations:
                break

        final_ids = self._final_evaluation(current, final_evaluation_seed, final_evaluation_per_operation)
        report = RepairReport(
            job_id=self.v.work.name, completed_at=datetime.now(timezone.utc), attempts=attempts,
            resolved_divergences=resolved, unresolved_divergences=unresolved, max_attempts=self.max_attempts,
            repair_model=self.proposer.name, baseline_integrity_verified=not violations,
            protocol_violations=violations, final_evaluation_examples=final_ids[0],
            final_evaluation_divergences=len(final_ids[1]),
            final_evaluation_inconclusive=final_ids[2],
            is_controlled_demonstration=self.v.target.is_controlled_demonstration)
        return RepairOutcome(report=report, repaired_dir=str(current) if accepted_any else None,
                             proposer_kind=self.proposer.kind, final_evaluation_seed=final_evaluation_seed,
                             final_evaluation_unexpected_case_ids=final_ids[1])

    def _final_evaluation(self, modern_dir: Path, seed: int, per_operation: int) -> tuple[int, list[str], int]:
        """Held-out set: generated from a seed never shown to the proposer."""
        self.progress("running held-out final evaluation (seed withheld from repair)")
        cases = generators.generated_cases(per_operation, seed)
        legacy = self.v.runner.run("legacy", self.v.target.legacy_dir, cases)
        modern = self.v.runner.run("modern", str(modern_dir), cases)
        verdicts = [compare_case(c, legacy[c.case_id], modern[c.case_id], self.v.policy) for c in cases]
        bad = [v.case_id for v in verdicts if v.classification == DivergenceClassification.UNEXPECTED_DIVERGENCE]
        inconclusive = sum(1 for v in verdicts if v.classification == DivergenceClassification.INCONCLUSIVE)
        return len(cases), bad, inconclusive
