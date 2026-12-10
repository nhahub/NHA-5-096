"""Dashboard API (P4-2): KPIs, agent status, attention queue, hot leads, and latest notifications."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from typing import Any

from fastapi import APIRouter, Depends
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.security import CurrentUser, get_current_user
from app.core.tenancy import get_settings_for
from app.db import get_session
from app.models.enums import LeadStatus, MessageDirection, MessageStatus
from app.models.leads import Lead
from app.models.messaging import Message
from app.models.notifications import Notification
from app.models.runs import AgentRun

router = APIRouter(prefix="/dashboard", tags=["dashboard"])

HOT_STATUSES = (
    LeadStatus.INTERESTED.value,
    LeadStatus.WANTS_OFFER.value,
    LeadStatus.WANTS_MANAGEMENT.value,
)
QUALIFIED_OR_LATER = tuple(s.value for s in LeadStatus if s not in {LeadStatus.NEW, LeadStatus.DISQUALIFIED})
SENT_STATUSES = (
    MessageStatus.SENT.value,
    MessageStatus.DELIVERED.value,
    MessageStatus.READ.value,
)


@router.get("")
async def get_dashboard(
    user: CurrentUser = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
) -> dict[str, Any]:
    tid = user.tenant_id
    biz = await get_settings_for(session, tid)

    now = datetime.now(UTC)
    today_start = now.replace(hour=0, minute=0, second=0, microsecond=0)
    week_start = today_start - timedelta(days=7)

    total_leads = (
        await session.scalar(
            select(func.count()).select_from(Lead).where(Lead.tenant_id == tid, Lead.deleted_at.is_(None))
        )
        or 0
    )
    today_new = (
        await session.scalar(
            select(func.count())
            .select_from(Lead)
            .where(Lead.tenant_id == tid, Lead.deleted_at.is_(None), Lead.created_at >= today_start)
        )
        or 0
    )
    week_new = (
        await session.scalar(
            select(func.count())
            .select_from(Lead)
            .where(Lead.tenant_id == tid, Lead.deleted_at.is_(None), Lead.created_at >= week_start)
        )
        or 0
    )
    qualified_count = (
        await session.scalar(
            select(func.count())
            .select_from(Lead)
            .where(Lead.tenant_id == tid, Lead.deleted_at.is_(None), Lead.status.in_(QUALIFIED_OR_LATER))
        )
        or 0
    )
    won_count = (
        await session.scalar(
            select(func.count())
            .select_from(Lead)
            .where(Lead.tenant_id == tid, Lead.deleted_at.is_(None), Lead.status == LeadStatus.WON.value)
        )
        or 0
    )
    wants_management = (
        await session.scalar(
            select(func.count())
            .select_from(Lead)
            .where(
                Lead.tenant_id == tid,
                Lead.deleted_at.is_(None),
                Lead.status == LeadStatus.WANTS_MANAGEMENT.value,
            )
        )
        or 0
    )
    hot_leads_count = (
        await session.scalar(
            select(func.count())
            .select_from(Lead)
            .where(Lead.tenant_id == tid, Lead.deleted_at.is_(None), Lead.status.in_(HOT_STATUSES))
        )
        or 0
    )

    messages_sent = (
        await session.scalar(
            select(func.count())
            .select_from(Message)
            .where(
                Message.tenant_id == tid,
                Message.direction == MessageDirection.OUTBOUND.value,
                Message.status.in_(SENT_STATUSES),
            )
        )
        or 0
    )
    replies_count = (
        await session.scalar(
            select(func.count())
            .select_from(Message)
            .where(Message.tenant_id == tid, Message.direction == MessageDirection.INBOUND.value)
        )
        or 0
    )
    pending_approvals = (
        await session.scalar(
            select(func.count())
            .select_from(Message)
            .where(Message.tenant_id == tid, Message.status == MessageStatus.PENDING_APPROVAL.value)
        )
        or 0
    )
    assisted_waiting = (
        await session.scalar(
            select(func.count())
            .select_from(Message)
            .where(Message.tenant_id == tid, Message.status == MessageStatus.AWAITING_MANUAL_SEND.value)
        )
        or 0
    )

    week_cost_raw = (
        await session.scalar(
            select(func.coalesce(func.sum(AgentRun.total_cost_usd), 0.0)).where(
                AgentRun.tenant_id == tid, AgentRun.created_at >= week_start
            )
        )
        or 0.0
    )
    last_run = (
        await session.execute(
            select(AgentRun).where(AgentRun.tenant_id == tid).order_by(AgentRun.created_at.desc()).limit(1)
        )
    ).scalar_one_or_none()

    hot_leads = (
        (
            await session.execute(
                select(Lead)
                .where(Lead.tenant_id == tid, Lead.deleted_at.is_(None), Lead.status.in_(HOT_STATUSES))
                .order_by(Lead.last_inbound_at.desc().nullslast(), Lead.created_at.desc())
                .limit(5)
            )
        )
        .scalars()
        .all()
    )

    notifications = (
        (
            await session.execute(
                select(Notification)
                .where(Notification.tenant_id == tid)
                .order_by(Notification.created_at.desc())
                .limit(5)
            )
        )
        .scalars()
        .all()
    )
    unread_notifications = (
        await session.scalar(
            select(func.count())
            .select_from(Notification)
            .where(Notification.tenant_id == tid, Notification.read_at.is_(None))
        )
        or 0
    )

    next_run_dt = today_start + timedelta(days=1, hours=7)  # 09:00 Africa/Cairo

    return {
        "kpis": {
            "today_new_leads": int(today_new),
            "week_new_leads": int(week_new),
            "total_leads": int(total_leads),
            "qualified_leads": int(qualified_count),
            "messages_sent": int(messages_sent),
            "replies": int(replies_count),
            "hot_leads": int(hot_leads_count),
            "won_leads": int(won_count),
            "week_llm_cost_usd": round(float(week_cost_raw), 6),
        },
        "agent": {
            "enabled": biz.agent_enabled,
            "demo_mode": biz.demo_mode,
            "autonomy_mode": biz.autonomy_mode,
            "first_touch_mode": biz.first_touch_mode,
            "last_run": (
                {
                    "id": str(last_run.id),
                    "kind": last_run.kind,
                    "status": last_run.status,
                    "created_at": last_run.created_at,
                    "output_summary": last_run.output_summary,
                }
                if last_run
                else None
            ),
            "next_scheduled_run": next_run_dt if biz.agent_enabled else None,
        },
        "attention": {
            "pending_approvals": int(pending_approvals),
            "assisted_waiting": int(assisted_waiting),
            "wants_management": int(wants_management),
        },
        "latest_hot_leads": [
            {
                "id": str(lead.id),
                "name": lead.name,
                "governorate": lead.governorate,
                "city": lead.city,
                "status": lead.status,
                "score": lead.score,
                "last_inbound_at": lead.last_inbound_at,
            }
            for lead in hot_leads
        ],
        "latest_notifications": [
            {
                "id": str(n.id),
                "lead_id": str(n.lead_id) if n.lead_id else None,
                "kind": n.kind,
                "title": n.title,
                "body": n.body,
                "read_at": n.read_at,
                "created_at": n.created_at,
            }
            for n in notifications
        ],
        "unread_notifications_count": int(unread_notifications),
    }
