"""Registry of approved verification targets (security steering: dynamic
verification is restricted to approved samples and controlled paths)."""
from __future__ import annotations

from pathlib import Path

from pydantic import BaseModel

FIXTURES = Path(__file__).resolve().parents[3] / "fixtures"


class VerificationTarget(BaseModel):
    target_id: str
    # "postgres-app": contract-v1 application on PostgreSQL; "sqlite-module": module port on SQLite.
    modern_runtime: str = "postgres-app"
    legacy_dir: str
    modern_dir: str
    fixture_db_dir: str
    cases_path: str
    policy_path: str
    is_controlled_demonstration: bool
    label: str
    modern_description: str


def _inventory(target_id: str, modern: str, demo: bool, label: str, description: str,
               runtime: str = "postgres-app") -> VerificationTarget:
    return VerificationTarget(
        target_id=target_id, modern_runtime=runtime,
        legacy_dir=str(FIXTURES / "inventory-orders"),
        modern_dir=str(FIXTURES / "modern" / modern),
        fixture_db_dir=str(FIXTURES / "inventory-orders"),
        cases_path=str(FIXTURES / "differential" / "inventory-orders" / "cases.json"),
        policy_path=str(FIXTURES / "differential" / "inventory-orders" / "policy.json"),
        is_controlled_demonstration=demo,
        label=label,
        modern_description=description,
    )


TARGETS: dict[str, VerificationTarget] = {
    "inventory-orders": _inventory(
        "inventory-orders", "inventory-orders-fastapi", False,
        "Benchmark fixture",
        "Hand-written Python 3.11 + FastAPI + SQLAlchemy + PostgreSQL reference application "
        "(contract v1, app/core/*). Not AI-generated."),
    "inventory-orders-defective": _inventory(
        "inventory-orders-defective", "inventory-orders-fastapi-defective", True,
        "Controlled Demonstration - Seeded Defect",
        "Hand-written FastAPI + PostgreSQL reference application with a deliberately seeded "
        "integer-division defect in app/core/pricing.py. Not a spontaneous discovery."),
    "inventory-orders-port": _inventory(
        "inventory-orders-port", "inventory-orders-correct", False, "Benchmark fixture (module port)",
        "Hand-written Python 3 module port on SQLite (no FastAPI, no PostgreSQL).", runtime="sqlite-module"),
}


def get_target(target_id: str) -> VerificationTarget | None:
    return TARGETS.get(target_id)
