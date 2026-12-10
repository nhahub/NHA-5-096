"""Platform moderation (CONTRACTS section 11, /admin/moderation). Platform admins only; never tenant users.

These routes read across tenants on purpose: they are the NEXUS team's view of every workspace. The role is
checked from the database (`require_admin` / `require_super_admin`), never from the token or a header.

platform_admin and super_admin:
  GET  /admin/moderation/summary                     counts for the page header
  GET  /admin/moderation/flags?status=&severity=&page=
  GET  /admin/moderation/flags/{id}                  flag + user + workspace + their other flags + history
  POST /admin/moderation/flags/{id}/dismiss          {note?}
  POST /admin/moderation/users/{id}/warn             {message, flag_id?}  in-app message to the customer
  POST /admin/moderation/users/{id}/ban              {reason, flag_id?}   blocks login and the API
super_admin only:
  POST /admin/moderation/users/{id}/unban            {reason?}
  POST /admin/moderation/tenants/{id}/suspend        {reason, flag_id?}   the whole workspace; the agent stops
  POST /admin/moderation/tenants/{id}/unsuspend      {reason?}
  GET  /admin/moderation/actions?page=               audit log of every admin action
"""

import uuid
from datetime import UTC, datetime
from typing import Any, Literal

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel, Field
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.errors import AppError
from app.core.security import CurrentUser, require_admin, require_super_admin
from app.core.tenancy import get_settings_for
from app.db import get_session
from app.models.moderation import AbuseFlag, ModerationAction
from app.models.tenants import ADMIN_ROLES, Tenant, User
from app.services.notifications import notify_owner

router = APIRouter(prefix="/admin/moderation", tags=["admin-moderation"])

WARNING_TITLE = "Message from the NEXUS team"


# ---------------------------------------------------------------------------------------------- schemas


class PersonOut(BaseModel):
    id: uuid.UUID
    email: str
    full_name: str
    role: str
    banned_at: datetime | None
    banned_reason: str | None


class WorkspaceOut(BaseModel):
    id: uuid.UUID
    name: str
    suspended_at: datetime | None
    suspended_reason: str | None


class FlagOut(BaseModel):
    id: uuid.UUID
    created_at: datetime
    source: str
    categories: list[str]
    severity: str
    status: str
    excerpt: str
    details: dict[str, Any]
    lead_id: uuid.UUID | None
    lead_name: str | None
    reviewed_at: datetime | None
    user: PersonOut | None
    workspace: WorkspaceOut


class FlagListOut(BaseModel):
    items: list[FlagOut]
    total: int
    page: int
    page_size: int


class ActionOut(BaseModel):
    id: uuid.UUID
    created_at: datetime
    action: str
    message: str
    actor_email: str | None
    actor_role: str
    target_user_id: uuid.UUID | None
    target_email: str | None
    workspace_id: uuid.UUID
    workspace_name: str | None
    flag_id: uuid.UUID | None


class FlagDetailOut(FlagOut):
    user_flag_count: int
    other_flags: list[FlagOut]
    history: list[ActionOut]


class ActionListOut(BaseModel):
    items: list[ActionOut]
    total: int
    page: int
    page_size: int


class SummaryOut(BaseModel):
    open_flags: int
    open_high: int
    banned_users: int
    suspended_workspaces: int


class NoteIn(BaseModel):
    note: str = Field(default="", max_length=1000)


class WarnIn(BaseModel):
    message: str = Field(min_length=5, max_length=2000)
    flag_id: uuid.UUID | None = None


class ReasonIn(BaseModel):
    reason: str = Field(min_length=3, max_length=1000)
    flag_id: uuid.UUID | None = None


class OptionalReasonIn(BaseModel):
    reason: str = Field(default="", max_length=1000)


class ActionResultOut(BaseModel):
    ok: bool
    action: str


# ---------------------------------------------------------------------------------------------- helpers


def _person(user: User | None) -> PersonOut | None:
    if user is None:
        return None
    return PersonOut(
        id=user.id,
        email=user.email,
        full_name=user.full_name,
        role=user.role,
        banned_at=user.banned_at,
        banned_reason=user.banned_reason,
    )


