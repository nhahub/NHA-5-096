"""Lead contact enrichment service (P3-1)."""

import asyncio
import logging
import re
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.adapters import registry
from app.adapters.base import ContactCandidate
from app.core import lead_state
from app.core.phones import is_eg_mobile, normalize_eg_phone
from app.core.tracing import RunContext
from app.models.enums import ContactType, LeadStatus, StepType
from app.models.leads import Contact, Lead
from app.services.contact_filter import canonical, select_contacts

logger = logging.getLogger("app.services.enrichment")

VALID_CONTACT_SOURCES = {"google_places", "website", "web_search", "manual", "lead_initiated"}


def _candidate_key(candidate: ContactCandidate) -> tuple[ContactType, str]:
    if candidate.type in (ContactType.MOBILE, ContactType.LANDLINE):
        normalized = normalize_eg_phone(candidate.value)
        if normalized:
            return candidate.type, normalized
    return candidate.type, candidate.value.strip()


def _known_candidates(session: AsyncSession, lead: Lead) -> list[ContactCandidate]:
    known: list[ContactCandidate] = []
    raw = lead.raw if isinstance(lead.raw, dict) else {}
    for key in ("phone_e164", "phone_international", "phone_national"):
        value = raw.get(key)
        if isinstance(value, str) and value.strip():
            known.append(
                ContactCandidate(
                    type=ContactType.MOBILE,
                    value=value,
                    source="google_places",
                    confidence=0.9,
                )
            )
    return known


def _safe_source(source: str) -> str:
    return source if source in VALID_CONTACT_SOURCES else "website"


async def _existing_contacts(
    session: AsyncSession,
    lead: Lead,
) -> list[Contact]:
    rows = (
        (
            await session.execute(
                select(Contact)
                .where(Contact.tenant_id == lead.tenant_id, Contact.lead_id == lead.id)
                .order_by(Contact.created_at.asc(), Contact.id.asc())
            )
        )
        .scalars()
        .all()
    )
    return list(rows)


def _contact_candidate(row: Contact) -> ContactCandidate:
    return ContactCandidate(
        type=ContactType(row.type),
        value=row.value,
        source=_safe_source(row.source),
        confidence=float(row.confidence),
    )


def _linked_mobile_values(candidates: dict[tuple[ContactType, str], ContactCandidate]) -> set[str]:
    linked: set[str] = set()
    for (contact_type, value), _candidate in candidates.items():
        if contact_type != ContactType.WHATSAPP_LINK:
            continue
        phone_matches = re.findall(r"(?:wa\.me/|phone=)([0-9+]+)", value, re.IGNORECASE)
        for phone_match in phone_matches:
            normalized = normalize_eg_phone(phone_match)
            if normalized and is_eg_mobile(normalized):
                linked.add(normalized)
    return linked


async def enrich_lead(
    session: AsyncSession,
    run: RunContext,
    lead: Lead,
    *,
    db_lock: asyncio.Lock | None = None,
) -> list[Contact]:
    """Run all configured enrichers, persist tenant-scoped contacts, then move the qualified lead to ENRICHED
    (a
    primary mobile was found) or NO_CONTACT.

    The enrichers (network) may run for several leads at once, but one AsyncSession allows only one operation
    at a time: callers that enrich leads concurrently on the same session pass a shared `db_lock`, which
    guards every database read and write below.
    """
    lock = db_lock or asyncio.Lock()
    persisted = await collect_contacts(session, run, lead, db_lock=lock)
    async with lock:
        has_mobile = any(
            contact.type == ContactType.MOBILE.value for contact in persisted if contact.is_primary
        )
        if has_mobile:
            await lead_state.transition(
                session,
                lead,
                LeadStatus.ENRICHED,
                reason="mobile contact found",
                actor="agent",
            )
        else:
            await lead_state.transition(
                session,
                lead,
                LeadStatus.NO_CONTACT,
                reason="no mobile number found",
                actor="agent",
            )

        await session.flush()
    return persisted


