"""leads-crud: POST /leads (add a lead by hand) and DELETE /leads/{id} (soft delete).

A deleted lead is hidden from the list, stats, detail, export and dashboard, its agent is paused and its
waiting drafts are rejected, but the row, its dedupe key and its opt-out stay, so it is never re-added.
"""

import uuid

import jwt
import pytest
from httpx import AsyncClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import settings
from app.models.leads import Contact, Lead
from app.models.messaging import Message
from app.models.tenants import Tenant, User


def auth(user: User) -> dict[str, str]:
    token = jwt.encode(
        {"sub": str(user.id), "tid": str(user.tenant_id), "role": "owner"},
        settings.JWT_SECRET,
        algorithm="HS256",
    )
    return {"Cookie": f"access_token={token}"}


async def make_owner(session: AsyncSession, name: str) -> User:
    tenant = Tenant(name=name)
    session.add(tenant)
    await session.flush()
    user = User(tenant_id=tenant.id, email=f"{uuid.uuid4().hex[:8]}@example.com", password_hash="x")
    session.add(user)
    await session.flush()
    return user


@pytest.fixture
async def owners(session: AsyncSession) -> tuple[User, User]:
    return await make_owner(session, "CRUD A"), await make_owner(session, "CRUD B")


async def test_create_lead_with_mobile(
    client: AsyncClient, session: AsyncSession, owners: tuple[User, User]
) -> None:
    a, _ = owners
    resp = await client.post(
        "/api/v1/leads",
        json={
            "name": "  محل بيبي لاند  ",
            "category": "Kids clothing",
            "city": "Nasr City",
            "governorate": "Cairo",
            "website": "https://babyland.com.eg/shop",
            "phone": "010 1234 5678",
            "address": "  ",
        },
        headers=auth(a),
    )
    assert resp.status_code == 201, resp.text
    body = resp.json()
    assert body["name"] == "محل بيبي لاند"
    assert body["source"] == "manual" and body["status"] == "new"
    assert body["address"] is None  # blank counts as missing
    assert body["ref_code"]

    lead = await session.get(Lead, uuid.UUID(body["id"]))
    assert lead is not None and lead.tenant_id == a.tenant_id
    assert lead.dedupe_key == "domain:babyland.com.eg"
    assert lead.domain == "babyland.com.eg"
    contacts = (await session.execute(select(Contact).where(Contact.lead_id == lead.id))).scalars().all()
    assert [(c.type, c.value, c.source, c.is_primary) for c in contacts] == [
        ("mobile", "+201012345678", "manual", True)
    ]

    listed = (await client.get("/api/v1/leads", headers=auth(a))).json()
    assert [item["id"] for item in listed["items"]] == [body["id"]]


async def test_create_lead_refuses_a_landline(client: AsyncClient, owners: tuple[User, User]) -> None:
    a, _ = owners
    landline = await client.post(
        "/api/v1/leads", json={"name": "Giza Office", "phone": "02 3333 4444"}, headers=auth(a)
    )
    assert landline.status_code == 422, landline.text
    assert landline.json()["error"]["code"] == "not_a_mobile"
    listed = (await client.get("/api/v1/leads", headers=auth(a))).json()
    assert listed["total"] == 0


@pytest.mark.parametrize(
    ("payload", "code"),
    [
        ({"name": "   ", "phone": "01012345678"}, 422),
        ({}, 422),
        ({"name": "Shop"}, 422),  # phone is required
        ({"name": "Shop", "phone": "   "}, 422),
        ({"name": "Shop", "phone": "12345"}, 422),
    ],
)
async def test_create_lead_rejects_bad_input(
    client: AsyncClient, owners: tuple[User, User], payload: dict[str, str], code: int
) -> None:
    a, _ = owners
    resp = await client.post("/api/v1/leads", json=payload, headers=auth(a))
    assert resp.status_code == code, resp.text


