"""Support inbox for the NEXUS team (CONTRACTS section 11, support). platform_admin and super_admin.

  GET   /admin/support/tickets?status=&priority=&needs_reply=&mine=&q=&page=&page_size= (+ tab counts)
  GET   /admin/support/tickets/{id}              ticket + workspace + requester + messages + recent tickets
  POST  /admin/support/tickets/{id}/messages     {body, status?} -> 201; notifies the workspace
  PATCH /admin/support/tickets/{id}              {status?, priority?, assign?: 'me'|'none'}

These routes read across workspaces on purpose. The role is checked from the database (`require_admin`).
"""

import uuid
from datetime import datetime
from typing import Literal

from fastapi import APIRouter, Depends, Query, Request
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field
from sqlalchemy import ColumnElement, case, func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.errors import AppError
from app.core.security import CurrentUser, require_admin
from app.db import get_session
from app.models.support import TICKET_DONE_STATUSES, SupportMessage, SupportTicket
from app.models.tenants import BusinessSettings, Tenant, User
from app.services import support as support_service
from app.services.support_realtime import inbox_stream, publish_ticket_event, ticket_stream

router = APIRouter(prefix="/admin/support", tags=["admin-support"])

Status = Literal["open", "in_progress", "waiting_customer", "resolved", "closed"]
Priority = Literal["low", "normal", "high", "urgent"]
StatusFilter = Literal["active", "open", "in_progress", "waiting_customer", "resolved", "closed", "all"]

PRIORITY_RANK = case(
    (SupportTicket.priority == "urgent", 0),
    (SupportTicket.priority == "high", 1),
    (SupportTicket.priority == "normal", 2),
    else_=3,
)


class PersonOut(BaseModel):
    id: uuid.UUID
    email: str
    full_name: str
    banned_at: datetime | None = None


class WorkspaceOut(BaseModel):
    id: uuid.UUID
    name: str
    company_name: str | None
    suspended_at: datetime | None


class AdminTicketOut(BaseModel):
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
    needs_reply: bool
    message_count: int
    workspace: WorkspaceOut
    requester: PersonOut | None
    assignee: PersonOut | None


class CountsOut(BaseModel):
    active: int
    needs_reply: int
    urgent: int
    mine: int


class AdminTicketListOut(BaseModel):
    items: list[AdminTicketOut]
    total: int
    page: int
    page_size: int
    counts: CountsOut


class AdminMessageOut(BaseModel):
    id: uuid.UUID
    created_at: datetime
    author_side: str
    author_name: str
    author_email: str | None
    body: str


class AdminTicketDetailOut(AdminTicketOut):
    messages: list[AdminMessageOut]
    recent_tickets: list[AdminTicketOut]  # the workspace's other tickets, newest first


class AdminReplyIn(BaseModel):
    body: str = Field(min_length=1, max_length=5000)
    status: Status | None = None


class TicketPatchIn(BaseModel):
    status: Status | None = None
    priority: Priority | None = None
    assign: Literal["me", "none"] | None = None


def _escape_like(text: str) -> str:
    return text.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")


def _active() -> list[ColumnElement[bool]]:
    return [SupportTicket.status.not_in(TICKET_DONE_STATUSES)]


async def _count_active(session: AsyncSession, *where: ColumnElement[bool]) -> int:
    stmt = select(func.count()).select_from(SupportTicket).where(*_active(), *where)
    return await session.scalar(stmt) or 0


