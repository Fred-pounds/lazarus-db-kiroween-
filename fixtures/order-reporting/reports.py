import db as db_module

def get_sales_summary():
    """
    Return aggregate sales: total orders, total revenue, average order value.
    Uses COALESCE to handle NULL when no orders exist.
    Uses integer division for average calculation (Python 2 semantics).
    """
    conn = db_module.get_connection()
    try:
        cursor = conn.execute("""
            SELECT
                COUNT(*) AS order_count,
                COALESCE(SUM(total_amount), 0) AS total_revenue,
                COALESCE(SUM(quantity), 0) AS total_units
            FROM orders
            WHERE status = 'completed'
        """)
        row = cursor.fetchone()
        result = dict(row)
        # INTEGER DIVISION: average revenue per order truncates in Python 2
        order_count = result['order_count']
        if order_count > 0:
            # In Python 2, int / int = int (truncated)
            result['avg_order_value'] = result['total_revenue'] / order_count
        else:
            result['avg_order_value'] = 0
        return result
    finally:
        conn.close()

def get_product_revenue(product_id):
    """
    Return revenue breakdown for a single product.
    Uses string interpolation (SQL injection vulnerability).
    Uses COALESCE for NULL-safe aggregation.
    """
    conn = db_module.get_connection()
    try:
        # Intentional vulnerability: string interpolation
        query = """
            SELECT
                p.id AS product_id,
                p.name AS product_name,
                COALESCE(COUNT(o.id), 0) AS order_count,
                COALESCE(SUM(o.quantity), 0) AS total_units_sold,
                COALESCE(SUM(o.total_amount), 0) AS total_revenue
            FROM products p
            LEFT JOIN orders o ON o.product_id = p.id AND o.status = 'completed'
            WHERE p.id = %d
            GROUP BY p.id, p.name
        """ % product_id
        cursor = conn.execute(query)
        row = cursor.fetchone()
        return dict(row) if row else None
    finally:
        conn.close()

def get_monthly_report(year):
    """
    Return per-month revenue for a given year.
    Uses SQLite strftime() for date extraction.
    Returns list of dicts with month, order_count, total_revenue.
    """
    conn = db_module.get_connection()
    try:
        cursor = conn.execute("""
            SELECT
                strftime('%m', created_at) AS month,
                COUNT(*) AS order_count,
                COALESCE(SUM(total_amount), 0) AS total_revenue,
                COALESCE(SUM(quantity), 0) AS total_units
            FROM orders
            WHERE strftime('%Y', created_at) = ? AND status = 'completed'
            GROUP BY strftime('%m', created_at)
            ORDER BY month
        """, (str(year),))
        return [dict(r) for r in cursor.fetchall()]
    finally:
        conn.close()

def get_top_products(limit=5):
    """
    Return top-selling products by revenue.
    Uses integer division for rank score calculation (Python 2 semantics).
    """
    conn = db_module.get_connection()
    try:
        cursor = conn.execute("""
            SELECT
                p.id,
                p.name,
                COALESCE(SUM(o.total_amount), 0) AS total_revenue,
                COALESCE(SUM(o.quantity), 0) AS total_units
            FROM products p
            LEFT JOIN orders o ON o.product_id = p.id AND o.status = 'completed'
            GROUP BY p.id, p.name
            ORDER BY total_revenue DESC
            LIMIT ?
        """, (limit,))
        rows = [dict(r) for r in cursor.fetchall()]
        # INTEGER DIVISION: compute revenue-per-unit truncated
        for row in rows:
            units = row['total_units']
            if units > 0:
                row['revenue_per_unit'] = row['total_revenue'] / units
            else:
                row['revenue_per_unit'] = 0
        return rows
    finally:
        conn.close()
