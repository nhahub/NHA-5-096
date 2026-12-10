"""Meta WhatsApp webhook (CONTRACTS section 11, P3-2). URL: {PUBLIC_BASE_URL}/api/v1/webhooks/whatsapp

GET  verification handshake: hub.mode=subscribe & hub.verify_token == WHATSAPP_VERIFY_TOKEN → hub.challenge
POST events, signed with X-Hub-Signature-256 (HMAC-SHA256 of the raw body, key WHATSAPP_APP_SECRET; 401 if
     invalid). Routed to the tenant by metadata.phone_number_id → channel_connections. Idempotent
     (provider_message_id is unique), so Meta's retries are harmless. Answers 200 quickly: the reply pipeline
     runs in the worker (job_handle_inbound).
Only the webhook *parser* comes from the adapter module (pure functions); sending goes through the registry.
"""

import json
import logging
import uuid
from typing import Any

from fastapi import APIRouter, Depends, Query, Request
from fastapi.responses import PlainTextResponse
from sqlalchemy.ext.asyncio import AsyncSession

from app.adapters.channels.whatsapp_cloud import parse_webhook, verify_signature
from app.config import settings
from app.core.errors import AppError
from app.db import get_session
from app.services import messaging
from app.workers.queue import enqueue

logger = logging.getLogger("app.api.webhooks_whatsapp")

router = APIRouter(prefix="/webhooks/whatsapp", tags=["webhooks"])


@router.get("", response_class=PlainTextResponse)
async def verify(
    mode: str | None = Query(None, alias="hub.mode"),
    token: str | None = Query(None, alias="hub.verify_token"),
    challenge: str | None = Query(None, alias="hub.challenge"),
) -> PlainTextResponse:
    expected = settings.WHATSAPP_VERIFY_TOKEN
    if mode == "subscribe" and expected and token == expected and challenge is not None:
        return PlainTextResponse(challenge)
    raise AppError("forbidden", "Webhook verification failed (check WHATSAPP_VERIFY_TOKEN).", 403)


def _check_signature(raw: bytes, header: str | None) -> None:
    secret = settings.WHATSAPP_APP_SECRET
    if not secret:
        if settings.USE_MOCK_ADAPTERS:
            logger.warning("WHATSAPP_APP_SECRET is not set; accepting an unsigned webhook (mock mode only)")
            return
        raise AppError(
            "unauthorized", "Webhook signature cannot be checked: WHATSAPP_APP_SECRET is not set.", 401
        )
    if not verify_signature(raw, header, secret):
        raise AppError("unauthorized", "Invalid webhook signature.", 401)


@router.post("")
async def receive(request: Request, session: AsyncSession = Depends(get_session)) -> dict[str, Any]:
    raw = await request.body()
    _check_signature(raw, request.headers.get("X-Hub-Signature-256"))
    try:
        payload = json.loads(raw or b"{}")
    except ValueError as exc:
        raise AppError("invalid_payload", "The webhook body is not JSON.", 400) from exc
    inbound, statuses = parse_webhook(payload if isinstance(payload, dict) else {})

    stored: list[uuid.UUID] = []
    duplicates = unknown = updated = 0
    for item in inbound:
        try:
            outcome = await messaging.handle_inbound(session, item)
            await session.commit()
        except Exception:  # one bad event must not lose the others
            await session.rollback()
            logger.exception("whatsapp webhook: could not store an inbound message")
            continue
        if outcome.duplicate:
            duplicates += 1
        elif outcome.message is None:
            unknown += 1
        else:
            stored.append(outcome.message.id)
    for account, status in statuses:
        try:
            if await messaging.apply_status(session, account, status):
                updated += 1
            await session.commit()
        except Exception:
            await session.rollback()
            logger.exception("whatsapp webhook: could not apply a status update")

    for message_id in stored:
        try:
            await enqueue("job_handle_inbound", message_id=str(message_id), _job_id=f"inbound:{message_id}")
        except Exception:
            logger.exception("could not enqueue job_handle_inbound for %s", message_id)
    return {
        "ok": True,
        "stored": len(stored),
        "duplicates": duplicates,
        "unknown": unknown,
        "statuses": updated,
    }


