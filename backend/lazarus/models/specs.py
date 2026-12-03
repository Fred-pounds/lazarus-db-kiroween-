"""Specification artifact models."""

from datetime import datetime

from pydantic import BaseModel


class TraceabilityLink(BaseModel):
    rule_id: str
    requirement_ids: list[str]
    implementation_paths: list[str]
    verification_test_ids: list[str]


class TraceabilityMap(BaseModel):
    job_id: str
    links: dict[str, TraceabilityLink]
    generated_at: datetime


class SpecArtifacts(BaseModel):
    job_id: str
    completed_at: datetime
    requirements_md: str
    design_md: str
    tasks_md: str
    traceability_map: TraceabilityMap
    generation_model: str
