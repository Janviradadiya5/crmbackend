from app.core.responses import ok, paginated, ApiResponse, ApiListResponse
from fastapi import APIRouter, Depends, Query, status
from sqlalchemy.ext.asyncio import AsyncSession
import uuid

from app.db.session import get_db
from app.api.dependencies.auth import get_current_user_id, get_current_tenant_id, RoleChecker
from app.schemas.ticket import (
    TicketCreate, TicketUpdate, TicketResponse, TicketListResponse,
    TicketReplyCreate, TicketReplyResponse, TICKET_STATUSES, TICKET_PRIORITIES
)
from app.schemas.canned_response import CannedResponseCreate, CannedResponseUpdate, CannedResponseResponse
from app.services import ticket_service, canned_response_service

router = APIRouter(prefix="/tickets", tags=["Support Tickets"])

_read  = Depends(RoleChecker(["tickets:read"]))
_write = Depends(RoleChecker(["tickets:write"]))


# ── Canned Responses (MUST come before /{ticket_id} to avoid route shadowing) ──

@router.get("/canned-responses")
async def list_canned_responses(
    category: str | None = Query(None, description="Filter by category"),
    skip: int = Query(0, ge=0),
    limit: int = Query(50, ge=1, le=200),
    db: AsyncSession = Depends(get_db),
    tenant_id: uuid.UUID = Depends(get_current_tenant_id),
    _: None = _read,
):
    """List all canned responses for the tenant."""
    responses, total = await canned_response_service.list_canned_responses(
        db, tenant_id=tenant_id, skip=skip, limit=limit, category=category
    )
    return paginated(
        [CannedResponseResponse.model_validate(r) for r in responses],
        total=total, skip=skip, limit=limit
    )


@router.post("/canned-responses", response_model=ApiResponse[CannedResponseResponse], status_code=status.HTTP_201_CREATED)
async def create_canned_response(
    payload: CannedResponseCreate,
    db: AsyncSession = Depends(get_db),
    tenant_id: uuid.UUID = Depends(get_current_tenant_id),
    user_id: uuid.UUID = Depends(get_current_user_id),
    _: None = _write,
):
    """Create a new canned response."""
    response = await canned_response_service.create_canned_response(
        db, tenant_id=tenant_id, data=payload, created_by=user_id
    )
    return ok(CannedResponseResponse.model_validate(response).model_dump())


@router.get("/canned-responses/{response_id}", response_model=ApiResponse[CannedResponseResponse])
async def get_canned_response(
    response_id: uuid.UUID,
    db: AsyncSession = Depends(get_db),
    tenant_id: uuid.UUID = Depends(get_current_tenant_id),
    _: None = _read,
):
    """Get a canned response by ID."""
    response = await canned_response_service.get_canned_response(
        db, tenant_id=tenant_id, response_id=response_id
    )
    return ok(CannedResponseResponse.model_validate(response).model_dump())


@router.put("/canned-responses/{response_id}", response_model=ApiResponse[CannedResponseResponse])
async def update_canned_response(
    response_id: uuid.UUID,
    payload: CannedResponseUpdate,
    db: AsyncSession = Depends(get_db),
    tenant_id: uuid.UUID = Depends(get_current_tenant_id),
    user_id: uuid.UUID = Depends(get_current_user_id),
    _: None = _write,
):
    """Update a canned response."""
    response = await canned_response_service.update_canned_response(
        db, tenant_id=tenant_id, response_id=response_id, data=payload, updated_by=user_id
    )
    return ok(CannedResponseResponse.model_validate(response).model_dump())


@router.delete("/canned-responses/{response_id}", status_code=status.HTTP_200_OK)
async def delete_canned_response(
    response_id: uuid.UUID,
    db: AsyncSession = Depends(get_db),
    tenant_id: uuid.UUID = Depends(get_current_tenant_id),
    user_id: uuid.UUID = Depends(get_current_user_id),
    _: None = _write,
):
    """Soft-delete a canned response."""
    await canned_response_service.delete_canned_response(
        db, tenant_id=tenant_id, response_id=response_id, deleted_by=user_id
    )
    return ok({"message": "Canned response deleted"})


# ── Ticket CRUD (path-param routes AFTER all static sub-paths) ─────────────────

