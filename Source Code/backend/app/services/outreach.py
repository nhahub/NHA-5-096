"""Outreach engine (P3-3): who gets messaged, when, and with what.

tick_tenant() runs every 5 minutes for every tenant (job_outreach_tick), and right away for one tenant when
leads become ready (request_drafts → job_outreach_tenant: after enrichment, after find-phones finds a number,
after a lead is added by hand). Every lead with a mobile gets its message written as soon as it is ready:
1. There is no daily quota and no time window for writing messages. Sending is still limited: messaging only
   sends inside quiet hours on working days, never to an opted-out lead, and through demo routing.
2. When the agent is switched off (agent_enabled false) every message waits for the owner's approval, whatever
   the autonomy mode; when it is on, the autonomy mode decides (approve_all, the default, waits for approval).
3. Due leads: next_action_at <= now (or newly enriched leads with no date yet), not paused, status enriched /
   contacted / later, never opted_out; oldest first, at most TICK_BATCH per pass (the next pass takes the
   rest), locked with SKIP LOCKED so two passes never take the same lead. A lead that already has an open
   message (waiting for approval, queued or waiting for the owner to send) is skipped, so a lead never gets
   two messages.
4. Per lead, the step comes from settings.sequence_steps and lead.sequence_step:
   - enriched → first touch, ENRICHED→QUEUED;
   - contacted with no reply since our last message → the next follow-up, if any; none left → sequence done;
   - later (when due) → a follow-up; LATER→CONTACTED once it is sent.
5. The message: first_touch_mode="assisted" → a personal text the owner sends (kind=ASSISTED);
   "api_template" → an approved template with personalized params (kind=TEMPLATE), approval per autonomy mode.
   No approved template for the step → the owner is notified once (channel_error) and the lead is skipped.
One OUTREACH_TICK agent_run per tenant per tick, only when there is work.
"""

import logging
import time
import uuid
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from typing import Any
from zoneinfo import ZoneInfo

from sqlalchemy import and_, func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.adapters.llm.base import LLMProviderError
from app.agents import message_personalizer as personalizer
from app.agents.llm import LLMInvalidOutput, LLMOutputTruncated, LLMRefused
from app.config import settings as app_settings
from app.core import lead_state
from app.core.tracing import RunContext, agent_run
from app.models.enums import (
    AgentRunKind,
    ChannelType,
    FirstTouchMode,
    LeadStatus,
    MessageAuthor,
    MessageDirection,
    MessageKind,
    MessageStatus,
    OutreachPurpose,
    StepType,
)
from app.models.leads import Lead
from app.models.messaging import Message, MessageTemplate
from app.models.notifications import Notification
from app.models.tenants import BusinessSettings, Tenant
from app.schemas.agent_io import ICP, CompanyProfile
from app.services import icp_service, messaging
from app.services.autonomy import needs_approval
from app.services.notifications import notify_owner

logger = logging.getLogger("app.services.outreach")

DUE_STATUSES = (LeadStatus.ENRICHED.value, LeadStatus.CONTACTED.value, LeadStatus.LATER.value)
OPEN_STATUSES = (
    MessageStatus.PENDING_APPROVAL.value,
    MessageStatus.APPROVED.value,
    MessageStatus.QUEUED.value,
    MessageStatus.AWAITING_MANUAL_SEND.value,
)
CAPPED_PURPOSES = (OutreachPurpose.FIRST_TOUCH.value, OutreachPurpose.FOLLOWUP.value)
LLM_ERRORS = (LLMRefused, LLMOutputTruncated, LLMInvalidOutput, LLMProviderError)
TICK_BATCH = 25  # leads per pass (one AI call each); not a quota: the next pass writes the rest


def local_tz() -> ZoneInfo:
    return ZoneInfo(app_settings.TIMEZONE)


@dataclass
class TickResult:
    tenant_id: uuid.UUID
    created: int = 0
    skipped: dict[str, int] = field(default_factory=dict)
    # why nothing ran (suspended, no_due_leads, no_icp), or "more_due" when more leads are waiting than one
    # pass takes (a full batch, or a time budget stopped it early): the next pass writes the rest
    reason: str | None = None
    run_id: uuid.UUID | None = None

    def skip(self, why: str) -> None:
        self.skipped[why] = self.skipped.get(why, 0) + 1


# ---------------------------------------------------------------------------------------------- rules


