"""ResurrectionReport generation and artifact export (M9).

The report is assembled only from persisted stage results; nothing is
estimated. Where a stage was skipped or failed, the report says so.
"""
from __future__ import annotations

import hashlib
import io
import json
import re
import zipfile
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Optional

from lazarus.config import settings
from lazarus.models.autopsy import AutopsyReport
from lazarus.models.common import ExecutionMode
from lazarus.models.dna import SoftwareDNA
from lazarus.models.report import ResurrectionReport
from lazarus.models.specs import SpecArtifacts, TraceabilityMap
from lazarus.models.synthesis import SynthesisChangeType, SynthesisResult
from lazarus.models.verification import VerificationSummary

PIPELINE_STAGES = ("AUTOPSY", "EXTRACTING_DNA", "RECONSTRUCTING_SPECS", "SYNTHESIZING", "VERIFYING", "REPAIRING")
EXCLUDED_NAMES = {".env", "store.db"}
EXCLUDED_PARTS = {"__pycache__", ".pytest_cache"}
STANDING_LIMITATIONS = [
    "Agreement is empirical over the executed cases only; it is not a proof of equivalence.",
    "Only operations listed as tested were exercised; HTTP routes are not differentially verified.",
    "Dynamic verification runs only for approved sample applications.",
]


def _load(results: dict[str, Any], stage: str, model):
    r = results.get(stage)
    if r is None or r.status != "completed" or not r.artifact_json:
        return None
    try:
        return model.model_validate_json(r.artifact_json)
    except Exception:
        return None


def _json(results: dict[str, Any], stage: str) -> Optional[dict]:
    r = results.get(stage)
    if r is None or not r.artifact_json:
        return None
    return json.loads(r.artifact_json)


_FIXTURE_PREFIX_RE = re.compile(r"/[^\"\s]*?/(fixtures/)")
_JOB_PREFIX_RE = re.compile(r"/[^\"\s]*?/[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}/")


def scrub_paths(text: str, job_id: str) -> str:
    """Remove host and container directory prefixes from text leaving the API or the ZIP.

    Also strips prefixes recorded on another machine (e.g. a replay recorded on a laptop):
    anything in front of `fixtures/` is dropped."""
    from lazarus.engine.targets import FIXTURES

    for prefix in (str(Path(settings.jobs_root) / job_id), str(FIXTURES.parent)):
        text = text.replace(prefix.rstrip("/") + "/", "").replace(prefix.rstrip("/"), ".")
    text = text.replace("<job>/", "").replace("<job>", ".")   # portable recordings
    text = _JOB_PREFIX_RE.sub("", text)          # job directories recorded elsewhere
    return _FIXTURE_PREFIX_RE.sub(r"\1", text)


def resolve_modern_dir(value: str) -> Optional[Path]:
    """Directory of a recorded modern target, valid on this machine or None.

    Recordings may carry an absolute path from the machine that made them; fall back to
    the same path relative to this checkout's `fixtures/` directory."""
    from lazarus.engine.targets import FIXTURES

    path = Path(value)
    if path.is_dir():
        return path
    if "fixtures" in path.parts:
        candidate = FIXTURES.parent / Path(*path.parts[path.parts.index("fixtures"):])
        if candidate.is_dir():
            return candidate
    return None


def stage_rows(results: dict[str, Any]) -> list[dict[str, Any]]:
    rows = []
    for stage in PIPELINE_STAGES:
        r = results.get(stage)
        if r is None:
            continue
        note = None
        if r.status != "completed" and r.artifact_json:
            try:
                note = json.loads(r.artifact_json).get("reason")
            except (ValueError, AttributeError):
                note = None
        rows.append({"stage": stage, "status": r.status, "note": note,
                     "completed_at": r.completed_at.isoformat() if r.completed_at else None})
    return rows


