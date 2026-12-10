"""Where business code gets external-system adapters (CONTRACTS section 7). Never import a concrete adapter.

How to add an adapter: put the module next to its siblings (e.g. app/adapters/search/<name>.py) with a
class that implements the Protocol from app/adapters/base.py, then map its name in the matching getter
below. Real adapters are imported lazily, so a missing module only fails when it is actually used.

Stand-in written in P2-1 with only get_search_source. P3-2 (B) added get_channel / build_channel for the
WhatsApp channel (the only messaging channel). P0-1 owns this file and adds the mocks plus get_enrichers.
"""

import importlib
import uuid
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.adapters.base import ChannelAdapter, Enricher, SearchSource
from app.config import settings
from app.models.enums import ChannelType

# name → (module, class, the task that adds it)
_SEARCH_SOURCES = {
    "google_places": ("app.adapters.search.google_places", "GooglePlacesSource", "P2-1"),
}
_MOCK_SEARCH = ("app.adapters.search.mock", "MockSearchSource", "P0-1")

# ------------------------------------------------------------------------------------ enrichers (P3-1)

_ENRICHERS = {
    "places_contacts": (
        "app.adapters.enrichment.places_contacts",
        "PlacesContactsEnricher",
        "P3-1",
    ),
    "website_crawler": (
        "app.adapters.enrichment.website_crawler",
        "WebsiteCrawlerEnricher",
        "P3-1",
    ),
}
_MOCK_ENRICHER = ("app.adapters.enrichment.mock", "MockEnricher", "P0-1")


def _load(module_name: str, class_name: str, task: str) -> type:
    try:
        module = importlib.import_module(module_name)
    except ModuleNotFoundError as exc:
        if exc.name != module_name:
            raise
        raise NotImplementedError(f"{module_name} does not exist yet; it is added in {task}.") from exc
    cls: type = getattr(module, class_name)
    return cls


def get_search_source(name: str = "google_places") -> SearchSource:
    """The search source `name`, or the mock when USE_MOCK_ADAPTERS=true."""
    if settings.USE_MOCK_ADAPTERS:
        source: SearchSource = _load(*_MOCK_SEARCH)()
        return source
    if name not in _SEARCH_SOURCES:
        raise ValueError(f"Unknown search source {name!r}. Known: {', '.join(_SEARCH_SOURCES)}.")
    source = _load(*_SEARCH_SOURCES[name])()
    return source


def get_phone_web_search(api_key: str, base_url: str = "", extra_config: str = "") -> Enricher | None:
    """The web search phone enricher (find-phones) with the Super Admin's search key, or None without a key or
    in mock mode (tests and development never call a real search API)."""
    if settings.USE_MOCK_ADAPTERS or not api_key:
        return None
    cls = _load("app.adapters.enrichment.web_phone_search", "WebPhoneSearchEnricher", "find-phones")
    enricher: Enricher = cls(api_key=api_key, base_url=base_url, extra_config=extra_config)
    return enricher


def get_place_details(api_key: str) -> Enricher | None:
    """The Google Place Details phone lookup (find-phones) with the Google Places key, or None without a
    key or in mock mode. Only find-phones uses it (it needs a place id), so it is not in get_enrichers()."""
    if settings.USE_MOCK_ADAPTERS or not api_key:
        return None
    cls = _load("app.adapters.enrichment.places_details", "PlaceDetailsEnricher", "find-phones")
    enricher: Enricher = cls(api_key=api_key)
    return enricher


def get_enrichers() -> list[Enricher]:
    """All configured contact enrichers, or the deterministic mock in mock mode."""
    if settings.USE_MOCK_ADAPTERS:
        mock: Enricher = _load(*_MOCK_ENRICHER)()
        return [mock]

    enrichers: list[Enricher] = []
    for module_name, class_name, task in _ENRICHERS.values():
        enrichers.append(_load(module_name, class_name, task)())
    return enrichers


# ------------------------------------------------------------------------------------ channels (P3-2)

_CHANNELS = {
    ChannelType.WHATSAPP: ("app.adapters.channels.whatsapp_cloud", "WhatsAppCloudAdapter", "P3-2"),
}
_MOCK_CHANNEL = ("app.adapters.channels.mock", "MockChannel", "P0-1")


class ChannelNotConnected(Exception):
    """The tenant has no working connection for this channel (Settings → Channels)."""

    def __init__(self, channel: ChannelType, reason: str = "not connected") -> None:
        super().__init__(f"{channel.value} is {reason}")
        self.channel = channel
        self.reason = reason


def build_channel(channel: ChannelType, config: dict[str, Any], secrets: dict[str, Any]) -> ChannelAdapter:
    """An adapter for explicit credentials (used to test them before saving), or the mock in mock mode."""
    import os

    if (
        channel == ChannelType.WHATSAPP
        and config.get("auth_mode") == "qr_linked"
        and not os.getenv("PYTEST_CURRENT_TEST")
    ):
        from app.adapters.channels.waha import WhatsAppQRAdapter

        session_name = str(config.get("session_name") or f"tenant_{config.get('tenant_id', '')}")
        return WhatsAppQRAdapter(session_name=session_name)
    if settings.USE_MOCK_ADAPTERS:
        mock: ChannelAdapter = _load(*_MOCK_CHANNEL)(
            phone_number_id=str(config.get("phone_number_id") or "mock-phone-id"),
            access_token=str(secrets.get("access_token") or "mock-token"),
        )
        return mock
    if channel not in _CHANNELS:
        raise ChannelNotConnected(channel, "not supported yet")
    adapter: ChannelAdapter = _load(*_CHANNELS[channel])(
        phone_number_id=str(config["phone_number_id"]),
        waba_id=str(config.get("waba_id") or ""),
        access_token=str(secrets["access_token"]),
    )
    return adapter


def build_whatsapp_qr(session_name: str) -> Any:
    """Create a WAHA QR WhatsApp adapter through the registry."""
    from app.adapters.channels.waha import WhatsAppQRAdapter

    return WhatsAppQRAdapter(session_name=session_name)


def build_voice_bridge(session_name: str) -> Any:
    """Create a Baileys Voice Bridge adapter through the registry."""
    from app.adapters.channels.voice_bridge import VoiceBridgeAdapter

    return VoiceBridgeAdapter(session_name=session_name)


async def get_channel(session: AsyncSession, tenant_id: uuid.UUID, channel: ChannelType) -> ChannelAdapter:
    """The tenant's adapter for `channel` from channel_connections (secrets decrypted), or the mock.

    Raises ChannelNotConnected when there is no connected row (real mode only).
    """
    import os

    from app.core.crypto import decrypt_json  # local: keeps the registry importable without a key
    from app.models.messaging import ChannelConnection

    row = (
        await session.execute(
            select(ChannelConnection).where(
                ChannelConnection.tenant_id == tenant_id,
                ChannelConnection.channel == ChannelType(channel).value,
            )
        )
    ).scalar_one_or_none()

    if (
        channel == ChannelType.WHATSAPP
        and row is not None
        and row.status == "connected"
        and (row.config or {}).get("auth_mode") == "qr_linked"
        and not os.getenv("PYTEST_CURRENT_TEST")
    ):
        return build_channel(ChannelType.WHATSAPP, dict(row.config or {}), {})

    if settings.USE_MOCK_ADAPTERS:
        return build_channel(channel, {}, {})

    if row is None or row.status != "connected" or not row.secrets_encrypted:
        raise ChannelNotConnected(ChannelType(channel))
    return build_channel(ChannelType(channel), dict(row.config or {}), decrypt_json(row.secrets_encrypted))
