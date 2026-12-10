"""Which scraped contacts are worth keeping on a lead, and in what form.

A business website repeats the same WhatsApp button dozens of times
(api.whatsapp.com/send?phone=…&app_absent=…), links to Facebook's and Instagram's own pages
(facebook.com/brand/resources/whatsapp, instagram.com/whatsapp) and to two or three of its own profiles.
A lead keeps only what someone would use to reach the business:

- every phone number (mobiles and landlines, already de-duplicated by their E.164 form);
- one WhatsApp link per lead, rewritten to https://wa.me/<number>; it only marks which mobile is on WhatsApp;
- up to two emails, without placeholder or tracking addresses;
- one Facebook page, one Instagram account and one website: the business's own profile, never a share link,
  a post, a help page or the platform's own account.

Pure functions, no database: `services/enrichment.collect_contacts` applies them to new and saved contacts.
"""

from __future__ import annotations

import re
from collections.abc import Iterable
from urllib.parse import parse_qs, urlparse

from app.adapters.base import ContactCandidate
from app.core.phones import is_eg_mobile, normalize_eg_phone
from app.models.enums import ContactType

# Contacts the owner typed or a lead sent us are never filtered out.
PROTECTED_SOURCES = {"manual", "lead_initiated"}

MAX_PER_TYPE: dict[ContactType, int] = {
    ContactType.WHATSAPP_LINK: 1,
    ContactType.EMAIL: 2,
    ContactType.FACEBOOK: 1,
    ContactType.INSTAGRAM: 1,
    ContactType.WEBSITE: 1,
}

_FACEBOOK_HOSTS = {
    "facebook.com",
    "fb.com",
    "fb.me",
    "m.facebook.com",
    "web.facebook.com",
    "business.facebook.com",
}
_INSTAGRAM_HOSTS = {"instagram.com", "m.instagram.com"}
_SOCIAL_HOSTS = (
    _FACEBOOK_HOSTS
    | _INSTAGRAM_HOSTS
    | {
        "wa.me",
        "api.whatsapp.com",
        "whatsapp.com",
        "web.whatsapp.com",
        "twitter.com",
        "x.com",
        "youtube.com",
        "tiktok.com",
        "linkedin.com",
        "google.com",
        "goo.gl",
        "maps.app.goo.gl",
    }
)
# Platform accounts that sites link to in their footers ("Chat on WhatsApp" badges, "Follow Instagram").
_PLATFORM_ACCOUNTS = {"facebook", "instagram", "whatsapp", "meta", "messenger", "fb", "instagramforbusiness"}
_FACEBOOK_NOT_A_PAGE = {
    "sharer",
    "sharer.php",
    "share",
    "share.php",
    "plugins",
    "dialog",
    "login",
    "login.php",
    "signup",
    "reg",
    "recover",
    "brand",
    "business",
    "help",
    "policies",
    "policy",
    "privacy",
    "legal",
    "terms",
    "watch",
    "events",
    "l.php",
    "tr",
    "ads",
    "marketplace",
    "gaming",
    "hashtag",
    "search",
    "story.php",
    "photo.php",
    "photo",
    "photos",
    "permalink.php",
    "media",
    "groups",
    "pages",
    "notes",
    "settings",
    "home.php",
}
_INSTAGRAM_NOT_AN_ACCOUNT = {
    "p",
    "reel",
    "reels",
    "tv",
    "explore",
    "accounts",
    "about",
    "developer",
    "legal",
    "stories",
    "direct",
    "web",
    "privacy",
    "terms",
}
_HANDLE_RE = re.compile(r"^[A-Za-z0-9._-]{2,80}$")
_INSTAGRAM_HANDLE_RE = re.compile(r"^[A-Za-z0-9._]{1,30}$")
_EMAIL_RE = re.compile(r"^[a-z0-9._%+-]+@[a-z0-9-]+(\.[a-z0-9-]+)*\.[a-z]{2,}$")
_PLACEHOLDER_EMAIL_DOMAINS = (
    "example.com",
    "example.org",
    "domain.com",
    "email.com",
    "yourdomain.com",
    "test.com",
)
_TRACKING_EMAIL_HINTS = ("sentry", "wixpress", "noreply", "no-reply", "donotreply")
_IMAGE_SUFFIXES = (".png", ".jpg", ".jpeg", ".gif", ".webp", ".svg")
_WA_PHONE_RE = re.compile(r"(?:wa\.me/|[?&]phone=)\+?([0-9]+)", re.IGNORECASE)


def _host(url: str) -> tuple[str, str, str]:
    """(host without www., path, query) of an http(s) URL; host is "" when it is not one."""
    parsed = urlparse(url.strip())
    if parsed.scheme.lower() not in {"http", "https"} or not parsed.netloc:
        return "", "", ""
    host = parsed.netloc.lower().split("@")[-1].split(":")[0]
    if host.startswith("www."):
        host = host[4:]
    return host, parsed.path, parsed.query


def whatsapp_mobile(url: str) -> str | None:
    """The Egyptian mobile (E.164) a wa.me / api.whatsapp.com link opens, or None."""
    match = _WA_PHONE_RE.search(url)
    if not match:
        return None
    normalized = normalize_eg_phone(match.group(1))
    return normalized if normalized and is_eg_mobile(normalized) else None