def build_report(job, results: dict[str, Any]) -> ResurrectionReport:
    autopsy = _load(results, "AUTOPSY", AutopsyReport)
    dna = _load(results, "EXTRACTING_DNA", SoftwareDNA)
    specs = _load(results, "RECONSTRUCTING_SPECS", SpecArtifacts)
    synthesis = _load(results, "SYNTHESIZING", SynthesisResult)
    engine = _json(results, "ENGINE")
    meta = _json(results, "JOB_META") or {}
    verifying = _json(results, "VERIFYING") if results.get("VERIFYING") and results["VERIFYING"].status != "completed" else None
    traceability = _load(results, "TRACEABILITY", TraceabilityMap) or (specs.traceability_map if specs else None) \
        or TraceabilityMap(job_id=job.job_id, links={}, generated_at=datetime.now(timezone.utc))

    limitations = list(STANDING_LIMITATIONS)
    hashes: dict[str, str] = {}
    source = _json(results, "SOURCE")
    if source:
        hashes["legacy_source_bundle"] = source.get("root_hash", "")
    if synthesis:
        for f in synthesis.files:
            hashes["generated/" + f.path] = hashlib.sha256(f.content.encode()).hexdigest()
    remediations = [c for c in (synthesis.synthesis_changes if synthesis else [])
                    if c.change_type == SynthesisChangeType.INTENTIONAL_SECURITY_IMPROVEMENT]
    db_notes = [c.description + " - " + c.rationale for c in (synthesis.synthesis_changes if synthesis else [])
                if c.change_type == SynthesisChangeType.APPROVED_MODERNIZATION]

    if engine:
        final, first = engine["final_report"], engine["initial_report"]
        hashes.update({"verification/" + k: v for k, v in engine.get("artifact_hashes", {}).items()})
        unresolved = [c for c in final["test_cases"] if c.get("classification") == "UNEXPECTED_DIVERGENCE"]
        claimed = False   # never claimed; see VerificationSummary docs
        summary = VerificationSummary(
            total_examples=final["total_examples"], agreed=final["agreed"],
            agreement_description=(
                "%d/%d executed cases agreed exactly; %d more differed only by approved intentional security "
                "changes; %d unexpected divergence(s); %d inconclusive. Target: %s." % (
                    final["agreed"], final["total_examples"], final["intentional_improvements"],
                    final["unexpected_divergences"], final["inconclusive"], engine["label"])),
            unexpected_divergences=final["unexpected_divergences"], is_complete_equivalence_claimed=claimed,
            operations_tested=final["operations_tested"], operations_untested=final["operations_untested"])
        if not db_notes:
            db_notes = [n for n in final.get("scope_notes", []) if "Normalizations" in n]
        db_notes += ["Modern runtime: %s" % v for k, v in final.get("environment", {}).items()
                     if k in ("modern_database", "modern_runtime_image")]
        for key, value in final.get("environment", {}).items():
            if str(value).startswith("NOT ENFORCED"):
                limitations.append("Sandbox control %s %s" % (key, value))
        repair = engine.get("repair")
        counterexamples = [{
            "target_op": d["target_op"], "occurrences": d["occurrences"],
            "minimized_case": d["minimized_case"], "legacy_step": d["legacy_step"], "modern_step": d["modern_step"],
            "reason": d["verdict"]["reason"], "associated_rule_id": d.get("associated_rule_id"),
            "regression_file": Path(d["regression_file"]).name} for d in engine.get("divergences", [])]
        initial = {k: first[k] for k in ("total_examples", "agreed", "unexpected_divergences",
                                         "intentional_improvements", "inconclusive", "random_seed", "mode")}
    else:
        unresolved, counterexamples, repair, initial, final = [], [], None, None, None
        reason = (verifying or {}).get("reason", "Verification did not run for this job.")
        summary = VerificationSummary(total_examples=0, agreed=0, agreement_description="Not performed: " + reason,
                                      unexpected_divergences=0, is_complete_equivalence_claimed=False,
                                      operations_tested=[], operations_untested=[])
        limitations.append("No dynamic verification evidence exists for this job: " + reason)

    mode = str(getattr(job.execution_mode, "value", job.execution_mode)).upper()
    mode = next((m for m in ("LIVE", "DETERMINISTIC", "REPLAY") if mode.endswith(m)), "LIVE")
    return ResurrectionReport(
        job_id=job.job_id, generated_at=datetime.now(timezone.utc),
        source_hash=(source or {}).get("root_hash", ""), artifact_hashes=hashes,
        execution_mode=ExecutionMode[mode],
        is_controlled_demonstration=bool(meta.get("is_controlled_demonstration", False)),
        business_rules=dna.business_rules if dna else [],
        security_findings=autopsy.vulnerability_findings if autopsy else [],
        security_remediations=remediations, verification_summary=summary,
        repair_history=[a for a in (repair or {}).get("attempts", [])], unresolved_divergences=unresolved,
        database_compatibility_notes=db_notes, known_limitations=limitations, traceability_map=traceability,
        final_stage=job.stage, state_reasons=meta.get("state_reasons", []), stages=stage_rows(results),
        verification_performed=engine is not None,
        verification_target=engine["label"] if engine else None,
        verification_target_description=next((n for n in (final or {}).get("scope_notes", [])
                                               if n.startswith("Modern target")), None),
        verification_initial=initial, verification_environment=(final or {}).get("environment", {}),
        examples_per_operation=(final or {}).get("examples_per_operation", {}),
        invariants=engine.get("invariants", []) if engine else [], counterexamples=counterexamples,
        repair_summary=None if not repair else {k: repair[k] for k in (
            "repair_model", "max_attempts", "attempts_scope", "resolved_divergences", "unresolved_divergences",
            "baseline_integrity_verified", "protocol_violations", "final_evaluation_examples",
            "final_evaluation_divergences", "final_evaluation_inconclusive")},
        application_checks=[c.model_dump() for c in (synthesis.checks if synthesis else [])],
        application_checks_target=synthesis.checks_target if synthesis and synthesis.checks else None,
        application_checks_as_synthesized=[c.model_dump() for c in (synthesis.checks_as_synthesized if synthesis else [])],
        replay_of=meta.get("replay_of"), notes=meta.get("notes", []))


