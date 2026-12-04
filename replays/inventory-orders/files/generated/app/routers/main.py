from typing import Any, Optional
from fastapi import APIRouter, HTTPException, Query
from pydantic import BaseModel, Field

from app.core.inventory import (
    add_product,
    get_all_products,
    get_product,
    update_stock,
)
from app.core.orders import cancel_order, create_order, get_order, list_orders
from app.core.pricing import calculate_discount, get_discount_tier, round_currency

router = APIRouter()


# Pydantic Request Models
class UpdateStockRequest(BaseModel):
    delta_qty: int = Field(..., description="Quantity delta to update stock by")


class AddProductRequest(BaseModel):
    name: str
    unit_price: float
    stock_qty: int
    description: Optional[str] = None


class CreateOrderRequest(BaseModel):
    product_id: int
    quantity: int
    unit_price: float


def handle_core_exceptions(func):
    """Decorator to catch business logic exceptions and map them to HTTP status codes."""
    def wrapper(*args, **kwargs):
        try:
            result = func(*args, **kwargs)
            if result is None:
                raise HTTPException(status_code=404, detail="Resource not found")
            return result
        except ValueError as exc:
            raise HTTPException(status_code=409, detail=str(exc))
        except TypeError as exc:
            raise HTTPException(status_code=422, detail=str(exc))
    return wrapper


# Inventory Endpoints
@router.get("/products/{product_id}")
def api_get_product(product_id: int) -> Any:
    try:
        result = get_product(product_id)
        if result is None:
            raise HTTPException(status_code=404, detail="Product not found")
        return result
    except ValueError as exc:
        raise HTTPException(status_code=409, detail=str(exc))
    except TypeError as exc:
        raise HTTPException(status_code=422, detail=str(exc))


@router.get("/products")
def api_get_all_products() -> Any:
    try:
        result = get_all_products()
        if result is None:
            raise HTTPException(status_code=404, detail="Products not found")
        return result
    except ValueError as exc:
        raise HTTPException(status_code=409, detail=str(exc))
    except TypeError as exc:
        raise HTTPException(status_code=422, detail=str(exc))


@router.patch("/products/{product_id}/stock")
def api_update_stock(product_id: int, body: UpdateStockRequest) -> Any:
    try:
        result = update_stock(product_id, body.delta_qty)
        if result is None:
            raise HTTPException(status_code=404, detail="Product not found")
        return result
    except ValueError as exc:
        raise HTTPException(status_code=409, detail=str(exc))
    except TypeError as exc:
        raise HTTPException(status_code=422, detail=str(exc))


@router.post("/products")
def api_add_product(body: AddProductRequest) -> Any:
    try:
        result = add_product(
            name=body.name,
            unit_price=body.unit_price,
            stock_qty=body.stock_qty,
            description=body.description,
        )
        if result is None:
            raise HTTPException(status_code=404, detail="Product could not be added")
        return result
    except ValueError as exc:
        raise HTTPException(status_code=409, detail=str(exc))
    except TypeError as exc:
        raise HTTPException(status_code=422, detail=str(exc))


# Orders Endpoints
@router.post("/orders")
def api_create_order(body: CreateOrderRequest) -> Any:
    try:
        result = create_order(
            product_id=body.product_id,
            quantity=body.quantity,
            unit_price=body.unit_price,
        )
        if result is None:
            raise HTTPException(status_code=404, detail="Order could not be created")
        return result
    except ValueError as exc:
        raise HTTPException(status_code=409, detail=str(exc))
    except TypeError as exc:
        raise HTTPException(status_code=422, detail=str(exc))


@router.post("/orders/{order_id}/cancel")
def api_cancel_order(order_id: int) -> Any:
    try:
        result = cancel_order(order_id)
        if result is None:
            raise HTTPException(status_code=404, detail="Order not found")
        return result
    except ValueError as exc:
        raise HTTPException(status_code=409, detail=str(exc))
    except TypeError as exc:
        raise HTTPException(status_code=422, detail=str(exc))


@router.get("/orders/{order_id}")
def api_get_order(order_id: int) -> Any:
    try:
        result = get_order(order_id)
        if result is None:
            raise HTTPException(status_code=404, detail="Order not found")
        return result
    except ValueError as exc:
        raise HTTPException(status_code=409, detail=str(exc))
    except TypeError as exc:
        raise HTTPException(status_code=422, detail=str(exc))


@router.get("/orders")
def api_list_orders() -> Any:
    try:
        result = list_orders()
        if result is None:
            raise HTTPException(status_code=404, detail="Orders not found")
        return result
    except ValueError as exc:
        raise HTTPException(status_code=409, detail=str(exc))
    except TypeError as exc:
        raise HTTPException(status_code=422, detail=str(exc))


# Pricing Endpoints
@router.get("/pricing/discount-tier")
def api_get_discount_tier(quantity: int = Query(...)) -> Any:
    try:
        result = get_discount_tier(quantity)
        if result is None:
            raise HTTPException(status_code=404, detail="Discount tier not found")
        return result
    except ValueError as exc:
        raise HTTPException(status_code=409, detail=str(exc))
    except TypeError as exc:
        raise HTTPException(status_code=422, detail=str(exc))


@router.get("/pricing/calculate-discount")
def api_calculate_discount(
    quantity: int = Query(...), unit_price: float = Query(...)
) -> Any:
    try:
        result = calculate_discount(quantity, unit_price)
        if result is None:
            raise HTTPException(status_code=404, detail="Discount calculation failed")
        return result
    except ValueError as exc:
        raise HTTPException(status_code=409, detail=str(exc))
    except TypeError as exc:
        raise HTTPException(status_code=422, detail=str(exc))


@router.get("/pricing/round-currency")
def api_round_currency(amount: float = Query(...)) -> Any:
    try:
        result = round_currency(amount)
        if result is None:
            raise HTTPException(status_code=404, detail="Currency rounding failed")
        return result
    except ValueError as exc:
        raise HTTPException(status_code=409, detail=str(exc))
    except TypeError as exc:
        raise HTTPException(status_code=422, detail=str(exc))
