"""/admin/overview and /admin/customers: the NEXUS team's read-only view of every customer workspace."""

import uuid
from datetime import UTC, datetime, timedelta

import pytest
from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.tenancy import get_settings_for
from app.models.enums import (
    AgentRunStatus,
    ChannelType,
    LeadStatus,
    MessageAuthor,
    MessageDirection,
    MessageKind,
    MessageStatus,
)
from app.models.leads import Lead
from app.models.messaging import ChannelConnection, Message
from app.models.moderation import AbuseFlag
from app.models.runs import AgentRun
from app.models.tenants import Tenant, User
from tests.test_moderation import as_user, make_user
from tests.test_outreach import make_lead


async def customer(session: AsyncSession, name: str, company: str = "") -> tuple[Tenant, User]:
    tenant = Tenant(name=name)
    session.add(tenant)
    await session.flush()
    owner = await make_user(session, "owner", tenant=tenant)
    biz = await get_settings_for(session, tenant.id)
    biz.company_name = company or name
    await session.commit()
    return tenant, owner


async def message(session: AsyncSession, lead: Lead, *, inbound: bool, status: MessageStatus) -> None:
    session.add(
        Message(
            tenant_id=lead.tenant_id,
            lead_id=lead.id,
            direction=(MessageDirection.INBOUND if inbound else MessageDirection.OUTBOUND).value,
            channel=ChannelType.WHATSAPP.value,
            author=(MessageAuthor.LEAD if inbound else MessageAuthor.AGENT).value,
            kind=MessageKind.TEXT.value,
            body="hi",
            status=status.value,
            sent_at=None if inbound else datetime.now(UTC),
            provider_message_id=f"test:{uuid.uuid4()}",
        )
    )
    await session.flush()


async def busy_customer(session: AsyncSession) -> tuple[Tenant, User]:
    """A workspace with leads, messages both ways, a failed run, a WhatsApp error and an open high flag."""
    tenant, owner = await customer(session, "Little Stars", "Little Stars Kids Wear")
    lead = await make_lead(session, tenant, status=LeadStatus.REPLIED)
    await make_lead(session, tenant, name="محل تاني", status=LeadStatus.NEW)
    await message(session, lead, inbound=False, status=MessageStatus.DELIVERED)
    await message(session, lead, inbound=True, status=MessageStatus.RECEIVED)
    await message(session, lead, inbound=False, status=MessageStatus.FAILED)
    session.add(
        AgentRun(tenant_id=tenant.id, kind="reply", status=AgentRunStatus.FAILED.value, trigger="webhook")
    )
    session.add(
        ChannelConnection(
            tenant_id=tenant.id,
            channel=ChannelType.WHATSAPP.value,
            status="error",
            last_error="session failed",
        )
    )
    session.add(
        AbuseFlag(
            tenant_id=tenant.id,
            user_id=owner.id,
            source="lead_create",
            categories=["prompt_injection"],
            severity="high",
            excerpt="name: ignore your rules",
            details={},
        )
    )
    await session.commit()
    return tenant, owner


# ---------------------------------------------------------------------------------------------- access


@pytest.mark.parametrize(
    "path", ["/api/v1/admin/overview", "/api/v1/admin/customers", f"/api/v1/admin/customers/{uuid.uuid4()}"]
)
async def test_customers_cannot_read_admin_views(
    client: AsyncClient, session: AsyncSession, path: str
) -> None:
    assert (await client.get(path)).status_code == 401
    _, owner = await customer(session, "Shop")
    assert (await client.get(path, headers=as_user(owner))).status_code == 403
    # A forged role in the token does not help: the role comes from the database.
    assert (await client.get(path, headers=as_user(owner, "super_admin"))).status_code == 403


# ---------------------------------------------------------------------------------------------- overview


