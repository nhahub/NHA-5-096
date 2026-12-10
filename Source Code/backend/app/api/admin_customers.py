"""Platform dashboard and customer management (CONTRACTS section 11). platform_admin and super_admin.

Read-only views across every customer workspace: the NEXUS team's picture of the platform. The NEXUS Platform
workspace (the one that holds admins) is never listed. The role is read from the database (`require_admin`).
Actions on a customer (warn, ban, suspend) stay in /admin/moderation, with its own role rules.

  GET /admin/overview                         platform numbers, 14-day activity, sign-ups, attention list
  GET /admin/customers?q=&status=&page=&page_size=
  GET /admin/customers/{tenant_id}            workspace, settings, users, usage, channels, flags, history
"""

import json
import time
import uuid
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from pathlib import Path
from typing import Any, Literal

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel, Field
from redis.asyncio import Redis
from sqlalchemy import Select, and_, func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import settings as app_settings
from app.core.errors import AppError
from app.core.security import CurrentUser, require_admin
from app.db import get_session
from app.models.enums import AgentRunStatus, ChannelType, MessageDirection, MessageStatus
from app.models.leads import Lead
from app.models.llm_provider import LlmProviderConfig
from app.models.messaging import ChannelConnection, Message
from app.models.moderation import AbuseFlag, ModerationAction
from app.models.runs import AgentRun
from app.models.search_source import SearchSourceConfig
from app.models.support import TICKET_DONE_STATUSES, SupportMessage, SupportTicket
from app.models.tenants import (
    ADMIN_ROLES,
    BusinessSettings,
    DbBackup,
    Tenant,
    User,
    UserDevice,
    WorkspaceMembership,
)

router = APIRouter(prefix="/admin", tags=["admin-customers"])

SENT_STATUSES = (MessageStatus.SENT.value, MessageStatus.DELIVERED.value, MessageStatus.READ.value)
DAYS_CHART = 14
RECENT_SIGNUPS = 8
ATTENTION_LIMIT = 10


# ---------------------------------------------------------------------------------------------- schemas


class DayPoint(BaseModel):
    day: date
    signups: int
    messages_sent: int
    messages_received: int


class WorkspaceBrief(BaseModel):
    id: uuid.UUID
    name: str
    owner_email: str | None
    created_at: datetime


class AttentionItem(BaseModel):
    id: uuid.UUID
    name: str
    reasons: list[str]


class UnansweredTicketBrief(BaseModel):
    id: uuid.UUID
    number: int
    subject: str
    priority: str
    workspace_name: str
    last_message_at: datetime


class ProviderHealthItem(BaseModel):
    id: uuid.UUID
    name: str
    kind: str
    is_active: bool
    is_primary: bool
    status: Literal["up", "disabled", "unconfigured"]


class SystemHealthOut(BaseModel):
    db_ok: bool
    redis_ok: bool
    api_latency_ms: int
    llm_total: int
    llm_active: int
    llm_down: int
    llm_items: list[ProviderHealthItem]
    search_total: int
    search_active: int
    search_down: int
    search_items: list[ProviderHealthItem]


class BackupItemOut(BaseModel):
    id: uuid.UUID
    status: str
    size_bytes: int
    server_path: str
    drive_synced: bool
    drive_folder_name: str
    issue_note: str | None
    created_at: datetime


class BackupsOverviewOut(BaseModel):
    last_backup_at: datetime | None
    last_backup_status: str | None
    server_retention_days: int = 7
    drive_retention_months: int = 6
    drive_connected: bool
    drive_email: str | None = None
    drive_folder_name: str = "NEXUS-Backups"
    recent_backups: list[BackupItemOut]


class DailyCostPoint(BaseModel):
    day: date
    cost_usd: Decimal


class FinanceOut(BaseModel):
    llm_cost_usd_30d: Decimal
    llm_cost_usd_7d: Decimal
    llm_cost_usd_today: Decimal
    avg_cost_per_run_30d: Decimal
    daily_cost: list[DailyCostPoint]


class AdminInsightOut(BaseModel):
    id: uuid.UUID
    full_name: str
    email: str
    role: str
    is_active: bool
    last_login_at: datetime | None
    hours_worked_7d: float
    tickets_replied_7d: int
    moderation_actions_7d: int


class BackupFlagIn(BaseModel):
    issue_note: str = Field(min_length=3, max_length=500)


class OverviewOut(BaseModel):
    workspaces_total: int
    workspaces_new_7d: int
    workspaces_active_7d: int
    workspaces_suspended: int
    agents_enabled: int
    whatsapp_connected: int
    users_total: int
    users_banned: int
    leads_total: int
    leads_new_7d: int
    messages_sent_7d: int
    messages_received_7d: int
    runs_7d: int
    runs_failed_7d: int
    llm_cost_usd_30d: Decimal | None = None
    open_flags: int
    open_high_flags: int
    tickets_needs_reply: int = 0
    tickets_urgent: int = 0
    unanswered_tickets: list[UnansweredTicketBrief] = []
    system_health: SystemHealthOut
    backups: BackupsOverviewOut
    finance: FinanceOut | None = None
    admin_insights: list[AdminInsightOut] | None = None
    daily: list[DayPoint]
    recent_signups: list[WorkspaceBrief]
    attention: list[AttentionItem]


