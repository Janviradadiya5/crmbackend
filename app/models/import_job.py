import uuid
from sqlalchemy import String, Integer, JSON, ForeignKey
from sqlalchemy.dialects.postgresql import UUID, JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import TenantBaseModel

class ImportJob(TenantBaseModel):
    __tablename__ = "import_jobs"

    module: Mapped[str] = mapped_column(String, index=True) # e.g. "leads", "customers"
    
    # Uploaded file info
    file_name: Mapped[str] = mapped_column(String)
    storage_path: Mapped[str] = mapped_column(String)
    
    # Status: Pending, Processing, Completed, Failed
    status: Mapped[str] = mapped_column(String, default="Pending", index=True)
    
    # Progress
    total_rows: Mapped[int] = mapped_column(Integer, default=0)
    processed_rows: Mapped[int] = mapped_column(Integer, default=0)
    successful_rows: Mapped[int] = mapped_column(Integer, default=0)
    failed_rows: Mapped[int] = mapped_column(Integer, default=0)
    
    # Error log: list of objects like {"row": 2, "error": "Invalid email"}
    error_log: Mapped[list] = mapped_column(JSONB, default=[])
    
    # Mapping configuration from frontend
    field_mapping: Mapped[dict] = mapped_column(JSONB, default={})
    
    # Strategy: skip, overwrite
    duplicate_strategy: Mapped[str] = mapped_column(String, default="skip")
    
    user_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("users.id"))
