"""
Global API Response Envelope
Per apispec.doc and flow.md requirements, all API responses must follow:

Success:  { "success": true, "data": {...}, "message": "...", "meta": {...} }
Error:    { "success": false, "error_code": "...", "message": "...", "details": {...} }

This module provides:
  - ApiResponse: a generic typed wrapper for single-object responses
  - ApiListResponse: a typed wrapper for paginated list responses
  - error_response(): helper to build consistent error bodies
"""

from typing import Any, Generic, TypeVar
from pydantic import BaseModel

T = TypeVar("T")


class Meta(BaseModel):
    total: int
    skip: int
    limit: int


class ApiResponse(BaseModel, Generic[T]):
    success: bool = True
    data: T
    message: str | None = None


class ApiListResponse(BaseModel, Generic[T]):
    success: bool = True
    data: list[T]
    message: str | None = None
    meta: Meta


def ok(data: Any, message: str | None = None) -> dict:
    """Build a standardised success envelope dict."""
    return {"success": True, "data": data, "message": message}


def paginated(data: list, total: int, skip: int, limit: int, message: str | None = None) -> dict:
    """Build a standardised paginated success envelope dict."""
    return {
        "success": True,
        "data": data,
        "message": message,
        "meta": {"total": total, "skip": skip, "limit": limit},
    }