async def collect_contacts(
    session: AsyncSession,
    run: RunContext,
    lead: Lead,
    *,
    db_lock: asyncio.Lock | None = None,
    place_id: str | None = None,
    area: str | None = None,
    extra_enrichers: list[Any] | None = None,
    errors: list[str] | None = None,
) -> list[Contact]:
    """Run all configured enrichers and persist the merged contacts (no status change). `place_id` is passed
    on
    to the enrichers only when set (find-phones), so the places_details lookup runs only there. The name of
    every enricher that raised is appended to `errors` when given (find-phones keeps that lead to retry)."""
    lock = db_lock or asyncio.Lock()
    enrichers = [*registry.get_enrichers(), *(extra_enrichers or [])]
    async with lock:
        existing = await _existing_contacts(session, lead)
    merged: dict[tuple[ContactType, str], ContactCandidate] = {}

    for row in existing:
        candidate = _contact_candidate(row)
        key = _candidate_key(candidate)
        previous = merged.get(key)
        if previous is None or candidate.confidence > previous.confidence:
            merged[key] = candidate

    known = _known_candidates(session, lead)
    for row in existing:
        if row.type in (ContactType.MOBILE.value, ContactType.LANDLINE.value):
            known.append(
                ContactCandidate(
                    type=ContactType(row.type),
                    value=row.value,
                    source=_safe_source(row.source),
                    confidence=float(row.confidence),
                )
            )

    async def run_enricher(enricher: Any) -> list[ContactCandidate]:
        name = str(getattr(enricher, "name", enricher.__class__.__name__))
        started = __import__("time").perf_counter()
        try:
            extra: dict[str, Any] = {k: v for k, v in (("place_id", place_id), ("area", area)) if v}
            candidates = await enricher.enrich(
                lead_name=lead.name,
                website=lead.website,
                known=known,
                **extra,
            )
            latency_ms = int((__import__("time").perf_counter() - started) * 1000)
            await run.step(
                StepType.EXTERNAL_API,
                f"{name}.enrich",
                input={"lead_name": lead.name, "has_website": bool(lead.website)},
                output={"candidate_count": len(candidates)},
                latency_ms=latency_ms,
                lead_id=lead.id,
            )
            return candidates
        except Exception as exc:
            latency_ms = int((__import__("time").perf_counter() - started) * 1000)
            await run.step(
                StepType.EXTERNAL_API,
                f"{name}.enrich",
                input={"lead_name": lead.name, "has_website": bool(lead.website)},
                output={"candidate_count": 0, "error": type(exc).__name__},
                latency_ms=latency_ms,
                lead_id=lead.id,
            )
            logger.exception("enrichment enricher %s failed for lead %s", name, lead.id)
            if errors is not None:
                errors.append(name)
            return []

    enricher_results = await asyncio.gather(*(run_enricher(enricher) for enricher in enrichers))
    for candidates in enricher_results:
        for candidate in candidates:
            key = _candidate_key(candidate)
            previous = merged.get(key)
            if previous is None or candidate.confidence > previous.confidence:
                merged[key] = candidate

    # Keep only useful contacts (contact_filter): one WhatsApp link, one Facebook page, one Instagram, one
    # website, two emails and every phone number, all in canonical form. Saved contacts go through the same
    # filter, so junk scraped before is cleaned the next time the lead is enriched.
    primary_mobiles = {
        row.value for row in existing if row.is_primary and row.type == ContactType.MOBILE.value
    }
    selected = select_contacts(merged.values(), primary_mobiles)
    merged = {_candidate_key(candidate): candidate for candidate in selected}

    linked_mobiles = _linked_mobile_values(merged)
    existing_by_key: dict[tuple[ContactType, str], Contact] = {}
    stale: list[Contact] = []
    for row in existing:
        saved = _contact_candidate(row)
        key = _candidate_key(canonical(saved) or saved)
        current = existing_by_key.get(key)
        if key not in merged:
            stale.append(row)
        elif current is None:
            existing_by_key[key] = row
        elif row.value == key[1] and current.value != key[1]:
            stale.append(current)  # keep the row already in canonical form (unique value per lead)
            existing_by_key[key] = row
        else:
            stale.append(row)

    winners: dict[
        ContactType, tuple[tuple[bool, bool, float], tuple[ContactType, str], ContactCandidate]
    ] = {}
    for key, candidate in merged.items():
        contact_type, value = key
        whatsapp_preferred = contact_type == ContactType.MOBILE and value in linked_mobiles
        known_row = existing_by_key.get(key)
        reachable = not (
            known_row is not None and known_row.on_whatsapp is False
        )  # never prefer a dead number
        rank = (reachable, whatsapp_preferred, candidate.confidence)
        previous_winner = winners.get(contact_type)
        if previous_winner is None or rank > previous_winner[0]:
            winners[contact_type] = (rank, key, candidate)

    async with lock:
        for row in stale:
            await session.delete(row)
        if stale:
            await session.flush()  # free the values before rows are renamed or added
        persisted: list[Contact] = []
        for key, candidate in merged.items():
            contact_type, value = key
            source = _safe_source(candidate.source)
            existing_row = existing_by_key.get(key)
            winner = winners.get(contact_type)
            is_primary = bool(winner and winner[1] == key)

            if existing_row is not None:
                existing_row.value = value
                existing_row.source = source
                existing_row.confidence = candidate.confidence
                existing_row.is_primary = is_primary
                persisted.append(existing_row)
            else:
                row = Contact(
                    tenant_id=lead.tenant_id,
                    lead_id=lead.id,
                    type=contact_type.value,
                    value=value,
                    source=source,
                    is_primary=is_primary,
                    confidence=candidate.confidence,
                )
                session.add(row)
                persisted.append(row)

        await session.flush()
    return persisted
