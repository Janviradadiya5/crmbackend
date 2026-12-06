"""
TaskService — Business logic for Task management.
Composes GenericRepository.
Enforces polymorphic relationship integrity.
"""
import uuid
import logging
from fastapi import HTTPException, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.repository import GenericRepository
from app.models.task import Task
from app.schemas.task import TaskCreate, TaskUpdate
from app.services.user_service import get_user
from app.services.lead_service import get_lead
from app.services.lead_service import create_lead
from app.schemas.lead import LeadCreate
from app.services.customer_service import get_customer
from app.services.deal_service import get_deal

logger = logging.getLogger(__name__)
task_repo = GenericRepository(Task)


async def _validate_polymorphic_relation(
    db: AsyncSession,
    tenant_id: uuid.UUID,
    related_to_type: str | None,
    related_to_id: uuid.UUID | None,
) -> None:
    if not related_to_type and not related_to_id:
        return

    if bool(related_to_type) != bool(related_to_id):
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="Both related_to_type and related_to_id must be provided together.",
        )

    try:
        if related_to_type == "Lead":
            await get_lead(db, lead_id=related_to_id, tenant_id=tenant_id)
        elif related_to_type == "Customer":
            await get_customer(db, customer_id=related_to_id, tenant_id=tenant_id)
        elif related_to_type == "Deal":
            await get_deal(db, deal_id=related_to_id, tenant_id=tenant_id)
        else:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                detail=f"Unsupported related_to_type: {related_to_type}",
            )
    except HTTPException as e:
        # If the underlying service raises a 404, we re-raise it with a clearer message
        if e.status_code == 404:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=f"The related {related_to_type} (ID: {related_to_id}) does not exist.",
            )
        raise e


async def _validate_foreign_keys(
    db: AsyncSession,
    tenant_id: uuid.UUID,
    assigned_to: uuid.UUID | None = None,
    parent_task_id: uuid.UUID | None = None,
) -> None:
    if assigned_to:
        await get_user(db, user_id=assigned_to, tenant_id=tenant_id)
    if parent_task_id:
        await get_task(db, task_id=parent_task_id, tenant_id=tenant_id)


async def create_task(
    db: AsyncSession,
    *,
    data: TaskCreate,
    tenant_id: uuid.UUID,
    created_by: uuid.UUID,
) -> Task:
    # Provide DB-required defaults for legacy-style minimal task creation
    if not getattr(data, "due_date", None):
        from datetime import datetime, timezone

        data.due_date = datetime.now(timezone.utc)

    if not getattr(data, "assigned_to", None):
        data.assigned_to = created_by

    # If no related entity provided, create a lightweight Lead to attach the task to
    if not getattr(data, "related_to_type", None) or not getattr(data, "related_to_id", None):
        lead_in = LeadCreate(first_name="Auto", last_name=f"TaskLead_{created_by}", owner_id=created_by)
        lead = await create_lead(db, data=lead_in, tenant_id=tenant_id, created_by=created_by)
        data.related_to_type = "Lead"
        data.related_to_id = lead.id

    await _validate_foreign_keys(
        db, tenant_id, assigned_to=data.assigned_to, parent_task_id=data.parent_task_id
    )
    await _validate_polymorphic_relation(
        db, tenant_id, data.related_to_type, data.related_to_id
    )

    obj_in = data.model_dump(exclude_unset=True)
    task = await task_repo.create(
        db, obj_in=obj_in, tenant_id=tenant_id, created_by=created_by
    )
    logger.info(f"Task created: {task.id} by {created_by} in tenant {tenant_id}")
    return task


