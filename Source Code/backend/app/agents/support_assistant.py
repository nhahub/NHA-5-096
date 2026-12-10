"""AI Support Assistant agent: answers product questions on the Support page and suggests escalation.

Called by `services/support_ai.triage_support_chat` inside an `agent_run` (kind `support`). The
customer's messages are untrusted: each one is wrapped in <customer_message> tags. The stable part (the
prompt) goes first; the conversation is the per-request part.
"""

from pathlib import Path
from typing import Literal

from pydantic import BaseModel

from app.agents.llm import ModelTier, llm_structured
from app.agents.untrusted import wrap_untrusted
from app.core.tracing import RunContext

PROMPT_VERSION = "support_assistant@1"
SYSTEM = (Path(__file__).parent / "prompts" / "support_assistant.md").read_text(encoding="utf-8")
MAX_TURNS = 10

Category = Literal["whatsapp", "leads", "agent", "account", "bug", "other"]


class SupportAnswer(BaseModel):
    reply: str
    needs_escalation: bool = False
    suggested_category: Category = "other"
    suggested_subject: str = "Support request"
    reason: str = ""


def conversation_text(turns: list[tuple[str, str]]) -> str:
    """The last turns, oldest first; customer messages wrapped as untrusted data."""
    lines = []
    for role, content in turns[-MAX_TURNS:]:
        if role == "user":
            lines.append(wrap_untrusted("customer_message", content))
        else:
            lines.append(f"<assistant_reply>\n{content}\n</assistant_reply>")
    return "Conversation (oldest first):\n" + "\n".join(lines) + "\n\nAnswer the last customer message."


async def answer(run: RunContext, turns: list[tuple[str, str]]) -> SupportAnswer:
    """One structured answer from the FAST model; validated by the wrapper."""
    return await llm_structured(
        run,
        name="support_assistant.answer",
        tier=ModelTier.FAST,
        effort="low",
        system=SYSTEM,
        user=conversation_text(turns),
        output_model=SupportAnswer,
        max_tokens=800,
    )
