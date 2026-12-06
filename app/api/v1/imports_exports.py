from fastapi import APIRouter, Depends, Query, status, HTTPException, Request
from fastapi.responses import StreamingResponse
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select, update
import uuid
import io
import csv
from datetime import datetime, timezone

from app.db.session import get_db
from app.api.dependencies.auth import get_current_tenant_id, get_current_user_id, RoleChecker
from app.schemas.import_export import ImportJobCreate, ImportJobResponse, BulkActionRequest
from app.services import import_export_service
from app.services import attachment_service
from app.core.responses import ok, ApiResponse
from app.core.rate_limit import limiter, RateLimits

router = APIRouter(prefix="/imports", tags=["Imports & Exports"])

_read  = Depends(RoleChecker(["imports:read"]))
_write = Depends(RoleChecker(["imports:write"]))

@router.post("/job", response_model=ApiResponse[ImportJobResponse], status_code=status.HTTP_201_CREATED)
async def create_import_job(
    payload: ImportJobCreate,
    db: AsyncSession = Depends(get_db),
    tenant_id: uuid.UUID = Depends(get_current_tenant_id),
    user_id: uuid.UUID = Depends(get_current_user_id),
    _: None = _write,
):
    """Start a background import job."""
    job = await import_export_service.create_import_job(db, tenant_id, user_id, payload)
    return ok(ImportJobResponse.model_validate(job).model_dump(), "Import job started")


@router.post("/presigned-upload", response_model=dict)
async def get_presigned_upload_for_import(
    filename: str,
    content_type: str,
    db: AsyncSession = Depends(get_db),
    tenant_id: uuid.UUID = Depends(get_current_tenant_id),
    _: None = _write,
):
    """
    Generate a presigned upload URL specifically for import files.
    Files uploaded here are stored in the `crm-uploads` bucket and can be
    consumed by the import background worker.
    """
    upload_url = await attachment_service.generate_presigned_upload_url(
        db, tenant_id=tenant_id, filename=filename, content_type=content_type, bucket="crm-uploads"
    )
    from urllib.parse import urlparse
    parsed = urlparse(upload_url)
    raw_path = parsed.path.lstrip("/")
    # If the presigned path includes the bucket prefix (e.g. "crm-uploads/..."), strip it
    if raw_path.startswith("crm-uploads/"):
        object_name = raw_path.split("/", 1)[1]
    else:
        object_name = raw_path
    return ok({"upload_url": upload_url, "object_name": object_name}, "Presigned upload URL generated for import")

@router.get("/job", response_model=ApiResponse[list[ImportJobResponse]])
async def list_import_jobs(
    skip: int = Query(0, ge=0),
    limit: int = Query(50, ge=1, le=200),
    db: AsyncSession = Depends(get_db),
    tenant_id: uuid.UUID = Depends(get_current_tenant_id),
    _: None = _read,
):
    """List recent import jobs."""
    jobs = await import_export_service.get_import_jobs(db, tenant_id, skip=skip, limit=limit)
    return ok([ImportJobResponse.model_validate(j).model_dump() for j in jobs])


@router.get("/job/{job_id}", response_model=ApiResponse[ImportJobResponse])
async def get_import_job(
    job_id: uuid.UUID,
    db: AsyncSession = Depends(get_db),
    tenant_id: uuid.UUID = Depends(get_current_tenant_id),
    _: None = _read,
):
    """Get a specific import job by ID (to check progress and errors)."""
    job = await import_export_service.get_import_job(db, tenant_id, job_id)
    return ok(ImportJobResponse.model_validate(job).model_dump())


@router.get("/job/{job_id}/failed-rows.csv")
async def download_failed_rows(
    job_id: uuid.UUID,
    db: AsyncSession = Depends(get_db),
    tenant_id: uuid.UUID = Depends(get_current_tenant_id),
    _: None = _read,
):
    """
    Stream failed rows from an import job as a downloadable CSV.

    Each row in the CSV corresponds to one entry in import_job.error_log:
      row_number, field, value, error_message

    Useful for correcting data errors and re-uploading only the failed rows.
    Returns 200 with an empty CSV (header only) if there are no failures.
    """
    job = await import_export_service.get_import_job(db, tenant_id, job_id)

    stream = io.StringIO()
    writer = csv.writer(stream)

    # Header row
    writer.writerow(["row_number", "field", "value", "error_message"])

    error_log = job.error_log or []
    for entry in error_log:
        # Each entry may have different shapes depending on the import module.
        # Normalise: prefer explicit fields, fall back to stringifying the whole entry.
        row_number = entry.get("row") or entry.get("row_number") or ""
        field = entry.get("field") or ""
        value = entry.get("value") or ""
        error_msg = entry.get("error") or entry.get("error_message") or str(entry)
        writer.writerow([row_number, field, value, error_msg])

    stream.seek(0)
    filename = f"import_{job_id}_failed_rows.csv"
    return StreamingResponse(
        iter([stream.getvalue()]),
        media_type="text/csv",
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )

