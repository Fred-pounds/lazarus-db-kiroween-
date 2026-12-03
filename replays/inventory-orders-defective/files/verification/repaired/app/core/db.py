"""Database engine (contract v1: module-level `engine` built from DATABASE_URL)."""
import os

from sqlalchemy import create_engine


def _url() -> str:
    url = os.environ.get("DATABASE_URL", "postgresql+psycopg://lazarus:lazarus@localhost:5432/lazarus")
    if url.startswith("postgresql://"):
        url = url.replace("postgresql://", "postgresql+psycopg://", 1)
    return url


engine = create_engine(_url(), pool_pre_ping=True, future=True)
