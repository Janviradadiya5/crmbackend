"""Import/Export Service — manages ImportJob lifecycle and CSV processing."""
import asyncio
import uuid
import logging
from typing import List
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from fastapi import HTTPException

from app.db.repository import GenericRepository
from app.models.import_job import ImportJob
from app.schemas.import_export import ImportJobCreate

logger = logging.getLogger(__name__)
import_job_repo = GenericRepository(ImportJob)


async def create_import_job(
    db: AsyncSession,
    tenant_id: uuid.UUID,
    user_id: uuid.UUID,
    data: ImportJobCreate,
) -> ImportJob:
    """
    Create an ImportJob record and immediately run the processing task
    as a background asyncio task (avoids broker/worker connectivity issues).
    """
    job = await import_job_repo.create(
        db,
        obj_in={
            "module": data.module,
            "file_name": data.file_name,
            "storage_path": data.storage_path,
            "field_mapping": data.field_mapping,
            "duplicate_strategy": data.duplicate_strategy,
            "status": "Pending",
            "total_rows": 0,
            "processed_rows": 0,
            "successful_rows": 0,
            "failed_rows": 0,
            "error_log": [],
            "user_id": user_id,
        },
        tenant_id=tenant_id,
        created_by=user_id,
    )

    # Run the import task directly as a background asyncio task.
    # This bypasses the TaskIQ broker so it works reliably regardless of
    # whether the worker process has the task registered or not.
    from app.tasks.imports import process_import_task_direct
    asyncio.create_task(
        process_import_task_direct(str(job.id), str(tenant_id), str(user_id))
    )

    logger.info(f"ImportJob {job.id} created for module={data.module} tenant={tenant_id}")
    return job


async def get_import_jobs(
    db: AsyncSession,
    tenant_id: uuid.UUID,
    skip: int = 0,
    limit: int = 50,
) -> List[ImportJob]:
    """List import jobs for a tenant, newest first."""
    items, _ = await import_job_repo.list(
        db, tenant_id=tenant_id, skip=skip, limit=limit,
        order_by=ImportJob.created_at.desc(),
    )
    return items


async def get_import_job(
    db: AsyncSession,
    tenant_id: uuid.UUID,
    job_id: uuid.UUID,
) -> ImportJob:
    """Get a single import job by ID. Raises 404 if not found."""
    return await import_job_repo.get_or_404(db, id=job_id, tenant_id=tenant_id)
