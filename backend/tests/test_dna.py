"""
Tests for SoftwareDNA models and the DNAExtractor against the inventory-orders fixture.

The MOCK_DNA_RESPONSE constant at the top of the file defines a pre-written
SoftwareDNA JSON that covers all 8 required inventory-orders business rules.
Multiple tests reuse this constant to verify the extractor and model behaviour.
"""
from __future__ import annotations

import asyncio
import hashlib
import json
import re
from datetime import datetime, timezone
from typing import Any
from unittest.mock import MagicMock

import pytest

from lazarus.models.autopsy import RuleCategory
from lazarus.models.common import ConfidenceLevel
from lazarus.models.dna import (
    BusinessRule,
    DatabaseEntity,
    SoftwareDNA,
    SourceEvidence,
    StateTransition,
    VerificationStatus,
)
from lazarus.models.source import DetectedLanguage, SourceBundle, SourceFile
from lazarus.pipeline.dna import DNAExtractor, _assign_rule_ids
from lazarus.pipeline.ingestion import SampleLoader

# ---------------------------------------------------------------------------
# Pre-written mock DNA response for the inventory-orders fixture
# ---------------------------------------------------------------------------

MOCK_DNA_RESPONSE: dict[str, Any] = {
    "business_rules": [
        {
            "rule_id": "placeholder",
            "name": "Python 2 Integer Division in Pricing",
            "description": (
                "The calculate_discount function uses the / operator on integer values "
                "(unit_price_cents * discount_pct) / 100 and total_cents / 100). "
                "In Python 2 this performs integer (floor) division, truncating any "
                "fractional cents. In Python 3 the same expression returns a float. "
                "This is a critical boundary condition that changes billing results."
            ),
            "category": "BOUNDARY_CONDITION",
            "inputs": ["unit_price_cents: int", "discount_pct: int", "quantity: int"],
            "outputs": ["discount_cents: int (truncated)", "total: int (truncated)"],
            "preconditions": ["unit_price > 0", "discount_pct >= 0"],
            "postconditions": ["total_amount is an integer (Python 2) or float (Python 3)"],
            "invariants": ["Integer arithmetic truncates fractional cents"],
            "error_behavior": [],
            "source_evidence": [
                {
                    "file_path": "pricing.py",
                    "line_start": 24,
                    "line_end": 28,
                    "snippet": "discount_cents = (unit_price_cents * discount_pct) / 100",
                }
            ],
            "confidence": "HIGH",
            "inference_basis": "code_behavior",
            "unresolved_ambiguities": [
                "Python 3 migration must decide whether to preserve truncation or switch to float"
            ],
        },
        {
            "rule_id": "placeholder",
            "name": "Tiered Discount Calculation",
            "description": (
                "get_discount_tier returns an integer discount percentage based on quantity: "
                "0% for <10, 5% for 10–24, 10% for 25–49, 15% for 50–99, 20% for 100+."
            ),
            "category": "BUSINESS_LOGIC",
            "inputs": ["quantity: int"],
            "outputs": ["discount_pct: int"],
            "preconditions": ["quantity >= 0"],
            "postconditions": ["0 <= discount_pct <= 20"],
            "invariants": ["Discount increases monotonically with quantity tiers"],
            "error_behavior": ["Raises ValueError if quantity < 0"],
            "source_evidence": [
                {
                    "file_path": "pricing.py",
                    "line_start": 1,
                    "line_end": 16,
                    "snippet": "def get_discount_tier(quantity):",
                }
            ],
            "confidence": "HIGH",
            "inference_basis": "code_behavior",
            "unresolved_ambiguities": [],
        },
        {
            "rule_id": "placeholder",
            "name": "Order Creation Transaction",
            "description": (
                "create_order uses an explicit BEGIN/COMMIT/ROLLBACK transaction to atomically "
                "check stock, deduct stock, and insert the order record. On any exception the "
                "transaction is rolled back and the exception is re-raised."
            ),
            "category": "STATE_TRANSITION",
            "inputs": ["product_id: int", "quantity: int", "unit_price: float"],
            "outputs": ["order_id: int"],
            "preconditions": [
                "quantity > 0",
                "unit_price > 0",
                "product exists",
                "stock >= quantity",
            ],
            "postconditions": [
                "order record inserted with status='completed'",
                "stock_qty reduced by quantity",
            ],
            "invariants": ["Stock deduction and order insertion are atomic"],
            "error_behavior": [
                "ROLLBACK on ValueError or any exception",
                "Re-raises the original exception after rollback",
            ],
            "source_evidence": [
                {
                    "file_path": "orders.py",
                    "line_start": 15,
                    "line_end": 50,
                    "snippet": "conn.execute('BEGIN')",
                }
            ],
            "confidence": "HIGH",
            "inference_basis": "code_behavior",
            "unresolved_ambiguities": [],
        },
        {
            "rule_id": "placeholder",
            "name": "Quantity Validation",
            "description": (
                "create_order validates that quantity > 0 before proceeding. "
                "A non-positive quantity immediately raises ValueError."
            ),
            "category": "DATA_VALIDATION",
            "inputs": ["quantity: int"],
            "outputs": [],
            "preconditions": [],
            "postconditions": [],
            "invariants": [],
            "error_behavior": [
                "Raises ValueError('Quantity must be positive, got %d') if quantity <= 0"
            ],
            "source_evidence": [
                {
                    "file_path": "orders.py",
                    "line_start": 11,
                    "line_end": 12,
                    "snippet": "if quantity <= 0: raise ValueError",
                }
            ],
            "confidence": "HIGH",
            "inference_basis": "code_behavior",
            "unresolved_ambiguities": [],
        },
        {
            "rule_id": "placeholder",
            "name": "Insufficient Stock Rejection",
            "description": (
                "create_order checks available stock before deduction. "
                "If the requested quantity exceeds stock_qty, the order is rejected "
                "with a ValueError before any database modification."
            ),
            "category": "ERROR_HANDLING",
            "inputs": ["product_id: int", "quantity: int", "stock_qty: int"],
            "outputs": [],
            "preconditions": ["product exists"],
            "postconditions": ["no database changes on error"],
            "invariants": ["Stock is never reduced below zero by create_order"],
            "error_behavior": [
                "Raises ValueError('Insufficient stock for product %d: have %d, need %d')"
            ],
            "source_evidence": [
                {
                    "file_path": "orders.py",
                    "line_start": 28,
                    "line_end": 33,
                    "snippet": "if row[0] < quantity: raise ValueError",
                }
            ],
            "confidence": "HIGH",
            "inference_basis": "code_behavior",
            "unresolved_ambiguities": [],
        },
        {
            "rule_id": "placeholder",
            "name": "Stock Management via update_stock",
            "description": (
                "update_stock adds delta_qty (positive or negative) to a product's stock_qty. "
                "It validates that delta_qty is an int and that the result would not be negative."
            ),
            "category": "BUSINESS_LOGIC",
            "inputs": ["product_id: int", "delta_qty: int"],
            "outputs": ["new_qty: int"],
            "preconditions": ["product exists", "isinstance(delta_qty, int)"],
            "postconditions": ["new stock_qty = old stock_qty + delta_qty"],
            "invariants": ["stock_qty >= 0 after operation"],
            "error_behavior": [
                "Raises TypeError if delta_qty is not int",
                "Raises ValueError if resulting stock would be negative",
            ],
            "source_evidence": [
                {
                    "file_path": "inventory.py",
                    "line_start": 10,
                    "line_end": 24,
                    "snippet": "def update_stock(product_id, delta_qty):",
                }
            ],
            "confidence": "HIGH",
            "inference_basis": "code_behavior",
            "unresolved_ambiguities": [],
        },
        {
            "rule_id": "placeholder",
            "name": "Order Cancellation with Stock Restoration",
            "description": (
                "cancel_order sets an order status to 'cancelled' and atomically restores "
                "the quantity back to the product's stock_qty. Already-cancelled orders "
                "are rejected. The operation is wrapped in BEGIN/COMMIT/ROLLBACK."
            ),
            "category": "BUSINESS_LOGIC",
            "inputs": ["order_id: int"],
            "outputs": ["True on success"],
            "preconditions": ["order exists", "order.status != 'cancelled'"],
            "postconditions": [
                "order.status = 'cancelled'",
                "product.stock_qty += cancelled_quantity",
            ],
            "invariants": ["Stock restoration and status update are atomic"],
            "error_behavior": [
                "Raises ValueError if order not found",
                "Raises ValueError if order already cancelled",
                "ROLLBACK on any exception",
            ],
            "source_evidence": [
                {
                    "file_path": "orders.py",
                    "line_start": 54,
                    "line_end": 83,
                    "snippet": "def cancel_order(order_id):",
                }
            ],
            "confidence": "HIGH",
            "inference_basis": "code_behavior",
            "unresolved_ambiguities": [],
        },
        {
            "rule_id": "placeholder",
            "name": "Currency Rounding Boundary",
            "description": (
                "round_currency rounds to 2 decimal places using Python 2 round() which "
                "applies round-half-away-from-zero. Python 3 uses banker's rounding "
                "(round-half-to-even), so values like 2.5 round to 2 in Python 3 but 3 "
                "in Python 2. This is a boundary condition for financial totals."
            ),
            "category": "BOUNDARY_CONDITION",
            "inputs": ["amount: float"],
            "outputs": ["rounded_amount: float"],
            "preconditions": [],
            "postconditions": ["result has at most 2 decimal places"],
            "invariants": [],
            "error_behavior": [],
            "source_evidence": [
                {
                    "file_path": "pricing.py",
                    "line_start": 33,
                    "line_end": 38,
                    "snippet": "def round_currency(amount): return round(amount, 2)",
                }
            ],
            "confidence": "HIGH",
            "inference_basis": "code_behavior",
            "unresolved_ambiguities": [
                "Python 3 round() uses banker's rounding — verify desired rounding behaviour"
            ],
        },
    ],
    "database_entities": [
        {
            "entity_id": "placeholder",
            "table_name": "products",
            "columns": [
                {"name": "id", "type": "INTEGER", "nullable": False, "primary_key": True},
                {"name": "name", "type": "TEXT", "nullable": False, "primary_key": False},
                {"name": "description", "type": "TEXT", "nullable": True, "primary_key": False},
                {"name": "unit_price", "type": "REAL", "nullable": False, "primary_key": False},
                {"name": "stock_qty", "type": "INTEGER", "nullable": False, "primary_key": False},
            ],
            "relationships": [],
            "invariants": ["stock_qty >= 0"],
            "source_evidence": [
                {"file_path": "schema.sql", "line_start": 1, "line_end": 8, "snippet": "CREATE TABLE products"}
            ],
        },
        {
            "entity_id": "placeholder",
            "table_name": "orders",
            "columns": [
                {"name": "id", "type": "INTEGER", "nullable": False, "primary_key": True},
                {"name": "product_id", "type": "INTEGER", "nullable": False, "primary_key": False},
                {"name": "quantity", "type": "INTEGER", "nullable": False, "primary_key": False},
                {"name": "unit_price", "type": "REAL", "nullable": False, "primary_key": False},
                {"name": "discount_pct", "type": "INTEGER", "nullable": True, "primary_key": False},
                {"name": "total_amount", "type": "REAL", "nullable": False, "primary_key": False},
                {"name": "status", "type": "TEXT", "nullable": False, "primary_key": False},
            ],
            "relationships": [{"type": "FOREIGN_KEY", "references": "products.id", "column": "product_id"}],
            "invariants": ["status IN ('completed', 'cancelled')"],
            "source_evidence": [
                {"file_path": "schema.sql", "line_start": 10, "line_end": 20, "snippet": "CREATE TABLE orders"}
            ],
        },
    ],
    "state_transitions": [
        {
            "from_state": "stock_sufficient",
            "to_state": "order_completed",
            "trigger": "create_order",
            "conditions": ["quantity > 0", "unit_price > 0", "stock >= quantity"],
            "source_evidence": [
                {"file_path": "orders.py", "line_start": 15, "line_end": 50, "snippet": "BEGIN/COMMIT"}
            ],
        },
        {
            "from_state": "order_completed",
            "to_state": "order_cancelled",
            "trigger": "cancel_order",
            "conditions": ["order.status != 'cancelled'"],
            "source_evidence": [
                {"file_path": "orders.py", "line_start": 54, "line_end": 83, "snippet": "cancel_order"}
            ],
        },
    ],
    "business_invariants": [
        "Stock quantity must never be negative",
        "An already-cancelled order cannot be cancelled again",
        "Order total is calculated using Python 2 integer division semantics",
    ],
    "extraction_confidence": "HIGH",
}

# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

RULE_ID_PATTERN = re.compile(r"^BR-[0-9a-f]{8}-\d{4}$")


def _make_mock_provider() -> object:
    """Return an AIProvider mock that always returns MOCK_DNA_RESPONSE."""
    provider = MagicMock()
    provider.model_name = "mock-model"

    async def _complete_json(prompt, *, max_retries=3, timeout_s=120.0):
        return MOCK_DNA_RESPONSE

    provider.complete_json = _complete_json
    return provider


@pytest.fixture(scope="module")
def inventory_bundle() -> SourceBundle:
    loader = SampleLoader()
    return loader.load("inventory-orders", "test-dna-job")


@pytest.fixture(scope="module")
def inventory_autopsy(inventory_bundle: SourceBundle):
    from lazarus.pipeline.autopsy import AutopsyAnalyzer
    return AutopsyAnalyzer().analyze(inventory_bundle)


@pytest.fixture(scope="module")
def inventory_dna(inventory_bundle: SourceBundle, inventory_autopsy) -> SoftwareDNA:
    provider = _make_mock_provider()
    extractor = DNAExtractor(provider)
    return asyncio.new_event_loop().run_until_complete(
        extractor.extract(inventory_bundle, inventory_autopsy, "test-dna-job")
    )


# ---------------------------------------------------------------------------
# Tests: inventory-orders DNA with mock provider
# ---------------------------------------------------------------------------

