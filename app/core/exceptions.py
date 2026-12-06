"""
Global exception handlers for standardized error responses.
"""
from fastapi import HTTPException, Request, status
from fastapi.responses import JSONResponse
from fastapi.exceptions import RequestValidationError
from pydantic import ValidationError
import json
import logging

logger = logging.getLogger(__name__)


async def http_exception_handler(request: Request, exc: HTTPException) -> JSONResponse:
    """Handle HTTPException and return standard API response envelope."""
    return JSONResponse(
        status_code=exc.status_code,
        content={
            "success": False,
            "data": None,
            "message": str(exc.detail),
            "meta": None
        }
    )


async def validation_exception_handler(request: Request, exc: RequestValidationError) -> JSONResponse:
    """Handle request validation errors."""
    # Extract first error message for user-friendly display
    errors = exc.errors()
    first_error = errors[0] if errors else None
    
    if first_error:
        field = " -> ".join(str(loc) for loc in first_error["loc"])
        msg = first_error['msg']
        
        # Convert technical enum errors to user-friendly messages
        if "Input should be" in msg and "'" in msg:
            # Extract field name from location
            field_name = field.split(" -> ")[-1] if " -> " in field else field
            # Capitalize field name
            field_name = field_name.replace("_", " ").title()
            message = f"Please select a valid {field_name}"
        else:
            message = f"{msg}: {field}"
    else:
        message = "Validation error"
    
    # Ensure errors are JSON-serializable: convert non-serializable values to strings
    try:
        serializable_errors = json.loads(json.dumps(errors, default=str))
    except Exception:
        serializable_errors = str(errors)

    return JSONResponse(
        status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
        content={
            "success": False,
            "data": None,
            "message": message,
            "meta": {"errors": serializable_errors}
        }
    )


async def general_exception_handler(request: Request, exc: Exception) -> JSONResponse:
    """Handle unexpected exceptions."""
    logger.error(f"Unhandled exception: {exc}", exc_info=True)
    return JSONResponse(
        status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
        content={
            "success": False,
            "data": None,
            "message": "Internal server error",
            "meta": None
        }
    )


async def response_validation_exception_handler(request: Request, exc: Exception) -> JSONResponse:
    """Handle response validation errors (when response doesn't match model)."""
    logger.error(f"Response validation error: {exc}", exc_info=True)
    return JSONResponse(
        status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
        content={
            "success": False,
            "data": None,
            "message": "Response validation error",
            "meta": {"error": str(exc)}
        }
    )
