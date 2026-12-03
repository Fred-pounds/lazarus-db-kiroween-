"""In-container execution harness.

SECURITY / COMPATIBILITY NOTES
* This file is NEVER imported by the FastAPI process. It is mounted read-only
  into an isolated container and run with `python /harness/harness.py`.
* It must run unchanged under CPython 2.7 and CPython 3.x, so the legacy
  baseline and the modern implementation go through identical harness code.
  No f-strings, no type annotations, no py3-only stdlib.

Protocol: reads /input/cases.json, writes one JSON object per line to stdout.
"""
from __future__ import print_function

import json
import os
import signal
import sys
import time

SOURCE_DIR = "/source"
FIXTURE_DB_DIR = "/fixture_db"
WORK_DB = "/tmp/work.db"
CASE_TIMEOUT_S = 10
SNAPSHOT_TABLES = ("products", "orders", "order_items")
# Columns holding wall-clock values; explicitly excluded from state comparison.
VOLATILE_COLUMNS = ("created_at",)

OPERATIONS = {
    "get_product": ("inventory", "get_product"),
    "get_all_products": ("inventory", "get_all_products"),
    "update_stock": ("inventory", "update_stock"),
    "add_product": ("inventory", "add_product"),
    "get_discount_tier": ("pricing", "get_discount_tier"),
    "calculate_discount": ("pricing", "calculate_discount"),
    "round_currency": ("pricing", "round_currency"),
    "create_order": ("orders", "create_order"),
    "cancel_order": ("orders", "cancel_order"),
    "get_order": ("orders", "get_order"),
    "list_orders": ("orders", "list_orders"),
}


class CaseTimeout(Exception):
    pass


def _alarm(signum, frame):
    raise CaseTimeout("case exceeded %d s" % CASE_TIMEOUT_S)


def _normalise(value):
    """Convert a return value to plain JSON types (tuples -> lists, long -> int)."""
    if isinstance(value, (list, tuple)):
        return [_normalise(v) for v in value]
    if isinstance(value, dict):
        return dict((str(k), _normalise(v)) for k, v in value.items())
    if isinstance(value, bool) or value is None or isinstance(value, float):
        return value
    try:
        integer_types = (int, long)  # noqa: F821  (py2)
    except NameError:
        integer_types = (int,)
    if isinstance(value, integer_types):
        return int(value)
    try:
        text_type = unicode  # noqa: F821  (py2)
    except NameError:
        text_type = str
    if isinstance(value, text_type):
        return value
    if isinstance(value, (bytes, bytearray)):
        return bytes(value).decode("utf-8", "replace")
    return repr(value)


def _reset_database(sqlite3):
    if os.path.exists(WORK_DB):
        os.remove(WORK_DB)
    conn = sqlite3.connect(WORK_DB)
    for name in ("schema.sql", "seed_data.sql"):
        with open(os.path.join(FIXTURE_DB_DIR, name)) as handle:
            conn.executescript(handle.read())
    conn.commit()
    conn.close()


def _snapshot(sqlite3):
    conn = sqlite3.connect(WORK_DB)
    state = {}
    try:
        for table in SNAPSHOT_TABLES:
            cursor = conn.execute("SELECT * FROM %s ORDER BY id" % table)
            columns = [d[0] for d in cursor.description]
            rows = []
            for row in cursor.fetchall():
                rows.append(dict(
                    (c, _normalise(v)) for c, v in zip(columns, row)
                    if c not in VOLATILE_COLUMNS
                ))
            state[table] = rows
    finally:
        conn.close()
    return state


def _run_case(case, modules, sqlite3):
    _reset_database(sqlite3)
    initial_state = _snapshot(sqlite3)
    steps_out = []
    started = time.time()
    for step in case["steps"]:
        result = {"return_value": None, "exception_type": None,
                  "exception_message": None, "timed_out": False}
        op = step.get("op")
        try:
            if op not in OPERATIONS:
                raise KeyError("unknown operation %r" % (op,))
            module_name, func_name = OPERATIONS[op]
            func = getattr(modules[module_name], func_name)
            signal.alarm(CASE_TIMEOUT_S)
            try:
                result["return_value"] = _normalise(func(**step.get("args", {})))
            finally:
                signal.alarm(0)
        except CaseTimeout as exc:
            result["timed_out"] = True
            result["exception_type"] = "CaseTimeout"
            result["exception_message"] = str(exc)
        except BaseException as exc:  # noqa: B902 - behaviour under test, record it
            result["exception_type"] = exc.__class__.__name__
            result["exception_message"] = str(exc)[:500]
        try:
            result["db_state"] = _snapshot(sqlite3)
        except Exception as exc:
            result["db_state"] = None
            result["exception_message"] = "snapshot failed: %s" % exc
        steps_out.append(result)
    return {"case_id": case["case_id"], "steps": steps_out, "initial_db_state": initial_state,
            "duration_ms": round((time.time() - started) * 1000.0, 3)}


def main():
    import sqlite3

    sys.dont_write_bytecode = True
    sys.path.insert(0, SOURCE_DIR)
    with open("/input/cases.json") as handle:
        payload = json.load(handle)

    import db as db_module
    db_module.DB_PATH = WORK_DB
    import inventory
    import orders
    import pricing
    modules = {"inventory": inventory, "orders": orders, "pricing": pricing}

    signal.signal(signal.SIGALRM, _alarm)
    for case in payload["cases"]:
        try:
            line = _run_case(case, modules, sqlite3)
        except BaseException as exc:  # harness-level failure for this case
            line = {"case_id": case.get("case_id"), "harness_error": repr(exc)[:300]}
        sys.stdout.write(json.dumps(line, sort_keys=True) + "\n")
        sys.stdout.flush()


if __name__ == "__main__":
    main()
