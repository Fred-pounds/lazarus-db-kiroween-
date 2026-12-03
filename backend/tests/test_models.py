"""Round-trip JSON serialisation tests for Pydantic models."""

from datetime import datetime

import pytest

from lazarus.models.common import (
    ConfidenceLevel,
    ErrorResponse,
    EventType,
    ExecutionMode,
    HealthResponse,
    PipelineStage,
    StructuredError,
)
from lazarus.models.source import DetectedLanguage, SourceBundle, SourceFile
from lazarus.models.autopsy import (
    AutopsyReport,
    ColumnDefinition,
    DatabaseSchemaItem,
    DependencyItem,
    EntryPoint,
    LanguageVersion,
    RuleCategory,
    UnsupportedConstruct,
    VulnerabilityFinding,
    VulnerabilitySeverity,
)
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
from lazarus.models.verification import (
    DbMutation,
    DivergenceClassification,
    ExecutionResult,
    TestCase,
    VerificationReport,
    VerificationSummary,
)
from lazarus.models.repair import RepairAttempt, RepairReport
from lazarus.models.report import ResurrectionReport
from lazarus.models.api import (
    JobCreatedResponse,
    JobRequest,
    JobResponse,
    PipelineEvent,
    ProgressDetail,
    SampleInfo,
)

NOW = datetime(2024, 6, 1, 12, 0, 0)


def _roundtrip(model):
    """Assert that model survives JSON round-trip and is equal to original."""
    cls = type(model)
    restored = cls.model_validate(model.model_dump())
    assert restored == model, f"Round-trip failed for {cls.__name__}"
    return restored


# ---------------------------------------------------------------------------
# common.py
# ---------------------------------------------------------------------------


def test_health_response_roundtrip():
    m = HealthResponse(status="ok", db="ok", timestamp=NOW)
    _roundtrip(m)


def test_error_response_roundtrip():
    m = ErrorResponse(code="ERR", message="Something broke", detail="extra detail")
    _roundtrip(m)


def test_structured_error_roundtrip():
    m = StructuredError(code="X", message="y", detail=None)
    _roundtrip(m)


# ---------------------------------------------------------------------------
# source.py
# ---------------------------------------------------------------------------


def test_source_file_roundtrip():
    m = SourceFile(
        path="app.py",
        content="print 'hello'",
        size_bytes=14,
        language=DetectedLanguage.PYTHON2,
    )
    _roundtrip(m)


def test_source_bundle_roundtrip():
    m = SourceBundle(
        job_id="job-1",
        files=[
            SourceFile(path="app.py", content="x=1", size_bytes=3, language=DetectedLanguage.PYTHON2)
        ],
        root_hash="abc123",
        detected_primary_language=DetectedLanguage.PYTHON2,
        file_count=1,
    )
    _roundtrip(m)


# ---------------------------------------------------------------------------
# autopsy.py
# ---------------------------------------------------------------------------


def _make_column() -> ColumnDefinition:
    return ColumnDefinition(name="id", type="INTEGER", nullable=False, primary_key=True)


def test_column_definition_roundtrip():
    _roundtrip(_make_column())


def test_vulnerability_finding_roundtrip():
    m = VulnerabilityFinding(
        finding_id="V-001",
        severity=VulnerabilitySeverity.CRITICAL,
        confidence=ConfidenceLevel.HIGH,
        category="SECURITY",
        description="SQL injection via string interpolation",
        file_path="app.py",
        line_start=10,
        line_end=10,
        evidence_snippet="query = 'SELECT * FROM users WHERE id=' + user_id",
        remediation="Use parameterized queries",
        variables_involved=["user_id"],
    )
    _roundtrip(m)


def test_autopsy_report_roundtrip():
    m = AutopsyReport(
        job_id="job-1",
        completed_at=NOW,
        source_hash="deadbeef",
        detected_languages=[
            LanguageVersion(
                language=DetectedLanguage.PYTHON2,
                version="2.7",
                confidence=ConfidenceLevel.HIGH,
            )
        ],
        dependencies=[DependencyItem(name="sqlite3", version=None, source="stdlib")],
        schema_items=[
            DatabaseSchemaItem(
                table_name="users",
                columns=[_make_column()],
                detected_constraints=["PRIMARY KEY (id)"],
                source_file="schema.sql",
                line_start=1,
            )
        ],
        entry_points=[EntryPoint(file_path="app.py", line=1, pattern="main()")],
        vulnerability_findings=[],
        unsupported_constructs=[],
        analysis_limitations=[],
        supported_execution=True,
    )
    _roundtrip(m)


