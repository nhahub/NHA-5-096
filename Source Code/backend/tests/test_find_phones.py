"""find-phones: fill in missing mobiles (Place Details + website crawl), and on_whatsapp (numbers WhatsApp
cannot reach are skipped, so the owner calls instead)."""

import json
import uuid
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from datetime import UTC, datetime, timedelta
from typing import Any
from unittest.mock import patch

import httpx
import pytest
from httpx import AsyncClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.adapters import registry
from app.adapters.base import ContactCandidate
from app.adapters.channels.mock import MockChannelAdapter, simulate_status
from app.adapters.enrichment.places_details import PlaceDetailsEnricher
from app.adapters.enrichment.web_phone_search import WebPhoneSearchEnricher
from app.models.enums import ContactType, LeadStatus, StepType
from app.models.leads import Contact, Lead
from app.models.messaging import Message
from app.models.tenants import Tenant
from app.services import messaging, phone_finder
from tests.test_whatsapp import (  # noqa: F401  (_mock_channel is an autouse fixture)
    MONDAY_NOON,
    PHONE_ID,
    _mock_channel,
    make_lead,
    post_webhook,
    queued_template,
    setup_tenant,
)

# ===== Place Details enricher (official API)


def _details_client(status: int, body: dict[str, Any], seen: list[httpx.Request]) -> httpx.AsyncClient:
    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return httpx.Response(status, json=body)

    return httpx.AsyncClient(transport=httpx.MockTransport(handler))


async def test_place_details_returns_the_mobile_with_the_field_mask() -> None:
    seen: list[httpx.Request] = []
    client = _details_client(
        200, {"internationalPhoneNumber": "+20 10 1234 5678", "nationalPhoneNumber": "010 12345678"}, seen
    )
    found = await PlaceDetailsEnricher("k", client=client).enrich(
        lead_name="x", website=None, known=[], place_id="ChIJabc"
    )
    assert [(c.type, c.value, c.source) for c in found] == [
        (ContactType.MOBILE, "+201012345678", "google_places")
    ]
    assert str(seen[0].url) == "https://places.googleapis.com/v1/places/ChIJabc"
    assert seen[0].headers["X-Goog-FieldMask"] == "nationalPhoneNumber,internationalPhoneNumber"


async def test_place_details_landline_and_not_found() -> None:
    seen: list[httpx.Request] = []
    landline = _details_client(200, {"nationalPhoneNumber": "02 2345 6789"}, seen)
    found = await PlaceDetailsEnricher("k", client=landline).enrich(
        lead_name="x", website=None, known=[], place_id="p"
    )
    assert [c.type for c in found] == [ContactType.LANDLINE]
    gone = _details_client(404, {}, seen)
    assert (
        await PlaceDetailsEnricher("k", client=gone).enrich(
            lead_name="x", website=None, known=[], place_id="p"
        )
        == []
    )


async def test_place_details_skips_without_place_id_key_or_when_a_phone_is_known() -> None:
    seen: list[httpx.Request] = []
    client = _details_client(200, {"nationalPhoneNumber": "01012345678"}, seen)
    known = [ContactCandidate(type=ContactType.MOBILE, value="+201099999999", source="google_places")]
    assert await PlaceDetailsEnricher("k", client=client).enrich(lead_name="x", website=None, known=[]) == []
    assert (
        await PlaceDetailsEnricher("", client=client).enrich(
            lead_name="x", website=None, known=[], place_id="p"
        )
        == []
    )
    assert (
        await PlaceDetailsEnricher("k", client=client).enrich(
            lead_name="x", website=None, known=known, place_id="p"
        )
        == []
    )
    assert seen == []  # never paid for a lookup


# ===== Web search for the number (Google results, incl. Facebook / Instagram pages)


def _serper(responses: list[dict[str, Any]], seen: list[dict[str, Any]]) -> httpx.AsyncClient:
    def handler(request: httpx.Request) -> httpx.Response:
        seen.append({"headers": dict(request.headers), "body": json.loads(request.content)})
        return httpx.Response(200, json=responses[min(len(seen), len(responses)) - 1])

    return httpx.AsyncClient(transport=httpx.MockTransport(handler))