def _facebook(url: str) -> str | None:
    host, path, query = _host(url)
    if host not in _FACEBOOK_HOSTS:
        return None
    segments = [s for s in path.split("/") if s]
    if not segments:
        return None
    first = segments[0]
    if first.lower() == "profile.php":
        ids = parse_qs(query).get("id") or []
        page_id = ids[0] if ids else ""
        return f"https://www.facebook.com/profile.php?id={page_id}" if page_id.isdigit() else None
    if first.lower() in _FACEBOOK_NOT_A_PAGE or first.lower() in _PLATFORM_ACCOUNTS:
        return None
    if not _HANDLE_RE.match(first):
        return None
    return f"https://www.facebook.com/{first}"


def _instagram(url: str) -> str | None:
    host, path, _query = _host(url)
    if host not in _INSTAGRAM_HOSTS:
        return None
    segments = [s for s in path.split("/") if s]
    if not segments:
        return None
    handle = segments[0]
    if handle.lower() in _INSTAGRAM_NOT_AN_ACCOUNT or handle.lower() in _PLATFORM_ACCOUNTS:
        return None
    if not _INSTAGRAM_HANDLE_RE.match(handle):
        return None
    return f"https://www.instagram.com/{handle}"


def _email(value: str) -> str | None:
    email = value.strip().lower()
    if email.startswith("mailto:"):
        email = email[7:].split("?")[0]
    if not _EMAIL_RE.match(email) or email.endswith(_IMAGE_SUFFIXES):
        return None
    domain = email.split("@", 1)[1]
    if domain in _PLACEHOLDER_EMAIL_DOMAINS or any(hint in email for hint in _TRACKING_EMAIL_HINTS):
        return None
    return email


def _website(value: str) -> str | None:
    host, path, _query = _host(value)
    if not host or host in _SOCIAL_HOSTS or any(host.endswith("." + social) for social in _SOCIAL_HOSTS):
        return None
    return f"https://{host}{path.rstrip('/')}" if path.strip("/") else f"https://{host}"


def canonical(candidate: ContactCandidate) -> ContactCandidate | None:
    """The candidate in its stored form, or None when it is not worth keeping."""
    kind = candidate.type
    value: str | None
    if kind in (ContactType.MOBILE, ContactType.LANDLINE):
        value = normalize_eg_phone(candidate.value) or candidate.value.strip() or None
    elif kind == ContactType.WHATSAPP_LINK:
        mobile = whatsapp_mobile(candidate.value)
        value = f"https://wa.me/{mobile.lstrip('+')}" if mobile else None
    elif kind == ContactType.FACEBOOK:
        value = _facebook(candidate.value)
    elif kind == ContactType.INSTAGRAM:
        value = _instagram(candidate.value)
    elif kind == ContactType.EMAIL:
        value = _email(candidate.value)
    elif kind == ContactType.WEBSITE:
        value = _website(candidate.value)
    else:
        value = candidate.value.strip() or None
    if value is None:
        return None
    return candidate.model_copy(update={"value": value})


def _rank(candidate: ContactCandidate, primary_mobiles: set[str]) -> tuple[bool, bool, float]:
    protected = candidate.source in PROTECTED_SOURCES
    preferred = False
    if candidate.type == ContactType.FACEBOOK:
        preferred = "profile.php" not in candidate.value  # a named page reads better than a numeric id
    elif candidate.type == ContactType.WHATSAPP_LINK:
        preferred = ("+" + candidate.value.rsplit("/", 1)[-1]) in primary_mobiles
    return (protected, preferred, candidate.confidence)


def select_contacts(
    candidates: Iterable[ContactCandidate], primary_mobiles: Iterable[str] = ()
) -> list[ContactCandidate]:
    """The contacts to keep: canonical, de-duplicated, at most MAX_PER_TYPE of each limited type.

    Phone numbers are never limited here. Contacts from PROTECTED_SOURCES are always kept (canonical form).
    When two candidates become the same contact, the one with the higher confidence wins.
    """
    mobiles = set(primary_mobiles)
    best: dict[tuple[ContactType, str], ContactCandidate] = {}
    for raw in candidates:
        candidate = canonical(raw)
        if candidate is None:
            if raw.source in PROTECTED_SOURCES:
                candidate = raw
            else:
                continue
        key = (candidate.type, candidate.value)
        previous = best.get(key)
        if previous is None or _rank(candidate, mobiles) > _rank(previous, mobiles):
            best[key] = candidate

    kept: list[ContactCandidate] = []
    by_type: dict[ContactType, list[ContactCandidate]] = {}
    for candidate in best.values():
        by_type.setdefault(candidate.type, []).append(candidate)
    for kind, group in by_type.items():
        limit = MAX_PER_TYPE.get(kind)
        if limit is None:
            kept.extend(group)
            continue
        group.sort(key=lambda c: _rank(c, mobiles), reverse=True)
        kept.extend(c for i, c in enumerate(group) if i < limit or c.source in PROTECTED_SOURCES)
    return kept
