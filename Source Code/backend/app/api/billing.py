"""Customer Billing API integrating with real Stripe Test Mode & PayPal Sandbox hosted pages."""

import uuid
from datetime import UTC, datetime, timedelta
from typing import Any

import httpx
from fastapi import APIRouter, Depends, Request
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.crypto import CryptoError, decrypt_json
from app.core.errors import AppError, NotFoundError
from app.core.security import CurrentUser, get_current_user
from app.db import get_session
from app.models.billing import (
    BillingInvoice,
    BillingSubscription,
    PaymentGatewayConfig,
)
from app.models.tenants import SubscriptionPlan, Tenant, User

router = APIRouter(prefix="/billing", tags=["billing"])


class SubscriptionOut(BaseModel):
    id: uuid.UUID
    plan_slug: str
    plan_name: str
    amount_usd: float
    discount_percent: int
    coupon_code: str | None
    gateway: str
    status: str
    auto_renew: bool
    subscribed_at: datetime
    next_billing_at: datetime
    cancelled_at: datetime | None


class InvoiceOut(BaseModel):
    id: uuid.UUID
    invoice_number: str
    plan_slug: str
    plan_name: str
    subtotal_usd: float
    discount_usd: float
    coupon_code: str | None
    total_usd: float
    gateway: str
    status: str
    external_id: str
    paid_at: datetime | None
    created_at: datetime


class AuthorizedGatewayOut(BaseModel):
    provider: str
    display_name: str
    mode: str


class CustomerBillingOut(BaseModel):
    subscription: SubscriptionOut | None
    invoices: list[InvoiceOut]
    authorized_gateways: list[AuthorizedGatewayOut]


class CheckoutSessionIn(BaseModel):
    plan_slug: str = Field(min_length=2, max_length=80)
    gateway: str = Field(default="stripe", pattern="^stripe$")
    cycle: str = Field(default="monthly", pattern="^(monthly|yearly)$")


class CheckoutSessionOut(BaseModel):
    checkout_url: str
    session_id: str
    gateway: str


class SyncCheckoutIn(BaseModel):
    gateway: str = Field(default="stripe", pattern="^stripe$")
    session_id: str = Field(min_length=3, max_length=200)
    plan_slug: str | None = None


class PortalSessionOut(BaseModel):
    url: str


def _sub_out(sub: BillingSubscription | None) -> SubscriptionOut | None:
    if sub is None:
        return None
    return SubscriptionOut(
        id=sub.id,
        plan_slug=sub.plan_slug,
        plan_name=sub.plan_name,
        amount_usd=float(sub.amount_usd),
        discount_percent=sub.discount_percent,
        coupon_code=sub.coupon_code,
        gateway=sub.gateway,
        status=sub.status,
        auto_renew=sub.auto_renew,
        subscribed_at=sub.subscribed_at,
        next_billing_at=sub.next_billing_at,
        cancelled_at=sub.cancelled_at,
    )


async def _get_gateway_creds(session: AsyncSession, provider: str) -> dict[str, Any]:
    gw = (
        await session.execute(
            select(PaymentGatewayConfig).where(
                PaymentGatewayConfig.provider == provider,
                PaymentGatewayConfig.is_authorized.is_(True),
            )
        )
    ).scalar_one_or_none()
    if gw is None or not gw.encrypted_credentials:
        raise AppError(
            "gateway_not_authorized",
            (
                f"{provider.title()} Sandbox is not authorized yet. Ask Super Admin to connect a "
                f"{provider.title()} Sandbox API key in /admin/billing."
            ),
            status_code=400,
        )
    try:
        return decrypt_json(gw.encrypted_credentials)
    except CryptoError as exc:
        raise AppError("crypto_error", str(exc), status_code=503) from exc


async def _authorized_gateways(session: AsyncSession) -> list[AuthorizedGatewayOut]:
    rows = (
        (
            await session.execute(
                select(PaymentGatewayConfig).where(
                    PaymentGatewayConfig.provider == "stripe",
                    PaymentGatewayConfig.is_authorized.is_(True),
                    PaymentGatewayConfig.encrypted_credentials != "",
                )
            )
        )
        .scalars()
        .all()
    )
    return [AuthorizedGatewayOut(provider=r.provider, display_name=r.display_name, mode=r.mode) for r in rows]


