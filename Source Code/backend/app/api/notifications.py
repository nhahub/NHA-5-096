"""Notifications API (P4-2): list, mark read, mark all read."""

from __future__ import annotations

import uuid
from datetime import UTC, datetime

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel
from sqlalchemy import func, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.errors import NotFoundError
from app.core.security import CurrentUser, get_current_user
from app.db import get_session
from app.models.notifications import Notification

router = APIRouter(prefix="/notifications", tags=["notifications"])


class NotificationOut(BaseModel):
    id: uuid.UUID
    lead_id: uuid.UUID | None
    kind: str
    title: str
    body: str
    read_at: datetime | None
    created_at: datetime


class NotificationListOut(BaseModel):
    items: list[NotificationOut]
    total: int
    unread_count: int


def _to_out(n: Notification) -> NotificationOut:
    return NotificationOut(
        id=n.id,
        lead_id=n.lead_id,
        kind=n.kind,
        title=n.title,
        body=n.body,
        read_at=n.read_at,
        created_at=n.created_at,
    )


@router.get("", response_model=NotificationListOut)
async def list_notifications(
    unread_only: bool = False,
    page: int = Query(1, ge=1),
    page_size: int = Query(25, ge=1, le=100),
    user: CurrentUser = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
) -> NotificationListOut:
    base_filter = [Notification.tenant_id == user.tenant_id]
    unread_count = (
        await session.scalar(
            select(func.count()).select_from(Notification).where(*base_filter, Notification.read_at.is_(None))
        )
        or 0
    )

    filters = list(base_filter)
    if unread_only:
        filters.append(Notification.read_at.is_(None))

    total = await session.scalar(select(func.count()).select_from(Notification).where(*filters)) or 0
    rows = (
        (
            await session.execute(
                select(Notification)
                .where(*filters)
                .order_by(Notification.read_at.is_(None).desc(), Notification.created_at.desc())
                .offset((page - 1) * page_size)
                .limit(page_size)
            )
        )
        .scalars()
        .all()
    )

    return NotificationListOut(
        items=[_to_out(n) for n in rows],
        total=int(total),
        unread_count=int(unread_count),
    )


@router.post("/{notification_id}/read", response_model=NotificationOut)
async def mark_read(
    notification_id: uuid.UUID,
    user: CurrentUser = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
) -> NotificationOut:
    row = (
        await session.execute(
            select(Notification).where(
                Notification.id == notification_id,
                Notification.tenant_id == user.tenant_id,
            )
        )
    ).scalar_one_or_none()
    if row is None:
        raise NotFoundError("notification")
    if row.read_at is None:
        row.read_at = datetime.now(UTC)
        await session.commit()
        await session.refresh(row)
    return _to_out(row)


@router.post("/read-all")
async def mark_all_read(
    user: CurrentUser = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
) -> dict[str, int]:
    now = datetime.now(UTC)
    res = await session.execute(
        update(Notification)
        .where(Notification.tenant_id == user.tenant_id, Notification.read_at.is_(None))
        .values(read_at=now)
    )
    await session.commit()
    return {"updated": int(getattr(res, "rowcount", 0) or 0)}
