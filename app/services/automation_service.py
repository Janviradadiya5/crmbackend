"""
AutomationService — CRUD for automation rules + trigger evaluation engine.
"""
import uuid
import logging
from typing import Any
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.repository import GenericRepository
from app.models.automation import AutomationRule
from app.models.dlq import DeadLetterJob
from app.schemas.automation import AutomationRuleCreate, AutomationRuleUpdate

logger = logging.getLogger(__name__)
rule_repo = GenericRepository(AutomationRule)
dlq_repo = GenericRepository(DeadLetterJob)


async def create_rule(
    db: AsyncSession,
    *,
    data: AutomationRuleCreate,
    tenant_id: uuid.UUID,
    created_by: uuid.UUID,
) -> AutomationRule:
    rule = await rule_repo.create(
        db,
        obj_in={
            "name": data.name,
            "trigger_event": data.trigger_event,
            "conditions": data.conditions,
            "actions": data.actions,
            "is_active": data.is_active,
        },
        tenant_id=tenant_id,
        created_by=created_by,
    )
    logger.info(f"AutomationRule '{data.name}' created by {created_by} in tenant {tenant_id}")
    return rule


async def list_rules(
    db: AsyncSession,
    *,
    tenant_id: uuid.UUID,
    skip: int = 0,
    limit: int = 50,
) -> tuple[list[AutomationRule], int]:
    return await rule_repo.list(db, tenant_id=tenant_id, skip=skip, limit=limit)


async def get_rule(
    db: AsyncSession,
    *,
    rule_id: uuid.UUID,
    tenant_id: uuid.UUID,
) -> AutomationRule:
    return await rule_repo.get_or_404(db, id=rule_id, tenant_id=tenant_id)


async def update_rule(
    db: AsyncSession,
    *,
    rule_id: uuid.UUID,
    tenant_id: uuid.UUID,
    data: AutomationRuleUpdate,
    updated_by: uuid.UUID,
) -> AutomationRule:
    obj_in = data.model_dump(exclude_unset=True, exclude={"expected_version"})
    return await rule_repo.update(
        db,
        id=rule_id,
        tenant_id=tenant_id,
        obj_in=obj_in,
        updated_by=updated_by,
        expected_version=data.expected_version,
    )


async def delete_rule(
    db: AsyncSession,
    *,
    rule_id: uuid.UUID,
    tenant_id: uuid.UUID,
    deleted_by: uuid.UUID,
) -> None:
    await rule_repo.soft_delete(db, id=rule_id, tenant_id=tenant_id, deleted_by=deleted_by)


async def list_dlq(
    db: AsyncSession,
    *,
    tenant_id: uuid.UUID,
    skip: int = 0,
    limit: int = 50,
) -> tuple[list[DeadLetterJob], int]:
    return await dlq_repo.list(db, tenant_id=tenant_id, skip=skip, limit=limit)


async def evaluate_trigger(
    db: AsyncSession,
    *,
    tenant_id: uuid.UUID,
    trigger_event: str,
    payload: dict[str, Any],
) -> None:
    """
    Finds all active automation rules for this tenant + trigger_event,
    then enqueues the automation dispatcher task for each match.
    """
    result = await db.execute(
        select(AutomationRule).where(
            AutomationRule.tenant_id == tenant_id,
            AutomationRule.trigger_event == trigger_event,
            AutomationRule.is_active == True,
            AutomationRule.is_deleted == False,
        )
    )
    rules = result.scalars().all()

    if not rules:
        return

    from app.tasks.automations import execute_automation_task_direct
    import asyncio

    for rule in rules:
        logger.info(
            f"[AUTOMATION] Triggering rule='{rule.name}' "
            f"event={trigger_event} tenant={tenant_id}"
        )
        # Use asyncio.create_task to run in background within the API event loop.
        # This bypasses the broken TaskIQ broker dispatch.
        asyncio.create_task(
            execute_automation_task_direct(
                rule_id=str(rule.id),
                trigger_payload=payload,
                tenant_id=str(tenant_id),
            )
        )