def _origin_from_request(request: Request) -> str:
    origin = request.headers.get("origin")
    if origin:
        return origin.rstrip("/")
    referer = request.headers.get("referer")
    if referer and "://" in referer:
        parts = referer.split("/", 3)
        if len(parts) >= 3:
            return f"{parts[0]}//{parts[2]}"
    return "http://localhost:3001"


@router.get("", response_model=CustomerBillingOut)
async def get_customer_billing(
    user: CurrentUser = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
) -> CustomerBillingOut:
    sub = (
        await session.execute(
            select(BillingSubscription).where(BillingSubscription.tenant_id == user.tenant_id)
        )
    ).scalar_one_or_none()
    invs = (
        (
            await session.execute(
                select(BillingInvoice)
                .where(BillingInvoice.tenant_id == user.tenant_id)
                .order_by(BillingInvoice.created_at.desc())
            )
        )
        .scalars()
        .all()
    )
    gws = await _authorized_gateways(session)

    return CustomerBillingOut(
        subscription=_sub_out(sub),
        invoices=[
            InvoiceOut(
                id=i.id,
                invoice_number=i.invoice_number,
                plan_slug=i.plan_slug,
                plan_name=i.plan_name,
                subtotal_usd=float(i.subtotal_usd),
                discount_usd=float(i.discount_usd),
                coupon_code=i.coupon_code,
                total_usd=float(i.total_usd),
                gateway=i.gateway,
                status=i.status,
                external_id=i.external_id,
                paid_at=i.paid_at,
                created_at=i.created_at,
            )
            for i in invs
        ],
        authorized_gateways=gws,
    )


@router.post("/checkout-session", response_model=CheckoutSessionOut)
async def create_checkout_session(
    body: CheckoutSessionIn,
    request: Request,
    user: CurrentUser = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
) -> CheckoutSessionOut:
    plan = (
        await session.execute(select(SubscriptionPlan).where(SubscriptionPlan.slug == body.plan_slug))
    ).scalar_one_or_none()
    if plan is None:
        raise NotFoundError("Plan")
    if plan.contact_sales:
        raise AppError(
            "custom_plan_requires_sales",
            "All-Workspaces plans require a custom offer from the NEXUS team.",
            status_code=400,
        )

    creds = await _get_gateway_creds(session, body.gateway)
    effective_monthly_usd = round(float(plan.price_usd) * (1 - plan.discount_percent / 100.0), 2)
    is_yearly = body.cycle == "yearly"
    charge_usd = round(effective_monthly_usd * 12 * 0.80, 2) if is_yearly else effective_monthly_usd
    interval = "year" if is_yearly else "month"
    origin = _origin_from_request(request)

    db_user = await session.get(User, user.user_id)
    customer_email = db_user.email if db_user is not None else None

    if True:
        sk = str(creds.get("secret_key") or "")
        unit_amount = max(50, round(charge_usd * 100))
        success_url = (
            f"{origin}/settings?tab=billing&gateway=stripe"
            f"&session_id={{CHECKOUT_SESSION_ID}}&plan={plan.slug}&cycle={body.cycle}"
        )
        cycle_label = "Yearly" if is_yearly else "Monthly"
        form = {
            "mode": "subscription",
            "allow_promotion_codes": "true",
            "success_url": success_url,
            "cancel_url": f"{origin}/settings?tab=billing&cancelled=1",
            "metadata[tenant_id]": str(user.tenant_id),
            "metadata[plan_slug]": plan.slug,
            "metadata[cycle]": body.cycle,
            "line_items[0][quantity]": "1",
            "line_items[0][price_data][currency]": "usd",
            "line_items[0][price_data][unit_amount]": str(unit_amount),
            "line_items[0][price_data][recurring][interval]": interval,
            "line_items[0][price_data][product_data][name]": f"{plan.name} ({cycle_label})",
            "line_items[0][price_data][product_data][description]": plan.description or plan.name,
        }
        if customer_email:
            form["customer_email"] = customer_email
        async with httpx.AsyncClient(timeout=20.0) as client:
            res = await client.post(
                "https://api.stripe.com/v1/checkout/sessions",
                headers={"Authorization": f"Bearer {sk}"},
                data=form,
            )
        if res.status_code >= 400:
            err = (
                res.json().get("error", {}).get("message", res.text[:200]) if res.content else "Stripe error"
            )
            raise AppError("stripe_checkout_failed", f"Stripe Checkout error: {err}", status_code=400)
        data = res.json()
        return CheckoutSessionOut(checkout_url=data["url"], session_id=data["id"], gateway="stripe")


