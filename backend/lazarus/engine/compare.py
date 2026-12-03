"""Deterministic comparison and classification (LDB-063).

No LLM is involved. Equality is type-strict: 45 (int) and 45.0 (float) are
different, because that difference is exactly what Python 2 -> 3 division bugs
look like. Only normalizations listed in the hand-written policy file apply.
"""
from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Literal, Optional

from pydantic import BaseModel, Field

from lazarus.engine.types import Case, CaseResult, StepResult
from lazarus.models.verification import DivergenceClassification


class Normalization(BaseModel):
    id: str
    kind: Literal["drop_keys"]
    keys: list[str]
    rationale: str


class ApprovedChange(BaseModel):
    id: str
    classification: Literal["INTENTIONAL_SECURITY_IMPROVEMENT", "APPROVED_MODERNIZATION"]
    operations: list[str]
    legacy_exception_type: Optional[str] = None
    legacy_message_contains: Optional[str] = None
    modern_outcome: Literal["no_exception", "any"] = "any"
    require_equal_db_state: bool = True
    description: str
    requirement: Optional[str] = None


class Policy(BaseModel):
    fixture: str
    normalizations: list[Normalization] = Field(default_factory=list)
    approved_changes: list[ApprovedChange] = Field(default_factory=list)
    # Legacy functions deliberately not exercised directly, with the reason.
    infrastructure_functions: dict[str, str] = Field(default_factory=dict)

    @classmethod
    def load(cls, path: str | Path) -> "Policy":
        return cls.model_validate_json(Path(path).read_text())


class StepDiff(BaseModel):
    step_index: int
    op: str
    fields: list[str]            # which of return_value / exception / db_state differ
    approved_change_id: Optional[str] = None


class CaseVerdict(BaseModel):
    case_id: str
    classification: Optional[DivergenceClassification]  # None == agreement
    diffs: list[StepDiff] = Field(default_factory=list)
    approved_change_ids: list[str] = Field(default_factory=list)
    reason: str = ""

    @property
    def agreed(self) -> bool:
        return self.classification is None


# --------------------------------------------------------------------------
# canonical, type-strict representation
# --------------------------------------------------------------------------
def canonical(value: Any, drop_keys: frozenset[str] = frozenset()) -> Any:
    """Tag scalars with their type so int/float/bool never compare equal."""
    if isinstance(value, bool):
        return ["bool", value]
    if isinstance(value, int):
        return ["int", value]
    if isinstance(value, float):
        return ["float", repr(value)]
    if value is None or isinstance(value, str):
        return value
    if isinstance(value, (list, tuple)):
        return ["list", [canonical(v, drop_keys) for v in value]]
    if isinstance(value, dict):
        return ["dict", sorted((str(k), canonical(v, drop_keys))
                               for k, v in value.items() if k not in drop_keys)]
    return ["repr", repr(value)]


def _drop_keys(policy: Policy) -> frozenset[str]:
    keys: set[str] = set()
    for n in policy.normalizations:
        keys.update(n.keys)
    return frozenset(keys)


def _step_fields(a: StepResult, b: StepResult, drop: frozenset[str]) -> list[str]:
    fields = []
    if canonical(a.return_value, drop) != canonical(b.return_value, drop):
        fields.append("return_value")
    if (a.exception_type, a.exception_message) != (b.exception_type, b.exception_message):
        fields.append("exception")
    if canonical(a.db_state, drop) != canonical(b.db_state, drop):
        fields.append("db_state")
    return fields


def _approved(change: ApprovedChange, op: str, a: StepResult, b: StepResult,
              fields: list[str]) -> bool:
    if op not in change.operations:
        return False
    if change.legacy_exception_type and a.exception_type != change.legacy_exception_type:
        return False
    if change.legacy_message_contains and change.legacy_message_contains not in (a.exception_message or ""):
        return False
    if change.modern_outcome == "no_exception" and b.exception_type is not None:
        return False
    if change.require_equal_db_state and "db_state" in fields:
        return False
    return True


def compare_case(case: Case, legacy: CaseResult, modern: CaseResult, policy: Policy) -> CaseVerdict:
    if legacy.unavailable_reason or modern.unavailable_reason:
        side = "legacy" if legacy.unavailable_reason else "modern"
        return CaseVerdict(case_id=case.case_id, classification=DivergenceClassification.INCONCLUSIVE,
                           reason="%s result unavailable: %s" % (side, legacy.unavailable_reason or modern.unavailable_reason))
    if len(legacy.steps) != len(case.steps) or len(modern.steps) != len(case.steps):
        return CaseVerdict(case_id=case.case_id, classification=DivergenceClassification.INCONCLUSIVE,
                           reason="step count mismatch (harness did not finish the case)")
    if any(s.timed_out for s in legacy.steps + modern.steps):
        return CaseVerdict(case_id=case.case_id, classification=DivergenceClassification.INCONCLUSIVE,
                           reason="a step timed out")

    drop = _drop_keys(policy)
    diffs: list[StepDiff] = []
    for i, (step, a, b) in enumerate(zip(case.steps, legacy.steps, modern.steps)):
        fields = _step_fields(a, b, drop)
        if not fields:
            continue
        approved = next((c.id for c in policy.approved_changes if _approved(c, step.op, a, b, fields)), None)
        diffs.append(StepDiff(step_index=i, op=step.op, fields=fields, approved_change_id=approved))
        if approved is None:
            # First unexplained difference decides; later steps depend on it.
            return CaseVerdict(case_id=case.case_id,
                               classification=DivergenceClassification.UNEXPECTED_DIVERGENCE,
                               diffs=diffs, reason="step %d (%s) differs in %s" % (i, step.op, ", ".join(fields)))
    if not diffs:
        return CaseVerdict(case_id=case.case_id, classification=None)
    ids = sorted({d.approved_change_id for d in diffs if d.approved_change_id})
    kinds = {c.classification for c in policy.approved_changes if c.id in ids}
    cls = (DivergenceClassification.INTENTIONAL_SECURITY_IMPROVEMENT
           if "INTENTIONAL_SECURITY_IMPROVEMENT" in kinds else DivergenceClassification.APPROVED_MODERNIZATION)
    return CaseVerdict(case_id=case.case_id, classification=cls, diffs=diffs, approved_change_ids=ids,
                       reason="differences covered by approved change(s) %s" % ", ".join(ids))


def load_cases(path: str | Path) -> list[Case]:
    return [Case(**c) for c in json.loads(Path(path).read_text())["cases"]]