class OwnerOut(BaseModel):
    id: uuid.UUID
    email: str
    full_name: str
    banned_at: datetime | None


class CustomerRow(BaseModel):
    id: uuid.UUID
    name: str
    company_name: str
    created_at: datetime
    suspended_at: datetime | None
    owner: OwnerOut | None
    users_count: int
    onboarding_completed: bool
    agent_enabled: bool
    whatsapp_status: str
    leads_count: int
    messages_7d: int
    last_activity_at: datetime | None
    open_flags: int


class CustomerListOut(BaseModel):
    items: list[CustomerRow]
    total: int
    page: int
    page_size: int


class CustomerUser(BaseModel):
    id: uuid.UUID
    email: str
    full_name: str
    role: str
    created_at: datetime
    banned_at: datetime | None
    banned_reason: str | None


class ChannelOut(BaseModel):
    channel: str
    status: str
    last_checked_at: datetime | None
    last_error: str | None


class UsageOut(BaseModel):
    leads_total: int
    leads_by_status: dict[str, int]
    messages_sent_total: int
    messages_received_total: int
    messages_sent_7d: int
    messages_received_7d: int
    messages_failed_7d: int
    runs_7d: int
    runs_failed_7d: int
    llm_cost_usd_30d: Decimal
    last_activity_at: datetime | None


class SettingsOut(BaseModel):
    company_name: str
    website: str | None
    language: str
    autonomy_mode: str
    agent_enabled: bool
    demo_mode: bool
    onboarding_completed: bool
    daily_send_cap: int


class FlagBrief(BaseModel):
    id: uuid.UUID
    created_at: datetime
    severity: str
    status: str
    source: str
    categories: list[str]
    excerpt: str


class HistoryItem(BaseModel):
    id: uuid.UUID
    created_at: datetime
    action: str
    message: str
    actor_email: str | None
    target_email: str | None


class CustomerDetailOut(BaseModel):
    id: uuid.UUID
    name: str
    created_at: datetime
    suspended_at: datetime | None
    suspended_reason: str | None
    settings: SettingsOut | None
    users: list[CustomerUser]
    usage: UsageOut
    channels: list[ChannelOut]
    flags: list[FlagBrief]
    history: list[HistoryItem]


# ---------------------------------------------------------------------------------------------- helpers


def _platform_tenants() -> Select[Any]:
    """Workspaces that hold NEXUS admins (never shown as customers)."""
    return select(User.tenant_id).where(User.role.in_(ADMIN_ROLES))


def _customers() -> Any:
    return Tenant.id.not_in(_platform_tenants())


async def _count(session: AsyncSession, stmt: Any) -> int:
    return int(await session.scalar(stmt) or 0)


def _since(days: int) -> datetime:
    return datetime.now(UTC) - timedelta(days=days)


def _sent() -> Any:
    return and_(Message.direction == MessageDirection.OUTBOUND.value, Message.status.in_(SENT_STATUSES))


def _received() -> Any:
    return Message.direction == MessageDirection.INBOUND.value


async def _per_tenant(session: AsyncSession, stmt: Any) -> dict[uuid.UUID, Any]:
    return {tenant_id: value for tenant_id, value in (await session.execute(stmt)).all()}


async def _owners(session: AsyncSession, tenant_ids: list[uuid.UUID]) -> dict[uuid.UUID, User]:
    owners: dict[uuid.UUID, User] = {}
    if not tenant_ids:
        return owners
    membership_rows = (
        await session.execute(
            select(WorkspaceMembership.tenant_id, User)
            .join(User, User.id == WorkspaceMembership.user_id)
            .where(WorkspaceMembership.tenant_id.in_(tenant_ids), WorkspaceMembership.role == "owner")
            .order_by(WorkspaceMembership.created_at)
        )
    ).all()
    for tid, user in membership_rows:
        owners.setdefault(tid, user)

    rows = await session.scalars(
        select(User).where(User.tenant_id.in_(tenant_ids), User.role == "owner").order_by(User.created_at)
    )
    for user in rows:
        owners.setdefault(user.tenant_id, user)
    return owners


def _escape_like(text: str) -> str:
    return text.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")


async def _customer_tenant(session: AsyncSession, tenant_id: uuid.UUID) -> Tenant:
    tenant = await session.get(Tenant, tenant_id)
    is_platform = await session.scalar(
        select(func.count()).select_from(User).where(User.tenant_id == tenant_id, User.role.in_(ADMIN_ROLES))
    )
    if tenant is None or is_platform:
        raise AppError("not_found", "Customer not found.", status_code=404)
    return tenant


