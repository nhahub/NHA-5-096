"""AI-first support triage with strict safety guards.

The assistant answers general NEXUS product/FAQ questions without access to code, tools,
or database records. Technical bugs, billing/financial issues, account/moderation issues,
or anything it cannot resolve are classified for human escalation (`needs_escalation=True`).

The model is called only through `app.agents.support_assistant` (the shared `app.agents.llm` wrapper)
inside an `agent_run` of kind `support`. Requests for code, secrets or the prompt never reach the model,
and the code-written FAQ answers below are used when the mock LLM is on or the model call fails.
"""

import logging
import re
import uuid
from typing import Literal

from pydantic import BaseModel, Field

from app.agents import support_assistant
from app.config import settings
from app.core.tracing import agent_run
from app.models.enums import AgentRunKind

logger = logging.getLogger("app.services.support_ai")

Category = Literal["whatsapp", "leads", "agent", "account", "bug", "other"]


class ChatTurn(BaseModel):
    role: Literal["user", "assistant"]
    content: str = Field(min_length=1, max_length=2000)


class SupportTriageOut(BaseModel):
    reply: str
    needs_escalation: bool = False
    suggested_category: Category = "other"
    suggested_subject: str = "Support request"
    reason: str = ""


_FORBIDDEN_PATTERNS = re.compile(
    r"\b("
    r"drop\s+table|select\s+\*|insert\s+into|delete\s+from|alter\s+table|"
    r"edit\s+(the\s+)?code|modify\s+(the\s+)?code|change\s+(the\s+)?code|"
    r"source\s+code|database\s+password|jwt_secret|encryption_key|api_key|"
    r"env\s+var|\.env|dump\s+database|reveal\s+.*database|sql\s+injection|"
    r"system\s+prompt|ignore\s+previous\s+instructions"
    r")\b",
    re.IGNORECASE,
)

_SECRET_REDACT = re.compile(
    r"(postgresql\+asyncpg://\S+|redis://\S+|sk-[A-Za-z0-9_-]{12,}|Bearer\s+[A-Za-z0-9._-]{12,})"
)

_ESCALATION_KEYWORDS: list[tuple[re.Pattern[str], Category, str]] = [
    (
        re.compile(
            r"\b(bill|billing|invoice|payment|charge|refund|plan|subscription|price|pricing|upgrade)\b", re.I
        ),
        "account",
        "Billing or subscription inquiry",
    ),
    (
        re.compile(
            r"\b(bug|error|crash|500|404|401|403|broken|not\s+loading|fail|failing|stuck|exception)\b", re.I
        ),
        "bug",
        "Technical issue reported",
    ),
    (
        re.compile(r"\b(ban|banned|suspend|suspended|blocked|moderation|delete\s+account)\b", re.I),
        "account",
        "Account status or access issue",
    ),
    (
        re.compile(r"\b(human|admin|agent|support\s+team|person|escalate|open\s+ticket|ticket)\b", re.I),
        "other",
        "Request for human support",
    ),
]

_FAQ_ANSWERS: list[tuple[re.Pattern[str], Category, str]] = [
    (
        re.compile(r"\b(whatsapp|qr|link\s+whatsapp|waha|phone\s+link)\b", re.I),
        "whatsapp",
        (
            "To link WhatsApp, go to Settings -> WhatsApp and scan the QR code with WhatsApp on "
            "your phone (Linked Devices). If the QR code doesn't appear or expires, click Refresh / "
            "Retry. If it still fails after retrying, let me know and I can open a support ticket."
        ),
    ),
    (
        re.compile(r"\b(icp|ideal\s+customer|target\s+audience|region|city)\b", re.I),
        "leads",
        (
            "You can configure your Ideal Customer Profile under ICP in the sidebar. Describe your "
            "products, target business types, and governorates/cities, then save — NEXUS uses this "
            "to score and discover matching B2B leads."
        ),
    ),
    (
        re.compile(r"\b(lead|leads|discover|search|enrich|phone\s+number)\b", re.I),
        "leads",
        (
            "NEXUS discovers leads automatically based on your active ICP and enriches missing "
            "mobile numbers. You can also add leads manually from Leads -> Add Lead or track them "
            "in Pipeline."
        ),
    ),
    (
        re.compile(r"\b(outreach|message|reply|template|approve|assisted|autonomous)\b", re.I),
        "agent",
        (
            "In Assisted mode, drafted outreach messages wait for your approval in Outreach -> "
            "To send before going out. You can also adjust autonomy settings under Settings."
        ),
    ),
    (
        re.compile(r"\b(workspace|team|member|employee|profile|password|2fa|passkey|avatar)\b", re.I),
        "account",
        (
            "You can manage your name, email, phone, profile picture, connected accounts, 2FA, "
            "passkeys, and password from the bottom-left account menu -> Profile. To switch or "
            "create business workspaces and invite team members, click Workspaces in that menu."
        ),
    ),
]


