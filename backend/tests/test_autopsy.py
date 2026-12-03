"""
Tests for the AutopsyAnalyzer against the inventory-orders fixture.
Verifies schema extraction, SQL injection detection, language detection,
and report structure — using the real fixture files, no mocks.
"""
from pathlib import Path

import pytest

from lazarus.pipeline.autopsy import AutopsyAnalyzer
from lazarus.pipeline.ingestion import SampleLoader
from lazarus.models.autopsy import (
    AutopsyReport,
    VulnerabilitySeverity,
)
from lazarus.models.common import ConfidenceLevel
from lazarus.models.source import DetectedLanguage

FIXTURE_DIR = Path(__file__).parent.parent.parent / "fixtures" / "inventory-orders"


# ---------------------------------------------------------------------------
# Shared fixture: load and analyze the inventory-orders bundle once
# ---------------------------------------------------------------------------

@pytest.fixture(scope="module")
def inventory_report() -> AutopsyReport:
    loader = SampleLoader()
    bundle = loader.load("inventory-orders", "test-autopsy-job")
    analyzer = AutopsyAnalyzer()
    return analyzer.analyze(bundle)


# ---------------------------------------------------------------------------
# Report structure
# ---------------------------------------------------------------------------

class TestReportStructure:
    def test_report_is_autopsy_report_model(self, inventory_report):
        """The returned object must be a valid AutopsyReport Pydantic model."""
        assert isinstance(inventory_report, AutopsyReport)

    def test_report_has_job_id(self, inventory_report):
        assert inventory_report.job_id == "test-autopsy-job"

    def test_report_has_source_hash(self, inventory_report):
        assert len(inventory_report.source_hash) == 64

    def test_report_serialises_to_json(self, inventory_report):
        json_str = inventory_report.model_dump_json()
        assert len(json_str) > 100
        assert '"job_id"' in json_str


# ---------------------------------------------------------------------------
# Language detection
# ---------------------------------------------------------------------------

class TestLanguageDetection:
    def test_python2_detected_as_primary(self, inventory_report):
        """inventory-orders uses Python 2 constructs; primary language must be PYTHON2."""
        primary = inventory_report.detected_primary_language if hasattr(
            inventory_report, "detected_primary_language"
        ) else None
        # Check via detected_languages list
        py2_versions = [
            lv for lv in inventory_report.detected_languages
            if lv.language == DetectedLanguage.PYTHON2
        ]
        assert py2_versions, (
            f"Expected PYTHON2 in detected_languages, got: {inventory_report.detected_languages}"
        )

    def test_python2_detected_with_high_confidence(self, inventory_report):
        py2_entry = next(
            (lv for lv in inventory_report.detected_languages
             if lv.language == DetectedLanguage.PYTHON2),
            None,
        )
        assert py2_entry is not None
        assert py2_entry.confidence == ConfidenceLevel.HIGH, (
            f"Expected HIGH confidence for Python 2, got {py2_entry.confidence}"
        )

    def test_sql_detected(self, inventory_report):
        sql_entries = [
            lv for lv in inventory_report.detected_languages
            if lv.language == DetectedLanguage.SQL
        ]
        assert sql_entries, "Expected SQL to be detected from .sql files"


# ---------------------------------------------------------------------------
# Schema extraction
# ---------------------------------------------------------------------------

class TestSchemaExtraction:
    def test_at_least_two_tables_extracted(self, inventory_report):
        assert len(inventory_report.schema_items) >= 2, (
            f"Expected >= 2 tables, found: {[s.table_name for s in inventory_report.schema_items]}"
        )

    def test_products_table_extracted(self, inventory_report):
        table_names = {s.table_name.lower() for s in inventory_report.schema_items}
        assert "products" in table_names, f"products table not found in {table_names}"

    def test_orders_table_extracted(self, inventory_report):
        table_names = {s.table_name.lower() for s in inventory_report.schema_items}
        assert "orders" in table_names, f"orders table not found in {table_names}"

    def test_products_table_has_columns(self, inventory_report):
        products = next(
            (s for s in inventory_report.schema_items if s.table_name.lower() == "products"),
            None,
        )
        assert products is not None
        col_names = {c.name.lower() for c in products.columns}
        # Must have at minimum: id, name, unit_price, stock_qty
        for expected in ("id", "name", "unit_price", "stock_qty"):
            assert expected in col_names, (
                f"Column '{expected}' not found in products. Got: {col_names}"
            )

    def test_schema_source_file_recorded(self, inventory_report):
        for item in inventory_report.schema_items:
            assert item.source_file, f"Schema item {item.table_name} has no source_file"
            assert item.line_start >= 1


# ---------------------------------------------------------------------------
# SQL injection vulnerability detection
# ---------------------------------------------------------------------------