async def test_web_search_reads_numbers_from_results_about_the_business() -> None:
    seen: list[dict[str, Any]] = []
    client = _serper(
        [
            {
                "organic": [
                    {  # another shop: its number must not be taken
                        "title": "Happy Toys - Nasr City",
                        "snippet": "اتصل 01011112222",
                        "link": "https://example.com/happy",
                    },
                    {
                        "title": "بيبي لاند Baby Land | Facebook",
                        "snippet": "ملابس أطفال · واتساب ٠١٢٢٣٣٣٤٤٤٤ · مدينة نصر",
                        "link": "https://www.facebook.com/babyland.eg",
                    },
                ],
                "knowledgeGraph": {"title": "Baby Land", "attributes": {"Phone": "+20 15 5555 6666"}},
            }
        ],
        seen,
    )
    found = await WebPhoneSearchEnricher(api_key="k", client=client).enrich(
        lead_name="بيبي لاند Baby Land", website=None, known=[], area="Nasr City Cairo"
    )
    assert [(c.value, c.source, c.confidence) for c in found] == [
        ("+201555556666", "web_search", 0.5),
        ("+201223334444", "web_search", 0.5),
    ]
    assert len(seen) == 1  # found on the first query: no second search
    assert seen[0]["headers"]["x-api-key"] == "k"
    assert seen[0]["body"]["gl"] == "eg" and "Nasr City Cairo" in seen[0]["body"]["q"]


async def test_web_search_tries_facebook_and_instagram_results_second() -> None:
    seen: list[dict[str, Any]] = []
    client = _serper(
        [
            {"organic": []},
            {"organic": [{"title": "Rose Kids | Instagram", "snippet": "Order on WhatsApp 01099998888"}]},
        ],
        seen,
    )
    found = await WebPhoneSearchEnricher(api_key="k", client=client).enrich(
        lead_name="Rose Kids", website=None, known=[]
    )
    assert [c.value for c in found] == ["+201099998888"]
    assert "site:facebook.com OR site:instagram.com" in seen[1]["body"]["q"]


async def test_web_search_needs_a_key_and_a_distinctive_name() -> None:
    seen: list[dict[str, Any]] = []
    client = _serper([{"organic": []}], seen)
    assert (
        await WebPhoneSearchEnricher(api_key="", client=client).enrich(
            lead_name="Rose Kids", website=None, known=[]
        )
        == []
    )
    assert (
        await WebPhoneSearchEnricher(api_key="k", client=client).enrich(
            lead_name="Kids Shop", website=None, known=[]
        )
        == []
    )  # only generic words: any result would match
    assert seen == []


def test_registry_never_builds_the_web_search_in_mock_mode() -> None:
    assert registry.get_phone_web_search("k") is None
    with patch.object(registry.settings, "USE_MOCK_ADAPTERS", False):
        assert registry.get_phone_web_search("") is None
        assert isinstance(registry.get_phone_web_search("k"), WebPhoneSearchEnricher)


# ===== find_missing_phones (service)


class _Run:
    def __init__(self) -> None:
        self.steps: list[tuple[StepType, str, dict[str, Any]]] = []
        self.output_summary: dict[str, Any] | None = None

    async def step(self, step_type: StepType, name: str, **kwargs: Any) -> None:
        self.steps.append((step_type, name, kwargs))


class _Enricher:
    """Finds a mobile only for the lead named `hit`; records the place ids it was given."""

    name = "fake_details"

    def __init__(self, hit: str) -> None:
        self.hit = hit
        self.place_ids: dict[str, str | None] = {}
        self.areas: dict[str, str | None] = {}

    async def enrich(
        self,
        *,
        lead_name: str,
        website: str | None,
        known: list[ContactCandidate],
        place_id: str | None = None,
        area: str | None = None,
    ) -> list[ContactCandidate]:
        self.place_ids[lead_name] = place_id
        self.areas[lead_name] = area
        if lead_name != self.hit:
            return []
        return [
            ContactCandidate(type=ContactType.MOBILE, value="+201155556666", source="website", confidence=0.6)
        ]


@pytest.fixture
def run(monkeypatch: pytest.MonkeyPatch) -> _Run:
    ctx = _Run()

    @asynccontextmanager
    async def fake_agent_run(*args: Any, **kwargs: Any) -> AsyncIterator[_Run]:
        yield ctx

    monkeypatch.setattr(phone_finder, "agent_run", fake_agent_run)
    return ctx