async def list_tasks(
    db: AsyncSession,
    *,
    tenant_id: uuid.UUID,
    skip: int = 0,
    limit: int = 50,
    assigned_to: uuid.UUID | None = None,
    status: str | None = None,
    priority: str | None = None,
    related_to_type: str | None = None,
    related_to_id: uuid.UUID | None = None,
    search: str | None = None,
) -> tuple[list[Task], int]:
    """
    List tasks with optional filters and search.
    Filters: assigned_to, status, priority, related_to_type, related_to_id
    Search: searches across task title
    """
    from sqlalchemy import or_
    
    filters = {}
    if assigned_to:
        filters["assigned_to"] = assigned_to
    if status:
        filters["status"] = status
    if priority:
        filters["priority"] = priority
    if related_to_type:
        filters["related_to_type"] = related_to_type
    if related_to_id:
        filters["related_to_id"] = related_to_id

    # Build search filter if provided
    search_filter = None
    if search:
        search_filter = Task.title.ilike(f"%{search}%")

    # Order by due date ascending so urgent/upcoming tasks are first
    return await task_repo.list(
        db, 
        tenant_id=tenant_id, 
        skip=skip, 
        limit=limit, 
        filters=filters, 
        search_filter=search_filter,
        order_by=Task.due_date.asc()
    )


async def get_task(
    db: AsyncSession,
    *,
    task_id: uuid.UUID,
    tenant_id: uuid.UUID,
) -> Task:
    return await task_repo.get_or_404(db, id=task_id, tenant_id=tenant_id)


async def update_task(
    db: AsyncSession,
    *,
    task_id: uuid.UUID,
    tenant_id: uuid.UUID,
    data: TaskUpdate,
    updated_by: uuid.UUID,
    expected_version: int,
) -> Task:
    # Validate assigned user / parent task if provided
    await _validate_foreign_keys(
        db, tenant_id, assigned_to=data.assigned_to, parent_task_id=data.parent_task_id
    )

    # Validate polymorphic relation if updated
    if data.related_to_type or data.related_to_id:
        existing = await get_task(db, task_id=task_id, tenant_id=tenant_id)
        # Mix the existing and new values for validation
        new_type = data.related_to_type if data.related_to_type is not None else existing.related_to_type
        new_id = data.related_to_id if data.related_to_id is not None else existing.related_to_id
        await _validate_polymorphic_relation(db, tenant_id, new_type, new_id)

    obj_in = data.model_dump(exclude_unset=True)

    # Check if assigned_to is changing
    if data.assigned_to is not None:
        existing = await get_task(db, task_id=task_id, tenant_id=tenant_id)
        if existing.assigned_to != data.assigned_to:
            # Notify the new assignee
            from app.services.notification_service import create_notification
            await create_notification(
                db,
                tenant_id=tenant_id,
                user_id=data.assigned_to,
                type="task_assigned",
                message=f"You have been assigned to a new task: {existing.title}",
                action_url=f"/tasks/{task_id}",
                created_by=updated_by,
            )

    # Check if status is changing to Completed
    old_status = None
    if data.status is not None:
        existing = await get_task(db, task_id=task_id, tenant_id=tenant_id)
        old_status = existing.status

    updated_task = await task_repo.update(
        db,
        id=task_id,
        tenant_id=tenant_id,
        obj_in=obj_in,
        updated_by=updated_by,
        expected_version=expected_version,
    )

    # Fire automation trigger when task is completed
    if data.status == "Completed" and old_status != "Completed":
        try:
            from app.services.automation_service import evaluate_trigger
            await evaluate_trigger(
                db,
                tenant_id=tenant_id,
                trigger_event="task_completed",
                payload={
                    "entity_type": "Task",
                    "entity_id": str(task_id),
                    "task_id": str(task_id),
                    "task_title": updated_task.title,
                    "title": updated_task.title,
                    "assigned_to": str(updated_task.assigned_to) if updated_task.assigned_to else None,
                },
            )
        except Exception as exc:
            logger.warning(f"[AUTOMATION] task_completed trigger failed: {exc}")

    # Fire task_overdue trigger when task is marked overdue
    if data.status == "Overdue" and old_status != "Overdue":
        try:
            from app.services.automation_service import evaluate_trigger
            await evaluate_trigger(
                db,
                tenant_id=tenant_id,
                trigger_event="task_overdue",
                payload={
                    "entity_type": "Task",
                    "entity_id": str(task_id),
                    "task_id": str(task_id),
                    "task_title": updated_task.title,
                    "title": updated_task.title,
                    "task_priority": getattr(updated_task, "priority", "Normal"),
                    "assigned_to": str(updated_task.assigned_to) if updated_task.assigned_to else None,
                    "assignee_name": str(updated_task.assigned_to) if updated_task.assigned_to else "",
                },
            )
        except Exception as exc:
            logger.warning(f"[AUTOMATION] task_overdue trigger failed: {exc}")

    return updated_task


