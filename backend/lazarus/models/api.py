"""API request and response models."""

from datetime import datetime
from typing import Literal, Optional

from pydantic import BaseModel

from lazarus.models.common import EventType, PipelineStage, StructuredError


class JobRequest(BaseModel):
    source_type: Literal["upload", "paste", "sample"]
    sample_id: Optional[str] = None
    source_text: Optional[str] = None
    execution_mode: Optional[str] = None   # live | deterministic | replay; server picks when omitted


class JobCreatedResponse(BaseModel):
    job_id: str
    status: str


class JobResponse(BaseModel):
    job_id: str
    stage: str
    execution_mode: str
    source_type: str
    sample_id: Optional[str] = None
    created_at: datetime
    updated_at: datetime
    error: Optional[dict] = None
    stages: list[dict] = []
    replay_of: Optional[str] = None
    is_controlled_demonstration: bool = False
    notes: list[str] = []
    state_reasons: list[str] = []
    verification_target: Optional[str] = None


class SampleInfo(BaseModel):
    sample_id: str
    name: str
    description: str
    language: str
    features: list[str]
    is_controlled_demonstration: bool


class ProgressDetail(BaseModel):
    completed: int
    total: Optional[int] = None
    unit: str


class PipelineEvent(BaseModel):
    job_id: str
    timestamp: datetime
    stage: PipelineStage
    event_type: EventType
    message: str
    progress: Optional[ProgressDetail] = None
    error: Optional[StructuredError] = None
