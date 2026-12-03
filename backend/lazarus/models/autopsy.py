"""AutopsyReport and related models for static analysis output."""

from datetime import datetime
from enum import Enum
from typing import Optional

from pydantic import BaseModel

from lazarus.models.common import ConfidenceLevel
from lazarus.models.source import DetectedLanguage


class VulnerabilitySeverity(str, Enum):
    CRITICAL = "CRITICAL"
    HIGH = "HIGH"
    MEDIUM = "MEDIUM"
    LOW = "LOW"
    INFO = "INFO"


class RuleCategory(str, Enum):
    BUSINESS_LOGIC = "BUSINESS_LOGIC"
    BOUNDARY_CONDITION = "BOUNDARY_CONDITION"
    SECURITY = "SECURITY"
    DATA_VALIDATION = "DATA_VALIDATION"
    STATE_TRANSITION = "STATE_TRANSITION"
    ERROR_HANDLING = "ERROR_HANDLING"


class ColumnDefinition(BaseModel):
    name: str
    type: str
    nullable: bool
    primary_key: bool


class DependencyItem(BaseModel):
    name: str
    version: Optional[str] = None
    source: str


class LanguageVersion(BaseModel):
    language: DetectedLanguage
    version: str
    confidence: ConfidenceLevel


class EntryPoint(BaseModel):
    file_path: str
    line: int
    pattern: str


class UnsupportedConstruct(BaseModel):
    model_config = {"populate_by_name": True}

    file_path: str
    line: int
    construct: str
    description: str


class VulnerabilityFinding(BaseModel):
    finding_id: str
    severity: VulnerabilitySeverity
    confidence: ConfidenceLevel
    category: str
    description: str
    file_path: str
    line_start: int
    line_end: int
    evidence_snippet: str
    remediation: str
    variables_involved: list[str]


class DatabaseSchemaItem(BaseModel):
    table_name: str
    columns: list[ColumnDefinition]
    detected_constraints: list[str]
    source_file: str
    line_start: int


class AutopsyReport(BaseModel):
    job_id: str
    completed_at: datetime
    source_hash: str
    detected_languages: list[LanguageVersion]
    dependencies: list[DependencyItem]
    schema_items: list[DatabaseSchemaItem]
    entry_points: list[EntryPoint]
    vulnerability_findings: list[VulnerabilityFinding]
    unsupported_constructs: list[UnsupportedConstruct]
    analysis_limitations: list[str]
    supported_execution: bool
