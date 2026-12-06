"""
Document Number Service — Shared helper for generating unique document numbers.
Handles race conditions with retry logic on IntegrityError.
"""
import uuid
import logging
from datetime import datetime, timezone
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

logger = logging.getLogger(__name__)

MAX_RETRIES = 3


async def generate_document_number(
    db: AsyncSession,
    tenant_id: uuid.UUID,
    prefix: str,
    model_class,
    number_field: str,
) -> str:
    """
    Generate a unique document number with retry logic to handle race conditions.
    
    Args:
        db: AsyncSession
        tenant_id: Tenant UUID
        prefix: Document prefix (e.g., "INV", "QT", "TKT")
        model_class: SQLAlchemy model class
        number_field: Field name containing the document number
    
    Returns:
        Unique document number string
    """
    year = datetime.now(timezone.utc).year
    
    for attempt in range(MAX_RETRIES):
        try:
            # Get the last document number for this tenant
            result = await db.execute(
                select(model_class).where(
                    getattr(model_class, 'tenant_id') == tenant_id,
                    model_class.is_deleted == False,
                ).order_by(model_class.created_at.desc()).limit(1)
            )
            last = result.scalar_one_or_none()
            
            if last and hasattr(last, number_field):
                last_number = getattr(last, number_field)
                try:
                    seq = int(last_number.split("-")[-1]) + 1
                except (ValueError, IndexError, AttributeError):
                    seq = 1
            else:
                seq = 1
            
            doc_number = f"{prefix}-{year}-{seq:04d}"
            
            # Test if this number already exists (race condition check)
            test_result = await db.execute(
                select(model_class).where(
                    getattr(model_class, 'tenant_id') == tenant_id,
                    getattr(model_class, number_field) == doc_number,
                    model_class.is_deleted == False,
                )
            )
            if test_result.scalar_one_or_none():
                # Number already exists, increment and retry
                seq += 1
                doc_number = f"{prefix}-{year}-{seq:04d}"
            
            return doc_number
            
        except IntegrityError:
            # If we hit the unique constraint, retry with a different sequence
            logger.warning(f"Document number collision on attempt {attempt + 1}, retrying...")
            await db.rollback()
            continue
        except Exception as exc:
            logger.error(f"Error generating document number: {exc}")
            raise
    
    # If we've exhausted retries, generate a timestamp-based fallback
    timestamp = datetime.now(timezone.utc).strftime("%H%M%S")
    return f"{prefix}-{year}-{timestamp}"
