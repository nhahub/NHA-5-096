"""Clean contacts scraped before the contact filter: one WhatsApp link, one Facebook, one Instagram, one website.

Runs `app.services.contact_filter.select_contacts` over every lead's saved non-phone contacts (phone numbers are
never touched). Contacts the owner added (`manual`) or a lead sent (`lead_initiated`) are always kept. Removed
rows are platform pages (facebook.com/brand/…, instagram.com/whatsapp), share links, the same WhatsApp button
saved dozens of times, placeholder emails and extra profiles. Kept rows are rewritten to their canonical form.

Revision ID: 0026
Revises: 0025
Create Date: 2026-12-08 22:00:00
"""

from collections import defaultdict
from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

from app.adapters.base import ContactCandidate
from app.models.enums import ContactType
from app.services.contact_filter import canonical, select_contacts

revision: str = "0026"
down_revision: str | None = "0025"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

FILTERED_TYPES = ("whatsapp_link", "email", "facebook", "instagram", "website")
VALID_SOURCES = {"google_places", "website", "web_search", "manual", "lead_initiated"}


def upgrade() -> None:
    bind = op.get_bind()
    rows = bind.execute(
        sa.text(
            "SELECT id, lead_id, type, value, source, confidence, is_primary FROM contacts "
            "WHERE type = ANY(:types) ORDER BY lead_id, created_at, id"
        ),
        {"types": list(FILTERED_TYPES)},
    ).all()
    primaries = bind.execute(
        sa.text("SELECT lead_id, value FROM contacts WHERE type = 'mobile' AND is_primary")
    ).all()
    primary_by_lead: dict[object, set[str]] = defaultdict(set)
    for lead_id, value in primaries:
        primary_by_lead[lead_id].add(value)

    by_lead: dict[object, list[sa.Row]] = defaultdict(list)
    for row in rows:
        by_lead[row.lead_id].append(row)

    delete_ids: list[object] = []
    for lead_id, lead_rows in by_lead.items():
        candidates = [
            ContactCandidate(
                type=ContactType(row.type),
                value=row.value,
                source=row.source if row.source in VALID_SOURCES else "website",
                confidence=float(row.confidence),
            )
            for row in lead_rows
        ]
        kept = select_contacts(candidates, primary_by_lead.get(lead_id, set()))
        kept_keys = [(c.type.value, c.value) for c in kept]

        # one saved row per kept contact: the row already in canonical form wins, then the first one
        chosen: dict[tuple[str, str], sa.Row] = {}
        for row in lead_rows:
            saved = ContactCandidate(
                type=ContactType(row.type),
                value=row.value,
                source=row.source if row.source in VALID_SOURCES else "website",
                confidence=float(row.confidence),
            )
            key = (row.type, (canonical(saved) or saved).value)
            if key not in kept_keys:
                delete_ids.append(row.id)
                continue
            current = chosen.get(key)
            if current is None:
                chosen[key] = row
            elif row.value == key[1] and current.value != key[1]:
                delete_ids.append(current.id)
                chosen[key] = row
            else:
                delete_ids.append(row.id)

        if delete_ids:
            bind.execute(sa.text("DELETE FROM contacts WHERE id = ANY(:ids)"), {"ids": delete_ids})
            delete_ids = []
        primary_types: set[str] = set()
        for key in kept_keys:  # select_contacts order: best first within each type
            row = chosen.get(key)
            if row is None:
                continue
            make_primary = key[0] not in primary_types
            primary_types.add(key[0])
            if row.value != key[1] or bool(row.is_primary) != make_primary:
                bind.execute(
                    sa.text("UPDATE contacts SET value = :value, is_primary = :primary WHERE id = :id"),
                    {"value": key[1], "primary": make_primary, "id": row.id},
                )


def downgrade() -> None:
    # Removed contacts were junk (platform pages, duplicates); they are not restored.
    pass
