"""Queue the agent runs that build the customer profile (ICP) and find leads.

queue_icp_build(session, tenant_id, trigger=, then_source=)    ICP_BUILD run + job_build_icp
queue_sourcing(session, tenant_id, trigger=, max_results=, mode=)    SOURCING run + job_run_sourcing
kickoff_after_onboarding(session, tenant_id)    the first ICP, then the first leads (never raises)

Both queue_* functions pre-create the run (status queued), commit, then enqueue the job. If the queue is not
reachable the run is marked failed and AppError 503 queue_unavailable is raised.

Finishing onboarding (PUT /settings onboarding_completed false → true) calls kickoff_after_onboarding: the
ICP job runs with then_source=True and, when the profile is ready, queues the first sourcing run
(trigger "chained").
The "Generate ICP" and "Run Live Search" buttons stay for re-running after the owner changes the settings.
"""

import logging
import uuid
from datetime import UTC, datetime, timedelta
from typing import Literal

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import settings as app_settings
from app.core.errors import AppError
from app.core.tenancy import get_settings_for
from app.core.tracing import create_queued_run
from app.models.enums import AgentRunKind, AgentRunStatus
from app.models.runs import AgentRun
from app.services import icp_service

logger = logging.getLogger("app.services.setup_kickoff")

# A queued/running sourcing run older than this is treated as dead (e.g. the worker was down): it does not
# block a new one.
STALE_AFTER = timedelta(hours=2)


async def _enqueue_or_fail(
    session: AsyncSession, run_id: uuid.UUID, job: str, kwargs: dict[str, object]
) -> None:
    from app.workers.queue import enqueue  # local: keeps this module importable without arq in scripts

    try:
        await enqueue(job, **kwargs)
    except Exception as exc:
        logger.exception("could not enqueue %s", job)
        run = await session.get(AgentRun, run_id)
        if run is not None:
            run.status = AgentRunStatus.FAILED.value
            run.error = "The background worker queue is not reachable."
            run.finished_at = datetime.now(UTC)
            await session.commit()
        raise AppError("queue_unavailable", "Could not start the agent. Try again in a minute.", 503) from exc


async def queue_icp_build(
    session: AsyncSession, tenant_id: uuid.UUID, *, trigger: str, then_source: bool = False
) -> uuid.UUID:
    run_id = await create_queued_run(
        session, tenant_id, AgentRunKind.ICP_BUILD, trigger=trigger, input={"then_source": then_source}
    )
    await session.commit()
    kwargs: dict[str, object] = {"tenant_id": str(tenant_id), "run_id": str(run_id)}
    if then_source:
        kwargs["then_source"] = True
    await _enqueue_or_fail(session, run_id, "job_build_icp", kwargs)
    return run_id


async def queue_sourcing(
    session: AsyncSession,
    tenant_id: uuid.UUID,
    *,
    trigger: str,
    max_results: int | None = None,
    mode: Literal["live", "sandbox", "auto"] = "live",
) -> uuid.UUID:
    """400 onboarding_incomplete / no_active_icp, 409 sourcing_already_running, 503 queue_unavailable."""
    settings = await get_settings_for(session, tenant_id)
    if not settings.onboarding_completed:
        raise AppError("onboarding_incomplete", "Finish onboarding before running the agent.", 400)
    if await icp_service.get_active_icp(session, tenant_id) is None:
        raise AppError("no_active_icp", "Generate your customer profile (ICP) before running the agent.", 400)
    busy = await session.scalar(
        select(AgentRun.id)
        .where(
            AgentRun.tenant_id == tenant_id,
            AgentRun.kind == AgentRunKind.SOURCING.value,
            AgentRun.status.in_([AgentRunStatus.QUEUED.value, AgentRunStatus.RUNNING.value]),
            AgentRun.created_at > datetime.now(UTC) - STALE_AFTER,
        )
        .limit(1)
    )
    if busy is not None:
        raise AppError("sourcing_already_running", "The agent is already looking for leads.", 409)

    max_results = max_results or settings.daily_new_leads_target
    run_id = await create_queued_run(
        session,
        tenant_id,
        AgentRunKind.SOURCING,
        trigger=trigger,
        input={"max_results": max_results, "mode": mode},
    )
    await session.commit()
    kwargs: dict[str, object] = {
        "tenant_id": str(tenant_id),
        "max_results": max_results,
        "run_id": str(run_id),
    }
    if mode != "live":
        kwargs["mode"] = mode
    await _enqueue_or_fail(session, run_id, "job_run_sourcing", kwargs)
    return run_id


def first_run_mode() -> Literal["live", "auto"]:
    """Search mode of the automatic first sourcing run: the same live sources as "Run Live Search", except
    in development (USE_MOCK_ADAPTERS=true), where the registry's mock search is used (no real businesses)."""
    return "auto" if app_settings.USE_MOCK_ADAPTERS else "live"


async def kickoff_after_onboarding(session: AsyncSession, tenant_id: uuid.UUID) -> uuid.UUID | None:
    """Build the first ICP and then find the first leads. Never raises: setup is already saved, and the owner
    can still press the buttons. Returns the ICP run id, or None if it could not be queued."""
    try:
        return await queue_icp_build(session, tenant_id, trigger="chained", then_source=True)
    except Exception:
        logger.exception("could not start the ICP build after onboarding for tenant %s", tenant_id)
        return None
