"""Health check endpoint."""

from datetime import datetime

from fastapi import APIRouter
from sqlalchemy import text

from lazarus.models.common import HealthResponse
from lazarus.store.database import get_session

router = APIRouter(tags=["health"])


@router.get("/health", response_model=HealthResponse)
def health_check() -> HealthResponse:
    """Return application health including database connectivity."""
    db_status = "ok"
    try:
        with get_session() as session:
            session.execute(text("SELECT 1"))
    except Exception:
        db_status = "error"

    return HealthResponse(
        status="ok",
        db=db_status,
        timestamp=datetime.utcnow(),
    )
