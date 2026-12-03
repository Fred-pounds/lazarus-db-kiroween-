"""Seeded input generation: boundary analysis + Hypothesis-generated cases.

Strategies are written from the legacy function signatures and docstrings, not
from the modern implementation or LLM output. Generation is reproducible: the
same seed and budget always produce the same case list.
"""
from __future__ import annotations

from typing import Any

from hypothesis import HealthCheck, Phase, given, seed as hyp_seed, settings, strategies as st

from lazarus.engine.types import Case, Step

# Fixture facts (seed_data.sql): product ids 1-4 exist; 5 never exists.
PRODUCT_IDS = st.integers(min_value=1, max_value=5)
TIER_EDGES = [0, 1, 9, 10, 11, 24, 25, 26, 49, 50, 51, 99, 100, 101, 1000]
EDGE_PRICES = [0.01, 0.29, 0.57, 0.99, 1.0, 1.15, 1.99, 2.675, 9.99, 24.99, 149.99]

cents_price = st.integers(min_value=1, max_value=50_000).map(lambda c: c / 100.0)
raw_price = st.floats(min_value=0.01, max_value=5_000, allow_nan=False, allow_infinity=False)
price = st.one_of(cents_price, raw_price)
quantity = st.one_of(st.integers(min_value=-3, max_value=1_100), st.sampled_from(TIER_EDGES))


def _step(op: str, **args: Any) -> Step:
    return Step(op=op, args=args)


OPERATION_STRATEGIES: dict[str, st.SearchStrategy[list[Step]]] = {
    "get_discount_tier": st.integers(min_value=-5, max_value=1_000).map(
        lambda q: [_step("get_discount_tier", quantity=q)]),
    "calculate_discount": st.tuples(st.integers(min_value=0, max_value=2_000) | st.sampled_from(TIER_EDGES), price).map(
        lambda t: [_step("calculate_discount", quantity=t[0], unit_price=t[1])]),
    "round_currency": st.one_of(
        st.floats(min_value=-10_000, max_value=10_000, allow_nan=False, allow_infinity=False),
        st.integers(min_value=-100_000, max_value=100_000).map(lambda k: k / 1000.0),   # many exact ties
    ).map(lambda a: [_step("round_currency", amount=a)]),
    "create_order": st.tuples(PRODUCT_IDS, quantity, price).map(
        lambda t: [_step("create_order", product_id=t[0], quantity=t[1], unit_price=t[2])]),
    "update_stock": st.tuples(PRODUCT_IDS, st.one_of(
        st.integers(min_value=-1_200, max_value=300),
        st.floats(min_value=-5, max_value=5, allow_nan=False))).map(
        lambda t: [_step("update_stock", product_id=t[0], delta_qty=t[1])]),
    "get_product": st.one_of(PRODUCT_IDS, st.text(max_size=20)).map(
        lambda pid: [_step("get_product", product_id=pid)]),
}

sequence_step = st.one_of(
    st.tuples(PRODUCT_IDS, quantity, cents_price).map(
        lambda t: _step("create_order", product_id=t[0], quantity=t[1], unit_price=t[2])),
    st.integers(min_value=1, max_value=6).map(lambda o: _step("cancel_order", order_id=o)),
    st.tuples(PRODUCT_IDS, st.integers(min_value=-200, max_value=100)).map(
        lambda t: _step("update_stock", product_id=t[0], delta_qty=t[1])),
    st.integers(min_value=1, max_value=6).map(lambda o: _step("get_order", order_id=o)),
    st.tuples(st.text(min_size=1, max_size=12), cents_price, st.integers(min_value=0, max_value=50)).map(
        lambda t: _step("add_product", name=t[0], unit_price=t[1], stock_qty=t[2])),
    st.just(_step("list_orders")),
    st.just(_step("get_all_products")),
)
OPERATION_STRATEGIES["sequence"] = st.lists(sequence_step, min_size=2, max_size=8)


def collect(strategy: st.SearchStrategy[list[Step]], n: int, seed: int) -> list[list[Step]]:
    """Draw up to n examples reproducibly. Returns what Hypothesis actually produced."""
    out: list[list[Step]] = []

    @settings(max_examples=n, database=None, deadline=None, phases=[Phase.generate],
              suppress_health_check=list(HealthCheck))
    @hyp_seed(seed)
    @given(strategy)
    def _draw(steps: list[Step]) -> None:
        out.append(steps)

    _draw()
    return out


def generated_cases(per_operation: int, seed: int) -> list[Case]:
    cases: dict[str, Case] = {}
    for offset, (name, strategy) in enumerate(sorted(OPERATION_STRATEGIES.items())):
        category = "stateful" if name == "sequence" else "property"
        for steps in collect(strategy, per_operation, seed + offset):
            case = Case.generated(category, steps, description="hypothesis:%s seed=%d" % (name, seed + offset))
            cases.setdefault(case.case_id, case)
    return list(cases.values())


def boundary_cases() -> list[Case]:
    """Deterministic boundary-value analysis (LDB-066)."""
    steps: list[list[Step]] = []
    for q in TIER_EDGES:
        steps.append([_step("get_discount_tier", quantity=q)])
        for p in EDGE_PRICES:
            steps.append([_step("calculate_discount", quantity=q, unit_price=p)])
    for q in (-1, 0, 1, 10, 25, 50, 100, 1000, 1001):
        steps.append([_step("create_order", product_id=4, quantity=q, unit_price=1.99)])
    for d in (-1001, -1000, -999, 0, 1):
        steps.append([_step("update_stock", product_id=4, delta_qty=d)])
    for a in (0.005, 0.015, 0.125, 0.135, 1.005, 2.5, 2.675, -0.125, -2.675):
        steps.append([_step("round_currency", amount=a)])
    return [Case.generated("boundary", s, description="boundary") for s in steps]
