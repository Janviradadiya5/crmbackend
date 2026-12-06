"""
DealService — Business logic for Deal (Pipeline) management.
Composes GenericRepository.
"""
import uuid
import logging
from datetime import date, datetime, timezone
from fastapi import HTTPException, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.repository import GenericRepository
from app.models.deal import Deal
from app.schemas.deal import DealCreate, DealUpdate
from app.services.user_service import get_user
from app.services.customer_service import get_customer
from app.services.company_service import get_company
from app.services.company_service import create_company
from app.schemas.company import CompanyCreate

logger = logging.getLogger(__name__)
deal_repo = GenericRepository(Deal)


async def _validate_foreign_keys(
    db: AsyncSession,
    tenant_id: uuid.UUID,
    owner_id: uuid.UUID | None = None,
    customer_id: uuid.UUID | None = None,
    company_id: uuid.UUID | None = None,
) -> None:
    if owner_id:
        await get_user(db, user_id=owner_id, tenant_id=tenant_id)
    if customer_id:
        await get_customer(db, customer_id=customer_id, tenant_id=tenant_id)
    if company_id:
        await get_company(db, company_id=company_id, tenant_id=tenant_id)


async def create_deal(
    db: AsyncSession,
    *,
    data: DealCreate,
    tenant_id: uuid.UUID,
    created_by: uuid.UUID,
) -> Deal:
    if not data.owner_id:
        data.owner_id = created_by

    # Default expected_close_date to today when not provided to satisfy DB NOT NULL
    if not getattr(data, "expected_close_date", None):
        data.expected_close_date = date.today()

    # Auto-create a minimal company record if company_id not provided
    if not getattr(data, "company_id", None):
        comp_in = CompanyCreate(
            name=f"Auto Company {tenant_id}",
            industry="Unknown",
            owner_id=created_by,
        )
        company = await create_company(db, data=comp_in, tenant_id=tenant_id, created_by=created_by)
        data.company_id = company.id

    await _validate_foreign_keys(
        db, tenant_id, data.owner_id, data.customer_id, data.company_id
    )

    obj_in = data.model_dump(exclude_unset=True)
    
    # Auto-set actual_close_date if created in Won/Lost state
    if obj_in.get("stage") in ("Won", "Lost") and "actual_close_date" not in obj_in:
        obj_in["actual_close_date"] = datetime.now(timezone.utc).date()

    deal = await deal_repo.create(
        db, obj_in=obj_in, tenant_id=tenant_id, created_by=created_by
    )
    logger.info(f"Deal created: {deal.id} by {created_by} in tenant {tenant_id}")

    # Fire automation trigger
    try:
        from app.services.automation_service import evaluate_trigger
        # Look up customer email for the send_email action recipient
        customer_email = None
        if deal.customer_id:
            try:
                from app.models.customer import Customer
                from sqlalchemy import select as _select
                _cr = await db.execute(_select(Customer).where(Customer.id == deal.customer_id))
                _cust = _cr.scalar_one_or_none()
                if _cust:
                    customer_email = _cust.email
            except Exception:
                pass
        await evaluate_trigger(
            db,
            tenant_id=tenant_id,
            trigger_event="deal_created",
            payload={
                "entity_type": "Deal",
                "entity_id": str(deal.id),
                "deal_id": str(deal.id),
                "name": deal.name,
                "amount": float(deal.amount) if deal.amount else 0,
                "owner_id": str(deal.owner_id) if deal.owner_id else None,
                "customer_id": str(deal.customer_id) if deal.customer_id else None,
                "email": customer_email or "",
                "owner_email": customer_email or "",
            },
        )
    except Exception as exc:
        logger.warning(f"[AUTOMATION] deal_created trigger failed: {exc}")

    return deal


async def list_deals(
    db: AsyncSession,
    *,
    tenant_id: uuid.UUID,
    skip: int = 0,
    limit: int = 50,
    filters: dict | None = None,
    search: str | None = None,
) -> tuple[list[Deal], int]:
    """
    List deals with optional filters and search.
    Filters: stage, owner_id, customer_id, company_id
    Search: searches across deal name
    """
    from sqlalchemy import or_
    
    # Build search filter if provided
    search_filter = None
    if search:
        search_filter = Deal.name.ilike(f"%{search}%")
    
    # Order by expected_close_date for Kanban sorting
    return await deal_repo.list(
        db, 
        tenant_id=tenant_id, 
        skip=skip, 
        limit=limit, 
        filters=filters or {},
        search_filter=search_filter,
        order_by=Deal.expected_close_date.asc()
    )


async def get_deal(
    db: AsyncSession,
    *,
    deal_id: uuid.UUID,
    tenant_id: uuid.UUID,
) -> Deal:
    return await deal_repo.get_or_404(db, id=deal_id, tenant_id=tenant_id)