async def _lead(session: AsyncSession, tenant: Tenant, name: str, status: LeadStatus, **kw: Any) -> Lead:
    lead = Lead(
        tenant_id=tenant.id,
        name=name,
        status=status.value,
        dedupe_key=str(uuid.uuid4()),
        source=kw.get("source", "google_places"),
        source_ref=kw.get("source_ref", f"place-{name}"),
        deleted_at=kw.get("deleted_at"),
    )
    session.add(lead)
    await session.flush()
    return lead


async def test_find_missing_phones_fills_in_and_unblocks_no_contact(
    session: AsyncSession, run: _Run, monkeypatch: pytest.MonkeyPatch
) -> None:
    a, b = Tenant(name="Phones A"), Tenant(name="Phones B")
    session.add_all([a, b])
    await session.flush()
    hit = await _lead(session, a, "hit", LeadStatus.NO_CONTACT)
    miss = await _lead(session, a, "miss", LeadStatus.NEW, source="mock_search")
    opted = await _lead(session, a, "opted", LeadStatus.OPTED_OUT)
    has_mobile = await make_lead(session, a, status=LeadStatus.NEW)
    other_tenant = await _lead(session, b, "hit", LeadStatus.NO_CONTACT)
    enricher = _Enricher("hit")
    monkeypatch.setattr(registry, "get_enrichers", lambda: [enricher])

    summary = await phone_finder.find_missing_phones(session, a.id, use_places=True)

    assert summary == {"checked": 2, "found": 1, "still_missing": 1, "failed": 0, "removed": 1}
    assert enricher.place_ids == {"hit": "place-hit", "miss": None}  # only Google leads get a Places lookup
    await session.refresh(hit)
    assert hit.status == LeadStatus.ENRICHED.value and hit.next_action_at is not None
    contacts = (await session.execute(select(Contact).where(Contact.lead_id == hit.id))).scalars().all()
    assert [(c.type, c.value, c.is_primary) for c in contacts] == [("mobile", "+201155556666", True)]
    await session.refresh(other_tenant)
    assert other_tenant.status == LeadStatus.NO_CONTACT.value  # tenant isolation
    for untouched in (miss, opted, has_mobile):
        await session.refresh(untouched)
    assert opted.status == LeadStatus.OPTED_OUT.value
    assert miss.deleted_at is not None  # found by the agent, still no number: dropped
    assert has_mobile.deleted_at is None and opted.deleted_at is None
    assert run.steps[-1][1] == "find_phones.summary"


async def test_find_missing_phones_after_sourcing_skips_places_and_respects_lead_ids(
    session: AsyncSession, run: _Run, monkeypatch: pytest.MonkeyPatch
) -> None:
    tenant = Tenant(name="Phones C")
    session.add(tenant)
    await session.flush()
    first = await _lead(session, tenant, "hit", LeadStatus.NEW)
    await _lead(session, tenant, "other", LeadStatus.NEW)
    enricher = _Enricher("hit")
    monkeypatch.setattr(registry, "get_enrichers", lambda: [enricher])

    summary = await phone_finder.find_missing_phones(session, tenant.id, [first.id], use_places=False)

    assert summary["checked"] == 1 and summary["found"] == 1
    assert enricher.place_ids == {"hit": None}
    await session.refresh(first)
    assert first.status == LeadStatus.NEW.value  # only no_contact leads change status


async def test_find_missing_phones_uses_the_web_search_and_waits_a_week_before_retrying(
    session: AsyncSession, run: _Run, monkeypatch: pytest.MonkeyPatch
) -> None:
    tenant = Tenant(name="Phones D")
    session.add(tenant)
    await session.flush()
    lead = await _lead(session, tenant, "hit", LeadStatus.NEW)
    lead.city, lead.governorate = "Nasr City", "Cairo"
    other = await _lead(session, tenant, "nothing", LeadStatus.NEW, source="manual")  # never dropped
    web = _Enricher("hit")

    async def creds(_: AsyncSession) -> tuple[str, str, str]:
        return ("serper-key", "https://google.serper.dev/search", "")

    built: list[str] = []

    def get_web(api_key: str, base_url: str = "", extra_config: str = "") -> _Enricher:
        built.append(api_key)
        return web

    monkeypatch.setattr(phone_finder, "web_search_credentials", creds)
    monkeypatch.setattr(registry, "get_phone_web_search", get_web)
    monkeypatch.setattr(registry, "get_enrichers", lambda: [])

    summary = await phone_finder.find_missing_phones(session, tenant.id, use_places=False)

    assert summary == {"checked": 2, "found": 1, "still_missing": 1, "failed": 0, "removed": 0}
    assert built == ["serper-key"] and web.areas["hit"] == "Nasr City Cairo"
    await session.refresh(other)
    assert other.raw["phone_search"]["found"] is False
    # searched today with no result: not searched again until a week has passed
    assert await phone_finder.leads_without_mobile(session, tenant.id) == []
    later = datetime.now(UTC) + phone_finder.RETRY_AFTER + timedelta(minutes=1)
    assert [x.id for x in await phone_finder.leads_without_mobile(session, tenant.id, now=later)] == [
        other.id
    ]


