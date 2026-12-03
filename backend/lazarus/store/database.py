"""SQLAlchemy engine and session factory for the SQLite job store."""

import os
from contextlib import contextmanager
from pathlib import Path
from typing import Generator

from sqlalchemy import create_engine
from sqlalchemy.orm import DeclarativeBase, Session, sessionmaker

from lazarus.config import settings


class Base(DeclarativeBase):
    """Shared declarative base for all ORM models."""


def _build_engine():
    """Build a SQLAlchemy engine from the current settings."""
    jobs_root = Path(settings.jobs_root)
    jobs_root.mkdir(parents=True, exist_ok=True)
    db_path = jobs_root / "lazarus.db"
    url = f"sqlite:///{db_path}"
    return create_engine(url, connect_args={"check_same_thread": False})


# Module-level engine and session factory — rebuilt if settings change in tests
_engine = None
_SessionLocal = None


def _get_engine():
    global _engine, _SessionLocal
    if _engine is None:
        _engine = _build_engine()
        _SessionLocal = sessionmaker(
            bind=_engine,
            autoflush=False,
            autocommit=False,
            expire_on_commit=False,
        )
    return _engine


def get_session_factory() -> sessionmaker:
    _get_engine()
    return _SessionLocal


def reset_engine() -> None:
    """Force a new engine on next access — used in tests to change JOBS_ROOT."""
    global _engine, _SessionLocal
    if _engine is not None:
        _engine.dispose()
    _engine = None
    _SessionLocal = None

@contextmanager
def get_session() -> Generator[Session, None, None]:
    """Context manager that provides a SQLAlchemy session and commits on exit."""
    factory = get_session_factory()
    session: Session = factory()
    try:
        yield session
        session.commit()
    except Exception:
        session.rollback()
        raise
    finally:
        session.close()


def create_tables() -> None:
    """Create all ORM-mapped tables if they do not already exist."""
    # Import models here to ensure they are registered with Base before create_all
    from lazarus.store import models as _models  # noqa: F401

    engine = _get_engine()
    Base.metadata.create_all(bind=engine)