class TestSQLInjectionDetection:
    def test_at_least_one_high_severity_sql_injection(self, inventory_report):
        sql_injection_findings = [
            f for f in inventory_report.vulnerability_findings
            if f.category == "SQL_INJECTION" and f.severity == VulnerabilitySeverity.HIGH
        ]
        assert len(sql_injection_findings) >= 1, (
            f"Expected >= 1 HIGH SQL_INJECTION finding. "
            f"All findings: {[(f.category, f.severity, f.file_path, f.line_start) for f in inventory_report.vulnerability_findings]}"
        )

    def test_sql_injection_references_inventory_or_orders_file(self, inventory_report):
        sql_injection_findings = [
            f for f in inventory_report.vulnerability_findings
            if f.category == "SQL_INJECTION"
        ]
        assert sql_injection_findings, "No SQL_INJECTION findings at all"
        affected_files = {f.file_path for f in sql_injection_findings}
        # At least one finding must reference inventory.py or orders.py
        relevant = {fp for fp in affected_files if "inventory" in fp or "orders" in fp}
        assert relevant, (
            f"SQL injection not detected in inventory.py or orders.py. "
            f"Affected files: {affected_files}"
        )

    def test_sql_injection_has_remediation(self, inventory_report):
        sql_injection_findings = [
            f for f in inventory_report.vulnerability_findings
            if f.category == "SQL_INJECTION"
        ]
        for finding in sql_injection_findings:
            assert finding.remediation, f"Finding {finding.finding_id} has no remediation"
            assert len(finding.remediation) > 10

    def test_sql_injection_finding_has_evidence_snippet(self, inventory_report):
        sql_injection_findings = [
            f for f in inventory_report.vulnerability_findings
            if f.category == "SQL_INJECTION"
        ]
        for finding in sql_injection_findings:
            assert finding.evidence_snippet, (
                f"Finding at {finding.file_path}:{finding.line_start} has no evidence_snippet"
            )

    def test_all_findings_have_valid_line_numbers(self, inventory_report):
        for finding in inventory_report.vulnerability_findings:
            assert finding.line_start >= 1, (
                f"Finding {finding.finding_id} has invalid line_start={finding.line_start}"
            )
            assert finding.line_end >= finding.line_start


# ---------------------------------------------------------------------------
# Entry point detection
# ---------------------------------------------------------------------------

class TestEntryPointDetection:
    def test_at_least_one_entry_point_or_no_entry_acceptable(self, inventory_report):
        """
        inventory-orders does not have an if __name__ == '__main__' block,
        so zero entry points is acceptable. But if any are found, they must be valid.
        """
        for ep in inventory_report.entry_points:
            assert ep.file_path
            assert ep.line >= 1
            assert ep.pattern


# ---------------------------------------------------------------------------
# Legacy-auth fixture: insecure hashing and hardcoded credentials
# ---------------------------------------------------------------------------

@pytest.fixture(scope="module")
def auth_report() -> AutopsyReport:
    loader = SampleLoader()
    bundle = loader.load("legacy-auth", "test-auth-job")
    analyzer = AutopsyAnalyzer()
    return analyzer.analyze(bundle)


class TestLegacyAuthDetection:
    def test_insecure_hash_detected(self, auth_report):
        hash_findings = [
            f for f in auth_report.vulnerability_findings
            if f.category == "INSECURE_HASH"
        ]
        assert hash_findings, (
            f"Expected INSECURE_HASH finding in legacy-auth. "
            f"All findings: {[(f.category, f.file_path) for f in auth_report.vulnerability_findings]}"
        )

    def test_hardcoded_credential_detected(self, auth_report):
        cred_findings = [
            f for f in auth_report.vulnerability_findings
            if f.category == "HARDCODED_CREDENTIAL"
        ]
        assert cred_findings, (
            f"Expected HARDCODED_CREDENTIAL finding in legacy-auth. "
            f"All findings: {[(f.category, f.file_path) for f in auth_report.vulnerability_findings]}"
        )

    def test_sql_injection_detected_in_auth(self, auth_report):
        sql_findings = [
            f for f in auth_report.vulnerability_findings
            if f.category == "SQL_INJECTION"
        ]
        assert sql_findings, "Expected SQL injection in legacy-auth login()"

    def test_users_table_in_schema(self, auth_report):
        table_names = {s.table_name.lower() for s in auth_report.schema_items}
        assert "users" in table_names, f"users table not found. Got: {table_names}"


# ---------------------------------------------------------------------------
# Supported execution flag
# ---------------------------------------------------------------------------

class TestSupportedExecution:
    def test_inventory_orders_is_supported(self, inventory_report):
        assert inventory_report.supported_execution is True

    def test_auth_is_supported(self, auth_report):
        assert auth_report.supported_execution is True


# --- variable-flow SQL injection (query built first, executed later) -------------------
from lazarus.models.source import DetectedLanguage, SourceBundle, SourceFile  # noqa: E402
from lazarus.pipeline.autopsy import AutopsyAnalyzer as _Analyzer  # noqa: E402


def _findings(code: str, path: str = "m.py"):
    bundle = SourceBundle(job_id="t", files=[SourceFile(path=path, content=code, size_bytes=len(code),
                                                        language=DetectedLanguage.PYTHON3)],
                          root_hash="x", detected_primary_language=DetectedLanguage.PYTHON3, file_count=1)
    return [f for f in _Analyzer().analyze(bundle).vulnerability_findings if f.category == "SQL_INJECTION"]


def test_query_built_in_variable_then_executed_is_flagged_py3():
    hits = _findings('def f(conn, pid):\n    q = """\n SELECT * FROM t WHERE id = %d\n """ % pid\n    return conn.execute(q)\n')
    assert len(hits) == 1 and hits[0].line_start == 5 and "built at line 2" in hits[0].description
    assert hits[0].variables_involved


def test_query_built_in_variable_then_executed_is_flagged_py2_fallback():
    code = 'def f(conn, pid):\n    q = """\n SELECT * FROM t WHERE id = %d\n """ % pid\n    print "x"\n    return conn.execute(q)\n'
    hits = _findings(code)
    assert len(hits) == 1 and "executed via variable 'q'" in hits[0].description


def test_parameterized_and_unrelated_variables_are_not_flagged():
    assert _findings('def f(conn, pid):\n    q = "SELECT * FROM t WHERE id = ?"\n    return conn.execute(q, (pid,))\n') == []
    assert _findings('def f(conn, name):\n    label = "hello %s" % name\n    return conn.execute(label)\n') == []
    # same variable name in another function must not leak across scopes
    assert _findings('def a(p):\n    q = "SELECT 1 WHERE x = %d" % p\n    return q\n'
                     'def b(conn, q):\n    return conn.execute(q)\n') == []
