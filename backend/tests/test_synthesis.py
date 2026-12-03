"""Tests for Stage 4 — Modern Application Synthesis (Milestone 5)."""
from __future__ import annotations

import asyncio
import json
from datetime import datetime, timezone
from pathlib import Path
from typing import Any
from unittest.mock import AsyncMock, MagicMock

import pytest

from lazarus.models.autopsy import ColumnDefinition, RuleCategory
from lazarus.models.common import ConfidenceLevel
from lazarus.models.dna import (
    BusinessRule,
    DatabaseEntity,
    SoftwareDNA,
    SourceEvidence,
    StateTransition,
    VerificationStatus,
)
from lazarus.models.specs import SpecArtifacts, TraceabilityLink, TraceabilityMap
from lazarus.models.synthesis import (
    GeneratedFile,
    SynthesisChange,
    SynthesisChangeType,
    SynthesisResult,
)
from lazarus.pipeline.synthesis import ApplicationSynthesizer

NOW = datetime(2024, 6, 1, 12, 0, 0, tzinfo=timezone.utc)


# ---------------------------------------------------------------------------
# Factories
# ---------------------------------------------------------------------------


def _make_rule(
    rule_id: str,
    name: str = "Test rule",
    category: RuleCategory = RuleCategory.BUSINESS_LOGIC,
    description: str = "A test business rule",
) -> BusinessRule:
    return BusinessRule(
        rule_id=rule_id,
        name=name,
        description=description,
        category=category,
        inputs=["input_a"],
        outputs=["output_b"],
        preconditions=[],
        postconditions=[],
        invariants=[],
        error_behavior=["Raise ValueError on bad input"],
        source_evidence=[SourceEvidence(file_path="app.py", line_start=1, line_end=5, snippet="x=1")],
        confidence=ConfidenceLevel.HIGH,
        verification_status=VerificationStatus.PENDING,
        unresolved_ambiguities=[],
        inference_basis="code_behavior",
    )


def _make_entity(entity_id: str, table: str) -> DatabaseEntity:
    return DatabaseEntity(
        entity_id=entity_id,
        table_name=table,
        columns=[
            ColumnDefinition(name="id", type="INTEGER", nullable=False, primary_key=True),
            ColumnDefinition(name="name", type="TEXT", nullable=False, primary_key=False),
        ],
        relationships=[],
        invariants=[],
        source_evidence=[],
    )


def _make_dna(rules: list[BusinessRule] | None = None) -> SoftwareDNA:
    if rules is None:
        rules = [_make_rule("BR-aabbccdd-0001")]
    return SoftwareDNA(
        job_id="test-job",
        completed_at=NOW,
        source_hash="abc123",
        business_rules=rules,
        database_entities=[_make_entity("E-001", "products"), _make_entity("E-002", "orders")],
        state_transitions=[],
        business_invariants=["All prices > 0"],
        extraction_model="test-model",
        extraction_confidence=ConfidenceLevel.HIGH,
    )


def _make_specs(job_id: str = "test-job") -> SpecArtifacts:
    tmap = TraceabilityMap(job_id=job_id, links={}, generated_at=NOW)
    return SpecArtifacts(
        job_id=job_id,
        completed_at=NOW,
        requirements_md="<!-- AI-generated -->\n### REQ-001\n",
        design_md="# Design\n",
        tasks_md="# Tasks\n- [ ] Task 1: Setup\n",
        traceability_map=tmap,
        generation_model="GeminiProvider",
    )


def _bundle():
    """A small legacy source bundle: one business module and its schema."""
    from lazarus.models.source import DetectedLanguage, SourceBundle, SourceFile
    files = [
        SourceFile(path="pricing.py", language=DetectedLanguage.PYTHON2, size_bytes=60,
                   content="def calculate_discount(quantity, unit_price):\n    return quantity / 2\n"),
        SourceFile(path="schema.sql", language=DetectedLanguage.SQL, size_bytes=60,
                   content="CREATE TABLE products (id INTEGER PRIMARY KEY, name TEXT NOT NULL);\n"),
    ]
    return SourceBundle(job_id="test-job", files=files, root_hash="h", file_count=2,
                        detected_primary_language=DetectedLanguage.PYTHON2)


def _make_mock_provider(response: str = "# generated code\npass\n") -> Any:
    provider = MagicMock()
    provider.complete_text = AsyncMock(return_value=response)
    return provider


