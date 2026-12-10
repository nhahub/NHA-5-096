"""Billing models: platform payment gateways, customer payment methods, subscriptions, invoices, coupons."""

import uuid
from datetime import datetime
from typing import Any

from sqlalchemy import Boolean, DateTime, ForeignKey, Integer, Numeric, Text, text
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base, TimestampMixin, UUIDPkMixin
from app.models.enums import enum_check


class PaymentGatewayConfig(UUIDPkMixin, TimestampMixin, Base):
    """Platform-level payment gateway authorization (Stripe Sandbox / PayPal Sandbox)."""

    __tablename__ = "payment_gateways"
    __table_args__ = (
        enum_check("provider", ("stripe", "paypal")),
        enum_check("mode", ("sandbox", "live")),
    )

    provider: Mapped[str] = mapped_column(Text, nullable=False, unique=True)
    display_name: Mapped[str] = mapped_column(Text, nullable=False)
    mode: Mapped[str] = mapped_column(Text, nullable=False, server_default="sandbox")
    is_authorized: Mapped[bool] = mapped_column(Boolean, nullable=False, server_default=text("false"))
    sandbox_account_label: Mapped[str] = mapped_column(Text, nullable=False, server_default="")
    encrypted_credentials: Mapped[str] = mapped_column(Text, nullable=False, server_default="")


class BillingPaymentMethod(UUIDPkMixin, TimestampMixin, Base):
    """Customer workspace sandbox payment method (Stripe test card or PayPal sandbox account)."""

    __tablename__ = "billing_payment_methods"
    __table_args__ = (enum_check("gateway", ("stripe", "paypal")),)

    tenant_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("tenants.id", ondelete="CASCADE"), nullable=False, index=True
    )
    gateway: Mapped[str] = mapped_column(Text, nullable=False)
    label: Mapped[str] = mapped_column(Text, nullable=False)
    brand: Mapped[str] = mapped_column(Text, nullable=False, server_default="Visa")
    last4: Mapped[str] = mapped_column(Text, nullable=False, server_default="4242")
    exp_month: Mapped[int] = mapped_column(Integer, nullable=False, server_default="12")
    exp_year: Mapped[int] = mapped_column(Integer, nullable=False, server_default="2028")
    is_default: Mapped[bool] = mapped_column(Boolean, nullable=False, server_default=text("true"))


class BillingSubscription(UUIDPkMixin, TimestampMixin, Base):
    """Customer workspace active/cancelled subscription record."""

    __tablename__ = "billing_subscriptions"
    __table_args__ = (
        enum_check("gateway", ("stripe", "paypal")),
        enum_check("status", ("active", "cancelled", "past_due")),
    )

    tenant_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("tenants.id", ondelete="CASCADE"), nullable=False, unique=True
    )
    plan_slug: Mapped[str] = mapped_column(Text, nullable=False)
    plan_name: Mapped[str] = mapped_column(Text, nullable=False)
    amount_usd: Mapped[Any] = mapped_column(Numeric(10, 2), nullable=False, server_default="0")
    discount_percent: Mapped[int] = mapped_column(Integer, nullable=False, server_default="0")
    coupon_code: Mapped[str | None] = mapped_column(Text, nullable=True)
    gateway: Mapped[str] = mapped_column(Text, nullable=False, server_default="stripe")
    external_customer_id: Mapped[str] = mapped_column(Text, nullable=False, server_default="")
    external_subscription_id: Mapped[str] = mapped_column(Text, nullable=False, server_default="")
    status: Mapped[str] = mapped_column(Text, nullable=False, server_default="active")
    auto_renew: Mapped[bool] = mapped_column(Boolean, nullable=False, server_default=text("true"))
    subscribed_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=text("now()")
    )
    next_billing_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=text("now() + interval '30 days'")
    )
    cancelled_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class BillingInvoice(UUIDPkMixin, TimestampMixin, Base):
    """Customer invoice generated when subscribing or renewing."""

    __tablename__ = "billing_invoices"
    __table_args__ = (
        enum_check("gateway", ("stripe", "paypal")),
        enum_check("status", ("paid", "open", "void")),
    )

    tenant_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("tenants.id", ondelete="CASCADE"), nullable=False, index=True
    )
    invoice_number: Mapped[str] = mapped_column(Text, nullable=False, unique=True)
    plan_slug: Mapped[str] = mapped_column(Text, nullable=False)
    plan_name: Mapped[str] = mapped_column(Text, nullable=False)
    subtotal_usd: Mapped[Any] = mapped_column(Numeric(10, 2), nullable=False, server_default="0")
    discount_usd: Mapped[Any] = mapped_column(Numeric(10, 2), nullable=False, server_default="0")
    coupon_code: Mapped[str | None] = mapped_column(Text, nullable=True)
    total_usd: Mapped[Any] = mapped_column(Numeric(10, 2), nullable=False, server_default="0")
    gateway_fee_usd: Mapped[Any] = mapped_column(Numeric(10, 2), nullable=False, server_default="0")
    gateway: Mapped[str] = mapped_column(Text, nullable=False, server_default="stripe")
    status: Mapped[str] = mapped_column(Text, nullable=False, server_default="paid")
    external_id: Mapped[str] = mapped_column(Text, nullable=False, server_default="")
    paid_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class BillingCoupon(UUIDPkMixin, TimestampMixin, Base):
    """Discount coupons redeemable in the Stripe Sandbox Customer Portal."""

    __tablename__ = "billing_coupons"

    code: Mapped[str] = mapped_column(Text, nullable=False, unique=True)
    percent_off: Mapped[int] = mapped_column(Integer, nullable=False, server_default="10")
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, server_default=text("true"))
