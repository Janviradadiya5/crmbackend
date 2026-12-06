from pydantic import BaseModel, ConfigDict, Field
from datetime import date, datetime
from typing import Literal
import uuid
from .quotation import LineItemInput, LineItemResponse

INVOICE_STATUSES = Literal["Draft", "Sent", "Paid", "Overdue"]
RECURRENCE_RULES = Literal["monthly", "quarterly", "yearly"]


class InvoiceCreate(BaseModel):
    customer_id: uuid.UUID
    quotation_id: uuid.UUID | None = None
    deal_id: uuid.UUID | None = None
    due_date: date
    discount_amount: float = Field(0.0, ge=0.0)
    recurrence_rule: RECURRENCE_RULES | None = None  # For recurring invoices
    line_items: list[LineItemInput] | None = Field(None)  # At least 1 line item required unless quotation_id provided


class InvoiceUpdate(BaseModel):
    customer_id: uuid.UUID | None = None
    quotation_id: uuid.UUID | None = None
    deal_id: uuid.UUID | None = None
    due_date: date | None = None
    discount_amount: float | None = Field(None, ge=0.0)
    recurrence_rule: RECURRENCE_RULES | None = None
    line_items: list[LineItemInput] | None = None


class InvoiceStatusUpdate(BaseModel):
    status: INVOICE_STATUSES
    expected_version: int


class PaymentCreate(BaseModel):
    amount: float = Field(..., gt=0)
    payment_method: str = Field(..., min_length=1)
    payment_date: datetime | None = None  # Defaults to now if not provided
    transaction_id: str | None = None
    notes: str | None = None
    expected_version: int  # To lock the invoice when recording a payment


class PaymentResponse(BaseModel):
    id: uuid.UUID
    invoice_id: uuid.UUID
    amount: float
    payment_date: datetime
    payment_method: str
    transaction_id: str | None
    notes: str | None
    tenant_id: uuid.UUID
    version: int

    model_config = ConfigDict(from_attributes=True)


class InvoiceResponse(BaseModel):
    id: uuid.UUID
    invoice_number: str
    customer_id: uuid.UUID
    quotation_id: uuid.UUID | None
    deal_id: uuid.UUID | None
    status: str
    subtotal: float
    discount_amount: float
    tax_amount: float
    total_amount: float
    amount_paid: float
    due_date: date
    recurrence_rule: str | None
    parent_invoice_id: uuid.UUID | None
    pdf_path: str | None
    tenant_id: uuid.UUID
    version: int
    line_items: list[LineItemResponse] = []
    payments: list[PaymentResponse] = []

    model_config = ConfigDict(from_attributes=True)


class InvoiceListResponse(BaseModel):
    items: list[InvoiceResponse]
    total: int
    skip: int
    limit: int
