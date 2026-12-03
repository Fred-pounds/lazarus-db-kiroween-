"""Inventory operations ported from legacy inventory.py.

Intentional change SEC-001: ids are bound parameters. A non-numeric id never
reaches SQL and returns None (legacy raised TypeError while building SQL).
"""
from sqlalchemy import text

from app.core.db import engine


def _legacy_int_id(value):
    """Mirror legacy "%d" coercion for numeric ids; None for anything else."""
    if isinstance(value, bool):
        return int(value)
    if isinstance(value, int):
        return value
    if isinstance(value, float):
        return int(value)
    return None


def get_product(product_id):
    pid = _legacy_int_id(product_id)
    if pid is None:
        return None
    with engine.connect() as conn:
        row = conn.execute(text("SELECT * FROM products WHERE id = :id"), {"id": pid}).mappings().first()
    return dict(row) if row else None


def get_all_products():
    with engine.connect() as conn:
        return [dict(r) for r in conn.execute(text("SELECT * FROM products ORDER BY id")).mappings()]


def update_stock(product_id, delta_qty):
    if not isinstance(delta_qty, int):
        raise TypeError("delta_qty must be an integer")
    with engine.begin() as conn:
        row = conn.execute(text("SELECT stock_qty FROM products WHERE id = :id FOR UPDATE"),
                           {"id": product_id}).first()
        if row is None:
            raise ValueError("Product %d not found" % product_id)
        new_qty = row[0] + delta_qty
        if new_qty < 0:
            raise ValueError("Insufficient stock: have %d, need %d more" % (row[0], -delta_qty))
        conn.execute(text("UPDATE products SET stock_qty = :q WHERE id = :id"), {"q": new_qty, "id": product_id})
    return new_qty


def add_product(name, unit_price, stock_qty, description=""):
    with engine.begin() as conn:
        return conn.execute(
            text("INSERT INTO products (name, description, unit_price, stock_qty) "
                 "VALUES (:n, :d, :p, :s) RETURNING id"),
            {"n": name, "d": description, "p": unit_price, "s": stock_qty}).scalar_one()