def _check_lines(checks: list[dict]) -> list[str]:
    """One line per check; a failure shows its first meaningful detail line (assertion, not a pytest banner)."""
    from lazarus.engine.appcheck import summary_line as first
    return ["- **%s** %s%s" % ("PASS" if c["ok"] else "FAIL", c["name"], "" if c["ok"] else ": " + first(c["detail"]))
            for c in checks] + [""]


def render_markdown(r: ResurrectionReport) -> str:
    v = r.verification_summary
    out = ["# Resurrection Report", "",
           "> Generated by Lazarus DB at %s. Execution mode: **%s**.%s" % (
               r.generated_at.isoformat(timespec="seconds"), r.execution_mode.value,
               " **Controlled Demonstration - Seeded Defect.**" if r.is_controlled_demonstration else ""), ""]
    for note in r.notes:
        out += ["> " + note, ""]
    out += ["## Outcome", "", "- Final state: `%s`" % r.final_stage]
    out += ["- " + x for x in r.state_reasons] + [""]
    out += ["## Pipeline stages", "", "| Stage | Status | Note |", "|---|---|---|"]
    out += ["| %s | %s | %s |" % (s["stage"], s["status"], (s.get("note") or "").replace("|", "/")) for s in r.stages] + [""]
    out += ["## Verification", "", v.agreement_description, ""]
    if r.verification_initial:
        i = r.verification_initial
        out += ["Before repair: %d/%d agreed, %d unexpected divergence(s) (seed %s, %s mode)." % (
            i["agreed"], i["total_examples"], i["unexpected_divergences"], i["random_seed"], i["mode"]), ""]
    if r.verification_target_description:
        out += [r.verification_target_description, ""]
    if r.examples_per_operation:
        out += ["| Operation | Executed cases |", "|---|---|"]
        out += ["| %s | %d |" % kv for kv in sorted(r.examples_per_operation.items())] + [""]
    if v.operations_untested:
        out += ["Untested operations: " + ", ".join(v.operations_untested), ""]
    if r.invariants:
        out += ["### Independent invariants", "", "| Id | Description | Cases | Legacy violations | Modern violations |", "|---|---|---|---|---|"]
        out += ["| %s | %s | %d | %d | %d |" % (i["invariant_id"], i["description"], i["cases_checked"],
                                                i["legacy_violation_count"], i["modern_violation_count"]) for i in r.invariants] + [""]
    if r.counterexamples:
        out += ["## Counterexamples", ""]
        for c in r.counterexamples:
            out += ["- `%s` (%d divergent cases): %s. Minimized input: `%s`. Legacy `%s`, modern `%s`. Preserved as `%s`." % (
                c["target_op"], c["occurrences"], c["reason"], json.dumps(c["minimized_case"]["steps"]),
                json.dumps(c["legacy_step"]["return_value"]), json.dumps(c["modern_step"]["return_value"]),
                c["regression_file"])]
        out.append("")
    if r.repair_summary:
        rs = r.repair_summary
        out += ["## Repair history", "", "Proposer: %s (up to %d attempts per divergence group; %d attempts used in total). Baseline integrity verified: %s. Held-out evaluation: %d cases, "
                "%d unexpected, %d inconclusive." % (rs["repair_model"], rs["max_attempts"], len(r.repair_history), rs["baseline_integrity_verified"],
                                                    rs["final_evaluation_examples"], rs["final_evaluation_divergences"],
                                                    rs["final_evaluation_inconclusive"]), ""]
        for a in r.repair_history:
            out += ["### Attempt %d - %s" % (a.attempt_number, "accepted" if not a.rejected else "rejected: " + (a.rejection_reason or "")),
                    "", "```diff", a.patch_diff.rstrip() or "(no patch)", "```", ""]
    if r.application_checks:
        out += ["## Generated application checks", "",
                "The exported application (%s) was compiled, imported, migrated and tested in the sandbox." % (
                    r.application_checks_target or "as synthesized"), ""]
        out += _check_lines(r.application_checks)
        if r.application_checks_as_synthesized:
            out += ["Before repair, the application as the model wrote it:", ""]
            out += _check_lines(r.application_checks_as_synthesized)
    out += ["## Security findings", ""]
    out += ["- **%s** %s at `%s:%d` - %s" % (f.severity.value, f.category, f.file_path, f.line_start, f.remediation)
            for f in r.security_findings] or ["- none recorded"]
    out += ["", "## Business rules", ""]
    out += ["- `%s` %s (%s, confidence %s)" % (b.rule_id, b.name, b.category.value, b.confidence.value)
            for b in r.business_rules] or ["- Not extracted for this job."]
    out += ["", "## Database compatibility", ""] + (["- " + n for n in r.database_compatibility_notes] or ["- none recorded"])
    out += ["", "## Unresolved issues", ""] + (["- `%s` %s" % (u["test_id"], u["operation"]) for u in r.unresolved_divergences] or ["- none"])
    out += ["", "## Known limitations", ""] + ["- " + x for x in r.known_limitations]
    out += ["", "## Artifact hashes (SHA-256)", "", "| Artifact | SHA-256 |", "|---|---|"]
    out += ["| %s | `%s` |" % kv for kv in sorted(r.artifact_hashes.items())]
    return "\n".join(out) + "\n"


