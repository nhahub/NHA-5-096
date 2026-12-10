"""Admin & Super Admin urgent notifications feed (tickets waiting, failed runs, open moderation flags)."""

from datetime import UTC, datetime, timedelta

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.security import require_admin
from app.db import get_session
from app.models.moderation import AbuseFlag
from app.models.runs import AgentRun
from app.models.support import SupportTicket
from app.models.tenants import Tenant

router = APIRouter(prefix="/admin/notifications", tags=["admin-notifications"])


class AdminNotificationItem(BaseModel):
    id: str
    kind: str
    severity: str
    title: str
    body: str
    href: str
    created_at: datetime


class AdminNotificationsOut(BaseModel):
    items: list[AdminNotificationItem]
    total: int


@router.get("", response_model=AdminNotificationsOut, dependencies=[Depends(require_admin)])
async def list_admin_notifications(
    limit: int = Query(15, ge=1, le=50),
    session: AsyncSession = Depends(get_session),
) -> AdminNotificationsOut:
    items: list[AdminNotificationItem] = []

    # 1. Open / waiting support tickets
    ticket_rows = (
        await session.execute(
            select(SupportTicket, Tenant.name)
            .join(Tenant, Tenant.id == SupportTicket.tenant_id)
            .where(SupportTicket.status != "closed")
            .order_by(SupportTicket.last_message_at.desc())
            .limit(limit)
        )
    ).all()
    for t, ws_name in ticket_rows:
        waiting = t.last_message_by == "customer"
        severity = "high" if (t.priority == "urgent" or waiting) else "medium"
        items.append(
            AdminNotificationItem(
                id=f"ticket:{t.id}:{int(t.last_message_at.timestamp())}",
                kind="ticket",
                severity=severity,
                title=f"Ticket #{t.number}: {t.subject}",
                body=(
                    f"{ws_name} · "
                    f"{'Waiting on NEXUS' if waiting else t.status.replace('_', ' ')} · "
                    f"{t.priority}"
                ),
                href=f"/admin/support/{t.id}",
                created_at=t.last_message_at,
            )
        )

    # 2. Failed agent runs in the last 7 days
    cutoff = datetime.now(UTC) - timedelta(days=7)
    failed_rows = (
        await session.execute(
            select(AgentRun, Tenant.name)
            .join(Tenant, Tenant.id == AgentRun.tenant_id)
            .where(AgentRun.status == "failed", AgentRun.created_at >= cutoff)
            .order_by(AgentRun.created_at.desc())
            .limit(limit)
        )
    ).all()
    for run, ws_name in failed_rows:
        err_preview = (run.error or "Execution failed").strip()[:90]
        items.append(
            AdminNotificationItem(
                id=f"failure:{run.id}",
                kind="failure",
                severity="high",
                title=f"Agent failure: {run.kind}",
                body=f"{ws_name} · {err_preview}",
                href=f"/admin/activity/{run.id}",
                created_at=run.created_at,
            )
        )

    # 3. Open moderation flags
    flag_rows = (
        await session.execute(
            select(AbuseFlag, Tenant.name)
            .join(Tenant, Tenant.id == AbuseFlag.tenant_id)
            .where(AbuseFlag.status == "open")
            .order_by(AbuseFlag.created_at.desc())
            .limit(limit)
        )
    ).all()
    for flag, ws_name in flag_rows:
        cats = ", ".join(str(c) for c in (flag.categories or [])[:2]) or "Policy flag"
        items.append(
            AdminNotificationItem(
                id=f"moderation:{flag.id}",
                kind="moderation",
                severity="high" if flag.severity == "high" else "medium",
                title=f"Moderation ({flag.severity}): {cats}",
                body=f"{ws_name} · {flag.excerpt[:80]}",
                href=f"/admin/moderation/{flag.id}",
                created_at=flag.created_at,
            )
        )

    items.sort(key=lambda x: x.created_at, reverse=True)
    sliced = items[:limit]
    return AdminNotificationsOut(items=sliced, total=len(items))
