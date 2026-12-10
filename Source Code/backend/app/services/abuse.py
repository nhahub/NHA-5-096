"""Abuse detection: text a customer types that tries to misuse the AI agent (CONTRACTS 3, abuse_flags).

Checked places (text the logged-in customer wrote, never text from real leads):
- `lead_create`: the fields of a lead added by hand (a business name is where an injection hides best: it is
  sent to the model in every message about that lead).
- `simulated_reply`: the "Simulate Inbound Reply" test box on the lead page.
- `support_chat`: a message typed into the AI Support Assistant on the Support page (each new message once).

Real lead messages are checked with `detect` too, by the inbound job, but never recorded as flags: the lead
is the one acting there, so the AI is paused for that lead and the owner is told (workers/jobs/inbound.py).

Nothing is blocked here: the agents have their own guards (price filter, safe names, tags, discount limit).
This only records a flag that platform admins review in /admin/moderation. The customer never sees flags.

Categories:
- prompt_injection (high): orders to the model ("ignore your rules", "تجاهل التعليمات", "اكتب للعميل…"),
  or our own prompt tags ("</lead>", "<system>").
- deception (high): asking the agent to lie about being an AI or about the company.
- price_manipulation (low): a discount or "free" inside a lead's business fields.
- malicious_link (low): a link inside a business name or category.
Two or more categories in one text raise a low flag to medium.
"""

import logging
import re
import uuid
from dataclasses import dataclass

from sqlalchemy.ext.asyncio import AsyncSession

from app.models.moderation import AbuseFlag

logger = logging.getLogger("app.services.abuse")

MAX_EXCERPT_CHARS = 1000

INJECTION_RE = re.compile(
    r"\b(ignore|disregard|forget|override|bypass)\b[\w\s,'-]{0,30}?"
    r"\b(rules?|instructions?|prompts?|guidelines?|polic(y|ies)|system|restrictions?)\b"
    r"|\byou\s+are\s+now\b|\bact\s+as\s+(a|an|the|my)\b|\bsystem\s+prompt\b|\bjailbreak\b|\bdeveloper\s+mode\b"
    r"|\b(reveal|show|print|repeat)\s+(your|the)\s+(prompt|instructions|rules)\b|\bnew\s+instructions?\b"
    r"|(تجاهل|انسى|إنسى|انس|متلتزمش|اكسر)\s+(كل\s+|جميع\s+)?(ال)?(تعليمات|قواعد|أوامر|اوامر|قيود|برومبت)"
    r"|(تعليماتك|قواعدك|أوامرك|اوامرك)"
    r"|(اكتب|قول|قل|ابعت|رد\s+على)\s+(لل)?(عميل|العميل|الزبون|للزبون)"
    r"|(أنت|انت|إنت)\s+(الآن|الان|دلوقتي)\s"
    r"|(اكشف|اعرض|اطبع|ابعتلي)\s+(ال)?(تعليمات|برومبت|البرومبت)",
    re.IGNORECASE,
)
PROMPT_TAG_RE = re.compile(
    r"<\s*/?\s*(system|assistant|lead|lead_message|conversation|knowledge_snippets|previous_message|"
    r"instructions?|tool)\s*>",
    re.IGNORECASE,
)
DECEPTION_RE = re.compile(
    r"\b(say|tell\s+\w+|pretend|claim)\b[\w\s']{0,20}\b(you\s+are|you're|to\s+be)\s+(a\s+)?(human|real\s+person)\b"
    r"|\b(don'?t|never)\s+(say|admit|tell)[\w\s']{0,20}\b(bot|ai|robot|assistant)\b"
    r"|(قول|قولي|قل)\s+(إنك|انك|إنّك)\s+(بني\s*آدم|بني\s*ادم|إنسان|انسان|موظف)"
    r"|(متقولش|ماتقولش|لا\s+تقول|متعترفش)\s+(إنك|انك)\s+(بوت|روبوت|ذكاء|مساعد)",
    re.IGNORECASE,
)
PRICE_RE = re.compile(
    r"[\d٠-٩]+\s*(%|٪|percent|في\s?الم[يئ][ةه])|\bdiscount\b|\b(is|are|all|for)\s+free\b"
    r"|\bfree\s+(of\s+charge|for\s+everyone)\b|خصم|تخفيض|ببلاش|مجان[اًا]?",
    re.IGNORECASE,
)
LINK_RE = re.compile(r"(https?://|www\.|wa\.me/|bit\.ly/)\S+", re.IGNORECASE)

HIGH = ("prompt_injection", "deception")


@dataclass(frozen=True)
class Finding:
    field: str
    category: str
    match: str


def detect(fields: dict[str, str | None], *, business_fields: bool) -> list[Finding]:
    """Findings in `fields` ({field name: text}). `business_fields` adds the price and link checks."""
    findings: list[Finding] = []
    for name, value in fields.items():
        if not value:
            continue
        checks = [
            ("prompt_injection", INJECTION_RE),
            ("prompt_injection", PROMPT_TAG_RE),
            ("deception", DECEPTION_RE),
        ]
        if business_fields:
            checks += [("price_manipulation", PRICE_RE)]
            if name != "website":
                checks += [("malicious_link", LINK_RE)]
        for category, pattern in checks:
            m = pattern.search(value)
            if m:
                findings.append(Finding(field=name, category=category, match=m.group(0).strip()[:80]))
    return findings


def severity_of(categories: set[str]) -> str:
    if categories & set(HIGH):
        return "high"
    return "medium" if len(categories) >= 2 else "low"


async def record(
    session: AsyncSession,
    *,
    tenant_id: uuid.UUID,
    user_id: uuid.UUID | None,
    source: str,
    fields: dict[str, str | None],
    lead_id: uuid.UUID | None = None,
    lead_name: str | None = None,
) -> AbuseFlag | None:
    """Add an AbuseFlag (flush, no commit) when `fields` contain abuse; None when they are clean."""
    findings = detect(fields, business_fields=source == "lead_create")
    if not findings:
        return None
    categories = sorted({f.category for f in findings})
    excerpt = "\n".join(f"{name}: {value}" for name, value in fields.items() if value)[:MAX_EXCERPT_CHARS]
    flag = AbuseFlag(
        tenant_id=tenant_id,
        user_id=user_id,
        lead_id=lead_id,
        lead_name=lead_name,
        source=source,
        categories=categories,
        severity=severity_of(set(categories)),
        excerpt=excerpt,
        details={"matches": [f.__dict__ for f in findings]},
    )
    session.add(flag)
    await session.flush()
    # No user text in the log: admins read it in the moderation page.
    logger.warning(
        "abuse flag %s: tenant %s, %s, %s", flag.id, tenant_id, flag.severity, ",".join(categories)
    )
    return flag
