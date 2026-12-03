"""Python 3 reference port of legacy inventory.py.

Intentional change SEC-001: get_product uses a bound parameter instead of
string interpolation.
"""
import db as db_module


def get_product(product_id):
    conn = db_module.get_connection()
    try:
        row = conn.execute("SELECT * FROM products WHERE id = ?", (product_id,)).fetchone()
        return dict(row) if row else None
    finally:
        conn.close()


def get_all_products():
    conn = db_module.get_connection()
    try:
        return [dict(r) for r in conn.execute("SELECT * FROM products ORDER BY id")]
    finally:
        conn.close()


def update_stock(product_id, delta_qty):
    if not isinstance(delta_qty, int):
        raise TypeError("delta_qty must be an integer")
    conn = db_module.get_connection()
    try:
        row = conn.execute(
            "SELECT stock_qty FROM products WHERE id = ?", (product_id,)
        ).fetchone()
        if row is None:
            raise ValueError("Product %d not found" % product_id)
        new_qty = row[0] + delta_qty
        if new_qty < 0:
            raise ValueError("Insufficient stock: have %d, need %d more" % (row[0], -delta_qty))
        conn.execute("UPDATE products SET stock_qty = ? WHERE id = ?", (new_qty, product_id))
        conn.commit()
        return new_qty
    finally:
        conn.close()


def add_product(name, unit_price, stock_qty, description=""):
    conn = db_module.get_connection()
    try:
        cursor = conn.execute(
            "INSERT INTO products (name, description, unit_price, stock_qty) VALUES (?, ?, ?, ?)",
            (name, description, unit_price, stock_qty),
        )
        conn.commit()
        return cursor.lastrowid
    finally:
        conn.close()