def in_sending_window(settings: BusinessSettings, now: datetime) -> bool:
    local = now.astimezone(local_tz())
    if local.weekday() not in (settings.working_days or []):
        return False
    return settings.quiet_hours_start <= local.time().replace(tzinfo=None) < settings.quiet_hours_end


def start_of_local_day(now: datetime) -> datetime:
    local = now.astimezone(local_tz())
    return local.replace(hour=0, minute=0, second=0, microsecond=0).astimezone(UTC)


async def sent_today(session: AsyncSession, tenant_id: uuid.UUID, now: datetime) -> int:
    """First touches + follow-ups actually sent today (for "7 of 15 sent today")."""
    total = await session.scalar(
        select(func.count())
        .select_from(Message)
        .where(
            Message.tenant_id == tenant_id,
            Message.direction == MessageDirection.OUTBOUND.value,
            Message.purpose.in_(CAPPED_PURPOSES),
            Message.sent_at.is_not(None),
            Message.sent_at >= start_of_local_day(now),
        )
    )
    return int(total or 0)


async def due_leads(session: AsyncSession, tenant_id: uuid.UUID, now: datetime, limit: int) -> list[Lead]:
    rows = await session.execute(
        select(Lead)
        .where(
            Lead.tenant_id == tenant_id,
            Lead.deleted_at.is_(None),
            Lead.agent_paused.is_(False),
            Lead.status.in_(DUE_STATUSES),
            or_(
                Lead.next_action_at <= now,
                and_(Lead.status == LeadStatus.ENRICHED.value, Lead.next_action_at.is_(None)),
            ),
        )
        .order_by(Lead.next_action_at.asc().nulls_first(), Lead.created_at)
        .limit(limit)
        .with_for_update(skip_locked=True)
    )
    return list(rows.scalars())


async def _has_open_message(session: AsyncSession, lead: Lead) -> bool:
    found = await session.scalar(
        select(Message.id)
        .where(
            Message.tenant_id == lead.tenant_id,
            Message.lead_id == lead.id,
            Message.direction == MessageDirection.OUTBOUND.value,
            Message.status.in_(OPEN_STATUSES),
        )
        .limit(1)
    )
    return found is not None


def _steps(settings: BusinessSettings) -> list[dict[str, Any]]:
    return sorted(settings.sequence_steps or [], key=lambda s: int(s.get("day_offset", 0)))


async def _approved_template(
    session: AsyncSession, tenant_id: uuid.UUID, purpose: str
) -> MessageTemplate | None:
    return (
        await session.execute(
            select(MessageTemplate)
            .where(
                MessageTemplate.tenant_id == tenant_id,
                MessageTemplate.channel == ChannelType.WHATSAPP.value,
                MessageTemplate.purpose == purpose,
                MessageTemplate.status == "approved",
            )
            .order_by(MessageTemplate.created_at)
            .limit(1)
        )
    ).scalar_one_or_none()


async def _notify_once(session: AsyncSession, tenant_id: uuid.UUID, title: str, body: str) -> None:
    exists = await session.scalar(
        select(Notification.id)
        .where(
            Notification.tenant_id == tenant_id,
            Notification.kind == "channel_error",
            Notification.title == title,
            Notification.read_at.is_(None),
        )
        .limit(1)
    )
    if exists is None:
        await notify_owner(session, tenant_id=tenant_id, kind="channel_error", title=title, body=body)


# ---------------------------------------------------------------------------------------------- the tick


@dataclass
class _Context:
    session: AsyncSession
    settings: BusinessSettings
    profile: CompanyProfile
    icp: ICP
    steps: list[dict[str, Any]]
    connection: Any
    now: datetime
    run: RunContext
    result: TickResult

    @property
    def force_approval(self) -> bool:
        """With the agent switched off, messages are still written, but each one waits for the owner."""
        return not self.settings.agent_enabled


