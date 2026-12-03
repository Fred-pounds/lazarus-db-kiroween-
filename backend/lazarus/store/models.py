"""SQLAlchemy ORM models for job persistence."""

from datetime import datetime
from typing import Optional

from sqlalchemy import DateTime, ForeignKey, String, Text
from sqlalchemy.orm import Mapped, mapped_column, relationship

from lazarus.store.database import Base


class JobRecord(Base):
    """Tracks a single resurrection job and its current pipeline stage."""

    __tablename__ = "jobs"

    job_id: Mapped[str] = mapped_column(String(36), primary_key=True)
    stage: Mapped[str] = mapped_column(String(32), nullable=False, default="QUEUED")
    execution_mode: Mapped[str] = mapped_column(String(16), nullable=False, default="live")
    source_type: Mapped[str] = mapped_column(String(16), nullable=False)
    sample_id: Mapped[Optional[str]] = mapped_column(String(64), nullable=True)
    source_hash: Mapped[Optional[str]] = mapped_column(String(64), nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime, nullable=False, default=datetime.utcnow
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime, nullable=False, default=datetime.utcnow, onupdate=datetime.utcnow
    )
    error_json: Mapped[Optional[str]] = mapped_column(Text, nullable=True)

    stage_results: Mapped[list["StageResultRecord"]] = relationship(
        "StageResultRecord", back_populates="job", cascade="all, delete-orphan"
    )

    def __repr__(self) -> str:
        return f"<JobRecord job_id={self.job_id!r} stage={self.stage!r}>"


class StageResultRecord(Base):
    """Stores the JSON artifact produced by each completed pipeline stage."""

    __tablename__ = "stage_results"

    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)
    job_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("jobs.job_id", ondelete="CASCADE"), nullable=False
    )
    stage: Mapped[str] = mapped_column(String(32), nullable=False)
    status: Mapped[str] = mapped_column(String(16), nullable=False)
    artifact_json: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    completed_at: Mapped[datetime] = mapped_column(
        DateTime, nullable=False, default=datetime.utcnow
    )

    job: Mapped["JobRecord"] = relationship("JobRecord", back_populates="stage_results")

    def __repr__(self) -> str:
        return f"<StageResultRecord job_id={self.job_id!r} stage={self.stage!r}>"
