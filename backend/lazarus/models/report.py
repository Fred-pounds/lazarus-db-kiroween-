"""ResurrectionReport — the final auditable output artifact."""

from datetime import datetime

from typing import Any, Optional

from pydantic import BaseModel, Field

from lazarus.models.autopsy import VulnerabilityFinding
from lazarus.models.common import ExecutionMode
from lazarus.models.dna import BusinessRule
from lazarus.models.repair import RepairAttempt
from lazarus.models.specs import TraceabilityMap
from lazarus.models.synthesis import SynthesisChange
from lazarus.models.verification import VerificationSummary


class ResurrectionReport(BaseModel):
    job_id: str
    generated_at: datetime
    source_hash: str
    artifact_hashes: dict[str, str]
    execution_mode: ExecutionMode
    is_controlled_demonstration: bool
    business_rules: list[BusinessRule]
    security_findings: list[VulnerabilityFinding]
    security_remediations: list[SynthesisChange]
    verification_summary: VerificationSummary
    repair_history: list[RepairAttempt]
    unresolved_divergences: list[dict]
    database_compatibility_notes: list[str]
    known_limitations: list[str]
    traceability_map: TraceabilityMap
    # --- added in M9; optional so earlier payloads still validate ---
    final_stage: str = ""
    state_reasons: list[str] = Field(default_factory=list)
    stages: list[dict[str, Any]] = Field(default_factory=list)       # {stage, status, completed_at, note}
    verification_performed: bool = False
    verification_target: Optional[str] = None
    verification_target_description: Optional[str] = None
    verification_initial: Optional[dict[str, Any]] = None             # counts before repair
    verification_environment: dict[str, str] = Field(default_factory=dict)
    examples_per_operation: dict[str, int] = Field(default_factory=dict)
    invariants: list[dict[str, Any]] = Field(default_factory=list)
    counterexamples: list[dict[str, Any]] = Field(default_factory=list)
    repair_summary: Optional[dict[str, Any]] = None
    application_checks: list[dict[str, Any]] = Field(default_factory=list)   # sandboxed checks of the exported app
    application_checks_target: Optional[str] = None                          # "as synthesized" or "after repair"
    application_checks_as_synthesized: list[dict[str, Any]] = Field(default_factory=list)
    replay_of: Optional[str] = None
    notes: list[str] = Field(default_factory=list)