async def _tickets_out(session: AsyncSession, tickets: list[SupportTicket]) -> list[AdminTicketOut]:
    if not tickets:
        return []
    ids = [t.id for t in tickets]
    tenant_ids = {t.tenant_id for t in tickets}
    user_ids = {t.created_by_user_id for t in tickets} | {
        t.assigned_admin_id for t in tickets if t.assigned_admin_id
    }
    counts = dict(
        (
            await session.execute(
                select(SupportMessage.ticket_id, func.count())
                .where(SupportMessage.ticket_id.in_(ids))
                .group_by(SupportMessage.ticket_id)
            )
        ).all()
    )
    tenants = {t.id: t for t in await session.scalars(select(Tenant).where(Tenant.id.in_(tenant_ids)))}
    companies = dict(
        (
            await session.execute(
                select(BusinessSettings.tenant_id, BusinessSettings.company_name).where(
                    BusinessSettings.tenant_id.in_(tenant_ids)
                )
            )
        ).all()
    )
    users = {u.id: u for u in await session.scalars(select(User).where(User.id.in_(user_ids)))}

    def person(user_id: uuid.UUID | None) -> PersonOut | None:
        user = users.get(user_id) if user_id else None
        if user is None:
            return None
        return PersonOut(id=user.id, email=user.email, full_name=user.full_name, banned_at=user.banned_at)

    out = []
    for t in tickets:
        tenant = tenants[t.tenant_id]
        out.append(
            AdminTicketOut(
                id=t.id,
                number=t.number,
                subject=t.subject,
                category=t.category,
                priority=t.priority,
                status=t.status,
                created_at=t.created_at,
                last_message_at=t.last_message_at,
                last_message_by=t.last_message_by,
                closed_at=t.closed_at,
                needs_reply=t.last_message_by == "customer" and t.status not in TICKET_DONE_STATUSES,
                message_count=counts.get(t.id, 0),
                workspace=WorkspaceOut(
                    id=tenant.id,
                    name=tenant.name,
                    company_name=companies.get(tenant.id) or None,
                    suspended_at=tenant.suspended_at,
                ),
                requester=person(t.created_by_user_id),
                assignee=person(t.assigned_admin_id),
            )
        )
    return out


async def _ticket(session: AsyncSession, ticket_id: uuid.UUID) -> SupportTicket:
    ticket = await session.get(SupportTicket, ticket_id)
    if ticket is None:
        raise AppError("not_found", "Ticket not found.", status_code=404)
    return ticket


async def _detail(session: AsyncSession, ticket: SupportTicket) -> AdminTicketDetailOut:
    [out] = await _tickets_out(session, [ticket])
    messages = list(
        await session.scalars(
            select(SupportMessage)
            .where(SupportMessage.ticket_id == ticket.id)
            .order_by(SupportMessage.created_at, SupportMessage.id)
        )
    )
    authors = {
        u.id: u
        for u in await session.scalars(select(User).where(User.id.in_({m.author_user_id for m in messages})))
    }
    recent = list(
        await session.scalars(
            select(SupportTicket)
            .where(SupportTicket.tenant_id == ticket.tenant_id, SupportTicket.id != ticket.id)
            .order_by(SupportTicket.created_at.desc())
            .limit(5)
        )
    )
    return AdminTicketDetailOut(
        **out.model_dump(),
        messages=[
            AdminMessageOut(
                id=m.id,
                created_at=m.created_at,
                author_side=m.author_side,
                author_name=(authors[m.author_user_id].full_name if m.author_user_id in authors else "")
                or ("NEXUS Support" if m.author_side == "admin" else "Customer"),
                author_email=authors[m.author_user_id].email if m.author_user_id in authors else None,
                body=m.body,
            )
            for m in messages
        ],
        recent_tickets=await _tickets_out(session, recent),
    )