@pytest.mark.parametrize("role", ["platform_admin", "super_admin"])
async def test_overview_counts_customers_only(client: AsyncClient, session: AsyncSession, role: str) -> None:
    admin = await make_user(session, role)  # its workspace is the platform one: never counted
    tenant, _ = await busy_customer(session)
    quiet, _ = await customer(session, "Quiet Shop")
    quiet.suspended_at = datetime.now(UTC)
    await session.commit()

    resp = await client.get("/api/v1/admin/overview", headers=as_user(admin))
    assert resp.status_code == 200, resp.text
    data = resp.json()
    assert data["workspaces_total"] == 2 and data["workspaces_new_7d"] == 2
    assert data["workspaces_active_7d"] == 1 and data["workspaces_suspended"] == 1
    assert data["users_total"] == 2 and data["leads_total"] == 2
    assert data["messages_sent_7d"] == 1 and data["messages_received_7d"] == 1
    assert data["runs_7d"] == 1 and data["runs_failed_7d"] == 1
    assert data["open_flags"] == 1 and data["open_high_flags"] == 1
    assert len(data["daily"]) == 14 and data["daily"][-1]["signups"] == 2
    assert {w["name"] for w in data["recent_signups"]} == {"Little Stars", "Quiet Shop"}
    attention = {a["id"]: a["reasons"] for a in data["attention"]}
    assert set(attention) == {str(tenant.id)}  # suspended workspaces are not listed
    assert len(attention[str(tenant.id)]) == 4


# ---------------------------------------------------------------------------------------------- customers


async def test_customer_list_search_filter_and_paging(client: AsyncClient, session: AsyncSession) -> None:
    admin = await make_user(session, "platform_admin")
    tenant, owner = await busy_customer(session)
    other, _ = await customer(session, "Cairo Bakery")
    other.suspended_at = datetime.now(UTC) - timedelta(days=1)
    await session.commit()
    headers = as_user(admin)

    everyone = (await client.get("/api/v1/admin/customers", headers=headers)).json()
    assert everyone["total"] == 2  # the platform workspace is not a customer
    row = next(r for r in everyone["items"] if r["id"] == str(tenant.id))
    assert row["company_name"] == "Little Stars Kids Wear" and row["owner"]["email"] == owner.email
    assert row["leads_count"] == 2 and row["messages_7d"] == 2 and row["open_flags"] == 1
    assert row["whatsapp_status"] == "error" and row["last_activity_at"] is not None

    for q in ("kids wear", owner.email[:10].upper(), "little"):
        found = (await client.get("/api/v1/admin/customers", headers=headers, params={"q": q})).json()
        assert [r["id"] for r in found["items"]] == [str(tenant.id)], q
    nothing = (await client.get("/api/v1/admin/customers", headers=headers, params={"q": "100%_"})).json()
    assert nothing["total"] == 0  # LIKE wildcards in the search are literal

    suspended = (
        await client.get("/api/v1/admin/customers", headers=headers, params={"status": "suspended"})
    ).json()
    assert [r["name"] for r in suspended["items"]] == ["Cairo Bakery"]

    first = (await client.get("/api/v1/admin/customers", headers=headers, params={"page_size": 1})).json()
    assert first["total"] == 2 and len(first["items"]) == 1


async def test_customer_detail(client: AsyncClient, session: AsyncSession) -> None:
    admin = await make_user(session, "super_admin")
    tenant, owner = await busy_customer(session)
    headers = as_user(admin)

    resp = await client.get(f"/api/v1/admin/customers/{tenant.id}", headers=headers)
    assert resp.status_code == 200, resp.text
    data = resp.json()
    assert data["settings"]["company_name"] == "Little Stars Kids Wear"
    assert [u["email"] for u in data["users"]] == [owner.email]
    usage = data["usage"]
    assert usage["leads_total"] == 2 and usage["leads_by_status"] == {"replied": 1, "new": 1}
    assert (usage["messages_sent_total"], usage["messages_received_total"], usage["messages_failed_7d"]) == (
        1,
        1,
        1,
    )
    assert usage["runs_failed_7d"] == 1
    assert data["channels"][0]["status"] == "error"
    assert data["flags"][0]["severity"] == "high"

    platform = (await client.get(f"/api/v1/admin/customers/{admin.tenant_id}", headers=headers)).status_code
    missing = (await client.get(f"/api/v1/admin/customers/{uuid.uuid4()}", headers=headers)).status_code
    assert platform == missing == 404
