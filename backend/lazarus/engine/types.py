"""Engine-internal contracts shared by runner, verifier, minimizer and repair."""
from __future__ import annotations

import hashlib
import json
from typing import Any, Optional, Protocol

from pydantic import BaseModel, Field


class Step(BaseModel):
    op: str
    args: dict[str, Any] = Field(default_factory=dict)


class Case(BaseModel):
    """One test case: a sequence of operations executed against ONE fresh database."""

    case_id: str
    category: str
    description: str = ""
    steps: list[Step]

    @staticmethod
    def fingerprint(steps: list[Step]) -> str:
        blob = json.dumps([s.model_dump() for s in steps], sort_keys=True, default=repr)
        return hashlib.sha256(blob.encode()).hexdigest()[:12]

    @classmethod
    def generated(cls, category: str, steps: list[Step], description: str = "") -> "Case":
        return cls(case_id="%s-%s" % (category[:3].upper(), cls.fingerprint(steps)),
                   category=category, description=description, steps=steps)


class StepResult(BaseModel):
    return_value: Any = None
    exception_type: Optional[str] = None
    exception_message: Optional[str] = None
    timed_out: bool = False
    db_state: Optional[dict[str, list[dict[str, Any]]]] = None


class CaseResult(BaseModel):
    case_id: str
    steps: list[StepResult] = Field(default_factory=list)
    initial_db_state: Optional[dict[str, list[dict[str, Any]]]] = None
    duration_ms: float = 0.0
    # Set when the case produced no usable result (crash, kill, OOM, harness failure).
    unavailable_reason: Optional[str] = None


class CaseRunner(Protocol):
    """Executes cases against one implementation in isolation.

    side: "legacy" (pinned CPython 2.7) or "modern" (pinned CPython 3.11).
    """

    def run(self, side: str, source_dir: str, cases: list[Case]) -> dict[str, CaseResult]: ...
