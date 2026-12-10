"""Inbound WhatsApp reply worker job (P3-4): classify -> status -> reply agent.

When the LLM fails (rate limit, provider error, refusal, broken output) nothing half-done is kept: the
transaction is rolled back, so no status change and no reply is saved; the inbound message itself was
committed before this job runs. A retryable provider error on a worker attempt that is not the last raises
`InboundRetryLater`, and the arq job runs again later. Otherwise the owner gets a `run_failed` notification
and the result says why, so a lead is never left unanswered without anyone knowing.

A lead message that tries to manipulate the AI (`app.services.abuse.detect`: hidden orders, "say you are
human") gets no AI reply: the AI is paused for that lead only and the owner is told. Our customer is not
flagged for it; only text the customer typed themselves becomes an abuse flag.
"""

from __future__ import annotations

import logging
import uuid
from typing import Any

from arq import Retry
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.adapters.llm.base import LLMConfigError, LLMProviderError
from app.agents import reply_agent, reply_classifier, reply_tools
from app.agents.llm import LLMInvalidOutput, LLMOutputTruncated, LLMRefused
from app.core import lead_state
from app.core.tenancy import get_settings_for
from app.core.tracing import agent_run
from app.db import SessionLocal
from app.models.enums import (
    INTENT_TO_STATUS,
    AgentRunKind,
    ChannelType,
    LeadStatus,
    MessageAuthor,
    MessageDirection,
    MessageKind,
    MessageStatus,
    OutreachPurpose,
    ReplyIntent,
    StepType,
)
from app.models.leads import Lead
from app.models.messaging import Conversation, Message
from app.models.tenants import Tenant
from app.services import abuse, autonomy, messaging
from app.services import knowledge as knowledge_service
from app.services.notifications import notify_owner

logger = logging.getLogger("app.jobs.inbound")

_STOP_INTENTS = {
    ReplyIntent.OPTED_OUT,
    ReplyIntent.NOT_INTERESTED,
    ReplyIntent.WRONG_CONTACT,
}

# Every way the LLM step can fail that is not a bug in our own code.
LLM_FAILURES = (LLMProviderError, LLMRefused, LLMOutputTruncated, LLMInvalidOutput, LLMConfigError)
INBOUND_TRIES = 3  # worker attempts for a retryable provider error (rate limit, 5xx, connection)
RETRY_DELAY_SECONDS = 60
MANIPULATION_NOTICE = (
    "This lead's message looked like an attempt to manipulate your AI assistant (hidden instructions, or "
    "asking it to lie). The AI did not answer and is paused for this lead only. Read the conversation and "
    "reply yourself, or turn the AI back on from the lead page."
)


class InboundRetryLater(Exception):
    """The provider is busy right now; the worker should run this message again later."""

    def __init__(self, retry_after: float | None = None) -> None:
        super().__init__("LLM provider temporarily unavailable")
        self.retry_after = retry_after


def failure_reason(exc: Exception) -> str:
    """A short, owner-readable reason (no provider details or secrets)."""
    if isinstance(exc, LLMProviderError) and exc.status_code == 429:
        return "AI provider rate limit reached"
    if isinstance(exc, LLMProviderError):
        return "AI provider unavailable"
    if isinstance(exc, LLMRefused):
        return "AI refused to answer this message"
    if isinstance(exc, LLMConfigError):
        return "AI provider is not configured"
    return "AI returned an unusable answer"