async def tick_tenant(
    session: AsyncSession, settings: BusinessSettings, *, now: datetime, time_budget: float | None = None
) -> TickResult:
    """One outreach pass for one tenant. Commits its work; row locks end with the caller's session.

    `time_budget` (seconds): stop starting new leads once it is used up and set reason "more_due". The manual
    "Generate Outreach Now" request uses it: each lead is an AI call, and a browser request through the web
    proxy is cut after ~30 s (the user saw a 500). The scheduled tick has no budget and writes the rest.
    """
    result = TickResult(settings.tenant_id)
    suspended = await session.scalar(select(Tenant.suspended_at).where(Tenant.id == settings.tenant_id))
    if suspended is not None:  # a suspended workspace gets nothing (moderation)
        result.reason = "suspended"
        return result
    leads = await due_leads(session, settings.tenant_id, now, TICK_BATCH)
    if not leads:
        result.reason = "no_due_leads"
        return result
    active = await icp_service.get_active_icp(session, settings.tenant_id)
    if active is None:
        result.reason = "no_icp"
        return result

    async with agent_run(
        settings.tenant_id,
        AgentRunKind.OUTREACH_TICK,
        trigger="schedule",
        input={
            "due_leads": len(leads),
            "mode": settings.first_touch_mode,
            "approval_forced": not settings.agent_enabled,
        },
    ) as run:
        result.run_id = run.run_id
        ctx = _Context(
            session=session,
            settings=settings,
            profile=CompanyProfile.model_validate(active.company_profile),
            icp=ICP.model_validate(active.icp),
            steps=_steps(settings),
            connection=await messaging.get_whatsapp_connection(session, settings.tenant_id),
            now=now,
            run=run,
            result=result,
        )
        started = time.monotonic()
        for lead in leads:
            if time_budget is not None and time.monotonic() - started >= time_budget:
                result.reason = "more_due"
                break
            try:
                await _process_lead(ctx, lead)
            except LLM_ERRORS as exc:
                result.skip("ai_error")
                await run.step(
                    StepType.ERROR, "outreach.ai_error", output={"error": str(exc)}, lead_id=lead.id
                )
        if result.reason is None and len(leads) == TICK_BATCH:
            result.reason = "more_due"
        run.output_summary = {"created": result.created, "skipped": result.skipped}
        await session.commit()
    return result


async def _process_lead(ctx: _Context, lead: Lead) -> None:
    session, result = ctx.session, ctx.result
    if await _has_open_message(session, lead):
        result.skip("has_open_message")
        return
    status = LeadStatus(lead.status)
    if (
        status == LeadStatus.CONTACTED
        and lead.last_inbound_at
        and (lead.last_outbound_at is None or lead.last_inbound_at > lead.last_outbound_at)
    ):
        lead.next_action_at = None  # they replied; the reply agent takes over
        result.skip("replied")
        return

    index = lead.sequence_step
    if status == LeadStatus.LATER:
        step = next((s for s in ctx.steps if s.get("purpose") == OutreachPurpose.FOLLOWUP.value), None)
        if step is None:
            lead.next_action_at = None
            result.skip("no_followup_step")
            return
    else:
        if index >= len(ctx.steps):
            lead.next_action_at = None
            result.skip("sequence_finished")
            return
        step = ctx.steps[index]
    purpose = OutreachPurpose(step.get("purpose", OutreachPurpose.FOLLOWUP.value))
    if status == LeadStatus.ENRICHED and purpose != OutreachPurpose.FIRST_TOUCH:
        result.skip("bad_sequence")
        return
    if (
        status == LeadStatus.CONTACTED
        and purpose == OutreachPurpose.FIRST_TOUCH
        and lead.last_outbound_at is not None
    ):
        followup_step = next(
            (s for s in ctx.steps if s.get("purpose") == OutreachPurpose.FOLLOWUP.value), None
        )
        if followup_step is None:
            result.skip("bad_sequence")
            return
        step = followup_step
        purpose = OutreachPurpose.FOLLOWUP

    message, rationale = await _create_message(ctx, lead, step, purpose)
    if message is None:
        return
    if message.status == MessageStatus.BLOCKED.value:
        result.skip("blocked")
        return
    await ctx.run.step(
        StepType.DECISION,
        "outreach.message",
        output={
            "message_id": str(message.id),
            "purpose": purpose.value,
            "kind": message.kind,
            "status": message.status,
            "rationale": rationale,
            "preview": message.body,
        },
        lead_id=lead.id,
    )
    if status == LeadStatus.ENRICHED:
        await lead_state.transition(
            session, lead, LeadStatus.QUEUED, reason="first touch prepared", actor="agent"
        )
    if status == LeadStatus.LATER:
        lead.next_action_at = None  # LATER→CONTACTED happens when the follow-up is sent
    else:
        lead.sequence_step = index + 1
        following = ctx.steps[index + 1] if index + 1 < len(ctx.steps) else None
        gap = int(following.get("day_offset", 0)) - int(step.get("day_offset", 0)) if following else None
        lead.next_action_at = ctx.now + timedelta(days=max(gap, 1)) if gap is not None else None
    result.created += 1


