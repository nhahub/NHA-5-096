"""CRM routes (P4-1, CONTRACTS section 11). The list and /leads/stats belong to P2-4 (app/api/leads.py, D).

POST  /api/v1/leads                      add a lead by hand (leads-crud); 409 duplicate_lead; its first
                                         message is then written for approval (job_outreach_lead_added)
DELETE /api/v1/leads/{id}                hide a lead (soft delete, leads-crud); 204
POST  /api/v1/leads/bulk-delete         {lead_ids | select_all + filters} hide many leads → {deleted}
POST  /api/v1/leads/bulk-status         {lead_ids | select_all + filters, status} → {updated, ...}
GET   /api/v1/leads/export.xlsx          Excel export (same filters as the list)
GET   /api/v1/leads/{id}                 lead + contacts + messages + history + notes + outcome
PATCH /api/v1/leads/{id}                 {status?, agent_paused?}
POST  /api/v1/leads/{id}/notes           {body}
POST  /api/v1/leads/{id}/outcome         {outcome: won|lost, value_egp?, reason?}
POST  /api/v1/leads/{id}/contacts        {type, value}
POST  /api/v1/leads/{id}/messages        {body}  manual message; assisted + wa_link outside the 24h window
"""

import uuid
from datetime import UTC, datetime

from fastapi import APIRouter, Depends, Response
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.leads import _build_filters
from app.core.security import CurrentUser, get_current_user
from app.db import get_session
from app.models.enums import LeadStatus
from app.models.leads import Lead
from app.schemas.leads import LeadCreateIn, LeadSummaryOut
from app.services import abuse, crm, outreach

router = APIRouter(prefix="/leads", tags=["crm"])

XLSX = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"


@router.post("", response_model=LeadSummaryOut, status_code=201)
async def create_lead(
    data: LeadCreateIn,
    user: CurrentUser = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
) -> LeadSummaryOut:
    lead = await crm.create_lead(session, user.tenant_id, data)
    out = LeadSummaryOut.from_lead(lead)
    flag = await abuse.record(
        session,
        tenant_id=user.tenant_id,
        user_id=user.user_id,
        source="lead_create",
        fields={
            "name": data.name,
            "category": data.category,
            "address": data.address,
            "city": data.city,
            "governorate": data.governorate,
            "website": data.website,
        },
        lead_id=out.id,
        lead_name=out.name,
    )
    if flag is not None:
        await session.commit()
    await outreach.request_lead_added(user.tenant_id, lead.id, user.user_id)  # first message, for approval
    return out


class BulkStatusIn(BaseModel):
    lead_ids: list[uuid.UUID] = []
    select_all: bool = False
    status: LeadStatus
    q: str | None = None
    filter_status: LeadStatus | None = None
    min_score: int | None = None
    governorate: str | None = None


class BulkDeleteIn(BaseModel):
    lead_ids: list[uuid.UUID] = []
    select_all: bool = False
    q: str | None = None
    filter_status: LeadStatus | None = None
    min_score: int | None = None
    governorate: str | None = None


async def _selected_ids(
    session: AsyncSession,
    tenant_id: uuid.UUID,
    *,
    lead_ids: list[uuid.UUID],
    select_all: bool,
    q: str | None,
    filter_status: LeadStatus | None,
    min_score: int | None,
    governorate: str | None,
) -> list[uuid.UUID]:
    """The tenant's visible leads the owner selected: the ids given, or every lead matching the filters."""
    if select_all:
        filters = _build_filters(
            tenant_id=tenant_id,
            status=filter_status,
            min_score=min_score,
            q=q,
            governorate=governorate,
            sourcing_run_id=None,
        )
    elif lead_ids:
        filters = [Lead.tenant_id == tenant_id, Lead.deleted_at.is_(None), Lead.id.in_(lead_ids)]
    else:
        return []
    return list((await session.execute(select(Lead.id).where(*filters))).scalars())


@router.post("/bulk-status")
async def bulk_update_status(
    body: BulkStatusIn,
    user: CurrentUser = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
) -> dict[str, int]:
    """Change the status of many leads (through lead_state.transition; opted-out leads are skipped)."""
    ids = await _selected_ids(
        session,
        user.tenant_id,
        lead_ids=body.lead_ids,
        select_all=body.select_all,
        q=body.q,
        filter_status=body.filter_status,
        min_score=body.min_score,
        governorate=body.governorate,
    )
    if not ids:
        return {"updated": 0, "skipped_opted_out": 0}
    return await crm.bulk_set_status(session, user.tenant_id, user.user_id, ids, body.status)