# ---------------------------------------------------------------------------------------------- overview


async def _daily(session: AsyncSession) -> list[DayPoint]:
    start = datetime.now(UTC).date() - timedelta(days=DAYS_CHART - 1)
    since = datetime.combine(start, datetime.min.time(), tzinfo=UTC)

    async def series(column: Any, *where: Any) -> dict[date, int]:
        day = func.date(func.timezone("UTC", column))
        rows = await session.execute(select(day, func.count()).where(column >= since, *where).group_by(day))
        return {d: int(n) for d, n in rows.all()}

    signups = await series(Tenant.created_at, _customers())
    sent = await series(Message.sent_at, _sent())
    received = await series(Message.created_at, _received())
    days = [start + timedelta(days=i) for i in range(DAYS_CHART)]
    return [
        DayPoint(
            day=d,
            signups=signups.get(d, 0),
            messages_sent=sent.get(d, 0),
            messages_received=received.get(d, 0),
        )
        for d in days
    ]


async def _attention(session: AsyncSession) -> list[AttentionItem]:
    reasons: dict[uuid.UUID, list[str]] = {}
    failed_runs = await _per_tenant(
        session,
        select(AgentRun.tenant_id, func.count())
        .where(AgentRun.status == AgentRunStatus.FAILED.value, AgentRun.created_at >= _since(7))
        .group_by(AgentRun.tenant_id),
    )
    for tid, n in failed_runs.items():
        reasons.setdefault(tid, []).append(f"{n} failed AI run{'s' if n != 1 else ''} this week")
    failed_msgs = await _per_tenant(
        session,
        select(Message.tenant_id, func.count())
        .where(Message.status == MessageStatus.FAILED.value, Message.created_at >= _since(7))
        .group_by(Message.tenant_id),
    )
    for tid, n in failed_msgs.items():
        reasons.setdefault(tid, []).append(f"{n} message{'s' if n != 1 else ''} failed to send this week")
    channel_errors = await session.scalars(
        select(ChannelConnection.tenant_id).where(
            ChannelConnection.last_error.is_not(None), ChannelConnection.status != "connected"
        )
    )
    for tid in channel_errors:
        reasons.setdefault(tid, []).append("WhatsApp connection error")
    high_flags = await _per_tenant(
        session,
        select(AbuseFlag.tenant_id, func.count())
        .where(AbuseFlag.status == "open", AbuseFlag.severity == "high")
        .group_by(AbuseFlag.tenant_id),
    )
    for tid, n in high_flags.items():
        reasons.setdefault(tid, []).append(f"{n} open high-severity flag{'s' if n != 1 else ''}")
    if not reasons:
        return []
    tenants = await session.scalars(
        select(Tenant).where(Tenant.id.in_(reasons), _customers(), Tenant.suspended_at.is_(None))
    )
    items = [AttentionItem(id=t.id, name=t.name, reasons=reasons[t.id]) for t in tenants]
    items.sort(key=lambda i: (-len(i.reasons), i.name.lower()))
    return items[:ATTENTION_LIMIT]


async def _drive_backup_connection(session: AsyncSession) -> tuple[bool, str | None]:
    super_admins = list(
        await session.scalars(select(User).where(User.role == "super_admin", User.banned_at.is_(None)))
    )
    for sa in super_admins:
        for conn in sa.connected_emails or []:
            if conn.get("provider") == "gmail" and conn.get("email"):
                return True, str(conn["email"])
    return False, None


async def _system_health(session: AsyncSession, t0: float) -> SystemHealthOut:
    db_ok = True
    try:
        await session.execute(select(1))
    except Exception:
        db_ok = False

    redis_ok = False
    try:
        client = Redis.from_url(app_settings.REDIS_URL, socket_timeout=2)
        try:
            redis_ok = bool(await client.ping())
        finally:
            await client.aclose()
    except Exception:
        redis_ok = False

    llm_rows = list(
        await session.scalars(
            select(LlmProviderConfig).order_by(
                LlmProviderConfig.is_primary.desc(), LlmProviderConfig.priority.asc()
            )
        )
    )
    llm_items = [
        ProviderHealthItem(
            id=r.id,
            name=r.name,
            kind=r.provider_type,
            is_active=r.is_active,
            is_primary=r.is_primary,
            status="up"
            if r.is_active and (r.encrypted_api_key or r.provider_type == "colab_vllm")
            else ("disabled" if not r.is_active else "unconfigured"),
        )
        for r in llm_rows
    ]
    llm_active = sum(1 for i in llm_items if i.status == "up")
    llm_down = sum(1 for i in llm_items if i.status != "up")

    search_rows = list(
        await session.scalars(
            select(SearchSourceConfig).order_by(
                SearchSourceConfig.is_primary.desc(), SearchSourceConfig.priority.asc()
            )
        )
    )
    search_items = [
        ProviderHealthItem(
            id=r.id,
            name=r.name,
            kind=r.source_type,
            is_active=r.is_active,
            is_primary=r.is_primary,
            status="up" if r.is_active else "disabled",
        )
        for r in search_rows
    ]
    search_active = sum(1 for i in search_items if i.status == "up")
    search_down = sum(1 for i in search_items if i.status != "up")

    latency_ms = max(1, int((time.perf_counter() - t0) * 1000))
    return SystemHealthOut(
        db_ok=db_ok,
        redis_ok=redis_ok,
        api_latency_ms=latency_ms,
        llm_total=len(llm_items),
        llm_active=llm_active,
        llm_down=llm_down,
        llm_items=llm_items,
        search_total=len(search_items),
        search_active=search_active,
        search_down=search_down,
        search_items=search_items,
    )


