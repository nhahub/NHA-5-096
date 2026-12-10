"""Super Admin Billing, Revenue, Expenses, Profit & Real Stripe/PayPal Sandbox Authorization API."""

import uuid
from datetime import datetime
from typing import Any

import httpx
from fastapi import APIRouter, Depends
from pydantic import BaseModel
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.crypto import CryptoError, encrypt_json
from app.core.errors import AppError
from app.core.security import require_super_admin
from app.db import get_session
from app.models.billing import (
    BillingInvoice,
    BillingSubscription,
    PaymentGatewayConfig,
)
from app.models.runs import AgentRun
from app.models.tenants import Tenant

router = APIRouter(prefix="/admin/billing", tags=["admin-billing"])


class GatewayOut(BaseModel):
    provider: str
    display_name: str
    mode: str
    is_authorized: bool
    sandbox_account_label: str
    has_api_keys: bool
    auth_url: str


class AdminInvoiceOut(BaseModel):
    id: uuid.UUID
    invoice_number: str
    workspace_name: str
    plan_name: str
    subtotal_usd: float
    discount_usd: float
    coupon_code: str | None
    total_usd: float
    gateway_fee_usd: float
    gateway: str
    status: str
    external_id: str
    paid_at: datetime | None
    created_at: datetime


class AdminBillingOverviewOut(BaseModel):
    mrr_usd: float
    gross_revenue_usd: float
    gateway_fees_usd: float
    llm_expenses_usd: float
    total_expenses_usd: float
    net_profit_usd: float
    active_paid_workspaces: int
    gateways: list[GatewayOut]
    recent_invoices: list[AdminInvoiceOut]


class GatewayAuthorizeIn(BaseModel):
    connect: bool = True
    sandbox_account_label: str = ""
    secret_key: str = ""
    client_id: str = ""
    client_secret: str = ""


_GATEWAY_AUTH_URLS = {
    "stripe": "https://dashboard.stripe.com/test/apikeys",
    "paypal": "https://developer.paypal.com/dashboard/applications/sandbox",
}


async def _ensure_default_gateways(session: AsyncSession) -> list[PaymentGatewayConfig]:
    rows = list(
        (await session.execute(select(PaymentGatewayConfig).where(PaymentGatewayConfig.provider == "stripe")))
        .scalars()
        .all()
    )
    if not rows:
        session.add(
            PaymentGatewayConfig(
                provider="stripe",
                display_name="Stripe (Sandbox)",
                mode="sandbox",
                is_authorized=False,
                sandbox_account_label="",
            )
        )
        await session.commit()
        rows = list(
            (
                await session.execute(
                    select(PaymentGatewayConfig).where(PaymentGatewayConfig.provider == "stripe")
                )
            )
            .scalars()
            .all()
        )
    return rows


def _gateway_to_out(row: PaymentGatewayConfig) -> GatewayOut:
    return GatewayOut(
        provider=row.provider,
        display_name=row.display_name,
        mode=row.mode,
        is_authorized=bool(row.is_authorized and row.encrypted_credentials),
        sandbox_account_label=row.sandbox_account_label,
        has_api_keys=bool(row.encrypted_credentials),
        auth_url=_GATEWAY_AUTH_URLS.get(row.provider, "https://dashboard.stripe.com/test/apikeys"),
    )


