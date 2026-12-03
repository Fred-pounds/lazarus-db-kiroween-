import sqlite3
import db as db_module
import pricing

def create_order(product_id, quantity, unit_price):
    """
    Create an order with stock deduction. Uses a transaction.
    Raises ValueError if insufficient stock.
    Returns order_id on success.
    """
    if quantity <= 0:
        raise ValueError("Quantity must be positive, got %d" % quantity)
    if unit_price <= 0:
        raise ValueError("Unit price must be positive, got %s" % unit_price)

    discount_pct, total_amount = pricing.calculate_discount(quantity, unit_price)

    conn = db_module.get_connection()
    conn.isolation_level = None  # manual transaction control
    try:
        conn.execute("BEGIN")

        # Check and deduct stock atomically
        cursor = conn.execute(
            "SELECT stock_qty FROM products WHERE id = ?", (product_id,)
        )
        row = cursor.fetchone()
        if row is None:
            raise ValueError("Product %d not found" % product_id)

        if row[0] < quantity:
            raise ValueError(
                "Insufficient stock for product %d: have %d, need %d"
                % (product_id, row[0], quantity)
            )

        new_stock = row[0] - quantity
        conn.execute(
            "UPDATE products SET stock_qty = ? WHERE id = ?",
            (new_stock, product_id)
        )

        cursor = conn.execute(
            "INSERT INTO orders (product_id, quantity, unit_price, discount_pct, total_amount, status) "
            "VALUES (?, ?, ?, ?, ?, 'completed')",
            (product_id, quantity, unit_price, discount_pct, total_amount)
        )
        order_id = cursor.lastrowid

        conn.execute("COMMIT")
        return order_id

    except Exception as e:
        conn.execute("ROLLBACK")
        raise

    finally:
        conn.close()

def cancel_order(order_id):
    """
    Cancel an order and restore stock. Uses a transaction with rollback on failure.
    """
    conn = db_module.get_connection()
    conn.isolation_level = None
    try:
        conn.execute("BEGIN")

        cursor = conn.execute(
            "SELECT product_id, quantity, status FROM orders WHERE id = ?",
            (order_id,)
        )
        row = cursor.fetchone()
        if row is None:
            raise ValueError("Order %d not found" % order_id)

        if row[2] == 'cancelled':
            raise ValueError("Order %d is already cancelled" % order_id)

        # Restore stock
        conn.execute(
            "UPDATE products SET stock_qty = stock_qty + ? WHERE id = ?",
            (row[1], row[0])
        )
        conn.execute(
            "UPDATE orders SET status = 'cancelled' WHERE id = ?",
            (order_id,)
        )

        conn.execute("COMMIT")
        return True

    except Exception as e:
        conn.execute("ROLLBACK")
        raise
    finally:
        conn.close()

def get_order(order_id):
    """Get order by ID."""
    conn = db_module.get_connection()
    try:
        # Intentional vulnerability: string interpolation
        cursor = conn.execute("SELECT * FROM orders WHERE id = %d" % order_id)
        row = cursor.fetchone()
        return dict(row) if row else None
    finally:
        conn.close()

def list_orders():
    conn = db_module.get_connection()
    try:
        cursor = conn.execute("SELECT * FROM orders ORDER BY id DESC")
        return [dict(r) for r in cursor.fetchall()]
    finally:
        conn.close()
