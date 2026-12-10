"""Real-time Gemini 3.8 Live Voice Agent API & WebSocket audio bridge."""

from __future__ import annotations

import asyncio
import contextlib
import json
import logging
import uuid
from datetime import UTC, datetime, timedelta
from typing import Any

import jwt
import websockets
from fastapi import APIRouter, Depends, WebSocket, WebSocketDisconnect
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import settings
from app.core.crypto import CryptoError
from app.core.errors import AppError
from app.core.security import CurrentUser, get_current_user
from app.db import SessionLocal, get_session
from app.models.leads import Lead
from app.models.llm_provider import LlmProviderConfig
from app.models.tenants import BusinessSettings, Tenant
from app.services.llm_registry import decrypt_api_key

logger = logging.getLogger("app.api.voice")

router = APIRouter(prefix="/voice", tags=["voice"])

GEMINI_LIVE_MODEL = "models/gemini-3.8-live"


def create_voice_call_token(
    *,
    tenant_id: uuid.UUID,
    lead_id: uuid.UUID | None = None,
    expires_hours: int = 24,
) -> str:
    now = datetime.now(UTC)
    payload = {
        "purpose": "voice_call",
        "tenant_id": str(tenant_id),
        "lead_id": str(lead_id) if lead_id else None,
        "iat": int(now.timestamp()),
        "exp": int((now + timedelta(hours=expires_hours)).timestamp()),
    }
    return jwt.encode(payload, settings.JWT_SECRET, algorithm="HS256")


def decode_voice_call_token(token: str) -> dict[str, Any]:
    try:
        data = jwt.decode(token, settings.JWT_SECRET, algorithms=["HS256"])
        if data.get("purpose") != "voice_call":
            raise AppError("invalid_token", "Invalid voice call token.", status_code=401)
        return data
    except jwt.PyJWTError as exc:
        raise AppError("invalid_token", "Voice call link is invalid or expired.", status_code=401) from exc


async def _get_gemini_api_key(session: AsyncSession) -> str | None:
    rows = (
        (
            await session.execute(
                select(LlmProviderConfig)
                .where(LlmProviderConfig.provider_type == "gemini", LlmProviderConfig.is_active.is_(True))
                .order_by(LlmProviderConfig.is_primary.desc(), LlmProviderConfig.priority.asc())
            )
        )
        .scalars()
        .all()
    )
    for row in rows:
        try:
            key = decrypt_api_key(row.encrypted_api_key).strip()
            if key:
                return key
        except CryptoError:
            continue
    if settings.LLM_API_KEY and "generativelanguage.googleapis.com" in (settings.LLM_BASE_URL or ""):
        return settings.LLM_API_KEY.strip()
    return None


class TestVoiceSessionOut(BaseModel):
    token: str
    url: str


class VoiceSessionInfoOut(BaseModel):
    company_name: str
    lead_name: str | None
    language: str
    has_gemini_key: bool


@router.post("/test-session", response_model=TestVoiceSessionOut)
async def create_test_voice_session(
    user: CurrentUser = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
) -> TestVoiceSessionOut:
    key = await _get_gemini_api_key(session)
    if not key:
        raise AppError(
            "gemini_not_configured",
            "Super Admin must configure an active Google Gemini API key in LLM Providers first.",
            status_code=400,
        )
    token = create_voice_call_token(tenant_id=user.tenant_id, lead_id=None, expires_hours=4)
    return TestVoiceSessionOut(token=token, url=f"/voice-call/{token}")


@router.get("/session/{token}", response_model=VoiceSessionInfoOut)
async def get_voice_session_info(
    token: str,
    session: AsyncSession = Depends(get_session),
) -> VoiceSessionInfoOut:
    claims = decode_voice_call_token(token)
    tenant_id = uuid.UUID(str(claims["tenant_id"]))
    lead_id = uuid.UUID(str(claims["lead_id"])) if claims.get("lead_id") else None

    tenant = await session.get(Tenant, tenant_id)
    biz = (
        await session.execute(select(BusinessSettings).where(BusinessSettings.tenant_id == tenant_id))
    ).scalar_one_or_none()
    lead = await session.get(Lead, lead_id) if lead_id else None
    key = await _get_gemini_api_key(session)

    return VoiceSessionInfoOut(
        company_name=(biz.company_name if biz and biz.company_name else (tenant.name if tenant else "NEXUS")),
        lead_name=(lead.name if lead else None),
        language=(biz.language if biz else "en-US"),
        has_gemini_key=bool(key),
    )