@router.get("/overview", response_model=AdminBillingOverviewOut, dependencies=[Depends(require_super_admin)])
async def get_admin_billing_overview(session: AsyncSession = Depends(get_session)) -> AdminBillingOverviewOut:
    gateways = await _ensure_default_gateways(session)

    mrr_val = (
        await session.execute(
            select(func.coalesce(func.sum(BillingSubscription.amount_usd), 0)).where(
                BillingSubscription.status == "active"
            )
        )
    ).scalar_one()
    active_paid = (
        await session.execute(
            select(func.count())
            .select_from(BillingSubscription)
            .where(BillingSubscription.status == "active")
        )
    ).scalar_one()

    gross_val, fees_val = (
        await session.execute(
            select(
                func.coalesce(func.sum(BillingInvoice.total_usd), 0),
                func.coalesce(func.sum(BillingInvoice.gateway_fee_usd), 0),
            ).where(BillingInvoice.status == "paid")
        )
    ).one()

    llm_cost_val = (
        await session.execute(select(func.coalesce(func.sum(AgentRun.total_cost_usd), 0)))
    ).scalar_one()

    gross_revenue = round(float(gross_val or 0), 2)
    gateway_fees = round(float(fees_val or 0), 2)
    llm_expenses = round(float(llm_cost_val or 0), 4)
    total_expenses = round(gateway_fees + llm_expenses, 2)
    net_profit = round(gross_revenue - total_expenses, 2)

    inv_rows = (
        await session.execute(
            select(BillingInvoice, Tenant.name)
            .join(Tenant, Tenant.id == BillingInvoice.tenant_id)
            .order_by(BillingInvoice.created_at.desc())
            .limit(25)
        )
    ).all()

    return AdminBillingOverviewOut(
        mrr_usd=round(float(mrr_val or 0), 2),
        gross_revenue_usd=gross_revenue,
        gateway_fees_usd=gateway_fees,
        llm_expenses_usd=llm_expenses,
        total_expenses_usd=total_expenses,
        net_profit_usd=net_profit,
        active_paid_workspaces=int(active_paid or 0),
        gateways=[_gateway_to_out(g) for g in gateways],
        recent_invoices=[
            AdminInvoiceOut(
                id=inv.id,
                invoice_number=inv.invoice_number,
                workspace_name=ws_name,
                plan_name=inv.plan_name,
                subtotal_usd=float(inv.subtotal_usd),
                discount_usd=float(inv.discount_usd),
                coupon_code=inv.coupon_code,
                total_usd=float(inv.total_usd),
                gateway_fee_usd=float(inv.gateway_fee_usd),
                gateway=inv.gateway,
                status=inv.status,
                external_id=inv.external_id,
                paid_at=inv.paid_at,
                created_at=inv.created_at,
            )
            for inv, ws_name in inv_rows
        ],
    )


@router.post(
    "/gateways/{provider}/authorize",
    response_model=GatewayOut,
    dependencies=[Depends(require_super_admin)],
)
async def authorize_gateway(
    provider: str,
    body: GatewayAuthorizeIn,
    session: AsyncSession = Depends(get_session),
) -> GatewayOut:
    if provider != "stripe":
        raise AppError("invalid_gateway", "Only Stripe Sandbox is supported.", status_code=400)

    await _ensure_default_gateways(session)
    row = (
        await session.execute(select(PaymentGatewayConfig).where(PaymentGatewayConfig.provider == provider))
    ).scalar_one()

    if not body.connect:
        row.is_authorized = False
        row.encrypted_credentials = ""
        await session.commit()
        await session.refresh(row)
        return _gateway_to_out(row)

    label = body.sandbox_account_label.strip() or row.sandbox_account_label
    creds_payload: dict[str, Any] = {}

    if provider == "stripe":
        sk = body.secret_key.strip()
        if not sk:
            raise AppError(
                "stripe_key_required",
                "Enter your Stripe Test Secret Key (sk_test_...) from https://dashboard.stripe.com/test/apikeys.",
                status_code=400,
            )
        if not sk.startswith("sk_test_"):
            raise AppError(
                "stripe_test_key_only",
                "Please use a Stripe Sandbox / Test Secret Key starting with sk_test_.",
                status_code=400,
            )
        async with httpx.AsyncClient(timeout=15.0) as client:
            res = await client.get(
                "https://api.stripe.com/v1/account",
                headers={"Authorization": f"Bearer {sk}"},
            )
        if res.status_code >= 400:
            raise AppError(
                "stripe_auth_failed",
                f"Stripe Sandbox rejected the secret key (HTTP {res.status_code}).",
                status_code=400,
            )
        acct = res.json() if res.content else {}
        label = str(acct.get("id") or label or "acct_stripe_sandbox")
        creds_payload = {"secret_key": sk}

    try:
        row.encrypted_credentials = encrypt_json(creds_payload)
    except CryptoError as exc:
        raise AppError("crypto_not_configured", str(exc), status_code=503) from exc

    row.sandbox_account_label = label
    row.is_authorized = True
    await session.commit()
    await session.refresh(row)
    return _gateway_to_out(row)
