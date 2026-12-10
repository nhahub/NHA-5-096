"use client";

import Link from "next/link";
import { useCallback, useEffect, useState } from "react";
import {
  AlertCircle,
  Calendar,
  Check,
  CheckCircle2,
  ExternalLink,
  Loader2,
  MessageCircle,
  Receipt,
  ShieldCheck,
} from "lucide-react";
import { Badge } from "@/components/ui/badge";
import { BorderBeam } from "@/components/ui/border-beam";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardFooter, CardHeader, CardTitle } from "@/components/ui/card";
import { PLANS, fromApiPlan, type ApiPlanOut, type Plan } from "@/config/plans";
import { CUSTOMER_ROUTES } from "@/config/routes";
import { ApiError, api } from "@/lib/api";
import { cn } from "@/lib/utils";

type SubscriptionTab = "plan" | "invoices";
type GatewayProvider = "stripe";
type BillingCycle = "monthly" | "yearly";

const YEARLY_DISCOUNT_PERCENT = 20;

interface SubscriptionOut {
  id: string;
  plan_slug: string;
  plan_name: string;
  amount_usd: number;
  discount_percent: number;
  coupon_code: string | null;
  gateway: string;
  status: string;
  auto_renew: boolean;
  subscribed_at: string;
  next_billing_at: string;
  cancelled_at: string | null;
}

interface InvoiceOut {
  id: string;
  invoice_number: string;
  plan_slug: string;
  plan_name: string;
  subtotal_usd: number;
  discount_usd: number;
  coupon_code: string | null;
  total_usd: number;
  gateway: string;
  status: string;
  external_id: string;
  paid_at: string | null;
  created_at: string;
}

interface AuthorizedGatewayOut {
  provider: GatewayProvider;
  display_name: string;
  mode: string;
}

interface CustomerBillingOut {
  subscription: SubscriptionOut | null;
  invoices: InvoiceOut[];
  authorized_gateways: AuthorizedGatewayOut[];
}

