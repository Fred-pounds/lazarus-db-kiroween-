# Inventory & Orders - hand-written reference modernization

Hand-written (not AI-generated) Python 3.11 + FastAPI + SQLAlchemy + PostgreSQL
port of `fixtures/inventory-orders`. It implements Lazarus verification
contract v1 (`app/core/*` mirrors the legacy module functions) and is the
benchmark target for the differential verifier. Intentional change SEC-001:
all SQL uses bound parameters.
