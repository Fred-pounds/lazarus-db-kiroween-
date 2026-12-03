from typing import Optional

from pydantic import BaseModel, Field


class Product(BaseModel):
    id: int
    name: str
    description: Optional[str] = None
    unit_price: float
    stock_qty: int
    created_at: Optional[str] = None


class Order(BaseModel):
    id: int
    product_id: int
    quantity: int
    unit_price: float
    discount_pct: float
    total_amount: float
    status: str
    created_at: Optional[str] = None


class OrderCreate(BaseModel):
    product_id: int
    quantity: int = Field(gt=0)
    unit_price: float = Field(gt=0)


class StockUpdate(BaseModel):
    delta_qty: int


class Quote(BaseModel):
    discount_pct: int
    total_amount: int
