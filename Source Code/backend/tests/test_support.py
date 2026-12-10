"""Support tickets: the customer side (/support), the admin inbox (/admin/support), tenant isolation."""

import uuid

import jwt
from httpx import AsyncClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import settings as app_settings
from app.core.security import hash_password
from app.core.tenancy import get_settings_for
from app.models.notifications import Notification
from app.models.tenants import Tenant, User
from app.services import support as support_service

API = "/api/v1"


async def make_user(session: AsyncSession, role: str, *, tenant: Tenant | None = None) -> User:
    if tenant is None:
        tenant = Tenant(name=f"{role} workspace {uuid.uuid4().hex[:6]}")
        session.add(tenant)
        await session.flush()
    user = User(
        tenant_id=tenant.id,
        email=f"{role}-{uuid.uuid4().hex[:8]}@example.com",
        password_hash=hash_password("Test-password-123"),
        full_name=role.title(),
        role=role,
    )
    session.add(user)
    await session.flush()
    await get_settings_for(session, tenant.id)
    await session.commit()
    return user


def as_user(user: User, role: str | None = None) -> dict[str, str]:
    claims = {"sub": str(user.id), "tid": str(user.tenant_id), "role": role or user.role}
    return {"Cookie": f"access_token={jwt.encode(claims, app_settings.JWT_SECRET, 'HS256')}"}


async def open_ticket(client: AsyncClient, user: User, subject: str = "WhatsApp QR does not show") -> dict:  # type: ignore[type-arg]
    resp = await client.post(
        f"{API}/support/tickets",
        headers=as_user(user),
        json={"subject": subject, "category": "whatsapp", "body": "I click Connect and nothing appears."},
    )
    assert resp.status_code == 201, resp.text
    return resp.json()  # type: ignore[no-any-return]


# ---------------------------------------------------------------------------------------------- customer


async def test_customer_opens_and_reads_a_ticket(client: AsyncClient, session: AsyncSession) -> None:
    owner = await make_user(session, "owner")
    ticket = await open_ticket(client, owner)
    assert ticket["status"] == "open"
    assert ticket["number"] > 0
    assert ticket["has_new_reply"] is False
    assert [m["author_side"] for m in ticket["messages"]] == ["customer"]
    assert ticket["messages"][0]["is_you"] is True

    listed = (await client.get(f"{API}/support/tickets", headers=as_user(owner))).json()
    assert listed["total"] == 1
    assert listed["items"][0]["message_count"] == 1


async def test_tickets_are_isolated_per_workspace(client: AsyncClient, session: AsyncSession) -> None:
    owner = await make_user(session, "owner")
    other = await make_user(session, "owner")
    ticket = await open_ticket(client, owner)

    assert (await client.get(f"{API}/support/tickets", headers=as_user(other))).json()["total"] == 0
    for method, path, body in [
        ("GET", f"/support/tickets/{ticket['id']}", None),
        ("POST", f"/support/tickets/{ticket['id']}/messages", {"body": "hi"}),
        ("POST", f"/support/tickets/{ticket['id']}/close", None),
    ]:
        resp = await client.request(method, f"{API}{path}", headers=as_user(other), json=body)
        assert resp.status_code == 404, (path, resp.text)

    # A teammate in the same workspace sees it.
    teammate = await make_user(session, "member", tenant=await session.get(Tenant, owner.tenant_id))
    assert (
        await client.get(f"{API}/support/tickets/{ticket['id']}", headers=as_user(teammate))
    ).status_code == 200


async def test_support_requires_login_and_admins_use_the_inbox(
    client: AsyncClient, session: AsyncSession
) -> None:
    assert (await client.get(f"{API}/support/tickets")).status_code == 401
    admin = await make_user(session, "platform_admin")
    assert (await client.get(f"{API}/support/tickets", headers=as_user(admin))).status_code == 403


