"""Baileys VoIP bridge adapter for the WhatsApp Voice Agent channel."""

from __future__ import annotations

from typing import Any

import httpx

from app.config import settings


def _headers() -> dict[str, str]:
    headers: dict[str, str] = {"Content-Type": "application/json"}
    if settings.VOICE_BRIDGE_API_KEY:
        headers["X-Api-Key"] = settings.VOICE_BRIDGE_API_KEY
    return headers


class VoiceBridgeAdapter:
    """Controls a Baileys + baileys-caller session in the voice-bridge sidecar."""

    def __init__(self, session_name: str, base_url: str | None = None) -> None:
        self.session_name = session_name
        self.base_url = (base_url or settings.VOICE_BRIDGE_BASE_URL).rstrip("/")

    async def get_session_state(self) -> dict[str, Any]:
        async with httpx.AsyncClient(timeout=15.0) as client:
            resp = await client.get(
                f"{self.base_url}/api/sessions/{self.session_name}",
                headers=_headers(),
            )
            if resp.status_code == 404:
                create_resp = await client.post(
                    f"{self.base_url}/api/sessions",
                    headers=_headers(),
                    json={"name": self.session_name},
                )
                create_resp.raise_for_status()
                session_data = create_resp.json()
            else:
                resp.raise_for_status()
                session_data = resp.json()

            status = str(session_data.get("status") or "STARTING").upper()
            if status in ("FAILED", "STOPPED"):
                restart_resp = await client.post(
                    f"{self.base_url}/api/sessions",
                    headers=_headers(),
                    json={"name": self.session_name},
                )
                restart_resp.raise_for_status()
                session_data = restart_resp.json()
                status = str(session_data.get("status") or "STARTING").upper()

            qr_data_url: str | None = None
            if status == "SCAN_QR_CODE":
                qr_resp = await client.get(
                    f"{self.base_url}/api/sessions/{self.session_name}/qr",
                    headers=_headers(),
                )
                if qr_resp.status_code == 200:
                    qr_data_url = qr_resp.json().get("value")

            return {
                "status": status,
                "qr_data_url": qr_data_url,
                "me": session_data.get("me"),
            }

    async def logout_session(self) -> None:
        async with httpx.AsyncClient(timeout=15.0) as client:
            resp = await client.delete(
                f"{self.base_url}/api/sessions/{self.session_name}",
                headers=_headers(),
            )
            if resp.status_code not in (200, 204, 404):
                resp.raise_for_status()

    async def place_call(self, phone: str, token: str) -> dict[str, Any]:
        async with httpx.AsyncClient(timeout=20.0) as client:
            resp = await client.post(
                f"{self.base_url}/api/sessions/{self.session_name}/call",
                headers=_headers(),
                json={"phone": phone, "token": token},
            )
            resp.raise_for_status()
            return resp.json()
