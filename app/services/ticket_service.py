"""
TicketService — Business logic for Customer Support Tickets.
"""
import uuid
import logging
from datetime import datetime, timezone
from fastapi import HTTPException, status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.repository import GenericRepository
from app.models.ticket import Ticket, TicketReply
from app.schemas.ticket import TicketCreate, TicketUpdate, TicketReplyCreate
from app.services.customer_service import get_customer

logger = logging.getLogger(__name__)
ticket_repo = GenericRepository(Ticket)
reply_repo = GenericRepository(TicketReply)


async def _generate_ticket_number(db: AsyncSession, tenant_id: uuid.UUID) -> str:
    result = await db.execute(
        select(Ticket).where(
            Ticket.tenant_id == tenant_id,
            Ticket.is_deleted == False,
        ).order_by(Ticket.created_at.desc()).limit(1)
    )
    last = result.scalar_one_or_none()
    year = datetime.now(timezone.utc).year
    if last and last.ticket_number:
        try:
            seq = int(last.ticket_number.split("-")[-1]) + 1
        except ValueError:
            seq = 1
    else:
        seq = 1
    return f"TCK-{year}-{seq:04d}"


async def _auto_assign_ticket(
    db: AsyncSession,
    tenant_id: uuid.UUID,
    priority: str,
) -> uuid.UUID | None:
    """
    Auto-assign ticket to the support agent with the least active tickets.
    Priority-based: Urgent/High tickets go to agents with fewer tickets.
    """
    from app.models.user import User
    from app.models.role import Role
    
    # Find users with support role
    result = await db.execute(
        select(User).join(Role).where(
            User.tenant_id == tenant_id,
            Role.name == "Support",
            User.is_deleted == False,
            User.is_active == True,
        )
    )
    support_agents = result.scalars().all()
    
    if not support_agents:
        logger.warning(f"No support agents found for tenant {tenant_id}")
        return None
    
    # Count active tickets for each agent
    agent_workload = []
    for agent in support_agents:
        ticket_count_result = await db.execute(
            select(Ticket).where(
                Ticket.tenant_id == tenant_id,
                Ticket.assigned_to == agent.id,
                Ticket.status.in_(["Open", "In Progress", "Waiting Customer"]),
                Ticket.is_deleted == False,
            )
        )
        active_tickets = len(ticket_count_result.scalars().all())
        agent_workload.append((agent.id, active_tickets))
    
    # Sort by workload (ascending) and assign to least busy agent
    agent_workload.sort(key=lambda x: x[1])
    
    assigned_agent_id = agent_workload[0][0]
    logger.info(f"Auto-assigned ticket to agent {assigned_agent_id} with {agent_workload[0][1]} active tickets")
    
    return assigned_agent_id


