from fastapi import APIRouter, Depends, Query
from sqlalchemy.ext.asyncio import AsyncSession
import uuid

from app.db.session import get_db
from app.api.dependencies.auth import get_current_tenant_id, get_current_role_id
from app.schemas.search import GlobalSearchResponse
from app.services.search_service import global_search
from app.core.responses import ok, ApiResponse

router = APIRouter(prefix="/search", tags=["Global Search"])

@router.get("/", response_model=ApiResponse[GlobalSearchResponse])
async def search(
    q: str = Query(..., min_length=2, description="Search query string"),
    db: AsyncSession = Depends(get_db),
    tenant_id: uuid.UUID = Depends(get_current_tenant_id),
    role_id: uuid.UUID = Depends(get_current_role_id),
):
    """
    Perform a global search across all enabled modules.
    Loads permissions directly from the role row — no lazy-load issues.
    """
    from app.models.role import Role
    from sqlalchemy import select as _sel
    role_result = await db.execute(
        _sel(Role).where(Role.id == role_id, Role.is_deleted == False)
    )
    role = role_result.scalar_one_or_none()
    user_permissions: list[str] = list(role.permissions or []) if role else []

    # Fallback: if permissions list is empty (e.g. admin with no explicit perms),
    # allow all entity reads so search returns results.
    if not user_permissions:
        user_permissions = [
            "leads:read", "customers:read", "deals:read",
            "invoices:read", "tickets:read",
        ]

    result = await global_search(
        db=db,
        tenant_id=tenant_id,
        query=q,
        user_permissions=user_permissions,
    )

    return ok(result.model_dump())
