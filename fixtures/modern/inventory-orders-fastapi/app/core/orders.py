"""Order operations ported from legacy orders.py (one transaction per call).

Intentional change SEC-001: get_order binds the id as a parameter.
"""
from sqlalchemy import text

from app.core import pricing
from app.core.db import engine
from app.core.inventory import _legacy_int_id


def create_order(product_id, quantity, unit_price):
    if quantity <= 0:
        raise ValueError("Quantity must be positive, got %d" % quantity)
    if unit_price <= 0:
        raise ValueError("Unit price must be positive, got %s" % unit_price)
    discount_pct, total_amount = pricing.calculate_discount(quantity, unit_price)
    with engine.begin() as conn:   # rolls back on any exception
        row = conn.execute(text("SELECT stock_qty FROM products WHERE id = :id FOR UPDATE"),
                           {"id": product_id}).first()
        if row is None:
            raise ValueError("Product %d not found" % product_id)
        if row[0] < quantity:
            raise ValueError("Insufficient stock for product %d: have %d, need %d"
                             % (product_id, row[0], quantity))
        conn.execute(text("UPDATE products SET stock_qty = :q WHERE id = :id"),
                     {"q": row[0] - quantity, "id": product_id})
        return conn.execute(
            text("INSERT INTO orders (product_id, quantity, unit_price, discount_pct, total_amount, status) "
                 "VALUES (:p, :q, :u, :d, :t, 'completed') RETURNING id"),
            {"p": product_id, "q": quantity, "u": unit_price, "d": discount_pct, "t": total_amount}).scalar_one()


def cancel_order(order_id):
    with engine.begin() as conn:
        row = conn.execute(text("SELECT product_id, quantity, status FROM orders WHERE id = :id FOR UPDATE"),
                           {"id": order_id}).first()
        if row is None:
            raise ValueError("Order %d not found" % order_id)
        if row[2] == "cancelled":
            raise ValueError("Order %d is already cancelled" % order_id)
        conn.execute(text("UPDATE products SET stock_qty = stock_qty + :q WHERE id = :id"),
                     {"q": row[1], "id": row[0]})
        conn.execute(text("UPDATE orders SET status = 'cancelled' WHERE id = :id"), {"id": order_id})
    return True


def get_order(order_id):
    oid = _legacy_int_id(order_id)
    if oid is None:
        return None
    with engine.connect() as conn:
        row = conn.execute(text("SELECT * FROM orders WHERE id = :id"), {"id": oid}).mappings().first()
    return dict(row) if row else None


def list_orders():
    with engine.connect() as conn:
        return [dict(r) for r in conn.execute(text("SELECT * FROM orders ORDER BY id DESC")).mappings()]