async def _previous_outbound_body(session: AsyncSession, lead: Lead) -> str | None:
    """The text of the last message we sent this lead, so a follow-up can refer back to it."""
    body = await session.scalar(
        select(Message.body)
        .where(
            Message.tenant_id == lead.tenant_id,
            Message.lead_id == lead.id,
            Message.direction == MessageDirection.OUTBOUND.value,
            Message.body != "",
        )
        .order_by(Message.created_at.desc())
        .limit(1)
    )
    return body or None


async def _create_message(
    ctx: _Context, lead: Lead, step: dict[str, Any], purpose: OutreachPurpose
) -> tuple[Message | None, str]:
    session, settings = ctx.session, ctx.settings
    previous = await _previous_outbound_body(session, lead) if purpose == OutreachPurpose.FOLLOWUP else None
    is_qr_linked = bool(
        ctx.connection is not None
        and ctx.connection.status == "connected"
        and (ctx.connection.config or {}).get("auth_mode") == "qr_linked"
    )
    if is_qr_linked:
        draft = await personalizer.write_assisted(
            ctx.run,
            profile=ctx.profile,
            icp=ctx.icp,
            lead=lead,
            step_purpose=purpose,
            website=settings.website,
            previous_message=previous,
        )
        message = await messaging.create_outbound(
            session,
            tenant_id=lead.tenant_id,
            lead_id=lead.id,
            purpose=purpose,
            kind=MessageKind.TEXT,
            body=draft.text,
            needs_approval=ctx.force_approval or needs_approval(settings, purpose),
            agent_run_id=ctx.run.run_id,
        )
        return message, draft.rationale

    if settings.first_touch_mode == FirstTouchMode.ASSISTED.value:
        assisted = await personalizer.write_assisted(
            ctx.run,
            profile=ctx.profile,
            icp=ctx.icp,
            lead=lead,
            step_purpose=purpose,
            website=settings.website,
            previous_message=previous,
        )
        message = await messaging.create_outbound(
            session,
            tenant_id=lead.tenant_id,
            lead_id=lead.id,
            purpose=purpose,
            kind=MessageKind.ASSISTED,
            body=assisted.text,
            needs_approval=False,
            agent_run_id=ctx.run.run_id,
        )
        return message, assisted.rationale

    template_purpose = str(
        step.get("template") or ("intro" if purpose == OutreachPurpose.FIRST_TOUCH else "followup")
    )
    template = await _approved_template(session, lead.tenant_id, template_purpose)
    if template is None:
        await _notify_once(
            session,
            lead.tenant_id,
            title=f"No approved WhatsApp template for '{template_purpose}'",
            body="The agent cannot message leads until a template with this purpose is approved by Meta and "
            "tagged in Settings → Channels.",
        )
        ctx.result.skip("missing_template")
        return None, ""
    opening = await personalizer.personalize(
        ctx.run,
        profile=ctx.profile,
        icp=ctx.icp,
        lead=lead,
        template=template,
        step_purpose=purpose,
        previous_message=previous,
    )
    message = await messaging.create_outbound(
        session,
        tenant_id=lead.tenant_id,
        lead_id=lead.id,
        purpose=purpose,
        kind=MessageKind.TEMPLATE,
        body=opening.preview_text,
        template_name=template.name,
        template_params=opening.template_params,
        needs_approval=ctx.force_approval or needs_approval(settings, purpose),
        agent_run_id=ctx.run.run_id,
    )
    return message, opening.rationale


async def request_drafts(tenant_id: uuid.UUID) -> None:
    """Ask the worker to write the messages of this tenant's ready leads now (job_outreach_tenant), instead of
    waiting for the next 5-minute pass. Never raises: the scheduled pass catches anything missed."""
    from app.workers.queue import enqueue  # local: the worker package imports this module

    try:
        await enqueue("job_outreach_tenant", tenant_id=str(tenant_id))
    except Exception:
        logger.exception("could not enqueue job_outreach_tenant for tenant %s", tenant_id)