@router.post("/sync-checkout", response_model=CustomerBillingOut)
async def sync_checkout(
    body: SyncCheckoutIn,
    user: CurrentUser = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
) -> CustomerBillingOut:
    creds = await _get_gateway_creds(session, body.gateway)
    now = datetime.now(UTC)

    plan_slug = body.plan_slug or "whatsapp-text-workspace"
    ext_customer_id = ""
    ext_sub_id = ""
    ext_invoice_id = body.session_id
    subtotal_usd = 0.0
    discount_usd = 0.0
    total_usd = 0.0
    next_billing_at = now + timedelta(days=30)

    sk = str(creds.get("secret_key") or "")
    async with httpx.AsyncClient(timeout=20.0) as client:
        res = await client.get(
            f"https://api.stripe.com/v1/checkout/sessions/{body.session_id}",
            headers={"Authorization": f"Bearer {sk}"},
            params={"expand[]": ["subscription", "invoice"]},
        )
    if res.status_code >= 400:
        raise AppError("stripe_sync_failed", "Could not verify Stripe Checkout session.", status_code=400)
    cs = res.json()
    if cs.get("payment_status") not in ("paid", "no_payment_required"):
        raise AppError("stripe_unpaid", "Stripe Checkout session is not paid yet.", status_code=400)

    plan_slug = str((cs.get("metadata") or {}).get("plan_slug") or plan_slug)
    ext_customer_id = str(cs.get("customer") or "")
    sub_obj = cs.get("subscription")
    if isinstance(sub_obj, dict):
        ext_sub_id = str(sub_obj.get("id") or "")
        if sub_obj.get("current_period_end"):
            next_billing_at = datetime.fromtimestamp(int(sub_obj["current_period_end"]), tz=UTC)
    else:
        ext_sub_id = str(sub_obj or "")

    inv_obj = cs.get("invoice")
    if isinstance(inv_obj, dict) and inv_obj.get("id"):
        ext_invoice_id = str(inv_obj["id"])
    total_usd = round((cs.get("amount_total") or 0) / 100.0, 2)
    subtotal_usd = round((cs.get("amount_subtotal") or cs.get("amount_total") or 0) / 100.0, 2)
    discount_usd = max(0.0, round(subtotal_usd - total_usd, 2))

    plan = (
        await session.execute(select(SubscriptionPlan).where(SubscriptionPlan.slug == plan_slug))
    ).scalar_one_or_none()
    plan_name = plan.name if plan else plan_slug

    sub = (
        await session.execute(
            select(BillingSubscription).where(BillingSubscription.tenant_id == user.tenant_id)
        )
    ).scalar_one_or_none()
    if sub is None:
        sub = BillingSubscription(
            tenant_id=user.tenant_id,
            plan_slug=plan_slug,
            plan_name=plan_name,
            amount_usd=total_usd,
            discount_percent=0,
            coupon_code=None,
            gateway=body.gateway,
            external_customer_id=ext_customer_id,
            external_subscription_id=ext_sub_id,
            status="active",
            auto_renew=True,
            subscribed_at=now,
            next_billing_at=next_billing_at,
            cancelled_at=None,
        )
        session.add(sub)
    else:
        sub.plan_slug = plan_slug
        sub.plan_name = plan_name
        sub.amount_usd = total_usd
        sub.gateway = body.gateway
        sub.external_customer_id = ext_customer_id
        sub.external_subscription_id = ext_sub_id
        sub.status = "active"
        sub.auto_renew = True
        sub.subscribed_at = now
        sub.next_billing_at = next_billing_at
        sub.cancelled_at = None

    tenant = await session.get(Tenant, user.tenant_id)
    if tenant is not None:
        tenant.plan_slug = plan_slug

    existing_inv = (
        await session.execute(select(BillingInvoice).where(BillingInvoice.external_id == ext_invoice_id))
    ).scalar_one_or_none()
    if existing_inv is None:
        gateway_fee = round(total_usd * 0.029 + 0.30, 2) if total_usd > 0 else 0.0
        session.add(
            BillingInvoice(
                tenant_id=user.tenant_id,
                invoice_number=f"INV-{now.strftime('%Y%m%d')}-{str(uuid.uuid4())[:6].upper()}",
                plan_slug=plan_slug,
                plan_name=plan_name,
                subtotal_usd=subtotal_usd,
                discount_usd=discount_usd,
                coupon_code=None,
                total_usd=total_usd,
                gateway_fee_usd=gateway_fee,
                gateway=body.gateway,
                status="paid",
                external_id=ext_invoice_id,
                paid_at=now,
            )
        )

    await session.commit()
    return await get_customer_billing(user=user, session=session)