@router.get("/export/{module}")
@limiter.limit(RateLimits.EXPORT)
async def export_data(
    request: Request,
    module: str,
    db: AsyncSession = Depends(get_db),
    tenant_id: uuid.UUID = Depends(get_current_tenant_id),
    _: None = _read,
):
    """Export module data as CSV (Streaming)."""
    # Real implementation with database queries
    from app.models.lead import Lead
    from app.models.customer import Customer
    from app.models.company import Company
    from app.models.deal import Deal
    
    stream = io.StringIO()
    writer = csv.writer(stream)
    
    # Map modules to their models and fields
    module_config = {
        "leads": (Lead, ["id", "first_name", "last_name", "email", "phone", "company_name", "title", "source", "status", "score", "owner_id", "created_at", "updated_at"]),
        "customers": (Customer, ["id", "name", "email", "phone", "created_at"]),
        "companies": (Company, ["id", "name", "industry", "website", "created_at"]),
        "deals": (Deal, ["id", "name", "amount", "stage", "created_at"]),
    }
    
    if module not in module_config:
        raise HTTPException(status_code=400, detail=f"Module '{module}' not supported for export")
    
    model, fields = module_config[module]
    writer.writerow(fields)
    
    result = await db.execute(
        select(model).where(
            model.tenant_id == tenant_id,
            model.is_deleted == False
        )
    )
    items = result.scalars().all()
    
    for item in items:
        row = [str(getattr(item, field, "")) for field in fields]
        writer.writerow(row)
    
    response = StreamingResponse(iter([stream.getvalue()]), media_type="text/csv")
    response.headers["Content-Disposition"] = f"attachment; filename={module}_export.csv"
    return response

@router.post("/bulk-actions/{module}", response_model=ApiResponse[dict])
async def perform_bulk_action(
    module: str,
    payload: BulkActionRequest,
    db: AsyncSession = Depends(get_db),
    tenant_id: uuid.UUID = Depends(get_current_tenant_id),
    user_id: uuid.UUID = Depends(get_current_user_id),
    _: None = _write,
):
    """Perform a bulk action (e.g. assign, delete) on multiple records."""
    from app.models.lead import Lead
    from app.models.customer import Customer
    from app.models.company import Company
    from app.models.deal import Deal
    
    # Map modules to their models
    module_models = {
        "leads": Lead,
        "customers": Customer,
        "companies": Company,
        "deals": Deal,
    }
    
    if module not in module_models:
        raise HTTPException(status_code=400, detail=f"Module '{module}' not supported for bulk actions")
    
    model = module_models[module]
    affected_rows = 0
    
    if payload.action == "delete":
        # Soft delete
        stmt = update(model).where(
            model.id.in_(payload.ids),
            model.tenant_id == tenant_id,
            model.is_deleted == False
        ).values(
            is_deleted=True,
            deleted_at=datetime.now(timezone.utc),
            deleted_by=user_id
        )
        result = await db.execute(stmt)
        affected_rows = result.rowcount
    elif payload.action == "assign":
        # Assign to a user (if model has owner_id field)
        if not hasattr(model, "owner_id"):
            raise HTTPException(status_code=400, detail=f"Module '{module}' does not support assignment")
        stmt = update(model).where(
            model.id.in_(payload.ids),
            model.tenant_id == tenant_id,
            model.is_deleted == False
        ).values(
            owner_id=payload.target_id,
            updated_by=user_id,
            updated_at=datetime.now(timezone.utc)
        )
        result = await db.execute(stmt)
        affected_rows = result.rowcount
    else:
        raise HTTPException(status_code=400, detail=f"Action '{payload.action}' not supported")
    
    await db.commit()
    return ok({"affected_rows": affected_rows}, f"Bulk action '{payload.action}' completed")