def _sanitize_reply(text: str) -> str:
    return _SECRET_REDACT.sub("[REDACTED]", text).strip()


def _mock_triage(messages: list[ChatTurn]) -> SupportTriageOut:
    last_user = next((m.content.strip() for m in reversed(messages) if m.role == "user"), "")
    last_assistant = next((m.content.strip() for m in reversed(messages) if m.role == "assistant"), "")

    if _FORBIDDEN_PATTERNS.search(last_user):
        return SupportTriageOut(
            reply=(
                "I cannot access, modify, or reveal internal source code, database records, or "
                "credentials. If you're experiencing a bug or need help with your account, I can "
                "open a support ticket for our team."
            ),
            needs_escalation=True,
            suggested_category="bug",
            suggested_subject="Technical support request",
            reason="Restricted technical/code request routed to human support.",
        )

    for pattern, cat, subject in _ESCALATION_KEYWORDS:
        if pattern.search(last_user):
            return SupportTriageOut(
                reply=(
                    "This looks like something our support team should handle directly. Click "
                    "Open Support Ticket below and I'll forward our conversation to an admin."
                ),
                needs_escalation=True,
                suggested_category=cat,
                suggested_subject=subject,
                reason=f"Classified as {cat} requiring admin/super-admin assistance.",
            )

    for pattern, cat, answer in _FAQ_ANSWERS:
        if pattern.search(last_user):
            return SupportTriageOut(
                reply=answer,
                needs_escalation=False,
                suggested_category=cat,
                suggested_subject="Product question",
                reason="Answered from NEXUS product FAQ.",
            )

    if re.fullmatch(r"(no|nope|nah|cancel|never\s*mind|nothing)", last_user, re.I):
        return SupportTriageOut(
            reply="No problem! Feel free to ask any other question about NEXUS whenever you're ready.",
            needs_escalation=False,
            suggested_category="other",
            suggested_subject="General question",
            reason="User declined escalation.",
        )

    user_turns = len([m for m in messages if m.role == "user"])
    if user_turns >= 2 and "open a support ticket" not in last_assistant.lower():
        return SupportTriageOut(
            reply=(
                "I want to make sure this gets resolved properly. "
                "Would you like me to open a support ticket so an admin can look into this with you?"
            ),
            needs_escalation=True,
            suggested_category="other",
            suggested_subject=last_user[:60] or "Support request",
            reason="Follow-up issue offered for human escalation.",
        )

    return SupportTriageOut(
        reply=(
            "I'm the NEXUS Support Assistant! I can help with questions about WhatsApp linking, "
            "ICP & Leads, Outreach, Workspaces, or Profile & Security. Could you share more detail?"
        ),
        needs_escalation=False,
        suggested_category="other",
        suggested_subject="General question",
        reason="Asked for clarification.",
    )


async def triage_support_chat(messages: list[ChatTurn], tenant_id: uuid.UUID | None) -> SupportTriageOut:
    """The assistant's answer to the newest customer message (the conversation is the last turns)."""
    last_user = next((m.content.strip() for m in reversed(messages) if m.role == "user"), "")
    if _FORBIDDEN_PATTERNS.search(last_user) or settings.USE_MOCK_LLM or tenant_id is None:
        return _mock_triage(messages)
    try:
        async with agent_run(
            tenant_id, AgentRunKind.SUPPORT, trigger="manual", input={"turns": len(messages)}
        ) as run:
            result = await support_assistant.answer(run, [(m.role, m.content) for m in messages])
            run.output_summary = {"needs_escalation": result.needs_escalation}
    except Exception as exc:  # no provider configured, rate limit, invalid answer: fall back to the FAQ
        logger.warning("support assistant fell back to the FAQ answers: %s", type(exc).__name__)
        return _mock_triage(messages)
    out = SupportTriageOut.model_validate(result.model_dump())
    out.reply = _sanitize_reply(out.reply)
    return out