async def delete_task(
    db: AsyncSession,
    *,
    task_id: uuid.UUID,
    tenant_id: uuid.UUID,
    deleted_by: uuid.UUID,
) -> bool:
    return await task_repo.soft_delete(
        db, id=task_id, tenant_id=tenant_id, deleted_by=deleted_by
    )


async def list_subtasks(
    db: AsyncSession,
    *,
    tenant_id: uuid.UUID,
    parent_task_id: uuid.UUID,
    skip: int = 0,
    limit: int = 50,
) -> tuple[list[Task], int]:
    """List all subtasks for a parent task."""
    items, total = await task_repo.list(
        db,
        tenant_id=tenant_id,
        skip=skip,
        limit=limit,
        filters={"parent_task_id": parent_task_id},
        order_by=Task.created_at.asc(),
    )
    return items, total


async def create_subtask(
    db: AsyncSession,
    *,
    parent_task_id: uuid.UUID,
    data: TaskCreate,
    tenant_id: uuid.UUID,
    created_by: uuid.UUID,
) -> Task:
    """Create a subtask under a parent task."""
    # Validate parent task exists
    parent_task = await get_task(db, task_id=parent_task_id, tenant_id=tenant_id)
    
    # Subtasks cannot have their own subtasks (no nesting beyond 1 level)
    if parent_task.parent_task_id is not None:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Cannot create subtask under another subtask (maximum 1 level of nesting)"
        )
    
    # Validate polymorphic relation if provided
    await _validate_polymorphic_relation(
        db, tenant_id, data.related_to_type, data.related_to_id
    )
    
    # Create subtask with parent_task_id set
    # Provide defaults similar to create_task when omitted
    if not getattr(data, "due_date", None):
        from datetime import datetime, timezone

        data.due_date = datetime.now(timezone.utc)

    if not getattr(data, "assigned_to", None):
        data.assigned_to = created_by

    if not getattr(data, "related_to_type", None) or not getattr(data, "related_to_id", None):
        # Inherit parent's relation if present
        if getattr(parent_task, "related_to_type", None) and getattr(parent_task, "related_to_id", None):
            data.related_to_type = parent_task.related_to_type
            data.related_to_id = parent_task.related_to_id
        else:
            # Fallback: create a small lead
            lead_in = LeadCreate(first_name="Auto", last_name=f"SubtaskLead_{created_by}", owner_id=created_by)
            lead = await create_lead(db, data=lead_in, tenant_id=tenant_id, created_by=created_by)
            data.related_to_type = "Lead"
            data.related_to_id = lead.id

    task = await task_repo.create(
        db,
        obj_in={
            "title": data.title,
            "description": data.description,
            "due_date": data.due_date,
            "priority": data.priority,
            "status": data.status,
            "assigned_to": data.assigned_to,
            "related_to_type": data.related_to_type,
            "related_to_id": data.related_to_id,
            "parent_task_id": parent_task_id,
        },
        tenant_id=tenant_id,
        created_by=created_by,
    )
    
    logger.info(f"Subtask created under parent {parent_task_id}: {task.id}")
    return task

