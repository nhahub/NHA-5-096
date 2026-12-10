"""P1-2: GET/PUT /api/v1/settings and GET /api/v1/settings/geo."""

import uuid
from typing import Any

import jwt
import pytest
from httpx import AsyncClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import settings as app_settings
from app.models.runs import AgentRun
from app.models.tenants import Tenant


def auth(tenant_id: uuid.UUID, role: str = "owner") -> dict[str, str]:
    token = jwt.encode(
        {"sub": str(uuid.uuid4()), "tid": str(tenant_id), "role": role}, app_settings.JWT_SECRET, "HS256"
    )
    return {"Cookie": f"access_token={token}"}


@pytest.fixture
async def tenant(session: AsyncSession) -> Tenant:
    row = Tenant(name="Little Stars")
    session.add(row)
    await session.flush()
    return row


PRODUCT = {
    "name": "بيجامات أطفال",
    "description": "قطن 100%",
    "price_range": "120-250 EGP",
    "min_order": "1 dozen",
}


@pytest.fixture(autouse=True)
def queued(monkeypatch: pytest.MonkeyPatch) -> list[tuple[str, dict[str, Any]]]:
    """Finishing onboarding queues the first ICP build; never reach Redis from these tests."""
    calls: list[tuple[str, dict[str, Any]]] = []

    async def fake_enqueue(job_name: str, **kwargs: Any) -> str:
        calls.append((job_name, kwargs))
        return "job"

    monkeypatch.setattr("app.workers.queue.enqueue", fake_enqueue)
    return calls


async def put(client: AsyncClient, tenant: Tenant, body: dict[str, Any], role: str = "owner") -> Any:
    return await client.put("/api/v1/settings", json=body, headers=auth(tenant.id, role))


async def test_requires_auth(client: AsyncClient) -> None:
    resp = await client.get("/api/v1/settings")
    assert resp.status_code == 401
    assert resp.json()["error"]["code"] == "unauthorized"


async def test_get_returns_defaults(client: AsyncClient, tenant: Tenant) -> None:
    resp = await client.get("/api/v1/settings", headers=auth(tenant.id))
    assert resp.status_code == 200
    body = resp.json()
    assert body["quiet_hours_start"] == "10:00" and body["quiet_hours_end"] == "20:00"
    assert body["working_days"] == [0, 1, 2, 3, 5, 6]
    assert body["autonomy_mode"] == "approve_all" and body["first_touch_mode"] == "assisted"
    assert body["demo_mode"] is False and body["demo_whitelist"] == []  # messages go to real numbers
    assert body["onboarding_completed"] is False
    assert body["sequence_steps"][0] == {"day_offset": 0, "purpose": "first_touch", "template": "intro"}
    assert body["warnings"] == []  # demo mode is off, so nothing blocks a send
    assert "telegram_connected" not in body  # Telegram was removed; WhatsApp is the only channel


async def test_partial_update_changes_only_sent_fields(client: AsyncClient, tenant: Tenant) -> None:
    resp = await put(client, tenant, {"company_name": "Little Stars Kids Wear", "max_discount_percent": 10})
    assert resp.status_code == 200, resp.text
    resp = await put(client, tenant, {"daily_send_cap": 15})
    body = resp.json()
    assert body["company_name"] == "Little Stars Kids Wear"
    assert body["max_discount_percent"] == 10
    assert body["daily_send_cap"] == 15
    assert body["daily_new_leads_target"] == 30


