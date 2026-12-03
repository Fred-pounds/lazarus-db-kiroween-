"""Counterexample minimization by batched greedy delta debugging (LDB-062).

Every candidate is re-executed on BOTH implementations in the sandbox; a
candidate is kept only if it still shows an unexpected divergence at the same
operation. Nothing is inferred.
"""
from __future__ import annotations

import math
from typing import Any

from pydantic import BaseModel

from lazarus.engine.compare import Policy, compare_case
from lazarus.engine.types import Case, CaseRunner, Step
from lazarus.models.verification import DivergenceClassification

MAX_ROUNDS = 25
MAX_CANDIDATES_PER_ROUND = 40


class MinimizationResult(BaseModel):
    original: Case
    minimized: Case
    rounds: int
    candidates_executed: int


def size(case: Case) -> tuple:
    ints = floats = chars = 0
    for step in case.steps:
        for v in step.args.values():
            if isinstance(v, bool):
                continue
            if isinstance(v, int):
                ints += abs(v)
            elif isinstance(v, float):
                floats += len(repr(v)) + (abs(v) if math.isfinite(v) else 0)
            elif isinstance(v, str):
                chars += len(v)
    return (len(case.steps), chars, floats, ints)


def _value_candidates(v: Any) -> list[Any]:
    if isinstance(v, bool):
        return []
    if isinstance(v, int):
        out = {0, v // 2, v - (1 if v > 0 else -1)}
        return [c for c in out if abs(c) < abs(v)]
    if isinstance(v, float) and math.isfinite(v):
        out = [float(round(v)), round(v, 1), round(v, 2), v / 2]
        return [c for c in out if c != v and len(repr(c)) <= len(repr(v)) and abs(c) <= abs(v)]
    if isinstance(v, str) and v:
        return [v[: len(v) // 2], v[1:], v[:-1]]
    return []


def candidates(case: Case) -> list[Case]:
    """Strictly smaller variants of case, smallest first."""
    variants: list[list[Step]] = []
    if len(case.steps) > 1:
        for i in range(len(case.steps)):
            variants.append(case.steps[:i] + case.steps[i + 1:])
    for i, step in enumerate(case.steps):
        for key, value in step.args.items():
            for new in _value_candidates(value):
                changed = Step(op=step.op, args=dict(step.args, **{key: new}))
                variants.append(case.steps[:i] + [changed] + case.steps[i + 1:])
    seen: set[str] = set()
    out: list[Case] = []
    for steps in variants:
        c = Case.generated("minimized", steps, description="minimized from %s" % case.case_id)
        if c.case_id not in seen and size(c) < size(case):
            seen.add(c.case_id)
            out.append(c)
    return sorted(out, key=size)[:MAX_CANDIDATES_PER_ROUND]


def _first_divergent_op(case: Case, verdict) -> str | None:
    if verdict.classification != DivergenceClassification.UNEXPECTED_DIVERGENCE:
        return None
    diff = next((d for d in verdict.diffs if d.approved_change_id is None), None)
    return case.steps[diff.step_index].op if diff else None


def minimize(case: Case, target_op: str, runner: CaseRunner, legacy_dir: str, modern_dir: str,
             policy: Policy) -> MinimizationResult:
    current, rounds, executed = case, 0, 0
    while rounds < MAX_ROUNDS:
        batch = candidates(current)
        if not batch:
            break
        rounds += 1
        legacy = runner.run("legacy", legacy_dir, batch)
        modern = runner.run("modern", modern_dir, batch)
        executed += len(batch)
        improved = None
        for cand in batch:  # sorted smallest first
            verdict = compare_case(cand, legacy[cand.case_id], modern[cand.case_id], policy)
            if _first_divergent_op(cand, verdict) == target_op:
                improved = cand
                break
        if improved is None:
            break
        current = improved
    minimized = current.model_copy(update={"category": "counterexample"})
    return MinimizationResult(original=case, minimized=minimized, rounds=rounds, candidates_executed=executed)