@router.get("/tickets", response_model=AdminTicketListOut)
async def list_tickets(
    status: StatusFilter = "active",
    priority: Priority | None = None,
    needs_reply: bool = False,
    mine: bool = False,
    q: str = Query(default="", max_length=200),
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=25, ge=1, le=100),
    admin: CurrentUser = Depends(require_admin),
    session: AsyncSession = Depends(get_session),
) -> AdminTicketListOut:
    stmt = select(SupportTicket)
    if status == "active":
        stmt = stmt.where(*_active())
    elif status != "all":
        stmt = stmt.where(SupportTicket.status == status)
    if priority is not None:
        stmt = stmt.where(SupportTicket.priority == priority)
    if needs_reply:
        stmt = stmt.where(SupportTicket.last_message_by == "customer", *_active())
    if mine:
        stmt = stmt.where(SupportTicket.assigned_admin_id == admin.user_id)
    term = q.strip().lstrip("#").strip()
    if term:
        like = f"%{_escape_like(term)}%"
        matches: list[ColumnElement[bool]] = [
            SupportTicket.subject.ilike(like, escape="\\"),
            SupportTicket.tenant_id.in_(select(Tenant.id).where(Tenant.name.ilike(like, escape="\\"))),
            SupportTicket.tenant_id.in_(
                select(BusinessSettings.tenant_id).where(
                    BusinessSettings.company_name.ilike(like, escape="\\")
                )
            ),
            SupportTicket.created_by_user_id.in_(select(User.id).where(User.email.ilike(like, escape="\\"))),
        ]
        if term.isdigit() and len(term) < 18:
            matches.append(SupportTicket.number == int(term))
        stmt = stmt.where(or_(*matches))

    total = await session.scalar(select(func.count()).select_from(stmt.subquery())) or 0
    tickets = list(
        await session.scalars(
            stmt.order_by(PRIORITY_RANK, SupportTicket.last_message_at.desc())
            .offset((page - 1) * page_size)
            .limit(page_size)
        )
    )

    counts = CountsOut(
        active=await _count_active(session),
        needs_reply=await _count_active(session, SupportTicket.last_message_by == "customer"),
        urgent=await _count_active(session, SupportTicket.priority == "urgent"),
        mine=await _count_active(session, SupportTicket.assigned_admin_id == admin.user_id),
    )
    return AdminTicketListOut(
        items=await _tickets_out(session, tickets), total=total, page=page, page_size=page_size, counts=counts
    )


@router.get("/tickets/{ticket_id}", response_model=AdminTicketDetailOut)
async def get_ticket(
    ticket_id: uuid.UUID,
    _: CurrentUser = Depends(require_admin),
    session: AsyncSession = Depends(get_session),
) -> AdminTicketDetailOut:
    return await _detail(session, await _ticket(session, ticket_id))


@router.post("/tickets/{ticket_id}/messages", response_model=AdminMessageOut, status_code=201)
async def reply(
    ticket_id: uuid.UUID,
    body: AdminReplyIn,
    admin: CurrentUser = Depends(require_admin),
    session: AsyncSession = Depends(get_session),
) -> AdminMessageOut:
    ticket = await _ticket(session, ticket_id)
    message = await support_service.admin_reply(
        session, ticket, admin_id=admin.user_id, body=body.body.strip(), status=body.status
    )
    me = await session.get(User, admin.user_id)
    await session.commit()
    await publish_ticket_event(ticket.id, {"type": "message", "author_side": "admin"})
    return AdminMessageOut(
        id=message.id,
        created_at=message.created_at,
        author_side="admin",
        author_name=(me.full_name if me else "") or "NEXUS Support",
        author_email=me.email if me else None,
        body=message.body,
    )


@router.patch("/tickets/{ticket_id}", response_model=AdminTicketDetailOut)
async def update_ticket(
    ticket_id: uuid.UUID,
    body: TicketPatchIn,
    admin: CurrentUser = Depends(require_admin),
    session: AsyncSession = Depends(get_session),
) -> AdminTicketDetailOut:
    ticket = await _ticket(session, ticket_id)
    if body.assign == "me":
        ticket.assigned_admin_id = admin.user_id
        if ticket.status == "open" and body.status is None:
            support_service.set_status(ticket, "in_progress")
    elif body.assign == "none":
        ticket.assigned_admin_id = None
    if body.priority is not None:
        ticket.priority = body.priority
    if body.status is not None:
        support_service.set_status(ticket, body.status)
    await session.commit()
    await session.refresh(ticket)
    await publish_ticket_event(ticket.id, {"type": "status", "status": ticket.status})
    return await _detail(session, ticket)


@router.get("/stream")
async def stream_inbox(
    request: Request,
    _: CurrentUser = Depends(require_admin),
) -> StreamingResponse:
    return StreamingResponse(
        inbox_stream(request),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )


@router.get("/tickets/{ticket_id}/stream")
async def stream_admin_ticket(
    ticket_id: uuid.UUID,
    request: Request,
    _: CurrentUser = Depends(require_admin),
    session: AsyncSession = Depends(get_session),
) -> StreamingResponse:
    await _ticket(session, ticket_id)
    return StreamingResponse(
        ticket_stream(ticket_id, request),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )
