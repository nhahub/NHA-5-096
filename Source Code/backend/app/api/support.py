"""Customer support (CONTRACTS section 11, support): a workspace's own tickets.

  GET  /support/tickets?status=active|closed|all&page=&page_size=
  POST /support/tickets                    {subject, category, body} -> 201
  GET  /support/tickets/{id}               ticket + messages; marks the NEXUS team's replies read
  POST /support/tickets/{id}/messages      {body} -> 201
  POST /support/tickets/{id}/close

Every query filters by the tenant of the logged-in user, so another workspace's ticket is a 404. Admins
answer tickets through /admin/support instead, and get a 403 here.
"""

import uuid
from datetime import UTC, datetime
from typing import Literal

from fastapi import APIRouter, Depends, Query, Request
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.errors import AppError
from app.core.security import CurrentUser, get_current_user
from app.db import get_session
from app.models.support import TICKET_DONE_STATUSES, SupportMessage, SupportTicket
from app.models.tenants import ADMIN_ROLES, User
from app.services import abuse
from app.services import support as support_service
from app.services.support_ai import ChatTurn, SupportTriageOut, triage_support_chat
from app.services.support_realtime import publish_ticket_event, ticket_stream

router = APIRouter(prefix="/support", tags=["support"])

Category = Literal["whatsapp", "leads", "agent", "account", "bug", "other"]
SUPPORT_TEAM_NAME = "NEXUS Support"


class TicketOut(BaseModel):
    id: uuid.UUID
    number: int
    subject: str
    category: str
    priority: str
    status: str
    created_at: datetime
    last_message_at: datetime
    last_message_by: str
    closed_at: datetime | None
    has_new_reply: bool
    message_count: int


class TicketListOut(BaseModel):
    items: list[TicketOut]
    total: int
    page: int
    page_size: int


class MessageOut(BaseModel):
    id: uuid.UUID
    created_at: datetime
    author_side: str
    author_name: str
    is_you: bool
    body: str


class TicketDetailOut(TicketOut):
    messages: list[MessageOut]


class TicketIn(BaseModel):
    subject: str = Field(min_length=3, max_length=200)
    category: Category = "other"
    body: str = Field(min_length=5, max_length=5000)


class MessageIn(BaseModel):
    body: str = Field(min_length=1, max_length=5000)


class AiChatIn(BaseModel):
    messages: list[ChatTurn] = Field(min_length=1, max_length=30)


async def require_customer(
    current: CurrentUser = Depends(get_current_user), session: AsyncSession = Depends(get_session)
) -> CurrentUser:
    """A user of a customer workspace. The role is read from the database."""
    role = await session.scalar(select(User.role).where(User.id == current.user_id))
    if role in ADMIN_ROLES:
        raise AppError("forbidden", "Platform admins answer tickets from the admin portal.", status_code=403)
    return current


def _has_new_reply(ticket: SupportTicket) -> bool:
    return ticket.last_message_by == "admin" and (
        ticket.customer_read_at is None or ticket.customer_read_at < ticket.last_message_at
    )


async def _message_counts(session: AsyncSession, ticket_ids: list[uuid.UUID]) -> dict[uuid.UUID, int]:
    if not ticket_ids:
        return {}
    rows = await session.execute(
        select(SupportMessage.ticket_id, func.count())
        .where(SupportMessage.ticket_id.in_(ticket_ids))
        .group_by(SupportMessage.ticket_id)
    )
    return {ticket_id: count for ticket_id, count in rows.all()}


def _ticket_out(ticket: SupportTicket, message_count: int) -> TicketOut:
    return TicketOut(
        id=ticket.id,
        number=ticket.number,
        subject=ticket.subject,
        category=ticket.category,
        priority=ticket.priority,
        status=ticket.status,
        created_at=ticket.created_at,
        last_message_at=ticket.last_message_at,
        last_message_by=ticket.last_message_by,
        closed_at=ticket.closed_at,
        has_new_reply=_has_new_reply(ticket),
        message_count=message_count,
    )


async def _own_ticket(session: AsyncSession, user: CurrentUser, ticket_id: uuid.UUID) -> SupportTicket:
    ticket = await session.scalar(
        select(SupportTicket).where(SupportTicket.id == ticket_id, SupportTicket.tenant_id == user.tenant_id)
    )
    if ticket is None:
        raise AppError("not_found", "Ticket not found.", status_code=404)
    return ticket


async def _detail(session: AsyncSession, user: CurrentUser, ticket: SupportTicket) -> TicketDetailOut:
    messages = list(
        await session.scalars(
            select(SupportMessage)
            .where(SupportMessage.ticket_id == ticket.id, SupportMessage.tenant_id == user.tenant_id)
            .order_by(SupportMessage.created_at, SupportMessage.id)
        )
    )
    author_ids = {m.author_user_id for m in messages if m.author_side == "customer"}
    names = {
        user_id: name
        for user_id, name in (
            await session.execute(select(User.id, User.full_name).where(User.id.in_(author_ids)))
        ).all()
    }
    out = _ticket_out(ticket, len(messages))
    return TicketDetailOut(
        **out.model_dump(),
        messages=[
            MessageOut(
                id=m.id,
                created_at=m.created_at,
                author_side=m.author_side,
                # Customers see the team, not which admin answered.
                author_name=SUPPORT_TEAM_NAME
                if m.author_side == "admin"
                else (names.get(m.author_user_id) or "Your team"),
                is_you=m.author_user_id == user.user_id,
                body=m.body,
            )
            for m in messages
        ],
    )


