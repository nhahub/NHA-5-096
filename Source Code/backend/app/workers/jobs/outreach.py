"""Outreach jobs (CONTRACTS section 10, P3-3).

job_outreach_tick               every 5 minutes: one outreach pass for every tenant (agent on or off; with
                                the agent off every message waits for approval, see services/outreach.py)
job_outreach_tenant(tenant_id)  one pass for one tenant now, when its leads become ready
                                (outreach.request_drafts: after enrichment and find-phones)
job_outreach_lead_added(...)    a lead added by hand: NEW → QUALIFIED → ENRICHED when it has a mobile,
                                then a pass for its tenant
"""

import logging
import uuid
from datetime import UTC, datetime
from typing import Any

from arq.cron import cron
from sqlalchemy import select

from app.db import SessionLocal
from app.models.tenants import BusinessSettings
from app.services import outreach

logger = logging.getLogger("app.jobs.outreach")


async def job_outreach_tick(ctx: dict[str, Any]) -> dict[str, Any]:
    now = datetime.now(UTC)
    async with SessionLocal() as session:
        tenant_ids = list((await session.execute(select(BusinessSettings.tenant_id))).scalars())
    summary: dict[str, Any] = {"tenants": len(tenant_ids), "created": 0}
    for tenant_id in tenant_ids:
        try:
            async with SessionLocal() as session:
                settings = (
                    await session.execute(
                        select(BusinessSettings).where(BusinessSettings.tenant_id == tenant_id)
                    )
                ).scalar_one()
                result = await outreach.tick_tenant(session, settings, now=now)
                summary["created"] += result.created
        except Exception:  # one tenant's failure must not stop the others (already traced if inside a run)
            logger.exception("outreach tick failed for tenant %s", tenant_id)
    return summary


async def job_outreach_tenant(ctx: dict[str, Any], tenant_id: str) -> dict[str, Any]:
    async with SessionLocal() as session:
        settings = (
            await session.execute(
                select(BusinessSettings).where(BusinessSettings.tenant_id == uuid.UUID(str(tenant_id)))
            )
        ).scalar_one_or_none()
        if settings is None:
            return {"created": 0, "reason": "no_settings"}
        result = await outreach.tick_tenant(session, settings, now=datetime.now(UTC))
    if result.reason == "more_due" and result.created > 0:  # more ready leads: keep going (never loops idle)
        await outreach.request_drafts(settings.tenant_id)
    return {"created": result.created, "reason": result.reason}


async def job_outreach_lead_added(
    ctx: dict[str, Any], tenant_id: str, lead_id: str, user_id: str | None = None
) -> dict[str, Any]:
    tid = uuid.UUID(str(tenant_id))
    async with SessionLocal() as session:
        ready = await outreach.ready_manual_lead(
            session, tid, uuid.UUID(str(lead_id)), uuid.UUID(str(user_id)) if user_id else None
        )
        await session.commit()
    if not ready:
        return {"ready": False}
    return {"ready": True, **(await job_outreach_tenant(ctx, str(tid)))}


CRON_JOBS = [cron(job_outreach_tick, minute=set(range(0, 60, 5)), run_at_startup=False)]
