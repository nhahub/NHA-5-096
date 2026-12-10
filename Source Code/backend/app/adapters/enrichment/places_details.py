"""Place Details phone lookup (find-phones).

Asks Google's official Places API (New) for one place's phone numbers:
    GET https://places.googleapis.com/v1/places/{place_id}
    headers X-Goog-Api-Key, X-Goog-FieldMask: nationalPhoneNumber,internationalPhoneNumber
Google Maps pages are never scraped (Google's terms forbid it); this API returns the same phone the Maps page
shows.

It acts only when the caller passes `place_id` (the find-phones job does; P3-1 enrichment does not) and
`known` has no phone yet, so it never pays for a lookup whose answer is already stored. Without an API key
it does nothing.
"""

import logging
from urllib.parse import quote

import httpx

from app.adapters.base import ContactCandidate
from app.config import settings
from app.core.phones import is_eg_mobile, normalize_eg_phone
from app.models.enums import ContactType

logger = logging.getLogger("app.adapters.enrichment.places_details")

BASE_URL = "https://places.googleapis.com/v1/places/"
FIELD_MASK = "nationalPhoneNumber,internationalPhoneNumber"
TIMEOUT_SECONDS = 10.0


class PlaceDetailsEnricher:
    name = "places_details"

    def __init__(self, api_key: str | None = None, *, client: httpx.AsyncClient | None = None) -> None:
        self._api_key = api_key if api_key is not None else settings.GOOGLE_PLACES_API_KEY
        self._client = client  # tests inject a mocked client

    async def enrich(
        self,
        *,
        lead_name: str,
        website: str | None,
        known: list[ContactCandidate],
        place_id: str | None = None,
        area: str | None = None,
    ) -> list[ContactCandidate]:
        if not place_id or not self._api_key:
            return []
        if any(normalize_eg_phone(c.value) for c in known):
            return []  # Google already gave us a phone; asking again returns the same one

        url = BASE_URL + quote(place_id, safe="")
        headers = {"X-Goog-Api-Key": self._api_key, "X-Goog-FieldMask": FIELD_MASK}
        if self._client is not None:
            response = await self._client.get(url, headers=headers, timeout=TIMEOUT_SECONDS)
        else:
            async with httpx.AsyncClient(timeout=httpx.Timeout(TIMEOUT_SECONDS)) as client:
                response = await client.get(url, headers=headers)
        if response.status_code >= 400:
            # 404 = the place is gone; anything else is logged without the key or the body
            logger.warning("place details HTTP %s", response.status_code)
            return []

        data = response.json()
        candidates: list[ContactCandidate] = []
        seen: set[str] = set()
        for raw in (data.get("internationalPhoneNumber"), data.get("nationalPhoneNumber")):
            phone = normalize_eg_phone(raw) if isinstance(raw, str) else None
            if phone is None or phone in seen:
                continue
            seen.add(phone)
            candidates.append(
                ContactCandidate(
                    type=ContactType.MOBILE if is_eg_mobile(phone) else ContactType.LANDLINE,
                    value=phone,
                    source="google_places",
                    confidence=0.9,
                )
            )
        return candidates
