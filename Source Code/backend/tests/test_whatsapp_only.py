"""WhatsApp is the only messaging channel: no other channel can be listed, connected or stored."""

import uuid

import jwt
import pytest
from httpx import AsyncClient
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.adapters import registry
from app.config import settings as app_settings
from app.main import app
from app.models.enums import ChannelType
from app.models.messaging import ChannelConnection
from app.models.notifications import Notification
from app.models.tenants import Tenant
from app.services.notifications import notify_owner


def auth(tenant_id: uuid.UUID, role: str = "owner") -> dict[str, str]:
    token = jwt.encode(
        {"sub": str(uuid.uuid4()), "tid": str(tenant_id), "role": role}, app_settings.JWT_SECRET, "HS256"
    )
    return {"Cookie": f"access_token={token}"}


@pytest.fixture
async def tenant(session: AsyncSession) -> Tenant:
    row = Tenant(name="WhatsApp only")
    session.add(row)
    await session.flush()
    return row


def test_whatsapp_is_the_only_channel_type() -> None:
    assert [c.value for c in ChannelType] == ["whatsapp", "whatsapp_voice"]


def test_no_telegram_or_notifier_in_the_adapter_registry() -> None:
    assert not hasattr(registry, "get_notifier")


def test_no_routes_for_removed_channels() -> None:
    paths = list(app.openapi()["paths"])
    channel_paths = [p for p in paths if p.startswith("/api/v1/channels")]
    assert channel_paths, "the WhatsApp channel routes should still exist"
    assert not [p for p in paths if "telegram" in p]
    assert not [p for p in channel_paths if "oauth" in p or "/email" in p]


async def test_channels_list_has_only_whatsapp(client: AsyncClient, tenant: Tenant) -> None:
    resp = await client.get("/api/v1/channels", headers=auth(tenant.id))
    assert resp.status_code == 200
    assert [item["channel"] for item in resp.json()["items"]] == ["whatsapp", "whatsapp_voice"]


@pytest.mark.parametrize("channel", ["telegram", "email", "facebook", "instagram", "twitter", "phone"])
async def test_other_channels_cannot_be_connected(client: AsyncClient, tenant: Tenant, channel: str) -> None:
    resp = await client.post(
        f"/api/v1/channels/{channel}/authorize",
        json={"account_label": "x", "secrets": {"token": "x"}},
        headers=auth(tenant.id),
    )
    assert resp.status_code == 422
    resp = await client.delete(f"/api/v1/channels/{channel}", headers=auth(tenant.id))
    assert resp.status_code == 422


async def test_database_rejects_other_channels(session: AsyncSession, tenant: Tenant) -> None:
    session.add(ChannelConnection(tenant_id=tenant.id, channel="telegram", status="disconnected", config={}))
    with pytest.raises(IntegrityError):
        await session.flush()
    await session.rollback()


async def test_owner_notifications_are_in_app_only(session: AsyncSession, tenant: Tenant) -> None:
    row = await notify_owner(
        session, tenant_id=tenant.id, kind="hot_lead", title="Hot lead", body="Interested"
    )
    stored = (await session.execute(select(Notification).where(Notification.id == row.id))).scalar_one()
    assert stored.kind == "hot_lead"
    assert not hasattr(stored, "telegram_sent_at")