# ---------------------------------------------------------------------------
# T-42: SynthesisResult round-trips through JSON
# ---------------------------------------------------------------------------


class TestSynthesisResultRoundtrip:
    def test_round_trips_model_dump(self):
        original = SynthesisResult(
            job_id="job-1",
            completed_at=NOW,
            files=[
                GeneratedFile(
                    path="app/models.py",
                    content="# models",
                    file_type="model",
                    rule_ids=["BR-001"],
                )
            ],
            synthesis_changes=[
                SynthesisChange(
                    change_type=SynthesisChangeType.BEHAVIOR_PRESERVED,
                    rule_id="BR-001",
                    description="Integer division preserved",
                    legacy_pattern="x / y",
                    modern_pattern="x // y",
                    rationale="Python 2 / truncates; Python 3 / returns float",
                )
            ],
            generation_model="GeminiProvider",
            docker_compose_valid=True,
            baseline_hash=None,
        )
        restored = SynthesisResult.model_validate(original.model_dump())
        assert restored == original

    def test_round_trips_json_string(self):
        original = SynthesisResult(
            job_id="job-2",
            completed_at=NOW,
            files=[],
            synthesis_changes=[],
            generation_model="OpenAIProvider",
            docker_compose_valid=False,
            baseline_hash="deadbeef",
        )
        restored = SynthesisResult.model_validate_json(original.model_dump_json())
        assert restored.job_id == original.job_id
        assert restored.baseline_hash == original.baseline_hash


# ---------------------------------------------------------------------------
# T-42: Integer division rules → BEHAVIOR_PRESERVED
# ---------------------------------------------------------------------------


class TestIntegerDivisionChanges:
    def test_boundary_condition_rule_produces_behavior_preserved_change(self):
        int_div_rule = _make_rule(
            "BR-aabbccdd-0001",
            name="Calculate discount",
            category=RuleCategory.BOUNDARY_CONDITION,
            description="Calculate discount with integer division",
        )
        dna = _make_dna(rules=[int_div_rule])
        specs = _make_specs()
        provider = _make_mock_provider()

        synthesizer = ApplicationSynthesizer(provider)
        result = asyncio.run(synthesizer.synthesize(dna, specs, "test-job", "/tmp/test-synth", bundle=_bundle()))

        preserved = [
            c for c in result.synthesis_changes
            if c.change_type == SynthesisChangeType.BEHAVIOR_PRESERVED
        ]
        assert len(preserved) >= 1

    def test_integer_division_description_in_rule_produces_behavior_preserved(self):
        int_div_rule = _make_rule(
            "BR-aabbccdd-0002",
            name="Apply pricing",
            category=RuleCategory.BUSINESS_LOGIC,
            description="Uses integer division to calculate price in cents",
        )
        dna = _make_dna(rules=[int_div_rule])
        specs = _make_specs()
        provider = _make_mock_provider()

        synthesizer = ApplicationSynthesizer(provider)
        result = asyncio.run(synthesizer.synthesize(dna, specs, "test-job", "/tmp/test-synth", bundle=_bundle()))

        preserved = [
            c for c in result.synthesis_changes
            if c.change_type == SynthesisChangeType.BEHAVIOR_PRESERVED
        ]
        assert len(preserved) >= 1

    def test_behavior_preserved_change_has_correct_patterns(self):
        int_div_rule = _make_rule(
            "BR-aabbccdd-0001",
            category=RuleCategory.BOUNDARY_CONDITION,
        )
        dna = _make_dna(rules=[int_div_rule])
        specs = _make_specs()
        provider = _make_mock_provider()

        synthesizer = ApplicationSynthesizer(provider)
        result = asyncio.run(synthesizer.synthesize(dna, specs, "test-job", "/tmp/test-synth", bundle=_bundle()))

        preserved = [
            c for c in result.synthesis_changes
            if c.change_type == SynthesisChangeType.BEHAVIOR_PRESERVED
        ]
        assert preserved, "No BEHAVIOR_PRESERVED change found"
        c = preserved[0]
        assert "//" in c.modern_pattern
        assert "/" in c.legacy_pattern
        assert "integer division" in c.legacy_pattern.lower() or "integer" in c.rationale.lower()


# ---------------------------------------------------------------------------
# T-42: Security rules → INTENTIONAL_SECURITY_IMPROVEMENT
# ---------------------------------------------------------------------------


