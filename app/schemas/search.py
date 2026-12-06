from typing import List, Optional
from pydantic import BaseModel, Field
import uuid
from datetime import datetime


class SearchResultItem(BaseModel):
    id: uuid.UUID
    type: str = Field(..., description="Module type: lead, customer, deal, ticket, invoice")
    title: str
    subtitle: Optional[str] = None
    status: Optional[str] = None
    created_at: datetime
    url_path: str = Field(..., description="Frontend routing path")


class GlobalSearchResponse(BaseModel):
    query: str
    total_results: int
    # Per-entity buckets — consumed directly by key on the frontend
    leads: List[SearchResultItem] = []
    customers: List[SearchResultItem] = []
    deals: List[SearchResultItem] = []
    invoices: List[SearchResultItem] = []
    tickets: List[SearchResultItem] = []
    # Flat combined list for convenience / backward compat
    results: List[SearchResultItem] = []
