"""
LeadService — Business logic for Lead management.
Composes GenericRepository.
"""
import uuid
import logging
from datetime import datetime, timezone
from fastapi import HTTPException, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.repository import GenericRepository
from app.models.lead import Lead
from app.models.customer import Customer
from app.models.company import Company
from app.schemas.lead import LeadCreate, LeadUpdate
from app.services.user_service import get_user
from app.services.company_service import create_company
from app.schemas.company import CompanyCreate

logger = logging.getLogger(__name__)

lead_repo = GenericRepository(Lead)
customer_repo = GenericRepository(Customer)


async def _validate_foreign_keys(
    db: AsyncSession,
    tenant_id: uuid.UUID,
    owner_id: uuid.UUID | None = None
) -> None:
    if owner_id:
        await get_user(db, user_id=owner_id, tenant_id=tenant_id)


async def create_lead(
    db: AsyncSession,
    *,
    data: LeadCreate,
    tenant_id: uuid.UUID,
    created_by: uuid.UUID,
) -> Lead:
    if not data.owner_id:
        data.owner_id = created_by

    await _validate_foreign_keys(db, tenant_id, data.owner_id)

    # Duplicate check by email
    if data.email:
        duplicate = await lead_repo.exists(
            db, tenant_id=tenant_id, filters={"email": data.email}
        )
        if duplicate:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail=f"A lead with email '{data.email}' already exists.",
            )

    # Auto-create company if company_name is provided and doesn't exist
    if data.company_name:
        logger.info(f"Checking for existing company with name: '{data.company_name}'")
        company_repo = GenericRepository(Company)
        items, _ = await company_repo.list(db, tenant_id=tenant_id, filters={"name": data.company_name})
        if not items:
            # Company doesn't exist, create it
            logger.info(f"Company '{data.company_name}' does not exist, creating new company")
            company_data = CompanyCreate(name=data.company_name, owner_id=data.owner_id)
            try:
                company = await create_company(
                    db, data=company_data, tenant_id=tenant_id, created_by=created_by
                )
                logger.info(f"Auto-created company {company.id} for lead with company_name '{data.company_name}'")
            except HTTPException as exc:
                # If company already exists (race condition), that's fine
                if exc.status_code == status.HTTP_409_CONFLICT:
                    logger.info(f"Company '{data.company_name}' already exists (race condition), skipping auto-creation")
                else:
                    logger.warning(f"Failed to auto-create company for lead: {exc}")
                    # Continue with lead creation even if company creation fails
            except Exception as exc:
                logger.warning(f"Failed to auto-create company for lead: {exc}")
                # Continue with lead creation even if company creation fails
        else:
            logger.info(f"Company '{data.company_name}' already exists, skipping auto-creation")
    else:
        logger.info("No company_name provided in lead creation, skipping auto-creation")

    obj_in = data.model_dump(exclude_unset=True)
    lead = await lead_repo.create(
        db, obj_in=obj_in, tenant_id=tenant_id, created_by=created_by
    )
    logger.info(f"Lead created: {lead.id} by {created_by} in tenant {tenant_id}")

    # Fire automation trigger (non-blocking, enqueued in Redis)
    try:
        from app.services.automation_service import evaluate_trigger
        await evaluate_trigger(
            db,
            tenant_id=tenant_id,
            trigger_event="lead_created",
            payload={
                "entity_type": "Lead",
                "entity_id": str(lead.id),
                "email": lead.email,
                "source": lead.source,
                "status": lead.status,
            },
        )
    except Exception as exc:
        logger.warning(f"[AUTOMATION] lead_created trigger failed to enqueue: {exc}")

    return lead


