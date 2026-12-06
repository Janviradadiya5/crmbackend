import uuid
from typing import Dict, Any, List, Optional
from pydantic import BaseModel, ConfigDict
from datetime import datetime

class ImportJobCreate(BaseModel):
    module: str
    file_name: str
    storage_path: str
    field_mapping: Dict[str, str]
    duplicate_strategy: str = "skip"

class ImportJobResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: uuid.UUID
    module: str
    file_name: str
    status: str
    total_rows: int
    processed_rows: int
    successful_rows: int
    failed_rows: int
    error_log: List[Dict[str, Any]]
    created_at: datetime
    updated_at: datetime

class BulkActionRequest(BaseModel):
    ids: List[uuid.UUID]
    action: str  # delete, assign
    target_id: Optional[uuid.UUID] = None    # Used for "assign" — target user ID
    update_data: Optional[Dict[str, Any]] = None
