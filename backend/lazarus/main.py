"""FastAPI application entry point."""

import os
from contextlib import asynccontextmanager
from pathlib import Path
from typing import AsyncGenerator

import structlog
from fastapi import FastAPI, HTTPException, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles

from lazarus.api import artifacts, health, jobs
from lazarus.logging_config import configure_logging
from lazarus.store.database import create_tables

logger = structlog.get_logger(__name__)

# Path to the compiled frontend, relative to this file's location
_STATIC_DIR = Path(__file__).parent.parent / "static"


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncGenerator[None, None]:
    """Application lifespan: initialise the job store on startup."""
    configure_logging()
    logger.info("lazarus.startup", static_dir=str(_STATIC_DIR), static_exists=_STATIC_DIR.exists())
    create_tables()
    logger.info("lazarus.startup.complete")
    yield
    logger.info("lazarus.shutdown")


app = FastAPI(
    title="Lazarus DB",
    description="Autonomous software resurrection engine",
    version="0.1.0",
    lifespan=lifespan,
)

# ---------------------------------------------------------------------------
# Middleware
# ---------------------------------------------------------------------------

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

# ---------------------------------------------------------------------------
# API routers
# ---------------------------------------------------------------------------

app.include_router(health.router)
app.include_router(jobs.router)
app.include_router(artifacts.router)

# ---------------------------------------------------------------------------
# Static frontend (only when the dist directory exists)
# ---------------------------------------------------------------------------

_API_PREFIXES = {"jobs", "samples", "config", "health"}
_ASSETS_DIR = _STATIC_DIR / "assets"
_INDEX_HTML = _STATIC_DIR / "index.html"

if _ASSETS_DIR.exists():
    # Mount assets under /assets so the SPA catch-all doesn't intercept them
    app.mount("/assets", StaticFiles(directory=str(_ASSETS_DIR), html=False), name="assets")

if _INDEX_HTML.exists():
    @app.get("/{full_path:path}", include_in_schema=False)
    async def spa_fallback(request: Request, full_path: str) -> FileResponse:
        """Return index.html for browser paths; unknown API paths stay JSON 404s."""
        if full_path.split("/", 1)[0] in _API_PREFIXES:
            raise HTTPException(status_code=404, detail={"code": "NOT_FOUND", "message": "No such API route"})
        return FileResponse(str(_INDEX_HTML))