# ---------------------------------------------------------------------------
# Export
# ---------------------------------------------------------------------------
def modern_variants(job_id: str, results: dict[str, Any]) -> list[dict[str, Any]]:
    """Modern implementations available for comparison and export."""
    out = []
    job_dir = Path(settings.jobs_root) / job_id
    generated = job_dir / "generated"
    if generated.is_dir():
        out.append({"id": "generated", "root": generated, "label": "AI-synthesized application (Stage 4)",
                    "description": "Generated by the configured AI provider; untrusted until verified."})
    engine = _json(results, "ENGINE")
    target_dir = resolve_modern_dir(engine["modern_dir"]) if engine and engine.get("modern_dir") else None
    if target_dir is not None and target_dir.resolve() != generated.resolve():
        out.append({"id": "target", "root": target_dir, "label": engine["label"],
                    "description": engine.get("modern_description", "")})
    repaired = job_dir / "verification" / "repaired"
    if repaired.is_dir():
        out.append({"id": "repaired", "root": repaired, "label": "Repaired implementation",
                    "description": "Verified implementation after accepted repair patch(es)."})
    return out


def _files(root: Path) -> list[Path]:
    return sorted(p for p in root.rglob("*") if p.is_file() and p.name not in EXCLUDED_NAMES
                  and not EXCLUDED_PARTS.intersection(p.relative_to(root).parts) and p.suffix != ".pyc")


