"""Inbound conversational reply agent (P3-4).

The stable part (prompt + company settings) goes first. The conversation follows; every customer message is
untrusted and wrapped in <lead_message> tags. The per-request part (detected intent and the matching knowledge
snippets, also untrusted) is attached to the last customer message.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

from pydantic import BaseModel, Field

from app.agents.llm import LLMProviderError, ModelTier, ToolSpec, llm_structured, llm_tool_loop
from app.agents.text_rules import foreign_script, strip_foreign_script
from app.agents.untrusted import wrap_untrusted
from app.core.tracing import RunContext
from app.models.tenants import BusinessSettings
from app.schemas.agent_io import ReplyClassification

PROMPT_VERSION = "reply_agent@4"
SYSTEM = (Path(__file__).parent / "prompts" / "reply_agent.md").read_text(encoding="utf-8")

__all__ = ["DraftedReply", "build_conversation", "draft_reply", "wrap_untrusted"]


class DraftedReply(BaseModel):
    reply_text: str = Field(min_length=2, max_length=1500)


def build_conversation(recent_messages: list[dict[str, str]], request_note: str) -> list[dict[str, str]]:
    """The last 8 messages as chat turns; customer messages wrapped, the request note on the last turn."""
    convo = [
        {"role": "assistant", "content": m["body"]}
        if m.get("direction") == "outbound"
        else {"role": "user", "content": wrap_untrusted("lead_message", m["body"])}
        for m in recent_messages[-8:]
        if m.get("body")
    ]
    if convo and convo[-1]["role"] == "user":
        convo[-1] = {"role": "user", "content": f"{convo[-1]['content']}\n\n{request_note}"}
    else:
        convo.append({"role": "user", "content": request_note})
    return convo


async def draft_reply(
    run: RunContext,
    *,
    settings: BusinessSettings,
    classification: ReplyClassification,
    recent_messages: list[dict[str, str]],
    knowledge_snippets: str,
    tools: list[ToolSpec] | None = None,
    lead_id: Any = None,
) -> str:
    """Draft a grounded WhatsApp reply using tool-loop (falling back to structured if tools unsupported).

    A reply with words from another script (e.g. Chinese inside Arabic) is written again once; if it still has
    them, those letters are removed. Skipped when the customer wrote in that other script themselves.
    """
    reply = await _draft_once(
        run,
        settings=settings,
        classification=classification,
        recent_messages=recent_messages,
        knowledge_snippets=knowledge_snippets,
        tools=tools,
        lead_id=lead_id,
    )
    customer_text = " ".join(m.get("body") or "" for m in recent_messages if m.get("direction") != "outbound")
    foreign = foreign_script(reply)
    if not foreign or foreign_script(customer_text):
        return reply
    retry = await _draft_once(
        run,
        settings=settings,
        classification=classification,
        recent_messages=recent_messages,
        knowledge_snippets=knowledge_snippets,
        tools=None,
        lead_id=lead_id,
        note=f'Your last draft had words in another language ("{foreign}"). Use the reply language only.',
    )
    return retry if not foreign_script(retry) else strip_foreign_script(retry)


async def _draft_once(
    run: RunContext,
    *,
    settings: BusinessSettings,
    classification: ReplyClassification,
    recent_messages: list[dict[str, str]],
    knowledge_snippets: str,
    tools: list[ToolSpec] | None,
    lead_id: Any,
    note: str | None = None,
) -> str:
    context_block = (
        f"company_name: {settings.company_name}\n"
        f"language: {settings.language}\n"
        f"tone: {settings.tone}\n"
        f"allowed_offers: {settings.allowed_offers}\n"
        f"max_discount_percent: {settings.max_discount_percent}\n"
        f"products: {settings.products or []}"
    )
    request_note = (
        f"detected_intent: {classification.intent.value}\n"
        + wrap_untrusted("knowledge_snippets", knowledge_snippets or "(none)")
        + "\n\nWrite the next WhatsApp reply to the customer."
        + (f"\n{note}" if note else "")
    )
    convo = build_conversation(recent_messages, request_note)

    if tools:
        try:
            loop_res = await llm_tool_loop(
                run,
                name="reply_agent.reply",
                tier=ModelTier.SMART,
                system=SYSTEM,
                cached_context=context_block,
                messages=convo,
                tools=tools,
                effort="low",
                max_iterations=3,
                lead_id=lead_id,
            )
            if loop_res.final_text.strip():
                return loop_res.final_text.strip()
        except LLMProviderError:
            pass

    user_prompt = "Conversation (oldest first):\n" + "\n".join(
        f"- {m['role']}: {m['content']}" for m in convo
    )
    res = await llm_structured(
        run,
        name="reply_agent.reply_structured",
        tier=ModelTier.SMART,
        effort="low",
        system=SYSTEM,
        cached_context=context_block,
        user=user_prompt,
        output_model=DraftedReply,
        max_tokens=700,
        lead_id=lead_id,
    )
    return res.reply_text.strip()