def _build_voice_system_prompt(biz: BusinessSettings | None, company_name: str, lead_name: str | None) -> str:
    lang = biz.language if biz else "en-US"
    tone = biz.tone if biz else "friendly"
    products = json.dumps(biz.products or [], ensure_ascii=False) if biz else "[]"
    offers = biz.allowed_offers if biz else ""
    max_disc = biz.max_discount_percent if biz else 0
    caller = (
        f"The caller's name is {lead_name}." if lead_name else "You are speaking with a prospective customer."
    )
    return (
        f"You are the live AI voice sales assistant for {company_name}. {caller} "
        f"Speak naturally in {lang} with a {tone} tone. Keep answers concise, warm, "
        f"and conversational (1-3 short sentences per turn). "
        f"Only state facts about products and offers listed below; "
        f"never invent prices or discounts above {max_disc}%.\n"
        f"Products: {products}\n"
        f"Allowed offers: {offers or 'Standard pricing'}\n"
        f"Goal: answer the caller's questions, understand their needs, and help them take the next step."
    )


def _activity_detection(turns: str) -> dict[str, Any]:
    """Who decides when the caller's turn ends.

    "client": the client runs its own voice activity detection (voice-bridge for WhatsApp calls) and sends
    activity_start / activity_end; Gemini's detection is off, so only one detector judges the turn.
    "gemini" (default): Gemini's own detection, tuned by the VOICE_LIVE_* settings.
    """
    if turns == "client":
        return {"disabled": True}
    return {
        "disabled": False,
        "startOfSpeechSensitivity": settings.VOICE_LIVE_START_SENSITIVITY,
        "endOfSpeechSensitivity": settings.VOICE_LIVE_END_SENSITIVITY,
        "prefixPaddingMs": settings.VOICE_LIVE_PREFIX_PADDING_MS,
        "silenceDurationMs": settings.VOICE_LIVE_SILENCE_MS,
    }


def _speech_config(language: str | None) -> dict[str, Any]:
    config: dict[str, Any] = {"voiceConfig": {"prebuiltVoiceConfig": {"voiceName": "Aoede"}}}
    # Without a language code the model guesses the language from the audio and sometimes hears Arabic as
    # Spanish or French.
    if language:
        config["languageCode"] = language
    return config


