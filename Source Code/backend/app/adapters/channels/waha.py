"""WAHA (WhatsApp HTTP API) QR-linked adapter for per-tenant WhatsApp sessions."""

from __future__ import annotations

import base64
import logging
import time
from typing import Any

import httpx

from app.adapters.base import ChannelAdapter, SendResult, TemplateInfo
from app.config import settings
from app.core.waha_webhook import TOKEN_HEADER, waha_webhook_token, waha_webhook_url
from app.models.enums import ChannelType

logger = logging.getLogger("app.adapters.waha")


def webhook_config() -> dict[str, Any]:
    """The session config that makes WAHA forward incoming messages to the app, with the shared token."""
    return {
        "webhooks": [
            {
                "url": waha_webhook_url(),
                "events": ["message", "call.received"],
                "retries": {"policy": "linear", "delaySeconds": 2, "attempts": 5},
                "customHeaders": [{"name": TOKEN_HEADER, "value": waha_webhook_token()}],
            }
        ]
    }


def has_our_webhook(info: dict[str, Any]) -> bool | None:
    """Whether a session (GET /api/sessions/{name}) already forwards "message" events to our URL.

    Only the URL and the event are compared: WAHA may hide or reshape header values in its answer, and
    comparing them made every poll re-apply the config (each update restarts the session and kills the QR
    being scanned). None when the answer has no `config` at all: unknown, so leave it alone.
    """
    if "config" not in info:
        return None
    hooks = (info.get("config") or {}).get("webhooks") or []
    url = waha_webhook_url()
    return any(
        isinstance(hook, dict) and hook.get("url") == url and "message" in (hook.get("events") or [])
        for hook in hooks
    )


# Session name -> when its config was last updated by this process. An update restarts the session (a new
# QR), so it is done at most once per CONFIG_UPDATE_COOLDOWN even if WAHA keeps reporting no webhook.
CONFIG_UPDATE_COOLDOWN = 600.0
_config_updated_at: dict[str, float] = {}