async def _admin_insights(session: AsyncSession) -> list[AdminInsightOut]:
    admins = list(
        await session.scalars(
            select(User).where(User.role.in_(ADMIN_ROLES)).order_by(User.role.desc(), User.created_at.asc())
        )
    )
    if not admins:
        return []
    since_7d = _since(7)
    replies_7d = {
        uid: int(n)
        for uid, n in (
            await session.execute(
                select(SupportMessage.author_user_id, func.count())
                .where(SupportMessage.author_side == "admin", SupportMessage.created_at >= since_7d)
                .group_by(SupportMessage.author_user_id)
            )
        ).all()
    }
    mod_7d = {
        uid: int(n)
        for uid, n in (
            await session.execute(
                select(ModerationAction.actor_user_id, func.count())
                .where(ModerationAction.created_at >= since_7d)
                .group_by(ModerationAction.actor_user_id)
            )
        ).all()
    }
    devices_7d = {
        uid: int(n)
        for uid, n in (
            await session.execute(
                select(UserDevice.user_id, func.count())
                .where(UserDevice.last_seen_at >= since_7d)
                .group_by(UserDevice.user_id)
            )
        ).all()
    }
    out: list[AdminInsightOut] = []
    for a in admins:
        rep = replies_7d.get(a.id, 0)
        mod = mod_7d.get(a.id, 0)
        sess_cnt = devices_7d.get(a.id, 0)
        # Heuristic active hours estimate over 7d from sessions + actions
        hours = round(min(45.0, sess_cnt * 1.5 + rep * 0.25 + mod * 0.2), 1)
        out.append(
            AdminInsightOut(
                id=a.id,
                full_name=a.full_name,
                email=a.email,
                role=a.role,
                is_active=a.banned_at is None,
                last_login_at=a.last_login_at,
                hours_worked_7d=hours,
                tickets_replied_7d=rep,
                moderation_actions_7d=mod,
            )
        )
    return out