class TestSecurityChanges:
    def test_security_category_rule_produces_security_improvement(self):
        sec_rule = _make_rule(
            "BR-aabbccdd-0001",
            name="Authenticate user",
            category=RuleCategory.SECURITY,
            description="Verify the user password hash against the stored value",
        )
        dna = _make_dna(rules=[sec_rule])
        specs = _make_specs()
        provider = _make_mock_provider()

        synthesizer = ApplicationSynthesizer(provider)
        result = asyncio.run(synthesizer.synthesize(dna, specs, "test-job", "/tmp/test-synth", bundle=_bundle()))

        security = [
            c for c in result.synthesis_changes
            if c.change_type == SynthesisChangeType.INTENTIONAL_SECURITY_IMPROVEMENT
        ]
        assert len(security) >= 1

    def test_password_in_description_produces_security_improvement(self):
        sec_rule = _make_rule(
            "BR-aabbccdd-0001",
            name="Store password",
            category=RuleCategory.BUSINESS_LOGIC,
            description="Hashes and stores user password",
        )
        dna = _make_dna(rules=[sec_rule])
        specs = _make_specs()
        provider = _make_mock_provider()

        synthesizer = ApplicationSynthesizer(provider)
        result = asyncio.run(synthesizer.synthesize(dna, specs, "test-job", "/tmp/test-synth", bundle=_bundle()))

        security = [
            c for c in result.synthesis_changes
            if c.change_type == SynthesisChangeType.INTENTIONAL_SECURITY_IMPROVEMENT
        ]
        assert len(security) >= 1

    def test_security_change_references_argon2(self):
        sec_rule = _make_rule(
            "BR-aabbccdd-0001",
            category=RuleCategory.SECURITY,
            description="Passwords are hashed with MD5 before storage",
        )
        dna = _make_dna(rules=[sec_rule])
        specs = _make_specs()
        provider = _make_mock_provider()

        synthesizer = ApplicationSynthesizer(provider)
        result = asyncio.run(synthesizer.synthesize(dna, specs, "test-job", "/tmp/test-synth", bundle=_bundle()))

        security = [
            c for c in result.synthesis_changes
            if c.change_type == SynthesisChangeType.INTENTIONAL_SECURITY_IMPROVEMENT
        ]
        assert security, "No INTENTIONAL_SECURITY_IMPROVEMENT change found"
        assert any("argon2" in c.modern_pattern.lower() for c in security)

    def test_security_change_references_md5_in_legacy_pattern(self):
        sec_rule = _make_rule("BR-aabbccdd-0001", category=RuleCategory.SECURITY,
                              description="Passwords are hashed with MD5 before storage")
        dna = _make_dna(rules=[sec_rule])
        specs = _make_specs()
        provider = _make_mock_provider()

        synthesizer = ApplicationSynthesizer(provider)
        result = asyncio.run(synthesizer.synthesize(dna, specs, "test-job", "/tmp/test-synth", bundle=_bundle()))

        security = [
            c for c in result.synthesis_changes
            if c.change_type == SynthesisChangeType.INTENTIONAL_SECURITY_IMPROVEMENT
        ]
        assert any("md5" in c.legacy_pattern.lower() for c in security)


# ---------------------------------------------------------------------------
# T-42: _generate_migration_notes
# ---------------------------------------------------------------------------


