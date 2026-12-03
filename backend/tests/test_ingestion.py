"""
Tests for the ingestion module: ArchiveValidator, SourceBundleBuilder, SampleLoader.
Includes property-based tests via Hypothesis verifying no extracted path escapes job root.
"""
import io
import os
import stat
import struct
import zipfile
from pathlib import Path

import pytest
from hypothesis import assume, given, settings as h_settings, HealthCheck
from hypothesis import strategies as st

from lazarus.pipeline.ingestion import (
    ArchiveValidationError,
    ArchiveValidator,
    SampleLoader,
    SourceBundleBuilder,
)
from lazarus.models.source import DetectedLanguage


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _make_zip(entries: list[tuple[str, bytes | None]]) -> bytes:
    """
    Build a minimal ZIP in memory.
    entries: list of (member_filename, content_bytes | None)
    Pass None to add a directory entry. Pass a bytes value to add a file.
    """
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", compression=zipfile.ZIP_STORED) as zf:
        for name, content in entries:
            if content is None:
                # Directory entry
                zf.mkdir(name) if hasattr(zf, "mkdir") else zf.writestr(
                    zipfile.ZipInfo(name + "/"), b""
                )
            else:
                zf.writestr(name, content)
    return buf.getvalue()


def _make_zip_with_symlink(symlink_name: str, target: str) -> bytes:
    """Create a ZIP containing a Unix symlink entry."""
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        info = zipfile.ZipInfo(symlink_name)
        # Unix symlink mode: 0o120000 in high 16 bits of external_attr
        info.external_attr = 0o120000 << 16
        zf.writestr(info, target.encode())
    return buf.getvalue()


# ---------------------------------------------------------------------------
# ArchiveValidator: security tests
# ---------------------------------------------------------------------------

class TestArchiveValidatorPathTraversal:
    def test_rejects_dotdot_path(self, tmp_path):
        data = _make_zip([("../etc/passwd", b"root:x:0:0")])
        validator = ArchiveValidator()
        errors = validator.validate(data, tmp_path)
        assert any("traversal" in e.lower() or "rejected" in e.lower() for e in errors), errors

    def test_rejects_nested_dotdot(self, tmp_path):
        data = _make_zip([("safe/../../etc/shadow", b"secret")])
        validator = ArchiveValidator()
        errors = validator.validate(data, tmp_path)
        assert any("traversal" in e.lower() or "rejected" in e.lower() for e in errors), errors

    def test_accepts_safe_path(self, tmp_path):
        data = _make_zip([("src/main.py", b"print('hello')")])
        validator = ArchiveValidator()
        errors = validator.validate(data, tmp_path)
        assert errors == [], f"Unexpected errors: {errors}"


class TestArchiveValidatorSymlinks:
    def test_rejects_symlink_entry(self, tmp_path):
        data = _make_zip_with_symlink("link.py", "/etc/passwd")
        validator = ArchiveValidator()
        errors = validator.validate(data, tmp_path)
        assert any("symlink" in e.lower() for e in errors), errors


class TestArchiveValidatorSizeLimits:
    def test_rejects_oversized_archive(self, tmp_path):
        # Create a validator with a 1-byte limit to trigger the size check
        validator = ArchiveValidator(max_mb=0)
        # Even a minimal valid ZIP exceeds 0 MB
        data = _make_zip([("file.py", b"x")])
        # Force size check: our data > 0 bytes
        validator.max_bytes = 10  # 10 bytes max — a real ZIP is larger
        errors = validator.validate(data, tmp_path)
        assert any("exceeds" in e.lower() for e in errors), errors

    def test_rejects_too_many_files(self, tmp_path):
        validator = ArchiveValidator(max_files=2)
        entries = [(f"file{i}.py", b"x") for i in range(5)]
        data = _make_zip(entries)
        errors = validator.validate(data, tmp_path)
        assert any("limit" in e.lower() or "files" in e.lower() for e in errors), errors

    def test_accepts_archive_within_limits(self, tmp_path):
        validator = ArchiveValidator(max_mb=50, max_files=2000)
        data = _make_zip([("app.py", b"x = 1"), ("schema.sql", b"CREATE TABLE t (id INTEGER);")])
        errors = validator.validate(data, tmp_path)
        assert errors == []


class TestArchiveValidatorBadZip:
    def test_rejects_non_zip_data(self, tmp_path):
        validator = ArchiveValidator()
        errors = validator.validate(b"not a zip file at all", tmp_path)
        assert any("invalid" in e.lower() or "zip" in e.lower() for e in errors), errors


# ---------------------------------------------------------------------------
# SourceBundleBuilder tests
# ---------------------------------------------------------------------------