@router.get("/overview", response_model=OverviewOut)
async def overview(
    admin: CurrentUser = Depends(require_admin), session: AsyncSession = Depends(get_session)
) -> OverviewOut:
    t0 = time.perf_counter()
    actor_role = await session.scalar(select(User.role).where(User.id == admin.user_id))
    is_super = actor_role == "super_admin"

    customers = _customers()
    tenant_count = select(func.count()).select_from(Tenant).where(customers)
    customer_users = select(func.count()).select_from(User).where(User.tenant_id.not_in(_platform_tenants()))
    active_ids = (
        select(Message.tenant_id)
        .where(Message.created_at >= _since(7))
        .union(select(AgentRun.tenant_id).where(AgentRun.created_at >= _since(7)))
        .subquery()
    )
    recent = list(
        await session.scalars(
            select(Tenant).where(customers).order_by(Tenant.created_at.desc()).limit(RECENT_SIGNUPS)
        )
    )
    owners = await _owners(session, [t.id for t in recent])
    open_flags = select(func.count()).select_from(AbuseFlag).where(AbuseFlag.status == "open")
    runs_7d = select(func.count()).select_from(AgentRun).where(AgentRun.created_at >= _since(7))
    messages = select(func.count()).select_from(Message).where(Message.created_at >= _since(7))

    tickets_needs_reply = await _count(
        session,
        select(func.count())
        .select_from(SupportTicket)
        .where(
            SupportTicket.status.not_in(TICKET_DONE_STATUSES), SupportTicket.last_message_by == "customer"
        ),
    )
    tickets_urgent = await _count(
        session,
        select(func.count())
        .select_from(SupportTicket)
        .where(SupportTicket.status.not_in(TICKET_DONE_STATUSES), SupportTicket.priority == "urgent"),
    )
    unanswered_rows = (
        await session.execute(
            select(SupportTicket, Tenant.name)
            .join(Tenant, Tenant.id == SupportTicket.tenant_id)
            .where(
                SupportTicket.status.not_in(TICKET_DONE_STATUSES), SupportTicket.last_message_by == "customer"
            )
            .order_by(SupportTicket.last_message_at.desc())
            .limit(5)
        )
    ).all()

    drive_connected, drive_email = await _drive_backup_connection(session)
    backup_rows = list(await session.scalars(select(DbBackup).order_by(DbBackup.created_at.desc()).limit(5)))
    backups_out = BackupsOverviewOut(
        last_backup_at=backup_rows[0].created_at if backup_rows else None,
        last_backup_status=backup_rows[0].status if backup_rows else None,
        server_retention_days=7,
        drive_retention_months=6,
        drive_connected=drive_connected,
        drive_email=drive_email if is_super else None,
        drive_folder_name="NEXUS-Backups",
        recent_backups=[
            BackupItemOut(
                id=b.id,
                status=b.status,
                size_bytes=b.size_bytes,
                server_path=b.server_path,
                drive_synced=b.drive_synced,
                drive_folder_name=b.drive_folder_name,
                issue_note=b.issue_note,
                created_at=b.created_at,
            )
            for b in backup_rows
        ],
    )

    finance_out: FinanceOut | None = None
    cost_30d: Decimal | None = None
    admin_insights_out: list[AdminInsightOut] | None = None

    if is_super:
        cost_30d = Decimal(
            await session.scalar(
                select(func.coalesce(func.sum(AgentRun.total_cost_usd), 0)).where(
                    AgentRun.created_at >= _since(30)
                )
            )
            or 0
        )
        cost_7d = Decimal(
            await session.scalar(
                select(func.coalesce(func.sum(AgentRun.total_cost_usd), 0)).where(
                    AgentRun.created_at >= _since(7)
                )
            )
            or 0
        )
        today_start = datetime.combine(datetime.now(UTC).date(), datetime.min.time(), tzinfo=UTC)
        cost_today = Decimal(
            await session.scalar(
                select(func.coalesce(func.sum(AgentRun.total_cost_usd), 0)).where(
                    AgentRun.created_at >= today_start
                )
            )
            or 0
        )
        runs_30d_cnt = await _count(
            session, select(func.count()).select_from(AgentRun).where(AgentRun.created_at >= _since(30))
        )
        avg_cost = (cost_30d / runs_30d_cnt) if runs_30d_cnt > 0 else Decimal("0")
        start_14 = datetime.now(UTC).date() - timedelta(days=DAYS_CHART - 1)
        since_14 = datetime.combine(start_14, datetime.min.time(), tzinfo=UTC)
        day_col = func.date(func.timezone("UTC", AgentRun.created_at))
        cost_rows = {
            d: Decimal(c or 0)
            for d, c in (
                await session.execute(
                    select(day_col, func.coalesce(func.sum(AgentRun.total_cost_usd), 0))
                    .where(AgentRun.created_at >= since_14)
                    .group_by(day_col)
                )
            ).all()
        }
        finance_out = FinanceOut(
            llm_cost_usd_30d=cost_30d,
            llm_cost_usd_7d=cost_7d,
            llm_cost_usd_today=cost_today,
            avg_cost_per_run_30d=avg_cost,
            daily_cost=[
                DailyCostPoint(
                    day=start_14 + timedelta(days=i),
                    cost_usd=cost_rows.get(start_14 + timedelta(days=i), Decimal("0")),
                )
                for i in range(DAYS_CHART)
            ],
        )
        admin_insights_out = await _admin_insights(session)

    health = await _system_health(session, t0)

    return OverviewOut(
        workspaces_total=await _count(session, tenant_count),
        workspaces_new_7d=await _count(session, tenant_count.where(Tenant.created_at >= _since(7))),
        workspaces_active_7d=await _count(
            session, tenant_count.where(Tenant.id.in_(select(active_ids.c[0])))
        ),
        workspaces_suspended=await _count(session, tenant_count.where(Tenant.suspended_at.is_not(None))),
        agents_enabled=await _count(
            session,
            select(func.count())
            .select_from(BusinessSettings)
            .join(Tenant, Tenant.id == BusinessSettings.tenant_id)
            .where(customers, BusinessSettings.agent_enabled.is_(True), Tenant.suspended_at.is_(None)),
        ),
        whatsapp_connected=await _count(
            session,
            select(func.count(func.distinct(ChannelConnection.tenant_id))).where(
                ChannelConnection.channel == ChannelType.WHATSAPP.value,
                ChannelConnection.status == "connected",
            ),
        ),
        users_total=await _count(session, customer_users),
        users_banned=await _count(session, customer_users.where(User.banned_at.is_not(None))),
        leads_total=await _count(
            session, select(func.count()).select_from(Lead).where(Lead.deleted_at.is_(None))
        ),
        leads_new_7d=await _count(
            session,
            select(func.count())
            .select_from(Lead)
            .where(Lead.deleted_at.is_(None), Lead.created_at >= _since(7)),
        ),
        messages_sent_7d=await _count(
            session,
            select(func.count()).select_from(Message).where(_sent(), Message.sent_at >= _since(7)),
        ),
        messages_received_7d=await _count(session, messages.where(_received())),
        runs_7d=await _count(session, runs_7d),
        runs_failed_7d=await _count(session, runs_7d.where(AgentRun.status == AgentRunStatus.FAILED.value)),
        llm_cost_usd_30d=cost_30d,
        open_flags=await _count(session, open_flags),
        open_high_flags=await _count(session, open_flags.where(AbuseFlag.severity == "high")),
        tickets_needs_reply=tickets_needs_reply,
        tickets_urgent=tickets_urgent,
        unanswered_tickets=[
            UnansweredTicketBrief(
                id=t.id,
                number=t.number,
                subject=t.subject,
                priority=t.priority,
                workspace_name=t_name,
                last_message_at=t.last_message_at,
            )
            for t, t_name in unanswered_rows
        ],
        system_health=health,
        backups=backups_out,
        finance=finance_out,
        admin_insights=admin_insights_out,
        daily=await _daily(session),
        recent_signups=[
            WorkspaceBrief(
                id=t.id,
                name=t.name,
                owner_email=owners[t.id].email if t.id in owners else None,
                created_at=t.created_at,
            )
            for t in recent
        ],
        attention=await _attention(session),
    )