@router.post("/waha")
async def receive_waha(request: Request, session: AsyncSession = Depends(get_session)) -> dict[str, Any]:
    """Receive inbound WhatsApp messages from WAHA QR-linked sessions."""
    from datetime import UTC, datetime, timedelta

    from sqlalchemy import select

    from app.core import lead_state
    from app.core.phones import normalize_eg_phone
    from app.core.waha_webhook import TOKEN_HEADER, token_matches
    from app.models.enums import (
        ChannelType,
        LeadStatus,
        MessageAuthor,
        MessageDirection,
        MessageKind,
        MessageStatus,
    )
    from app.models.leads import Contact, Lead
    from app.models.messaging import ChannelConnection, Conversation, Message

    # Only our WAHA knows the token (set on every session we create); others could post fake replies.
    if not token_matches(request.headers.get(TOKEN_HEADER)):
        logger.warning("waha webhook: rejected a request without a valid token")
        raise AppError("unauthorized", "Invalid webhook token.", 401)

    try:
        data = await request.json()
    except Exception:
        return {"ok": False, "reason": "invalid_json"}

    event_name = data.get("event") if isinstance(data, dict) else None
    if not isinstance(data, dict) or event_name not in ("message", "call.received"):
        return {"ok": True, "ignored": True}

    payload = data.get("payload") or {}
    if payload.get("fromMe"):
        return {"ok": True, "ignored": "from_me"}

    session_name = str(data.get("session") or "")
    raw_jid = str(payload.get("from") or "")
    if raw_jid.endswith("@lid"):
        alt = (payload.get("_data") or {}).get("key", {}).get("remoteJidAlt") or ""
        if alt:
            raw_jid = str(alt)
        elif session_name:
            from app.adapters import registry

            bare_lid = f"{raw_jid.split('@')[0].split(':')[0]}@lid"
            resolved_pn = await registry.build_whatsapp_qr(session_name).resolve_lid(bare_lid)
            if resolved_pn:
                raw_jid = resolved_pn
    raw_from = raw_jid.split("@")[0]

    if event_name == "call.received":
        if not session_name or not raw_from:
            return {"ok": True, "ignored": "empty_call"}
        conn = (
            await session.execute(
                select(ChannelConnection).where(
                    ChannelConnection.channel == ChannelType.WHATSAPP.value,
                    ChannelConnection.config["session_name"].astext == session_name,
                )
            )
        ).scalar_one_or_none()
        if conn is None:
            return {"ok": True, "unknown_session": session_name}
        # If the dedicated WhatsApp Voice Agent channel is connected, let voice-bridge handle calls
        voice_conn = (
            await session.execute(
                select(ChannelConnection.id).where(
                    ChannelConnection.tenant_id == conn.tenant_id,
                    ChannelConnection.channel == ChannelType.WHATSAPP_VOICE.value,
                    ChannelConnection.status == "connected",
                )
            )
        ).scalar_one_or_none()
        if voice_conn is not None:
            return {"ok": True, "event": "call.received", "handled_by": "whatsapp_voice"}
        normalized = normalize_eg_phone(raw_from) or f"+{raw_from.lstrip('+')}"
        lead_id = (
            await session.execute(
                select(Contact.lead_id)
                .join(Lead, Lead.id == Contact.lead_id)
                .where(Contact.tenant_id == conn.tenant_id, Contact.value.in_([normalized, raw_from]))
                .order_by(Lead.last_outbound_at.desc().nullslast(), Contact.created_at.desc())
                .limit(1)
            )
        ).scalar_one_or_none()

        from app.adapters import registry
        from app.api.voice import create_voice_call_token

        token = create_voice_call_token(tenant_id=conn.tenant_id, lead_id=lead_id, expires_hours=24)
        voice_url = f"{settings.FRONTEND_ORIGIN.rstrip('/')}/voice-call/{token}"
        reply_text = (
            "Thanks for calling! Our AI Voice Agent is ready to talk with you live — "
            f"tap here to start your voice call right now: {voice_url}"
        )
        adapter = registry.build_whatsapp_qr(session_name)
        await adapter.send_text(normalized, reply_text)
        return {"ok": True, "event": "call.received", "voice_url": voice_url}

    body_text = str(payload.get("body") or "").strip()
    msg_id = str(payload.get("id") or f"waha:{uuid.uuid4()}")
    if not session_name or not raw_from or not body_text:
        return {"ok": True, "ignored": "empty"}

    conn = (
        await session.execute(
            select(ChannelConnection).where(
                ChannelConnection.channel == ChannelType.WHATSAPP.value,
                ChannelConnection.config["session_name"].astext == session_name,
            )
        )
    ).scalar_one_or_none()
    if conn is None:
        return {"ok": True, "unknown_session": session_name}

    existing = (
        await session.execute(select(Message.id).where(Message.provider_message_id == msg_id).limit(1))
    ).scalar_one_or_none()
    if existing is not None:
        return {"ok": True, "duplicate": True}

    normalized = normalize_eg_phone(raw_from) or f"+{raw_from.lstrip('+')}"
    # 1. Prefer the lead that most recently sent an outbound message to this phone (direct or demo-redirected)
    lead_id = (
        await session.execute(
            select(Message.lead_id)
            .where(
                Message.tenant_id == conn.tenant_id,
                Message.direction == MessageDirection.OUTBOUND.value,
                Message.redirected_to.in_([normalized, raw_from]),
            )
            .order_by(Message.created_at.desc())
            .limit(1)
        )
    ).scalar_one_or_none()
    if lead_id is None:
        lead_id = (
            await session.execute(
                select(Contact.lead_id)
                .join(Lead, Lead.id == Contact.lead_id)
                .where(Contact.tenant_id == conn.tenant_id, Contact.value.in_([normalized, raw_from]))
                .order_by(Lead.last_outbound_at.desc().nullslast(), Contact.created_at.desc())
                .limit(1)
            )
        ).scalar_one_or_none()
    if lead_id is None:
        return {"ok": True, "unknown_contact": normalized}

    lead = await session.get(Lead, lead_id)
    if lead is None:
        return {"ok": True, "unknown_lead": True}

    conv = (
        await session.execute(
            select(Conversation).where(
                Conversation.tenant_id == conn.tenant_id,
                Conversation.lead_id == lead.id,
                Conversation.channel == ChannelType.WHATSAPP.value,
            )
        )
    ).scalar_one_or_none()
    now = datetime.now(UTC)
    if conv is None:
        conv = Conversation(
            tenant_id=conn.tenant_id,
            lead_id=lead.id,
            channel=ChannelType.WHATSAPP.value,
            contact_value=normalized,
            window_expires_at=now + timedelta(hours=24),
        )
        session.add(conv)
        await session.flush()
    else:
        conv.window_expires_at = now + timedelta(hours=24)

    inbound_msg = Message(
        tenant_id=conn.tenant_id,
        conversation_id=conv.id,
        lead_id=lead.id,
        direction=MessageDirection.INBOUND.value,
        channel=ChannelType.WHATSAPP.value,
        author=MessageAuthor.LEAD.value,
        kind=MessageKind.TEXT.value,
        body=body_text,
        status=MessageStatus.RECEIVED.value,
        provider_message_id=msg_id,
        sent_at=now,
    )
    session.add(inbound_msg)
    lead.last_inbound_at = now
    current = LeadStatus(lead.status)
    if current != LeadStatus.REPLIED and lead_state.is_allowed(current, LeadStatus.REPLIED):
        await lead_state.transition(session, lead, LeadStatus.REPLIED, reason="waha inbound", actor="system")
    await session.commit()
    await session.refresh(inbound_msg)

    try:
        await enqueue(
            "job_handle_inbound", message_id=str(inbound_msg.id), _job_id=f"inbound:{inbound_msg.id}"
        )
    except Exception:
        logger.exception("could not enqueue job_handle_inbound for %s", inbound_msg.id)
    return {"ok": True, "message_id": str(inbound_msg.id)}