async def ready_manual_lead(
    session: AsyncSession, tenant_id: uuid.UUID, lead_id: uuid.UUID, user_id: uuid.UUID | None = None
) -> bool:
    """A lead the owner added by hand joins the same pipeline as a found one, without scoring (the owner chose
    it): NEW → QUALIFIED → ENRICHED when it has a mobile, so the next pass writes its first message. Returns
    whether the lead is ready. Flushed, not committed."""
    lead = (
        await session.execute(
            select(Lead)
            .where(Lead.id == lead_id, Lead.tenant_id == tenant_id, Lead.deleted_at.is_(None))
            .with_for_update()
        )
    ).scalar_one_or_none()
    if lead is None or lead.status != LeadStatus.NEW.value or lead.source != "manual":
        return False
    if await messaging.primary_mobile(session, tenant_id, lead.id) is None:
        return False
    for to in (LeadStatus.QUALIFIED, LeadStatus.ENRICHED):
        await lead_state.transition(
            session, lead, to, reason="added by hand", actor="user", actor_user_id=user_id
        )
    lead.next_action_at = None  # an enriched lead with no date is due at once
    await session.flush()
    return True


async def request_lead_added(tenant_id: uuid.UUID, lead_id: uuid.UUID, user_id: uuid.UUID) -> None:
    """After POST /leads: make the new lead ready and write its first message (job_outreach_lead_added)."""
    from app.workers.queue import enqueue  # local: the worker package imports this module

    try:
        await enqueue(
            "job_outreach_lead_added", tenant_id=str(tenant_id), lead_id=str(lead_id), user_id=str(user_id)
        )
    except Exception:
        logger.exception("could not enqueue job_outreach_lead_added for lead %s", lead_id)


# ---------------------------------------------------------------------------------------------- hooks


# Statuses before any conversation: a message the owner sends by hand moves these to CONTACTED.
OWNER_SEND_MOVES_FROM = (
    LeadStatus.NEW.value,
    LeadStatus.QUALIFIED.value,
    LeadStatus.NO_CONTACT.value,
    LeadStatus.ENRICHED.value,
    LeadStatus.QUEUED.value,
    LeadStatus.LATER.value,
)


async def on_message_sent(session: AsyncSession, message: Message) -> None:
    """Called by messaging when an outbound message becomes sent, so the pipeline follows the conversation.

    - first touch / follow-up: QUEUED or LATER → CONTACTED (the automatic sequence);
    - a message the owner sent by hand (author human, e.g. from the lead page): any status before a
      conversation (new, qualified, no_contact, enriched, queued, later) → CONTACTED. It is the owner's own
      action, so it is recorded as actor "user" (force, like a manual status change); later statuses stay.
    """
    if message.direction != MessageDirection.OUTBOUND.value:
        return
    lead = await session.get(Lead, message.lead_id)
    if lead is None:
        return
    if message.purpose in CAPPED_PURPOSES and lead.status in (
        LeadStatus.QUEUED.value,
        LeadStatus.LATER.value,
    ):
        await lead_state.transition(
            session, lead, LeadStatus.CONTACTED, reason="message sent", actor="system"
        )
    elif message.author == MessageAuthor.HUMAN.value and lead.status in OWNER_SEND_MOVES_FROM:
        await lead_state.transition(
            session,
            lead,
            LeadStatus.CONTACTED,
            reason="message sent by the owner",
            actor="user",
            actor_user_id=message.approved_by_user_id,
            force=True,
        )


async def reject(
    session: AsyncSession, *, tenant_id: uuid.UUID, message_id: uuid.UUID, user_id: uuid.UUID
) -> Message:
    """The owner decided not to contact this lead now: reject the message and pause the agent for the lead."""
    message = await messaging.reject_message(
        session, tenant_id=tenant_id, message_id=message_id, user_id=user_id
    )
    lead = await session.get(Lead, message.lead_id)
    if lead is not None:
        if lead.status == LeadStatus.QUEUED.value:
            await lead_state.transition(
                session,
                lead,
                LeadStatus.ENRICHED,
                reason="first message rejected",
                actor="user",
                actor_user_id=user_id,
            )
        lead.sequence_step = max(0, lead.sequence_step - 1)  # the same step runs again if the owner resumes
        lead.agent_paused = True
        await session.flush()
    return message


