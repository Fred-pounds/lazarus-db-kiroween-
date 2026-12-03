"""Tests for Stage 3 — Specification Reconstruction (Milestone 4)."""
from __future__ import annotations

import asyncio
import json
from datetime import datetime, timezone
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
from lazarus.pipeline.specs import (
    AI_GENERATION_HEADER,
    _extract_rule_links,
    _make_header,
    SpecReconstructor,
)

NOW = datetime(2024, 6, 1, 12, 0, 0, tzinfo=timezone.utc)


# ---------------------------------------------------------------------------
# Helpers / factories
# ---------------------------------------------------------------------------


def _make_rule(rule_id: str, name: str = "Test rule") -> BusinessRule:
    return BusinessRule(
        rule_id=rule_id,
        name=name,
        description=f"Description of {name}",
        category=RuleCategory.BUSINESS_LOGIC,
        inputs=["input_a"],
        outputs=["output_b"],
        preconditions=["input_a > 0"],
        postconditions=["output_b >= 0"],
        invariants=[],
        error_behavior=["Raise ValueError if input_a < 0"],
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
        columns=[ColumnDefinition(name="id", type="INTEGER", nullable=False, primary_key=True)],
        relationships=[],
        invariants=[],
        source_evidence=[],
    )


def _make_dna(rule_ids: list[str] | None = None) -> SoftwareDNA:
    if rule_ids is None:
        rule_ids = ["BR-aabbccdd-0001", "BR-aabbccdd-0002", "BR-aabbccdd-0003"]
    return SoftwareDNA(
        job_id="test-job",
        completed_at=NOW,
        source_hash="abc123",
        business_rules=[_make_rule(rid) for rid in rule_ids],
        database_entities=[_make_entity("E-001", "products"), _make_entity("E-002", "orders")],
        state_transitions=[],
        business_invariants=["All prices must be positive"],
        extraction_model="test-model",
        extraction_confidence=ConfidenceLevel.HIGH,
    )


def _make_mock_provider(text_response: str = "") -> Any:
    provider = MagicMock()
    provider.complete_text = AsyncMock(return_value=text_response)
    return provider


# ---------------------------------------------------------------------------
# T-42: _extract_rule_links
# ---------------------------------------------------------------------------


class TestExtractRuleLinks:
    def test_extracts_single_rule_link(self):
        md = "### REQ-001\n<!-- rule: BR-aabbccdd-0001 -->\n"
        result = _extract_rule_links(md)
        assert result == {"BR-aabbccdd-0001": ["REQ-001"]}

    def test_extracts_multiple_requirements_for_same_rule(self):
        md = (
            "### REQ-001\n<!-- rule: BR-aabbccdd-0001 -->\n"
            "### REQ-002\n<!-- rule: BR-aabbccdd-0001 -->\n"
        )
        result = _extract_rule_links(md)
        assert "BR-aabbccdd-0001" in result
        assert "REQ-001" in result["BR-aabbccdd-0001"]
        assert "REQ-002" in result["BR-aabbccdd-0001"]

    def test_extracts_different_rules(self):
        md = (
            "### REQ-001\n<!-- rule: BR-aabbccdd-0001 -->\n"
            "### REQ-002\n<!-- rule: BR-aabbccdd-0002 -->\n"
        )
        result = _extract_rule_links(md)
        assert result["BR-aabbccdd-0001"] == ["REQ-001"]
        assert result["BR-aabbccdd-0002"] == ["REQ-002"]

    def test_returns_empty_dict_for_no_links(self):
        md = "# Requirements\n\nSome text without any annotations.\n"
        result = _extract_rule_links(md)
        assert result == {}

    def test_ignores_rule_comment_before_any_req_heading(self):
        md = "<!-- rule: BR-aabbccdd-0001 -->\n### REQ-001\nSome text\n"
        result = _extract_rule_links(md)
        # rule comment comes before any REQ heading, so current_req is None — not linked
        assert "BR-aabbccdd-0001" not in result

    def test_does_not_duplicate_req_ids(self):
        md = (
            "### REQ-001\n"
            "<!-- rule: BR-aabbccdd-0001 -->\n"
            "<!-- rule: BR-aabbccdd-0001 -->\n"  # duplicate
        )
        result = _extract_rule_links(md)
        assert result["BR-aabbccdd-0001"].count("REQ-001") == 1

    def test_handles_extra_whitespace_in_comment(self):
        md = "### REQ-005\n<!--  rule:  BR-aabbccdd-0003  -->\n"
        result = _extract_rule_links(md)
        assert "BR-aabbccdd-0003" in result
        assert "REQ-005" in result["BR-aabbccdd-0003"]