class TestInventoryOrdersDNA:
    def test_returns_software_dna_model(self, inventory_dna):
        assert isinstance(inventory_dna, SoftwareDNA)

    def test_at_least_eight_business_rules(self, inventory_dna):
        assert len(inventory_dna.business_rules) >= 8, (
            f"Expected >= 8 rules, got {len(inventory_dna.business_rules)}: "
            f"{[r.name for r in inventory_dna.business_rules]}"
        )

    def test_has_integer_division_boundary_condition(self, inventory_dna):
        boundary_rules = [
            r for r in inventory_dna.business_rules
            if r.category == RuleCategory.BOUNDARY_CONDITION
        ]
        assert boundary_rules, "Expected at least one BOUNDARY_CONDITION rule"

        # At least one must relate to integer division
        int_div_rules = [
            r for r in boundary_rules
            if "integer" in r.name.lower() or "division" in r.description.lower()
            or "integer" in r.description.lower()
        ]
        assert int_div_rules, (
            f"No integer division BOUNDARY_CONDITION found. "
            f"Boundary rules: {[r.name for r in boundary_rules]}"
        )

    def test_has_tiered_discount_business_logic(self, inventory_dna):
        discount_rules = [
            r for r in inventory_dna.business_rules
            if r.category == RuleCategory.BUSINESS_LOGIC
            and "discount" in r.name.lower()
        ]
        assert discount_rules, "Expected a BUSINESS_LOGIC rule about tiered discount"

    def test_has_state_transition_for_order_creation(self, inventory_dna):
        state_rules = [
            r for r in inventory_dna.business_rules
            if r.category == RuleCategory.STATE_TRANSITION
        ]
        assert state_rules, "Expected a STATE_TRANSITION rule for order creation"

    def test_has_data_validation_for_quantity(self, inventory_dna):
        validation_rules = [
            r for r in inventory_dna.business_rules
            if r.category == RuleCategory.DATA_VALIDATION
        ]
        assert validation_rules, "Expected a DATA_VALIDATION rule for quantity"

    def test_has_error_handling_for_insufficient_stock(self, inventory_dna):
        error_rules = [
            r for r in inventory_dna.business_rules
            if r.category == RuleCategory.ERROR_HANDLING
        ]
        assert error_rules, "Expected an ERROR_HANDLING rule for insufficient stock"

    def test_has_stock_management_business_logic(self, inventory_dna):
        stock_rules = [
            r for r in inventory_dna.business_rules
            if r.category == RuleCategory.BUSINESS_LOGIC
            and "stock" in r.name.lower()
        ]
        assert stock_rules, "Expected a BUSINESS_LOGIC rule about stock management"

    def test_has_order_cancellation_rule(self, inventory_dna):
        cancel_rules = [
            r for r in inventory_dna.business_rules
            if "cancel" in r.name.lower()
        ]
        assert cancel_rules, "Expected a rule about order cancellation"

    def test_has_currency_rounding_boundary(self, inventory_dna):
        rounding_rules = [
            r for r in inventory_dna.business_rules
            if r.category == RuleCategory.BOUNDARY_CONDITION
            and ("round" in r.name.lower() or "currency" in r.name.lower())
        ]
        assert rounding_rules, "Expected a BOUNDARY_CONDITION rule about currency rounding"

    def test_all_rule_ids_are_unique(self, inventory_dna):
        ids = [r.rule_id for r in inventory_dna.business_rules]
        assert len(ids) == len(set(ids)), f"Duplicate rule IDs: {ids}"

    def test_all_rule_ids_match_pattern(self, inventory_dna):
        for rule in inventory_dna.business_rules:
            assert RULE_ID_PATTERN.match(rule.rule_id), (
                f"Rule '{rule.name}' has invalid ID: {rule.rule_id}"
            )

    def test_no_placeholder_rule_ids(self, inventory_dna):
        for rule in inventory_dna.business_rules:
            assert rule.rule_id != "PLACEHOLDER", (
                f"Rule '{rule.name}' still has PLACEHOLDER id"
            )

    def test_database_entities_present(self, inventory_dna):
        assert len(inventory_dna.database_entities) >= 2, (
            f"Expected >= 2 database entities, got {len(inventory_dna.database_entities)}: "
            f"{[e.table_name for e in inventory_dna.database_entities]}"
        )

    def test_products_entity_present(self, inventory_dna):
        tables = {e.table_name.lower() for e in inventory_dna.database_entities}
        assert "products" in tables, f"products entity not found. Got: {tables}"

    def test_orders_entity_present(self, inventory_dna):
        tables = {e.table_name.lower() for e in inventory_dna.database_entities}
        assert "orders" in tables, f"orders entity not found. Got: {tables}"

    def test_products_entity_has_columns(self, inventory_dna):
        products = next(
            (e for e in inventory_dna.database_entities if e.table_name.lower() == "products"),
            None,
        )
        assert products is not None
        col_names = {c.name.lower() for c in products.columns}
        for expected in ("id", "unit_price", "stock_qty"):
            assert expected in col_names, f"Column '{expected}' not in products: {col_names}"

    def test_state_transitions_present(self, inventory_dna):
        assert len(inventory_dna.state_transitions) >= 1

    def test_business_invariants_present(self, inventory_dna):
        assert len(inventory_dna.business_invariants) >= 1

    def test_source_hash_matches_bundle(self, inventory_dna, inventory_bundle):
        assert inventory_dna.source_hash == inventory_bundle.root_hash

    def test_job_id_matches(self, inventory_dna):
        assert inventory_dna.job_id == "test-dna-job"


