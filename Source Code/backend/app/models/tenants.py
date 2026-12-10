"""Tenants and their business settings (CONTRACTS section 3).

Stand-in written in P0-3/P1-3, before P0-2 landed: `tenants` (needed by the run tables) and
`business_settings` (needed by the ICP builder), column by column from the contract.
P0-2 owns this file and added `users` (migration 0006).
"""

import uuid
from datetime import datetime, time
from typing import Any

from sqlalchemy import (
    BigInteger,
    Boolean,
    CheckConstraint,
    DateTime,
    ForeignKey,
    Integer,
    Numeric,
    Text,
    Time,
    UniqueConstraint,
    text,
)
from sqlalchemy.dialects.postgresql import ARRAY, JSONB, UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base, TenantMixin, TimestampMixin, UUIDPkMixin
from app.models.enums import AutonomyMode, FirstTouchMode, enum_check

DEFAULT_SEQUENCE_STEPS_SQL = (
    '\'[{"day_offset": 0, "purpose": "first_touch", "template": "intro"}, '
    '{"day_offset": 3, "purpose": "followup", "template": "followup"}]\'::jsonb'
)


class Tenant(UUIDPkMixin, TimestampMixin, Base):
    __tablename__ = "tenants"

    name: Mapped[str] = mapped_column(Text, nullable=False)
    plan_slug: Mapped[str] = mapped_column(Text, nullable=False, server_default="whatsapp-text-workspace")
    # Set by a super admin (moderation): every user of the workspace is blocked and the agent stops.
    suspended_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    suspended_reason: Mapped[str | None] = mapped_column(Text, nullable=True)


# platform_admin / super_admin are NEXUS staff (migration 0009); they live in the "NEXUS Platform" tenant.
USER_ROLES = ("owner", "member", "platform_admin", "super_admin")
ADMIN_ROLES = ("platform_admin", "super_admin")


class User(UUIDPkMixin, TimestampMixin, TenantMixin, Base):
    """A login. `email` is globally unique and always stored lowercase; `password_hash` is argon2 (P0-4)."""

    __tablename__ = "users"
    __table_args__ = (
        enum_check("role", USER_ROLES),
        CheckConstraint("email = lower(email)", name="email_lowercase"),
    )

    email: Mapped[str] = mapped_column(Text, nullable=False, unique=True)
    password_hash: Mapped[str] = mapped_column(Text, nullable=False)
    full_name: Mapped[str] = mapped_column(Text, nullable=False, server_default="")
    first_name: Mapped[str] = mapped_column(Text, nullable=False, server_default="")
    last_name: Mapped[str] = mapped_column(Text, nullable=False, server_default="")
    phone: Mapped[str] = mapped_column(Text, nullable=False, server_default="")
    avatar_url: Mapped[str | None] = mapped_column(Text, nullable=True)
    connected_emails: Mapped[list[dict[str, Any]]] = mapped_column(
        JSONB, nullable=False, server_default=text("'[]'::jsonb")
    )
    mfa_enabled: Mapped[bool] = mapped_column(Boolean, nullable=False, server_default=text("false"))
    role: Mapped[str] = mapped_column(Text, nullable=False, server_default="owner")
    # Set by a platform admin (moderation): the user cannot log in or call the API.
    banned_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    banned_reason: Mapped[str | None] = mapped_column(Text, nullable=True)
    last_login_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class DbBackup(UUIDPkMixin, Base):
    """Database backup records (7-day server retention, 6-month Google Drive retention)."""

    __tablename__ = "db_backups"
    __table_args__ = (enum_check("status", ("completed", "failed", "issue_flagged")),)

    created_by_user_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True), nullable=True)
    status: Mapped[str] = mapped_column(Text, nullable=False, server_default="completed")
    size_bytes: Mapped[int] = mapped_column(BigInteger, nullable=False, server_default="0")
    server_path: Mapped[str] = mapped_column(Text, nullable=False, server_default="")
    drive_synced: Mapped[bool] = mapped_column(Boolean, nullable=False, server_default=text("false"))
    drive_folder_name: Mapped[str] = mapped_column(Text, nullable=False, server_default="NEXUS-Backups")
    issue_note: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=text("now()")
    )


class WorkspaceMembership(UUIDPkMixin, TimestampMixin, Base):
    """Links a customer user to one or more business workspaces, each with its own role & billing."""

    __tablename__ = "workspace_memberships"
    __table_args__ = (
        UniqueConstraint("user_id", "tenant_id", name="uq_workspace_membership_user_tenant"),
        enum_check("role", ("owner", "member")),
    )

    user_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True
    )
    tenant_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("tenants.id", ondelete="CASCADE"), nullable=False, index=True
    )
    role: Mapped[str] = mapped_column(Text, nullable=False, server_default="owner")


class UserDevice(UUIDPkMixin, Base):
    """Tracks devices / browser sessions that signed in to an account."""

    __tablename__ = "user_devices"

    user_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True
    )
    device_name: Mapped[str] = mapped_column(Text, nullable=False, server_default="Web Browser")
    user_agent: Mapped[str] = mapped_column(Text, nullable=False, server_default="")
    ip_address: Mapped[str] = mapped_column(Text, nullable=False, server_default="")
    last_seen_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=text("now()")
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=text("now()")
    )


