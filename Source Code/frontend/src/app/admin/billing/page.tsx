"use client";

import { useCallback, useEffect, useState } from "react";
import {
  AlertCircle,
  CheckCircle2,
  CreditCard,
  DollarSign,
  ExternalLink,
  Loader2,
  Receipt,
  ShieldCheck,
  TrendingDown,
  TrendingUp,
} from "lucide-react";
import { RouteGuard } from "@/components/auth/route-guard";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { ApiError, api } from "@/lib/api";
import { cn } from "@/lib/utils";

interface GatewayOut {
  provider: "stripe";
  display_name: string;
  mode: string;
  is_authorized: boolean;
  sandbox_account_label: string;
  has_api_keys: boolean;
  auth_url: string;
}

interface AdminInvoiceOut {
  id: string;
  invoice_number: string;
  workspace_name: string;
  plan_name: string;
  subtotal_usd: number;
  discount_usd: number;
  coupon_code: string | null;
  total_usd: number;
  gateway_fee_usd: number;
  gateway: string;
  status: string;
  external_id: string;
  paid_at: string | null;
  created_at: string;
}

interface AdminBillingOverview {
  mrr_usd: number;
  gross_revenue_usd: number;
  gateway_fees_usd: number;
  llm_expenses_usd: number;
  total_expenses_usd: number;
  net_profit_usd: number;
  active_paid_workspaces: number;
  gateways: GatewayOut[];
  recent_invoices: AdminInvoiceOut[];
}