def _workspace(tenant: Tenant) -> WorkspaceOut:
    return WorkspaceOut(
        id=tenant.id,
        name=tenant.name,
        suspended_at=tenant.suspended_at,
        suspended_reason=tenant.suspended_reason,
    )


async def _flags_out(session: AsyncSession, flags: list[AbuseFlag]) -> list[FlagOut]:
    user_ids = {f.user_id for f in flags if f.user_id}
    tenant_ids = {f.tenant_id for f in flags}
    users = {u.id: u for u in (await session.scalars(select(User).where(User.id.in_(user_ids))))}
    tenants = {t.id: t for t in (await session.scalars(select(Tenant).where(Tenant.id.in_(tenant_ids))))}
    return [
        FlagOut(
            id=f.id,
            created_at=f.created_at,
            source=f.source,
            categories=list(f.categories),
            severity=f.severity,
            status=f.status,
            excerpt=f.excerpt,
            details=f.details,
            lead_id=f.lead_id,
            lead_name=f.lead_name,
            reviewed_at=f.reviewed_at,
            user=_person(users.get(f.user_id) if f.user_id else None),
            workspace=_workspace(tenants[f.tenant_id]),
        )
        for f in flags
    ]


async def _actions_out(session: AsyncSession, rows: list[ModerationAction]) -> list[ActionOut]:
    ids = {r.actor_user_id for r in rows} | {r.target_user_id for r in rows if r.target_user_id}
    email_rows = (await session.execute(select(User.id, User.email).where(User.id.in_(ids)))).all()
    emails = {user_id: email for user_id, email in email_rows}
    tenant_ids = {r.tenant_id for r in rows}
    name_rows = (await session.execute(select(Tenant.id, Tenant.name).where(Tenant.id.in_(tenant_ids)))).all()
    names = {tenant_id: name for tenant_id, name in name_rows}
    return [
        ActionOut(
            id=r.id,
            created_at=r.created_at,
            action=r.action,
            message=r.message,
            actor_email=emails.get(r.actor_user_id),
            actor_role=r.actor_role,
            target_user_id=r.target_user_id,
            target_email=emails.get(r.target_user_id) if r.target_user_id else None,
            workspace_id=r.tenant_id,
            workspace_name=names.get(r.tenant_id),
            flag_id=r.flag_id,
        )
        for r in rows
    ]


async def _flag(session: AsyncSession, flag_id: uuid.UUID) -> AbuseFlag:
    flag = await session.get(AbuseFlag, flag_id)
    if flag is None:
        raise AppError("not_found", "Flag not found.", status_code=404)
    return flag


async def _customer(session: AsyncSession, user_id: uuid.UUID) -> User:
    user = await session.get(User, user_id)
    if user is None:
        raise AppError("not_found", "User not found.", status_code=404)
    if user.role in ADMIN_ROLES:
        raise AppError("forbidden", "Platform admins cannot be moderated here.", status_code=403)
    return user


async def _log(
    session: AsyncSession,
    admin: CurrentUser,
    *,
    action: str,
    tenant_id: uuid.UUID,
    target_user_id: uuid.UUID | None = None,
    flag_id: uuid.UUID | None = None,
    message: str = "",
) -> None:
    session.add(
        ModerationAction(
            tenant_id=tenant_id,
            actor_user_id=admin.user_id,
            actor_role=admin.role,
            target_user_id=target_user_id,
            flag_id=flag_id,
            action=action,
            message=message,
        )
    )
    if flag_id is not None:
        flag = await session.get(AbuseFlag, flag_id)
        if flag is not None and flag.tenant_id == tenant_id:
            flag.status = "dismissed" if action == "dismiss" else "actioned"
            flag.reviewed_by_user_id = admin.user_id
            flag.reviewed_at = datetime.now(UTC)


# ---------------------------------------------------------------------------------------------- reading


@router.get("/summary", response_model=SummaryOut)
async def summary(
    _: CurrentUser = Depends(require_admin), session: AsyncSession = Depends(get_session)
) -> SummaryOut:
    open_count = select(func.count()).select_from(AbuseFlag).where(AbuseFlag.status == "open")
    return SummaryOut(
        open_flags=await session.scalar(open_count) or 0,
        open_high=await session.scalar(open_count.where(AbuseFlag.severity == "high")) or 0,
        banned_users=await session.scalar(
            select(func.count()).select_from(User).where(User.banned_at.is_not(None))
        )
        or 0,
        suspended_workspaces=await session.scalar(
            select(func.count()).select_from(Tenant).where(Tenant.suspended_at.is_not(None))
        )
        or 0,
    )


