"""Customer support tickets (CONTRACTS section 11, support): the rules shared by /support and /admin/support.

Status flow:
  customer opens a ticket                -> open
  admin replies                          -> waiting_customer (or the status the admin picks)
  customer replies to a waiting/resolved/closed ticket -> open again
  admin assigns it to themselves (open)  -> in_progress
  customer closes it                     -> closed
Bodies are plain text from people. They are stored and shown as text; nothing here sends them to an LLM.
"""

from __future__ import annotations

import uuid
from datetime import UTC, datetime

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.errors import AppError
from app.models.support import TICKET_DONE_STATUSES, SupportMessage, SupportTicket
from app.services.notifications import notify_owner

MAX_OPEN_TICKETS = 10  # unresolved tickets per workspace; stops a flood of tickets


def _now() -> datetime:
    return datetime.now(UTC)


def set_status(ticket: SupportTicket, status: str) -> None:
    ticket.status = status
    if status in TICKET_DONE_STATUSES:
        ticket.closed_at = ticket.closed_at or _now()
    else:
        ticket.closed_at = None


async def open_ticket_count(session: AsyncSession, tenant_id: uuid.UUID) -> int:
    stmt = (
        select(func.count())
        .select_from(SupportTicket)
        .where(SupportTicket.tenant_id == tenant_id, SupportTicket.status.not_in(TICKET_DONE_STATUSES))
    )
    return await session.scalar(stmt) or 0


async def create_ticket(
    session: AsyncSession,
    *,
    tenant_id: uuid.UUID,
    user_id: uuid.UUID,
    subject: str,
    category: str,
    body: str,
) -> SupportTicket:
    if await open_ticket_count(session, tenant_id) >= MAX_OPEN_TICKETS:
        raise AppError(
            "too_many_open_tickets",
            f"Your workspace already has {MAX_OPEN_TICKETS} open tickets. Close one or reply on one.",
            status_code=409,
        )
    now = _now()
    ticket = SupportTicket(
        tenant_id=tenant_id,
        created_by_user_id=user_id,
        subject=subject,
        category=category,
        status="open",
        last_message_at=now,
        last_message_by="customer",
        customer_read_at=now,
    )
    session.add(ticket)
    await session.flush()
    session.add(
        SupportMessage(
            tenant_id=tenant_id,
            ticket_id=ticket.id,
            author_user_id=user_id,
            author_side="customer",
            created_at=_now(),
            body=body,
        )
    )
    await session.flush()
    await session.refresh(ticket)
    return ticket


async def customer_reply(
    session: AsyncSession, ticket: SupportTicket, *, user_id: uuid.UUID, body: str
) -> SupportMessage:
    message = SupportMessage(
        tenant_id=ticket.tenant_id,
        ticket_id=ticket.id,
        author_user_id=user_id,
        author_side="customer",
        created_at=_now(),
        body=body,
    )
    session.add(message)
    now = _now()
    ticket.last_message_at = now
    ticket.last_message_by = "customer"
    ticket.customer_read_at = now
    if ticket.status in ("waiting_customer", *TICKET_DONE_STATUSES):
        set_status(ticket, "open")
    await session.flush()
    await session.refresh(message)
    return message


async def admin_reply(
    session: AsyncSession,
    ticket: SupportTicket,
    *,
    admin_id: uuid.UUID,
    body: str,
    status: str | None = None,
) -> SupportMessage:
    message = SupportMessage(
        tenant_id=ticket.tenant_id,
        ticket_id=ticket.id,
        author_user_id=admin_id,
        author_side="admin",
        created_at=_now(),
        body=body,
    )
    session.add(message)
    ticket.last_message_at = _now()
    ticket.last_message_by = "admin"
    if ticket.assigned_admin_id is None:
        ticket.assigned_admin_id = admin_id
    set_status(ticket, status or "waiting_customer")
    # The bell in the customer's workspace. The title and subject only: the reply itself stays on the ticket.
    await notify_owner(
        session,
        tenant_id=ticket.tenant_id,
        kind="support_reply",
        title=f"The NEXUS team replied to ticket #{ticket.number}",
        body=ticket.subject,
    )
    await session.flush()
    await session.refresh(message)
    return message