class TestGenerateMigrationNotes:
    def _make_synthesizer(self) -> ApplicationSynthesizer:
        return ApplicationSynthesizer(_make_mock_provider())

    def test_security_change_includes_credential_migration_warning(self):
        changes = [
            SynthesisChange(
                change_type=SynthesisChangeType.INTENTIONAL_SECURITY_IMPROVEMENT,
                rule_id="BR-001",
                description="Replaced MD5 with Argon2id",
                legacy_pattern="hashlib.md5(password.encode()).hexdigest()",
                modern_pattern="argon2.PasswordHasher().hash(password)",
                rationale="MD5 is broken",
            )
        ]
        notes = self._make_synthesizer()._generate_migration_notes(changes)
        assert "Credential Migration" in notes or "credential migration" in notes.lower()

    def test_migration_notes_includes_security_section_for_security_change(self):
        changes = [
            SynthesisChange(
                change_type=SynthesisChangeType.INTENTIONAL_SECURITY_IMPROVEMENT,
                rule_id="BR-001",
                description="Replaced MD5 with Argon2id",
                legacy_pattern="hashlib.md5(password.encode()).hexdigest()",
                modern_pattern="argon2.PasswordHasher().hash(password)",
                rationale="MD5 is broken",
            )
        ]
        notes = self._make_synthesizer()._generate_migration_notes(changes)
        assert "Security" in notes

    def test_migration_notes_includes_behavior_preservation_section(self):
        changes = [
            SynthesisChange(
                change_type=SynthesisChangeType.BEHAVIOR_PRESERVED,
                rule_id="BR-001",
                description="Integer division preserved for pricing",
                legacy_pattern="x / y  # Python 2 integer division",
                modern_pattern="x // y  # floor division",
                rationale="Python 2 / truncates",
            )
        ]
        notes = self._make_synthesizer()._generate_migration_notes(changes)
        assert "Preserved" in notes or "preserved" in notes.lower()

    def test_migration_notes_includes_legacy_pattern(self):
        changes = [
            SynthesisChange(
                change_type=SynthesisChangeType.BEHAVIOR_PRESERVED,
                rule_id="BR-001",
                description="Integer division preserved",
                legacy_pattern="x / y  # Python 2 integer division on int operands",
                modern_pattern="x // y  # Python 3 floor division",
                rationale="Preserve semantics",
            )
        ]
        notes = self._make_synthesizer()._generate_migration_notes(changes)
        assert "x / y" in notes

    def test_migration_notes_includes_modern_pattern(self):
        changes = [
            SynthesisChange(
                change_type=SynthesisChangeType.BEHAVIOR_PRESERVED,
                rule_id="BR-001",
                description="Integer division preserved",
                legacy_pattern="x / y",
                modern_pattern="x // y  # Python 3 floor division",
                rationale="Preserve semantics",
            )
        ]
        notes = self._make_synthesizer()._generate_migration_notes(changes)
        assert "x // y" in notes

    def test_empty_changes_produces_header_only(self):
        notes = self._make_synthesizer()._generate_migration_notes([])
        assert "Migration Notes" in notes
        # No section headers for empty changes
        assert "Security Improvements" not in notes
        assert "Intentionally Preserved" not in notes


# ---------------------------------------------------------------------------
# T-42: _generate_kiro_artifacts
# ---------------------------------------------------------------------------


class TestGenerateKiroArtifacts:
    def test_kiro_artifacts_returns_list_of_generated_files(self):
        specs = _make_specs()
        synthesizer = ApplicationSynthesizer(_make_mock_provider())
        files = synthesizer._generate_kiro_artifacts(specs)
        assert isinstance(files, list)
        assert len(files) >= 1

    def test_kiro_artifacts_includes_steering_file(self):
        specs = _make_specs()
        synthesizer = ApplicationSynthesizer(_make_mock_provider())
        files = synthesizer._generate_kiro_artifacts(specs)
        paths = [f.path for f in files]
        assert any(".kiro/steering" in p for p in paths)

    def test_kiro_artifacts_includes_requirements_md(self):
        specs = _make_specs()
        synthesizer = ApplicationSynthesizer(_make_mock_provider())
        files = synthesizer._generate_kiro_artifacts(specs)
        paths = [f.path for f in files]
        assert any("requirements.md" in p for p in paths)

    def test_kiro_artifacts_includes_design_md(self):
        specs = _make_specs()
        synthesizer = ApplicationSynthesizer(_make_mock_provider())
        files = synthesizer._generate_kiro_artifacts(specs)
        paths = [f.path for f in files]
        assert any("design.md" in p for p in paths)

    def test_kiro_artifacts_includes_tasks_md(self):
        specs = _make_specs()
        synthesizer = ApplicationSynthesizer(_make_mock_provider())
        files = synthesizer._generate_kiro_artifacts(specs)
        paths = [f.path for f in files]
        assert any("tasks.md" in p for p in paths)

    def test_kiro_steering_content_references_lazarus_db(self):
        specs = _make_specs()
        synthesizer = ApplicationSynthesizer(_make_mock_provider())
        files = synthesizer._generate_kiro_artifacts(specs)
        steering_files = [f for f in files if ".kiro/steering" in f.path]
        assert steering_files
        assert "Lazarus DB" in steering_files[0].content


# ---------------------------------------------------------------------------
# T-42: Static config file content
# ---------------------------------------------------------------------------