async def test_full_onboarding_payload(client: AsyncClient, tenant: Tenant) -> None:
    resp = await put(
        client,
        tenant,
        {
            "company_name": "Little Stars Kids Wear",
            "website": "littlestars.example",
            "description": "مصنع ملابس أطفال في العاشر من رمضان",
            "ideal_customer_text": "محلات ملابس الأطفال في القاهرة والجيزة",
            "products": [PRODUCT],
            "target_regions": [
                {"governorate": "cairo", "cities": ["مدينة نصر", "Heliopolis"]},
                {"governorate": "Giza", "cities": []},
            ],
            "language": "ar-EG",
            "tone": "friendly",
            "allowed_offers": "خصم لحد 10% على أول طلب",
            "autonomy_mode": "approve_first_touch",
            "first_touch_mode": "api_template",
            "quiet_hours_start": "09:30",
            "quiet_hours_end": "21:00",
            "working_days": [6, 0, 1, 1],
            "score_threshold": 7,
            "sequence_steps": [
                {"day_offset": 0, "purpose": "first_touch", "template": "intro"},
                {"day_offset": 3, "purpose": "followup", "template": "followup"},
                {"day_offset": 7, "purpose": "followup", "template": "followup"},
            ],
            "demo_whitelist": ["010 0000 0001", "+20 11 0000 0002", "٠١٢٠٠٠٠٠٠٠٣"],
            "onboarding_completed": True,
        },
    )
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["website"] == "https://littlestars.example"
    region_defaults = {"country": "Egypt", "lat": None, "lng": None, "radius_km": None}
    assert body["target_regions"] == [
        {**region_defaults, "governorate": "Cairo", "cities": ["Nasr City", "Heliopolis"]},
        {**region_defaults, "governorate": "Giza", "cities": []},
    ]
    assert body["working_days"] == [0, 1, 6]
    assert body["quiet_hours_start"] == "09:30"
    assert body["demo_whitelist"] == ["+201000000001", "+201100000002", "+201200000003"]
    assert body["onboarding_completed"] is True
    assert body["warnings"] == []


@pytest.mark.parametrize(
    "body",
    [
        {"products": []},
        {"products": [PRODUCT] * 31},
        {"products": [{"name": ""}]},
        {"max_discount_percent": 51},
        {"max_discount_percent": -1},
        {"daily_send_cap": 0},
        {"daily_send_cap": 201},
        {"score_threshold": 0},
        {"score_threshold": 11},
        {"working_days": [7]},
        {"working_days": []},
        {"language": "x"},
        {"tone": "rude"},
        {"autonomy_mode": "yolo"},
        {"target_regions": [{"governorate": ""}]},
        {"target_regions": [{"governorate": "Cairo", "lat": 91}]},
        {"target_regions": [{"governorate": "Cairo", "radius_km": 0}]},
        {"demo_whitelist": ["not a phone"]},
        {"demo_whitelist": [f"+20100000000{i}" for i in range(6)]},
        {"sequence_steps": []},
        {"sequence_steps": [{"day_offset": 0, "purpose": "followup", "template": "followup"}]},
        {
            "sequence_steps": [
                {"day_offset": 0, "purpose": "first_touch", "template": "intro"},
                {"day_offset": 0, "purpose": "followup", "template": "followup"},
            ]
        },
        {"sequence_steps": [{"day_offset": i, "purpose": "followup", "template": "f"} for i in range(5)]},
        {"company_name": None},
        {"unknown_field": 1},
    ],
)
async def test_invalid_values_are_rejected(client: AsyncClient, tenant: Tenant, body: dict[str, Any]) -> None:
    resp = await put(client, tenant, body)
    assert resp.status_code == 422, (body, resp.text)
    assert resp.json()["error"]["code"] == "validation_error"


async def test_worldwide_regions_and_languages_are_accepted(client: AsyncClient, tenant: Tenant) -> None:
    resp = await put(
        client,
        tenant,
        {
            "language": "fr",
            "target_regions": [
                {"country": "Saudi Arabia", "governorate": "Riyadh", "cities": ["Olaya", "Olaya", " "]},
                {"governorate": "Cairo", "lat": 30.05, "lng": 31.25, "radius_km": 5},
            ],
        },
    )
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["language"] == "fr"
    assert body["target_regions"][0]["cities"] == ["Olaya"]
    assert body["target_regions"][1]["radius_km"] == 5


async def test_quiet_hours_checked_against_stored_values(client: AsyncClient, tenant: Tenant) -> None:
    resp = await put(client, tenant, {"quiet_hours_start": "21:00"})  # stored end is 20:00
    assert resp.status_code == 422
    assert resp.json()["error"]["code"] == "invalid_quiet_hours"
    assert (
        await put(client, tenant, {"quiet_hours_start": "21:00", "quiet_hours_end": "23:00"})
    ).status_code == 200