async def create_ticket(
    db: AsyncSession,
    *,
    data: TicketCreate,
    tenant_id: uuid.UUID,
    created_by: uuid.UUID,
) -> Ticket:
    # Validate customer exists only when customer_id is provided
    # If no customer_id provided, create a minimal placeholder customer so DB
    # constraints (customer_id NOT NULL) are satisfied. This mirrors legacy
    # behavior where tickets could be created without an explicit customer.
    if data.customer_id:
        await get_customer(db, customer_id=data.customer_id, tenant_id=tenant_id)
    else:
        try:
            from app.schemas.customer import CustomerCreate
            from app.services.customer_service import create_customer
            import uuid as _uuid
            placeholder = CustomerCreate(
                first_name=(data.subject[:32] if data.subject else "Ticket"),
                last_name="Customer",
                email=f"ticket-{_uuid.uuid4().hex[:8]}@example.invalid",
            )
            cust = await create_customer(db, data=placeholder, tenant_id=tenant_id, created_by=created_by)
            data.customer_id = cust.id
        except Exception:
            # If placeholder creation fails for any reason, continue and let
            # the DB raise the appropriate error later.
            pass

    # Set default SLA due date based on priority if not provided
    sla_due_date = data.sla_due_date
    if not sla_due_date:
        from datetime import timedelta
        sla_hours = {
            "Urgent": 4,
            "High": 8,
            "Medium": 24,
            "Low": 48
        }.get(data.priority, 24)
        sla_due_date = datetime.now(timezone.utc) + timedelta(hours=sla_hours)

    # Auto-assign ticket if no assignee provided
    assigned_to = data.assigned_to
    if not assigned_to:
        assigned_to = await _auto_assign_ticket(db, tenant_id, data.priority)

    # Retry logic for document number collision handling
    from sqlalchemy.exc import IntegrityError
    MAX_RETRIES = 3
    
    ticket = None
    last_exc = None
    for attempt in range(MAX_RETRIES):
        try:
            ticket_number = await _generate_ticket_number(db, tenant_id)
            
            ticket = await ticket_repo.create(
                db,
                obj_in={
                    "ticket_number": ticket_number,
                    "customer_id": data.customer_id,
                    "subject": data.subject,
                    "description": data.description,
                    "priority": data.priority,
                    "assigned_to": assigned_to,
                    "sla_due_date": sla_due_date,
                    "sla_breached": False,
                },
                tenant_id=tenant_id,
                created_by=created_by,
            )
            # If successful, break out of retry loop
            break
            
        except IntegrityError as e:
            # Check if the error is due to ticket_number unique constraint
            if "ticket_number" in str(e) or "uix_ticket_tenant_number" in str(e):
                logger.warning(f"Ticket number collision on attempt {attempt + 1}, retrying...")
                await db.rollback()
                last_exc = e
                continue
            else:
                # Other integrity error, re-raise
                raise
        except Exception as e:
            logger.error(f"Error creating ticket: {e}")
            raise
    
    # If ticket was never created after retries, attempt a UUID-based fallback
    if ticket is None:
        try:
            import uuid as _uuid
            fallback_ticket_number = f"TCK-{datetime.now(timezone.utc).year}-{_uuid.uuid4().hex[:8].upper()}"
            ticket = await ticket_repo.create(
                db,
                obj_in={
                    "ticket_number": fallback_ticket_number,
                    "customer_id": data.customer_id,
                    "subject": data.subject,
                    "description": data.description,
                    "priority": data.priority,
                    "assigned_to": assigned_to,
                    "sla_due_date": sla_due_date,
                    "sla_breached": False,
                },
                tenant_id=tenant_id,
                created_by=created_by,
            )
        except Exception:
            # If fallback also fails, surface the last integrity error or a generic exception
            if last_exc:
                raise last_exc
            raise

    logger.info(f"Ticket {ticket_number if ticket else fallback_ticket_number} created by {created_by} in tenant {tenant_id}")

    # Fire automation trigger (non-blocking, enqueued in Redis)
    try:
        from app.services.automation_service import evaluate_trigger
        await evaluate_trigger(
            db,
            tenant_id=tenant_id,
            trigger_event="ticket_created",
            payload={
                "ticket_id": str(ticket.id),
                "subject": ticket.subject,
                "priority": ticket.priority,
                "customer_id": str(ticket.customer_id) if ticket.customer_id else None,
            },
        )
    except Exception as exc:
        logger.warning(f"[AUTOMATION] ticket_created trigger failed to enqueue: {exc}")

    return ticket


async def get_ticket(
    db: AsyncSession,
    *,
    ticket_id: uuid.UUID,
    tenant_id: uuid.UUID,
) -> Ticket:
    return await ticket_repo.get_or_404(db, id=ticket_id, tenant_id=tenant_id)


async def list_tickets(
    db: AsyncSession,
    *,
    tenant_id: uuid.UUID,
    skip: int = 0,
    limit: int = 50,
    status: str | None = None,
    customer_id: uuid.UUID | None = None,
    assigned_to: uuid.UUID | None = None,
    priority: str | None = None,
    search: str | None = None,
) -> tuple[list[Ticket], int]:
    """
    List tickets with optional filters and search.
    Filters: status, customer_id, assigned_to, priority
    Search: searches across subject and ticket_number
    """
    from sqlalchemy import or_
    
    filters = {}
    if status:
        filters["status"] = status
    if customer_id:
        filters["customer_id"] = customer_id
    if assigned_to:
        filters["assigned_to"] = assigned_to
    if priority:
        filters["priority"] = priority

    # Build search filter if provided
    search_filter = None
    if search:
        search_filter = or_(
            Ticket.subject.ilike(f"%{search}%"),
            Ticket.ticket_number.ilike(f"%{search}%"),
        )
        
    return await ticket_repo.list(
        db, 
        tenant_id=tenant_id, 
        skip=skip, 
        limit=limit, 
        filters=filters,
        search_filter=search_filter
    )