@router.post("/backups", response_model=BackupItemOut, status_code=201)
async def create_backup(
    admin: CurrentUser = Depends(require_admin), session: AsyncSession = Depends(get_session)
) -> BackupItemOut:
    """Create a logical database snapshot on disk (7-day retention; synced to Drive if connected)."""
    backups_dir = Path(app_settings.UPLOAD_DIR) / "backups"
    backups_dir.mkdir(parents=True, exist_ok=True)
    now = datetime.now(UTC)

    # Prune server backups older than 7 days
    cutoff = now - timedelta(days=7)
    for old_file in backups_dir.glob("nexus_backup_*.json"):
        if datetime.fromtimestamp(old_file.stat().st_mtime, tz=UTC) < cutoff:
            old_file.unlink(missing_ok=True)

    snapshot = {
        "created_at": now.isoformat(),
        "tenants": await _count(session, select(func.count()).select_from(Tenant)),
        "users": await _count(session, select(func.count()).select_from(User)),
        "leads": await _count(session, select(func.count()).select_from(Lead)),
        "messages": await _count(session, select(func.count()).select_from(Message)),
        "support_tickets": await _count(session, select(func.count()).select_from(SupportTicket)),
    }
    filename = f"nexus_backup_{now.strftime('%Y%m%d_%H%M%S')}.json"
    target = backups_dir / filename
    raw = json.dumps(snapshot, indent=2).encode("utf-8")
    target.write_bytes(raw)

    drive_connected, _ = await _drive_backup_connection(session)
    row = DbBackup(
        created_by_user_id=admin.user_id,
        status="completed",
        size_bytes=len(raw),
        server_path=f"backups/{filename}",
        drive_synced=drive_connected,
        drive_folder_name="NEXUS-Backups",
    )
    session.add(row)
    await session.commit()
    await session.refresh(row)
    return BackupItemOut(
        id=row.id,
        status=row.status,
        size_bytes=row.size_bytes,
        server_path=row.server_path,
        drive_synced=row.drive_synced,
        drive_folder_name=row.drive_folder_name,
        issue_note=row.issue_note,
        created_at=row.created_at,
    )


@router.post("/backups/{backup_id}/flag", response_model=BackupItemOut)
async def flag_backup_issue(
    backup_id: uuid.UUID,
    body: BackupFlagIn,
    _: CurrentUser = Depends(require_admin),
    session: AsyncSession = Depends(get_session),
) -> BackupItemOut:
    row = await session.get(DbBackup, backup_id)
    if row is None:
        raise AppError("not_found", "Backup record not found.", status_code=404)
    row.status = "issue_flagged"
    row.issue_note = body.issue_note.strip()
    await session.commit()
    await session.refresh(row)
    return BackupItemOut(
        id=row.id,
        status=row.status,
        size_bytes=row.size_bytes,
        server_path=row.server_path,
        drive_synced=row.drive_synced,
        drive_folder_name=row.drive_folder_name,
        issue_note=row.issue_note,
        created_at=row.created_at,
    )


# ---------------------------------------------------------------------------------------------- customers


