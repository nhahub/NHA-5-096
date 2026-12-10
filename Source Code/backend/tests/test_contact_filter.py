"""Scraped contacts are filtered: only numbers and the business's own email / profiles / website are kept.

The junk below is what a real lead page showed: the same WhatsApp button saved 25 times, Facebook's own
"WhatsApp brand" page, instagram.com/whatsapp, and two Facebook pages for one business.
"""

from typing import Any

import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.adapters import registry
from app.adapters.base import ContactCandidate
from app.models.enums import ContactType
from app.models.leads import Contact
from app.services import enrichment
from app.services.contact_filter import canonical, select_contacts
from tests.test_whatsapp import (  # noqa: F401  (_mock_channel is an autouse fixture)
    _mock_channel,
    make_lead,
    setup_tenant,
)

MOBILE = "+201200090540"


def c(kind: ContactType, value: str, source: str = "website", confidence: float = 0.6) -> ContactCandidate:
    return ContactCandidate(type=kind, value=value, source=source, confidence=confidence)


SCRAPED = [
    c(ContactType.EMAIL, "sales@smouha-academy.org"),
    c(ContactType.FACEBOOK, "https://www.facebook.com/SmouhaAcademy"),
    c(ContactType.FACEBOOK, "https://www.facebook.com/brand/resources/whatsapp/whatsapp-brand"),
    c(ContactType.FACEBOOK, "https://www.facebook.com/profile.php?id=100064758844406"),
    c(ContactType.INSTAGRAM, "https://www.instagram.com/whatsapp/?hl=en"),
    c(ContactType.MOBILE, MOBILE, confidence=0.95),
    c(ContactType.MOBILE, "+201200090555"),
    c(ContactType.WHATSAPP_LINK, "https://wa.me/201200090540", confidence=0.95),
    *[
        c(
            ContactType.WHATSAPP_LINK,
            f"https://api.whatsapp.com/send?phone=201200090540&text&type=phone_number&app_absent={i}",
            confidence=0.95,
        )
        for i in range(25)
    ],
]


def test_the_reported_lead_keeps_only_useful_contacts() -> None:
    kept = {(x.type.value, x.value) for x in select_contacts(SCRAPED, {MOBILE})}
    assert kept == {
        ("email", "sales@smouha-academy.org"),
        ("facebook", "https://www.facebook.com/SmouhaAcademy"),  # named page beats the numeric id
        ("mobile", MOBILE),
        ("mobile", "+201200090555"),  # phone numbers are never limited
        ("whatsapp_link", "https://wa.me/201200090540"),  # 26 links → one, in wa.me form
    }


@pytest.mark.parametrize(
    "url",
    [
        "https://www.facebook.com/sharer/sharer.php?u=x",
        "https://www.facebook.com/brand/resources/whatsapp",
        "https://m.facebook.com/help/123",
        "https://www.facebook.com/facebook",
        "https://www.facebook.com/profile.php",  # no id
        "https://example.com/SmouhaAcademy",
    ],
)
def test_facebook_pages_that_are_not_the_business_are_dropped(url: str) -> None:
    assert canonical(c(ContactType.FACEBOOK, url)) is None


@pytest.mark.parametrize(
    ("url", "expected"),
    [
        ("https://m.facebook.com/SmouhaAcademy/?ref=page", "https://www.facebook.com/SmouhaAcademy"),
        ("http://facebook.com/profile.php?id=42&sk=about", "https://www.facebook.com/profile.php?id=42"),
        ("https://instagram.com/nour.kids/?hl=ar", "https://www.instagram.com/nour.kids"),
    ],
)
def test_profiles_are_kept_in_one_form(url: str, expected: str) -> None:
    kind = ContactType.INSTAGRAM if "instagram" in url else ContactType.FACEBOOK
    candidate = canonical(c(kind, url))
    assert candidate is not None and candidate.value == expected


@pytest.mark.parametrize(
    "url",
    [
        "https://www.instagram.com/whatsapp/",
        "https://www.instagram.com/p/Cx12/",
        "https://www.instagram.com/explore/tags/kids",
    ],
)
def test_instagram_links_that_are_not_an_account_are_dropped(url: str) -> None:
    assert canonical(c(ContactType.INSTAGRAM, url)) is None


@pytest.mark.parametrize(
    "email",
    ["info@example.com", "logo@2x.png", "abc@sentry.wixpress.com", "noreply@shop.com", "not-an-email"],
)
def test_placeholder_and_tracking_emails_are_dropped(email: str) -> None:
    assert canonical(c(ContactType.EMAIL, email)) is None


def test_emails_are_lowercased_and_at_most_two_kept() -> None:
    emails = [c(ContactType.EMAIL, f"Sales{i}@Nour.com", confidence=0.5 + i / 10) for i in range(4)]
    kept = select_contacts(emails)
    assert sorted(x.value for x in kept) == ["sales2@nour.com", "sales3@nour.com"]


def test_whatsapp_links_without_an_egyptian_mobile_are_dropped() -> None:
    assert canonical(c(ContactType.WHATSAPP_LINK, "https://api.whatsapp.com/send?text=hi")) is None
    assert canonical(c(ContactType.WHATSAPP_LINK, "https://wa.me/442071838750")) is None


def test_a_social_link_is_not_kept_as_the_website() -> None:
    assert canonical(c(ContactType.WEBSITE, "https://www.facebook.com/SmouhaAcademy")) is None
    site = canonical(c(ContactType.WEBSITE, "https://www.smouha-academy.org/"))
    assert site is not None and site.value == "https://smouha-academy.org"


def test_contacts_the_owner_added_are_always_kept() -> None:
    mine = c(
        ContactType.FACEBOOK, "https://www.facebook.com/brand/odd-but-mine", source="manual", confidence=1
    )
    scraped = c(ContactType.FACEBOOK, "https://www.facebook.com/SmouhaAcademy")
    kept = {x.value for x in select_contacts([mine, scraped])}
    assert "https://www.facebook.com/brand/odd-but-mine" in kept


class _Run:
    async def step(self, *args: Any, **kwargs: Any) -> None:
        return None


async def test_enriching_again_cleans_saved_junk(
    session: AsyncSession, monkeypatch: pytest.MonkeyPatch
) -> None:
    tenant = await setup_tenant(session)
    lead = await make_lead(session, tenant, mobile=MOBILE)
    for candidate in SCRAPED:
        if candidate.type == ContactType.MOBILE:
            continue
        session.add(
            Contact(
                tenant_id=tenant.id,
                lead_id=lead.id,
                type=candidate.type.value,
                value=candidate.value,
                source=candidate.source,
                confidence=candidate.confidence,
            )
        )
    await session.flush()
    monkeypatch.setattr(registry, "get_enrichers", lambda: [])

    await enrichment.collect_contacts(session, _Run(), lead)  # type: ignore[arg-type]

    rows = (await session.execute(select(Contact).where(Contact.lead_id == lead.id))).scalars().all()
    by_type: dict[str, list[str]] = {}
    for row in rows:
        by_type.setdefault(row.type, []).append(row.value)
    assert by_type == {
        "mobile": [MOBILE],
        "email": ["sales@smouha-academy.org"],
        "facebook": ["https://www.facebook.com/SmouhaAcademy"],
        "whatsapp_link": ["https://wa.me/201200090540"],
    }
    primary_mobile = next(row for row in rows if row.type == "mobile")
    assert primary_mobile.is_primary