async def test_open_ticket_limit(client: AsyncClient, session: AsyncSession) -> None:
    owner = await make_user(session, "owner")
    for i in range(support_service.MAX_OPEN_TICKETS):
        await open_ticket(client, owner, subject=f"Problem number {i}")
    resp = await client.post(
        f"{API}/support/tickets",
        headers=as_user(owner),
        json={"subject": "One more", "category": "other", "body": "Another problem here."},
    )
    assert resp.status_code == 409
    assert resp.json()["error"]["code"] == "too_many_open_tickets"


async def test_ticket_validation(client: AsyncClient, session: AsyncSession) -> None:
    owner = await make_user(session, "owner")
    bad = [
        {"subject": "x", "category": "other", "body": "long enough body"},
        {"subject": "Valid subject", "category": "billing", "body": "long enough body"},
        {"subject": "Valid subject", "category": "other", "body": "x" * 5001},
    ]
    for body in bad:
        assert (
            await client.post(f"{API}/support/tickets", headers=as_user(owner), json=body)
        ).status_code == 422


# ---------------------------------------------------------------------------------------------- admin inbox


async def test_admin_inbox_conversation(client: AsyncClient, session: AsyncSession) -> None:
    owner = await make_user(session, "owner")
    admin = await make_user(session, "platform_admin")
    ticket = await open_ticket(client, owner)
    tid = ticket["id"]

    inbox = (await client.get(f"{API}/admin/support/tickets", headers=as_user(admin))).json()
    row = next(t for t in inbox["items"] if t["id"] == tid)
    assert row["needs_reply"] is True
    assert row["requester"]["email"] == owner.email
    assert inbox["counts"]["needs_reply"] >= 1

    # Admin answers: the ticket waits for the customer, is assigned, and the workspace is notified.
    resp = await client.post(
        f"{API}/admin/support/tickets/{tid}/messages",
        headers=as_user(admin),
        json={"body": "Please log out of WhatsApp Web on other devices and try again."},
    )
    assert resp.status_code == 201, resp.text
    detail = (await client.get(f"{API}/admin/support/tickets/{tid}", headers=as_user(admin))).json()
    assert detail["status"] == "waiting_customer"
    assert detail["needs_reply"] is False
    assert detail["assignee"]["id"] == str(admin.id)
    assert [m["author_side"] for m in detail["messages"]] == ["customer", "admin"]
    notes = list(
        await session.scalars(
            select(Notification).where(
                Notification.tenant_id == owner.tenant_id, Notification.kind == "support_reply"
            )
        )
    )
    assert len(notes) == 1
    assert f"#{ticket['number']}" in notes[0].title

    # Customer sees a new reply, from the team (not the admin's name), and reading it clears the marker.
    mine = (await client.get(f"{API}/support/tickets", headers=as_user(owner))).json()["items"][0]
    assert mine["has_new_reply"] is True
    seen = (await client.get(f"{API}/support/tickets/{tid}", headers=as_user(owner))).json()
    assert seen["messages"][1]["author_name"] == "NEXUS Support"
    assert seen["has_new_reply"] is False
    mine = (await client.get(f"{API}/support/tickets", headers=as_user(owner))).json()["items"][0]
    assert mine["has_new_reply"] is False

    # Customer replies: back to open, needs a reply again.
    await client.post(
        f"{API}/support/tickets/{tid}/messages", headers=as_user(owner), json={"body": "Still broken"}
    )
    detail = (await client.get(f"{API}/admin/support/tickets/{tid}", headers=as_user(admin))).json()
    assert detail["status"] == "open"
    assert detail["needs_reply"] is True

    # Resolve; the customer closes; replying reopens it.
    resp = await client.patch(
        f"{API}/admin/support/tickets/{tid}",
        headers=as_user(admin),
        json={"status": "resolved", "priority": "high"},
    )
    assert resp.json()["status"] == "resolved"
    assert resp.json()["closed_at"] is not None
    assert resp.json()["priority"] == "high"
    closed = await client.post(f"{API}/support/tickets/{tid}/close", headers=as_user(owner))
    assert closed.json()["status"] == "closed"
    await client.post(f"{API}/support/tickets/{tid}/messages", headers=as_user(owner), json={"body": "Again"})
    reopened = (await client.get(f"{API}/support/tickets/{tid}", headers=as_user(owner))).json()
    assert reopened["status"] == "open"
    assert reopened["closed_at"] is None


