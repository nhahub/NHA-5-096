"""Message personalizer (P3-3): fills WhatsApp template params, or writes an assisted message, for one lead.

Two functions, one prompt (PROMPT_VERSION shared), SMART tier (these are the first words a customer reads from
us), effort low:
- personalize()    → PersonalizedOpening: the {{n}} params of an approved template (api_template mode)
- write_assisted() → AssistedMessage: a short text the owner sends personally (assisted mode, the default)

The stable part (prompt + company profile + ICP [+ template body]) goes first; the lead, wrapped as
untrusted <lead> data (plus, for a follow-up, the
<previous_message> we sent), goes last. Code checks every answer: params (count, ≤ 60 chars, one line, no
prices or links) and assisted text (fits the length budget, no prices). A bad answer is retried once with the
problems listed; if still bad, safe generic wording is used, so outreach never stalls on the model.
The company website line is always added by code. The whole message (text + website line) stays ≤ 500
characters (CONTRACTS → AssistedMessage), so the text budget is what the link leaves, told to the model up
front; the text is never cut mid-sentence and never loses its closing question.
"""

import json
import re
from pathlib import Path

from app.agents.llm import ModelTier, llm_structured
from app.agents.text_rules import foreign_script
from app.agents.untrusted import wrap_untrusted
from app.core.tracing import RunContext
from app.models.enums import OutreachPurpose
from app.models.leads import Lead
from app.models.messaging import MessageTemplate
from app.schemas.agent_io import ICP, AssistedMessage, CompanyProfile, PersonalizedOpening
from app.services.messaging import render_template

PROMPT_VERSION = "message_personalizer@6"
SYSTEM = (Path(__file__).parent / "prompts" / "message_personalizer.md").read_text(encoding="utf-8")

MAX_PARAM_CHARS = 60
MAX_ASSISTED_TEXT_CHARS = 400  # the model's part, at most; the website line comes on top
MAX_ASSISTED_TOTAL_CHARS = 500  # CONTRACTS → AssistedMessage.text
MIN_TEXT_BUDGET = 120
MAX_SAFE_NAME_CHARS = 40
INVITE_AR = "تقدر تشوف منتجاتنا وتفاصيل أكتر على موقعنا:"
INVITE_EN = "You can see our products and more details on our website:"
MAX_WEBSITE_CHARS = 120

PRICE_RE = re.compile(
    r"[\d٠-٩][\d٠-٩,.]*\s*"
    r"(%|٪|ج\.?\s?م|ج\b|جنيه|جنية|جنيهات|egp|l\.?e\b|\$|usd|pounds?\b|percent|في\s?الم[يئ][ةه]|off\b)"
    r"|خصم|تخفيض|تخفيضات|عرض\s+(خاص|مميز|حصري|لفترة)|عروض|بنص\s+(التمن|السعر)|نص\s+التمن"
    r"|discount|half\s+price|\bsale\b",
    re.IGNORECASE,
)
LONG_NUMBER_RE = re.compile(r"[\d٠-٩][\d٠-٩\s-]{6,}")  # phone-like runs
SENTENCE_RE = re.compile(r"[^.!؟?\n]+[.!؟?]*\s*")
LINK_RE = re.compile(r"(https?://|www\.|wa\.me/)\S+", re.IGNORECASE)
# Software words a shop owner reading WhatsApp won't understand (e.g. "تكامل API للمخزون").
JARGON_RE = re.compile(
    r"\b(apis?|integrations?|integrated|saas|dashboards?|platforms?|crm|erp|software)\b"
    r"|تكامل|سيستم|منصة|منصه|داشبورد|سوفت\s?وير",
    re.IGNORECASE,
)
# The sign-up default workspace name ("<name> Workspace") is not a business name a customer should read.
PLACEHOLDER_NAME_RE = re.compile(r"\bworkspace\s*$", re.IGNORECASE)
# Google Maps names often carry a branch, a slogan or a second language after a separator.
NAME_SPLIT_RE = re.compile(r"\s+[-–—|/]\s+|\s*[|(\[]\s*")
MAX_PREVIOUS_CHARS = 600


# ---------------------------------------------------------------------------------------------- helpers


