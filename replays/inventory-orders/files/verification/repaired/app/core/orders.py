from sqlalchemy import text
from app.core.db import engine
from app.core import pricing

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

    with engine.begin() as conn:
        # Check and deduct stock atomically
        result = conn.execute(
            text("SELECT stock_qty FROM products WHERE id = :id"),
            {"id": product_id}
        )
        row = result.fetchone()
        if row is None:
            raise ValueError("Product %d not found" % product_id)

        if row[0] < quantity:
            raise ValueError(
                "Insufficient stock for product %d: have %d, need %d"
                % (product_id, row[0], quantity)
            )

        new_stock = row[0] - quantity
        conn.execute(
            text("UPDATE products SET stock_qty = :stock_qty WHERE id = :id"),
            {"stock_qty": new_stock, "id": product_id}
        )

        result = conn.execute(
            text(
                "INSERT INTO orders (product_id, quantity, unit_price, discount_pct, total_amount, status) "
                "VALUES (:product_id, :quantity, :unit_price, :discount_pct, :total_amount, 'completed') "
                "RETURNING id"
            ),
            {
                "product_id": product_id,
                "quantity": quantity,
                "unit_price": unit_price,
                "discount_pct": discount_pct,
                "total_amount": total_amount,
            }
        )
        order_id = result.fetchone()[0]
        return order_id

def cancel_order(order_id):
    """
    Cancel an order and restore stock. Uses a transaction with rollback on failure.
    """
    with engine.begin() as conn:
        result = conn.execute(
            text("SELECT product_id, quantity, status FROM orders WHERE id = :id"),
            {"id": order_id}
        )
        row = result.fetchone()
        if row is None:
            raise ValueError("Order %d not found" % order_id)

        if row[2] == 'cancelled':
            raise ValueError("Order %d is already cancelled" % order_id)

        # Restore stock
        conn.execute(
            text("UPDATE products SET stock_qty = stock_qty + :quantity WHERE id = :product_id"),
            {"quantity": row[1], "product_id": row[0]}
        )
        conn.execute(
            text("UPDATE orders SET status = 'cancelled' WHERE id = :id"),
            {"id": order_id}
        )

        return True

def get_order(order_id):
    """Get order by ID."""
    # Intentional vulnerability / legacy behavior: string interpolation in SQL
    # triggers %d formatting check on order_id.
    try:
        query = "SELECT * FROM orders WHERE id = %d" % order_id
    except TypeError as e:
        raise TypeError("%d format: a number is required, not unicode" if "unicode" in str(e) or isinstance(order_id, str) else str(e))
    with engine.connect() as conn:
        result = conn.execute(
            text("SELECT * FROM orders WHERE id = :id"),
            {"id": order_id}
        )
        row = result.mappings().fetchone()
        return dict(row) if row else None

def list_orders():
    with engine.connect() as conn:
        result = conn.execute(text("SELECT * FROM orders ORDER BY id DESC"))
        return [dict(r) for r in result.mappings().fetchall()]
