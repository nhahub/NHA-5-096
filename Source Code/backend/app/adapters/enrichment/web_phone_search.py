"""Web search for a business's phone number (find-phones).

The agent searches Google itself through the search API set in Super Admin → Search sources ("Google Search
(Serper / CSE)"): one query for the business's number and one scoped to its Facebook / Instagram pages.
Numbers are read from Google's own result data (snippets, titles, knowledge panel, local results). Facebook
and Instagram are never opened or scraped (their terms forbid automated collection and they need a login);
Google's public snippet of those pages often shows the number.

A number is kept only when the same result mentions the business's name, so a similar shop's number is not
taken. Numbers found this way have confidence 0.5 (below Google Places and the business website)."""

import logging
import re
from typing import Any

import httpx

from app.adapters.base import ContactCandidate
from app.core.phones import is_eg_mobile, normalize_eg_phone
from app.models.enums import ContactType

logger = logging.getLogger("app.adapters.enrichment.web_phone_search")

SERPER_URL = "https://google.serper.dev/search"
TIMEOUT_SECONDS = 15.0
RESULTS_PER_QUERY = 10
CONFIDENCE = 0.5

_ARABIC_DIGITS = str.maketrans("٠١٢٣٤٥٦٧٨٩۰۱۲۳۴۵۶۷۸۹", "01234567890123456789")
_PHONE_RE = re.compile(r"(?:\+|00)?(?:20)?\s*\(?0?1[0125]\)?[\s.\-]*\d{3,4}[\s.\-]*\d{4}")
_WORD_RE = re.compile(r"[\w؀-ۿ]+", re.UNICODE)
_DIACRITICS_RE = re.compile(r"[ً-ْـ]")
# Words too common in shop names to prove a result is about this business.
_GENERIC = {
    "the",
    "and",
    "for",
    "shop",
    "store",
    "kids",
    "baby",
    "clothes",
    "clothing",
    "fashion",
    "egypt",
    "cairo",
    "company",
    "co",
    "group",
    "official",
    "page",
    "demo",
    "restaurant",
    "pharmacy",
    "cafe",
    "محل",
    "محلات",
    "مطعم",
    "صيدلية",
    "شركة",
    "ملابس",
    "اطفال",
    "أطفال",
    "مصر",
    "القاهرة",
    "الرسمية",
    "تجريبي",
}


def _normalize(text: str) -> str:
    text = _DIACRITICS_RE.sub("", text.lower())
    return text.replace("أ", "ا").replace("إ", "ا").replace("آ", "ا").replace("ة", "ه").replace("ى", "ي")


def name_tokens(lead_name: str) -> set[str]:
    """The distinctive words of a business name (Arabic and English), used to check a result is about it."""
    return {w for w in _WORD_RE.findall(_normalize(lead_name)) if len(w) >= 3 and w not in _GENERIC}


def mentions(text: str, tokens: set[str]) -> bool:
    if not tokens:
        return False
    words = set(_WORD_RE.findall(_normalize(text)))
    return bool(words & tokens)


def mobiles_in(text: str) -> list[str]:
    found: list[str] = []
    for raw in _PHONE_RE.findall(text.translate(_ARABIC_DIGITS)):
        phone = normalize_eg_phone(raw)
        if phone and is_eg_mobile(phone) and phone not in found:
            found.append(phone)
    return found


def _texts(data: dict[str, Any]) -> list[tuple[str, str]]:
    """(text that must mention the business, text that may hold the number) for every result block."""
    blocks: list[tuple[str, str]] = []
    kg = data.get("knowledgeGraph")
    if isinstance(kg, dict):
        raw_attrs = kg.get("attributes")
        attrs: dict[str, Any] = raw_attrs if isinstance(raw_attrs, dict) else {}
        values = " ".join(
            str(v) for v in [kg.get("phoneNumber"), kg.get("description"), *attrs.values()] if v
        )
        blocks.append((str(kg.get("title") or ""), values))
    for place in data.get("places") or []:
        if isinstance(place, dict):
            blocks.append((str(place.get("title") or ""), str(place.get("phoneNumber") or "")))
    for item in [*(data.get("organic") or []), *(data.get("items") or [])]:  # Serper / Google CSE
        if isinstance(item, dict):
            text = " ".join(str(item.get(k) or "") for k in ("title", "snippet"))
            blocks.append((text + " " + str(item.get("link") or ""), text))
    return blocks


class WebPhoneSearchEnricher:
    name = "web_phone_search"

    def __init__(
        self,
        *,
        api_key: str,
        base_url: str = SERPER_URL,
        extra_config: str = "",
        client: httpx.AsyncClient | None = None,
    ) -> None:
        self._api_key = api_key
        self._base_url = base_url or SERPER_URL
        self._cx = extra_config  # Google CSE engine id when base_url is the CSE endpoint
        self._client = client

    async def enrich(
        self,
        *,
        lead_name: str,
        website: str | None,
        known: list[ContactCandidate],
        place_id: str | None = None,
        area: str | None = None,
    ) -> list[ContactCandidate]:
        tokens = name_tokens(lead_name)
        if not self._api_key or not tokens:
            return []
        where = f" {area}" if area else ""
        queries = [
            f'"{lead_name}"{where} رقم OR موبايل OR واتساب OR phone',
            f'"{lead_name}"{where} site:facebook.com OR site:instagram.com',
        ]
        found: list[ContactCandidate] = []
        seen: set[str] = set()
        for query in queries:
            data = await self._search(query)
            for about, text in _texts(data):
                if not mentions(about, tokens):
                    continue  # a result about another business
                for phone in mobiles_in(text):
                    if phone not in seen:
                        seen.add(phone)
                        found.append(
                            ContactCandidate(
                                type=ContactType.MOBILE,
                                value=phone,
                                source="web_search",
                                confidence=CONFIDENCE,
                            )
                        )
            if found:
                break  # the second query only runs when the first found nothing
        return found

    async def _search(self, query: str) -> dict[str, Any]:
        try:
            if self._client is not None:
                return await self._request(self._client, query)
            async with httpx.AsyncClient(timeout=httpx.Timeout(TIMEOUT_SECONDS)) as client:
                return await self._request(client, query)
        except (httpx.HTTPError, ValueError) as exc:
            logger.warning("phone web search failed: %s", type(exc).__name__)
            return {}

    async def _request(self, client: httpx.AsyncClient, query: str) -> dict[str, Any]:
        if "googleapis.com/customsearch" in self._base_url:
            res = await client.get(
                self._base_url,
                params={"key": self._api_key, "cx": self._cx, "q": query, "num": RESULTS_PER_QUERY},
            )
        else:
            res = await client.post(
                self._base_url,
                headers={"X-API-KEY": self._api_key, "Content-Type": "application/json"},
                json={"q": query, "gl": "eg", "num": RESULTS_PER_QUERY},
            )
        if res.status_code >= 400:
            logger.warning("phone web search HTTP %s", res.status_code)
            return {}
        data = res.json()
        return data if isinstance(data, dict) else {}
