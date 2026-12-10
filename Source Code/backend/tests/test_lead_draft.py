"""The "Write with AI" button on the lead page, and manual sends through a QR-linked WhatsApp."""

import uuid

import pytest
from httpx import AsyncClient
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.enums import FirstTouchMode, LeadStatus, MessageKind, OutreachPurpose
from app.models.messaging import ChannelConnection, Message
from app.models.runs import AgentRun
from app.models.tenants import BusinessSettings, Tenant
from app.services import messaging
from tests.test_outreach import auth, make_lead, setup_tenant


@pytest.fixture(autouse=True)
def no_queue(monkeypatch: pytest.MonkeyPatch) -> list[str]:
    sent: list[str] = []

    async def fake_send(message_id: uuid.UUID, **kwargs: object) -> None:
        sent.append(str(message_id))

    monkeypatch.setattr(messaging, "enqueue_send", fake_send)
    return sent


def draft_url(lead_id: uuid.UUID) -> str:
    return f"/api/v1/outreach/leads/{lead_id}/draft"


async def count_messages(session: AsyncSession, lead_id: uuid.UUID) -> int:
    return int(
        await session.scalar(select(func.count()).select_from(Message).where(Message.lead_id == lead_id)) or 0
    )


def qr_connection(tenant_id: uuid.UUID) -> ChannelConnection:
    return ChannelConnection(
        tenant_id=tenant_id, channel="whatsapp", status="connected", config={"auth_mode": "qr_linked"}
    )


async def test_ai_drafts_for_a_new_hand_added_lead_without_saving_anything(
    client: AsyncClient, session: AsyncSession
) -> None:
    tenant = await setup_tenant(session, mode=FirstTouchMode.ASSISTED)
    lead = await make_lead(session, tenant, status=LeadStatus.NEW)

    resp = await client.post(draft_url(lead.id), headers=auth(tenant.id))
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["text"].strip() and body["rationale"]
    assert body["purpose"] == "first_touch"
    assert len(body["text"]) <= 500

    # nothing saved or sent, the status does not move
    assert await count_messages(session, lead.id) == 0
    await session.refresh(lead)
    assert lead.status == LeadStatus.NEW
    # the AI call is traced
    run = await session.get(AgentRun, uuid.UUID(body["run_id"]))
    assert run is not None and run.tenant_id == tenant.id and run.kind == "outreach_tick"


async def test_draft_is_a_followup_after_an_earlier_message(
    client: AsyncClient, session: AsyncSession
) -> None:
    tenant = await setup_tenant(session, mode=FirstTouchMode.ASSISTED)
    lead = await make_lead(session, tenant, status=LeadStatus.CONTACTED)
    await messaging.create_outbound(
        session,
        tenant_id=tenant.id,
        lead_id=lead.id,
        purpose=OutreachPurpose.FIRST_TOUCH,
        kind=MessageKind.ASSISTED,
        body="أهلاً، معاك مصنع نور.",
        needs_approval=False,
    )
    await session.flush()
    resp = await client.post(draft_url(lead.id), headers=auth(tenant.id))
    assert resp.status_code == 200, resp.text
    assert resp.json()["purpose"] == "followup"


async def test_draft_refusals_and_tenant_isolation(client: AsyncClient, session: AsyncSession) -> None:
    tenant = await setup_tenant(session)
    other = await setup_tenant(session)
    lead = await make_lead(session, tenant)

    assert (await client.post(draft_url(lead.id))).status_code == 401
    assert (await client.post(draft_url(lead.id), headers=auth(other.id))).status_code == 404
    assert (await client.post(draft_url(uuid.uuid4()), headers=auth(tenant.id))).status_code == 404

    lead.status = LeadStatus.OPTED_OUT.value
    await session.flush()
    resp = await client.post(draft_url(lead.id), headers=auth(tenant.id))
    assert resp.status_code == 400 and resp.json()["error"]["code"] == "opted_out"

    bare = Tenant(name="No ICP yet")
    session.add(bare)
    await session.flush()
    session.add(BusinessSettings(tenant_id=bare.id, company_name="Bare"))
    await session.flush()
    bare_lead = await make_lead(session, bare)
    resp = await client.post(draft_url(bare_lead.id), headers=auth(bare.id))
    assert resp.status_code == 400 and resp.json()["error"]["code"] == "no_active_icp"


async def test_qr_linked_whatsapp_sends_manual_messages_directly(
    client: AsyncClient, session: AsyncSession, no_queue: list[str]
) -> None:
    tenant = await setup_tenant(session, mode=FirstTouchMode.ASSISTED)
    lead = await make_lead(session, tenant, status=LeadStatus.NEW)
    detail_url = f"/api/v1/leads/{lead.id}"

    # no 24h window and no linked WhatsApp: direct send requires connecting WhatsApp
    detail = (await client.get(detail_url, headers=auth(tenant.id))).json()
    assert detail["can_send_direct"] is False
    resp = await client.post(f"{detail_url}/messages", json={"body": "أهلاً"}, headers=auth(tenant.id))
    assert resp.status_code == 409 and resp.json()["error"]["code"] == "channel_not_connected"
    assert no_queue == []

    # a QR-linked WhatsApp has no 24h window: the message goes out directly
    session.add(qr_connection(tenant.id))
    await session.flush()
    detail = (await client.get(detail_url, headers=auth(tenant.id))).json()
    assert detail["can_send_direct"] is True
    resp = await client.post(f"{detail_url}/messages", json={"body": "أهلاً تاني"}, headers=auth(tenant.id))
    assert resp.status_code == 201, resp.text
    body = resp.json()
    assert (body["kind"], body["wa_link"]) == ("text", None)
    assert body["status"] in ("queued", "sent", "failed")
