"""Scan existing data for abuse that happened before abuse flags existed (moderation backfill).

    uv run poe scan-abuse            # report only
    uv run poe scan-abuse --apply    # create the flags

Looks at leads added by hand (source 'manual', deleted ones too) and at "Simulate Inbound Reply" messages
(provider_message_id 'sim:...'). Old rows do not say which user typed them, so the flag names the workspace
owner and says so in `details.backfilled`. Rows that already have a flag are skipped, so it is safe to rerun.
"""

import argparse
import asyncio
import uuid

from sqlalchemy import select

from app.db import SessionLocal
from app.models.leads import Lead
from app.models.messaging import Message
from app.models.moderation import AbuseFlag
from app.models.tenants import User
from app.services import abuse


async def scan(apply: bool) -> int:
    found = 0
    async with SessionLocal() as session:
        flagged = {
            (lead_id, source)
            for lead_id, source in (await session.execute(select(AbuseFlag.lead_id, AbuseFlag.source))).all()
        }
        done_messages = {
            str(value)
            for value in await session.scalars(select(AbuseFlag.details["message_id"].astext))
            if value
        }
        owners: dict[uuid.UUID, uuid.UUID | None] = {}

        async def owner_of(tenant_id: uuid.UUID) -> uuid.UUID | None:
            if tenant_id not in owners:
                owners[tenant_id] = await session.scalar(
                    select(User.id)
                    .where(User.tenant_id == tenant_id, User.role == "owner")
                    .order_by(User.created_at)
                )
            return owners[tenant_id]

        leads = list(await session.scalars(select(Lead).where(Lead.source == "manual")))
        for lead in leads:
            fields = {
                "name": lead.name,
                "category": lead.category,
                "address": lead.address,
                "city": lead.city,
                "governorate": lead.governorate,
                "website": lead.website,
            }
            if (lead.id, "lead_create") in flagged or not abuse.detect(fields, business_fields=True):
                continue
            found += 1
            print(f"lead {lead.id} (tenant {lead.tenant_id})")
            if apply:
                flag = await abuse.record(
                    session,
                    tenant_id=lead.tenant_id,
                    user_id=await owner_of(lead.tenant_id),
                    source="lead_create",
                    fields=fields,
                    lead_id=lead.id,
                    lead_name=lead.name,
                )
                if flag is not None:
                    flag.created_at = lead.created_at
                    flag.details = {**flag.details, "backfilled": True, "user": "workspace owner (guessed)"}

        sims = list(await session.scalars(select(Message).where(Message.provider_message_id.like("sim:%"))))
        lead_names = {lead.id: lead.name for lead in await session.scalars(select(Lead))}
        for msg in sims:
            fields = {"text": msg.body}
            if str(msg.id) in done_messages or not abuse.detect(fields, business_fields=False):
                continue
            found += 1
            print(f"simulated message {msg.id} (tenant {msg.tenant_id})")
            if apply:
                flag = await abuse.record(
                    session,
                    tenant_id=msg.tenant_id,
                    user_id=await owner_of(msg.tenant_id),
                    source="simulated_reply",
                    fields=fields,
                    lead_id=msg.lead_id,
                    lead_name=lead_names.get(msg.lead_id),
                )
                if flag is not None:
                    flag.created_at = msg.created_at
                    flag.details = {
                        **flag.details,
                        "backfilled": True,
                        "user": "workspace owner (guessed)",
                        "message_id": str(msg.id),
                    }
        if apply:
            await session.commit()
    return found


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    parser.add_argument("--apply", action="store_true", help="create the flags (default: report only)")
    args = parser.parse_args(argv)
    found = asyncio.run(scan(args.apply))
    print(f"{found} item(s) {'flagged' if args.apply else 'would be flagged (use --apply)'}")


if __name__ == "__main__":
    main()
