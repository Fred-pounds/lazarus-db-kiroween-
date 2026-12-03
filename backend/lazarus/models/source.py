"""Source file and bundle models."""

from enum import Enum
from typing import Optional

from pydantic import BaseModel


class DetectedLanguage(str, Enum):
    PYTHON2 = "PYTHON2"
    PYTHON3 = "PYTHON3"
    SQL = "SQL"
    UNKNOWN = "UNKNOWN"


class SourceFile(BaseModel):
    path: str
    content: str
    size_bytes: int
    language: Optional[DetectedLanguage] = None


class SourceBundle(BaseModel):
    job_id: str
    files: list[SourceFile]
    root_hash: str
    detected_primary_language: Optional[DetectedLanguage] = None
    file_count: int