@router.post("/bulk-delete")
async def bulk_delete_leads(
    body: BulkDeleteIn,
    user: CurrentUser = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
) -> dict[str, int]:
    """Hide many leads at once, exactly like DELETE /leads/{id} for each one."""
    ids = await _selected_ids(
        session,
        user.tenant_id,
        lead_ids=body.lead_ids,
        select_all=body.select_all,
        q=body.q,
        filter_status=body.filter_status,
        min_score=body.min_score,
        governorate=body.governorate,
    )
    hidden = await crm.hide_leads(session, user.tenant_id, ids, keep_dedupe_key=False)
    await session.commit()
    return {"deleted": len(hidden)}


@router.delete("/{lead_id}", status_code=204, response_class=Response)
async def delete_lead(
    lead_id: uuid.UUID,
    user: CurrentUser = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
) -> Response:
    await crm.delete_lead(session, user.tenant_id, lead_id)
    return Response(status_code=204)


@router.get("/export.xlsx", response_class=Response)
async def export_leads(
    status: LeadStatus | None = None,
    min_score: int | None = None,
    q: str | None = None,
    governorate: str | None = None,
    sourcing_run_id: uuid.UUID | None = None,
    user: CurrentUser = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
) -> Response:
    filters = crm.LeadFilters(
        status=status, min_score=min_score, q=q, governorate=governorate, sourcing_run_id=sourcing_run_id
    )
    content = crm.build_workbook(await crm.export_rows(session, user.tenant_id, filters))
    name = f"leads-{datetime.now(UTC):%Y%m%d}.xlsx"
    return Response(
        content, media_type=XLSX, headers={"Content-Disposition": f'attachment; filename="{name}"'}
    )


@router.get("/{lead_id}", response_model=crm.LeadDetailOut)
async def get_lead_detail(
    lead_id: uuid.UUID,
    user: CurrentUser = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
) -> crm.LeadDetailOut:
    return await crm.lead_detail(session, user.tenant_id, lead_id)


@router.patch("/{lead_id}", response_model=crm.LeadDetailOut)
async def patch_lead(
    lead_id: uuid.UUID,
    data: crm.LeadPatchIn,
    user: CurrentUser = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
) -> crm.LeadDetailOut:
    await crm.patch_lead(session, user.tenant_id, lead_id, user.user_id, data)
    return await crm.lead_detail(session, user.tenant_id, lead_id)


@router.post("/{lead_id}/notes", response_model=crm.NoteOut, status_code=201)
async def add_note(
    lead_id: uuid.UUID,
    data: crm.NoteIn,
    user: CurrentUser = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
) -> crm.NoteOut:
    return await crm.add_note(session, user.tenant_id, lead_id, user.user_id, data)


@router.post("/{lead_id}/outcome", response_model=crm.OutcomeOut, status_code=201)
async def record_outcome(
    lead_id: uuid.UUID,
    data: crm.OutcomeIn,
    user: CurrentUser = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
) -> crm.OutcomeOut:
    return await crm.record_outcome(session, user.tenant_id, lead_id, user.user_id, data)


@router.post("/{lead_id}/contacts", response_model=crm.ContactOut, status_code=201)
async def add_contact(
    lead_id: uuid.UUID,
    data: crm.ContactIn,
    user: CurrentUser = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
) -> crm.ContactOut:
    return await crm.add_contact(session, user.tenant_id, lead_id, user.user_id, data)


@router.patch("/{lead_id}/contacts/{contact_id}", response_model=crm.ContactOut)
async def update_contact(
    lead_id: uuid.UUID,
    contact_id: uuid.UUID,
    data: crm.ContactPatchIn,
    user: CurrentUser = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
) -> crm.ContactOut:
    return await crm.update_contact(session, user.tenant_id, lead_id, contact_id, data)


@router.delete("/{lead_id}/contacts/{contact_id}", status_code=204, response_class=Response)
async def delete_contact(
    lead_id: uuid.UUID,
    contact_id: uuid.UUID,
    user: CurrentUser = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
) -> Response:
    await crm.delete_contact(session, user.tenant_id, lead_id, contact_id)
    return Response(status_code=204)


@router.post("/{lead_id}/messages", response_model=crm.MessageOut, status_code=201)
async def send_message(
    lead_id: uuid.UUID,
    data: crm.ManualMessageIn,
    user: CurrentUser = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
) -> crm.MessageOut:
    return await crm.send_manual_message(session, user.tenant_id, lead_id, data)