REGRESSION_TEST = '''"""Replays every preserved Lazarus counterexample against app.core (contract v1).

Expected behaviour is the recorded legacy (Python 2.7) result. Requires a
PostgreSQL database: DATABASE_URL=postgresql+psycopg://user:pw@host:5432/db
Run from application/:  pytest ../tests/test_lazarus_regressions.py
"""
import importlib
import json
import os
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
REGRESSIONS = sorted((ROOT / "verification" / "regressions").glob("regression_*.json"))
MODULES = {"get_product": "inventory", "get_all_products": "inventory", "update_stock": "inventory",
           "add_product": "inventory", "get_discount_tier": "pricing", "calculate_discount": "pricing",
           "round_currency": "pricing", "create_order": "orders", "cancel_order": "orders",
           "get_order": "orders", "list_orders": "orders"}
VOLATILE = {"created_at"}


def _plain(value):
    if isinstance(value, tuple):
        value = list(value)
    if isinstance(value, list):
        return [_plain(v) for v in value]
    if isinstance(value, dict):
        return {k: _plain(v) for k, v in value.items() if k not in VOLATILE}
    return value


def _typed(value):
    if isinstance(value, list):
        return [_typed(v) for v in value]
    if isinstance(value, dict):
        return {k: _typed(v) for k, v in sorted(value.items())}
    return (type(value).__name__, value)


@pytest.fixture
def core(monkeypatch):
    if "DATABASE_URL" not in os.environ:
        pytest.skip("DATABASE_URL not set")
    import sys
    sys.path.insert(0, str(ROOT / "application"))
    import psycopg
    from app.core import db
    url = os.environ["DATABASE_URL"].replace("postgresql+psycopg://", "postgresql://")
    with psycopg.connect(url, autocommit=True) as conn:
        conn.execute("DROP SCHEMA public CASCADE")
        conn.execute("CREATE SCHEMA public")
        conn.execute((ROOT / "application/app/core/schema.sql").read_text())
        conn.execute((ROOT / "legacy/seed_data.sql").read_text())
    db.engine.dispose()
    return {m: importlib.import_module("app.core." + m) for m in set(MODULES.values())}


TABLES = ("products", "orders", "order_items")


def _snapshot():
    import psycopg
    url = os.environ["DATABASE_URL"].replace("postgresql+psycopg://", "postgresql://")
    state = {}
    with psycopg.connect(url) as conn:
        for table in TABLES:
            cur = conn.execute("SELECT * FROM %s ORDER BY id" % table)
            cols = [d.name for d in cur.description]
            state[table] = [{c: v for c, v in zip(cols, row) if c not in VOLATILE} for row in cur.fetchall()]
    return state


@pytest.mark.parametrize("path", REGRESSIONS, ids=[p.stem for p in REGRESSIONS])
def test_counterexample_matches_legacy(path, core):
    """Return value, exception type AND resulting table contents must equal the legacy run."""
    record = json.loads(path.read_text())
    for step, expected in zip(record["case"]["steps"], record["legacy_result"]["steps"]):
        func = getattr(core[MODULES[step["op"]]], step["op"])
        try:
            actual, error = _plain(func(**step["args"])), None
        except Exception as exc:  # behaviour under test
            actual, error = None, type(exc).__name__
        assert error == expected["exception_type"], step
        assert _typed(actual) == _typed(_plain(expected["return_value"])), step
        assert _typed(_snapshot()) == _typed(_plain(expected["db_state"])), "table contents differ after %s" % step["op"]
'''