class WhatsAppQRAdapter(ChannelAdapter):
    """Per-tenant WhatsApp adapter backed by a WAHA (WhatsApp HTTP API) container."""

    channel: ChannelType = ChannelType.WHATSAPP

    def __init__(
        self,
        *,
        session_name: str,
        base_url: str | None = None,
        api_key: str | None = None,
    ) -> None:
        self.session_name = session_name
        self.base_url = (base_url or settings.WAHA_BASE_URL).rstrip("/")
        self.api_key = api_key if api_key is not None else settings.WAHA_API_KEY

    def _headers(self) -> dict[str, str]:
        headers = {"Content-Type": "application/json"}
        if self.api_key:
            headers["X-Api-Key"] = self.api_key
        return headers

    @staticmethod
    def _chat_id(phone: str) -> str:
        digits = "".join(ch for ch in phone if ch.isdigit())
        return f"{digits}@c.us"

    async def get_session_state(self) -> dict[str, Any]:
        """Return WAHA session info + QR image data URL if waiting for scan.

        Safe to call from several polls at once and self-healing:
        - a missing session is created; if a concurrent poll created it first (WAHA answers 409/422),
          it is read again;
        - a STOPPED session is started and a FAILED one (e.g. no scan before the QR codes ran out) is
          restarted, so the caller gets a fresh QR instead of a dead end;
        - while the QR rotates WAHA may not have the next image yet: ``qr_data_url`` is then None and
          the caller should simply poll again.
        Network errors raise ``httpx.TransportError``; other gateway errors raise ``httpx.HTTPStatusError``.
        """
        async with httpx.AsyncClient(timeout=15.0) as client:
            info = await self._get_or_create(client)
            status = str(info.get("status") or "STARTING").upper()
            # A session created before the webhook existed (or re-linked after an unlink) does not forward
            # incoming messages: add it. Only while not WORKING, so a linked phone is never restarted here.
            if status != "WORKING" and has_our_webhook(info) is False and self._may_update_config():
                await self._update_config(client)
                status = "STARTING"
            if status in ("STOPPED", "FAILED"):
                await self._start(client, restart=status == "FAILED")
                status = "STARTING"

            qr_data_url: str | None = None
            if status == "SCAN_QR_CODE":
                qr_data_url = await self._fetch_qr(client)

            return {
                "status": status,
                "me": info.get("me"),
                "qr_data_url": qr_data_url,
            }

    async def _get_or_create(self, client: httpx.AsyncClient) -> dict[str, Any]:
        url = f"{self.base_url}/api/sessions/{self.session_name}"
        res = await client.get(url, headers=self._headers())
        if res.status_code != 404:
            res.raise_for_status()
            return dict(res.json())
        created = await client.post(
            f"{self.base_url}/api/sessions",
            headers=self._headers(),
            json={"name": self.session_name, "start": True, "config": webhook_config()},
        )
        if created.status_code in (409, 422):
            # Another poll (a second tab, React StrictMode, a refresh) created it a moment ago: read it.
            again = await client.get(url, headers=self._headers())
            again.raise_for_status()
            return dict(again.json())
        created.raise_for_status()
        return dict(created.json())

    def _may_update_config(self) -> bool:
        last = _config_updated_at.get(self.session_name)
        now = time.monotonic()
        if last is not None and now - last < CONFIG_UPDATE_COOLDOWN:
            return False
        _config_updated_at[self.session_name] = now
        return True

    async def _update_config(self, client: httpx.AsyncClient) -> None:
        """Set the session's config (the webhook). WAHA restarts a running session to apply it."""
        url = f"{self.base_url}/api/sessions/{self.session_name}"
        body = {"name": self.session_name, "config": webhook_config()}
        res = await client.put(url, headers=self._headers(), json=body)
        if res.status_code in (404, 405):  # versions that update with POST /api/sessions/{name}
            res = await client.post(url, headers=self._headers(), json=body)
        if res.status_code >= 400:
            logger.warning("WAHA config update of %s answered HTTP %s", self.session_name, res.status_code)

    async def _start(self, client: httpx.AsyncClient, *, restart: bool) -> None:
        base = f"{self.base_url}/api/sessions/{self.session_name}"
        if restart:
            res = await client.post(f"{base}/restart", headers=self._headers())
            if res.status_code not in (404, 405):
                if res.status_code >= 400:
                    logger.warning("WAHA restart of %s answered HTTP %s", self.session_name, res.status_code)
                return
            # A WAHA version without /restart: stop, then start.
            await client.post(f"{base}/stop", headers=self._headers())
        res = await client.post(f"{base}/start", headers=self._headers())
        # 422 = already started by a concurrent poll; anything else is logged and the next poll will show it.
        if res.status_code >= 400 and res.status_code != 422:
            logger.warning("WAHA start of %s answered HTTP %s", self.session_name, res.status_code)

    async def _fetch_qr(self, client: httpx.AsyncClient) -> str | None:
        qr_res = await client.get(
            f"{self.base_url}/api/{self.session_name}/auth/qr",
            headers=self._headers(),
            params={"format": "image"},
        )
        if qr_res.status_code != 200 or not qr_res.content:
            logger.info("WAHA QR for %s not ready (HTTP %s)", self.session_name, qr_res.status_code)
            return None
        b64 = base64.b64encode(qr_res.content).decode("ascii")
        mime = qr_res.headers.get("content-type", "image/png").split(";")[0]
        return f"data:{mime};base64,{b64}"

    async def resolve_lid(self, lid: str) -> str | None:
        """Resolve a WhatsApp @lid identifier to a phone number via WAHA."""
        from urllib.parse import quote

        try:
            async with httpx.AsyncClient(timeout=10.0) as client:
                res = await client.get(
                    f"{self.base_url}/api/{self.session_name}/lids/{quote(lid, safe='')}",
                    headers=self._headers(),
                )
                if res.status_code == 200:
                    pn = str((res.json() or {}).get("pn") or "")
                    if "@" in pn:
                        return pn.split("@")[0]
                    if pn:
                        return pn
        except Exception:
            logger.debug("WAHA resolve_lid failed for %s", lid)
        return None

    async def logout_session(self) -> None:
        """Log the phone out and delete the session, so the next link creates a fresh one with the webhook."""
        base = f"{self.base_url}/api/sessions/{self.session_name}"
        async with httpx.AsyncClient(timeout=15.0) as client:
            await client.post(f"{base}/logout", headers=self._headers())
            res = await client.delete(base, headers=self._headers())
            if res.status_code >= 400 and res.status_code != 404:
                logger.warning("WAHA delete of %s answered HTTP %s", self.session_name, res.status_code)
        _config_updated_at.pop(self.session_name, None)

    async def check_connection(self) -> tuple[bool, str]:
        try:
            state = await self.get_session_state()
            if state["status"] == "WORKING":
                me = state.get("me") or {}
                return True, str(me.get("id") or me.get("pushName") or "WhatsApp QR connected")
            return False, f"Session status: {state['status']}"
        except Exception as exc:
            return False, str(exc)

    async def send_text(self, to: str, body: str) -> SendResult:
        try:
            async with httpx.AsyncClient(timeout=20.0) as client:
                res = await client.post(
                    f"{self.base_url}/api/sendText",
                    headers=self._headers(),
                    json={
                        "session": self.session_name,
                        "chatId": self._chat_id(to),
                        "text": body,
                    },
                )
                if res.status_code >= 400:
                    return SendResult(ok=False, error=f"WAHA HTTP {res.status_code}: {res.text[:200]}")
                data = res.json()
                msg_id = str(data.get("id") or data.get("_data", {}).get("id", {}).get("_serialized") or "")
                return SendResult(ok=True, provider_message_id=msg_id or None)
        except Exception as exc:
            logger.exception("WAHA send_text failed")
            return SendResult(ok=False, error=str(exc))

    async def send_template(
        self, to: str, template_name: str, language: str, params: list[str]
    ) -> SendResult:
        # QR-linked WhatsApp sends free-form text directly without Meta template restrictions.
        text = " ".join(p.strip() for p in params if p and p.strip()) or template_name
        return await self.send_text(to, text)

    async def list_templates(self) -> list[TemplateInfo]:
        return []