def display_name(name: str) -> str:
    """The business name as people say it: "محل نونو - Nono Kids | فرع مدينة نصر" → "محل نونو"."""
    first = NAME_SPLIT_RE.split(name.strip(), maxsplit=1)[0].strip(" ،,.-–—|")
    return first if len(first) >= 2 else name.strip()


def safe_name(lead: Lead) -> str | None:
    """`display_name` if it is safe to greet with in code-written text, else None (greet without a name).

    The name comes from Google Maps and is untrusted: code-written fallback text never repeats a long name, a
    name with a link, a price or a phone-like number in it.
    """
    name = display_name(lead.name)
    if (
        not name
        or len(name) > MAX_SAFE_NAME_CHARS
        or len(name.split()) > 5
        or PRICE_RE.search(name)
        or LINK_RE.search(name)
        or LONG_NUMBER_RE.search(name)
        or "<" in name
        or ">" in name
    ):
        return None
    return name


def company_website(raw: str | None) -> str | None:
    """The company's own website (Settings) as it may appear in a message, or None.

    Only a plain http(s) address of a sane length: anything else is left out rather than sent to a lead.
    """
    url = (raw or "").strip()
    if (
        not url
        or len(url) > MAX_WEBSITE_CHARS
        or not url.lower().startswith(("http://", "https://"))
        or any(ch.isspace() or ch in "<>\"'" for ch in url)
    ):
        return None
    return url


def text_budget(website: str | None, language: str) -> int:
    """How many characters the model's text may use so text + website line stays within the contract."""
    if not website:
        return MAX_ASSISTED_TEXT_CHARS
    room = MAX_ASSISTED_TOTAL_CHARS - len(_link_line(website, language)) - 2
    return max(min(room, MAX_ASSISTED_TEXT_CHARS), MIN_TEXT_BUDGET)


def _link_line(website: str, language: str) -> str:
    return f"{INVITE_AR if language.startswith('ar') else INVITE_EN}\n{website}"


def lead_data(lead: Lead) -> str:
    """The lead as untrusted data. Phone numbers are deliberately left out."""
    data = {
        "name": lead.name,
        "display_name": display_name(lead.name),
        "category": lead.category,
        "city": lead.city,
        "governorate": lead.governorate,
        "rating": lead.rating,
        "reviews_count": lead.reviews_count,
        "website": lead.domain or lead.website,
    }
    return wrap_untrusted("lead", json.dumps({k: v for k, v in data.items() if v}, ensure_ascii=False))


def public_company_name(profile: CompanyProfile) -> str | None:
    """The name a customer may read, or None while it is still the sign-up default ("<name> Workspace")."""
    name = (profile.company_name or "").strip()
    return None if not name or PLACEHOLDER_NAME_RE.search(name) else name


def _context(profile: CompanyProfile, icp: ICP, template: MessageTemplate | None = None) -> str:
    data = profile.model_dump()
    if public_company_name(profile) is None:
        data["company_name"] = ""  # the prompt says: no name → describe what the company does instead
    parts = [
        "<company_profile>\n" + json.dumps(data, ensure_ascii=False) + "\n</company_profile>",
        "<icp>\n" + json.dumps(icp.model_dump(), ensure_ascii=False) + "\n</icp>",
    ]
    if template is not None:
        parts.append(f'<template params="{template.param_count}">\n{template.body_text}\n</template>')
    return "\n\n".join(parts)


def _step_words(purpose: OutreachPurpose) -> str:
    return "follow-up" if purpose == OutreachPurpose.FOLLOWUP else "first touch"


def _request(
    lead: Lead,
    task: str,
    purpose: OutreachPurpose,
    previous_message: str | None,
    max_chars: int | None = None,
    link_line: str | None = None,
) -> str:
    """The per-request part: the lead, the earlier message (follow-ups only), then the task."""
    parts = [lead_data(lead)]
    if purpose == OutreachPurpose.FOLLOWUP and previous_message and previous_message.strip():
        parts.append(wrap_untrusted("previous_message", previous_message.strip()[:MAX_PREVIOUS_CHARS]))
    task_lines = f"Task: {task}\nStep: {_step_words(purpose)}"
    if max_chars is not None:
        task_lines += f"\nMax length: {max_chars} characters"
    if link_line:
        task_lines += (
            f'\nAdded after your text by the system: "{link_line}" plus our website address. It already'
            " points them to the website: don't mention the website or any link yourself."
        )
    parts.append(task_lines)
    return "\n\n".join(parts)