@router.websocket("/live/{token}")
async def voice_live_ws(websocket: WebSocket, token: str, turns: str = "gemini") -> None:
    await websocket.accept()
    try:
        claims = decode_voice_call_token(token)
        tenant_id = uuid.UUID(str(claims["tenant_id"]))
        lead_id = uuid.UUID(str(claims["lead_id"])) if claims.get("lead_id") else None
    except AppError as exc:
        await websocket.send_json({"type": "error", "message": exc.message})
        await websocket.close(code=1008)
        return

    async with SessionLocal() as session:
        api_key = await _get_gemini_api_key(session)
        tenant = await session.get(Tenant, tenant_id)
        biz = (
            await session.execute(select(BusinessSettings).where(BusinessSettings.tenant_id == tenant_id))
        ).scalar_one_or_none()
        lead = await session.get(Lead, lead_id) if lead_id else None

    if not api_key:
        await websocket.send_json({"type": "error", "message": "Google Gemini API key is not configured."})
        await websocket.close(code=1011)
        return

    company_name = biz.company_name if biz and biz.company_name else (tenant.name if tenant else "NEXUS")
    system_prompt = _build_voice_system_prompt(biz, company_name, lead.name if lead else None)
    gemini_url = (
        "wss://generativelanguage.googleapis.com/ws/"
        f"google.ai.generativelanguage.v1beta.GenerativeService.BidiGenerateContent?key={api_key}"
    )

    try:
        async with websockets.connect(gemini_url, max_size=8 * 1024 * 1024) as gemini_ws:
            setup_msg = {
                "setup": {
                    "model": GEMINI_LIVE_MODEL,
                    "generationConfig": {
                        "responseModalities": ["AUDIO"],
                        "speechConfig": _speech_config(biz.language if biz else None),
                    },
                    "systemInstruction": {"parts": [{"text": system_prompt}]},
                    "realtimeInputConfig": {"automaticActivityDetection": _activity_detection(turns)},
                    "inputAudioTranscription": {},
                    "outputAudioTranscription": {},
                }
            }
            await gemini_ws.send(json.dumps(setup_msg))
            raw_setup_ack = await asyncio.wait_for(gemini_ws.recv(), timeout=15.0)
            logger.info("gemini live setup ack: %s", str(raw_setup_ack)[:120])
            await websocket.send_json({"type": "ready", "company_name": company_name})

            # Trigger an initial warm greeting from the voice agent
            await gemini_ws.send(
                json.dumps(
                    {
                        "clientContent": {
                            "turns": [
                                {
                                    "role": "user",
                                    "parts": [
                                        {
                                            "text": (
                                                f"Greet the caller warmly on behalf of {company_name} "
                                                "and ask how you can help."
                                            )
                                        }
                                    ],
                                }
                            ],
                            "turnComplete": True,
                        }
                    }
                )
            )

            async def client_to_gemini() -> None:
                try:
                    while True:
                        msg_text = await websocket.receive_text()
                        data = json.loads(msg_text)
                        msg_type = data.get("type")
                        if msg_type == "audio" and data.get("data"):
                            await gemini_ws.send(
                                json.dumps(
                                    {
                                        "realtimeInput": {
                                            "audio": {
                                                "mimeType": "audio/pcm;rate=16000",
                                                "data": data["data"],
                                            }
                                        }
                                    }
                                )
                            )
                        elif msg_type in ("activity_start", "activity_end") and turns == "client":
                            key = "activityStart" if msg_type == "activity_start" else "activityEnd"
                            await gemini_ws.send(json.dumps({"realtimeInput": {key: {}}}))
                        elif msg_type == "text" and data.get("text"):
                            await gemini_ws.send(
                                json.dumps(
                                    {
                                        "clientContent": {
                                            "turns": [
                                                {"role": "user", "parts": [{"text": str(data["text"])}]}
                                            ],
                                            "turnComplete": True,
                                        }
                                    }
                                )
                            )
                except WebSocketDisconnect:
                    return

            async def gemini_to_client() -> None:
                try:
                    async for raw in gemini_ws:
                        payload = json.loads(raw)
                        server_content = payload.get("serverContent")
                        if not isinstance(server_content, dict):
                            continue

                        in_trans = server_content.get("inputTranscription")
                        if isinstance(in_trans, dict) and in_trans.get("text"):
                            await websocket.send_json({"type": "user_transcript", "text": in_trans["text"]})

                        out_trans = server_content.get("outputTranscription")
                        if isinstance(out_trans, dict) and out_trans.get("text"):
                            await websocket.send_json({"type": "agent_transcript", "text": out_trans["text"]})

                        model_turn = server_content.get("modelTurn")
                        if isinstance(model_turn, dict):
                            for part in model_turn.get("parts", []):
                                if not isinstance(part, dict):
                                    continue
                                inline = part.get("inlineData")
                                if isinstance(inline, dict) and inline.get("data"):
                                    await websocket.send_json(
                                        {
                                            "type": "audio",
                                            "mimeType": inline.get("mimeType", "audio/pcm;rate=24000"),
                                            "data": inline["data"],
                                        }
                                    )
                        if server_content.get("turnComplete"):
                            await websocket.send_json({"type": "turn_complete"})
                        if server_content.get("interrupted"):
                            await websocket.send_json({"type": "interrupted"})
                except websockets.ConnectionClosed:
                    return

            t1 = asyncio.create_task(client_to_gemini())
            t2 = asyncio.create_task(gemini_to_client())
            done, pending = await asyncio.wait([t1, t2], return_when=asyncio.FIRST_COMPLETED)
            for p in pending:
                p.cancel()
            for d in done:
                task_exc = d.exception()
                if task_exc and not isinstance(task_exc, asyncio.CancelledError):
                    logger.warning("voice live stream ended: %s", task_exc)
    except Exception as exc:
        logger.exception("voice live error: %s", exc)
        with contextlib.suppress(Exception):
            await websocket.send_json(
                {"type": "error", "message": "Voice session ended or could not connect to Gemini Live."}
            )
    finally:
        with contextlib.suppress(Exception):
            await websocket.close()