# ---------------------------------------------------------------------------
# dna.py
# ---------------------------------------------------------------------------


def _make_evidence() -> SourceEvidence:
    return SourceEvidence(file_path="app.py", line_start=5, line_end=10, snippet="x = y + 1")


def _make_business_rule() -> BusinessRule:
    return BusinessRule(
        rule_id="BR-001",
        name="Adjust inventory",
        description="Deduct quantity sold from stock",
        category=RuleCategory.BUSINESS_LOGIC,
        inputs=["item_id", "quantity"],
        outputs=["updated_stock"],
        preconditions=["quantity > 0"],
        postconditions=["stock >= 0"],
        invariants=["stock >= 0"],
        error_behavior=["raise ValueError if quantity < 0"],
        source_evidence=[_make_evidence()],
        confidence=ConfidenceLevel.HIGH,
        verification_status=VerificationStatus.PENDING,
        unresolved_ambiguities=[],
        inference_basis="code_behavior",
    )


def test_business_rule_roundtrip():
    _roundtrip(_make_business_rule())


def test_software_dna_roundtrip():
    m = SoftwareDNA(
        job_id="job-1",
        completed_at=NOW,
        source_hash="abc",
        business_rules=[_make_business_rule()],
        database_entities=[
            DatabaseEntity(
                entity_id="E-001",
                table_name="items",
                columns=[_make_column()],
                relationships=[],
                invariants=["stock >= 0"],
                source_evidence=[_make_evidence()],
            )
        ],
        state_transitions=[
            StateTransition(
                from_state="in_stock",
                to_state="out_of_stock",
                trigger="sell_last_item",
                conditions=["quantity == 1"],
                source_evidence=[_make_evidence()],
            )
        ],
        business_invariants=["All prices must be positive"],
        extraction_model="gemini-1.5-pro",
        extraction_confidence=ConfidenceLevel.HIGH,
    )
    _roundtrip(m)


# ---------------------------------------------------------------------------
# specs.py
# ---------------------------------------------------------------------------


def test_spec_artifacts_roundtrip():
    tmap = TraceabilityMap(
        job_id="job-1",
        links={
            "BR-001": TraceabilityLink(
                rule_id="BR-001",
                requirement_ids=["REQ-01"],
                implementation_paths=["app/routes.py"],
                verification_test_ids=["test_br001"],
            )
        },
        generated_at=NOW,
    )
    m = SpecArtifacts(
        job_id="job-1",
        completed_at=NOW,
        requirements_md="# Requirements\n",
        design_md="# Design\n",
        tasks_md="# Tasks\n",
        traceability_map=tmap,
        generation_model="gemini-1.5-pro",
    )
    _roundtrip(m)


# ---------------------------------------------------------------------------
# synthesis.py
# ---------------------------------------------------------------------------


def test_synthesis_result_roundtrip():
    m = SynthesisResult(
        job_id="job-1",
        completed_at=NOW,
        files=[
            GeneratedFile(
                path="app/main.py",
                content="# generated",
                file_type="python",
                rule_ids=["BR-001"],
            )
        ],
        synthesis_changes=[
            SynthesisChange(
                change_type=SynthesisChangeType.INTENTIONAL_SECURITY_IMPROVEMENT,
                rule_id="BR-001",
                description="Replaced MD5 with Argon2id",
                legacy_pattern="hashlib.md5(password).hexdigest()",
                modern_pattern="argon2.hash(password)",
                rationale="MD5 is cryptographically broken",
            )
        ],
        generation_model="gemini-1.5-pro",
        docker_compose_valid=True,
        baseline_hash="abc123",
    )
    _roundtrip(m)


# ---------------------------------------------------------------------------
# verification.py
# ---------------------------------------------------------------------------


