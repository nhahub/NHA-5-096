"""Customer support tickets (CONTRACTS section 3, support).

A ticket belongs to a customer workspace (`tenant_id`); every user of that workspace sees it. Platform admins
(`platform_admin`, `super_admin`) read and answer tickets from every workspace through /admin/support.
Message bodies are plain text typed by people: they are shown as text and never sent to an LLM.
"""

import uuid
from datetime import datetime

from sqlalchemy import BigInteger, DateTime, ForeignKey, Identity, Index, Text
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base, TenantMixin, TimestampMixin, UUIDPkMixin
from app.models.enums import enum_check

TICKET_CATEGORIES = ("whatsapp", "leads", "agent", "account", "bug", "other")
TICKET_PRIORITIES = ("low", "normal", "high", "urgent")
TICKET_STATUSES = ("open", "in_progress", "waiting_customer", "resolved", "closed")
TICKET_DONE_STATUSES = ("resolved", "closed")
MESSAGE_SIDES = ("customer", "admin")


class SupportTicket(UUIDPkMixin, TimestampMixin, TenantMixin, Base):
    __tablename__ = "support_tickets"
    __table_args__ = (
        enum_check("category", TICKET_CATEGORIES),
        enum_check("priority", TICKET_PRIORITIES),
        enum_check("status", TICKET_STATUSES),
        enum_check("last_message_by", MESSAGE_SIDES),
        Index("ix_support_tickets_status_last_message_at", "status", "last_message_at"),
    )

    number: Mapped[int] = mapped_column(BigInteger, Identity(always=True), nullable=False, unique=True)
    created_by_user_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), nullable=False)
    subject: Mapped[str] = mapped_column(Text, nullable=False)
    category: Mapped[str] = mapped_column(Text, nullable=False, server_default="other")
    priority: Mapped[str] = mapped_column(Text, nullable=False, server_default="normal")
    status: Mapped[str] = mapped_column(Text, nullable=False, server_default="open")
    assigned_admin_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True), nullable=True)
    last_message_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    last_message_by: Mapped[str] = mapped_column(Text, nullable=False, server_default="customer")
    customer_read_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    closed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class SupportMessage(UUIDPkMixin, TimestampMixin, TenantMixin, Base):
    __tablename__ = "support_messages"
    __table_args__ = (enum_check("author_side", MESSAGE_SIDES),)

    ticket_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("support_tickets.id", ondelete="CASCADE"), nullable=False, index=True
    )
    author_user_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), nullable=False)
    author_side: Mapped[str] = mapped_column(Text, nullable=False)
    body: Mapped[str] = mapped_column(Text, nullable=False)