# ---------------------------------------------------------------------------
# Tests: JSON round-trip serialisation
# ---------------------------------------------------------------------------

class TestSoftwareDNASerialisation:
    def test_round_trip_json(self, inventory_dna):
        json_str = inventory_dna.model_dump_json()
        assert isinstance(json_str, str)
        assert len(json_str) > 100

        reloaded = SoftwareDNA.model_validate_json(json_str)
        assert reloaded.job_id == inventory_dna.job_id
        assert len(reloaded.business_rules) == len(inventory_dna.business_rules)

    def test_round_trip_preserves_rule_ids(self, inventory_dna):
        json_str = inventory_dna.model_dump_json()
        reloaded = SoftwareDNA.model_validate_json(json_str)
        original_ids = {r.rule_id for r in inventory_dna.business_rules}
        reloaded_ids = {r.rule_id for r in reloaded.business_rules}
        assert original_ids == reloaded_ids

    def test_round_trip_preserves_categories(self, inventory_dna):
        json_str = inventory_dna.model_dump_json()
        reloaded = SoftwareDNA.model_validate_json(json_str)
        original_cats = sorted(r.category.value for r in inventory_dna.business_rules)
        reloaded_cats = sorted(r.category.value for r in reloaded.business_rules)
        assert original_cats == reloaded_cats

    def test_round_trip_preserves_entities(self, inventory_dna):
        json_str = inventory_dna.model_dump_json()
        reloaded = SoftwareDNA.model_validate_json(json_str)
        original_tables = {e.table_name for e in inventory_dna.database_entities}
        reloaded_tables = {e.table_name for e in reloaded.database_entities}
        assert original_tables == reloaded_tables

    def test_model_dump_contains_required_keys(self, inventory_dna):
        d = inventory_dna.model_dump()
        for key in (
            "job_id", "completed_at", "source_hash", "business_rules",
            "database_entities", "state_transitions", "business_invariants",
            "extraction_model", "extraction_confidence"
        ):
            assert key in d, f"Missing key: {key}"

    def test_mock_response_validates_directly(self):
        """MOCK_DNA_RESPONSE (minus the top-level SoftwareDNA wrapper fields) can be
        parsed as rule/entity/transition objects without error."""
        for rule_data in MOCK_DNA_RESPONSE["business_rules"]:
            # Minimal construction — just check parsing doesn't throw
            cat = RuleCategory(rule_data["category"])
            conf = ConfidenceLevel(rule_data["confidence"])
            assert cat is not None
            assert conf is not None

    def test_all_mock_rules_have_source_evidence(self):
        for rule_data in MOCK_DNA_RESPONSE["business_rules"]:
            assert rule_data.get("source_evidence"), (
                f"Rule '{rule_data['name']}' has no source_evidence"
            )


