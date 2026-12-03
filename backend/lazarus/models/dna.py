"""SoftwareDNA and business rule models."""

from datetime import datetime
from enum import Enum
from typing import Literal, Optional

from pydantic import BaseModel

from lazarus.models.autopsy import ColumnDefinition, RuleCategory
from lazarus.models.common import ConfidenceLevel


class VerificationStatus(str, Enum):
    PENDING = "PENDING"
    VERIFIED = "VERIFIED"
    DIVERGENT = "DIVERGENT"
    INCONCLUSIVE = "INCONCLUSIVE"


class SourceEvidence(BaseModel):
    file_path: str
    line_start: int
    line_end: int
    snippet: str


class BusinessRule(BaseModel):
    rule_id: str
    name: str
    description: str
    category: RuleCategory
    inputs: list[str]
    outputs: list[str]
    preconditions: list[str]
    postconditions: list[str]
    invariants: list[str]
    error_behavior: list[str]
    source_evidence: list[SourceEvidence]
    confidence: ConfidenceLevel
    verification_status: VerificationStatus = VerificationStatus.PENDING
    unresolved_ambiguities: list[str]
    inference_basis: Literal["code_behavior", "source_documentation", "both"]


class DatabaseEntity(BaseModel):
    entity_id: str
    table_name: str
    columns: list[ColumnDefinition]
    relationships: list[dict]
    invariants: list[str]
    source_evidence: list[SourceEvidence]


class StateTransition(BaseModel):
    from_state: str
    to_state: str
    trigger: str
    conditions: list[str]
    source_evidence: list[SourceEvidence]


class SoftwareDNA(BaseModel):
    job_id: str
    completed_at: datetime
    source_hash: str
    business_rules: list[BusinessRule]
    database_entities: list[DatabaseEntity]
    state_transitions: list[StateTransition]
    business_invariants: list[str]
    extraction_model: str
    extraction_confidence: ConfidenceLevel
