"""Shared pytest fixtures for Lazarus DB backend tests."""

import os
import pytest
from httpx import ASGITransport, AsyncClient


def pytest_configure(config):
    """Set JOBS_ROOT before any module-level imports pull in settings."""
    # This runs very early; individual fixtures also set it per-test.
    # Unit tests inspect freshly created jobs; end-to-end tests turn this back on.
    os.environ.setdefault("LAZARUS_PIPELINE_AUTOSTART", "0")
    # Tests must never pick up a developer's real .env (and with it a real API key).
    os.environ["LAZARUS_DISABLE_DOTENV"] = "1"
    if "JOBS_ROOT" not in os.environ:
        os.environ["JOBS_ROOT"] = "/tmp/lazarus-test-default"


@pytest.fixture(autouse=True)
def tmp_jobs_dir(tmp_path, monkeypatch):
    """Point JOBS_ROOT at a fresh temp directory for each test."""
    jobs_dir = tmp_path / "jobs"
    jobs_dir.mkdir(parents=True, exist_ok=True)
    monkeypatch.setenv("JOBS_ROOT", str(jobs_dir))

    # Reload settings so it picks up the new JOBS_ROOT
    import lazarus.config as cfg_module
    # Re-initialise in place: modules that did `from lazarus.config import settings`
    # hold this same object, so replacing it would leave them reading stale values.
    cfg_module.settings.__init__()

    # Reset the SQLAlchemy engine so it creates a fresh DB in the new location
    from lazarus.store import database as db_module
    db_module.reset_engine()

    # Re-create tables in the fresh DB
    from lazarus.store.database import create_tables
    create_tables()

    yield jobs_dir


@pytest.fixture
def test_client(tmp_jobs_dir):
    """Synchronous TestClient for the FastAPI app."""
    from fastapi.testclient import TestClient
    from lazarus.main import app
    with TestClient(app) as client:
        yield client