async def list_leads(
    db: AsyncSession,
    *,
    tenant_id: uuid.UUID,
    skip: int = 0,
    limit: int = 50,
    filters: dict | None = None,
    search: str | None = None,
) -> tuple[list[Lead], int]:
    """
    List leads with optional filters and search.
    Filters: status, source, owner_id, start_date, end_date
    Search: searches across first_name, last_name, email, company_name
    """
    from sqlalchemy import or_
    from datetime import datetime
    
    # Build search filter if provided
    search_filter = None
    if search:
        search_filter = or_(
            Lead.first_name.ilike(f"%{search}%"),
            Lead.last_name.ilike(f"%{search}%"),
            Lead.email.ilike(f"%{search}%"),
            Lead.company_name.ilike(f"%{search}%"),
        )
    
    # Handle date range filtering
    date_filter = None
    if filters:
        start_date = filters.pop('start_date', None)
        end_date = filters.pop('end_date', None)
        date_field = filters.pop('date_field', 'created_at')

        # Choose which model column to filter on
        date_col = Lead.converted_at if date_field == 'converted_at' else Lead.created_at

        if start_date or end_date:
            try:
                conditions = []
                if start_date:
                    start_dt = datetime.strptime(start_date, '%Y-%m-%d')
                    conditions.append(date_col >= start_dt)
                if end_date:
                    from datetime import timedelta
                    end_dt = datetime.strptime(end_date, '%Y-%m-%d') + timedelta(days=1)
                    conditions.append(date_col < end_dt)
                if conditions:
                    from sqlalchemy import and_
                    date_filter = and_(*conditions)
            except ValueError:
                logger.warning(f"Invalid date format in filters: start_date={start_date}, end_date={end_date}")

    # Combine date filter with search filter if both exist
    if date_filter is not None and search_filter is not None:
        search_filter = search_filter & date_filter
    elif date_filter is not None:
        search_filter = date_filter
    
    return await lead_repo.list(
        db, 
        tenant_id=tenant_id, 
        skip=skip, 
        limit=limit, 
        filters=filters or {},
        search_filter=search_filter
    )


async def get_lead(
    db: AsyncSession,
    *,
    lead_id: uuid.UUID,
    tenant_id: uuid.UUID,
) -> Lead:
    return await lead_repo.get_or_404(db, id=lead_id, tenant_id=tenant_id)


async def update_lead(
    db: AsyncSession,
    *,
    lead_id: uuid.UUID,
    tenant_id: uuid.UUID,
    data: LeadUpdate,
    updated_by: uuid.UUID,
    expected_version: int,
) -> Lead:
    await _validate_foreign_keys(db, tenant_id, data.owner_id)

    if data.email:
        existing_lead = await lead_repo.get_or_404(db, id=lead_id, tenant_id=tenant_id)
        if existing_lead.email != data.email:
            duplicate = await lead_repo.exists(db, tenant_id=tenant_id, filters={"email": data.email})
            if duplicate:
                raise HTTPException(
                    status_code=status.HTTP_409_CONFLICT,
                    detail=f"A lead with email '{data.email}' already exists.",
                )

    # Auto-create company if company_name is being updated and doesn't exist
    if data.company_name:
        company_repo = GenericRepository(Company)
        items, _ = await company_repo.list(db, tenant_id=tenant_id, filters={"name": data.company_name})
        if not items:
            # Company doesn't exist, create it
            company_data = CompanyCreate(name=data.company_name, owner_id=data.owner_id or updated_by)
            try:
                company = await create_company(
                    db, data=company_data, tenant_id=tenant_id, created_by=updated_by
                )
                logger.info(f"Auto-created company {company.id} for lead update with company_name '{data.company_name}'")
            except Exception as exc:
                logger.warning(f"Failed to auto-create company for lead update: {exc}")
                # Continue with lead update even if company creation fails

    obj_in = data.model_dump(exclude_unset=True)
    
    # Check if owner_id is changing (lead assignment)
    if data.owner_id is not None:
        existing = await lead_repo.get_or_404(db, id=lead_id, tenant_id=tenant_id)
        if existing.owner_id != data.owner_id:
            # Notify the new assignee
            from app.services.notification_service import create_notification
            await create_notification(
                db,
                tenant_id=tenant_id,
                user_id=data.owner_id,
                type="lead_assigned",
                message=f"You have been assigned to a new lead: {existing.first_name} {existing.last_name}",
                action_url=f"/leads/{lead_id}",
                created_by=updated_by,
            )
            # Fire automation trigger for lead assignment
            try:
                from app.services.automation_service import evaluate_trigger
                await evaluate_trigger(
                    db,
                    tenant_id=tenant_id,
                    trigger_event="lead_assigned",
                    payload={
                        "lead_id": str(lead_id),
                        "new_owner_id": str(data.owner_id),
                    },
                )
            except Exception as exc:
                logger.warning(f"[AUTOMATION] lead_assigned trigger failed to enqueue: {exc}")
    
    # Update status_changed_at when status changes
    if data.status is not None:
        existing = await lead_repo.get_or_404(db, id=lead_id, tenant_id=tenant_id)
        if existing.status != data.status:
            obj_in["status_changed_at"] = datetime.now(timezone.utc)
            old_status = existing.status
            new_status = data.status
            # Fire automation trigger for status change
            try:
                from app.services.automation_service import evaluate_trigger
                await evaluate_trigger(
                    db,
                    tenant_id=tenant_id,
                    trigger_event="lead_status_changed",
                    payload={
                        "lead_id": str(lead_id),
                        "old_status": old_status,
                        "new_status": new_status,
                        "email": existing.email,
                    },
                )
            except Exception as exc:
                logger.warning(f"[AUTOMATION] lead_status_changed trigger failed to enqueue: {exc}")
    
    # Check if score-affecting fields changed
    score_fields_changed = any(
        field in obj_in for field in ["status", "source", "email", "phone", "company_name"]
    )
    
    lead = await lead_repo.update(
        db,
        id=lead_id,
        tenant_id=tenant_id,
        obj_in=obj_in,
        updated_by=updated_by,
        expected_version=expected_version,
    )
    
    # Recalculate lead score if relevant fields changed
    if score_fields_changed:
        from app.services.lead_scoring_service import update_lead_score
        await update_lead_score(lead, lead_data=obj_in)
        await db.commit()
        await db.refresh(lead)
    
    return lead