@router.get("/flags", response_model=FlagListOut)
async def list_flags(
    status: Literal["open", "dismissed", "actioned", "all"] = "open",
    severity: Literal["low", "medium", "high"] | None = None,
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=25, ge=1, le=100),
    _: CurrentUser = Depends(require_admin),
    session: AsyncSession = Depends(get_session),
) -> FlagListOut:
    stmt = select(AbuseFlag)
    if status != "all":
        stmt = stmt.where(AbuseFlag.status == status)
    if severity is not None:
        stmt = stmt.where(AbuseFlag.severity == severity)
    total = await session.scalar(select(func.count()).select_from(stmt.subquery())) or 0
    rows = list(
        await session.scalars(
            stmt.order_by(AbuseFlag.created_at.desc()).offset((page - 1) * page_size).limit(page_size)
        )
    )
    return FlagListOut(items=await _flags_out(session, rows), total=total, page=page, page_size=page_size)


@router.get("/flags/{flag_id}", response_model=FlagDetailOut)
async def get_flag(
    flag_id: uuid.UUID,
    _: CurrentUser = Depends(require_admin),
    session: AsyncSession = Depends(get_session),
) -> FlagDetailOut:
    flag = await _flag(session, flag_id)
    [out] = await _flags_out(session, [flag])
    same_user = AbuseFlag.user_id == flag.user_id if flag.user_id else AbuseFlag.tenant_id == flag.tenant_id
    others = list(
        await session.scalars(
            select(AbuseFlag)
            .where(same_user, AbuseFlag.id != flag.id)
            .order_by(AbuseFlag.created_at.desc())
            .limit(20)
        )
    )
    count = await session.scalar(select(func.count()).select_from(AbuseFlag).where(same_user)) or 0
    history_filter = (
        ModerationAction.target_user_id == flag.user_id
        if flag.user_id
        else ModerationAction.tenant_id == flag.tenant_id
    )
    history = list(
        await session.scalars(
            select(ModerationAction)
            .where(history_filter)
            .order_by(ModerationAction.created_at.desc())
            .limit(50)
        )
    )
    return FlagDetailOut(
        **out.model_dump(),
        user_flag_count=count,
        other_flags=await _flags_out(session, others),
        history=await _actions_out(session, history),
    )


@router.get("/actions", response_model=ActionListOut)
async def list_actions(
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=50, ge=1, le=200),
    _: CurrentUser = Depends(require_super_admin),
    session: AsyncSession = Depends(get_session),
) -> ActionListOut:
    total = await session.scalar(select(func.count()).select_from(ModerationAction)) or 0
    rows = list(
        await session.scalars(
            select(ModerationAction)
            .order_by(ModerationAction.created_at.desc())
            .offset((page - 1) * page_size)
            .limit(page_size)
        )
    )
    return ActionListOut(items=await _actions_out(session, rows), total=total, page=page, page_size=page_size)


# ---------------------------------------------------------------------------------------------- actions


@router.post("/flags/{flag_id}/dismiss", response_model=ActionResultOut)
async def dismiss_flag(
    flag_id: uuid.UUID,
    body: NoteIn,
    admin: CurrentUser = Depends(require_admin),
    session: AsyncSession = Depends(get_session),
) -> ActionResultOut:
    flag = await _flag(session, flag_id)
    await _log(
        session,
        admin,
        action="dismiss",
        tenant_id=flag.tenant_id,
        target_user_id=flag.user_id,
        flag_id=flag.id,
        message=body.note,
    )
    await session.commit()
    return ActionResultOut(ok=True, action="dismiss")


@router.post("/users/{user_id}/warn", response_model=ActionResultOut)
async def warn_user(
    user_id: uuid.UUID,
    body: WarnIn,
    admin: CurrentUser = Depends(require_admin),
    session: AsyncSession = Depends(get_session),
) -> ActionResultOut:
    user = await _customer(session, user_id)
    # In-app only: it appears in the bell of the customer's workspace.
    await notify_owner(
        session, tenant_id=user.tenant_id, kind="admin_message", title=WARNING_TITLE, body=body.message
    )
    await _log(
        session,
        admin,
        action="warn",
        tenant_id=user.tenant_id,
        target_user_id=user.id,
        flag_id=body.flag_id,
        message=body.message,
    )
    await session.commit()
    return ActionResultOut(ok=True, action="warn")


