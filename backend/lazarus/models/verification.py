"""Verification report models."""

from datetime import datetime
from enum import Enum
from typing import Any, Literal, Optional

from pydantic import BaseModel


class DivergenceClassification(str, Enum):
    UNEXPECTED_DIVERGENCE = "UNEXPECTED_DIVERGENCE"
    INTENTIONAL_SECURITY_IMPROVEMENT = "INTENTIONAL_SECURITY_IMPROVEMENT"
    APPROVED_MODERNIZATION = "APPROVED_MODERNIZATION"
    INCONCLUSIVE = "INCONCLUSIVE"


class DbMutation(BaseModel):
    table: str
    operation: str
    row_data: dict


class ExecutionResult(BaseModel):
    exit_code: Optional[int] = None
    return_value: Any = None
    db_mutations: list[DbMutation]
    exception_type: Optional[str] = None
    exception_message: Optional[str] = None
    duration_ms: float
    timed_out: bool
    db_state: Optional[dict] = None


class TestCase(BaseModel):
    test_id: str
    operation: str
    input_data: dict
    legacy_result: ExecutionResult
    modern_result: ExecutionResult
    # None means the legacy and modern results agreed.
    classification: Optional[DivergenceClassification] = None
    associated_rule_id: Optional[str] = None
    regression_file: Optional[str] = None


class VerificationSummary(BaseModel):
    total_examples: int
    agreed: int
    agreement_description: str
    unexpected_divergences: int
    is_complete_equivalence_claimed: bool
    operations_tested: list[str]
    operations_untested: list[str]


class VerificationReport(BaseModel):
    job_id: str
    completed_at: datetime
    mode: Literal["quick", "deep"]
    random_seed: int
    total_examples: int
    agreed: int
    unexpected_divergences: int
    intentional_improvements: int
    approved_modernizations: int
    inconclusive: int
    test_cases: list[TestCase]
    operations_tested: list[str]
    operations_untested: list[str]
    baseline_hash: str
    runtime_seconds: float
    budget_exhausted: bool
    total_steps: int = 0
    input_categories: dict[str, int] = {}
    # Executed cases that contain at least one call to the operation.
    examples_per_operation: dict[str, int] = {}
    # op -> {cases, agreed, unexpected, inconclusive}. A divergence is attributed only to the
    # operation where it first appeared; other operations in the same sequence count as exercised.
    operation_results: dict[str, dict[str, int]] = {}
    modern_target: str = ""
    scope_notes: list[str] = []
    environment: dict[str, str] = {}
