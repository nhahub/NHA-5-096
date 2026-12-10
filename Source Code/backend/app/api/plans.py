"""Subscription plans API: public read for landing/billing + Super Admin pricing & discounts."""

import uuid
from decimal import Decimal
from typing import Literal

from fastapi import APIRouter, Depends
from pydantic import BaseModel, Field
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.errors import AppError
from app.core.security import require_super_admin
from app.db import get_session
from app.models.tenants import ADMIN_ROLES, SubscriptionPlan, Tenant, User

router = APIRouter(tags=["plans"])


class PlanOut(BaseModel):
    id: uuid.UUID
    slug: str
    name: str
    category: str
    scope: str
    agent_mode: str
    price_usd: Decimal
    discount_percent: int
    effective_price_usd: Decimal
    contact_sales: bool
    description: str
    features: list[str]
    is_active: bool
    sort_order: int
    subscriber_count: int = 0


class PlanUpdateIn(BaseModel):
    name: str | None = Field(default=None, min_length=2, max_length=120)
    price_usd: Decimal | None = Field(default=None, ge=0, le=100000)
    discount_percent: int | None = Field(default=None, ge=0, le=90)
    contact_sales: bool | None = None
    description: str | None = Field(default=None, max_length=500)
    features: list[str] | None = None
    is_active: bool | None = None


def _to_out(plan: SubscriptionPlan, subscriber_count: int = 0) -> PlanOut:
    price = Decimal(plan.price_usd or 0)
    disc = int(plan.discount_percent or 0)
    effective = (price * Decimal(100 - disc) / Decimal(100)).quantize(Decimal("0.01"))
    return PlanOut(
        id=plan.id,
        slug=plan.slug,
        name=plan.name,
        category=plan.category,
        scope=plan.scope,
        agent_mode=plan.agent_mode,
        price_usd=price,
        discount_percent=disc,
        effective_price_usd=effective,
        contact_sales=plan.contact_sales,
        description=plan.description,
        features=list(plan.features or []),
        is_active=plan.is_active,
        sort_order=plan.sort_order,
        subscriber_count=subscriber_count,
    )


@router.get("/plans", response_model=list[PlanOut])
async def list_public_plans(
    category: Literal["whatsapp"] = "whatsapp",
    session: AsyncSession = Depends(get_session),
) -> list[PlanOut]:
    rows = list(
        await session.scalars(
            select(SubscriptionPlan)
            .where(SubscriptionPlan.is_active.is_(True), SubscriptionPlan.category == category)
            .order_by(SubscriptionPlan.sort_order.asc())
        )
    )
    return [_to_out(r) for r in rows]


@router.get("/admin/plans", response_model=list[PlanOut], dependencies=[Depends(require_super_admin)])
async def list_admin_plans(session: AsyncSession = Depends(get_session)) -> list[PlanOut]:
    platform_tenants = select(User.tenant_id).where(User.role.in_(ADMIN_ROLES))
    counts = {
        slug: int(cnt)
        for slug, cnt in (
            await session.execute(
                select(Tenant.plan_slug, func.count())
                .where(Tenant.id.not_in(platform_tenants))
                .group_by(Tenant.plan_slug)
            )
        ).all()
    }
    rows = list(await session.scalars(select(SubscriptionPlan).order_by(SubscriptionPlan.sort_order.asc())))
    return [_to_out(r, counts.get(r.slug, 0)) for r in rows]


@router.patch(
    "/admin/plans/{plan_id}",
    response_model=PlanOut,
    dependencies=[Depends(require_super_admin)],
)
async def update_admin_plan(
    plan_id: uuid.UUID,
    body: PlanUpdateIn,
    session: AsyncSession = Depends(get_session),
) -> PlanOut:
    plan = await session.get(SubscriptionPlan, plan_id)
    if plan is None:
        raise AppError("not_found", "Plan not found.", status_code=404)

    if body.name is not None:
        plan.name = body.name.strip()
    if body.price_usd is not None:
        plan.price_usd = body.price_usd
    if body.discount_percent is not None:
        plan.discount_percent = body.discount_percent
    if body.contact_sales is not None:
        plan.contact_sales = body.contact_sales
    if body.description is not None:
        plan.description = body.description.strip()
    if body.features is not None:
        plan.features = [f.strip() for f in body.features if f.strip()]
    if body.is_active is not None:
        plan.is_active = body.is_active

    await session.commit()
    await session.refresh(plan)

    platform_tenants = select(User.tenant_id).where(User.role.in_(ADMIN_ROLES))
    sub_count = (
        await session.scalar(
            select(func.count())
            .select_from(Tenant)
            .where(Tenant.plan_slug == plan.slug, Tenant.id.not_in(platform_tenants))
        )
        or 0
    )
    return _to_out(plan, int(sub_count))
