"""NEXUS platform admin accounts (platform_admin / super_admin), shared by the API and `app.cli.create_admin`.

Admins live in one "NEXUS Platform" workspace (created on first use), never in a customer's workspace.
Passwords are stored only as hashes; a temporary password is returned once to whoever created or reset it.
"""

import secrets

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.security import hash_password
from app.core.tenancy import get_settings_for
from app.models.tenants import ADMIN_ROLES, Tenant, User

PLATFORM_WORKSPACE = "NEXUS Platform"
MIN_PASSWORD_LENGTH = 12


def temporary_password() -> str:
    return secrets.token_urlsafe(12)  # 16 characters


async def platform_tenant(session: AsyncSession) -> Tenant:
    """The NEXUS Platform workspace that holds every admin (created with the agent off on first use)."""
    tenant = await session.scalar(select(Tenant).where(Tenant.name == PLATFORM_WORKSPACE))
    if tenant is None:
        tenant = Tenant(name=PLATFORM_WORKSPACE)
        session.add(tenant)
        await session.flush()
        biz = await get_settings_for(session, tenant.id)
        biz.company_name = PLATFORM_WORKSPACE
        biz.onboarding_completed = True
        biz.agent_enabled = False
    return tenant


class CustomerEmailError(ValueError):
    """The email already belongs to a customer account."""


async def upsert_admin(
    session: AsyncSession, *, email: str, role: str, full_name: str, password: str
) -> tuple[User, bool]:
    """Create the admin, or reset an existing admin's password, role and name. Returns (user, created)."""
    if role not in ADMIN_ROLES:
        raise ValueError(f"not an admin role: {role}")
    email = email.strip().lower()
    tenant = await platform_tenant(session)
    user = await session.scalar(select(User).where(User.email == email))
    created = user is None
    if user is None:
        user = User(tenant_id=tenant.id, email=email, password_hash="", full_name=full_name, role=role)
        session.add(user)
    elif user.role not in ADMIN_ROLES:
        raise CustomerEmailError(email)
    user.password_hash = hash_password(password)
    user.role = role
    user.full_name = full_name
    user.banned_at = None
    user.banned_reason = None
    await session.flush()
    return user, created