# ---------------------------------------------------------------------------
# T-42: _make_header
# ---------------------------------------------------------------------------


class TestMakeHeader:
    def test_contains_ai_generated_prefix(self):
        h = _make_header("2024-01-01T00:00:00+00:00")
        assert "AI-generated by Lazarus DB" in h

    def test_does_not_mention_kiro_as_author(self):
        h = _make_header("2024-01-01T00:00:00+00:00")
        # Must not claim authorship by Kiro
        assert "authored by Kiro" not in h.lower() or "NOT authored by Kiro" in h

    def test_does_not_mention_human_engineer_as_author(self):
        h = _make_header("2024-01-01T00:00:00+00:00")
        assert "human engineer" not in h or "NOT authored" in h

    def test_includes_timestamp(self):
        ts = "2024-06-15T10:30:00+00:00"
        h = _make_header(ts)
        assert ts in h

    def test_is_html_comment(self):
        h = _make_header("2024-01-01T00:00:00+00:00")
        assert h.startswith("<!--")
        assert h.endswith("-->")

    def test_format_matches_template(self):
        ts = "2024-01-01T00:00:00+00:00"
        expected = AI_GENERATION_HEADER.format(timestamp=ts)
        assert _make_header(ts) == expected


# ---------------------------------------------------------------------------
# T-42: SpecArtifacts round-trips through JSON
# ---------------------------------------------------------------------------


class TestSpecArtifactsRoundtrip:
    def test_round_trips_through_model_dump(self):
        tmap = TraceabilityMap(
            job_id="job-1",
            links={
                "BR-001": TraceabilityLink(
                    rule_id="BR-001",
                    requirement_ids=["REQ-001"],
                    implementation_paths=[],
                    verification_test_ids=[],
                )
            },
            generated_at=NOW,
        )
        original = SpecArtifacts(
            job_id="job-1",
            completed_at=NOW,
            requirements_md="<!-- AI-generated -->\n### REQ-001\n<!-- rule: BR-001 -->",
            design_md="# Design\n",
            tasks_md="# Tasks\n- [ ] Task 1: Setup (implements REQ-001)\n",
            traceability_map=tmap,
            generation_model="GeminiProvider",
        )
        restored = SpecArtifacts.model_validate(original.model_dump())
        assert restored == original

    def test_round_trips_through_json_string(self):
        tmap = TraceabilityMap(job_id="j", links={}, generated_at=NOW)
        original = SpecArtifacts(
            job_id="j",
            completed_at=NOW,
            requirements_md="# R",
            design_md="# D",
            tasks_md="# T",
            traceability_map=tmap,
            generation_model="GeminiProvider",
        )
        restored = SpecArtifacts.model_validate_json(original.model_dump_json())
        assert restored.job_id == original.job_id
        assert restored.generation_model == original.generation_model


# ---------------------------------------------------------------------------
# T-42: TraceabilityMap has all rule_ids as keys
# ---------------------------------------------------------------------------


class TestTraceabilityMapCoverage:
    def test_all_rule_ids_present_as_keys(self):
        """After reconstruct(), every BusinessRule must appear as a key in the map."""
        rule_ids = [
            "BR-aabbccdd-0001",
            "BR-aabbccdd-0002",
            "BR-aabbccdd-0003",
        ]
        dna = _make_dna(rule_ids)

        # Simulate the traceability building logic from SpecReconstructor
        md = (
            "### REQ-001\n<!-- rule: BR-aabbccdd-0001 -->\n"
            "### REQ-002\n<!-- rule: BR-aabbccdd-0002 -->\n"
            "### REQ-003\n<!-- rule: BR-aabbccdd-0003 -->\n"
        )
        rule_to_reqs = _extract_rule_links(md)
        links = {
            rule.rule_id: TraceabilityLink(
                rule_id=rule.rule_id,
                requirement_ids=rule_to_reqs.get(rule.rule_id, []),
                implementation_paths=[],
                verification_test_ids=[],
            )
            for rule in dna.business_rules
        }
        tmap = TraceabilityMap(job_id="test-job", links=links, generated_at=NOW)

        for rid in rule_ids:
            assert rid in tmap.links, f"Rule {rid} missing from traceability map"

    def test_links_have_correct_rule_id_field(self):
        rule_id = "BR-aabbccdd-0001"
        link = TraceabilityLink(
            rule_id=rule_id,
            requirement_ids=["REQ-001"],
            implementation_paths=[],
            verification_test_ids=[],
        )
        assert link.rule_id == rule_id

    def test_implementation_paths_initially_empty(self):
        link = TraceabilityLink(
            rule_id="BR-001",
            requirement_ids=[],
            implementation_paths=[],
            verification_test_ids=[],
        )
        assert link.implementation_paths == []

    def test_verification_test_ids_initially_empty(self):
        link = TraceabilityLink(
            rule_id="BR-001",
            requirement_ids=[],
            implementation_paths=[],
            verification_test_ids=[],
        )
        assert link.verification_test_ids == []


