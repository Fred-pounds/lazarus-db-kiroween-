"""Stage 2: Software DNA Extraction — business rule archaeology via AI analysis."""
from __future__ import annotations

import hashlib
import json
import logging
from datetime import datetime, timezone
from typing import Callable

from lazarus.ai.base import AIProvider, AIQuotaError
from lazarus.ai.prompt_builder import PromptBuilder
from lazarus.models.autopsy import AutopsyReport, RuleCategory
from lazarus.models.common import ConfidenceLevel
from lazarus.models.dna import (
    BusinessRule,
    DatabaseEntity,
    SoftwareDNA,
    SourceEvidence,
    StateTransition,
    VerificationStatus,
)
from lazarus.models.source import SourceBundle, SourceFile

logger = logging.getLogger(__name__)


# ---------------------------------------------------------------------------
# Rule ID helpers
# ---------------------------------------------------------------------------

def _content_hash(content: str) -> str:
    """Return the first 8 hex characters of the SHA-256 of a string."""
    return hashlib.sha256(content.encode()).hexdigest()[:8]


def _assign_rule_ids(
    rules: list[BusinessRule],
    bundle: SourceBundle,
) -> list[BusinessRule]:
    """Assign stable ``BR-{hash[:8]}-{seq:04d}`` IDs in-place.

    The hash prefix is derived from the source file content referenced by the
    rule's first SourceEvidence entry.  Rules with no source evidence use the
    bundle root_hash as the content anchor.
    """
    # Build a path -> content map for quick lookup
    file_map: dict[str, str] = {sf.path: sf.content for sf in bundle.files}

    # Track per-file sequence counters so IDs are deterministic per file
    file_seq: dict[str, int] = {}

    updated: list[BusinessRule] = []
    for rule in rules:
        # Find the anchor content
        anchor: str | None = None
        if rule.source_evidence:
            fp = rule.source_evidence[0].file_path
            anchor = file_map.get(fp)
        if anchor is None:
            anchor = bundle.root_hash

        h = _content_hash(anchor)
        file_seq[h] = file_seq.get(h, 0) + 1
        seq = file_seq[h]
        new_id = f"BR-{h}-{seq:04d}"

        # Pydantic models are immutable by default; create a copy with the new id
        updated.append(rule.model_copy(update={"rule_id": new_id}))

    return updated


# ---------------------------------------------------------------------------
# Main extractor
# ---------------------------------------------------------------------------

class DNAExtractionError(Exception):
    """Raised when AI extraction fails validation or the provider call fails
    after all bounded retries. The pipeline records this as a FAILED stage;
    no substitute DNA is ever fabricated."""

    def __init__(self, attempts: int, last_error: str) -> None:
        self.attempts = attempts
        self.last_error = last_error
        super().__init__(
            f"DNA extraction failed after {attempts} attempts: {last_error}"
        )