def param_problems(params: list[str], count: int) -> list[str]:
    """Why these params cannot be sent ([] when they are fine)."""
    problems: list[str] = []
    if len(params) != count:
        problems.append(f"exactly {count} parameter(s) are needed, got {len(params)}")
    for i, value in enumerate(params, 1):
        if not value.strip():
            problems.append(f"parameter {i} is empty")
        if "\n" in value or "\t" in value or "     " in value:
            problems.append(f"parameter {i} must be one line (no newlines, tabs or 5+ spaces)")
        if len(value) > MAX_PARAM_CHARS:
            problems.append(f"parameter {i} is longer than {MAX_PARAM_CHARS} characters")
        if PRICE_RE.search(value):
            problems.append(f"parameter {i} mentions a price or discount")
        if LINK_RE.search(value):
            problems.append(f"parameter {i} contains a link")
        if JARGON_RE.search(value):
            problems.append(f"parameter {i} uses a technical word a shop owner won't understand")
        foreign = foreign_script(value)
        if foreign:
            problems.append(
                f'parameter {i} has words in another language ("{foreign}"); use Arabic letters only'
            )
    return problems


def fallback_params(lead: Lead, count: int) -> list[str]:
    """Safe generic params: the business name, then its area (Egyptian Arabic)."""
    area = lead.city or lead.governorate
    candidates = [
        safe_name(lead) or "حضرتك",
        (f"محلكم في {area}" if area else "محلكم")[:MAX_PARAM_CHARS],
        (lead.category or "نشاطكم")[:MAX_PARAM_CHARS],
    ]
    return [candidates[i] if i < len(candidates) else candidates[0] for i in range(count)]


def text_problems(text: str, max_chars: int = MAX_ASSISTED_TEXT_CHARS) -> list[str]:
    problems: list[str] = []
    if not text.strip():
        problems.append("the message is empty")
    if len(text) > max_chars:
        problems.append(f"the message is {len(text)} characters, longer than the {max_chars} allowed")
    if PRICE_RE.search(text):
        problems.append("the message mentions a price or discount")
    jargon = JARGON_RE.search(text)
    if jargon:
        problems.append(
            f'the message uses a technical word ("{jargon.group(0)}") a shop owner won\'t understand'
        )
    foreign = foreign_script(text)
    if foreign:
        problems.append(
            f'the message has words in another language ("{foreign}"); use the message language only'
        )
    return problems


def _clean_text(text: str) -> str:
    text = LINK_RE.sub("", text)  # the link line is added by code
    lines = [" ".join(line.split()) for line in text.strip().splitlines()]
    return "\n".join(line for line in lines if line)


def _fit(text: str, limit: int) -> str:
    """`text` within `limit`, by whole sentences: the opening ones that fit, plus the closing question.

    Never cuts in the middle of a word; a closing question is kept and the middle sentences go first.
    """
    if len(text) <= limit:
        return text
    sentences = [s.strip() for s in SENTENCE_RE.findall(text) if s.strip()]
    tail = sentences.pop() if sentences and sentences[-1].endswith(("؟", "?")) else ""
    kept: list[str] = []
    for sentence in sentences:
        if len(" ".join([*kept, sentence, tail])) > limit:
            break
        kept.append(sentence)
    fitted = " ".join([*kept, tail]).strip()
    if fitted and len(fitted) <= limit:
        return fitted
    head = text[:limit]
    return head[: head.rfind(" ")] if head.rfind(" ") > 0 else head


def _with_link(text: str, website: str | None, language: str) -> str:
    if not website:
        return _fit(text, MAX_ASSISTED_TOTAL_CHARS)
    line = _link_line(website, language)
    return f"{_fit(text, text_budget(website, language))}\n\n{line}"