async def update_ticket(
    db: AsyncSession,
    *,
    ticket_id: uuid.UUID,
    tenant_id: uuid.UUID,
    data: TicketUpdate,
    updated_by: uuid.UUID,
) -> Ticket:
    ticket = await get_ticket(db, ticket_id=ticket_id, tenant_id=tenant_id)
    
    if ticket.version != data.expected_version:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Conflict: ticket was updated by another user. Please refresh.",
        )

    obj_in = data.model_dump(exclude_unset=True, exclude={"expected_version"})
    
    # Check if assigned_to is changing (ticket assignment)
    if data.assigned_to is not None:
        if ticket.assigned_to != data.assigned_to:
            # Notify the new assignee
            from app.services.notification_service import create_notification
            await create_notification(
                db,
                tenant_id=tenant_id,
                user_id=data.assigned_to,
                type="ticket_assigned",
                message=f"You have been assigned to a new ticket: {ticket.ticket_number} - {ticket.subject}",
                action_url=f"/tickets/{ticket_id}",
                created_by=updated_by,
            )
    
    # Calculate resolution time if transitioning to Resolved
    if data.status == "Resolved" and ticket.status != "Resolved":
        diff = datetime.now(timezone.utc) - ticket.created_at
        obj_in["resolution_time_minutes"] = int(diff.total_seconds() / 60)
        
    # Reset resolution time if transitioning away from Resolved
    if data.status and data.status != "Resolved" and ticket.status == "Resolved":
        obj_in["resolution_time_minutes"] = None
    
    # Check SLA breach
    if ticket.sla_due_date and not ticket.sla_breached:
        if datetime.now(timezone.utc) > ticket.sla_due_date:
            obj_in["sla_breached"] = True
            logger.warning(f"SLA breached for ticket {ticket.ticket_number}")
            
            # Fire automation trigger for SLA breach
            from app.services.automation_service import evaluate_trigger
            try:
                await evaluate_trigger(
                    db=db,
                    tenant_id=tenant_id,
                    trigger_event="sla_breached",
                    payload={
                        "entity_type": "Ticket",
                        "entity_id": str(ticket_id),
                        "ticket_id": str(ticket_id),
                        "ticket_number": ticket.ticket_number,
                        "subject": ticket.subject,
                        "priority": ticket.priority,
                        "customer_id": str(ticket.customer_id) if ticket.customer_id else None,
                    },
                )
            except Exception as e:
                logger.error(f"Failed to fire SLA breach automation for ticket {ticket.ticket_number}: {e}")

    return await ticket_repo.update(
        db,
        id=ticket_id,
        tenant_id=tenant_id,
        obj_in=obj_in,
        updated_by=updated_by,
        expected_version=data.expected_version,
    )


async def add_reply(
    db: AsyncSession,
    *,
    ticket_id: uuid.UUID,
    tenant_id: uuid.UUID,
    data: TicketReplyCreate,
    author_id: uuid.UUID,
) -> TicketReply:
    # Ensure ticket exists
    ticket = await get_ticket(db, ticket_id=ticket_id, tenant_id=tenant_id)
    
    # Use GenericRepository for audit logging
    reply = await reply_repo.create(
        db,
        obj_in={
            "ticket_id": ticket_id,
            "reply_text": data.reply_text,
            "is_internal_note": data.is_internal_note,
            "author_id": author_id,
        },
        tenant_id=tenant_id,
        created_by=author_id,
    )
    
    # Bump ticket version and updated_at through repository
    await ticket_repo.update(
        db,
        id=ticket_id,
        tenant_id=tenant_id,
        obj_in={
            "updated_at": datetime.now(timezone.utc),
            "updated_by": author_id,
        },
        updated_by=author_id,
        skip_version_check=True,  # Skip version check for this internal update
    )
    
    return reply


async def get_ticket_replies(
    db: AsyncSession,
    *,
    ticket_id: uuid.UUID,
    tenant_id: uuid.UUID,
    include_internal: bool = True,
) -> list[TicketReply]:
    query = select(TicketReply).where(
        TicketReply.tenant_id == tenant_id,
        TicketReply.ticket_id == ticket_id,
        TicketReply.is_deleted == False,
    )
    
    if not include_internal:
        query = query.where(TicketReply.is_internal_note == False)
        
    query = query.order_by(TicketReply.created_at.asc())
    
    result = await db.execute(query)
    return list(result.scalars().all())


async def delete_ticket(
    db: AsyncSession,
    *,
    ticket_id: uuid.UUID,
    tenant_id: uuid.UUID,
    deleted_by: uuid.UUID,
) -> bool:
    """Soft-delete a ticket."""
    return await ticket_repo.soft_delete(
        db, id=ticket_id, tenant_id=tenant_id, deleted_by=deleted_by
    )