async def test_create_lead_rejects_duplicates(
    client: AsyncClient, session: AsyncSession, owners: tuple[User, User]
) -> None:
    a, b = owners
    first = await client.post(
        "/api/v1/leads", json={"name": "Shop One", "phone": "01012345678"}, headers=auth(a)
    )
    assert first.status_code == 201

    # Same business name + governorate is a duplicate.
    same_biz = await client.post(
        "/api/v1/leads", json={"name": "Shop One", "phone": "+20 10 9999 8888"}, headers=auth(a)
    )
    assert same_biz.status_code == 409
    assert same_biz.json()["error"]["code"] == "duplicate_lead"

    # A different business owned by the same person can share the same phone number.
    same_mobile = await client.post(
        "/api/v1/leads", json={"name": "Other name", "phone": "+20 10 1234 5678"}, headers=auth(a)
    )
    assert same_mobile.status_code == 201

    # Dedupe is per tenant: another tenant can add the same business.
    other_tenant = await client.post(
        "/api/v1/leads", json={"name": "Shop One", "phone": "01012345678"}, headers=auth(b)
    )
    assert other_tenant.status_code == 201


async def test_delete_hides_lead_everywhere_but_keeps_the_row(
    client: AsyncClient, session: AsyncSession, owners: tuple[User, User]
) -> None:
    a, _ = owners
    created = await client.post(
        "/api/v1/leads", json={"name": "Shop To Delete", "phone": "01055555555"}, headers=auth(a)
    )
    lead_id = created.json()["id"]
    kept = await client.post(
        "/api/v1/leads", json={"name": "Shop To Keep", "phone": "01066666666"}, headers=auth(a)
    )
    assert kept.status_code == 201
    session.add_all(
        [
            Message(
                tenant_id=a.tenant_id,
                lead_id=uuid.UUID(lead_id),
                direction="outbound",
                author="agent",
                kind="template",
                status=status,
                body="draft",
            )
            for status in ("pending_approval", "awaiting_manual_send", "sent")
        ]
    )
    await session.flush()

    resp = await client.delete(f"/api/v1/leads/{lead_id}", headers=auth(a))
    assert resp.status_code == 204, resp.text

    listed = (await client.get("/api/v1/leads", headers=auth(a))).json()
    assert [item["name"] for item in listed["items"]] == ["Shop To Keep"]
    stats = (await client.get("/api/v1/leads/stats", headers=auth(a))).json()
    assert stats["total"] == 1
    dashboard = (await client.get("/api/v1/dashboard", headers=auth(a))).json()
    assert dashboard["kpis"]["total_leads"] == 1
    assert (await client.get(f"/api/v1/leads/{lead_id}", headers=auth(a))).status_code == 404
    assert (await client.delete(f"/api/v1/leads/{lead_id}", headers=auth(a))).status_code == 404

    lead = await session.get(Lead, uuid.UUID(lead_id))
    assert lead is not None
    await session.refresh(lead)
    assert lead.deleted_at is not None and lead.agent_paused is True and lead.next_action_at is None
    assert lead.dedupe_key is None
    statuses = sorted(
        (await session.execute(select(Message.status).where(Message.lead_id == lead.id))).scalars().all()
    )
    assert statuses == ["rejected", "rejected", "sent"]

    # Deleting a lead clears its dedupe_key so the business or phone can be added again later.
    again = await client.post(
        "/api/v1/leads", json={"name": "Shop To Delete", "phone": "01055555555"}, headers=auth(a)
    )
    assert again.status_code == 201


async def test_delete_is_tenant_scoped(
    client: AsyncClient, session: AsyncSession, owners: tuple[User, User]
) -> None:
    a, b = owners
    created = await client.post(
        "/api/v1/leads", json={"name": "Tenant A Shop", "phone": "01077777777"}, headers=auth(a)
    )
    lead_id = created.json()["id"]

    assert (await client.delete(f"/api/v1/leads/{lead_id}", headers=auth(b))).status_code == 404
    assert (await client.delete(f"/api/v1/leads/{lead_id}")).status_code == 401
    assert (await client.post("/api/v1/leads", json={"name": "x", "phone": "01088888888"})).status_code == 401

    # A tenant id in the body is ignored: the lead always lands in the caller's tenant.
    sneaky = await client.post(
        "/api/v1/leads",
        json={"name": "Sneaky", "phone": "01099999999", "tenant_id": str(a.tenant_id)},
        headers=auth(b),
    )
    assert sneaky.status_code == 201
    sneaky_lead = await session.get(Lead, uuid.UUID(sneaky.json()["id"]))
    assert sneaky_lead is not None and sneaky_lead.tenant_id == b.tenant_id

    lead = await session.get(Lead, uuid.UUID(lead_id))
    assert lead is not None
    await session.refresh(lead)
    assert lead.deleted_at is None
    listed = (await client.get("/api/v1/leads", headers=auth(a))).json()
    assert [item["id"] for item in listed["items"]] == [lead_id]