# ---------------------------------------------------------------------------
# T-42: SpecReconstructor.reconstruct() with mocked provider
# ---------------------------------------------------------------------------

MOCK_REQUIREMENTS_MD = """\
<!-- AI-generated by Lazarus DB v0.1.0 at 2024-06-01T00:00:00+00:00 - NOT authored by Kiro or a human engineer -->

# Requirements

### REQ-001
<!-- rule: BR-aabbccdd-0001 -->
<!-- inference_basis: code_behavior -->
When a client calls calculate_discount, the system shall return the correct discount percentage.

### REQ-002
<!-- rule: BR-aabbccdd-0002 -->
<!-- inference_basis: code_behavior -->
When a client submits an order, the system shall create an order record.

### REQ-003
<!-- rule: BR-aabbccdd-0003 -->
<!-- inference_basis: code_behavior -->
The system shall validate all inputs before processing.

### REQ-004
<!-- rule: BR-aabbccdd-0001 -->
<!-- inference_basis: code_behavior -->
When quantity is negative, the system shall raise an error.

### REQ-005
<!-- rule: BR-aabbccdd-0002 -->
<!-- inference_basis: code_behavior -->
The system shall persist all order details to the database.

### REQ-006
<!-- rule: BR-aabbccdd-0003 -->
<!-- inference_basis: code_behavior -->
The system shall return 404 when a resource is not found.

### REQ-007
<!-- rule: BR-aabbccdd-0001 -->
<!-- inference_basis: code_behavior -->
The system shall use integer division for discount calculations.

### REQ-008
<!-- rule: BR-aabbccdd-0002 -->
<!-- inference_basis: code_behavior -->
When stock is insufficient, the system shall reject the order.
"""

MOCK_DESIGN_MD = """\
<!-- AI-generated by Lazarus DB v0.1.0 at 2024-06-01T00:00:00+00:00 - NOT authored by Kiro or a human engineer -->

# Design

## Architecture Overview

FastAPI + PostgreSQL modernized application.

## Data Models

- Product
- Order

## API Endpoints

- POST /orders
- GET /orders/{id}
"""

MOCK_TASKS_MD = """\
<!-- AI-generated by Lazarus DB v0.1.0 at 2024-06-01T00:00:00+00:00 - NOT authored by Kiro or a human engineer -->

# Tasks

## Setup
- [ ] Task 1: Initialize FastAPI project (implements REQ-001)

## Data Models
- [ ] Task 2: Create SQLAlchemy models (implements REQ-002)

## Business Logic
- [ ] Task 3: Implement discount calculation (implements REQ-003)

## API Endpoints
- [ ] Task 4: Create order endpoint (implements REQ-004)

## Tests
- [ ] Task 5: Write pytest tests (implements REQ-005)
"""


