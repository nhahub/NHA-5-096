"""Owner notifications (CONTRACTS section 9, P4-2): in-app only (the bell in the dashboard)."""

from __future__ import annotations

import logging
import uuid

from sqlalchemy.ext.asyncio import AsyncSession

from app.models.notifications import NOTIFICATION_KINDS, Notification

logger = logging.getLogger("app.services.notifications")


async def notify_owner(
    session: AsyncSession,
    *,
    tenant_id: uuid.UUID,
    kind: str,
    title: str,
    body: str,
    lead_id: uuid.UUID | None = None,
) -> Notification:
    normalized_kind = (
        kind if kind in NOTIFICATION_KINDS else ("wants_management" if kind == "escalation" else "hot_lead")
    )
    row = Notification(
        tenant_id=tenant_id,
        kind=normalized_kind,
        title=title,
        body=body,
        lead_id=lead_id,
    )
    session.add(row)
    await session.flush()
    return row