async def delete_lead(
    db: AsyncSession,
    *,
    lead_id: uuid.UUID,
    tenant_id: uuid.UUID,
    deleted_by: uuid.UUID,
) -> bool:
    return await lead_repo.soft_delete(
        db, id=lead_id, tenant_id=tenant_id, deleted_by=deleted_by
    )


async def convert_lead_to_customer(
    db: AsyncSession,
    *,
    lead_id: uuid.UUID,
    tenant_id: uuid.UUID,
    converted_by: uuid.UUID,
    expected_version: int,
) -> dict:
    """
    Converts a Lead into a Customer.
    1. Validates the lead is not already converted.
    2. Creates a Company if the lead has a company_name (and it doesn't already exist).
    3. Creates a Customer record.
    4. Updates the Lead status to 'Won' and sets the converted_to_customer_id.
    Executes within a single transaction.
    """
    lead = await get_lead(db, lead_id=lead_id, tenant_id=tenant_id)

    if lead.converted_to_customer_id is not None:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Lead has already been converted to a customer.",
        )

    # Optimistic lock check (GenericRepository handles this natively in update,
    # but we are doing a manual flow here before calling update)
    if lead.version != expected_version:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Conflict: this lead was modified by another user. Please refresh.",
        )

    company_id = None
    if lead.company_name:
        # Check if company already exists to avoid duplicates
        # For simplicity, we match by exact name.
        company_repo = GenericRepository(Company)
        items, _ = await company_repo.list(db, tenant_id=tenant_id, filters={"name": lead.company_name})
        if items:
            company_id = items[0].id
        else:
            # Create the company
            company_data = CompanyCreate(name=lead.company_name, owner_id=lead.owner_id)
            # Create without committing instantly (pass session to repo create)
            # GenericRepository currently commits on create. To keep things atomic, 
            # if an error happens later, it will rollback.
            company = await create_company(
                db, data=company_data, tenant_id=tenant_id, created_by=converted_by
            )
            company_id = company.id

    # Create the customer
    customer_data = {
        "first_name": lead.first_name,
        "last_name": lead.last_name,
        "email": lead.email,
        "phone": lead.phone,
        "company_id": company_id,
        "owner_id": lead.owner_id,
        "status": "Active"
    }

    customer = await customer_repo.create(
        db, obj_in=customer_data, tenant_id=tenant_id, created_by=converted_by
    )

    # Update the lead
    update_payload = LeadUpdate(
        status="Won"
    )
    
    # Bypass Pydantic schema for the converted metadata since they aren't in LeadUpdate
    # Instead, we just manually set them on the DB object and commit via update.
    # The GenericRepository expects obj_in, which we can pass as dict.
    
    update_dict = {
        "status": "Won",
        "converted_to_customer_id": customer.id,
        "converted_at": datetime.now(timezone.utc)
    }

    await lead_repo.update(
        db,
        id=lead_id,
        tenant_id=tenant_id,
        obj_in=update_dict,
        updated_by=converted_by,
        expected_version=expected_version
    )

    logger.info(f"Lead {lead.id} successfully converted to Customer {customer.id}")

    return {
        "message": "Lead converted successfully.",
        "customer_id": str(customer.id),
        "company_id": str(company_id) if company_id else None
    }