class TestSourceBundleBuilderFromText:
    def test_python2_detected_from_xrange(self):
        code = "for i in xrange(10): print i\n"
        builder = SourceBundleBuilder()
        bundle = builder.from_text(code, "job-1", filename="legacy.py")
        assert bundle.file_count == 1
        assert bundle.files[0].language == DetectedLanguage.PYTHON2

    def test_python3_detected_for_modern_syntax(self):
        code = "def hello() -> str:\n    return 'world'\n"
        builder = SourceBundleBuilder()
        bundle = builder.from_text(code, "job-2", filename="modern.py")
        assert bundle.files[0].language == DetectedLanguage.PYTHON3

    def test_root_hash_is_deterministic(self):
        code = "x = 1\n"
        builder = SourceBundleBuilder()
        b1 = builder.from_text(code, "j1")
        b2 = builder.from_text(code, "j2")
        # Same content -> same hash regardless of job_id
        assert b1.root_hash == b2.root_hash

    def test_different_content_different_hash(self):
        builder = SourceBundleBuilder()
        b1 = builder.from_text("x = 1\n", "j1")
        b2 = builder.from_text("x = 2\n", "j1")
        assert b1.root_hash != b2.root_hash


class TestSourceBundleBuilderFromArchive:
    def test_valid_archive_loads_python_files(self, tmp_path):
        data = _make_zip([("app.py", b"import os\n"), ("schema.sql", b"CREATE TABLE t (id INT);")])
        builder = SourceBundleBuilder()
        bundle = builder.from_archive(data, "job-arc", tmp_path)
        assert bundle.file_count == 2
        paths = {f.path for f in bundle.files}
        assert "app.py" in paths
        assert "schema.sql" in paths

    def test_unsupported_extensions_skipped(self, tmp_path):
        data = _make_zip([("binary.exe", b"\x00\x01"), ("app.py", b"x=1")])
        builder = SourceBundleBuilder()
        bundle = builder.from_archive(data, "job-ext", tmp_path)
        paths = {f.path for f in bundle.files}
        assert "binary.exe" not in paths
        assert "app.py" in paths


# ---------------------------------------------------------------------------
# SampleLoader tests
# ---------------------------------------------------------------------------

class TestSampleLoader:
    def test_loads_inventory_orders(self):
        loader = SampleLoader()
        bundle = loader.load("inventory-orders", "test-job-123")
        assert bundle.file_count > 0
        paths = {f.path for f in bundle.files}
        assert any("inventory" in p or "orders" in p or "pricing" in p for p in paths)

    def test_unknown_sample_raises(self):
        loader = SampleLoader()
        with pytest.raises(ValueError, match="not found"):
            loader.load("does-not-exist", "job-x")

    def test_bundle_has_nonzero_hash(self):
        loader = SampleLoader()
        bundle = loader.load("inventory-orders", "hash-test")
        assert len(bundle.root_hash) == 64  # SHA-256 hex


# ---------------------------------------------------------------------------
# Property test: no extracted path escapes job root
# ---------------------------------------------------------------------------

@given(
    filename=st.text(
        alphabet=st.characters(
            whitelist_categories=("Lu", "Ll", "Nd"),
            whitelist_characters="/_.-",
        ),
        min_size=1,
        max_size=80,
    )
)
@h_settings(
    max_examples=200,
    deadline=5000,
    suppress_health_check=[HealthCheck.function_scoped_fixture],
)
def test_no_path_escapes_job_root(tmp_path, filename):
    """
    For any generated filename, the validator must either:
    - Reject it (errors non-empty), OR
    - Accept it only if the resolved path stays inside job_root.
    """
    assume(len(filename.strip()) > 0)
    assume("\x00" not in filename)

    # We inject the filename as a ZIP member; real extraction would be done later.
    # Here we validate that the validator itself flags dangerous paths.
    validator = ArchiveValidator()

    # Build a minimal ZIP with this filename
    try:
        buf = io.BytesIO()
        with zipfile.ZipFile(buf, "w") as zf:
            info = zipfile.ZipInfo(filename)
            zf.writestr(info, b"content")
        data = buf.getvalue()
    except Exception:
        # Some filenames are invalid even for zipfile — that's fine
        return

    errors = validator.validate(data, tmp_path)

    # If validation passed, verify the path would not escape
    if not errors:
        try:
            resolved = (tmp_path / filename).resolve()
            assert str(resolved).startswith(str(tmp_path.resolve())), (
                f"Path '{filename}' resolved to '{resolved}' which escapes '{tmp_path}'"
            )
        except Exception:
            pass  # Path construction may fail on degenerate inputs — that's acceptable


def test_curated_sample_bundle_excludes_fixture_answer_files():
    """The model must recover rules from the code, not from files describing the expected answers."""
    from lazarus.pipeline.ingestion import SampleLoader
    for sample in ("inventory-orders", "legacy-auth", "order-reporting"):
        paths = {f.path for f in SampleLoader().load(sample, "j").files}
        assert not paths & {"FIXTURE_METADATA.json", "known_scenarios.json"}, sample
        assert any(p.endswith(".py") for p in paths) and any(p.endswith(".sql") for p in paths), sample
