"""HTTP layer over app.core. Validation errors return 422; business rule
violations (ValueError) return 409 with the legacy message; unknown ids 404."""
from fastapi import FastAPI, HTTPException, Query

from app import schemas
from app.core import inventory, orders, pricing

app = FastAPI(title="Inventory & Orders (resurrected)", version="1.0.0")


def _conflict(exc: ValueError) -> HTTPException:
    return HTTPException(status_code=409, detail=str(exc))


@app.get("/health")
def health():
    return {"status": "ok"}


@app.get("/products", response_model=list[schemas.Product])
def list_products():
    return inventory.get_all_products()


@app.get("/products/{product_id}", response_model=schemas.Product)
def get_product(product_id: int):
    product = inventory.get_product(product_id)
    if product is None:
        raise HTTPException(status_code=404, detail="Product %d not found" % product_id)
    return product


@app.post("/products/{product_id}/stock")
def update_stock(product_id: int, body: schemas.StockUpdate):
    try:
        return {"stock_qty": inventory.update_stock(product_id, body.delta_qty)}
    except ValueError as exc:
        raise _conflict(exc)


@app.get("/quote", response_model=schemas.Quote)
def quote(quantity: int = Query(ge=0), unit_price: float = Query(gt=0)):
    pct, total = pricing.calculate_discount(quantity, unit_price)
    return {"discount_pct": pct, "total_amount": total}


@app.post("/orders", response_model=schemas.Order, status_code=201)
def create_order(body: schemas.OrderCreate):
    try:
        order_id = orders.create_order(body.product_id, body.quantity, body.unit_price)
    except ValueError as exc:
        raise _conflict(exc)
    return orders.get_order(order_id)


@app.get("/orders", response_model=list[schemas.Order])
def list_orders():
    return orders.list_orders()


@app.get("/orders/{order_id}", response_model=schemas.Order)
def get_order(order_id: int):
    order = orders.get_order(order_id)
    if order is None:
        raise HTTPException(status_code=404, detail="Order %d not found" % order_id)
    return order


@app.post("/orders/{order_id}/cancel")
def cancel_order(order_id: int):
    try:
        return {"cancelled": orders.cancel_order(order_id)}
    except ValueError as exc:
        raise _conflict(exc)
