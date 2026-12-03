"""JobStore: persistence layer for resurrection jobs."""

import json
from datetime import datetime
from typing import Optional

from sqlalchemy.orm import Session

from lazarus.store.models import JobRecord, StageResultRecord


class JobStore:
    """Data access object for jobs and stage results."""

    def __init__(self, session: Session) -> None:
        self._session = session

    def create_job(
        self,
        job_id: str,
        source_type: str,
        sample_id: Optional[str],
        execution_mode: str,
    ) -> JobRecord:
        """Insert a new job in QUEUED state."""
        now = datetime.utcnow()
        record = JobRecord(
            job_id=job_id,
            stage="QUEUED",
            execution_mode=execution_mode,
            source_type=source_type,
            sample_id=sample_id,
            created_at=now,
            updated_at=now,
        )
        self._session.add(record)
        self._session.flush()
        return record

    def get_job(self, job_id: str) -> Optional[JobRecord]:
        """Fetch a job by ID, or None if not found."""
        return self._session.get(JobRecord, job_id)

    def update_job_stage(
        self,
        job_id: str,
        stage: str,
        error: Optional[dict] = None,
    ) -> Optional[JobRecord]:
        """Advance a job to a new pipeline stage."""
        record = self._session.get(JobRecord, job_id)
        if record is None:
            return None
        record.stage = stage
        record.updated_at = datetime.utcnow()
        record.error_json = json.dumps(error) if error is not None else None
        self._session.flush()
        return record

    def save_stage_result(
        self,
        job_id: str,
        stage: str,
        status: str,
        artifact_json: Optional[str] = None,
    ) -> StageResultRecord:
        """Persist the artifact produced by a completed stage."""
        result = StageResultRecord(
            job_id=job_id,
            stage=stage,
            status=status,
            artifact_json=artifact_json,
            completed_at=datetime.utcnow(),
        )
        self._session.add(result)
        self._session.flush()
        return result

    def get_stage_result(
        self, job_id: str, stage: str
    ) -> Optional[StageResultRecord]:
        """Retrieve the most recent result for a stage."""
        return (
            self._session.query(StageResultRecord)
            .filter(
                StageResultRecord.job_id == job_id,
                StageResultRecord.stage == stage,
            )
            .order_by(StageResultRecord.completed_at.desc())
            .first()
        )

    def list_stage_results(self, job_id: str) -> list[StageResultRecord]:
        """Latest result per stage, in completion order."""
        rows = (self._session.query(StageResultRecord)
                .filter(StageResultRecord.job_id == job_id)
                .order_by(StageResultRecord.completed_at.asc(), StageResultRecord.id.asc())
                .all())
        latest: dict[str, StageResultRecord] = {}
        for row in rows:
            latest.pop(row.stage, None)
            latest[row.stage] = row
        return list(latest.values())

    def list_jobs(self, limit: int = 20) -> list[JobRecord]:
        """Return the most recently created jobs."""
        return (
            self._session.query(JobRecord)
            .order_by(JobRecord.created_at.desc())
            .limit(limit)
            .all()
        )