async def test_website_can_be_cleared(client: AsyncClient, tenant: Tenant) -> None:
    await put(client, tenant, {"website": "https://a.example"})
    assert (await put(client, tenant, {"website": None})).json()["website"] is None


async def test_onboarding_needs_the_basics(client: AsyncClient, tenant: Tenant) -> None:
    resp = await put(client, tenant, {"onboarding_completed": True})
    assert resp.status_code == 422
    error = resp.json()["error"]
    assert error["code"] == "onboarding_incomplete"
    assert "products" in error["message"]


async def test_no_send_cap_warning(client: AsyncClient, tenant: Tenant) -> None:
    """There is no daily quota any more, so a high daily_send_cap warns about nothing."""
    body = (await put(client, tenant, {"daily_send_cap": 60})).json()
    assert "daily_send_cap_above_50" not in body["warnings"]


async def test_members_cannot_change_settings(client: AsyncClient, tenant: Tenant) -> None:
    resp = await put(client, tenant, {"company_name": "x"}, role="member")
    assert resp.status_code == 403
    assert (await client.get("/api/v1/settings", headers=auth(tenant.id, "member"))).status_code == 200


async def test_tenant_isolation(client: AsyncClient, session: AsyncSession, tenant: Tenant) -> None:
    other = Tenant(name="Other")
    session.add(other)
    await session.flush()
    await put(client, tenant, {"company_name": "Tenant A only", "daily_send_cap": 5})
    body = (await client.get("/api/v1/settings", headers=auth(other.id))).json()
    assert body["company_name"] == ""
    assert body["daily_send_cap"] == 20


async def test_geo(client: AsyncClient, tenant: Tenant) -> None:
    body = (await client.get("/api/v1/settings/geo", headers=auth(tenant.id))).json()
    names = [g["name"] for g in body["governorates"]]
    assert len(names) == 27 and "Cairo" in names and "Aswan" in names
    cairo = next(g for g in body["governorates"] if g["name"] == "Cairo")
    assert cairo["name_ar"] == "القاهرة"
    assert {"name": "Nasr City", "name_ar": "مدينة نصر"} in cairo["cities"]


async def test_finishing_onboarding_starts_the_icp_then_sourcing(
    client: AsyncClient, session: AsyncSession, tenant: Tenant, queued: list[tuple[str, dict[str, Any]]]
) -> None:
    basics = {
        "company_name": "Little Stars",
        "products": [PRODUCT],
        "target_regions": [{"governorate": "Cairo"}],
    }
    assert (await put(client, tenant, basics)).status_code == 200
    assert queued == []  # not finished yet

    resp = await put(client, tenant, {"onboarding_completed": True})
    assert resp.status_code == 200, resp.text
    run = (
        await session.execute(
            select(AgentRun).where(AgentRun.tenant_id == tenant.id).order_by(AgentRun.created_at.desc())
        )
    ).scalar_one()
    assert (run.kind, run.trigger, run.status) == ("icp_build", "chained", "queued")
    assert queued == [
        ("job_build_icp", {"tenant_id": str(tenant.id), "run_id": str(run.id), "then_source": True})
    ]

    # Later saves (even sending onboarding_completed again) do not start it again.
    await put(client, tenant, {"tone": "formal", "onboarding_completed": True})
    assert len(queued) == 1


async def test_onboarding_is_saved_even_with_the_queue_down(
    client: AsyncClient, tenant: Tenant, monkeypatch: pytest.MonkeyPatch
) -> None:
    async def broken_enqueue(job_name: str, **kwargs: Any) -> str:
        raise ConnectionError("redis down")

    monkeypatch.setattr("app.workers.queue.enqueue", broken_enqueue)
    resp = await put(
        client,
        tenant,
        {
            "company_name": "Little Stars",
            "products": [PRODUCT],
            "target_regions": [{"governorate": "Cairo"}],
            "onboarding_completed": True,
        },
    )
    assert resp.status_code == 200 and resp.json()["onboarding_completed"] is True