async def trigger_lead_outreach(
    session: AsyncSession,
    settings: BusinessSettings,
    lead_id: uuid.UUID,
    *,
    now: datetime,
) -> TickResult:
    """Manually trigger outreach drafting/sending for a single lead right now."""
    from app.core.errors import AppError

    result = TickResult(settings.tenant_id)
    lead = (
        await session.execute(select(Lead).where(Lead.id == lead_id, Lead.tenant_id == settings.tenant_id))
    ).scalar_one_or_none()
    if lead is None:
        raise AppError("not_found", "Lead not found.", 404)
    if lead.status == LeadStatus.OPTED_OUT.value:
        raise AppError("opted_out", "This lead has opted out of outreach.", 400)
    if lead.agent_paused:
        raise AppError("agent_paused", "Resume the agent for this lead before starting outreach.", 400)
    if lead.status not in DUE_STATUSES:
        raise AppError(
            "lead_not_ready",
            f"Lead status is '{lead.status}'. Add a phone number (status 'enriched') before starting "
            f"outreach.",
            400,
        )
    active = await icp_service.get_active_icp(session, settings.tenant_id)
    if active is None:
        raise AppError("no_active_icp", "Generate an ICP before running outreach.", 400)

    async with agent_run(
        settings.tenant_id,
        AgentRunKind.OUTREACH_TICK,
        trigger="manual",
        input={"lead_id": str(lead_id), "mode": settings.first_touch_mode},
    ) as run:
        result.run_id = run.run_id
        ctx = _Context(
            session=session,
            settings=settings,
            profile=CompanyProfile.model_validate(active.company_profile),
            icp=ICP.model_validate(active.icp),
            steps=_steps(settings),
            connection=await messaging.get_whatsapp_connection(session, settings.tenant_id),
            now=now,
            run=run,
            result=result,
        )
        try:
            await _process_lead(ctx, lead)
        except LLM_ERRORS as exc:
            result.skip("ai_error")
            await run.step(StepType.ERROR, "outreach.ai_error", output={"error": str(exc)}, lead_id=lead.id)
        run.output_summary = {"created": result.created, "skipped": result.skipped}
        await session.commit()
    return result


# ----------------------------------------------------------------------------------- AI draft for one lead


@dataclass
class DraftResult:
    text: str
    rationale: str
    purpose: str
    run_id: uuid.UUID | None


async def draft_lead_message(
    session: AsyncSession,
    settings: BusinessSettings,
    lead_id: uuid.UUID,
) -> DraftResult:
    """The AI writes the next message for one lead (the "Write with AI" button). Nothing is saved or sent:
    no message row, no status change, no daily-cap use. The owner edits it and sends it like any manual
    message. Works for any lead status, so a hand-added lead can be shown too; opted-out leads are refused.
    """
    from app.core.errors import AppError

    lead = (
        await session.execute(select(Lead).where(Lead.id == lead_id, Lead.tenant_id == settings.tenant_id))
    ).scalar_one_or_none()
    if lead is None:
        raise AppError("not_found", "Lead not found.", 404)
    if lead.status == LeadStatus.OPTED_OUT.value:
        raise AppError("opted_out", "This lead has opted out of outreach.", 400)
    active = await icp_service.get_active_icp(session, settings.tenant_id)
    if active is None:
        raise AppError("no_active_icp", "Generate an ICP before the AI can write messages.", 400)

    previous = await _previous_outbound_body(session, lead)
    purpose = OutreachPurpose.FOLLOWUP if previous else OutreachPurpose.FIRST_TOUCH
    async with agent_run(
        settings.tenant_id,
        AgentRunKind.OUTREACH_TICK,
        trigger="manual",
        input={"lead_id": str(lead_id), "mode": "draft", "purpose": purpose.value},
    ) as run:
        try:
            draft = await personalizer.write_assisted(
                run,
                profile=CompanyProfile.model_validate(active.company_profile),
                icp=ICP.model_validate(active.icp),
                lead=lead,
                step_purpose=purpose,
                website=settings.website,
                previous_message=previous,
            )
        except LLM_ERRORS as exc:
            await run.step(
                StepType.ERROR, "outreach.draft_ai_error", output={"error": str(exc)}, lead_id=lead.id
            )
            run.output_summary = {"drafted": False}
            raise AppError("ai_error", "The AI could not write a message right now. Try again.", 502) from exc
        run.output_summary = {"drafted": True, "purpose": purpose.value}
        return DraftResult(
            text=draft.text, rationale=draft.rationale, purpose=purpose.value, run_id=run.run_id
        )