async def process_inbound_message(message_id: uuid.UUID, *, final_attempt: bool = True) -> dict[str, Any]:
    """Run the full inbound reply pipeline for a stored inbound Message.

    `final_attempt=False` (worker attempts before the last) raises `InboundRetryLater` on a retryable
    provider error instead of notifying the owner.
    """
    async with SessionLocal() as session:
        inbound_msg = await session.get(Message, message_id)
        if inbound_msg is None or inbound_msg.direction != MessageDirection.INBOUND.value:
            return {"status": "not_found", "message_id": str(message_id)}

        lead = await session.get(Lead, inbound_msg.lead_id)
        conv = await session.get(Conversation, inbound_msg.conversation_id)
        if lead is None or conv is None:
            return {"status": "missing_lead", "message_id": str(message_id)}

        if lead.status == LeadStatus.OPTED_OUT.value or lead.agent_paused:
            logger.info(
                "Skipping AI reply for lead %s (status=%s, paused=%s)",
                lead.id,
                lead.status,
                lead.agent_paused,
            )
            return {"status": "skipped", "reason": "paused_or_opted_out"}
        if await session.scalar(select(Tenant.suspended_at).where(Tenant.id == lead.tenant_id)) is not None:
            return {"status": "skipped", "reason": "workspace_suspended"}  # moderation: the agent stops

        findings = abuse.detect({"message": inbound_msg.body}, business_fields=False)
        if findings:
            return await _pause_for_manipulation(session, inbound_msg, lead, findings)

        # Read before the pipeline: after a rollback the ORM objects are expired.
        tenant_id, lead_id, lead_name = inbound_msg.tenant_id, lead.id, lead.name
        try:
            result, enqueue_id = await _reply(session, inbound_msg, lead, conv)
        except LLM_FAILURES as exc:
            await session.rollback()
            if isinstance(exc, LLMProviderError) and exc.retryable and not final_attempt:
                raise InboundRetryLater(exc.retry_after) from exc
            reason = failure_reason(exc)
            logger.warning("AI reply failed for lead %s: %s (%s)", lead_id, reason, type(exc).__name__)
            await notify_owner(
                session,
                tenant_id=tenant_id,
                kind="run_failed",
                title=f"AI could not reply: {lead_name}",
                body=f"{reason}. The lead's message is saved but has no reply yet. "
                "Reply yourself from the lead page.",
                lead_id=lead_id,
            )
            await session.commit()
            return {"status": "failed", "reason": reason}

    if enqueue_id is not None:
        await messaging.enqueue_send(enqueue_id)
    return result


async def _pause_for_manipulation(
    session: AsyncSession, inbound_msg: Message, lead: Lead, findings: list[abuse.Finding]
) -> dict[str, Any]:
    """The lead tried to steer the AI (hidden orders, "say you are human"): no AI reply, pause this lead only.

    The lead is restricted, not our customer: no abuse flag is recorded against the workspace's user. The
    owner is told and decides (reply by hand, or resume the AI from the lead page). No LLM call is made.
    """
    categories = sorted({f.category for f in findings})
    async with agent_run(
        inbound_msg.tenant_id,
        AgentRunKind.REPLY,
        trigger="webhook",
        input={"message_id": str(inbound_msg.id), "lead_id": str(lead.id)},
    ) as run:
        lead.agent_paused = True
        await run.step(
            StepType.DECISION,
            "reply.manipulation_blocked",
            output={"categories": categories, "agent_paused": True},
            lead_id=lead.id,
        )
        await notify_owner(
            session,
            tenant_id=inbound_msg.tenant_id,
            kind="wants_management",
            title=f"AI paused for {lead.name}: possible manipulation",
            body=MANIPULATION_NOTICE + f" Message: {inbound_msg.body[:200]}",
            lead_id=lead.id,
        )
        run.output_summary = {"action": "paused_manipulation", "categories": categories}
    await session.commit()
    logger.info("AI paused for lead %s: manipulation attempt (%s)", lead.id, ",".join(categories))
    return {"status": "paused", "reason": "manipulation_attempt", "categories": categories}


