"""
Attachment Model
Tracks file metadata for files stored in MinIO/Azure Blob Storage.
Polymorphic via related_to_type + related_to_id (no hard FK).
"""
import uuid
from sqlalchemy import String, Integer
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import TenantBaseModel


class Attachment(TenantBaseModel):
    __tablename__ = "attachments"

    file_name: Mapped[str] = mapped_column(String)
    file_size: Mapped[int | None] = mapped_column(Integer, nullable=True)  # bytes
    mime_type: Mapped[str | None] = mapped_column(String, nullable=True)

    # Path in MinIO / Azure Blob Storage
    storage_path: Mapped[str] = mapped_column(String)

    # Polymorphic relationship — Lead, Customer, Deal, Ticket, Invoice, Contact
    related_to_type: Mapped[str] = mapped_column(String, index=True)
    related_to_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), index=True)
