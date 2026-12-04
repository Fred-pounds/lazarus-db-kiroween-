from sqlalchemy import text
from app.core.db import engine

def get_product(product_id):
    """Get a product by ID. Returns dict or None."""
    with engine.connect() as conn:
        result = conn.execute(
            text("SELECT * FROM products WHERE id = :id"),
            {"id": product_id}
        )
        row = result.mappings().fetchone()
        return dict(row) if row else None

def get_all_products():
    with engine.connect() as conn:
        result = conn.execute(
            text("SELECT * FROM products ORDER BY id")
        )
        return [dict(row) for row in result.mappings().fetchall()]

def update_stock(product_id, delta_qty):
    """Add delta_qty to stock (negative to subtract). Raises ValueError if stock would go negative."""
    if not isinstance(delta_qty, int):
        raise TypeError("delta_qty must be an integer")
    
    with engine.begin() as conn:
        result = conn.execute(
            text("SELECT stock_qty FROM products WHERE id = :id"),
            {"id": product_id}
        )
        row = result.mappings().fetchone()
        if row is None:
            raise ValueError(f"Product {product_id} not found")
        
        current_stock = row["stock_qty"]
        new_qty = current_stock + delta_qty
        if new_qty < 0:
            raise ValueError(f"Insufficient stock: have {current_stock}, need {-delta_qty} more")
        
        conn.execute(
            text("UPDATE products SET stock_qty = :new_qty WHERE id = :id"),
            {"new_qty": new_qty, "id": product_id}
        )
        return new_qty

def add_product(name, unit_price, stock_qty, description=''):
    with engine.begin() as conn:
        result = conn.execute(
            text(
                "INSERT INTO products (name, description, unit_price, stock_qty) "
                "VALUES (:name, :description, :unit_price, :stock_qty)"
            ),
            {
                "name": name,
                "description": description,
                "unit_price": unit_price,
                "stock_qty": stock_qty
            }
        )
        # PostgreSQL with SQLAlchemy engine.begin() can retrieve the generated primary key using inserted_primary_key
        return result.inserted_primary_key[0]
