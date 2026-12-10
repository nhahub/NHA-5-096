"""Platform admin accounts (CONTRACTS section 11, /admin/admins). Super Admin only.

A Super Admin adds normal admins (`platform_admin`) from the Admins page, resets their password, and
disables or re-enables them. Super Admins are never created or changed here: that stays on the server
(`python -m app.cli.create_admin --role super_admin --ask-password`), so a stolen session cannot add more
of them. Every change is written to the moderation audit log (never the password).

  GET  /admin/admins                         every platform_admin and super_admin
  POST /admin/admins                         {email, full_name} -> the admin + a one-time temporary password
  POST /admin/admins/{id}/reset-password     -> a new temporary password (platform_admin only)
  POST /admin/admins/{id}/disable            {reason}  blocks login and the API (platform_admin only)
  POST /admin/admins/{id}/enable
"""

import uuid
from datetime import UTC, datetime

from fastapi import APIRouter, Depends
from pydantic import BaseModel, EmailStr, Field
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.errors import AppError
from app.core.security import CurrentUser, hash_password, require_super_admin
from app.db import get_session
from app.models.moderation import ModerationAction
from app.models.tenants import ADMIN_ROLES, User
from app.services import admins

router = APIRouter(prefix="/admin/admins", tags=["admin-admins"])


class AdminOut(BaseModel):
    id: uuid.UUID
    email: str
    full_name: str
    role: str
    created_at: datetime
    disabled_at: datetime | None
    disabled_reason: str | None
    is_you: bool


class AdminListOut(BaseModel):
    items: list[AdminOut]


class AdminCreateIn(BaseModel):
    email: EmailStr
    full_name: str = Field(min_length=2, max_length=120)


class AdminWithPasswordOut(BaseModel):
    admin: AdminOut
    temporary_password: str


class DisableIn(BaseModel):
    reason: str = Field(min_length=3, max_length=1000)


def _out(user: User, me: CurrentUser) -> AdminOut:
    return AdminOut(
        id=user.id,
        email=user.email,
        full_name=user.full_name,
        role=user.role,
        created_at=user.created_at,
        disabled_at=user.banned_at,
        disabled_reason=user.banned_reason,
        is_you=user.id == me.user_id,
    )


async def _normal_admin(session: AsyncSession, admin_id: uuid.UUID) -> User:
    user = await session.get(User, admin_id)
    if user is None or user.role not in ADMIN_ROLES:
        raise AppError("not_found", "Admin not found.", status_code=404)
    if user.role != "platform_admin":
        raise AppError(
            "forbidden", "Super Admin accounts can only be changed on the server.", status_code=403
        )
    return user


def _log(session: AsyncSession, me: CurrentUser, user: User, action: str, message: str = "") -> None:
    session.add(
        ModerationAction(
            tenant_id=user.tenant_id,
            actor_user_id=me.user_id,
            actor_role=me.role,
            target_user_id=user.id,
            action=action,
            message=message,
        )
    )


@router.get("", response_model=AdminListOut)
async def list_admins(
    me: CurrentUser = Depends(require_super_admin), session: AsyncSession = Depends(get_session)
) -> AdminListOut:
    rows = await session.scalars(select(User).where(User.role.in_(ADMIN_ROLES)).order_by(User.created_at))
    return AdminListOut(items=[_out(u, me) for u in rows])


@router.post("", response_model=AdminWithPasswordOut, status_code=201)
async def create_admin(
    body: AdminCreateIn,
    me: CurrentUser = Depends(require_super_admin),
    session: AsyncSession = Depends(get_session),
) -> AdminWithPasswordOut:
    email = str(body.email).strip().lower()
    existing = await session.scalar(select(User).where(User.email == email))
    if existing is not None:
        message = (
            "An admin with this email already exists."
            if existing.role in ADMIN_ROLES
            else "This email belongs to a customer account; use another email."
        )
        raise AppError("email_in_use", message, status_code=409)
    password = admins.temporary_password()
    user, _ = await admins.upsert_admin(
        session, email=email, role="platform_admin", full_name=body.full_name.strip(), password=password
    )
    _log(session, me, user, "admin_created")
    await session.commit()
    await session.refresh(user)
    return AdminWithPasswordOut(admin=_out(user, me), temporary_password=password)


@router.post("/{admin_id}/reset-password", response_model=AdminWithPasswordOut)
async def reset_password(
    admin_id: uuid.UUID,
    me: CurrentUser = Depends(require_super_admin),
    session: AsyncSession = Depends(get_session),
) -> AdminWithPasswordOut:
    user = await _normal_admin(session, admin_id)
    password = admins.temporary_password()
    user.password_hash = hash_password(password)
    _log(session, me, user, "admin_password_reset")
    await session.commit()
    await session.refresh(user)
    return AdminWithPasswordOut(admin=_out(user, me), temporary_password=password)


@router.post("/{admin_id}/disable", response_model=AdminOut)
async def disable_admin(
    admin_id: uuid.UUID,
    body: DisableIn,
    me: CurrentUser = Depends(require_super_admin),
    session: AsyncSession = Depends(get_session),
) -> AdminOut:
    user = await _normal_admin(session, admin_id)
    if user.banned_at is not None:
        raise AppError("already_disabled", "This admin is already disabled.", status_code=409)
    user.banned_at = datetime.now(UTC)
    user.banned_reason = body.reason
    _log(session, me, user, "admin_disabled", body.reason)
    await session.commit()
    await session.refresh(user)
    return _out(user, me)


@router.post("/{admin_id}/enable", response_model=AdminOut)
async def enable_admin(
    admin_id: uuid.UUID,
    me: CurrentUser = Depends(require_super_admin),
    session: AsyncSession = Depends(get_session),
) -> AdminOut:
    user = await _normal_admin(session, admin_id)
    if user.banned_at is None:
        raise AppError("not_disabled", "This admin is not disabled.", status_code=409)
    user.banned_at = None
    user.banned_reason = None
    _log(session, me, user, "admin_enabled")
    await session.commit()
    await session.refresh(user)
    return _out(user, me)