def build_export(job, results: dict[str, Any], report: ResurrectionReport) -> bytes:
    job_dir = Path(settings.jobs_root) / job.job_id
    entries: dict[str, bytes] = {}

    def add_tree(root: Path, prefix: str) -> None:
        for p in _files(root):
            entries[prefix + str(p.relative_to(root))] = p.read_bytes()

    variants = {v["id"]: v for v in modern_variants(job.job_id, results)}
    app = variants.get("repaired") or variants.get("generated") or variants.get("target")
    if app:
        add_tree(app["root"], "application/")
    if "generated" in variants and app is not variants["generated"]:
        add_tree(variants["generated"]["root"], "generated_before_repair/")
    source = _json(results, "SOURCE")
    for f in (source or {}).get("files", []):
        entries["legacy/" + f["path"]] = f["content"].encode()
    verification = job_dir / "verification"
    for name in ("baseline.json", "verification_initial.json", "verification_final.json", "repair_report.json",
                 "engine_result.json"):
        if (verification / name).is_file():
            raw = (verification / name).read_bytes()
            # baseline.json is sealed by hash and contains no paths; everything else is scrubbed.
            entries["verification/" + name] = raw if name == "baseline.json" else \
                scrub_paths(raw.decode("utf-8"), job.job_id).encode("utf-8")
    if (verification / "regressions").is_dir():
        add_tree(verification / "regressions", "verification/regressions/")
        entries["tests/test_lazarus_regressions.py"] = REGRESSION_TEST.encode()
    specs = _load(results, "RECONSTRUCTING_SPECS", SpecArtifacts)
    if specs:
        entries[".kiro/specs/requirements.md"] = specs.requirements_md.encode()
        entries[".kiro/specs/design.md"] = specs.design_md.encode()
        entries[".kiro/specs/tasks.md"] = specs.tasks_md.encode()
        entries[".kiro/specs/traceability.json"] = report.traceability_map.model_dump_json(indent=2).encode()
    entries["report/resurrection_report.json"] = report.model_dump_json(indent=2).encode()
    entries["report/resurrection_report.md"] = render_markdown(report).encode()
    entries["README.md"] = _export_readme(report, app, bool(specs)).encode()
    entries = {k: v for k, v in entries.items() if Path(k).name not in EXCLUDED_NAMES}
    manifest = "".join("%s  %s\n" % (hashlib.sha256(data).hexdigest(), name) for name, data in sorted(entries.items()))
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as zf:
        for name, data in sorted(entries.items()):
            zf.writestr(name, data)
        zf.writestr("MANIFEST.txt", manifest)
    return buf.getvalue()


def _export_readme(r: ResurrectionReport, app: Optional[dict], has_specs: bool) -> str:
    lines = ["# Lazarus DB resurrection export", "",
             "Job `%s`, execution mode %s, final state `%s`." % (r.job_id, r.execution_mode.value, r.final_stage), ""]
    if r.is_controlled_demonstration:
        lines += ["**Controlled Demonstration - Seeded Defect.** The defect was seeded by hand, not discovered.", ""]
    lines += ["## Contents", "",
              "- `application/` - %s" % (app["label"] + ". " + app["description"] if app else "no modern application was produced"),
              "- `application/scripts/migrate_sqlite_to_postgres.py` - copies legacy SQLite data into PostgreSQL "
              "(refuses non-empty targets, validates every value, all-or-nothing; see its docstring)",
              "- `legacy/` - the original legacy source analysed by this job",
              "- `report/` - resurrection report (JSON and Markdown)",
              "- `verification/` - sealed legacy baseline, counterexamples and verification reports",
              "- `tests/test_lazarus_regressions.py` - replays every preserved counterexample against `application/app/core`",
              "- `.kiro/specs/` - %s" % ("AI-generated requirements, design, tasks and traceability (not authored by Kiro)"
                                         if has_specs else "absent: specifications were not reconstructed for this job"),
              "- `MANIFEST.txt` - SHA-256 of every file; check with `sha256sum -c MANIFEST.txt`", "",
              "## Run the application", "",
              "```bash", "cd application", "pip install -r requirements.txt",
              "export DATABASE_URL=postgresql+psycopg://lazarus:lazarus@localhost:5432/lazarus",
              "psql \"${DATABASE_URL/+psycopg/}\" -f app/core/schema.sql -f ../legacy/seed_data.sql",
              "uvicorn app.main:app --reload", "```", "",
              "If the application ships a docker-compose.yml, `docker compose up` starts it with PostgreSQL.", "",
              "## Run the preserved counterexamples", "",
              "```bash", "pip install pytest psycopg[binary] sqlalchemy", "DATABASE_URL=... pytest tests/", "```", "",
              "## Verification summary", "", r.verification_summary.agreement_description, ""]
    lines += ["- " + x for x in r.known_limitations]
    return "\n".join(lines) + "\n"