def fallback_text(profile: CompanyProfile, lead: Lead, max_chars: int) -> str:
    """Safe code-written wording: greeting, company, its one-liner if it fits, and an easy question."""
    english = profile.language.startswith("en")
    name = safe_name(lead)
    company = public_company_name(profile)
    if english:
        hello = f"Hello {name}" if name else "Hello"
        greeting = f"{hello}, this is {company}." if company else f"{hello}."
        question = "Would you like more details?"
    else:
        hello = f"أهلاً {name}" if name else "أهلاً بحضرتك"
        greeting = f"{hello}، معاك {company}." if company else f"{hello}."
        question = "تحب أبعتلك تفاصيل أكتر؟"
    one_liner = _clean_text(profile.one_liner)
    full = f"{greeting} {one_liner} {question}" if one_liner else f"{greeting} {question}"
    if len(full) <= max_chars and not text_problems(full, max_chars):
        return full
    short = f"{greeting} {question}"
    return short if len(short) <= max_chars else question


def _retry_note(problems: list[str]) -> str:
    return "\n\nYour previous answer was rejected: " + "; ".join(problems) + ". Fix it and answer again."


# ---------------------------------------------------------------------------------------------- the agent


async def personalize(
    run: RunContext,
    *,
    profile: CompanyProfile,
    icp: ICP,
    lead: Lead,
    template: MessageTemplate,
    step_purpose: OutreachPurpose,
    previous_message: str | None = None,
) -> PersonalizedOpening:
    """Fill the template's params for this lead; always returns sendable params."""
    user = (
        _request(lead, "template params", step_purpose, previous_message)
        + f"\nParameters needed: {template.param_count}"
    )
    context = _context(profile, icp, template)
    result: PersonalizedOpening | None = None
    problems: list[str] = []
    for attempt in (1, 2):
        result = await llm_structured(
            run,
            name="message_personalizer.opening",
            tier=ModelTier.SMART,
            effort="low",
            system=SYSTEM,
            cached_context=context,
            user=user if attempt == 1 else user + _retry_note(problems),
            output_model=PersonalizedOpening,
            lead_id=lead.id,
        )
        params = [
            " ".join(p.split()) if "\n" not in p and "\t" not in p else p for p in result.template_params
        ]
        problems = param_problems(params, template.param_count)
        if not problems:
            return PersonalizedOpening(
                template_params=params,
                preview_text=render_template(template.body_text, params),
                rationale=result.rationale,
            )
    params = fallback_params(lead, template.param_count)
    return PersonalizedOpening(
        template_params=params,
        preview_text=render_template(template.body_text, params),
        rationale="Generic wording: the AI's suggestion broke the message rules ("
        + "; ".join(problems)
        + ").",
    )


async def write_assisted(
    run: RunContext,
    *,
    profile: CompanyProfile,
    icp: ICP,
    lead: Lead,
    step_purpose: OutreachPurpose,
    website: str | None,
    previous_message: str | None = None,
) -> AssistedMessage:
    """A short message the owner sends personally; ends with the company website line when there is one.

    No wa.me assistant link is added any more: the company website takes its place.
    """
    website = company_website(website)
    budget = text_budget(website, profile.language)
    user = _request(
        lead,
        "assisted message",
        step_purpose,
        previous_message,
        max_chars=budget,
        link_line=(INVITE_EN if profile.language.startswith("en") else INVITE_AR) if website else None,
    )
    context = _context(profile, icp)
    problems: list[str] = []
    for attempt in (1, 2):
        result = await llm_structured(
            run,
            name="message_personalizer.assisted",
            tier=ModelTier.SMART,
            effort="low",
            system=SYSTEM,
            cached_context=context,
            user=user if attempt == 1 else user + _retry_note(problems),
            output_model=AssistedMessage,
            lead_id=lead.id,
        )
        text = _clean_text(result.text)
        problems = text_problems(text, budget)
        if not problems:
            return AssistedMessage(
                text=_with_link(text, website, profile.language), rationale=result.rationale
            )
    return AssistedMessage(
        text=_with_link(fallback_text(profile, lead, budget), website, profile.language),
        rationale="Generic wording: the AI's message broke the rules (" + "; ".join(problems) + ").",
    )