@router.get("/")
async def list_tickets(
    status: TICKET_STATUSES | None = Query(None, description="Filter by status"),
    priority: TICKET_PRIORITIES | None = Query(None, description="Filter by priority"),
    customer_id: uuid.UUID | None = Query(None),
    assigned_to: uuid.UUID | None = Query(None),
    search: str | None = Query(None, description="Search by subject or ticket number"),
    skip: int = Query(0, ge=0),
    limit: int = Query(50, ge=1, le=200),
    db: AsyncSession = Depends(get_db),
    tenant_id: uuid.UUID = Depends(get_current_tenant_id),
    _: None = _read,
):
    """List all support tickets with optional filters and search."""
    items, total = await ticket_service.list_tickets(
        db, tenant_id=tenant_id, skip=skip, limit=limit,
        status=status, customer_id=customer_id, assigned_to=assigned_to, priority=priority, search=search
    )
    return paginated([TicketResponse.model_validate(t) for t in items], total=total, skip=skip, limit=limit)


@router.post("/", response_model=ApiResponse[TicketResponse], status_code=status.HTTP_201_CREATED)
async def create_ticket(
    payload: TicketCreate,
    db: AsyncSession = Depends(get_db),
    tenant_id: uuid.UUID = Depends(get_current_tenant_id),
    user_id: uuid.UUID = Depends(get_current_user_id),
    _: None = _write,
):
    """Create a new support ticket."""
    ticket = await ticket_service.create_ticket(
        db, data=payload, tenant_id=tenant_id, created_by=user_id
    )
    return ok(TicketResponse.model_validate(ticket).model_dump())


@router.get("/{ticket_id}", response_model=ApiResponse[TicketResponse])
async def get_ticket(
    ticket_id: uuid.UUID,
    db: AsyncSession = Depends(get_db),
    tenant_id: uuid.UUID = Depends(get_current_tenant_id),
    _: None = _read,
):
    """Get a ticket and its replies."""
    ticket = await ticket_service.get_ticket(db, ticket_id=ticket_id, tenant_id=tenant_id)
    replies = await ticket_service.get_ticket_replies(db, ticket_id=ticket_id, tenant_id=tenant_id)

    resp = TicketResponse.model_validate(ticket)
    resp.replies = [TicketReplyResponse.model_validate(r) for r in replies]
    return ok(resp.model_dump())


@router.put("/{ticket_id}", response_model=ApiResponse[TicketResponse])
async def update_ticket(
    ticket_id: uuid.UUID,
    payload: TicketUpdate,
    db: AsyncSession = Depends(get_db),
    tenant_id: uuid.UUID = Depends(get_current_tenant_id),
    current_user_id: uuid.UUID = Depends(get_current_user_id),
    _: None = _write,
):
    """Update ticket status, priority, or assignment."""
    ticket = await ticket_service.update_ticket(
        db, ticket_id=ticket_id, tenant_id=tenant_id,
        data=payload, updated_by=current_user_id,
    )
    return ok(TicketResponse.model_validate(ticket).model_dump())


@router.post("/{ticket_id}/replies", response_model=ApiResponse[TicketReplyResponse], status_code=status.HTTP_201_CREATED)
async def add_reply(
    ticket_id: uuid.UUID,
    payload: TicketReplyCreate,
    db: AsyncSession = Depends(get_db),
    tenant_id: uuid.UUID = Depends(get_current_tenant_id),
    current_user_id: uuid.UUID = Depends(get_current_user_id),
    _: None = _write,
):
    """Add a reply or internal note to a ticket."""
    reply = await ticket_service.add_reply(
        db, ticket_id=ticket_id, tenant_id=tenant_id,
        data=payload, author_id=current_user_id,
    )
    return ok(TicketReplyResponse.model_validate(reply).model_dump())


@router.delete("/{ticket_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_ticket(
    ticket_id: uuid.UUID,
    db: AsyncSession = Depends(get_db),
    tenant_id: uuid.UUID = Depends(get_current_tenant_id),
    current_user_id: uuid.UUID = Depends(get_current_user_id),
    _: None = Depends(RoleChecker(["tickets:delete"])),
):
    """Soft-delete a ticket."""
    await ticket_service.delete_ticket(
        db, ticket_id=ticket_id, tenant_id=tenant_id, deleted_by=current_user_id
    )