async def _reply(
    session: AsyncSession, inbound_msg: Message, lead: Lead, conv: Conversation
) -> tuple[dict[str, Any], uuid.UUID | None]:
    """Classify, update the status, draft the reply and commit. Returns (result, message id to send)."""
    settings = await get_settings_for(session, inbound_msg.tenant_id)
    recent_rows = (
        (
            await session.execute(
                select(Message)
                .where(Message.conversation_id == conv.id)
                .order_by(Message.created_at.desc())
                .limit(10)
            )
        )
        .scalars()
        .all()
    )
    recent_messages = [{"direction": m.direction, "body": m.body} for m in reversed(recent_rows)]

    async with agent_run(
        inbound_msg.tenant_id,
        AgentRunKind.REPLY,
        trigger="webhook",
        input={"message_id": str(inbound_msg.id), "lead_id": str(lead.id)},
    ) as run:
        classification = await reply_classifier.classify_reply(
            run,
            inbound_text=inbound_msg.body,
            recent_messages=recent_messages[:-1],
            language=settings.language,
            lead_id=lead.id,
        )
        inbound_msg.reply_intent = classification.intent.value

        current_status = LeadStatus(lead.status)
        if (
            current_status == LeadStatus.LOST
            and classification.intent not in _STOP_INTENTS
            and classification.deal_outcome != "lost"
        ):
            await lead_state.transition(
                session,
                lead,
                LeadStatus.REPLIED,
                reason="reopened from lost on positive reply",
                actor="agent",
            )
            current_status = LeadStatus.REPLIED

        if classification.deal_outcome == "won":
            target_status = LeadStatus.WON
        elif classification.deal_outcome == "lost":
            target_status = LeadStatus.LOST
        else:
            target_status = INTENT_TO_STATUS.get(classification.intent, LeadStatus.REPLIED)

        if target_status != current_status and lead_state.is_allowed(current_status, target_status):
            await lead_state.transition(
                session,
                lead,
                target_status,
                reason=f"reply_intent:{classification.intent.value}"
                + (f" ({classification.deal_outcome})" if classification.deal_outcome else ""),
                actor="agent",
            )

        await run.step(
            StepType.DECISION,
            "reply.classified",
            output={
                "intent": classification.intent.value,
                "confidence": classification.confidence,
                "asks_for_human": classification.asks_for_human,
                "requested_discount": classification.requested_discount_percent,
                "deal_outcome": classification.deal_outcome,
                "lead_status": lead.status,
            },
            lead_id=lead.id,
        )

        if classification.intent in _STOP_INTENTS:
            lead.next_action_at = None
            run.output_summary = {"action": "stopped", "intent": classification.intent.value}
            await session.commit()
            return {"status": "stopped", "intent": classification.intent.value}, None

        exceeds_discount = (
            classification.requested_discount_percent is not None
            and classification.requested_discount_percent > settings.max_discount_percent
        )
        if (
            classification.asks_for_human
            or classification.intent == ReplyIntent.WANTS_MANAGEMENT
            or exceeds_discount
        ):
            lead.agent_paused = True
            reason = (
                f"Requested {classification.requested_discount_percent}% discount (max "
                f"{settings.max_discount_percent}%)"
                if exceeds_discount
                else "Lead requested human / management follow-up"
            )
            await notify_owner(
                session,
                tenant_id=inbound_msg.tenant_id,
                kind="wants_management",
                title=f"Escalation: {lead.name}",
                body=f"{reason}. Message: {inbound_msg.body[:200]}",
                lead_id=lead.id,
            )

        hits = await knowledge_service.search_knowledge(session, inbound_msg.tenant_id, inbound_msg.body, k=3)
        snippets = "\n".join(hits)
        tools = reply_tools.build_reply_tools(
            session, tenant_id=inbound_msg.tenant_id, lead=lead, settings=settings
        )

        reply_text = await reply_agent.draft_reply(
            run,
            settings=settings,
            classification=classification,
            recent_messages=recent_messages,
            knowledge_snippets=snippets,
            tools=tools,
            lead_id=lead.id,
        )

        needs_approval = autonomy.needs_approval(settings, OutreachPurpose.REPLY)
        msg_status = MessageStatus.PENDING_APPROVAL.value if needs_approval else MessageStatus.QUEUED.value
        outbound = Message(
            tenant_id=inbound_msg.tenant_id,
            conversation_id=conv.id,
            lead_id=lead.id,
            direction=MessageDirection.OUTBOUND.value,
            channel=ChannelType.WHATSAPP.value,
            author=MessageAuthor.AGENT.value,
            kind=MessageKind.TEXT.value,
            purpose=OutreachPurpose.REPLY.value,
            body=reply_text,
            status=msg_status,
        )
        session.add(outbound)
        await session.flush()
        outbound_id = outbound.id

        run.output_summary = {
            "intent": classification.intent.value,
            "outbound_message_id": str(outbound_id),
            "outbound_status": msg_status,
        }

    await session.commit()
    result = {"status": "replied", "outbound_id": str(outbound_id), "queued_for_send": not needs_approval}
    return result, (None if needs_approval else outbound_id)


async def job_handle_inbound(ctx: dict[str, Any], message_id: str) -> dict[str, Any]:
    """arq entrypoint for inbound WhatsApp reply handling (retries later while the provider is busy)."""
    attempt = int(ctx.get("job_try", 1))
    try:
        return await process_inbound_message(
            uuid.UUID(str(message_id)), final_attempt=attempt >= INBOUND_TRIES
        )
    except InboundRetryLater as exc:
        delay = max(RETRY_DELAY_SECONDS * attempt, int(exc.retry_after or 0))
        logger.info("LLM busy for inbound %s; retrying in %ss (attempt %s)", message_id, delay, attempt)
        raise Retry(defer=delay) from exc
