"""POST /leads/bulk-delete and /leads/bulk-status: the Leads page checkboxes.

Bulk delete hides each lead exactly like DELETE /leads/{id} (agent paused, waiting drafts rejected, dedupe key
freed). Bulk status goes through lead_state.transition (history written) and never moves an opted-out lead.
Both only ever touch the caller's tenant.
"""

import uuid

from httpx import AsyncClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.leads import Lead, LeadStatusHistory
from app.models.messaging import Message
from app.models.tenants import User
from tests.test_leads_crud import auth, make_owner


async def _lead(client: AsyncClient, user: User, name: str, phone: str) -> uuid.UUID:
    resp = await client.post("/api/v1/leads", json={"name": name, "phone": phone}, headers=auth(user))
    assert resp.status_code == 201, resp.text
    return uuid.UUID(resp.json()["id"])


async def test_bulk_delete_hides_selected_leads_like_single_delete(
    client: AsyncClient, session: AsyncSession
) -> None:
    a = await make_owner(session, "Bulk A")
    b = await make_owner(session, "Bulk B")
    one = await _lead(client, a, "Bulk One", "01011112222")
    two = await _lead(client, a, "Bulk Two", "01011113333")
    keep = await _lead(client, a, "Bulk Keep", "01011114444")
    other_tenant = await _lead(client, b, "Other Tenant", "01011115555")
    session.add(
        Message(
            tenant_id=a.tenant_id,
            lead_id=one,
            direction="outbound",
            author="agent",
            kind="template",
            status="pending_approval",
            body="draft",
        )
    )
    await session.flush()

    resp = await client.post(
        "/api/v1/leads/bulk-delete",
        json={"lead_ids": [str(one), str(two), str(other_tenant)]},
        headers=auth(a),
    )
    assert resp.status_code == 200, resp.text
    assert resp.json() == {"deleted": 2}  # the other tenant's lead is never touched

    listed = (await client.get("/api/v1/leads", headers=auth(a))).json()
    assert [item["id"] for item in listed["items"]] == [str(keep)]
    for lead_id in (one, two):
        lead = await session.get(Lead, lead_id)
        assert lead is not None
        await session.refresh(lead)
        assert lead.deleted_at is not None and lead.agent_paused and lead.next_action_at is None
        assert lead.dedupe_key is None
    draft = (await session.execute(select(Message.status).where(Message.lead_id == one))).scalar_one()
    assert draft == "rejected"
    still_there = await session.get(Lead, other_tenant)
    assert still_there is not None
    await session.refresh(still_there)
    assert still_there.deleted_at is None

    # deleted businesses can be added again by hand
    assert (await _lead(client, a, "Bulk One", "01011112222")) != one


async def test_bulk_delete_select_all_uses_the_list_filters(
    client: AsyncClient, session: AsyncSession
) -> None:
    a = await make_owner(session, "Bulk Filters")
    await _lead(client, a, "Demo Pharmacy", "01022221111")
    await _lead(client, a, "Demo Restaurant", "01022222222")
    keep = await _lead(client, a, "Real Shop", "01022223333")

    resp = await client.post(
        "/api/v1/leads/bulk-delete", json={"select_all": True, "q": "Demo"}, headers=auth(a)
    )
    assert resp.json() == {"deleted": 2}
    listed = (await client.get("/api/v1/leads", headers=auth(a))).json()
    assert [item["id"] for item in listed["items"]] == [str(keep)]

    assert (await client.post("/api/v1/leads/bulk-delete", json={}, headers=auth(a))).json() == {"deleted": 0}
    assert (await client.post("/api/v1/leads/bulk-delete", json={"select_all": True})).status_code == 401


async def test_bulk_status_writes_history_and_skips_opted_out(
    client: AsyncClient, session: AsyncSession
) -> None:
    a = await make_owner(session, "Bulk Status")
    moved = await _lead(client, a, "Move Me", "01033331111")
    opted = await _lead(client, a, "Opted Out", "01033332222")
    lead = await session.get(Lead, opted)
    assert lead is not None
    lead.status = "opted_out"  # test setup only
    await session.flush()

    resp = await client.post(
        "/api/v1/leads/bulk-status",
        json={"lead_ids": [str(moved), str(opted)], "status": "qualified"},
        headers=auth(a),
    )
    assert resp.status_code == 200, resp.text
    assert resp.json() == {"updated": 1, "skipped_opted_out": 1}

    rows = (await session.execute(select(Lead.id, Lead.status).where(Lead.id.in_([moved, opted])))).all()
    statuses = {row.id: row.status for row in rows}
    assert statuses == {moved: "qualified", opted: "opted_out"}
    history = (
        await session.execute(
            select(LeadStatusHistory.to_status, LeadStatusHistory.actor).where(
                LeadStatusHistory.lead_id == moved, LeadStatusHistory.to_status == "qualified"
            )
        )
    ).all()
    assert [(h.to_status, h.actor) for h in history] == [("qualified", "user")]