async def update_deal(
    db: AsyncSession,
    *,
    deal_id: uuid.UUID,
    tenant_id: uuid.UUID,
    data: DealUpdate,
    updated_by: uuid.UUID,
    expected_version: int,
) -> Deal:
    await _validate_foreign_keys(
        db, tenant_id, data.owner_id, data.customer_id, data.company_id
    )

    obj_in = data.model_dump(exclude_unset=True)

    # Check if owner_id is changing (deal assignment)
    if data.owner_id is not None:
        existing = await deal_repo.get_or_404(db, id=deal_id, tenant_id=tenant_id)
        if existing.owner_id != data.owner_id:
            # Notify the new assignee
            from app.services.notification_service import create_notification
            await create_notification(
                db,
                tenant_id=tenant_id,
                user_id=data.owner_id,
                type="deal_assigned",
                message=f"You have been assigned to a new deal: {existing.name}",
                action_url=f"/deals/{deal_id}",
                created_by=updated_by,
            )

    # Kanban logic: auto-set actual_close_date when moving to Won/Lost
    if "stage" in obj_in:
        if obj_in["stage"] in ("Won", "Lost") and "actual_close_date" not in obj_in:
            obj_in["actual_close_date"] = datetime.now(timezone.utc).date()
        elif obj_in["stage"] not in ("Won", "Lost"):
            obj_in["actual_close_date"] = None  # Clear it if moved back to pipeline

    # Capture old stage before update for the trigger payload
    old_deal = await deal_repo.get_or_404(db, id=deal_id, tenant_id=tenant_id)
    old_stage = old_deal.stage

    # Update stage_changed_at when stage changes
    if "stage" in obj_in and obj_in["stage"] != old_stage:
        obj_in["stage_changed_at"] = datetime.now(timezone.utc)

    updated_deal = await deal_repo.update(
        db,
        id=deal_id,
        tenant_id=tenant_id,
        obj_in=obj_in,
        updated_by=updated_by,
        expected_version=expected_version,
    )

    # Fire automation trigger if stage changed
    if "stage" in obj_in and obj_in["stage"] != old_stage:
        try:
            from app.services.automation_service import evaluate_trigger
            await evaluate_trigger(
                db,
                tenant_id=tenant_id,
                trigger_event="deal_stage_changed",
                payload={
                    "entity_type": "Deal",
                    "entity_id": str(deal_id),
                    "old_stage": old_stage,
                    "stage": obj_in["stage"],
                },
            )
        except Exception as exc:
            logger.warning(f"[AUTOMATION] deal_stage_changed trigger failed to enqueue: {exc}")

        # Fire additional deal_won trigger when stage becomes Won
        if obj_in["stage"] == "Won":
            try:
                from app.services.automation_service import evaluate_trigger
                await evaluate_trigger(
                    db,
                    tenant_id=tenant_id,
                    trigger_event="deal_won",
                    payload={
                        "deal_id": str(deal_id),
                        "name": updated_deal.name,
                        "amount": float(updated_deal.amount) if updated_deal.amount else 0,
                    },
                )
            except Exception as exc:
                logger.warning(f"[AUTOMATION] deal_won trigger failed to enqueue: {exc}")

    return updated_deal


async def delete_deal(
    db: AsyncSession,
    *,
    deal_id: uuid.UUID,
    tenant_id: uuid.UUID,
    deleted_by: uuid.UUID,
) -> bool:
    return await deal_repo.soft_delete(
        db, id=deal_id, tenant_id=tenant_id, deleted_by=deleted_by
    )


async def reopen_deal(
    db: AsyncSession,
    *,
    deal_id: uuid.UUID,
    tenant_id: uuid.UUID,
    reopened_by: uuid.UUID,
    expected_version: int,
) -> Deal:
    """
    Reopen a lost deal by moving it back to the pipeline.
    Clears the lost_reason and resets the stage to a valid pipeline stage.
    """
    deal = await deal_repo.get_or_404(db, id=deal_id, tenant_id=tenant_id)
    
    if deal.stage != "Lost":
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Can only reopen deals that are in Lost stage"
        )
    
    # Move deal back to Proposal stage (or first pipeline stage)
    updated_deal = await deal_repo.update(
        db,
        id=deal_id,
        tenant_id=tenant_id,
        obj_in={
            "stage": "Proposal",
            "lost_reason": None,
            "actual_close_date": None,
        },
        updated_by=reopened_by,
        expected_version=expected_version,
    )
    
    logger.info(f"Deal {deal_id} reopened by {reopened_by}")
    
    # Fire automation trigger
    try:
        from app.services.automation_service import evaluate_trigger
        await evaluate_trigger(
            db,
            tenant_id=tenant_id,
            trigger_event="deal_reopened",
            payload={
                "entity_type": "Deal",
                "entity_id": str(deal_id),
            },
        )
    except Exception as exc:
        logger.warning(f"[AUTOMATION] deal_reopened trigger failed to enqueue: {exc}")
    
    return updated_deal

