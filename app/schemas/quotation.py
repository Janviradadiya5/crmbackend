from __future__ import annotations

from pydantic import BaseModel, ConfigDict, Field, model_validator
from datetime import date, datetime
from typing import Literal
import uuid

QUOTATION_STATUSES = Literal["Draft", "Sent", "Accepted", "Rejected", "Expired"]


class LineItemInput(BaseModel):
    """Input schema for a line item when creating a quotation or invoice.

    item_name is optional when product_service_id is provided — the service layer
    falls back to the catalog product's name. Required only for manual (non-catalog) items.
    """
    product_service_id: uuid.UUID | None = None
    item_name: str | None = None
    quantity: float = Field(..., gt=0)
    unit_price: float = Field(..., ge=0.0)
    tax_rate: float = Field(0.0, ge=0.0, le=1.0, description="Decimal, e.g. 0.18 = 18%")

    @model_validator(mode="after")
    def item_name_required_for_manual_items(self) -> LineItemInput:
        """
        A line item must have a name source.
        - If product_service_id is provided, the service layer reads the catalog
          product name — item_name is optional.
        - If product_service_id is None, item_name MUST be supplied or the DB
          will raise NotNullViolationError on item_name_snapshot (500 instead of 422).
        """
        if not self.product_service_id and not self.item_name:
            raise ValueError(
                "item_name is required when product_service_id is not provided. "
                "Either reference a catalog product (product_service_id) or supply a manual item name."
            )
        return self


class LineItemResponse(BaseModel):
    id: uuid.UUID
    product_service_id: uuid.UUID | None
    item_name_snapshot: str
    quantity: float
    unit_price_snapshot: float
    tax_rate_snapshot: float
    line_total: float

    model_config = ConfigDict(from_attributes=True)


class QuotationCreate(BaseModel):
    customer_id: uuid.UUID
    deal_id: uuid.UUID | None = None
    valid_until: date
    discount_amount: float = Field(0.0, ge=0.0)
    line_items: list[LineItemInput] = Field(..., min_length=1)


class QuotationStatusUpdate(BaseModel):
    """Only the status can be updated after creation."""
    status: QUOTATION_STATUSES
    expected_version: int


class QuotationResponse(BaseModel):
    id: uuid.UUID
    quotation_number: str
    customer_id: uuid.UUID
    deal_id: uuid.UUID | None
    status: str
    subtotal: float
    discount_amount: float
    tax_amount: float
    total_amount: float
    valid_until: date | None
    pdf_path: str | None
    acceptance_token: str | None = None
    notes: str | None = None
    tenant_id: uuid.UUID
    version: int
    created_at: datetime | None = None
    updated_at: datetime | None = None
    line_items: list[LineItemResponse] = []
    currency: str = 'USD'

    model_config = ConfigDict(from_attributes=True)


class QuotationListResponse(BaseModel):
    items: list[QuotationResponse]
    total: int
    skip: int
    limit: int