export function CustomerBillingView() {
  const [subTab, setSubTab] = useState<SubscriptionTab>("plan");
  const [plans, setPlans] = useState<readonly Plan[]>(PLANS);
  const [billing, setBilling] = useState<CustomerBillingOut | null>(null);
  const [loading, setLoading] = useState(true);
  const [cycle, setCycle] = useState<BillingCycle>("monthly");
  const [busyPlan, setBusyPlan] = useState<string | null>(null);
  const [openingPortal, setOpeningPortal] = useState(false);
  const [notice, setNotice] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);

  const loadBilling = useCallback(async () => {
    try {
      const data = await api.get<CustomerBillingOut>("/billing", {
        suppressUnauthorizedRedirect: true,
      });
      setBilling(data);
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Could not load billing information.");
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    const params = new URLSearchParams(window.location.search);
    const gatewayParam = params.get("gateway");
    const sessionId = params.get("session_id") ?? params.get("token");
    const planSlug = params.get("plan");
    const syncPortal = params.get("sync_portal");

    async function init() {
      if (gatewayParam && sessionId) {
        try {
          const synced = await api.post<CustomerBillingOut>(
            "/billing/sync-checkout",
            { gateway: gatewayParam, session_id: sessionId, plan_slug: planSlug },
            { suppressUnauthorizedRedirect: true },
          );
          setBilling(synced);
          setNotice("Payment confirmed and subscription activated!");
          window.history.replaceState({}, "", "/settings?tab=billing");
        } catch (err) {
          setError(err instanceof ApiError ? err.message : "Could not verify checkout session.");
        } finally {
          setLoading(false);
        }
      } else if (syncPortal) {
        try {
          const synced = await api.post<CustomerBillingOut>(
            "/billing/sync-portal",
            {},
            { suppressUnauthorizedRedirect: true },
          );
          setBilling(synced);
          setNotice("Subscription synced from Stripe Customer Portal.");
          window.history.replaceState({}, "", "/settings?tab=billing");
        } catch {
          await loadBilling();
        } finally {
          setLoading(false);
        }
      } else {
        await loadBilling();
      }
    }

    void init();

    fetch("/api/v1/plans?category=whatsapp")
      .then((r) => (r.ok ? r.json() : null))
      .then((rows: ApiPlanOut[] | null) => {
        if (Array.isArray(rows) && rows.length > 0) {
          setPlans(rows.map(fromApiPlan));
        }
      })
      .catch(() => {});
  }, [loadBilling]);

  async function handleCheckout(plan: Plan) {
    setBusyPlan(plan.id);
    setNotice(null);
    setError(null);
    try {
      const res = await api.post<{ checkout_url: string }>(
        "/billing/checkout-session",
        { plan_slug: plan.id, gateway: "stripe", cycle },
        { suppressUnauthorizedRedirect: true },
      );
      window.location.assign(res.checkout_url);
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Could not start hosted checkout.");
      setBusyPlan(null);
    }
  }

  async function handleOpenStripePortal() {
    setOpeningPortal(true);
    setNotice(null);
    setError(null);
    try {
      const res = await api.post<{ url: string }>(
        "/billing/portal-session",
        {},
        { suppressUnauthorizedRedirect: true },
      );
      window.location.href = res.url;
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Could not open Stripe Customer Portal.");
      setOpeningPortal(false);
    }
  }

  const sub = billing?.subscription ?? null;
  const invoices = billing?.invoices ?? [];
  const gateways = billing?.authorized_gateways ?? [];

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <h2 className="text-lg font-bold text-foreground">Plan &amp; Billing</h2>
          <p className="text-xs text-muted-foreground">
            Subscribe via Stripe Sandbox Checkout, or open the official Stripe Customer Portal to manage auto-payment, promo codes, or cancel.
          </p>
        </div>

        {sub?.gateway === "stripe" && (
          <Button
            type="button"
            variant="outline"
            size="sm"
            disabled={openingPortal}
            onClick={() => void handleOpenStripePortal()}
            className="gap-1.5"
          >
            {openingPortal ? (
              <Loader2 className="size-4 animate-spin" />
            ) : (
              <ShieldCheck className="size-4 text-[#635BFF]" />
            )}
            Open Stripe Portal
            <ExternalLink className="size-3.5" />
          </Button>
        )}
      </div>

      {notice && (
        <div className="flex items-center gap-2 rounded-lg border border-emerald-500/30 bg-emerald-50 px-4 py-3 text-xs font-medium text-emerald-800 dark:bg-emerald-950/40 dark:text-emerald-200">
          <CheckCircle2 className="size-4 shrink-0" />
          <span>{notice}</span>
        </div>
      )}

      {error && (
        <div className="flex items-center gap-2 rounded-lg border border-red-500/30 bg-red-50 px-4 py-3 text-xs text-red-700 dark:bg-red-950/40 dark:text-red-200">
          <AlertCircle className="size-4 shrink-0" />
          <span>{error}</span>
        </div>
      )}

      {/* Current Subscription Summary */}
      {sub && (
        <Card className="rounded-2xl border-emerald-500/40 bg-card dark:border-lime-400/40">
          <CardContent className="flex flex-wrap items-center justify-between gap-4 p-5">
            <div className="space-y-1">
              <div className="flex flex-wrap items-center gap-2">
                <span className="text-base font-bold text-foreground">{sub.plan_name}</span>
                <Badge variant={sub.status === "active" ? "default" : "destructive"} className="capitalize">
                  {sub.status}
                </Badge>
                <Badge variant="secondary" className="text-[11px]">
                  Auto-Payment: {sub.auto_renew ? "ON" : "OFF"}
                </Badge>
              </div>
              <div className="flex flex-wrap items-center gap-4 text-xs text-muted-foreground">
                <span className="inline-flex items-center gap-1">
                  <Calendar className="size-3.5" />
                  Subscribed: <strong className="text-foreground">{new Date(sub.subscribed_at).toLocaleDateString()}</strong>
                </span>
                <span className="inline-flex items-center gap-1">
                  <Calendar className="size-3.5" />
                  {sub.status === "cancelled" ? "Cancelled" : "Next billing"}:{" "}
                  <strong className="text-foreground">
                    {sub.status === "cancelled" && sub.cancelled_at
                      ? new Date(sub.cancelled_at).toLocaleDateString()
                      : new Date(sub.next_billing_at).toLocaleDateString()}
                  </strong>
                </span>
                <span>
                  Amount: <strong className="text-foreground">${sub.amount_usd.toFixed(2)}/mo</strong>
                </span>
              </div>
            </div>
          </CardContent>
        </Card>
      )}

      {/* Sub-navigation */}
      <div className="flex flex-wrap gap-2 border-b border-border pb-2">
        {(
          [
            { id: "plan", label: "Plans" },
            { id: "invoices", label: `Invoices (${invoices.length})` },
          ] as const
        ).map((t) => (
          <button
            key={t.id}
            type="button"
            onClick={() => setSubTab(t.id)}
            className={cn(
              "rounded-lg px-3 py-1.5 text-xs font-semibold transition-colors",
              subTab === t.id
                ? "bg-primary/12 text-primary dark:bg-lime-500/15 dark:text-lime-300"
                : "text-muted-foreground hover:bg-surface-secondary hover:text-foreground",
            )}
          >
            {t.label}
          </button>
        ))}
      </div>

      {loading ? (
        <div className="flex min-h-[180px] items-center justify-center gap-2 text-xs text-muted-foreground">
          <Loader2 className="size-4 animate-spin text-primary" />
          Loading billing...
        </div>
      ) : subTab === "plan" ? (
        <div className="space-y-5">
          {/* Billing Cycle + Gateway Picker */}
          <div className="flex flex-wrap items-center justify-between gap-4 rounded-xl border border-border/80 bg-surface/50 p-4 dark:border-[#223D27]">
            <div className="flex flex-wrap items-center gap-2">
              <span className="text-xs font-medium text-foreground">Billing Cycle:</span>
              <div className="inline-flex rounded-lg border border-border bg-card p-0.5">
                <button
                  type="button"
                  onClick={() => setCycle("monthly")}
                  className={cn(
                    "rounded-md px-3 py-1 text-xs font-semibold transition-colors",
                    cycle === "monthly"
                      ? "bg-primary text-primary-foreground"
                      : "text-muted-foreground hover:text-foreground",
                  )}
                >
                  Monthly
                </button>
                <button
                  type="button"
                  onClick={() => setCycle("yearly")}
                  className={cn(
                    "inline-flex items-center gap-1.5 rounded-md px-3 py-1 text-xs font-semibold transition-colors",
                    cycle === "yearly"
                      ? "bg-primary text-primary-foreground"
                      : "text-muted-foreground hover:text-foreground",
                  )}
                >
                  Yearly
                  <span
                    className={cn(
                      "rounded px-1.5 py-0.5 text-[10px] font-bold",
                      cycle === "yearly"
                        ? "bg-white/20 text-white"
                        : "bg-emerald-500/15 text-emerald-700 dark:text-lime-300",
                    )}
                  >
                    Save {YEARLY_DISCOUNT_PERCENT}%
                  </span>
                </button>
              </div>
            </div>

            {gateways.length === 0 && (
              <span className="text-xs text-amber-700 dark:text-amber-300">
                Super Admin has not connected Stripe Sandbox yet.
              </span>
            )}
          </div>

          <div className="grid gap-4 sm:grid-cols-2 xl:grid-cols-4">
            {plans.map((plan) => {
              const isCurrent = sub?.plan_slug === plan.id && sub.status === "active";
              const isHighlighted = plan.recommended;
              const isYearly = cycle === "yearly";
              const originalCyclePrice = isYearly ? plan.effectiveMonthlyUsd * 12 : plan.baseMonthlyUsd;
              const finalCyclePrice = isYearly
                ? Number((originalCyclePrice * (1 - YEARLY_DISCOUNT_PERCENT / 100)).toFixed(2))
                : plan.effectiveMonthlyUsd;

              return (
                <Card
                  key={plan.id}
                  className={cn(
                    "relative flex flex-col justify-between overflow-hidden rounded-2xl border-border bg-card",
                    isHighlighted && "border-primary/50 shadow-md",
                    isCurrent && "ring-2 ring-primary/40",
                  )}
                >
                  {isHighlighted && <BorderBeam size={180} duration={10} />}
                  <CardHeader className="pb-3">
                    <div className="flex flex-wrap items-center justify-between gap-2">
                      <Badge variant="outline" className="gap-1 text-[10px]">
                        <MessageCircle className="size-3" />
                        {plan.scope === "per_workspace" ? "Per Workspace" : "All Workspaces"}
                      </Badge>
                      {isCurrent && <Badge variant="default">Current Plan</Badge>}
                      {!isCurrent && (isYearly || plan.discountPercent > 0) && !plan.custom && (
                        <Badge className="bg-emerald-500/15 text-emerald-700 dark:text-lime-300">
                          {isYearly ? `${YEARLY_DISCOUNT_PERCENT}% OFF Yearly` : `${plan.discountPercent}% OFF`}
                        </Badge>
                      )}
                    </div>
                    <CardTitle className="mt-2 text-base">{plan.name}</CardTitle>
                    <p className="text-xs text-muted-foreground">{plan.description}</p>
                    <div className="pt-2">
                      {plan.custom ? (
                        <p className="text-xl font-extrabold text-foreground">Custom Offer</p>
                      ) : (
                        <div className="flex flex-wrap items-baseline gap-2">
                          {(isYearly || plan.discountPercent > 0) && (
                            <span className="text-sm font-semibold text-muted-foreground line-through">
                              ${originalCyclePrice.toFixed(0)}
                            </span>
                          )}
                          <span className="text-2xl font-extrabold text-foreground">
                            ${finalCyclePrice % 1 === 0 ? finalCyclePrice.toFixed(0) : finalCyclePrice.toFixed(2)}
                          </span>
                          <span className="text-xs text-muted-foreground">
                            / {isYearly ? "year" : "month"}
                          </span>
                          {isYearly && (
                            <span className="text-[11px] text-emerald-700 dark:text-lime-300">
                              (${(finalCyclePrice / 12).toFixed(2)}/mo)
                            </span>
                          )}
                        </div>
                      )}
                    </div>
                  </CardHeader>

                  <CardContent className="space-y-1.5 text-xs">
                    {plan.features.map((feat) => (
                      <div key={feat} className="flex items-start gap-2">
                        <Check className="mt-0.5 size-3.5 shrink-0 text-primary" />
                        <span>{feat}</span>
                      </div>
                    ))}
                  </CardContent>

                  <CardFooter className="pt-2">
                    {plan.custom ? (
                      <Link href={CUSTOMER_ROUTES.support} className="w-full">
                        <Button variant="outline" className="w-full">
                          Contact NEXUS Team
                        </Button>
                      </Link>
                    ) : isCurrent ? (
                      <Button
                        type="button"
                        variant="destructive"
                        disabled={openingPortal}
                        onClick={() => void handleOpenStripePortal()}
                        className="w-full"
                      >
                        {openingPortal && <Loader2 className="mr-1.5 size-4 animate-spin" />}
                        Cancel Subscription
                      </Button>
                    ) : (
                      <Button
                        type="button"
                        disabled={busyPlan === plan.id || gateways.length === 0}
                        onClick={() => void handleCheckout(plan)}
                        className="w-full"
                      >
                        {busyPlan === plan.id && <Loader2 className="mr-1.5 size-4 animate-spin" />}
                        Subscribe
                      </Button>
                    )}
                  </CardFooter>
                </Card>
              );
            })}
          </div>
        </div>
      ) : (
        <Card className="border-border bg-card">
          <CardHeader className="pb-3">
            <CardTitle className="flex items-center gap-2 text-sm">
              <Receipt className="size-4 text-primary" />
              Invoices
            </CardTitle>
          </CardHeader>
          <CardContent>
            {invoices.length === 0 ? (
              <p className="py-4 text-xs text-muted-foreground">
                No invoices yet. Subscribe to a plan via Stripe or PayPal Sandbox to generate an invoice.
              </p>
            ) : (
              <div className="overflow-x-auto">
                <table className="w-full text-left text-xs">
                  <thead>
                    <tr className="border-b border-border text-muted-foreground">
                      <th className="py-2 font-semibold">Invoice #</th>
                      <th className="py-2 font-semibold">Plan</th>
                      <th className="py-2 font-semibold">Gateway</th>
                      <th className="py-2 font-semibold">Subtotal</th>
                      <th className="py-2 font-semibold">Discount</th>
                      <th className="py-2 font-semibold">Total</th>
                      <th className="py-2 font-semibold">Status</th>
                      <th className="py-2 font-semibold">Date</th>
                    </tr>
                  </thead>
                  <tbody>
                    {invoices.map((inv) => (
                      <tr key={inv.id} className="border-b border-border/50">
                        <td className="py-2 font-mono">{inv.invoice_number}</td>
                        <td className="py-2 font-medium">{inv.plan_name}</td>
                        <td className="py-2 capitalize">{inv.gateway}</td>
                        <td className="py-2">${inv.subtotal_usd.toFixed(2)}</td>
                        <td className="py-2 text-emerald-600">
                          {inv.discount_usd > 0 ? `-$${inv.discount_usd.toFixed(2)}` : "—"}
                        </td>
                        <td className="py-2 font-semibold">${inv.total_usd.toFixed(2)}</td>
                        <td className="py-2">
                          <Badge variant="default" className="text-[10px] capitalize">
                            {inv.status}
                          </Badge>
                        </td>
                        <td className="py-2 text-muted-foreground">
                          {new Date(inv.paid_at ?? inv.created_at).toLocaleString()}
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            )}
          </CardContent>
        </Card>
      )}
    </div>
  );
}
