"""Shared enums and base response models."""

from datetime import datetime
from enum import Enum
from typing import Optional

from pydantic import BaseModel


class ConfidenceLevel(str, Enum):
    HIGH = "HIGH"
    MEDIUM = "MEDIUM"
    LOW = "LOW"


class PipelineStage(str, Enum):
    QUEUED = "QUEUED"
    AUTOPSY = "AUTOPSY"
    EXTRACTING_DNA = "EXTRACTING_DNA"
    RECONSTRUCTING_SPECS = "RECONSTRUCTING_SPECS"
    SYNTHESIZING = "SYNTHESIZING"
    VERIFYING = "VERIFYING"
    REPAIRING = "REPAIRING"
    VERIFIED = "VERIFIED"
    PARTIALLY_VERIFIED = "PARTIALLY_VERIFIED"
    FAILED = "FAILED"


class ExecutionMode(str, Enum):
    LIVE = "live"
    DETERMINISTIC = "deterministic"
    REPLAY = "replay"


class EventType(str, Enum):
    STAGE_START = "STAGE_START"
    PROGRESS = "PROGRESS"
    STAGE_COMPLETE = "STAGE_COMPLETE"
    STAGE_FAILED = "STAGE_FAILED"
    HEARTBEAT = "HEARTBEAT"


class StructuredError(BaseModel):
    code: str
    message: str
    detail: Optional[str] = None


class ErrorResponse(BaseModel):
    code: str
    message: str
    detail: Optional[str] = None


class HealthResponse(BaseModel):
    status: str
    db: str
    timestamp: datetime