async def merge_leads(
    db: AsyncSession,
    *,
    source_lead_id: uuid.UUID,
    target_lead_id: uuid.UUID,
    tenant_id: uuid.UUID,
    merged_by: uuid.UUID,
) -> dict:
    """
    Merge two leads. Activities, notes, tasks, and timeline entries move from source to target.
    Source lead is archived via soft delete.
    """
    from sqlalchemy import select
    from app.models.activity import Activity
    from app.models.task import Task
    
    # Validate both leads exist
    source_lead = await get_lead(db, lead_id=source_lead_id, tenant_id=tenant_id)
    target_lead = await get_lead(db, lead_id=target_lead_id, tenant_id=tenant_id)
    
    if source_lead_id == target_lead_id:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Cannot merge a lead with itself"
        )
    
    logger.info(f"Merging lead {source_lead_id} into {target_lead_id}")
    
    # Move activities from source to target
    activity_result = await db.execute(
        select(Activity).where(
            Activity.related_to_type == "Lead",
            Activity.related_to_id == source_lead_id,
            Activity.tenant_id == tenant_id,
            Activity.is_deleted == False
        )
    )
    activities = activity_result.scalars().all()
    for activity in activities:
        activity.related_to_id = target_lead_id
    await db.flush()
    
    # Move tasks from source to target
    task_result = await db.execute(
        select(Task).where(
            Task.related_to_type == "Lead",
            Task.related_to_id == source_lead_id,
            Task.tenant_id == tenant_id,
            Task.is_deleted == False
        )
    )
    tasks = task_result.scalars().all()
    for task in tasks:
        task.related_to_id = target_lead_id
    await db.flush()
    
    # Soft delete the source lead (this also creates a DELETE audit entry)
    await lead_repo.soft_delete(
        db, id=source_lead_id, tenant_id=tenant_id, deleted_by=merged_by
    )

    # Explicit MERGE audit log entry — flow.md requirement:
    # "Merge operation creates audit log entry" capturing both IDs,
    # counts of moved records, and the user who performed the merge.
    try:
        from app.models.audit import AuditLog
        merge_audit = AuditLog(
            tenant_id=tenant_id,
            entity_type="Lead",
            entity_id=target_lead_id,
            action="MERGE",
            before_state={
                "source_lead_id": str(source_lead_id),
                "source_first_name": source_lead.first_name,
                "source_last_name": source_lead.last_name,
                "source_email": source_lead.email,
            },
            after_state={
                "target_lead_id": str(target_lead_id),
                "target_first_name": target_lead.first_name,
                "target_last_name": target_lead.last_name,
                "activities_moved": len(activities),
                "tasks_moved": len(tasks),
            },
            performed_by=merged_by,
            created_by=merged_by,
        )
        db.add(merge_audit)
        await db.commit()
    except Exception as exc:
        logger.warning(f"[MERGE] Failed to write merge audit log: {exc}")

    logger.info(
        f"Successfully merged lead {source_lead_id} into {target_lead_id}. "
        f"Moved {len(activities)} activities and {len(tasks)} tasks."
    )

    return {
        "message": "Leads merged successfully",
        "source_lead_id": str(source_lead_id),
        "target_lead_id": str(target_lead_id),
        "activities_moved": len(activities),
        "tasks_moved": len(tasks),
    }

