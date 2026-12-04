"""Database engine (Lazarus contract v1: module-level `engine` from DATABASE_URL)."""
import os

from sqlalchemy import create_engine

_url = os.environ.get("DATABASE_URL", "postgresql+psycopg://lazarus:lazarus@localhost:5432/lazarus")
if _url.startswith("postgresql://"):
    _url = _url.replace("postgresql://", "postgresql+psycopg://", 1)
engine = create_engine(_url, pool_pre_ping=True, future=True)
