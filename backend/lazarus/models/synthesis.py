"""Synthesis result models."""

from datetime import datetime
from enum import Enum
from typing import Optional

from pydantic import BaseModel


class SynthesisChangeType(str, Enum):
    BEHAVIOR_PRESERVED = "BEHAVIOR_PRESERVED"
    INTENTIONAL_SECURITY_IMPROVEMENT = "INTENTIONAL_SECURITY_IMPROVEMENT"
    APPROVED_MODERNIZATION = "APPROVED_MODERNIZATION"
    UNSUPPORTED = "UNSUPPORTED"


class SynthesisChange(BaseModel):
    change_type: SynthesisChangeType
    rule_id: Optional[str] = None
    description: str
    legacy_pattern: str
    modern_pattern: str
    rationale: str


class GeneratedFile(BaseModel):
    path: str
    content: str
    file_type: str
    rule_ids: list[str]


class AppCheck(BaseModel):
    """Outcome of one sandboxed check of the synthesized application."""
    name: str
    ok: bool
    detail: str


class SynthesisResult(BaseModel):
    job_id: str
    completed_at: datetime
    files: list[GeneratedFile]
    synthesis_changes: list[SynthesisChange]
    generation_model: str
    docker_compose_valid: bool
    baseline_hash: Optional[str] = None
    # Checks of the application as exported: the repaired copy when repair changed the code.
    checks: list[AppCheck] = []
    checks_target: str = "as synthesized"
    # Kept when the final checks ran on repaired code: the evidence about the code as the model wrote it.
    checks_as_synthesized: list[AppCheck] = []