@router.get("/tickets", response_model=TicketListOut)
async def list_tickets(
    status: Literal["active", "closed", "all"] = "all",
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=25, ge=1, le=100),
    user: CurrentUser = Depends(require_customer),
    session: AsyncSession = Depends(get_session),
) -> TicketListOut:
    stmt = select(SupportTicket).where(SupportTicket.tenant_id == user.tenant_id)
    if status == "active":
        stmt = stmt.where(SupportTicket.status.not_in(TICKET_DONE_STATUSES))
    elif status == "closed":
        stmt = stmt.where(SupportTicket.status.in_(TICKET_DONE_STATUSES))
    total = await session.scalar(select(func.count()).select_from(stmt.subquery())) or 0
    tickets = list(
        await session.scalars(
            stmt.order_by(SupportTicket.last_message_at.desc())
            .offset((page - 1) * page_size)
            .limit(page_size)
        )
    )
    counts = await _message_counts(session, [t.id for t in tickets])
    return TicketListOut(
        items=[_ticket_out(t, counts.get(t.id, 0)) for t in tickets],
        total=total,
        page=page,
        page_size=page_size,
    )


@router.post("/tickets", response_model=TicketDetailOut, status_code=201)
async def create_ticket(
    body: TicketIn,
    user: CurrentUser = Depends(require_customer),
    session: AsyncSession = Depends(get_session),
) -> TicketDetailOut:
    ticket = await support_service.create_ticket(
        session,
        tenant_id=user.tenant_id,
        user_id=user.user_id,
        subject=body.subject.strip(),
        category=body.category,
        body=body.body.strip(),
    )
    await session.commit()
    await session.refresh(ticket)
    await publish_ticket_event(ticket.id, {"type": "created"})
    return await _detail(session, user, ticket)


@router.post("/ai-chat", response_model=SupportTriageOut)
async def ai_chat(
    body: AiChatIn,
    user: CurrentUser = Depends(require_customer),
    session: AsyncSession = Depends(get_session),
) -> SupportTriageOut:
    # The newest message only: earlier turns were checked when they were sent. A prompt-injection attempt
    # is flagged for the platform admins' Moderation page; the customer never sees the flag.
    newest = next((turn.content.strip() for turn in reversed(body.messages) if turn.role == "user"), "")
    if newest and await abuse.record(
        session,
        tenant_id=user.tenant_id,
        user_id=user.user_id,
        source="support_chat",
        fields={"message": newest},
    ):
        await session.commit()  # kept even if the assistant call below fails
    return await triage_support_chat(body.messages, user.tenant_id)


@router.get("/tickets/{ticket_id}", response_model=TicketDetailOut)
async def get_ticket(
    ticket_id: uuid.UUID,
    user: CurrentUser = Depends(require_customer),
    session: AsyncSession = Depends(get_session),
) -> TicketDetailOut:
    ticket = await _own_ticket(session, user, ticket_id)
    out = await _detail(session, user, ticket)
    if out.has_new_reply:
        ticket.customer_read_at = datetime.now(UTC)
        await session.commit()
        out.has_new_reply = False
    return out


@router.post("/tickets/{ticket_id}/messages", response_model=MessageOut, status_code=201)
async def reply(
    ticket_id: uuid.UUID,
    body: MessageIn,
    user: CurrentUser = Depends(require_customer),
    session: AsyncSession = Depends(get_session),
) -> MessageOut:
    ticket = await _own_ticket(session, user, ticket_id)
    message = await support_service.customer_reply(
        session, ticket, user_id=user.user_id, body=body.body.strip()
    )
    name = await session.scalar(select(User.full_name).where(User.id == user.user_id))
    await session.commit()
    await publish_ticket_event(ticket.id, {"type": "message", "author_side": "customer"})
    return MessageOut(
        id=message.id,
        created_at=message.created_at,
        author_side="customer",
        author_name=name or "Your team",
        is_you=True,
        body=message.body,
    )


@router.post("/tickets/{ticket_id}/close", response_model=TicketOut)
async def close_ticket(
    ticket_id: uuid.UUID,
    user: CurrentUser = Depends(require_customer),
    session: AsyncSession = Depends(get_session),
) -> TicketOut:
    ticket = await _own_ticket(session, user, ticket_id)
    support_service.set_status(ticket, "closed")
    await session.commit()
    await session.refresh(ticket)
    await publish_ticket_event(ticket.id, {"type": "status", "status": ticket.status})
    counts = await _message_counts(session, [ticket.id])
    return _ticket_out(ticket, counts.get(ticket.id, 0))


@router.get("/tickets/{ticket_id}/stream")
async def stream_ticket(
    ticket_id: uuid.UUID,
    request: Request,
    user: CurrentUser = Depends(require_customer),
    session: AsyncSession = Depends(get_session),
) -> StreamingResponse:
    await _own_ticket(session, user, ticket_id)
    return StreamingResponse(
        ticket_stream(ticket_id, request),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )
