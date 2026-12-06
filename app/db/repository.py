"""
GenericRepository — The universal CRUD base for all CRM modules.

Design Principles:
- Every query is automatically tenant-scoped. Cross-tenant reads are impossible.
- Soft deletes are enforced by default. Hard deletes are prohibited.
- Optimistic locking is enforced on every update. Stale writes raise 409.
- Audit fields (created_by, updated_by, deleted_by) are always populated.
- Service layers compose this class; they never write raw SQLAlchemy queries.
"""

from __future__ import annotations

import uuid
from datetime import datetime, timezone
from typing import Any, Generic, Type, TypeVar

from fastapi import HTTPException, status
from pydantic import BaseModel as PydanticBaseModel
from sqlalchemy import select, func, and_
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm.exc import StaleDataError

from app.db.base import TenantBaseModel

ModelType = TypeVar("ModelType", bound=TenantBaseModel)


def _safe_snapshot(obj) -> dict | None:
    """
    Safely serialize a SQLAlchemy ORM row to a plain dict for audit logging.
    Uses jsonable_encoder with a RecursionError guard — if the model contains
    circular JSON fields (e.g. automation conditions/actions), we fall back to
    a str() representation rather than crashing.
    
    Excludes sensitive backend fields (UUIDs, timestamps, etc.) from the snapshot
    to prevent exposing internal data in the audit logs.
    """
    try:
        from fastapi.encoders import jsonable_encoder
        
        # Exclude sensitive backend fields from audit snapshots
        excluded_fields = {
            'id', 'tenant_id', 'created_by', 'updated_by', 'deleted_by',
            'created_at', 'updated_at', 'deleted_at', 'version', 'is_deleted'
        }
        
        columns_to_serialize = [
            c.key for c in obj.__table__.columns 
            if c.key not in excluded_fields
        ]
        
        return jsonable_encoder(
            {c.key: getattr(obj, c.key) for c in obj.__table__.columns if c.key in columns_to_serialize},
            exclude_none=False,
        )
    except (RecursionError, Exception):
        # Fallback: plain Python repr — still useful for auditing
        try:
            excluded_fields = {
                'id', 'tenant_id', 'created_by', 'updated_by', 'deleted_by',
                'created_at', 'updated_at', 'deleted_at', 'version', 'is_deleted'
            }
            columns_to_serialize = [
                c.key for c in obj.__table__.columns 
                if c.key not in excluded_fields
            ]
            return {c.key: str(getattr(obj, c.key)) for c in obj.__table__.columns if c.key in columns_to_serialize}
        except Exception:
            return {"_error": "snapshot_failed"}


class GenericRepository(Generic[ModelType]):
    """
    Async SQLAlchemy repository providing full tenant-isolated CRUD.
    All public methods require tenant_id — cross-tenant access is structurally impossible.
    """

    def __init__(self, model: Type[ModelType]):
        self.model = model

    # ─────────────────────────────────────────────
    # READ
    # ─────────────────────────────────────────────

    async def get(
        self,
        db: AsyncSession,
        *,
        id: uuid.UUID,
        tenant_id: uuid.UUID,
    ) -> ModelType | None:
        result = await db.execute(
            select(self.model).where(
                and_(
                    self.model.id == id,
                    self.model.tenant_id == tenant_id,
                    self.model.is_deleted == False,
                )
            )
        )
        return result.scalar_one_or_none()

    async def get_or_404(
        self,
        db: AsyncSession,
        *,
        id: uuid.UUID,
        tenant_id: uuid.UUID,
    ) -> ModelType:
        obj = await self.get(db, id=id, tenant_id=tenant_id)
        if obj is None:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail=f"{self.model.__name__} not found.",
            )
        return obj

    async def list(
        self,
        db: AsyncSession,
        *,
        tenant_id: uuid.UUID,
        skip: int = 0,
        limit: int = 50,
        filters: dict[str, Any] | None = None,
        order_by: Any = None,
        search_filter: Any = None,
    ) -> tuple[list[ModelType], int]:
        base_conditions = [
            self.model.tenant_id == tenant_id,
            self.model.is_deleted == False,
        ]

        if filters:
            for field, value in filters.items():
                if value is not None:
                    # Handle special filter operators like __neq (not equal)
                    if field.endswith("__neq"):
                        field_name = field[:-5]  # Remove __neq suffix
                        if hasattr(self.model, field_name):
                            base_conditions.append(getattr(self.model, field_name) != value)
                    elif hasattr(self.model, field):
                        base_conditions.append(getattr(self.model, field) == value)

        if search_filter is not None:
            base_conditions.append(search_filter)

        where_clause = and_(*base_conditions)

        count_result = await db.execute(
            select(func.count()).select_from(self.model).where(where_clause)
        )
        total = count_result.scalar_one()

        query = select(self.model).where(where_clause).offset(skip).limit(limit)
        if order_by is not None:
            query = query.order_by(order_by)
        else:
            query = query.order_by(self.model.created_at.desc())

        data_result = await db.execute(query)
        items = list(data_result.scalars().all())

        return items, total

    # ─────────────────────────────────────────────
    # CREATE
    # ─────────────────────────────────────────────

    async def create(
        self,
        db: AsyncSession,
        *,
        obj_in: PydanticBaseModel | dict[str, Any],
        tenant_id: uuid.UUID,
        created_by: uuid.UUID,
    ) -> ModelType:
        if isinstance(obj_in, PydanticBaseModel):
            data = obj_in.model_dump(exclude_unset=True)
        else:
            data = dict(obj_in)

        data.pop("tenant_id", None)
        # Ensure non-nullable scalar columns have sensible defaults when omitted
        from sqlalchemy import String, Integer, Boolean, DateTime, Date, Numeric
        from datetime import datetime, date, timezone

        for col in self.model.__table__.columns:
            name = col.key
            if name in data:
                continue
            if name in ("id", "tenant_id", "created_by", "created_at", "updated_at", "version", "is_deleted"):
                continue
            if not col.nullable:
                # If the column has a SQLAlchemy/default factory, don't override it
                if col.default is not None:
                    continue
                col_type = col.type
                try:
                    if isinstance(col_type, String):
                        data[name] = ""
                    elif isinstance(col_type, Integer):
                        data[name] = 0
                    elif isinstance(col_type, Boolean):
                        data[name] = False
                    elif isinstance(col_type, (DateTime, Date)):
                        # Use timezone-aware now for DateTime, date.today for Date
                        if isinstance(col_type, DateTime):
                            data[name] = datetime.now(timezone.utc)
                        else:
                            data[name] = date.today()
                    elif isinstance(col_type, Numeric):
                        data[name] = 0
                except Exception:
                    # If we can't infer a default, skip and let DB raise if necessary
                    pass

        db_obj = self.model(
            **data,
            tenant_id=tenant_id,
            created_by=created_by,
        )
        db.add(db_obj)
        await db.flush()

        if self.model.__name__ != "AuditLog":
            from app.models.audit import AuditLog
            audit = AuditLog(
                tenant_id=tenant_id,
                entity_type=self.model.__name__,
                entity_id=db_obj.id,
                action="CREATE",
                before_state=None,
                after_state=_safe_snapshot(db_obj),
                performed_by=created_by,
                created_by=created_by,
            )
            db.add(audit)

        try:
            await db.commit()
            await db.refresh(db_obj)
        except Exception as exc:
            await db.rollback()
            raise exc
        return db_obj

    # ─────────────────────────────────────────────
    # UPDATE
    # ─────────────────────────────────────────────

    async def update(
        self,
        db: AsyncSession,
        *,
        id: uuid.UUID,
        tenant_id: uuid.UUID,
        obj_in: PydanticBaseModel | dict[str, Any],
        updated_by: uuid.UUID,
        expected_version: int | None = None,
        skip_version_check: bool = False,
    ) -> ModelType:
        db_obj = await self.get_or_404(db, id=id, tenant_id=tenant_id)

        if not skip_version_check and expected_version is not None and db_obj.version != expected_version:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail=(
                    f"Conflict: record modified by another user. "
                    f"Expected version {expected_version}, found {db_obj.version}. "
                    "Please refresh and retry."
                ),
            )

        if isinstance(obj_in, PydanticBaseModel):
            update_data = obj_in.model_dump(exclude_unset=True)
        else:
            update_data = dict(obj_in)

        for forbidden in ("id", "tenant_id", "created_by", "created_at", "is_deleted", "version"):
            update_data.pop(forbidden, None)

        update_data["updated_by"] = updated_by
        update_data["updated_at"] = datetime.now(timezone.utc)
        update_data["version"] = db_obj.version + 1

        before_state = _safe_snapshot(db_obj) if self.model.__name__ != "AuditLog" else None

        for field, value in update_data.items():
            setattr(db_obj, field, value)

        if self.model.__name__ != "AuditLog":
            from app.models.audit import AuditLog
            audit = AuditLog(
                tenant_id=tenant_id,
                entity_type=self.model.__name__,
                entity_id=db_obj.id,
                action="UPDATE",
                before_state=before_state,
                after_state=_safe_snapshot(db_obj),
                performed_by=updated_by,
                created_by=updated_by,
            )
            db.add(audit)

        try:
            await db.commit()
            await db.refresh(db_obj)
        except StaleDataError:
            await db.rollback()
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="Concurrent update conflict detected. Please refresh and retry.",
            )
        except Exception as exc:
            await db.rollback()
            raise exc

        return db_obj

    # ─────────────────────────────────────────────
    # SOFT DELETE
    # ─────────────────────────────────────────────

    async def soft_delete(
        self,
        db: AsyncSession,
        *,
        id: uuid.UUID,
        tenant_id: uuid.UUID,
        deleted_by: uuid.UUID,
    ) -> bool:
        db_obj = await self.get_or_404(db, id=id, tenant_id=tenant_id)

        before_state = _safe_snapshot(db_obj) if self.model.__name__ != "AuditLog" else None

        db_obj.is_deleted = True
        db_obj.deleted_at = datetime.now(timezone.utc)
        db_obj.deleted_by = deleted_by

        if self.model.__name__ != "AuditLog":
            from app.models.audit import AuditLog
            audit = AuditLog(
                tenant_id=tenant_id,
                entity_type=self.model.__name__,
                entity_id=db_obj.id,
                action="DELETE",
                before_state=before_state,
                after_state=_safe_snapshot(db_obj),
                performed_by=deleted_by,
                created_by=deleted_by,
            )
            db.add(audit)

        try:
            await db.commit()
        except Exception as exc:
            await db.rollback()
            raise exc

        return True

    # ─────────────────────────────────────────────
    # EXISTS
    # ─────────────────────────────────────────────

    async def exists(
        self,
        db: AsyncSession,
        *,
        tenant_id: uuid.UUID,
        filters: dict[str, Any],
    ) -> bool:
        conditions = [
            self.model.tenant_id == tenant_id,
            self.model.is_deleted == False,
        ]
        for field, value in filters.items():
            if hasattr(self.model, field):
                conditions.append(getattr(self.model, field) == value)

        result = await db.execute(
            select(func.count()).select_from(self.model).where(and_(*conditions))
        )
        return result.scalar_one() > 0