function SuperAdminBillingContent() {
  const [overview, setOverview] = useState<AdminBillingOverview | null>(null);
  const [loading, setLoading] = useState(true);
  const [busyProvider, setBusyProvider] = useState<string | null>(null);
  const [stripeSk, setStripeSk] = useState("");
  const [notice, setNotice] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);

  const loadOverview = useCallback(async () => {
    try {
      const data = await api.get<AdminBillingOverview>("/admin/billing/overview", {
        suppressUnauthorizedRedirect: true,
      });
      setOverview(data);
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Could not load billing overview.");
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    void Promise.resolve().then(() => loadOverview());
  }, [loadOverview]);

  async function handleGatewayToggle(gw: GatewayOut) {
    setBusyProvider(gw.provider);
    setNotice(null);
    setError(null);
    try {
      const connect = !gw.is_authorized;
      const payload: Record<string, unknown> = { connect };
      if (connect) {
        payload.secret_key = stripeSk.trim();
      }
      const updated = await api.post<GatewayOut>(`/admin/billing/gateways/${gw.provider}/authorize`, payload, {
        suppressUnauthorizedRedirect: true,
      });
      setNotice(
        updated.is_authorized
          ? `${updated.display_name} connected (${updated.sandbox_account_label}).`
          : `${updated.display_name} disconnected.`,
      );
      setStripeSk("");
      await loadOverview();
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Gateway authorization failed.");
    } finally {
      setBusyProvider(null);
    }
  }

  return (
    <div className="space-y-8">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <div className="flex items-center gap-2">
            <h1 className="text-xl font-bold tracking-tight text-foreground">Billing &amp; Revenue</h1>
            <Badge className="bg-primary/15 text-[11px] font-bold text-primary dark:text-lime-300">
              Super Admin Only
            </Badge>
          </div>
          <p className="mt-1 text-xs text-muted-foreground">
            Platform revenue, expenses, net profit, and official Stripe Sandbox authorization.
          </p>
        </div>

        {notice && (
          <Badge variant="secondary" className="border border-emerald-500/30 bg-emerald-500/10 text-xs text-emerald-700 dark:text-lime-300">
            <CheckCircle2 className="mr-1 size-3.5" />
            {notice}
          </Badge>
        )}
      </div>

      {error && (
        <div className="flex items-center gap-2 rounded-lg border border-red-500/30 bg-red-50 px-4 py-3 text-xs text-red-700 dark:bg-red-950/40 dark:text-red-200">
          <AlertCircle className="size-4 shrink-0" />
          <span>{error}</span>
        </div>
      )}

      {loading || !overview ? (
        <div className="flex min-h-[200px] items-center justify-center gap-2 text-xs text-muted-foreground">
          <Loader2 className="size-4 animate-spin text-primary" />
          Loading billing &amp; revenue...
        </div>
      ) : (
        <>
          {/* Revenue, Expenses & Profit KPIs */}
          <div className="grid gap-4 sm:grid-cols-2 lg:grid-cols-4">
            <Card className="rounded-2xl border-border bg-card">
              <CardContent className="p-5">
                <div className="flex items-center justify-between text-xs text-muted-foreground">
                  <span>Gross Revenue</span>
                  <TrendingUp className="size-4 text-primary" />
                </div>
                <p className="mt-2 text-2xl font-extrabold text-foreground">
                  ${overview.gross_revenue_usd.toLocaleString(undefined, { minimumFractionDigits: 2 })}
                </p>
                <p className="mt-0.5 text-[11px] text-muted-foreground">
                  MRR: ${overview.mrr_usd.toLocaleString(undefined, { minimumFractionDigits: 2 })} ·{" "}
                  {overview.active_paid_workspaces} paid workspace{overview.active_paid_workspaces === 1 ? "" : "s"}
                </p>
              </CardContent>
            </Card>

            <Card className="rounded-2xl border-border bg-card">
              <CardContent className="p-5">
                <div className="flex items-center justify-between text-xs text-muted-foreground">
                  <span>Total Expenses</span>
                  <TrendingDown className="size-4 text-amber-500" />
                </div>
                <p className="mt-2 text-2xl font-extrabold text-foreground">
                  ${overview.total_expenses_usd.toLocaleString(undefined, { minimumFractionDigits: 2 })}
                </p>
                <p className="mt-0.5 text-[11px] text-muted-foreground">
                  Gateway fees: ${overview.gateway_fees_usd.toFixed(2)} · LLM: ${overview.llm_expenses_usd.toFixed(4)}
                </p>
              </CardContent>
            </Card>

            <Card className="rounded-2xl border-border bg-card">
              <CardContent className="p-5">
                <div className="flex items-center justify-between text-xs text-muted-foreground">
                  <span>Net Profit</span>
                  <ShieldCheck className="size-4 text-primary" />
                </div>
                <p
                  className={cn(
                    "mt-2 text-2xl font-extrabold",
                    overview.net_profit_usd >= 0 ? "text-primary" : "text-rose-600",
                  )}
                >
                  ${overview.net_profit_usd.toLocaleString(undefined, { minimumFractionDigits: 2 })}
                </p>
                <p className="mt-0.5 text-[11px] text-muted-foreground">
                  Revenue minus gateway fees &amp; LLM API spend
                </p>
              </CardContent>
            </Card>

            <Card className="rounded-2xl border-border bg-card">
              <CardContent className="p-5">
                <div className="flex items-center justify-between text-xs text-muted-foreground">
                  <span>Monthly Recurring (MRR)</span>
                  <DollarSign className="size-4 text-primary" />
                </div>
                <p className="mt-2 text-2xl font-extrabold text-foreground">
                  ${overview.mrr_usd.toLocaleString(undefined, { minimumFractionDigits: 2 })}
                </p>
                <p className="mt-0.5 text-[11px] text-muted-foreground">Active subscriptions</p>
              </CardContent>
            </Card>
          </div>

          {/* Payment Gateway Authorization */}
          <div className="space-y-4">
            <div>
              <h2 className="text-base font-bold text-foreground">Payment Gateway &amp; Sandbox Authorization</h2>
              <p className="text-xs text-muted-foreground">
                Connect your Stripe Test Secret Key (<code className="font-mono">sk_test_...</code>) so customers are redirected to Stripe&apos;s official hosted Sandbox Checkout &amp; Customer Portal pages.
              </p>
            </div>

            <div className="grid gap-4 max-w-xl">
              {overview.gateways.map((gw) => (
                <Card
                  key={gw.provider}
                  className={cn(
                    "rounded-2xl border-border bg-card",
                    gw.is_authorized && "border-emerald-500/40 dark:border-lime-400/40",
                  )}
                >
                  <CardHeader className="pb-3">
                    <div className="flex items-center justify-between gap-2">
                      <CardTitle className="flex items-center gap-2 text-base">
                        <CreditCard className="size-4 text-primary" />
                        {gw.display_name}
                      </CardTitle>
                      <Badge variant={gw.is_authorized ? "default" : "secondary"}>
                        {gw.is_authorized ? "Connected (Sandbox)" : "Not Connected"}
                      </Badge>
                    </div>
                  </CardHeader>
                  <CardContent className="space-y-3 text-xs">
                    {gw.is_authorized && gw.sandbox_account_label && (
                      <p className="rounded-lg border border-border/70 bg-surface/50 px-3 py-2 font-mono text-[11px]">
                        Account: {gw.sandbox_account_label}
                      </p>
                    )}

                    {!gw.is_authorized && (
                      <div className="space-y-1">
                        <Label className="text-xs">Stripe Test Secret Key *</Label>
                        <Input
                          type="password"
                          value={stripeSk}
                          onChange={(e) => setStripeSk(e.target.value)}
                          placeholder="sk_test_..."
                        />
                      </div>
                    )}

                    <div className="flex flex-wrap items-center justify-between gap-2 pt-2">
                      <a
                        href={gw.auth_url}
                        target="_blank"
                        rel="noreferrer"
                        className="inline-flex items-center gap-1 text-xs font-semibold text-primary hover:underline"
                      >
                        Get Stripe Test Keys
                        <ExternalLink className="size-3" />
                      </a>

                      <Button
                        type="button"
                        size="sm"
                        variant={gw.is_authorized ? "outline" : "default"}
                        disabled={busyProvider === gw.provider}
                        onClick={() => void handleGatewayToggle(gw)}
                      >
                        {busyProvider === gw.provider && <Loader2 className="mr-1.5 size-3.5 animate-spin" />}
                        {gw.is_authorized ? "Disconnect" : "Verify & Connect"}
                      </Button>
                    </div>
                  </CardContent>
                </Card>
              ))}
            </div>
          </div>

          {/* Recent Transactions */}
          <Card className="rounded-2xl border-border bg-card">
            <CardHeader className="pb-3">
              <CardTitle className="flex items-center gap-2 text-base">
                <Receipt className="size-4 text-primary" />
                Recent Sandbox Transactions
              </CardTitle>
            </CardHeader>
            <CardContent>
              {overview.recent_invoices.length === 0 ? (
                <p className="py-4 text-xs text-muted-foreground">
                  No transactions recorded yet. Connect Stripe or PayPal Sandbox above, then subscribe from a customer workspace.
                </p>
              ) : (
                <div className="overflow-x-auto">
                  <table className="w-full text-left text-xs">
                    <thead>
                      <tr className="border-b border-border text-muted-foreground">
                        <th className="py-2 font-semibold">Invoice #</th>
                        <th className="py-2 font-semibold">Workspace</th>
                        <th className="py-2 font-semibold">Plan</th>
                        <th className="py-2 font-semibold">Gateway</th>
                        <th className="py-2 font-semibold">Total</th>
                        <th className="py-2 font-semibold">Fee</th>
                        <th className="py-2 font-semibold">Status</th>
                        <th className="py-2 font-semibold">Date</th>
                      </tr>
                    </thead>
                    <tbody>
                      {overview.recent_invoices.map((inv) => (
                        <tr key={inv.id} className="border-b border-border/50">
                          <td className="py-2 font-mono">{inv.invoice_number}</td>
                          <td className="py-2 font-medium">{inv.workspace_name}</td>
                          <td className="py-2">{inv.plan_name}</td>
                          <td className="py-2 capitalize">{inv.gateway}</td>
                          <td className="py-2 font-semibold">${inv.total_usd.toFixed(2)}</td>
                          <td className="py-2 text-muted-foreground">${inv.gateway_fee_usd.toFixed(2)}</td>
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
        </>
      )}
    </div>
  );
}

export default function AdminBillingPage() {
  return (
    <RouteGuard allowedRoles={["super_admin"]}>
      <SuperAdminBillingContent />
    </RouteGuard>
  );
}
