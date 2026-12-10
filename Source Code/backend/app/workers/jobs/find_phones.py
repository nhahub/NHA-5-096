"""job_find_missing_phones (find-phones): the agent fills in mobile numbers for leads that have none.

Queued by job_run_sourcing for its new leads (use_places=False) and by job_daily_cycle for older leads still
without a mobile (trigger "schedule"). No API endpoint starts it.
"""

import uuid
from typing import Any

from app.db import SessionLocal
from app.services import outreach
from app.services.phone_finder import find_missing_phones


async def job_find_missing_phones(
    ctx: dict[str, Any],
    tenant_id: str,
    lead_ids: list[str] | None = None,
    use_places: bool = True,
    trigger: str = "chained",
) -> dict[str, Any]:
    tid = uuid.UUID(str(tenant_id))
    lids = [uuid.UUID(str(i)) for i in lead_ids] if lead_ids is not None else None
    async with SessionLocal() as session:
        summary = await find_missing_phones(session, tid, lids, use_places=use_places, trigger=trigger)
    if summary.get("found"):
        await outreach.request_drafts(tid)  # a no_contact lead that got a mobile is ready for its message
    return {"status": "succeeded", **summary}
