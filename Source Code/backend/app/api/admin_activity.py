"""Admin & Super Admin API for platform-wide Agent Activity (runs, token usage, traces)."""

import uuid
from datetime import datetime
from typing import Any

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.errors import NotFoundError
from app.core.security import require_admin
from app.db import get_session
from app.models.enums import AgentRunKind, AgentRunStatus
from app.models.runs import AgentRun, AgentStep
from app.models.tenants import Tenant

router = APIRouter(prefix="/admin/activity", tags=["admin-activity"])


class AdminRunOut(BaseModel):
    id: uuid.UUID
    tenant_id: uuid.UUID
    workspace_name: str
    kind: str
    status: str
    trigger: str
    error: str | None
    created_at: datetime
    started_at: datetime | None
    finished_at: datetime | None
    duration_ms: int | None
    total_input_tokens: int
    total_output_tokens: int
    total_cost_usd: float

    @classmethod
    def of(cls, run: AgentRun, workspace_name: str) -> "AdminRunOut":
        duration = None
        if run.started_at and run.finished_at:
            duration = int((run.finished_at - run.started_at).total_seconds() * 1000)
        return cls(
            id=run.id,
            tenant_id=run.tenant_id,
            workspace_name=workspace_name,
            kind=run.kind,
            status=run.status,
            trigger=run.trigger,
            error=run.error,
            created_at=run.created_at,
            started_at=run.started_at,
            finished_at=run.finished_at,
            duration_ms=duration,
            total_input_tokens=run.total_input_tokens,
            total_output_tokens=run.total_output_tokens,
            total_cost_usd=float(run.total_cost_usd),
        )


class AdminStepOut(BaseModel):
    id: uuid.UUID
    seq: int
    step_type: str
    name: str
    input: Any
    output: Any
    model: str | None
    input_tokens: int
    output_tokens: int
    cache_read_tokens: int
    cost_usd: float
    latency_ms: int
    lead_id: uuid.UUID | None
    created_at: datetime


class AdminRunDetailOut(AdminRunOut):
    input: dict[str, Any]
    output_summary: dict[str, Any] | None
    steps: list[AdminStepOut]


class AdminRunListOut(BaseModel):
    items: list[AdminRunOut]
    total: int


@router.get("", response_model=AdminRunListOut, dependencies=[Depends(require_admin)])
async def list_admin_activity(
    kind: AgentRunKind | None = None,
    status: AgentRunStatus | None = None,
    tenant_id: uuid.UUID | None = None,
    page: int = Query(1, ge=1),
    page_size: int = Query(25, ge=1, le=100),
    session: AsyncSession = Depends(get_session),
) -> AdminRunListOut:
    filters = []
    if kind is not None:
        filters.append(AgentRun.kind == kind.value)
    if status is not None:
        filters.append(AgentRun.status == status.value)
    if tenant_id is not None:
        filters.append(AgentRun.tenant_id == tenant_id)

    total = (await session.execute(select(func.count()).select_from(AgentRun).where(*filters))).scalar_one()
    rows = (
        await session.execute(
            select(AgentRun, Tenant.name)
            .join(Tenant, Tenant.id == AgentRun.tenant_id)
            .where(*filters)
            .order_by(AgentRun.created_at.desc())
            .offset((page - 1) * page_size)
            .limit(page_size)
        )
    ).all()
    return AdminRunListOut(
        items=[AdminRunOut.of(run, ws_name) for run, ws_name in rows],
        total=int(total),
    )


@router.get("/{run_id}", response_model=AdminRunDetailOut, dependencies=[Depends(require_admin)])
async def get_admin_activity_detail(
    run_id: uuid.UUID,
    session: AsyncSession = Depends(get_session),
) -> AdminRunDetailOut:
    row = (
        await session.execute(
            select(AgentRun, Tenant.name)
            .join(Tenant, Tenant.id == AgentRun.tenant_id)
            .where(AgentRun.id == run_id)
        )
    ).first()
    if row is None:
        raise NotFoundError("Run")
    run, ws_name = row

    steps = (
        (
            await session.execute(
                select(AgentStep).where(AgentStep.run_id == run_id).order_by(AgentStep.seq.asc())
            )
        )
        .scalars()
        .all()
    )

    base = AdminRunOut.of(run, ws_name)
    return AdminRunDetailOut(
        **base.model_dump(),
        input=run.input or {},
        output_summary=run.output_summary,
        steps=[
            AdminStepOut(
                id=s.id,
                seq=s.seq,
                step_type=s.step_type,
                name=s.name,
                input=s.input,
                output=s.output,
                model=s.model,
                input_tokens=s.input_tokens,
                output_tokens=s.output_tokens,
                cache_read_tokens=s.cache_read_tokens,
                cost_usd=float(s.cost_usd),
                latency_ms=s.latency_ms,
                lead_id=s.lead_id,
                created_at=s.created_at,
            )
            for s in steps
        ],
    )
