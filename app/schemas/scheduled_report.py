from pydantic import BaseModel, ConfigDict, field_validator
from datetime import datetime
import uuid
from typing import Literal

REPORT_TYPES = Literal["dashboard", "sales", "leads", "support", "finance"]
FREQUENCY_TYPES = Literal["daily", "weekly", "monthly"]


class ScheduledReportCreate(BaseModel):
    name: str
    report_type: REPORT_TYPES
    frequency: FREQUENCY_TYPES
    recipients: list[str]

    @field_validator("recipients")
    @classmethod
    def validate_recipients(cls, v: list[str]) -> list[str]:
        if not v:
            raise ValueError("At least one recipient email is required.")
        return [email.strip().lower() for email in v if email.strip()]


class ScheduledReportUpdate(BaseModel):
    name: str | None = None
    report_type: REPORT_TYPES | None = None
    frequency: FREQUENCY_TYPES | None = None
    recipients: list[str] | None = None
    is_active: bool | None = None

    @field_validator("recipients")
    @classmethod
    def validate_recipients(cls, v: list[str] | None) -> list[str] | None:
        if v is not None and not v:
            raise ValueError("Recipients list cannot be empty.")
        if v:
            return [email.strip().lower() for email in v if email.strip()]
        return v


class ScheduledReportResponse(BaseModel):
    id: uuid.UUID
    name: str
    report_type: str
    frequency: str
    recipients: list[str]
    next_run_at: datetime | None
    last_sent_at: datetime | None
    is_active: bool
    created_at: datetime
    updated_at: datetime
    version: int

    model_config = ConfigDict(from_attributes=True)

    @classmethod
    def model_validate(cls, obj, *args, **kwargs):  # type: ignore[override]
        """Convert model fields to response schema."""
        # Build recipients list from comma-separated 'recipients' column or legacy recipient_email
        recipients_raw = getattr(obj, "recipients", "") or ""
        if recipients_raw:
            recipients = [e.strip() for e in recipients_raw.split(",") if e.strip()]
        else:
            legacy = getattr(obj, "recipient_email", None)
            recipients = [legacy] if legacy else []

        # Map schedule column → frequency field
        schedule = getattr(obj, "schedule", None) or getattr(obj, "frequency", "weekly")

        # next_run_at maps from next_send_at on the model
        next_run_at = getattr(obj, "next_send_at", None)

        data = {
            "id": obj.id,
            "name": getattr(obj, "name", ""),
            "report_type": obj.report_type,
            "frequency": schedule,
            "recipients": recipients,
            "next_run_at": next_run_at,
            "last_sent_at": obj.last_sent_at,
            "is_active": getattr(obj, "is_active", True),
            "created_at": obj.created_at,
            "updated_at": obj.updated_at,
            "version": obj.version,
        }
        return super().model_validate(data, *args, **kwargs)
