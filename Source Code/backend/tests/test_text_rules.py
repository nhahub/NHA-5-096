"""AI text for a lead may hold Arabic and Latin letters only: no Chinese (or other script) mid-sentence."""

from types import SimpleNamespace
from typing import Any

import pytest

from app.agents import message_personalizer as mp
from app.agents import reply_agent
from app.agents.text_rules import foreign_script, strip_foreign_script
from app.models.enums import ReplyIntent
from app.schemas.agent_io import ReplyClassification

SEEN_IN_PRODUCTION = "تحب أبعتلك قايمة الأسعار و图片的 المنتجات؟"


@pytest.mark.parametrize(
    ("text", "found"),
    [
        (SEEN_IN_PRODUCTION, "图片的"),
        ("أهلاً بحضرتك، إحنا Nawla 👋 عندنا ١٢ لون و 12 مقاس.", None),  # Latin names, digits, emoji are fine
        ("Hello, this is Nawla. Café-style packs?", None),
        ("أهلاً привет", "привет"),
        ("नमस्ते أهلاً", "नमस्ते"),
    ],
)
def test_foreign_script_finds_letters_outside_arabic_and_latin(text: str, found: str | None) -> None:
    assert foreign_script(text) == found


def test_strip_foreign_script_keeps_the_arabic() -> None:
    assert strip_foreign_script(SEEN_IN_PRODUCTION) == "تحب أبعتلك قايمة الأسعار و المنتجات؟"


def test_a_message_or_param_with_chinese_is_rejected() -> None:
    problems = mp.text_problems(SEEN_IN_PRODUCTION)
    assert any("图片的" in p for p in problems)
    assert any("another language" in p for p in mp.param_problems(["صور 图片", "محلكم"], 2))
    assert mp.param_problems(["صور المنتجات", "محلكم"], 2) == []


async def test_the_personalizer_retries_and_never_sends_chinese(monkeypatch: pytest.MonkeyPatch) -> None:
    users: list[str] = []
    answers = iter(
        [
            "أهلاً بحضرتك، إحنا مصنع نور. " + SEEN_IN_PRODUCTION,
            "أهلاً بحضرتك، إحنا مصنع نور. تحب أبعتلك صور المنتجات؟",
        ]
    )

    async def fake(run: Any, **kwargs: Any) -> Any:
        users.append(kwargs["user"])
        return mp.AssistedMessage(text=next(answers), rationale="fits")

    monkeypatch.setattr(mp, "llm_structured", fake)
    from tests.test_message_safety import write  # the shared fixtures for write_assisted

    result = await write(_lead(), link=None)
    assert len(users) == 2 and "图片的" in users[1] and "another language" in users[1]
    assert foreign_script(result.text) is None


def _lead() -> Any:
    from tests.test_message_safety import make_lead

    return make_lead()


def _settings() -> Any:
    return SimpleNamespace(
        company_name="مصنع نور",
        language="ar-EG",
        tone="friendly",
        allowed_offers="",
        max_discount_percent=0,
        products=[],
    )


class _Run:
    async def step(self, *args: Any, **kwargs: Any) -> None:
        return None


async def _reply(monkeypatch: pytest.MonkeyPatch, answers: list[str], customer: str) -> tuple[str, list[str]]:
    users: list[str] = []
    it = iter(answers)

    async def fake(run: Any, **kwargs: Any) -> reply_agent.DraftedReply:
        users.append(kwargs["user"])
        return reply_agent.DraftedReply(reply_text=next(it))

    monkeypatch.setattr(reply_agent, "llm_structured", fake)
    text = await reply_agent.draft_reply(
        _Run(),  # type: ignore[arg-type]
        settings=_settings(),
        classification=ReplyClassification(intent=ReplyIntent.QUESTION, confidence=0.9, summary="x"),
        recent_messages=[{"direction": "inbound", "body": customer}],
        knowledge_snippets="",
    )
    return text, users


async def test_a_reply_with_chinese_is_written_again(monkeypatch: pytest.MonkeyPatch) -> None:
    text, users = await _reply(monkeypatch, [SEEN_IN_PRODUCTION, "تحب أبعتلك صور المنتجات؟"], "عايز الأسعار")
    assert text == "تحب أبعتلك صور المنتجات؟"
    assert len(users) == 2 and "图片的" in users[1]


async def test_if_the_retry_still_has_chinese_those_letters_are_removed(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    text, users = await _reply(monkeypatch, [SEEN_IN_PRODUCTION, SEEN_IN_PRODUCTION], "عايز الأسعار")
    assert len(users) == 2 and foreign_script(text) is None and "المنتجات" in text


async def test_a_customer_writing_in_that_script_gets_no_retry(monkeypatch: pytest.MonkeyPatch) -> None:
    text, users = await _reply(monkeypatch, ["你好, 图片的"], "你好")
    assert len(users) == 1 and text == "你好, 图片的"
