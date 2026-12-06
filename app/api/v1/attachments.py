from fastapi import APIRouter, Depends, Query, status
from fastapi.responses import StreamingResponse
from sqlalchemy.ext.asyncio import AsyncSession
import uuid

from app.db.session import get_db
from app.api.dependencies.auth import get_current_user_id, get_current_tenant_id, RoleChecker
from app.schemas.attachment import AttachmentCreate, AttachmentResponse
from app.services import attachment_service
from app.core.responses import ok, paginated
from app.core.config import settings

router = APIRouter(prefix="/attachments", tags=["Attachments"])

_read  = Depends(RoleChecker(["attachments:read"]))
_write = Depends(RoleChecker(["attachments:write"]))
_del   = Depends(RoleChecker(["attachments:delete"]))


@router.get("/")
async def list_attachments(
    skip: int = Query(0, ge=0),
    limit: int = Query(50, ge=1, le=200),
    related_to_type: str | None = None,
    related_to_id: uuid.UUID | None = None,
    db: AsyncSession = Depends(get_db),
    tenant_id: uuid.UUID = Depends(get_current_tenant_id),
    _: None = _read,
):
    """List attachments, optionally filtered by entity."""
    items, total = await attachment_service.list_attachments(
        db, tenant_id=tenant_id, skip=skip, limit=limit,
        related_to_type=related_to_type, related_to_id=related_to_id,
    )
    return paginated(
        [AttachmentResponse.model_validate(a).model_dump() for a in items],
        total=total, skip=skip, limit=limit,
    )


@router.post("/presigned-upload", response_model=dict)
async def get_presigned_upload_url(
    filename: str,
    content_type: str,
    db: AsyncSession = Depends(get_db),
    tenant_id: uuid.UUID = Depends(get_current_tenant_id),
    _: None = _write,
):
    """
    Generate a presigned URL for direct upload to MinIO.
    Client uploads directly to MinIO, then calls POST /attachments to register metadata.
    """
    upload_url = await attachment_service.generate_presigned_upload_url(
        db, tenant_id=tenant_id, filename=filename, content_type=content_type
    )
    # Derive the object_name from the presigned URL path so the client can register it
    from urllib.parse import urlparse, unquote
    parsed = urlparse(upload_url)
    object_name = unquote(parsed.path.lstrip("/"))
    # Strip the bucket prefix if it was included in the path (path-style URLs: /bucket/key)
    # The object_name stored in DB should be bucket/key so download can split correctly
    return ok({"upload_url": upload_url, "object_name": object_name}, "Presigned upload URL generated")


@router.post("/", status_code=status.HTTP_201_CREATED)
async def register_attachment(
    payload: AttachmentCreate,
    db: AsyncSession = Depends(get_db),
    tenant_id: uuid.UUID = Depends(get_current_tenant_id),
    user_id: uuid.UUID = Depends(get_current_user_id),
    _: None = _write,
):
    """
    Register an attachment metadata record after the file has been
    uploaded directly to MinIO/Azure Blob Storage via presigned URL.
    """
    attachment = await attachment_service.create_attachment(
        db, data=payload, tenant_id=tenant_id, created_by=user_id
    )
    return ok(AttachmentResponse.model_validate(attachment).model_dump(), "Attachment registered.")


@router.get("/{attachment_id}/download", response_model=dict)
async def get_presigned_download_url(
    attachment_id: uuid.UUID,
    db: AsyncSession = Depends(get_db),
    tenant_id: uuid.UUID = Depends(get_current_tenant_id),
    _: None = _read,
):
    """
    Generate a presigned URL for downloading an attachment from MinIO.
    URL is valid for 1 hour.
    """
    download_url = await attachment_service.generate_presigned_download_url(
        db, attachment_id=attachment_id, tenant_id=tenant_id
    )
    return ok({"download_url": download_url}, "Presigned download URL generated")


@router.delete("/{attachment_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_attachment(
    attachment_id: uuid.UUID,
    db: AsyncSession = Depends(get_db),
    tenant_id: uuid.UUID = Depends(get_current_tenant_id),
    user_id: uuid.UUID = Depends(get_current_user_id),
    _: None = _del,
):
    """Soft-delete an attachment record."""
    await attachment_service.delete_attachment(
        db, attachment_id=attachment_id, tenant_id=tenant_id, deleted_by=user_id
    )


@router.get("/bulk-download")
async def bulk_download_attachments(
    ids: str = Query(..., description="Comma-separated attachment IDs"),
    db: AsyncSession = Depends(get_db),
    tenant_id: uuid.UUID = Depends(get_current_tenant_id),
    _: None = _read,
):
    """
    Download multiple attachments as a single ZIP file.
    Accepts comma-separated attachment IDs as query parameter.
    """
    import zipfile
    import io
    from fastapi import HTTPException, status
    
    # Parse IDs
    try:
        attachment_ids = [uuid.UUID(id_str.strip()) for id_str in ids.split(",")]
    except ValueError:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Invalid attachment IDs format"
        )
    
    if len(attachment_ids) > 50:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Cannot download more than 50 files at once"
        )
    
    # Fetch attachments
    from app.models.attachment import Attachment
    from sqlalchemy import select
    
    result = await db.execute(
        select(Attachment).where(
            Attachment.id.in_(attachment_ids),
            Attachment.tenant_id == tenant_id,
            Attachment.is_deleted == False
        )
    )
    attachments = result.scalars().all()
    
    if not attachments:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="No valid attachments found"
        )
    
    # Create ZIP file in memory
    zip_buffer = io.BytesIO()

    from app.core.minio_client import get_minio_internal
    from urllib.parse import unquote
    minio_client = get_minio_internal()

    with zipfile.ZipFile(zip_buffer, 'w', zipfile.ZIP_DEFLATED) as zip_file:
        for attachment in attachments:
            try:
                bucket, object_name = attachment.storage_path.split("/", 1) if "/" in attachment.storage_path else ("attachments", attachment.storage_path)
                object_name = unquote(object_name)  # decode %20 etc
                data = minio_client.get_object(bucket, object_name)
                file_data = data.read()
                data.close()
                zip_file.writestr(attachment.file_name, file_data)
            except Exception as e:
                logger.warning(f"Skipping attachment {attachment.id} in ZIP: {e}")
                continue
    
    zip_buffer.seek(0)
    
    return StreamingResponse(
        io.BytesIO(zip_buffer.getvalue()),
        media_type="application/zip",
        headers={
            "Content-Disposition": "attachment; filename=attachments.zip"
        }
    )