@router.post("/portal-session", response_model=PortalSessionOut)
async def create_portal_session(
    request: Request,
    user: CurrentUser = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
) -> PortalSessionOut:
    sub = (
        await session.execute(
            select(BillingSubscription).where(BillingSubscription.tenant_id == user.tenant_id)
        )
    ).scalar_one_or_none()
    if sub is None or not sub.external_customer_id:
        raise AppError(
            "no_stripe_customer",
            "Subscribe with Stripe Sandbox first to open the official Stripe Customer Portal.",
            status_code=400,
        )

    creds = await _get_gateway_creds(session, "stripe")
    sk = str(creds.get("secret_key") or "")
    origin = _origin_from_request(request)

    async with httpx.AsyncClient(timeout=20.0) as client:
        res = await client.post(
            "https://api.stripe.com/v1/billing_portal/sessions",
            headers={"Authorization": f"Bearer {sk}"},
            data={
                "customer": sub.external_customer_id,
                "return_url": f"{origin}/settings?tab=billing&sync_portal=1",
            },
        )
    if res.status_code >= 400:
        err = (
            res.json().get("error", {}).get("message", res.text[:200])
            if res.content
            else "Stripe Portal error"
        )
        raise AppError("stripe_portal_failed", f"Stripe Customer Portal error: {err}", status_code=400)
    return PortalSessionOut(url=res.json()["url"])


@router.post("/sync-portal", response_model=CustomerBillingOut)
async def sync_portal_state(
    user: CurrentUser = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
) -> CustomerBillingOut:
    sub = (
        await session.execute(
            select(BillingSubscription).where(BillingSubscription.tenant_id == user.tenant_id)
        )
    ).scalar_one_or_none()
    if sub and sub.gateway == "stripe" and sub.external_subscription_id:
        creds = await _get_gateway_creds(session, "stripe")
        sk = str(creds.get("secret_key") or "")
        async with httpx.AsyncClient(timeout=20.0) as client:
            res = await client.get(
                f"https://api.stripe.com/v1/subscriptions/{sub.external_subscription_id}",
                headers={"Authorization": f"Bearer {sk}"},
            )
        if res.status_code < 400:
            s_obj = res.json()
            stripe_status = str(s_obj.get("status") or "active")
            cancel_at_end = bool(s_obj.get("cancel_at_period_end"))
            sub.auto_renew = not cancel_at_end and stripe_status == "active"
            if stripe_status in ("canceled", "cancelled"):
                sub.status = "cancelled"
                sub.auto_renew = False
                sub.cancelled_at = datetime.now(UTC)
            elif stripe_status == "active":
                sub.status = "active"
            if s_obj.get("current_period_end"):
                sub.next_billing_at = datetime.fromtimestamp(int(s_obj["current_period_end"]), tz=UTC)
            await session.commit()
    return await get_customer_billing(user=user, session=session)
