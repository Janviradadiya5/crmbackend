"""Attachment Service — metadata records for MinIO/Azure Blob files."""
import uuid
import logging
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.repository import GenericRepository
from app.models.attachment import Attachment
from app.schemas.attachment import AttachmentCreate
from app.core.config import settings

logger = logging.getLogger(__name__)
attachment_repo = GenericRepository(Attachment)


async def generate_presigned_upload_url(
    db: AsyncSession,
    *,
    tenant_id: uuid.UUID,
    filename: str,
    content_type: str,
    file_size: int | None = None,
    bucket: str = "attachments",
) -> str:
    """
    Generate a presigned PUT URL for direct browser-to-MinIO upload.
    Valid for 1 hour.

    Uses the internal Minio client for region discovery (localhost:9000 is
    unreachable from inside Docker), then rewrites the host in the returned
    URL to the public endpoint so browsers can use it.
    """
    import datetime
    from fastapi import HTTPException, status
    from app.core.minio_client import get_minio_internal, get_minio_presign, ensure_bucket

    # Validate MIME type
    if content_type not in settings.ALLOWED_MIME_TYPES:
        logger.warning(f"Rejected upload with disallowed MIME type: {content_type}")
        raise HTTPException(
            status_code=status.HTTP_415_UNSUPPORTED_MEDIA_TYPE,
            detail=f"File type '{content_type}' is not allowed. Allowed types: {', '.join(settings.ALLOWED_MIME_TYPES)}"
        )

    # Validate file size if provided
    if file_size is not None:
        max_size_bytes = settings.MAX_FILE_SIZE_MB * 1024 * 1024
        if file_size > max_size_bytes:
            logger.warning(f"Rejected upload with file size {file_size} bytes (max: {max_size_bytes})")
            raise HTTPException(
                status_code=status.HTTP_413_REQUEST_ENTITY_TOO_LARGE,
                detail=f"File size exceeds maximum allowed size of {settings.MAX_FILE_SIZE_MB}MB"
            )

    object_name = f"{tenant_id}/{uuid.uuid4()}/{filename}"

    # Ensure bucket exists via the internal client (can reach minio:9000)
    internal = get_minio_internal()
    ensure_bucket(internal, bucket)

    # Generate presigned PUT URL via the PUBLIC client so the HMAC signature
    # matches the Host header the browser will send.
    presign = get_minio_presign()
    url = presign.presigned_put_object(
        bucket,
        object_name,
        expires=datetime.timedelta(hours=1),
    )

    logger.info(f"Generated presigned upload URL for {object_name} (type: {content_type}, size: {file_size})")
    return url


async def generate_presigned_download_url(
    db: AsyncSession,
    *,
    attachment_id: uuid.UUID,
    tenant_id: uuid.UUID,
) -> str:
    """
    Generate a presigned GET URL for downloading an attachment.
    Valid for 1 hour. Signed with the public endpoint so browsers can open it.
    """
    import datetime
    from app.core.minio_client import get_minio_presign

    attachment = await attachment_repo.get_or_404(db, id=attachment_id, tenant_id=tenant_id)

    bucket, object_name = (
        attachment.storage_path.split("/", 1)
        if "/" in attachment.storage_path
        else ("attachments", attachment.storage_path)
    )

    # URL-decode the object name in case it was stored with %20 etc.
    from urllib.parse import unquote
    object_name = unquote(object_name)

    presign = get_minio_presign()
    url = presign.presigned_get_object(
        bucket,
        object_name,
        expires=datetime.timedelta(hours=1),
    )

    logger.info(f"Generated presigned download URL for attachment {attachment_id}")
    return url


async def create_attachment(
    db: AsyncSession,
    *,
    data: AttachmentCreate,
    tenant_id: uuid.UUID,
    created_by: uuid.UUID,
) -> Attachment:
    return await attachment_repo.create(
        db, obj_in=data, tenant_id=tenant_id, created_by=created_by
    )


async def list_attachments(
    db: AsyncSession,
    *,
    tenant_id: uuid.UUID,
    related_to_type: str | None = None,
    related_to_id: uuid.UUID | None = None,
    skip: int = 0,
    limit: int = 50,
) -> tuple[list[Attachment], int]:
    filters = {}
    if related_to_type:
        filters["related_to_type"] = related_to_type
    if related_to_id:
        filters["related_to_id"] = related_to_id
    return await attachment_repo.list(
        db, tenant_id=tenant_id, skip=skip, limit=limit,
        filters=filters, order_by=Attachment.created_at.desc()
    )


async def delete_attachment(
    db: AsyncSession,
    *,
    attachment_id: uuid.UUID,
    tenant_id: uuid.UUID,
    deleted_by: uuid.UUID,
) -> bool:
    return await attachment_repo.soft_delete(
        db, id=attachment_id, tenant_id=tenant_id, deleted_by=deleted_by
    )