# ---------------------------------------------------------------------------
# Tests: standalone SoftwareDNA model validation
# ---------------------------------------------------------------------------

class TestSoftwareDNAModel:
    def test_construction_from_valid_data(self):
        dna = SoftwareDNA(
            job_id="job-1",
            completed_at=datetime.now(timezone.utc),
            source_hash="abc123",
            business_rules=[],
            database_entities=[],
            state_transitions=[],
            business_invariants=["Invariant A"],
            extraction_model="test-model",
            extraction_confidence=ConfidenceLevel.HIGH,
        )
        assert dna.job_id == "job-1"
        assert dna.extraction_confidence == ConfidenceLevel.HIGH

    def test_rule_verification_status_defaults_to_pending(self):
        rule = BusinessRule(
            rule_id="BR-abc12345-0001",
            name="Test",
            description="desc",
            category=RuleCategory.BUSINESS_LOGIC,
            inputs=[], outputs=[], preconditions=[], postconditions=[],
            invariants=[], error_behavior=[],
            source_evidence=[],
            confidence=ConfidenceLevel.MEDIUM,
            unresolved_ambiguities=[],
            inference_basis="code_behavior",
        )
        assert rule.verification_status == VerificationStatus.PENDING

    def test_database_entity_model(self):
        from lazarus.models.autopsy import ColumnDefinition
        entity = DatabaseEntity(
            entity_id="ENT-abc12345",
            table_name="products",
            columns=[
                ColumnDefinition(name="id", type="INTEGER", nullable=False, primary_key=True)
            ],
            relationships=[],
            invariants=[],
            source_evidence=[],
        )
        assert entity.table_name == "products"
        assert len(entity.columns) == 1

    def test_state_transition_model(self):
        t = StateTransition(
            from_state="pending",
            to_state="completed",
            trigger="create_order",
            conditions=["stock >= quantity"],
            source_evidence=[],
        )
        assert t.trigger == "create_order"