async def test_admin_filters_search_and_assign(client: AsyncClient, session: AsyncSession) -> None:
    owner = await make_user(session, "owner")
    super_admin = await make_user(session, "super_admin")
    a = await open_ticket(client, owner, subject="Leads are not appearing")
    b = await open_ticket(client, owner, subject="Agent writes in English 100%_")

    resp = await client.patch(
        f"{API}/admin/support/tickets/{a['id']}", headers=as_user(super_admin), json={"assign": "me"}
    )
    assert resp.json()["status"] == "in_progress"
    assert resp.json()["assignee"]["id"] == str(super_admin.id)
    assert [t["id"] for t in resp.json()["recent_tickets"]] == [b["id"]]

    await client.patch(
        f"{API}/admin/support/tickets/{b['id']}", headers=as_user(super_admin), json={"priority": "urgent"}
    )
    urgent = (
        await client.get(
            f"{API}/admin/support/tickets",
            params={"priority": "urgent", "q": owner.email},
            headers=as_user(super_admin),
        )
    ).json()
    assert [t["id"] for t in urgent["items"]] == [b["id"]]
    assert urgent["counts"]["urgent"] >= 1

    mine = (await client.get(f"{API}/admin/support/tickets?mine=true", headers=as_user(super_admin))).json()
    assert [t["id"] for t in mine["items"]] == [a["id"]]
    assert mine["counts"]["mine"] == 1

    # Search treats % and _ literally, and matches #number and the requester's email.
    found = (
        await client.get(f"{API}/admin/support/tickets", params={"q": "100%_"}, headers=as_user(super_admin))
    ).json()
    assert [t["id"] for t in found["items"]] == [b["id"]]
    found = (
        await client.get(
            f"{API}/admin/support/tickets", params={"q": f"#{a['number']}"}, headers=as_user(super_admin)
        )
    ).json()
    assert a["id"] in [t["id"] for t in found["items"]]
    found = (
        await client.get(
            f"{API}/admin/support/tickets", params={"q": owner.email}, headers=as_user(super_admin)
        )
    ).json()
    assert found["total"] == 2

    await client.patch(
        f"{API}/admin/support/tickets/{b['id']}", headers=as_user(super_admin), json={"status": "closed"}
    )
    active = (
        await client.get(
            f"{API}/admin/support/tickets", params={"q": owner.email}, headers=as_user(super_admin)
        )
    ).json()
    assert [t["id"] for t in active["items"]] == [a["id"]]
    closed = (
        await client.get(
            f"{API}/admin/support/tickets",
            params={"q": owner.email, "status": "closed"},
            headers=as_user(super_admin),
        )
    ).json()
    assert [t["id"] for t in closed["items"]] == [b["id"]]


async def test_admin_inbox_access(client: AsyncClient, session: AsyncSession) -> None:
    owner = await make_user(session, "owner")
    ticket = await open_ticket(client, owner)
    paths = [
        ("GET", "/admin/support/tickets", None),
        ("GET", f"/admin/support/tickets/{ticket['id']}", None),
        ("POST", f"/admin/support/tickets/{ticket['id']}/messages", {"body": "hi"}),
        ("PATCH", f"/admin/support/tickets/{ticket['id']}", {"status": "closed"}),
    ]
    for method, path, body in paths:
        assert (await client.request(method, f"{API}{path}", json=body)).status_code == 401
        # A customer, even one who lies about the role in the token, is refused.
        resp = await client.request(method, f"{API}{path}", headers=as_user(owner, "super_admin"), json=body)
        assert resp.status_code == 403, path
    admin = await make_user(session, "platform_admin")
    missing = await client.get(f"{API}/admin/support/tickets/{uuid.uuid4()}", headers=as_user(admin))
    assert missing.status_code == 404