async def test_sourced_lead_without_a_phone_is_dropped_but_never_re_added(
    session: AsyncSession, run: _Run, monkeypatch: pytest.MonkeyPatch
) -> None:
    tenant = Tenant(name="Phones E")
    session.add(tenant)
    await session.flush()
    hit = await _lead(session, tenant, "hit", LeadStatus.NEW)
    nothing = await _lead(session, tenant, "nothing", LeadStatus.NO_CONTACT)
    manual = await _lead(session, tenant, "manual nothing", LeadStatus.NEW, source="manual")
    broken = await _lead(session, tenant, "broken", LeadStatus.NEW)
    key = nothing.dedupe_key
    session.add(
        Message(
            tenant_id=tenant.id,
            lead_id=nothing.id,
            direction="outbound",
            author="agent",
            kind="template",
            status="pending_approval",
            body="draft",
        )
    )
    await session.flush()

    class _Picky(_Enricher):
        async def enrich(self, **kwargs: Any) -> list[ContactCandidate]:
            if kwargs["lead_name"] == "broken":
                raise httpx.ConnectError("site down")
            return await super().enrich(**kwargs)

    monkeypatch.setattr(registry, "get_enrichers", lambda: [_Picky("hit")])

    summary = await phone_finder.find_missing_phones(session, tenant.id, use_places=False)

    assert summary == {"checked": 4, "found": 1, "still_missing": 2, "failed": 1, "removed": 1}
    for lead in (hit, nothing, manual, broken):
        await session.refresh(lead)
    assert nothing.deleted_at is not None and nothing.agent_paused and nothing.next_action_at is None
    assert nothing.dedupe_key == key  # kept: sourcing never finds the same business again
    draft = (await session.execute(select(Message.status).where(Message.lead_id == nothing.id))).scalar_one()
    assert draft == "rejected"
    assert hit.deleted_at is None and manual.deleted_at is None  # a lead added by hand is never dropped
    assert broken.deleted_at is None  # the search failed: kept and tried again later
    assert ("find_phones.removed_without_phone") in [name for _, name, _ in run.steps]


async def test_place_details_uses_the_google_key_from_super_admin(
    session: AsyncSession, run: _Run, monkeypatch: pytest.MonkeyPatch
) -> None:
    tenant = Tenant(name="Phones F")
    session.add(tenant)
    await session.flush()
    lead = await _lead(session, tenant, "hit", LeadStatus.NO_CONTACT)
    details = _Enricher("hit")
    keys: list[str] = []

    async def db_key(_: AsyncSession) -> str:
        return "places-key-from-db"

    def get_details(api_key: str) -> _Enricher:
        keys.append(api_key)
        return details

    monkeypatch.setattr(phone_finder, "google_places_key", db_key)
    monkeypatch.setattr(registry, "get_place_details", get_details)
    monkeypatch.setattr(registry, "get_enrichers", lambda: [])

    summary = await phone_finder.find_missing_phones(session, tenant.id, use_places=True)

    assert keys == ["places-key-from-db"] and details.place_ids == {"hit": "place-hit"}
    assert summary["found"] == 1
    await session.refresh(lead)
    assert lead.status == LeadStatus.ENRICHED.value


async def test_google_places_key_prefers_the_super_admin_key(
    session: AsyncSession, monkeypatch: pytest.MonkeyPatch
) -> None:
    from app.models.search_source import SearchSourceConfig
    from app.services import search_registry

    monkeypatch.setattr(search_registry.settings, "GOOGLE_PLACES_API_KEY", "env-key")
    assert await search_registry.google_places_key(session) in {"env-key"} | {
        search_registry.decrypt_search_key(r.encrypted_api_key)
        for r in (await session.execute(select(SearchSourceConfig))).scalars()
        if r.source_type == "google_places" and r.encrypted_api_key
    }
    session.add(
        SearchSourceConfig(
            name="Google Places (test)",
            source_type="google_places",
            base_url="https://places.googleapis.com",
            encrypted_api_key=search_registry.encrypt_search_key("db-key"),
            priority=0,
            is_active=True,
            is_primary=False,
        )
    )
    await session.flush()
    assert await search_registry.google_places_key(session) == "db-key"


