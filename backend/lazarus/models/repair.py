"""Repair attempt and repair report models."""

from datetime import datetime
from typing import Optional

from pydantic import BaseModel


class RepairAttempt(BaseModel):
    attempt_number: int
    target_test_id: str
    associated_rule_id: Optional[str] = None
    patch_diff: str
    patch_applied: bool
    target_test_passed: bool
    regressions_introduced: list[str]
    rejected: bool
    rejection_reason: Optional[str] = None


class RepairReport(BaseModel):
    job_id: str
    completed_at: datetime
    attempts: list[RepairAttempt]
    resolved_divergences: list[str]
    unresolved_divergences: list[str]
    max_attempts: int          # per divergence group (see attempts_scope)
    attempts_scope: str = "per divergence group"
    repair_model: str
    baseline_integrity_verified: bool = True
    protocol_violations: list[str] = []
    final_evaluation_examples: int = 0
    final_evaluation_divergences: int = 0
    final_evaluation_inconclusive: int = 0
    is_controlled_demonstration: bool = False
