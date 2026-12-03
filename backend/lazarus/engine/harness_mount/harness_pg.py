"""In-container harness for modern applications on PostgreSQL (contract v1).

Never imported by the FastAPI process. Runs inside the modern runtime
container, attached only to an internal Docker network that holds a
throw-away PostgreSQL server.

Per case: reset the chunk database from the application's own
app/core/schema.sql plus the legacy seed data, call the app.core function,
snapshot the tables. Uses the same normalisation as the legacy harness.
"""
import importlib
import json
import os
import signal
import sys
import time
import uuid

sys.dont_write_bytecode = True
sys.path.insert(0, "/harness")
import harness as base  # noqa: E402  (shared, py2/py3-compatible helpers)

import psycopg  # noqa: E402

SERVER_URL = os.environ["VERIFY_PG_SERVER"]          # postgresql://user:pw@host:5432
CORE_MODULES = ("inventory", "orders", "pricing")


def _admin(sql):
    with psycopg.connect(SERVER_URL + "/postgres", autocommit=True) as conn:
        conn.execute(sql)


def _reset(db_url, schema_sql, seed_sql):
    with psycopg.connect(db_url, autocommit=True) as conn:
        conn.execute("DROP SCHEMA public CASCADE")
        conn.execute("CREATE SCHEMA public")
        conn.execute(schema_sql)
        conn.execute(seed_sql)


def _snapshot(db_url):
    state = {}
    with psycopg.connect(db_url) as conn:
        for table in base.SNAPSHOT_TABLES:
            cur = conn.execute("SELECT * FROM %s ORDER BY id" % table)
            cols = [d.name for d in cur.description]
            state[table] = [dict((c, base._normalise(v)) for c, v in zip(cols, row) if c not in base.VOLATILE_COLUMNS)
                            for row in cur.fetchall()]
    return state


def main():
    with open("/input/cases.json") as handle:
        payload = json.load(handle)
    with open("/source/app/core/schema.sql") as handle:
        schema_sql = handle.read()
    with open("/fixture_db/seed_data.sql") as handle:
        seed_sql = handle.read()

    db_name = "chunk_%s" % uuid.uuid4().hex[:12]
    _admin("CREATE DATABASE %s" % db_name)
    db_url = SERVER_URL + "/" + db_name
    os.environ["DATABASE_URL"] = db_url.replace("postgresql://", "postgresql+psycopg://", 1)
    try:
        sys.path.insert(0, "/source")
        db_module = importlib.import_module("app.core.db")
        modules = dict((m, importlib.import_module("app.core." + m)) for m in CORE_MODULES)
        signal.signal(signal.SIGALRM, base._alarm)
        for case in payload["cases"]:
            try:
                line = _run_case(case, modules, db_module, db_url, schema_sql, seed_sql)
            except BaseException as exc:
                line = {"case_id": case.get("case_id"), "harness_error": repr(exc)[:300]}
            sys.stdout.write(json.dumps(line, sort_keys=True) + "\n")
            sys.stdout.flush()
    finally:
        try:
            db_module.engine.dispose()
        except Exception:
            pass
        _admin("DROP DATABASE IF EXISTS %s WITH (FORCE)" % db_name)


def _run_case(case, modules, db_module, db_url, schema_sql, seed_sql):
    _reset(db_url, schema_sql, seed_sql)
    db_module.engine.dispose()     # no pooled connection survives a schema reset
    initial = _snapshot(db_url)
    steps_out = []
    started = time.time()
    for step in case["steps"]:
        result = {"return_value": None, "exception_type": None, "exception_message": None, "timed_out": False}
        try:
            module_name, func_name = base.OPERATIONS[step["op"]]
            func = getattr(modules[module_name], func_name)
            signal.alarm(base.CASE_TIMEOUT_S)
            try:
                result["return_value"] = base._normalise(func(**step.get("args", {})))
            finally:
                signal.alarm(0)
        except base.CaseTimeout as exc:
            result.update(timed_out=True, exception_type="CaseTimeout", exception_message=str(exc))
        except BaseException as exc:  # behaviour under test
            result["exception_type"] = exc.__class__.__name__
            result["exception_message"] = str(exc)[:500]
        result["db_state"] = _snapshot(db_url)
        steps_out.append(result)
    return {"case_id": case["case_id"], "steps": steps_out, "initial_db_state": initial,
            "duration_ms": round((time.time() - started) * 1000.0, 3)}


if __name__ == "__main__":
    main()