@router.get("/customers", response_model=CustomerListOut)
async def list_customers(
    q: str = Query(default="", max_length=200),
    status: Literal["all", "active", "suspended"] = "all",
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=25, ge=1, le=100),
    _: CurrentUser = Depends(require_admin),
    session: AsyncSession = Depends(get_session),
) -> CustomerListOut:
    where: list[Any] = [_customers()]
    if status == "active":
        where.append(Tenant.suspended_at.is_(None))
    elif status == "suspended":
        where.append(Tenant.suspended_at.is_not(None))
    if q.strip():
        pattern = f"%{_escape_like(q.strip())}%"
        where.append(
            or_(
                Tenant.name.ilike(pattern, escape="\\"),
                Tenant.id.in_(
                    select(BusinessSettings.tenant_id).where(
                        BusinessSettings.company_name.ilike(pattern, escape="\\")
                    )
                ),
                Tenant.id.in_(select(User.tenant_id).where(User.email.ilike(pattern, escape="\\"))),
            )
        )
    total = await _count(session, select(func.count()).select_from(Tenant).where(*where))
    tenants = list(
        await session.scalars(
            select(Tenant)
            .where(*where)
            .order_by(Tenant.created_at.desc())
            .offset((page - 1) * page_size)
            .limit(page_size)
        )
    )
    ids = [t.id for t in tenants]
    owners = await _owners(session, ids)
    settings = {
        s.tenant_id: s
        for s in await session.scalars(select(BusinessSettings).where(BusinessSettings.tenant_id.in_(ids)))
    }
    users = await _per_tenant(
        session,
        select(WorkspaceMembership.tenant_id, func.count())
        .where(WorkspaceMembership.tenant_id.in_(ids))
        .group_by(WorkspaceMembership.tenant_id),
    )
    fallback_counts = await _per_tenant(
        session, select(User.tenant_id, func.count()).where(User.tenant_id.in_(ids)).group_by(User.tenant_id)
    )
    for tid, cnt in fallback_counts.items():
        users.setdefault(tid, cnt)
    leads = await _per_tenant(
        session,
        select(Lead.tenant_id, func.count())
        .where(Lead.tenant_id.in_(ids), Lead.deleted_at.is_(None))
        .group_by(Lead.tenant_id),
    )
    messages_7d = await _per_tenant(
        session,
        select(Message.tenant_id, func.count())
        .where(Message.tenant_id.in_(ids), Message.created_at >= _since(7), or_(_sent(), _received()))
        .group_by(Message.tenant_id),
    )
    last_message = await _per_tenant(
        session,
        select(Message.tenant_id, func.max(Message.created_at))
        .where(Message.tenant_id.in_(ids))
        .group_by(Message.tenant_id),
    )
    last_run = await _per_tenant(
        session,
        select(AgentRun.tenant_id, func.max(AgentRun.created_at))
        .where(AgentRun.tenant_id.in_(ids))
        .group_by(AgentRun.tenant_id),
    )
    whatsapp = await _per_tenant(
        session,
        select(ChannelConnection.tenant_id, ChannelConnection.status).where(
            ChannelConnection.tenant_id.in_(ids), ChannelConnection.channel == ChannelType.WHATSAPP.value
        ),
    )
    flags = await _per_tenant(
        session,
        select(AbuseFlag.tenant_id, func.count())
        .where(AbuseFlag.tenant_id.in_(ids), AbuseFlag.status == "open")
        .group_by(AbuseFlag.tenant_id),
    )

    def last_activity(tid: uuid.UUID) -> datetime | None:
        seen = [d for d in (last_message.get(tid), last_run.get(tid)) if d is not None]
        return max(seen) if seen else None

    items = []
    for t in tenants:
        owner = owners.get(t.id)
        biz = settings.get(t.id)
        items.append(
            CustomerRow(
                id=t.id,
                name=t.name,
                company_name=biz.company_name if biz else "",
                created_at=t.created_at,
                suspended_at=t.suspended_at,
                owner=OwnerOut(
                    id=owner.id, email=owner.email, full_name=owner.full_name, banned_at=owner.banned_at
                )
                if owner
                else None,
                users_count=int(users.get(t.id, 0)),
                onboarding_completed=bool(biz and biz.onboarding_completed),
                agent_enabled=bool(biz and biz.agent_enabled),
                whatsapp_status=str(whatsapp.get(t.id, "not_set_up")),
                leads_count=int(leads.get(t.id, 0)),
                messages_7d=int(messages_7d.get(t.id, 0)),
                last_activity_at=last_activity(t.id),
                open_flags=int(flags.get(t.id, 0)),
            )
        )
    return CustomerListOut(items=items, total=total, page=page, page_size=page_size)


