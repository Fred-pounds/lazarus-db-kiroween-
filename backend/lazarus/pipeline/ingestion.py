"""
Source bundle ingestion: archive validation, extraction, and SourceBundle construction.
"""
import hashlib
import io
import re
import os
import zipfile
from pathlib import Path, PurePosixPath
from typing import List, Optional

from lazarus.models.source import SourceBundle, SourceFile, DetectedLanguage
from lazarus.models.common import ConfidenceLevel


class ArchiveValidationError(Exception):
    def __init__(self, errors: list) -> None:
        self.errors = errors
        super().__init__(str(errors))


_DRIVE_RE = re.compile(r"^[A-Za-z]:")


def unsafe_member_name(name: str) -> str | None:
    """Reason a zip member name is unacceptable, or None. Used by validator AND builder."""
    normalized = name.replace("\\", "/")
    if not name or "\x00" in name:
        return "empty or NUL in name"
    if PurePosixPath(normalized).is_absolute() or name.startswith("\\"):
        return "absolute path"
    if _DRIVE_RE.match(name):
        return "drive-letter path"
    if ".." in normalized.split("/"):
        return "path traversal"
    return None


class ArchiveValidator:
    # Declared decompressed size across all members. A zip bomb is tiny compressed.
    MAX_UNCOMPRESSED_FACTOR = 2

    def __init__(self, max_mb: int = 50, max_files: int = 2000) -> None:
        self.max_bytes = max_mb * 1024 * 1024
        self.max_uncompressed = self.max_bytes * self.MAX_UNCOMPRESSED_FACTOR
        self.max_files = max_files

    def validate(self, data: bytes, job_root: Path) -> list:
        """Return a list of error strings. An empty list means the archive is valid."""
        errors = []

        if len(data) > self.max_bytes:
            errors.append(f"Archive exceeds {self.max_bytes // (1024 * 1024)} MB limit")
            return errors  # fail fast

        try:
            with zipfile.ZipFile(io.BytesIO(data)) as zf:
                members = zf.infolist()

                if len(members) > self.max_files:
                    errors.append(
                        f"Archive contains {len(members)} files, limit is {self.max_files}"
                    )
                    return errors

                declared = sum(m.file_size for m in members)
                if declared > self.max_uncompressed:
                    errors.append("Archive expands to %d MB uncompressed, limit is %d MB"
                                  % (declared // (1024 * 1024), self.max_uncompressed // (1024 * 1024)))
                    return errors
                for member in members:
                    reason = unsafe_member_name(member.filename)
                    if reason:
                        label = "Path traversal" if reason == "path traversal" else reason.capitalize()
                        errors.append(f"{label} rejected: {member.filename}")
                        continue
                    # Reject entries that resolve outside job_root
                    try:
                        resolved = (job_root / member.filename).resolve()
                        if resolved != job_root.resolve() and job_root.resolve() not in resolved.parents:
                            errors.append(f"Path traversal rejected: {member.filename}")
                            continue
                    except Exception:
                        errors.append(f"Invalid path: {member.filename}")
                        continue
                    # Reject symlinks (Unix mode in external_attr high 16 bits)
                    unix_mode = (member.external_attr >> 16) & 0o170000
                    if unix_mode == 0o120000:
                        errors.append(f"Symlink rejected: {member.filename}")
        except zipfile.BadZipFile as exc:
            errors.append(f"Invalid ZIP archive: {exc}")

        return errors


class SourceBundleBuilder:
    SUPPORTED_EXTENSIONS = {".py", ".sql", ".txt", ".md", ".cfg", ".ini", ".toml", ".json"}
    MAX_FILE_SIZE = 1024 * 1024  # 1 MB per file

    def from_archive(self, data: bytes, job_id: str, job_root: Path) -> SourceBundle:
        source_dir = job_root / "source"
        source_dir.mkdir(parents=True, exist_ok=True)

        files: list[SourceFile] = []
        with zipfile.ZipFile(io.BytesIO(data)) as zf:
            for member in zf.infolist():
                if member.is_dir() or unsafe_member_name(member.filename):
                    continue    # defence in depth: never trust names even if validation was skipped
                ext = Path(member.filename).suffix.lower()
                if ext not in self.SUPPORTED_EXTENSIONS:
                    continue
                if member.file_size > self.MAX_FILE_SIZE:
                    continue
                with zf.open(member) as handle:      # bounded read: the header size may lie
                    content_bytes = handle.read(self.MAX_FILE_SIZE + 1)
                if len(content_bytes) > self.MAX_FILE_SIZE:
                    continue
                try:
                    content = content_bytes.decode("utf-8", errors="replace")
                except Exception:
                    continue

                files.append(
                    SourceFile(
                        path=member.filename,
                        content=content,
                        size_bytes=len(content_bytes),
                        language=_detect_language(member.filename, content),
                    )
                )

        return _build_bundle(job_id, files)

    def from_text(
        self, text: str, job_id: str, filename: str = "pasted_source.py"
    ) -> SourceBundle:
        lang = _detect_language(filename, text)
        files = [
            SourceFile(
                path=filename,
                content=text,
                size_bytes=len(text.encode()),
                language=lang,
            )
        ]
        return _build_bundle(job_id, files)

    # Files that describe the expected findings or behaviour of a curated fixture. They are
    # test aids, not legacy source: sending them to an analysis model would hand it the answers.
    TEST_AID_FILES = frozenset({"FIXTURE_METADATA.json", "known_scenarios.json"})

    def from_fixture(self, fixture_path: Path, job_id: str) -> SourceBundle:
        files: list[SourceFile] = []
        for fpath in sorted(fixture_path.rglob("*")):
            if not fpath.is_file() or fpath.name in self.TEST_AID_FILES:
                continue
            ext = fpath.suffix.lower()
            if ext not in self.SUPPORTED_EXTENSIONS:
                continue
            rel = str(fpath.relative_to(fixture_path))
            try:
                content = fpath.read_text(encoding="utf-8", errors="replace")
            except Exception:
                continue
            files.append(
                SourceFile(
                    path=rel,
                    content=content,
                    size_bytes=fpath.stat().st_size,
                    language=_detect_language(rel, content),
                )
            )
        return _build_bundle(job_id, files)


class SampleLoader:
    FIXTURES_DIR = Path(__file__).parent.parent.parent.parent / "fixtures"

    SAMPLE_IDS = [
        "inventory-orders",
        "inventory-orders-defective",
        "legacy-auth",
        "order-reporting",
    ]

    def load(self, sample_id: str, job_id: str) -> SourceBundle:
        from lazarus.engine.targets import get_target

        target = get_target(sample_id)
        # A verification target may reuse another sample's legacy source
        # (the seeded-defect demo verifies the unmodified inventory-orders code).
        fixture_path = Path(target.legacy_dir) if target else self.FIXTURES_DIR / sample_id
        if not fixture_path.exists():
            raise ValueError(
                f"Sample '{sample_id}' not found at {fixture_path}"
            )
        builder = SourceBundleBuilder()
        return builder.from_fixture(fixture_path, job_id)


# ---------------------------------------------------------------------------
# Internal helpers
# ---------------------------------------------------------------------------

def _detect_language(path: str, content: str) -> DetectedLanguage:
    if path.endswith(".sql"):
        return DetectedLanguage.SQL
    if path.endswith(".py"):
        py2_markers = [
            "print ",
            "print\t",
            "except ",
            "raise ValueError,",
            "basestring",
            "unicode(",
            "xrange(",
            "raw_input(",
        ]
        if any(m in content for m in py2_markers):
            return DetectedLanguage.PYTHON2
        return DetectedLanguage.PYTHON3
    return DetectedLanguage.UNKNOWN


def _hash_bundle(files: list) -> str:
    h = hashlib.sha256()
    for f in sorted(files, key=lambda x: x.path):
        h.update(f.path.encode())
        h.update(f.content.encode())
    return h.hexdigest()


def _build_bundle(job_id: str, files: list) -> SourceBundle:
    lang_counts: dict = {}
    for f in files:
        if f.language:
            lang_counts[f.language] = lang_counts.get(f.language, 0) + 1

    primary_lang = max(lang_counts, key=lang_counts.get) if lang_counts else None

    return SourceBundle(
        job_id=job_id,
        files=files,
        root_hash=_hash_bundle(files),
        detected_primary_language=primary_lang,
        file_count=len(files),
    )