class DNAExtractor:
    """Extract SoftwareDNA from a source bundle and autopsy report using an AI provider."""

    MAX_RULES = 30
    MAX_RETRIES = 3

    def __init__(
        self,
        provider: AIProvider,
        progress_callback: Callable | None = None,
    ) -> None:
        self.provider = provider
        self.progress_callback = progress_callback

    async def extract(
        self,
        bundle: SourceBundle,
        autopsy: AutopsyReport,
        job_id: str,
    ) -> SoftwareDNA:
        """Run extraction and return a fully populated SoftwareDNA."""
        if self.progress_callback:
            await self.progress_callback("Building extraction prompt…")

        wrapped_sources = [
            PromptBuilder.wrap_source(sf.content, job_id, sf.path)
            for sf in bundle.files
            if sf.language and sf.language.value in ("PYTHON2", "PYTHON3", "SQL")
        ]

        autopsy_summary = self._build_autopsy_summary(autopsy)
        prompt = PromptBuilder.build_dna_prompt(autopsy_summary, wrapped_sources)

        if self.progress_callback:
            await self.progress_callback("Calling AI provider for DNA extraction…")

        raw_dna = await self._call_ai_with_retries(prompt, job_id, bundle)

        if self.progress_callback:
            await self.progress_callback(
                f"Extracted {len(raw_dna['business_rules'])} business rules; assigning stable IDs…"
            )

        # Assign stable rule IDs
        rules_with_ids = _assign_rule_ids(raw_dna["business_rules"], bundle)

        if self.progress_callback:
            await self.progress_callback(
                f"DNA extraction complete: {len(rules_with_ids)} rules, "
                f"{len(raw_dna['database_entities'])} entities"
            )

        confidence_str = raw_dna.get("extraction_confidence", "MEDIUM").upper()
        try:
            extraction_confidence = ConfidenceLevel(confidence_str)
        except ValueError:
            extraction_confidence = ConfidenceLevel.MEDIUM

        return SoftwareDNA(
            job_id=job_id,
            completed_at=datetime.now(timezone.utc),
            source_hash=bundle.root_hash,
            business_rules=rules_with_ids,
            database_entities=raw_dna["database_entities"],
            state_transitions=raw_dna["state_transitions"],
            business_invariants=raw_dna["business_invariants"],
            extraction_model=self.provider.model_name,
            extraction_confidence=extraction_confidence,
        )

    # ------------------------------------------------------------------
    # Private helpers
    # ------------------------------------------------------------------

    async def _call_ai_with_retries(
        self,
        prompt: str,
        job_id: str,
        bundle: SourceBundle,
    ) -> dict:
        """Call the AI provider and validate the response, retrying up to MAX_RETRIES times."""
        last_exc: Exception | None = None

        for attempt in range(self.MAX_RETRIES):
            try:
                raw = await self.provider.complete_json(
                    prompt,
                    max_retries=1,  # let our outer loop handle retries
                    timeout_s=120.0,
                )
                return self._parse_response(raw, bundle)
            except AIQuotaError as exc:
                if exc.daily:   # retrying cannot help; fail with the provider's own explanation
                    raise DNAExtractionError(attempt + 1, str(exc)) from exc
                last_exc = exc
                logger.warning("DNA AI call hit a per-minute quota on attempt %d/%d", attempt + 1, self.MAX_RETRIES)
            except (ValueError, KeyError, TypeError) as exc:
                last_exc = exc
                logger.warning(
                    "DNA AI response validation failed on attempt %d/%d: %s",
                    attempt + 1,
                    self.MAX_RETRIES,
                    exc,
                )
            except Exception as exc:
                last_exc = exc
                logger.warning(
                    "DNA AI call failed on attempt %d/%d: %s",
                    attempt + 1,
                    self.MAX_RETRIES,
                    exc,
                )

        logger.error(
            "DNA extraction failed after %d attempts: %s",
            self.MAX_RETRIES,
            last_exc,
        )
        raise DNAExtractionError(self.MAX_RETRIES, str(last_exc)[:300])

    def _parse_response(self, raw: object, bundle: SourceBundle) -> dict:
        """Validate and normalise the AI response dict into typed Pydantic objects."""
        if not isinstance(raw, dict):
            raise ValueError(f"Expected a dict from AI, got {type(raw).__name__}")

        # --- Business rules ---
        raw_rules = raw.get("business_rules") or []
        if not isinstance(raw_rules, list):
            raise ValueError("business_rules must be a list")

        rules: list[BusinessRule] = []
        rejected: list[str] = []
        for item in raw_rules[: self.MAX_RULES]:
            if not isinstance(item, dict):
                rejected.append("rule is a %s, not an object" % type(item).__name__)
                continue
            try:
                rules.append(self._parse_rule(item, bundle))
            except Exception as exc:
                rejected.append("%s: %s" % (str(item.get("name"))[:60], str(exc)[:160]))
                logger.warning("Skipping malformed rule: %s", rejected[-1])
        # Business code with zero usable rules is a failed extraction, not an empty result:
        # carrying on would synthesize and "verify" an application with no recovered behavior.
        if not rules and any(f.path.endswith(".py") for f in bundle.files):
            if rejected:
                raise ValueError("all %d business rules were malformed; first: %s" % (len(rejected), rejected[0]))
            raise ValueError("the response contained no business rules for Python source")

        # --- Database entities ---
        raw_entities = raw.get("database_entities") or []
        entities: list[DatabaseEntity] = []
        for item in raw_entities[:20]:
            if not isinstance(item, dict):
                continue
            try:
                entities.append(self._parse_entity(item))
            except Exception as exc:
                logger.debug("Skipping malformed entity: %s — %s", item.get("table_name"), exc)

        # --- State transitions ---
        raw_transitions = raw.get("state_transitions") or []
        transitions: list[StateTransition] = []
        for item in raw_transitions[:20]:
            if not isinstance(item, dict):
                continue
            try:
                transitions.append(StateTransition(
                    from_state=str(item.get("from_state", "unknown")),
                    to_state=str(item.get("to_state", "unknown")),
                    trigger=str(item.get("trigger", "")),
                    conditions=list(item.get("conditions") or []),
                    source_evidence=self._parse_evidence_list(
                        item.get("source_evidence") or []
                    ),
                ))
            except Exception as exc:
                logger.debug("Skipping malformed transition: %s", exc)

        # --- Invariants ---
        raw_invariants = raw.get("business_invariants") or []
        invariants = [str(x) for x in raw_invariants[:30] if x]

        confidence_str = str(raw.get("extraction_confidence", "MEDIUM")).upper()
        try:
            ConfidenceLevel(confidence_str)
        except ValueError:
            confidence_str = "MEDIUM"

        return {
            "business_rules": rules,
            "database_entities": entities,
            "state_transitions": transitions,
            "business_invariants": invariants,
            "extraction_confidence": confidence_str,
        }

    def _parse_rule(self, item: dict, bundle: SourceBundle) -> BusinessRule:
        cat_str = str(item.get("category", "BUSINESS_LOGIC")).upper()
        try:
            category = RuleCategory(cat_str)
        except ValueError:
            category = RuleCategory.BUSINESS_LOGIC

        conf_str = str(item.get("confidence", "MEDIUM")).upper()
        try:
            confidence = ConfidenceLevel(conf_str)
        except ValueError:
            confidence = ConfidenceLevel.MEDIUM

        evidence = self._parse_evidence_list(item.get("source_evidence") or [])

        # If the AI gave no evidence, attach a minimal reference to the first
        # Python source file so rule IDs are stable.
        if not evidence:
            for sf in bundle.files:
                if sf.language and sf.language.value in ("PYTHON2", "PYTHON3"):
                    evidence = [SourceEvidence(
                        file_path=sf.path,
                        line_start=1,
                        line_end=1,
                        snippet="",
                    )]
                    break

        return BusinessRule(
            rule_id="PLACEHOLDER",  # will be replaced by _assign_rule_ids
            name=str(item.get("name", "Unknown rule")),
            description=str(item.get("description", "")),
            category=category,
            inputs=list(item.get("inputs") or []),
            outputs=list(item.get("outputs") or []),
            preconditions=list(item.get("preconditions") or []),
            postconditions=list(item.get("postconditions") or []),
            invariants=list(item.get("invariants") or []),
            error_behavior=list(item.get("error_behavior") or []),
            source_evidence=evidence,
            confidence=confidence,
            verification_status=VerificationStatus.PENDING,
            unresolved_ambiguities=list(item.get("unresolved_ambiguities") or []),
            inference_basis=item.get("inference_basis", "code_behavior"),
        )

    def _parse_entity(self, item: dict) -> DatabaseEntity:
        from lazarus.models.autopsy import ColumnDefinition

        columns = []
        for col in item.get("columns") or []:
            if isinstance(col, dict):
                columns.append(ColumnDefinition(
                    name=str(col.get("name", "")),
                    type=str(col.get("type", "TEXT")),
                    nullable=bool(col.get("nullable", True)),
                    primary_key=bool(col.get("primary_key", False)),
                ))

        return DatabaseEntity(
            entity_id=str(item.get("entity_id", "placeholder")),
            table_name=str(item.get("table_name", "")),
            columns=columns,
            relationships=list(item.get("relationships") or []),
            invariants=list(item.get("invariants") or []),
            source_evidence=self._parse_evidence_list(
                item.get("source_evidence") or []
            ),
        )

    @staticmethod
    def _parse_evidence_list(raw: list) -> list[SourceEvidence]:
        evidence = []
        for ev in raw:
            if not isinstance(ev, dict):
                continue
            try:
                evidence.append(SourceEvidence(
                    file_path=str(ev.get("file_path", "")),
                    line_start=int(ev.get("line_start", 1)),
                    line_end=int(ev.get("line_end", 1)),
                    snippet=str(ev.get("snippet", "")),
                ))
            except Exception:
                pass
        return evidence

    # ------------------------------------------------------------------
    # Summarisation helpers
    # ------------------------------------------------------------------

    @staticmethod
    def _build_autopsy_summary(autopsy: AutopsyReport) -> dict:
        return {
            "tables": [
                {
                    "table": s.table_name,
                    "columns": [c.name for c in s.columns],
                }
                for s in autopsy.schema_items
            ],
            "vulnerabilities": [
                {
                    "category": v.category,
                    "file": v.file_path,
                    "line": v.line_start,
                    "description": v.description,
                }
                for v in autopsy.vulnerability_findings
            ],
            "detected_languages": [
                lv.language.value for lv in autopsy.detected_languages
            ],
            "unsupported_constructs": [
                {"file": u.file_path, "construct": u.construct, "line": u.line}
                for u in autopsy.unsupported_constructs[:10]
            ],
        }

