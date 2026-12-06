from sqlalchemy.orm import Mapped, mapped_column, relationship
from sqlalchemy import String
import enum

from app.db.base import BaseModel


class SubscriptionTier(str, enum.Enum):
    FREE = "free"
    PRO = "pro"
    ENTERPRISE = "enterprise"


class SubscriptionStatus(str, enum.Enum):
    ACTIVE = "active"
    PAST_DUE = "past_due"
    CANCELED = "canceled"
    TRIAL = "trial"


class Tenant(BaseModel):
    __tablename__ = "tenants"

    name: Mapped[str] = mapped_column(String(255), nullable=False)
    domain: Mapped[str | None] = mapped_column(String(255), unique=True, index=True)
    api_key: Mapped[str | None] = mapped_column(String(64), unique=True, index=True)

    # VARCHAR columns — enum types don't exist in the DB (migrations use String).
    # Validation is enforced at the API/schema layer.
    subscription_tier: Mapped[str] = mapped_column(
        String(50), default=SubscriptionTier.FREE.value
    )
    subscription_status: Mapped[str] = mapped_column(
        String(50), default=SubscriptionStatus.TRIAL.value
    )

    users: Mapped[list["User"]] = relationship(
        "User", back_populates="tenant", cascade="all, delete-orphan"
    )
    roles: Mapped[list["Role"]] = relationship(
        "Role", back_populates="tenant", cascade="all, delete-orphan"
    )