class TestSpecReconstructorIntegration:
    def test_reconstruct_returns_spec_artifacts(self):
        provider = _make_mock_provider()
        provider.complete_text = AsyncMock(side_effect=[
            MOCK_REQUIREMENTS_MD,
            MOCK_DESIGN_MD,
            MOCK_TASKS_MD,
        ])
        dna = _make_dna()
        reconstructor = SpecReconstructor(provider)
        specs = asyncio.run(reconstructor.reconstruct(dna, "test-job"))

        assert isinstance(specs, SpecArtifacts)
        assert specs.job_id == "test-job"

    def test_reconstruct_sets_generation_model_from_provider_class(self):
        provider = _make_mock_provider()
        provider.complete_text = AsyncMock(side_effect=[
            MOCK_REQUIREMENTS_MD,
            MOCK_DESIGN_MD,
            MOCK_TASKS_MD,
        ])
        dna = _make_dna()
        reconstructor = SpecReconstructor(provider)
        specs = asyncio.run(reconstructor.reconstruct(dna, "test-job"))

        assert specs.generation_model == type(provider).__name__

    def test_reconstruct_all_rule_ids_in_traceability(self):
        provider = _make_mock_provider()
        provider.complete_text = AsyncMock(side_effect=[
            MOCK_REQUIREMENTS_MD,
            MOCK_DESIGN_MD,
            MOCK_TASKS_MD,
        ])
        dna = _make_dna(["BR-aabbccdd-0001", "BR-aabbccdd-0002", "BR-aabbccdd-0003"])
        reconstructor = SpecReconstructor(provider)
        specs = asyncio.run(reconstructor.reconstruct(dna, "test-job"))

        for rule in dna.business_rules:
            assert rule.rule_id in specs.traceability_map.links, (
                f"Rule {rule.rule_id} missing from traceability map"
            )

    def test_reconstruct_traces_requirements_to_rules(self):
        provider = _make_mock_provider()
        provider.complete_text = AsyncMock(side_effect=[
            MOCK_REQUIREMENTS_MD,
            MOCK_DESIGN_MD,
            MOCK_TASKS_MD,
        ])
        dna = _make_dna(["BR-aabbccdd-0001", "BR-aabbccdd-0002", "BR-aabbccdd-0003"])
        reconstructor = SpecReconstructor(provider)
        specs = asyncio.run(reconstructor.reconstruct(dna, "test-job"))

        link_0001 = specs.traceability_map.links.get("BR-aabbccdd-0001")
        assert link_0001 is not None
        assert "REQ-001" in link_0001.requirement_ids

    def test_reconstruct_implementation_paths_start_empty(self):
        provider = _make_mock_provider()
        provider.complete_text = AsyncMock(side_effect=[
            MOCK_REQUIREMENTS_MD,
            MOCK_DESIGN_MD,
            MOCK_TASKS_MD,
        ])
        dna = _make_dna()
        reconstructor = SpecReconstructor(provider)
        specs = asyncio.run(reconstructor.reconstruct(dna, "test-job"))

        for link in specs.traceability_map.links.values():
            assert link.implementation_paths == []

    def test_reconstruct_calls_progress_callback(self):
        provider = _make_mock_provider()
        provider.complete_text = AsyncMock(side_effect=[
            MOCK_REQUIREMENTS_MD,
            MOCK_DESIGN_MD,
            MOCK_TASKS_MD,
        ])
        dna = _make_dna()
        progress_messages = []

        async def capture_progress(msg: str) -> None:
            progress_messages.append(msg)

        reconstructor = SpecReconstructor(provider, progress_callback=capture_progress)
        asyncio.run(reconstructor.reconstruct(dna, "test-job"))

        assert len(progress_messages) >= 3
        assert any("requirements" in m.lower() for m in progress_messages)

    def test_requirements_md_contains_ai_header(self):
        provider = _make_mock_provider()
        provider.complete_text = AsyncMock(side_effect=[
            MOCK_REQUIREMENTS_MD,
            MOCK_DESIGN_MD,
            MOCK_TASKS_MD,
        ])
        dna = _make_dna()
        reconstructor = SpecReconstructor(provider)
        specs = asyncio.run(reconstructor.reconstruct(dna, "test-job"))

        assert "AI-generated by Lazarus DB" in specs.requirements_md

    def test_requirements_md_does_not_claim_kiro_authorship(self):
        provider = _make_mock_provider()
        provider.complete_text = AsyncMock(side_effect=[
            MOCK_REQUIREMENTS_MD,
            MOCK_DESIGN_MD,
            MOCK_TASKS_MD,
        ])
        dna = _make_dna()
        reconstructor = SpecReconstructor(provider)
        specs = asyncio.run(reconstructor.reconstruct(dna, "test-job"))

        # The header must say NOT authored by Kiro
        assert "NOT authored by Kiro" in specs.requirements_md
