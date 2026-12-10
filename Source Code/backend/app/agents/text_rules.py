"""Checks on text the AI writes for a lead to read.

Some models drift into another language mid-sentence, e.g. Chinese words inside Egyptian Arabic
("قايمة الأسعار و图片的 المنتجات"). A WhatsApp message to an Egyptian shop may hold Arabic and Latin letters
only (English is a tenant language; names or brands can be in Latin letters). Digits, emoji and punctuation
are always fine.
"""

from __future__ import annotations

import unicodedata

ALLOWED_SCRIPTS = ("ARABIC", "LATIN")


def _is_foreign_letter(ch: str) -> bool:
    if not ch.isalpha():
        return False  # digits (any script), emoji, punctuation, spaces
    return not unicodedata.name(ch, "").startswith(ALLOWED_SCRIPTS)


def _foreign_flags(text: str) -> list[bool]:
    """Per character: part of a foreign word? A combining mark (a Hindi vowel sign) follows its letter."""
    flags: list[bool] = []
    for ch in text:
        if unicodedata.category(ch).startswith("M") and flags:
            flags.append(flags[-1])
        else:
            flags.append(_is_foreign_letter(ch))
    return flags


def foreign_script(text: str) -> str | None:
    """The first run of letters from another script (Chinese, Cyrillic, …), or None when the text is clean."""
    run: list[str] = []
    for ch, foreign in zip(text, _foreign_flags(text), strict=True):
        if foreign:
            run.append(ch)
        elif run:
            break
    return "".join(run) or None


def strip_foreign_script(text: str) -> str:
    """`text` without letters from another script, spaces tidied. Last resort when a retry did not help."""
    kept = "".join(ch for ch, foreign in zip(text, _foreign_flags(text), strict=True) if not foreign)
    lines = [" ".join(line.split()) for line in kept.splitlines()]
    return "\n".join(line for line in lines if line)
