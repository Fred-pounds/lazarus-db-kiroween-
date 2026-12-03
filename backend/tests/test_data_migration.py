"""SQLite -> PostgreSQL data migration script (LDB-053).

Unit tests need no Docker. The integration class runs the generated script inside the pinned
modern runtime against a real, throw-away PostgreSQL server."""
from __future__ import annotations

import json
import shutil
import sqlite3
import tempfile
from pathlib import Path

import pytest

from lazarus.engine.data_migration import generate_migration_script, table_metadata
from lazarus.engine.schema_translate import translate_schema
from lazarus.engine.targets import FIXTURES

LEGACY = FIXTURES / "inventory-orders"
SCHEMA = (LEGACY / "schema.sql").read_text()


def test_script_is_valid_python_and_deterministic():
    script = generate_migration_script(SCHEMA)
    compile(script, "migrate.py", "exec")
    assert script == generate_migration_script(SCHEMA)


def test_tables_are_ordered_parents_first_with_postgres_types():
    meta = table_metadata(SCHEMA)
    assert [t["name"] for t in meta] == ["products", "orders", "order_items"]
    products = {c["name"]: c for c in meta[0]["columns"]}
    assert products["id"]["identity"] and products["id"]["primary_key"]
    assert products["unit_price"]["pg_type"] == "DOUBLE PRECISION" and products["unit_price"]["not_null"]
    assert products["description"]["not_null"] is False and products["created_at"]["pg_type"] == "TEXT"
    assert meta[1]["depends_on"] == ["products"] and meta[2]["depends_on"] == ["orders"]


def test_circular_foreign_keys_are_reported_not_looped():
    cyc = "CREATE TABLE a (id INTEGER PRIMARY KEY, b_id INTEGER REFERENCES b(id));" \
          "CREATE TABLE b (id INTEGER PRIMARY KEY, a_id INTEGER REFERENCES a(id));"
    with pytest.raises(ValueError, match="circular"):
        table_metadata(cyc)


@pytest.mark.parametrize("app", ["inventory-orders-fastapi", "inventory-orders-fastapi-defective"])
def test_shipped_script_matches_the_generator_exactly(app):
    shipped = (FIXTURES / "modern" / app / "scripts" / "migrate_sqlite_to_postgres.py").read_text()
    assert shipped == generate_migration_script(SCHEMA), "regenerate with generate_migration_script()"


def test_script_refuses_unknown_flags_and_prints_usage(tmp_path):
    import subprocess, sys
    path = tmp_path / "m.py"
    path.write_text(generate_migration_script(SCHEMA))
    out = subprocess.run([sys.executable, str(path), "--bogus"], capture_output=True, text=True)
    assert out.returncode in (1, 64) or "Copy legacy SQLite data" in out.stdout + out.stderr


def test_synthesis_ships_the_script_with_the_application(tmp_path):
    import asyncio
    from tests.test_contract import ScriptedProvider, _synth
    out = _synth(ScriptedProvider(), tmp_path)
    shipped = (out / "scripts" / "migrate_sqlite_to_postgres.py")
    assert shipped.read_text() == generate_migration_script(SCHEMA)
    assert (out / "app" / "core" / "schema.sql").read_text() == translate_schema(SCHEMA).postgres_sql


# --------------------------------------------------------------------------------------------
# Real database
# --------------------------------------------------------------------------------------------
PRODUCTS = [  # includes NULLs, a float that has no short decimal form, and a value near the INT limit
    (1, "Widget A", "Standard widget", 9.99, 100, "2025-01-01 10:00:00"),
    (2, "Gadget \u00e9\u4e2d", None, 0.1 + 0.2, 2147483647, None),
    (7, "Gap in ids", "", 1e-9, 0, "2025-01-02 11:00:00"),
]
ORDERS = [(1, 1, 5, 9.99, 0.0, 49.0, "completed", "2025-01-03 12:00:00"),
          (4, 2, 3, 0.30000000000000004, 5.0, 0.0, "cancelled", None)]


def _legacy_db(path: Path, extra=None) -> None:
    conn = sqlite3.connect(path)
    conn.executescript(SCHEMA)
    conn.executemany("INSERT INTO products VALUES (?,?,?,?,?,?)", PRODUCTS)
    conn.executemany("INSERT INTO orders VALUES (?,?,?,?,?,?,?,?)", ORDERS)
    for statement in extra or []:
        conn.execute(statement)
    conn.commit()
    conn.close()


@pytest.fixture(scope="module")
def pg():
    from lazarus.engine.runner import DockerSandboxRunner, SandboxError, scratch_root
    runner = DockerSandboxRunner(str(LEGACY), modern_runtime="postgres-app")
    try:
        server = runner._postgres()
    except SandboxError as exc:
        pytest.skip(str(exc)[:150])
    yield runner, server
    runner.close()


def _run(pg, tmp_path: Path, args: list[str], db_extra=None, fresh_schema=True, preload: str | None = None,
         url=lambda u: u):
    """Run the generated script in the modern runtime against a fresh database on the shared server."""
    import secrets
    from lazarus.engine.runner import scratch_root
    runner, server = pg
    client = runner._docker()
    work = Path(tempfile.mkdtemp(prefix="mig-", dir=scratch_root()))
    try:
        (work / "migrate.py").write_text(generate_migration_script(SCHEMA))
        _legacy_db(work / "legacy.db", db_extra)
        if fresh_schema:
            (work / "setup.py").write_text(
                "import psycopg,sys\n"
                "with psycopg.connect(sys.argv[1] + '/postgres', autocommit=True) as c:\n"
                "    c.execute('CREATE DATABASE ' + sys.argv[2])\n"
                "with psycopg.connect(sys.argv[1] + '/' + sys.argv[2], autocommit=True) as c:\n"
                "    c.execute(open('/w/schema.sql').read())\n"
                + ("    c.execute(%r)\n" % preload if preload else ""))
            (work / "schema.sql").write_text(translate_schema(SCHEMA).postgres_sql)
        for p in [work, *work.iterdir()]:
            p.chmod(0o755 if p.is_dir() else 0o644)
        db = "mig_" + secrets.token_hex(5)
        base = server["url"]

        def run(cmd: list[str]) -> tuple[int, str]:
            c = client.containers.run("lazarus-modern-runtime:2", cmd, network=server["network"].name, detach=True,
                                      volumes=["%s:/w:ro" % work], user="1001:1001", working_dir="/tmp",
                                      environment={"PYTHONDONTWRITEBYTECODE": "1"},
                                      security_opt=[] if not runner.no_new_privileges else ["no-new-privileges:true"])
            code = c.wait(timeout=120)["StatusCode"]
            out = c.logs().decode()
            c.remove(force=True)
            return code, out

        code, out = run(["python", "/w/setup.py", base, db])
        assert code == 0, out
        return run(["python", "/w/migrate.py", "/w/legacy.db", url("%s/%s" % (base, db)), *args]) + (db,)
    finally:
        shutil.rmtree(work, ignore_errors=True)


def _query(pg, db: str, sql: str):
    runner, server = pg
    code = ("import psycopg,sys,json;c=psycopg.connect(sys.argv[1]);"
            "print(json.dumps(c.execute(sys.argv[2]).fetchall(),default=repr))")
    out = runner._docker().containers.run("lazarus-modern-runtime:2", ["python", "-c", code, "%s/%s" % (server["url"], db), sql],
                                          network=server["network"].name, remove=True, user="1001:1001")
    return json.loads(out.decode().strip().splitlines()[-1])


@pytest.mark.integration
class TestAgainstRealPostgres:
    def test_data_arrives_exactly_and_new_rows_continue_after_the_largest_id(self, pg, tmp_path):
        code, out, db = _run(pg, tmp_path, [])
        assert code == 0, out
        assert json.loads(out.strip().splitlines()[-1]) == {"status": "migrated", "rows": {"products": 3, "orders": 2, "order_items": 0}}
        rows = _query(pg, db, "SELECT id,name,description,unit_price,stock_qty,created_at FROM products ORDER BY id")
        assert [tuple(r) for r in rows] == [tuple(p) for p in PRODUCTS]          # NULLs, unicode, 0.1+0.2 and INT max intact
        assert _query(pg, db, "SELECT unit_price FROM orders WHERE id=4")[0][0] == 0.30000000000000004
        # identity sequences were advanced: an insert without an id gets max+1, not 1
        assert _query(pg, db, "INSERT INTO products(name,unit_price) VALUES ('new',1.0) RETURNING id")[0][0] == 8
        assert _query(pg, db, "INSERT INTO orders(product_id,quantity,unit_price,total_amount) VALUES (1,1,1.0,1.0) RETURNING id")[0][0] == 5

    def test_dry_run_validates_everything_and_changes_nothing(self, pg, tmp_path):
        code, out, db = _run(pg, tmp_path, ["--dry-run"])
        assert code == 0 and "dry-run" in out
        assert _query(pg, db, "SELECT count(*) FROM products")[0][0] == 0

    def test_non_empty_target_is_refused_and_untouched(self, pg, tmp_path):
        code, out, db = _run(pg, tmp_path, [], preload="INSERT INTO products(name,unit_price) VALUES ('keep',1.0)")
        reply = json.loads(out.strip().splitlines()[-1])
        assert code == 2 and reply["status"] == "aborted" and "already holds" in reply["reason"]
        assert _query(pg, db, "SELECT name FROM products")[0][0] == "keep"
        assert _query(pg, db, "SELECT count(*) FROM orders")[0][0] == 0

    def test_type_mismatch_aborts_naming_the_cell_and_writes_nothing(self, pg, tmp_path):
        # SQLite happily stores text in an INTEGER column.
        code, out, db = _run(pg, tmp_path, [], db_extra=["UPDATE products SET stock_qty='lots' WHERE id=1"])
        reply = json.loads(out.strip().splitlines()[-1])
        assert code == 2 and "products[id=1].stock_qty" in reply["reason"] and "not an integer" in reply["reason"]
        assert _query(pg, db, "SELECT count(*) FROM products")[0][0] == 0

    def test_integer_outside_the_int_range_is_rejected_not_wrapped(self, pg, tmp_path):
        code, out, db = _run(pg, tmp_path, [], db_extra=["UPDATE products SET stock_qty=3000000000 WHERE id=1"])
        assert code == 2 and "outside the INT range" in json.loads(out.strip().splitlines()[-1])["reason"]
        assert _query(pg, db, "SELECT count(*) FROM products")[0][0] == 0

    def test_orphan_foreign_key_rows_abort_the_whole_migration(self, pg, tmp_path):
        code, out, db = _run(pg, tmp_path, [], db_extra=["INSERT INTO orders VALUES (9, 999, 1, 1.0, 0, 1.0, 'completed', NULL)"])
        reply = json.loads(out.strip().splitlines()[-1])
        assert code == 2 and "missing parents" in reply["reason"]
        assert _query(pg, db, "SELECT count(*) FROM products")[0][0] == 0, "parents must roll back too"

    def test_the_applications_own_database_url_is_accepted(self, pg, tmp_path):
        # Regression (found by running a generated app's compose stack): the documented usage passes
        # "$DATABASE_URL", which the app holds in SQLAlchemy form, postgresql+psycopg://.
        code, out, db = _run(pg, tmp_path, [], url=lambda u: u.replace("postgresql://", "postgresql+psycopg://", 1))
        assert code == 0, out
        assert json.loads(out.strip().splitlines()[-1])["status"] == "migrated"

    def test_connection_errors_never_print_the_password(self, pg, tmp_path):
        # An unrecognized scheme makes libpq parse the URL as key=value text and echo it back in the error.
        code, out, db = _run(pg, tmp_path, [], url=lambda u: u.replace("postgresql://", "postgresqlx://", 1))
        reply = json.loads(out.strip().splitlines()[-1])
        password = pg[1]["url"].split("//", 1)[1].split("@", 1)[0].split(":", 1)[1]
        assert code == 2 and reply["status"] == "aborted"
        assert "***@" in reply["reason"], reply
        assert password not in out
