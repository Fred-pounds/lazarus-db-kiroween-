"""In-container check of a synthesized application (never imported by the FastAPI process).

Runs inside the modern runtime image, attached only to an internal network holding a throw-away
PostgreSQL server. Prints ONE JSON line: {"checks": [{"name", "ok", "detail"}, ...]}.

Checks: every .py compiles; app.main imports; the Alembic migration produces exactly the schema
of app/core/schema.sql (and is idempotent and reversible); the generated test-suite passes."""
import json
import os
import subprocess
import sys
import uuid

sys.dont_write_bytecode = True
SRC = "/source"
SERVER = os.environ["VERIFY_PG_SERVER"]            # postgresql://user:pw@host:5432
CHECKS = []


def check(name):
    def wrap(fn):
        try:
            detail = fn()
            CHECKS.append({"name": name, "ok": True, "detail": detail or "ok"})
        except Exception as exc:                   # a failing check is a result, not a crash
            CHECKS.append({"name": name, "ok": False, "detail": ("%s: %s" % (type(exc).__name__, exc))[:900]})
        return fn
    return wrap


def new_database() -> str:
    import psycopg
    name = "chk_" + uuid.uuid4().hex[:10]
    with psycopg.connect(SERVER + "/postgres", autocommit=True) as conn:
        conn.execute("CREATE DATABASE " + name)
    return name


def url(db: str, driver: bool = True) -> str:
    base = SERVER.replace("postgresql://", "postgresql+psycopg://", 1) if driver else SERVER
    return "%s/%s" % (base, db)


def fingerprint(db: str) -> list:
    import psycopg
    with psycopg.connect(url(db, driver=False), autocommit=True) as conn:
        columns = conn.execute(
            "SELECT table_name, column_name, data_type, is_nullable, is_identity, column_default IS NOT NULL "
            "FROM information_schema.columns WHERE table_schema='public' AND table_name <> 'alembic_version' "
            "ORDER BY 1, 2").fetchall()
        constraints = conn.execute(
            "SELECT tc.table_name, tc.constraint_type, kcu.column_name FROM information_schema.table_constraints tc "
            "JOIN information_schema.key_column_usage kcu USING (constraint_name, table_schema) "
            "WHERE tc.table_schema='public' AND tc.table_name <> 'alembic_version' ORDER BY 1, 2, 3").fetchall()
    return [list(map(str, r)) for r in columns] + [["--"]] + [list(map(str, r)) for r in constraints]


@check("every Python file compiles")
def _compile():
    count = 0
    for root, _, files in os.walk(SRC):
        if "/.kiro" in root:
            continue
        for f in files:
            if f.endswith(".py"):
                path = os.path.join(root, f)
                compile(open(path).read(), path, "exec")
                count += 1
    return "%d files" % count


@check("app.main imports and exposes the routes")
def _import():
    os.environ["DATABASE_URL"] = url(new_database())
    sys.path.insert(0, SRC)
    import app.main as main
    paths = sorted(main.app.openapi()["paths"])
    if not paths:
        raise RuntimeError("the application exposes no routes")
    return "%d paths" % len(paths)


@check("Alembic migration builds exactly the schema of app/core/schema.sql, twice, and reverses")
def _alembic():
    import psycopg
    from alembic import command
    from alembic.config import Config

    reference = new_database()
    with psycopg.connect(url(reference, driver=False), autocommit=True) as conn:
        conn.execute(open(SRC + "/app/core/schema.sql").read())
    migrated = new_database()
    os.environ["DATABASE_URL"] = url(migrated)
    cfg = Config(SRC + "/alembic.ini")
    cfg.set_main_option("script_location", SRC + "/alembic")
    command.upgrade(cfg, "head")
    command.upgrade(cfg, "head")                                    # idempotent: second run is a no-op
    expected, actual = fingerprint(reference), fingerprint(migrated)
    if expected != actual:
        only_ref = [r for r in expected if r not in actual][:3]
        only_mig = [r for r in actual if r not in expected][:3]
        raise RuntimeError("schemas differ. only in schema.sql: %s; only in migration: %s" % (only_ref, only_mig))
    command.downgrade(cfg, "base")
    left = [r for r in fingerprint(migrated) if r != ["--"]]
    if left:
        raise RuntimeError("downgrade left objects behind: %s" % left[:3])
    return "%d columns match" % len([r for r in expected if len(r) > 1 and r != ["--"]])


@check("generated tests pass against PostgreSQL")
def _pytest():
    env = dict(os.environ, DATABASE_URL=url(new_database()), PYTHONDONTWRITEBYTECODE="1")
    proc = subprocess.run([sys.executable, "-m", "pytest", SRC + "/tests", "-q", "-p", "no:cacheprovider",
                           "--rootdir", SRC, "--tb=short", "-W", "ignore"], capture_output=True, text=True, env=env,
                          cwd="/tmp", timeout=170)
    tail = "\n".join((proc.stdout + proc.stderr).strip().splitlines()[-18:])
    if proc.returncode != 0:
        raise RuntimeError(tail)
    return tail.splitlines()[-1] if tail else "passed"


print(json.dumps({"checks": CHECKS}))
