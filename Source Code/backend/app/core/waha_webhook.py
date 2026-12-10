"""Where WAHA (the QR-linked WhatsApp gateway) sends incoming messages, and the token that proves it.

Every WAHA session the app creates registers this webhook (see app/adapters/channels/waha.py), and
POST /api/v1/webhooks/whatsapp/waha accepts a request only when it carries the token in TOKEN_HEADER.
The token is derived from JWT_SECRET, so no extra server setting is needed; WAHA_WEBHOOK_SECRET overrides it.
"""

from __future__ import annotations

import hashlib
import hmac

from app.config import settings

TOKEN_HEADER = "X-Nexus-Webhook-Token"
WEBHOOK_PATH = "/api/v1/webhooks/whatsapp/waha"


def waha_webhook_url() -> str:
    """The URL WAHA posts incoming messages to: WAHA_WEBHOOK_URL, else PUBLIC_BASE_URL + the webhook path."""
    override = settings.WAHA_WEBHOOK_URL.strip()
    if override:
        return override
    return settings.PUBLIC_BASE_URL.rstrip("/") + WEBHOOK_PATH


def waha_webhook_token() -> str:
    """The shared secret WAHA sends back in TOKEN_HEADER (never logged)."""
    explicit = settings.WAHA_WEBHOOK_SECRET.strip()
    if explicit:
        return explicit
    return hmac.new(settings.JWT_SECRET.encode(), b"nexus-waha-webhook-v1", hashlib.sha256).hexdigest()


def token_matches(received: str | None) -> bool:
    return bool(received) and hmac.compare_digest(str(received), waha_webhook_token())