class TestDeterministicScaffolding:
    """Everything that is not the ported business code comes from lazarus.engine.appkit templates."""

    def test_dockerfile_uses_python311_slim_and_exposes_8000(self):
        from lazarus.engine.appkit import DOCKERFILE
        assert "python:3.11-slim" in DOCKERFILE and "8000" in DOCKERFILE

    def test_container_applies_the_migration_before_serving(self):
        """The first real run of a generated app returned 500s because nothing created the schema."""
        from lazarus.engine.appkit import DOCKERFILE
        cmd = [l for l in DOCKERFILE.splitlines() if l.startswith("CMD")][0]
        assert cmd.index("alembic upgrade head") < cmd.index("uvicorn")

    def test_compose_waits_for_a_healthy_postgres(self):
        from lazarus.engine.appkit import COMPOSE
        assert "postgres:15" in COMPOSE and "pg_isready" in COMPOSE and "service_healthy" in COMPOSE

    def test_requirements_are_pinned_and_complete(self):
        from lazarus.engine.appkit import REQUIREMENTS
        lines = [l for l in REQUIREMENTS.splitlines() if l.strip()]
        assert all("==" in l for l in lines), "every dependency must be pinned"
        names = " ".join(lines)
        for needed in ("fastapi", "sqlalchemy", "psycopg", "alembic", "argon2", "pydantic", "pytest", "httpx"):
            assert needed in names

    def test_health_endpoint_checks_the_database(self):
        from lazarus.engine.appkit import MAIN_PY
        assert "/health" in MAIN_PY and "SELECT 1" in MAIN_PY and "503" in MAIN_PY

    def test_migration_is_derived_from_the_legacy_schema_with_a_reversal(self):
        from lazarus.engine.appkit import migration_py
        code = migration_py("CREATE TABLE products (id INTEGER PRIMARY KEY, name TEXT NOT NULL);")
        compile(code, "0001.py", "exec")
        assert "CREATE TABLE products" in code and "DROP TABLE IF EXISTS products CASCADE" in code

    def test_contract_test_suite_is_shipped_with_every_application(self):
        from lazarus.engine.appkit import scaffold_files
        files = scaffold_files("CREATE TABLE t (id INTEGER PRIMARY KEY);", "INSERT INTO t VALUES (1);")
        assert {"app/main.py", "alembic/env.py", "alembic/versions/0001_initial.py", "Dockerfile",
                "docker-compose.yml", "requirements.txt", "tests/test_http_contract.py", "app/core/seed.sql"} <= set(files)
        compile(files["tests/test_http_contract.py"], "t.py", "exec")


class TestSecurityClaimsAreSpecific:
    def test_sql_injection_security_rule_does_not_claim_an_argon2_migration(self):
        rule = _make_rule("BR-aabbccdd-0009", name="SQL injection in product lookup",
                          category=RuleCategory.SECURITY, description="Query built by string interpolation")
        changes = ApplicationSynthesizer(_make_mock_provider())._derive_changes(_make_dna(rules=[rule]))
        assert not [c for c in changes if c.change_type == SynthesisChangeType.INTENTIONAL_SECURITY_IMPROVEMENT]