# ===== on_whatsapp (not on WhatsApp)


async def _mobiles(session: AsyncSession, lead: Lead) -> dict[str, bool | None]:
    rows = (await session.execute(select(Contact).where(Contact.lead_id == lead.id))).scalars().all()
    return {c.value: c.on_whatsapp for c in rows}


async def test_undeliverable_number_is_marked_and_skipped(client: AsyncClient, session: AsyncSession) -> None:
    tenant = await setup_tenant(session, demo=False)
    lead = await make_lead(session, tenant, mobile="+201011112222")
    session.add(
        Contact(tenant_id=tenant.id, lead_id=lead.id, type="mobile", value="+201233334444", source="website")
    )
    await session.flush()
    first = await queued_template(session, tenant, lead)
    assert (await messaging.send_message_in(session, first.id, now=MONDAY_NOON)).status == "sent"
    await session.refresh(first)
    await post_webhook(
        client,
        simulate_status(
            phone_number_id=PHONE_ID,
            message_id=str(first.provider_message_id),
            status="failed",
            error_code=131026,
        ),
    )
    await session.refresh(first)
    assert first.error and first.error.startswith("undeliverable")
    assert await _mobiles(session, lead) == {"+201011112222": False, "+201233334444": None}

    # the next message goes to the other mobile, and a delivery marks it reachable
    assert await messaging.primary_mobile(session, tenant.id, lead.id) == "+201233334444"
    second = await queued_template(session, tenant, lead)
    assert (await messaging.send_message_in(session, second.id, now=MONDAY_NOON)).status == "sent"
    await session.refresh(second)
    assert MockChannelAdapter.outbox[-1].to == "+201233334444"
    await post_webhook(
        client,
        simulate_status(
            phone_number_id=PHONE_ID, message_id=str(second.provider_message_id), status="delivered"
        ),
    )
    assert (await _mobiles(session, lead))["+201233334444"] is True


async def test_every_mobile_undeliverable_fails_with_not_on_whatsapp(session: AsyncSession) -> None:
    tenant = await setup_tenant(session, demo=False)
    lead = await make_lead(session, tenant)
    contact = (await session.execute(select(Contact).where(Contact.lead_id == lead.id))).scalar_one()
    contact.on_whatsapp = False
    message = await queued_template(session, tenant, lead)
    outcome = await messaging.send_message_in(session, message.id, now=MONDAY_NOON)
    assert (outcome.status, outcome.error) == ("failed", "not_on_whatsapp")


async def test_send_time_undeliverable_marks_the_number(session: AsyncSession) -> None:
    tenant = await setup_tenant(session, demo=False)
    lead = await make_lead(session, tenant, mobile="+201055556666")
    message = await queued_template(session, tenant, lead)
    MockChannelAdapter.fail_next = "undeliverable: Message undeliverable (code 131026)"
    outcome = await messaging.send_message_in(session, message.id, now=MONDAY_NOON)
    assert outcome.status == "failed"
    assert await _mobiles(session, lead) == {"+201055556666": False}


async def test_demo_routed_failures_never_mark_the_leads_number(
    client: AsyncClient, session: AsyncSession
) -> None:
    tenant = await setup_tenant(session)  # demo mode: sent to the whitelisted test phone
    lead = await make_lead(session, tenant, mobile="+201077778888")
    message = await queued_template(session, tenant, lead)
    await messaging.send_message_in(session, message.id, now=MONDAY_NOON)
    await session.refresh(message)
    assert message.redirected_to
    await post_webhook(
        client,
        simulate_status(
            phone_number_id=PHONE_ID,
            message_id=str(message.provider_message_id),
            status="failed",
            error_code=131026,
        ),
    )
    assert await _mobiles(session, lead) == {"+201077778888": None}
    rows = (await session.execute(select(Message).where(Message.lead_id == lead.id))).scalars().all()
    assert len(rows) == 1