@router.post("/voice-call")
async def receive_voice_bridge_call(
    request: Request,
    session: AsyncSession = Depends(get_session),
) -> dict[str, Any]:
    """Receive incoming WhatsApp call notification from voice-bridge and issue a Gemini Live token."""
    import hmac

    from sqlalchemy import select

    from app.api.voice import create_voice_call_token
    from app.core.phones import normalize_eg_phone
    from app.core.waha_webhook import TOKEN_HEADER, token_matches
    from app.models.enums import ChannelType
    from app.models.leads import Contact, Lead
    from app.models.messaging import ChannelConnection

    api_key_hdr = request.headers.get("X-Api-Key") or ""
    valid_api_key = bool(settings.VOICE_BRIDGE_API_KEY) and hmac.compare_digest(
        api_key_hdr, settings.VOICE_BRIDGE_API_KEY
    )
    if not valid_api_key and not token_matches(request.headers.get(TOKEN_HEADER)):
        raise AppError("unauthorized", "Invalid voice bridge token.", 401)

    try:
        data = await request.json()
    except Exception:
        return {"ok": False, "reason": "invalid_json"}

    session_name = str(data.get("session") or "").strip()
    raw_from = str(data.get("from") or "").strip()
    if not session_name or not raw_from:
        return {"ok": False, "reason": "missing_fields"}

    conn = (
        await session.execute(
            select(ChannelConnection).where(
                ChannelConnection.channel == ChannelType.WHATSAPP_VOICE.value,
                ChannelConnection.config["session_name"].astext == session_name,
            )
        )
    ).scalar_one_or_none()
    if conn is None:
        return {"ok": False, "reason": "unknown_session"}

    normalized = normalize_eg_phone(raw_from) or f"+{raw_from.lstrip('+')}"
    lead_id = (
        await session.execute(
            select(Contact.lead_id)
            .join(Lead, Lead.id == Contact.lead_id)
            .where(Contact.tenant_id == conn.tenant_id, Contact.value.in_([normalized, raw_from]))
            .order_by(Lead.last_outbound_at.desc().nullslast(), Contact.created_at.desc())
            .limit(1)
        )
    ).scalar_one_or_none()

    token = create_voice_call_token(tenant_id=conn.tenant_id, lead_id=lead_id, expires_hours=1)
    return {"ok": True, "token": token, "lead_id": str(lead_id) if lead_id else None}