def _make_exec_result() -> ExecutionResult:
    return ExecutionResult(
        exit_code=0,
        return_value={"status": "ok"},
        db_mutations=[DbMutation(table="items", operation="UPDATE", row_data={"id": 1, "stock": 9})],
        exception_type=None,
        exception_message=None,
        duration_ms=12.5,
        timed_out=False,
    )


def test_verification_report_roundtrip():
    tc = TestCase(
        test_id="TC-001",
        operation="sell_item",
        input_data={"item_id": 1, "quantity": 1},
        legacy_result=_make_exec_result(),
        modern_result=_make_exec_result(),
        classification=DivergenceClassification.APPROVED_MODERNIZATION,
        associated_rule_id="BR-001",
        regression_file=None,
    )
    summary = VerificationSummary(
        total_examples=100,
        agreed=100,
        agreement_description="100/100 inputs produced equivalent outputs",
        unexpected_divergences=0,
        is_complete_equivalence_claimed=False,
        operations_tested=["sell_item"],
        operations_untested=[],
    )
    m = VerificationReport(
        job_id="job-1",
        completed_at=NOW,
        mode="quick",
        random_seed=42,
        total_examples=100,
        agreed=100,
        unexpected_divergences=0,
        intentional_improvements=1,
        approved_modernizations=0,
        inconclusive=0,
        test_cases=[tc],
        operations_tested=["sell_item"],
        operations_untested=[],
        baseline_hash="deadbeef",
        runtime_seconds=4.2,
        budget_exhausted=False,
    )
    _roundtrip(m)


# ---------------------------------------------------------------------------
# repair.py
# ---------------------------------------------------------------------------


def test_repair_report_roundtrip():
    attempt = RepairAttempt(
        attempt_number=1,
        target_test_id="TC-001",
        associated_rule_id="BR-001",
        patch_diff="--- a/app.py\n+++ b/app.py\n@@ -1 +1 @@\n-old\n+new",
        patch_applied=True,
        target_test_passed=True,
        regressions_introduced=[],
        rejected=False,
        rejection_reason=None,
    )
    m = RepairReport(
        job_id="job-1",
        completed_at=NOW,
        attempts=[attempt],
        resolved_divergences=["TC-001"],
        unresolved_divergences=[],
        max_attempts=3,
        repair_model="gemini-1.5-pro",
    )
    _roundtrip(m)


# ---------------------------------------------------------------------------
# report.py
# ---------------------------------------------------------------------------


def test_resurrection_report_roundtrip():
    tmap = TraceabilityMap(job_id="job-1", links={}, generated_at=NOW)
    summary = VerificationSummary(
        total_examples=100,
        agreed=98,
        agreement_description="98/100",
        unexpected_divergences=2,
        is_complete_equivalence_claimed=False,
        operations_tested=["sell_item"],
        operations_untested=[],
    )
    m = ResurrectionReport(
        job_id="job-1",
        generated_at=NOW,
        source_hash="abc",
        artifact_hashes={"modern_app.zip": "def456"},
        execution_mode=ExecutionMode.LIVE,
        is_controlled_demonstration=True,
        business_rules=[_make_business_rule()],
        security_findings=[],
        security_remediations=[],
        verification_summary=summary,
        repair_history=[],
        unresolved_divergences=[],
        database_compatibility_notes=["SQLite NULL semantics differ from PostgreSQL"],
        known_limitations=["Python 2 exec() not fully modeled"],
        traceability_map=tmap,
    )
    _roundtrip(m)


# ---------------------------------------------------------------------------
# api.py
# ---------------------------------------------------------------------------


def test_job_request_roundtrip():
    m = JobRequest(source_type="sample", sample_id="inventory-orders", execution_mode="live")
    _roundtrip(m)


def test_pipeline_event_roundtrip():
    m = PipelineEvent(
        job_id="job-1",
        timestamp=NOW,
        stage=PipelineStage.AUTOPSY,
        event_type=EventType.STAGE_START,
        message="Starting autopsy",
        progress=ProgressDetail(completed=0, total=10, unit="files"),
        error=None,
    )
    _roundtrip(m)


def test_sample_info_roundtrip():
    m = SampleInfo(
        sample_id="legacy-auth",
        name="Legacy Auth",
        description="MD5 auth system",
        language="Python 2 + SQLite",
        features=["MD5 hashing"],
        is_controlled_demonstration=True,
    )
    _roundtrip(m)