class TestSynthesizerWritesFiles:
    def test_synthesize_writes_files_to_output_dir(self, tmp_path):
        dna = _make_dna()
        specs = _make_specs()
        provider = _make_mock_provider("# generated\npass\n")

        synthesizer = ApplicationSynthesizer(provider)
        result = asyncio.run(
            synthesizer.synthesize(dna, specs, "test-write-job", str(tmp_path), bundle=_bundle())
        )

        output_dir = tmp_path / "test-write-job" / "generated"
        assert output_dir.exists(), f"Output directory not created: {output_dir}"

    def test_synthesize_no_longer_writes_the_unused_async_layer(self, tmp_path):
        asyncio.run(ApplicationSynthesizer(_make_mock_provider()).synthesize(
            _make_dna(), _make_specs(), "test-write-job", str(tmp_path), bundle=_bundle()))
        out = tmp_path / "test-write-job" / "generated" / "app"
        for dead in ("models.py", "services.py", "database.py", "schemas.py"):
            assert not (out / dead).exists(), "%s was never called by anything" % dead

    def test_synthesize_writes_the_deterministic_scaffold(self, tmp_path):
        asyncio.run(ApplicationSynthesizer(_make_mock_provider()).synthesize(
            _make_dna(), _make_specs(), "test-write-job", str(tmp_path), bundle=_bundle()))
        out = tmp_path / "test-write-job" / "generated"
        for rel in ("app/main.py", "app/routers/main.py", "app/core/db.py", "app/core/schema.sql",
                    "alembic/versions/0001_initial.py", "tests/test_http_contract.py",
                    "scripts/migrate_sqlite_to_postgres.py"):
            assert (out / rel).is_file(), rel

    def test_synthesize_without_a_bundle_is_refused(self, tmp_path):
        with pytest.raises(ValueError, match="SourceBundle"):
            asyncio.run(ApplicationSynthesizer(_make_mock_provider()).synthesize(
                _make_dna(), _make_specs(), "j", str(tmp_path), bundle=None))

    def test_synthesize_creates_docker_compose(self, tmp_path):
        dna = _make_dna()
        specs = _make_specs()
        provider = _make_mock_provider("# code\n")

        synthesizer = ApplicationSynthesizer(provider)
        result = asyncio.run(
            synthesizer.synthesize(dna, specs, "test-compose-job", str(tmp_path), bundle=_bundle())
        )

        compose_file = tmp_path / "test-compose-job" / "generated" / "docker-compose.yml"
        assert compose_file.exists(), "docker-compose.yml not written to disk"

    def test_synthesize_creates_dockerfile(self, tmp_path):
        dna = _make_dna()
        specs = _make_specs()
        provider = _make_mock_provider("# code\n")

        synthesizer = ApplicationSynthesizer(provider)
        result = asyncio.run(
            synthesizer.synthesize(dna, specs, "test-df-job", str(tmp_path), bundle=_bundle())
        )

        df_file = tmp_path / "test-df-job" / "generated" / "Dockerfile"
        assert df_file.exists(), "Dockerfile not written to disk"

    def test_synthesize_creates_requirements_txt(self, tmp_path):
        dna = _make_dna()
        specs = _make_specs()
        provider = _make_mock_provider("# code\n")

        synthesizer = ApplicationSynthesizer(provider)
        result = asyncio.run(
            synthesizer.synthesize(dna, specs, "test-req-job", str(tmp_path), bundle=_bundle())
        )

        req_file = tmp_path / "test-req-job" / "generated" / "requirements.txt"
        assert req_file.exists(), "requirements.txt not written to disk"

    def test_synthesize_creates_kiro_directory(self, tmp_path):
        dna = _make_dna()
        specs = _make_specs()
        provider = _make_mock_provider("# code\n")

        synthesizer = ApplicationSynthesizer(provider)
        result = asyncio.run(
            synthesizer.synthesize(dna, specs, "test-kiro-job", str(tmp_path), bundle=_bundle())
        )

        kiro_dir = tmp_path / "test-kiro-job" / "generated" / ".kiro"
        assert kiro_dir.exists(), ".kiro directory not created"

    def test_synthesize_result_has_files_list(self, tmp_path):
        dna = _make_dna()
        specs = _make_specs()
        provider = _make_mock_provider("# code\n")

        synthesizer = ApplicationSynthesizer(provider)
        result = asyncio.run(
            synthesizer.synthesize(dna, specs, "test-list-job", str(tmp_path), bundle=_bundle())
        )

        assert isinstance(result.files, list)
        assert len(result.files) > 0

    def test_synthesize_result_generation_model_set(self, tmp_path):
        dna = _make_dna()
        specs = _make_specs()
        provider = _make_mock_provider("# code\n")

        synthesizer = ApplicationSynthesizer(provider)
        result = asyncio.run(
            synthesizer.synthesize(dna, specs, "test-model-job", str(tmp_path), bundle=_bundle())
        )

        assert result.generation_model == type(provider).__name__

    def test_synthesize_result_docker_compose_valid_true(self, tmp_path):
        dna = _make_dna()
        specs = _make_specs()
        provider = _make_mock_provider("# code\n")

        synthesizer = ApplicationSynthesizer(provider)
        result = asyncio.run(
            synthesizer.synthesize(dna, specs, "test-dc-job", str(tmp_path), bundle=_bundle())
        )

        assert result.docker_compose_valid is True

    def test_synthesize_calls_progress_callback(self, tmp_path):
        dna = _make_dna()
        specs = _make_specs()
        provider = _make_mock_provider("# code\n")
        progress_messages = []

        async def capture(msg: str) -> None:
            progress_messages.append(msg)

        synthesizer = ApplicationSynthesizer(provider, progress_callback=capture)
        asyncio.run(
            synthesizer.synthesize(dna, specs, "test-prog-job", str(tmp_path), bundle=_bundle())
        )

        assert len(progress_messages) >= 2
        assert any("routes" in m for m in progress_messages) and any("app/core" in m for m in progress_messages)