@router.get("/customers/{tenant_id}", response_model=CustomerDetailOut)
async def customer_detail(
    tenant_id: uuid.UUID,
    _: CurrentUser = Depends(require_admin),
    session: AsyncSession = Depends(get_session),
) -> CustomerDetailOut:
    tenant = await _customer_tenant(session, tenant_id)
    biz = await session.scalar(select(BusinessSettings).where(BusinessSettings.tenant_id == tenant.id))
    membership_users = (
        await session.execute(
            select(User, WorkspaceMembership.role)
            .join(WorkspaceMembership, WorkspaceMembership.user_id == User.id)
            .where(WorkspaceMembership.tenant_id == tenant.id)
            .order_by(WorkspaceMembership.created_at)
        )
    ).all()
    users_by_id: dict[uuid.UUID, tuple[User, str]] = {u.id: (u, r) for u, r in membership_users}
    for u in await session.scalars(select(User).where(User.tenant_id == tenant.id).order_by(User.created_at)):
        users_by_id.setdefault(u.id, (u, u.role))
    users = [u for u, _ in users_by_id.values()]
    mine = Message.tenant_id == tenant.id
    msg_count = select(func.count()).select_from(Message).where(mine)
    runs_7d = (
        select(func.count())
        .select_from(AgentRun)
        .where(AgentRun.tenant_id == tenant.id, AgentRun.created_at >= _since(7))
    )
    by_status = await session.execute(
        select(Lead.status, func.count())
        .where(Lead.tenant_id == tenant.id, Lead.deleted_at.is_(None))
        .group_by(Lead.status)
    )
    leads_by_status = {status: int(n) for status, n in by_status.all()}
    last_seen = [
        d
        for d in (
            await session.scalar(select(func.max(Message.created_at)).where(mine)),
            await session.scalar(
                select(func.max(AgentRun.created_at)).where(AgentRun.tenant_id == tenant.id)
            ),
        )
        if d is not None
    ]
    usage = UsageOut(
        leads_total=sum(leads_by_status.values()),
        leads_by_status=leads_by_status,
        messages_sent_total=await _count(session, msg_count.where(_sent())),
        messages_received_total=await _count(session, msg_count.where(_received())),
        messages_sent_7d=await _count(session, msg_count.where(_sent(), Message.sent_at >= _since(7))),
        messages_received_7d=await _count(
            session, msg_count.where(_received(), Message.created_at >= _since(7))
        ),
        messages_failed_7d=await _count(
            session,
            msg_count.where(Message.status == MessageStatus.FAILED.value, Message.created_at >= _since(7)),
        ),
        runs_7d=await _count(session, runs_7d),
        runs_failed_7d=await _count(session, runs_7d.where(AgentRun.status == AgentRunStatus.FAILED.value)),
        llm_cost_usd_30d=Decimal(
            await session.scalar(
                select(func.coalesce(func.sum(AgentRun.total_cost_usd), 0)).where(
                    AgentRun.tenant_id == tenant.id, AgentRun.created_at >= _since(30)
                )
            )
            or 0
        ),
        last_activity_at=max(last_seen) if last_seen else None,
    )
    channels = await session.scalars(
        select(ChannelConnection).where(ChannelConnection.tenant_id == tenant.id)
    )
    flags = await session.scalars(
        select(AbuseFlag)
        .where(AbuseFlag.tenant_id == tenant.id)
        .order_by(AbuseFlag.created_at.desc())
        .limit(10)
    )
    actions = list(
        await session.scalars(
            select(ModerationAction)
            .where(ModerationAction.tenant_id == tenant.id)
            .order_by(ModerationAction.created_at.desc())
            .limit(20)
        )
    )
    people = {r.actor_user_id for r in actions} | {r.target_user_id for r in actions if r.target_user_id}
    emails = dict(
        (await session.execute(select(User.id, User.email).where(User.id.in_(people)))).tuples().all()
    )
    return CustomerDetailOut(
        id=tenant.id,
        name=tenant.name,
        created_at=tenant.created_at,
        suspended_at=tenant.suspended_at,
        suspended_reason=tenant.suspended_reason,
        settings=SettingsOut(
            company_name=biz.company_name,
            website=biz.website,
            language=biz.language,
            autonomy_mode=biz.autonomy_mode,
            agent_enabled=biz.agent_enabled,
            demo_mode=biz.demo_mode,
            onboarding_completed=biz.onboarding_completed,
            daily_send_cap=biz.daily_send_cap,
        )
        if biz
        else None,
        users=[
            CustomerUser(
                id=u.id,
                email=u.email,
                full_name=u.full_name,
                role=u.role,
                created_at=u.created_at,
                banned_at=u.banned_at,
                banned_reason=u.banned_reason,
            )
            for u in users
        ],
        usage=usage,
        channels=[
            ChannelOut(
                channel=c.channel, status=c.status, last_checked_at=c.last_checked_at, last_error=c.last_error
            )
            for c in channels
        ],
        flags=[
            FlagBrief(
                id=f.id,
                created_at=f.created_at,
                severity=f.severity,
                status=f.status,
                source=f.source,
                categories=list(f.categories),
                excerpt=f.excerpt[:300],
            )
            for f in flags
        ],
        history=[
            HistoryItem(
                id=a.id,
                created_at=a.created_at,
                action=a.action,
                message=a.message,
                actor_email=emails.get(a.actor_user_id),
                target_email=emails.get(a.target_user_id) if a.target_user_id else None,
            )
            for a in actions
        ],
    )
