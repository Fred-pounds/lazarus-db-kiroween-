"""Checks of synthesized applications (T-40 / T-102): compile, import, migrate, HTTP contract tests,
plus static claims. Each defect class that bit a real model-generated app is injected and must be caught."""
from __future__ import annotations

import re
import shutil
from pathlib import Path

import pytest

from lazarus.engine.appcheck import failures, run_app_checks, static_checks
from lazarus.engine.runner import DockerSandboxRunner, SandboxError
from lazarus.engine.targets import FIXTURES
from lazarus.models.synthesis import SynthesisChange, SynthesisChangeType

REFERENCE = FIXTURES / "modern" / "inventory-orders-fastapi"
LEGACY = str(FIXTURES / "inventory-orders")


def _copy(tmp_path: Path) -> Path:
    dest = tmp_path / "app_copy"
    shutil.copytree(REFERENCE, dest, ignore=shutil.ignore_patterns("__pycache__"))
    return dest


def _edit(path: Path, old: str, new: str) -> None:
    text = path.read_text()
    assert old in text, "mutation anchor %r not found in %s" % (old, path.name)
    path.write_text(text.replace(old, new, 1))


# ------------------------------------------------------------------ static claims (no Docker)
def test_reference_application_makes_no_unsupported_static_claims():
    assert all(c.ok for c in static_checks(REFERENCE, [])), [c for c in static_checks(REFERENCE, []) if not c.ok]


def test_interpolated_sql_in_generated_code_is_reported(tmp_path):
    app = _copy(tmp_path)
    (app / "app/core/extra.py").write_text(
        "from sqlalchemy import text\nfrom app.core.db import engine\n"
        "def lookup(name):\n    with engine.connect() as c:\n"
        "        return c.execute(text(\"SELECT * FROM products WHERE name = '%s'\" % name)).first()\n")
    bad = [c for c in static_checks(app, []) if not c.ok]
    assert [c.name for c in bad] == ["generated code builds no SQL by string interpolation"]
    assert "extra.py" in bad[0].detail


ARGON = SynthesisChange(change_type=SynthesisChangeType.INTENTIONAL_SECURITY_IMPROVEMENT, rule_id="BR-1",
                        description="d", legacy_pattern="hashlib.md5", modern_pattern="argon2.PasswordHasher",
                        rationale="r")


def test_argon2_claim_is_checked_against_the_code(tmp_path):
    app = _copy(tmp_path)
    claim = [c for c in static_checks(app, [ARGON]) if "Argon2id" in c.name][0]
    assert not claim.ok and "never imported" in claim.detail            # claimed, but the code does not use it
    (app / "app/core/auth.py").write_text("from argon2 import PasswordHasher\nph = PasswordHasher()\n"
                                          "def hash_password(p):\n    return ph.hash(p)\n")
    assert [c for c in static_checks(app, [ARGON]) if "Argon2id" in c.name][0].ok
    (app / "app/core/legacy_auth.py").write_text("import hashlib\ndef h(p):\n    return hashlib.md5(p).hexdigest()\n")
    still = [c for c in static_checks(app, [ARGON]) if "Argon2id" in c.name][0]
    assert not still.ok and "legacy_auth.py" in still.detail


def test_weak_hashing_is_reported_even_without_a_recorded_claim(tmp_path):
    app = _copy(tmp_path)
    (app / "app/core/h.py").write_text("import hashlib\ndef h(p):\n    return hashlib.sha1(p).hexdigest()\n")
    assert [c.name for c in static_checks(app, []) if not c.ok] == ["no weak password hashing in generated code"]


def test_failures_summarize_each_failed_check_in_one_line():
    from lazarus.models.synthesis import AppCheck
    out = failures([AppCheck(name="ok one", ok=True, detail=""), AppCheck(name="bad", ok=False, detail="first\nsecond")])
    assert out == ["generated application check failed - bad: first"]


# ------------------------------------------------------------------ sandboxed execution (Docker)
@pytest.fixture(scope="module")
def runner():
    r = DockerSandboxRunner(LEGACY, modern_runtime="postgres-app")
    try:
        r._docker()
    except SandboxError as exc:
        pytest.skip(str(exc)[:150])
    yield r
    r.close()


def _checks(runner, app: Path):
    return {c["name"].split(" ")[0] + " " + c["name"].split(" ")[1]: c for c in runner.run_appcheck(str(app))}


@pytest.mark.integration
class TestSandboxedChecks:
    def test_the_reference_application_passes_every_check(self, runner):
        results = runner.run_appcheck(str(REFERENCE))
        assert len(results) == 4 and all(c["ok"] for c in results), [c for c in results if not c["ok"]]

    def test_route_that_turns_an_int_into_a_float_is_caught(self, runner, tmp_path):
        """The bug found in the first real Gemini-generated app: 45 became 45.0 in the HTTP layer."""
        app = _copy(tmp_path)
        _edit(app / "app/schemas.py", "    total_amount: int\n", "    total_amount: float\n")
        failed = [c for c in runner.run_appcheck(str(app)) if not c["ok"]]
        assert [c["name"] for c in failed] == ["generated tests pass against PostgreSQL"]
        assert "changed numeric type" in failed[0]["detail"] and "/quote" in failed[0]["detail"]

    def test_route_that_crashes_is_caught(self, runner, tmp_path):
        app = _copy(tmp_path)
        _edit(app / "app/main.py", "def list_orders():\n    return orders.list_orders()", "def list_orders():\n    return 1 / 0")
        failed = [c for c in runner.run_appcheck(str(app)) if not c["ok"]]
        assert failed and "GET /orders -> HTTP 500" in failed[0]["detail"]

    def test_migration_missing_a_column_is_caught(self, runner, tmp_path):
        app = _copy(tmp_path)
        _edit(app / "alembic/versions/0001_initial.py", ", description TEXT", "")
        failed = [c for c in runner.run_appcheck(str(app)) if not c["ok"]]
        assert [c["name"][:17] for c in failed] == ["Alembic migration"]
        assert "schemas differ" in failed[0]["detail"] and "description" in failed[0]["detail"]

    def test_migration_that_cannot_be_reversed_is_caught(self, runner, tmp_path):
        app = _copy(tmp_path)
        text = (app / "alembic/versions/0001_initial.py").read_text()
        (app / "alembic/versions/0001_initial.py").write_text(re.sub(r"DOWNGRADE = \[.*?\]\n", "DOWNGRADE = []\n", text, flags=re.S))
        failed = [c for c in runner.run_appcheck(str(app)) if not c["ok"]]
        assert failed and "downgrade left objects behind" in failed[0]["detail"]

    def test_syntax_error_and_missing_router_are_caught_without_crashing_the_checker(self, runner, tmp_path):
        app = _copy(tmp_path)
        (app / "app/core/pricing.py").write_text((app / "app/core/pricing.py").read_text() + "\ndef broken(:\n")
        results = runner.run_appcheck(str(app))
        assert len(results) == 4
        assert not results[0]["ok"] and "SyntaxError" in results[0]["detail"] and not results[1]["ok"]

    def test_end_to_end_helper_combines_static_and_sandbox_checks(self, runner, tmp_path):
        checks = run_app_checks(REFERENCE, [], LEGACY, runner=runner)
        assert [c.ok for c in checks] == [True] * 5 and checks[0].name.startswith("generated code builds no SQL")
