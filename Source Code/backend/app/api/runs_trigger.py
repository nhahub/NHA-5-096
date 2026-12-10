"""POST /api/v1/runs/sourcing — "Run agent now" (CONTRACTS section 11, P2-2).

Body (optional): {"max_results": 1..200}; default = settings.daily_new_leads_target.
→ 202 {"run_id": "<uuid>"}; poll GET /api/v1/runs/{run_id} (P0-3) for progress and the totals.
Errors: 400 onboarding_incomplete, 400 no_active_icp, 409 sourcing_already_running, 503 queue_unavailable.
"""

import logging
from typing import Literal

from fastapi import APIRouter, Body, Depends
from pydantic import BaseModel, Field
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.security import CurrentUser, get_current_user
from app.db import get_session
from app.services import setup_kickoff

logger = logging.getLogger("app.api.runs_trigger")

router = APIRouter(prefix="/runs", tags=["runs"])


class SourcingIn(BaseModel):
    max_results: int | None = Field(default=None, ge=1, le=200)
    mode: Literal["live", "sandbox"] = "live"


class RunStartedOut(BaseModel):
    run_id: str


@router.post("/sourcing", response_model=RunStartedOut, status_code=202)
async def start_sourcing(
    body: SourcingIn | None = Body(default=None),
    user: CurrentUser = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
) -> RunStartedOut:
    run_id = await setup_kickoff.queue_sourcing(
        session,
        user.tenant_id,
        trigger="manual",
        max_results=body.max_results if body else None,
        mode=body.mode if body else "live",
    )
    return RunStartedOut(run_id=str(run_id))