class SubscriptionPlan(UUIDPkMixin, TimestampMixin, Base):
    """Subscription plans managed by Super Admin (pricing, discounts, category, scope, agent mode)."""

    __tablename__ = "subscription_plans"
    __table_args__ = (
        enum_check("category", ("whatsapp", "omnichannel", "telegram")),
        enum_check("scope", ("per_workspace", "all_workspaces")),
        enum_check("agent_mode", ("text_only", "text_voice")),
    )

    slug: Mapped[str] = mapped_column(Text, nullable=False, unique=True)
    name: Mapped[str] = mapped_column(Text, nullable=False)
    category: Mapped[str] = mapped_column(Text, nullable=False, server_default="whatsapp")
    scope: Mapped[str] = mapped_column(Text, nullable=False, server_default="per_workspace")
    agent_mode: Mapped[str] = mapped_column(Text, nullable=False, server_default="text_only")
    price_usd: Mapped[Any] = mapped_column(Numeric(10, 2), nullable=False, server_default="0")
    discount_percent: Mapped[int] = mapped_column(Integer, nullable=False, server_default="0")
    contact_sales: Mapped[bool] = mapped_column(Boolean, nullable=False, server_default=text("false"))
    description: Mapped[str] = mapped_column(Text, nullable=False, server_default="")
    features: Mapped[list[str]] = mapped_column(JSONB, nullable=False, server_default=text("'[]'::jsonb"))
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, server_default=text("true"))
    sort_order: Mapped[int] = mapped_column(Integer, nullable=False, server_default="0")


class BusinessSettings(UUIDPkMixin, TimestampMixin, Base):
    __tablename__ = "business_settings"
    __table_args__ = (
        enum_check("tone", ("friendly", "formal")),
        enum_check("autonomy_mode", AutonomyMode),
        enum_check("first_touch_mode", FirstTouchMode),
    )

    # One row per tenant, so a unique tenant_id instead of the TenantMixin's plain index.
    tenant_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("tenants.id", ondelete="CASCADE"), nullable=False, unique=True
    )
    company_name: Mapped[str] = mapped_column(Text, nullable=False, server_default="")
    website: Mapped[str | None] = mapped_column(Text, nullable=True)
    description: Mapped[str] = mapped_column(Text, nullable=False, server_default="")
    ideal_customer_text: Mapped[str] = mapped_column(Text, nullable=False, server_default="")
    # [{name, description, price_range, min_order}]
    products: Mapped[list[dict[str, Any]]] = mapped_column(
        JSONB, nullable=False, server_default=text("'[]'::jsonb")
    )
    # [{governorate, cities: [...]}]
    target_regions: Mapped[list[dict[str, Any]]] = mapped_column(
        JSONB, nullable=False, server_default=text("'[]'::jsonb")
    )
    language: Mapped[str] = mapped_column(Text, nullable=False, server_default="ar-EG")
    tone: Mapped[str] = mapped_column(Text, nullable=False, server_default="friendly")
    allowed_offers: Mapped[str] = mapped_column(Text, nullable=False, server_default="")
    max_discount_percent: Mapped[int] = mapped_column(Integer, nullable=False, server_default="0")
    autonomy_mode: Mapped[str] = mapped_column(
        Text, nullable=False, server_default=AutonomyMode.APPROVE_ALL.value
    )
    first_touch_mode: Mapped[str] = mapped_column(
        Text, nullable=False, server_default=FirstTouchMode.ASSISTED.value
    )
    agent_enabled: Mapped[bool] = mapped_column(Boolean, nullable=False, server_default=text("false"))
    daily_new_leads_target: Mapped[int] = mapped_column(Integer, nullable=False, server_default="30")
    daily_send_cap: Mapped[int] = mapped_column(Integer, nullable=False, server_default="20")
    quiet_hours_start: Mapped[time] = mapped_column(Time, nullable=False, server_default=text("'10:00'"))
    quiet_hours_end: Mapped[time] = mapped_column(Time, nullable=False, server_default=text("'20:00'"))
    # Python weekday() numbering, Mon=0 ... Sun=6; default Saturday-Thursday
    working_days: Mapped[list[int]] = mapped_column(
        ARRAY(Integer), nullable=False, server_default=text("'{0,1,2,3,5,6}'")
    )
    score_threshold: Mapped[int] = mapped_column(Integer, nullable=False, server_default="6")
    sequence_steps: Mapped[list[dict[str, Any]]] = mapped_column(
        JSONB, nullable=False, server_default=text(DEFAULT_SEQUENCE_STEPS_SQL)
    )
    demo_mode: Mapped[bool] = mapped_column(Boolean, nullable=False, server_default=text("false"))
    demo_whitelist: Mapped[list[str]] = mapped_column(
        JSONB, nullable=False, server_default=text("'[]'::jsonb")
    )
    onboarding_completed: Mapped[bool] = mapped_column(Boolean, nullable=False, server_default=text("false"))
