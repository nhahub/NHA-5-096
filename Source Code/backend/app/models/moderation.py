"""Platform moderation (CONTRACTS section 3): abuse flags and the moderation audit log.

Only platform admins (`platform_admin`, `super_admin`) read these tables, through /admin/moderation. Tenant
users never see them, so a flag stays even after the customer deletes the lead it was raised on (`lead_id` has
no foreign key, and `lead_name` keeps a copy of the name).
"""

import uuid
from datetime import datetime
from typing import Any

from sqlalchemy import DateTime, Index, Text, text
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base, TenantMixin, TimestampMixin, UUIDPkMixin
from app.models.enums import enum_check

ABUSE_SOURCES = ("lead_create", "simulated_reply", "support_chat")
ABUSE_CATEGORIES = ("prompt_injection", "price_manipulation", "malicious_link", "deception")
ABUSE_SEVERITIES = ("low", "medium", "high")
ABUSE_STATUSES = ("open", "dismissed", "actioned")
MODERATION_ACTIONS = (
    "warn",
    "ban",
    "unban",
    "suspend_tenant",
    "unsuspend_tenant",
    "dismiss",
    # admin accounts (/admin/admins, Super Admin only)
    "admin_created",
    "admin_password_reset",
    "admin_disabled",
    "admin_enabled",
)


class AbuseFlag(UUIDPkMixin, TimestampMixin, TenantMixin, Base):
    """Something a customer typed that tried to misuse the AI (found by app.services.abuse)."""

    __tablename__ = "abuse_flags"
    __table_args__ = (
        enum_check("source", ABUSE_SOURCES),
        enum_check("severity", ABUSE_SEVERITIES),
        enum_check("status", ABUSE_STATUSES),
        Index("ix_abuse_flags_status_created_at", "status", "created_at"),
    )

    user_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True), nullable=True, index=True)
    lead_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True), nullable=True)
    lead_name: Mapped[str | None] = mapped_column(Text, nullable=True)
    source: Mapped[str] = mapped_column(Text, nullable=False)
    categories: Mapped[list[str]] = mapped_column(JSONB, nullable=False, server_default=text("'[]'::jsonb"))
    severity: Mapped[str] = mapped_column(Text, nullable=False)
    excerpt: Mapped[str] = mapped_column(Text, nullable=False)  # what the user typed, capped at 1000 chars
    details: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False, server_default=text("'{}'::jsonb"))
    status: Mapped[str] = mapped_column(Text, nullable=False, server_default="open")
    reviewed_by_user_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True), nullable=True)
    reviewed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class ModerationAction(UUIDPkMixin, TimestampMixin, TenantMixin, Base):
    """Audit log: one row per admin action (warn, ban, unban, suspend, dismiss); `tenant_id` = the target."""

    __tablename__ = "moderation_actions"
    __table_args__ = (enum_check("action", MODERATION_ACTIONS),)

    actor_user_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), nullable=False)
    actor_role: Mapped[str] = mapped_column(Text, nullable=False)
    target_user_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True), nullable=True, index=True)
    flag_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True), nullable=True)
    action: Mapped[str] = mapped_column(Text, nullable=False)
    message: Mapped[str] = mapped_column(Text, nullable=False, server_default="")