class TestEmptyExtractionIsAFailure:
    """Regression: a real gemini-3.5-flash-lite run (2026-12-03) returned entities and transitions but
    no usable rules; the job carried on with 0 business rules. That must fail, not pass as empty DNA."""

    def _extract(self, response, bundle, autopsy):
        from lazarus.pipeline.dna import DNAExtractionError
        provider = MagicMock()
        provider.model_name = "mock-model"
        calls = []

        async def _complete_json(prompt, *, max_retries=3, timeout_s=120.0):
            calls.append(prompt)
            return response

        provider.complete_json = _complete_json
        with pytest.raises(DNAExtractionError) as info:
            asyncio.new_event_loop().run_until_complete(
                DNAExtractor(provider).extract(bundle, autopsy, "test-dna-empty"))
        return str(info.value), len(calls)

    def test_no_rules_fails_after_bounded_retries(self, inventory_bundle, inventory_autopsy):
        response = {k: v for k, v in MOCK_DNA_RESPONSE.items() if k != "business_rules"}
        message, calls = self._extract(response, inventory_bundle, inventory_autopsy)
        assert "no business rules" in message
        assert calls == DNAExtractor.MAX_RETRIES

    def test_all_malformed_rules_fail_with_the_reason(self, inventory_bundle, inventory_autopsy):
        response = dict(MOCK_DNA_RESPONSE, business_rules=["not an object", 7])
        message, _ = self._extract(response, inventory_bundle, inventory_autopsy)
        assert "all 2 business rules were malformed" in message