@router.post("/users/{user_id}/ban", response_model=ActionResultOut)
async def ban_user(
    user_id: uuid.UUID,
    body: ReasonIn,
    admin: CurrentUser = Depends(require_admin),
    session: AsyncSession = Depends(get_session),
) -> ActionResultOut:
    user = await _customer(session, user_id)
    if user.banned_at is not None:
        raise AppError("already_banned", "This user is already banned.", status_code=409)
    user.banned_at = datetime.now(UTC)
    user.banned_reason = body.reason
    await _log(
        session,
        admin,
        action="ban",
        tenant_id=user.tenant_id,
        target_user_id=user.id,
        flag_id=body.flag_id,
        message=body.reason,
    )
    await session.commit()
    return ActionResultOut(ok=True, action="ban")


@router.post("/users/{user_id}/unban", response_model=ActionResultOut)
async def unban_user(
    user_id: uuid.UUID,
    body: OptionalReasonIn,
    admin: CurrentUser = Depends(require_super_admin),
    session: AsyncSession = Depends(get_session),
) -> ActionResultOut:
    user = await _customer(session, user_id)
    if user.banned_at is None:
        raise AppError("not_banned", "This user is not banned.", status_code=409)
    user.banned_at = None
    user.banned_reason = None
    await _log(
        session, admin, action="unban", tenant_id=user.tenant_id, target_user_id=user.id, message=body.reason
    )
    await session.commit()
    return ActionResultOut(ok=True, action="unban")


async def _customer_tenant(session: AsyncSession, tenant_id: uuid.UUID) -> Tenant:
    tenant = await session.get(Tenant, tenant_id)
    if tenant is None:
        raise AppError("not_found", "Workspace not found.", status_code=404)
    has_admins = await session.scalar(
        select(func.count()).select_from(User).where(User.tenant_id == tenant.id, User.role.in_(ADMIN_ROLES))
    )
    if has_admins:
        raise AppError("forbidden", "The NEXUS platform workspace cannot be suspended.", status_code=403)
    return tenant


@router.post("/tenants/{tenant_id}/suspend", response_model=ActionResultOut)
async def suspend_tenant(
    tenant_id: uuid.UUID,
    body: ReasonIn,
    admin: CurrentUser = Depends(require_super_admin),
    session: AsyncSession = Depends(get_session),
) -> ActionResultOut:
    tenant = await _customer_tenant(session, tenant_id)
    if tenant.suspended_at is not None:
        raise AppError("already_suspended", "This workspace is already suspended.", status_code=409)
    tenant.suspended_at = datetime.now(UTC)
    tenant.suspended_reason = body.reason
    # Stop the AI agent too: no outreach or replies run for a suspended workspace.
    (await get_settings_for(session, tenant.id)).agent_enabled = False
    await _log(
        session,
        admin,
        action="suspend_tenant",
        tenant_id=tenant.id,
        flag_id=body.flag_id,
        message=body.reason,
    )
    await session.commit()
    return ActionResultOut(ok=True, action="suspend_tenant")


@router.post("/tenants/{tenant_id}/unsuspend", response_model=ActionResultOut)
async def unsuspend_tenant(
    tenant_id: uuid.UUID,
    body: OptionalReasonIn,
    admin: CurrentUser = Depends(require_super_admin),
    session: AsyncSession = Depends(get_session),
) -> ActionResultOut:
    tenant = await _customer_tenant(session, tenant_id)
    if tenant.suspended_at is None:
        raise AppError("not_suspended", "This workspace is not suspended.", status_code=409)
    tenant.suspended_at = None
    tenant.suspended_reason = None
    # The owner switches the agent back on themselves in Settings.
    await _log(session, admin, action="unsuspend_tenant", tenant_id=tenant.id, message=body.reason)
    await session.commit()
    return ActionResultOut(ok=True, action="unsuspend_tenant")
