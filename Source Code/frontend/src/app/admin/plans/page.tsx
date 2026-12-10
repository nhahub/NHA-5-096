"use client";

import { useCallback, useEffect, useState, type FormEvent } from "react";
import { useRouter } from "next/navigation";
import { Building2, Check, Loader2, MessageSquare, Mic, Package, Pencil, Percent, PhoneCall, X } from "lucide-react";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { ADMIN_ROUTES } from "@/config/routes";
import { useAuth } from "@/features/auth/auth-context";
import { ApiError, api } from "@/lib/api";

interface AdminPlan {
  id: string;
  slug: string;
  name: string;
  category: string;
  scope: "per_workspace" | "all_workspaces";
  agent_mode: "text_only" | "text_voice";
  price_usd: string;
  discount_percent: number;
  effective_price_usd: string;
  contact_sales: boolean;
  description: string;
  features: string[];
  is_active: boolean;
  sort_order: number;
  subscriber_count: number;
}

export default function AdminPlansPage() {
  const { user, isLoading: authLoading } = useAuth();
  const router = useRouter();
  const isSuperAdmin = user?.role === "super_admin";

  const [plans, setPlans] = useState<AdminPlan[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);

  const [editing, setEditing] = useState<AdminPlan | null>(null);
  const [editName, setEditName] = useState("");
  const [editPrice, setEditPrice] = useState("0");
  const [editDiscount, setEditDiscount] = useState(0);
  const [editContactSales, setEditContactSales] = useState(false);
  const [editDescription, setEditDescription] = useState("");
  const [editActive, setEditActive] = useState(true);
  const [saving, setSaving] = useState(false);

  useEffect(() => {
    if (!authLoading && user && !isSuperAdmin) {
      router.replace(ADMIN_ROUTES.dashboard);
    }
  }, [authLoading, user, isSuperAdmin, router]);

  const load = useCallback(async () => {
    if (!isSuperAdmin) return;
    setLoading(true);
    setError(null);
    try {
      setPlans(await api.get<AdminPlan[]>("/admin/plans"));
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Could not load plans.");
    } finally {
      setLoading(false);
    }
  }, [isSuperAdmin]);

  useEffect(() => {
    void Promise.resolve().then(() => load());
  }, [load]);

  function openEdit(p: AdminPlan) {
    setEditing(p);
    setEditName(p.name);
    setEditPrice(String(Number(p.price_usd)));
    setEditDiscount(p.discount_percent);
    setEditContactSales(p.contact_sales);
    setEditDescription(p.description);
    setEditActive(p.is_active);
  }

  async function saveEdit(e: FormEvent<HTMLFormElement>) {
    e.preventDefault();
    if (!editing) return;
    setSaving(true);
    setError(null);
    setNotice(null);
    try {
      await api.patch(`/admin/plans/${editing.id}`, {
        name: editName.trim(),
        price_usd: Number(editPrice),
        discount_percent: Number(editDiscount),
        contact_sales: editContactSales,
        description: editDescription.trim(),
        is_active: editActive,
      });
      setEditing(null);
      setNotice("Plan pricing & settings updated. Changes are live on the Landing Page and Customer Billing.");
      await load();
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Could not update plan.");
    } finally {
      setSaving(false);
    }
  }

  if (authLoading || !isSuperAdmin) {
    return (
      <div className="flex justify-center py-16 text-sm text-muted-foreground">
        {authLoading ? <Loader2 className="size-5 animate-spin" /> : "Forbidden — Super Admin only."}
      </div>
    );
  }

  const whatsappPlans = plans.filter((p) => p.category === "whatsapp");
  const perWorkspace = whatsappPlans.filter((p) => p.scope === "per_workspace");
  const allWorkspaces = whatsappPlans.filter((p) => p.scope === "all_workspaces");

  function renderPlanCard(plan: AdminPlan) {
    const hasDiscount = plan.discount_percent > 0 && !plan.contact_sales;
    return (
      <Card key={plan.id} className="flex flex-col justify-between border-border/80 bg-card">
        <CardHeader className="space-y-2">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <Badge variant="outline" className="gap-1">
              {plan.agent_mode === "text_voice" ? (
                <>
                  <Mic className="size-3" /> Text &amp; Voice Agent
                </>
              ) : (
                <>
                  <MessageSquare className="size-3" /> Text Agent Only
                </>
              )}
            </Badge>
            <div className="flex items-center gap-1.5">
              {hasDiscount && (
                <Badge className="bg-amber-500/20 text-amber-800 dark:text-amber-200">
                  <Percent className="mr-1 size-3" />
                  {plan.discount_percent}% OFF
                </Badge>
              )}
              <Badge variant={plan.is_active ? "default" : "secondary"}>
                {plan.is_active ? "Active" : "Hidden"}
              </Badge>
            </div>
          </div>

          <CardTitle className="text-base">{plan.name}</CardTitle>
          <CardDescription>{plan.description}</CardDescription>

          <div className="pt-1">
            {plan.contact_sales ? (
              <p className="flex items-center gap-1.5 text-lg font-bold text-primary">
                <PhoneCall className="size-4" />
                Contact NEXUS Team (Custom Offer)
              </p>
            ) : (
              <div className="flex items-baseline gap-2">
                <span className="text-2xl font-extrabold tabular-nums text-foreground">
                  ${Number(plan.effective_price_usd).toFixed(2)}
                </span>
                {hasDiscount && (
                  <span className="text-sm text-muted-foreground line-through tabular-nums">
                    ${Number(plan.price_usd).toFixed(2)}
                  </span>
                )}
                <span className="text-xs text-muted-foreground">/ month / workspace</span>
              </div>
            )}
          </div>
        </CardHeader>

        <CardContent className="space-y-4">
          <div className="flex items-center justify-between rounded-xl border border-border/70 bg-surface/40 px-3 py-2 text-xs">
            <span className="flex items-center gap-1.5 text-muted-foreground">
              <Building2 className="size-3.5 text-primary" />
              Subscribed Workspaces
            </span>
            <span className="font-bold tabular-nums text-foreground">{plan.subscriber_count}</span>
          </div>

          <ul className="space-y-1.5 text-xs text-muted-foreground">
            {plan.features.map((f) => (
              <li key={f} className="flex items-start gap-2">
                <Check className="mt-0.5 size-3.5 shrink-0 text-primary" />
                <span>{f}</span>
              </li>
            ))}
          </ul>

          <Button type="button" variant="outline" size="sm" className="w-full" onClick={() => openEdit(plan)}>
            <Pencil className="mr-1.5 size-3.5" />
            Edit Pricing &amp; Discount
          </Button>
        </CardContent>
      </Card>
    );
  }

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div>
          <h1 className="flex items-center gap-2 text-xl font-bold tracking-tight text-foreground">
            <Package className="size-5 text-primary" /> Plans &amp; Pricing
          </h1>
          <p className="text-sm text-muted-foreground">
            Super Admin only. Manage WhatsApp plans, pricing, discounts, and see how many workspaces are subscribed to each plan.
          </p>
        </div>
        <div className="flex items-center gap-2">
          <Badge className="bg-primary/15 text-primary dark:text-lime-300">Category: WhatsApp</Badge>
        </div>
      </div>

      {notice && (
        <p className="rounded-lg border border-lime-500/30 bg-lime-50 px-3 py-2 text-xs text-lime-800 dark:bg-lime-950/60 dark:text-lime-200">
          {notice}
        </p>
      )}
      {error && (
        <p className="rounded-lg border border-red-500/30 bg-red-50 px-3 py-2 text-xs text-red-700 dark:bg-red-950/50 dark:text-red-200">
          {error}
        </p>
      )}

      {loading ? (
        <div className="flex justify-center py-12 text-muted-foreground">
          <Loader2 className="size-5 animate-spin" />
        </div>
      ) : (
        <div className="space-y-8">
          <div className="space-y-3">
            <div>
              <h2 className="text-base font-semibold text-foreground">WhatsApp · Per Workspace Plans</h2>
              <p className="text-xs text-muted-foreground">
                Billed individually per business workspace (Text Only vs Text &amp; Voice).
              </p>
            </div>
            <div className="grid gap-4 md:grid-cols-2">{perWorkspace.map(renderPlanCard)}</div>
          </div>

          <div className="space-y-3">
            <div>
              <h2 className="text-base font-semibold text-foreground">WhatsApp · All Workspaces Plans</h2>
              <p className="text-xs text-muted-foreground">
                Covers all business workspaces under an owner — requires contacting the NEXUS team for a custom offer.
              </p>
            </div>
            <div className="grid gap-4 md:grid-cols-2">{allWorkspaces.map(renderPlanCard)}</div>
          </div>
        </div>
      )}

      {editing && (
        <div
          role="dialog"
          aria-modal="true"
          className="fixed inset-0 z-50 flex items-center justify-center bg-black/50 p-4 backdrop-blur-xs"
          onClick={() => setEditing(null)}
        >
          <Card className="w-full max-w-xl border-border bg-card p-2 shadow-2xl" onClick={(e) => e.stopPropagation()}>
            <CardHeader className="flex flex-row items-start justify-between gap-3">
              <div>
                <CardTitle className="text-base">Edit Plan: {editing.name}</CardTitle>
                <CardDescription>Adjust pricing, discount percentage, or visibility.</CardDescription>
              </div>
              <Button type="button" variant="ghost" size="icon" onClick={() => setEditing(null)}>
                <X className="size-4" />
              </Button>
            </CardHeader>
            <CardContent>
              <form onSubmit={(e) => void saveEdit(e)} className="space-y-4">
                <div className="grid gap-1.5">
                  <Label htmlFor="plan-name">Plan Name</Label>
                  <Input id="plan-name" required value={editName} onChange={(e) => setEditName(e.target.value)} />
                </div>
                <div className="grid gap-4 sm:grid-cols-2">
                  <div className="grid gap-1.5">
                    <Label htmlFor="plan-price">Monthly Price (USD)</Label>
                    <Input
                      id="plan-price"
                      type="number"
                      min={0}
                      step="0.01"
                      disabled={editContactSales}
                      value={editPrice}
                      onChange={(e) => setEditPrice(e.target.value)}
                    />
                  </div>
                  <div className="grid gap-1.5">
                    <Label htmlFor="plan-discount">Discount (%)</Label>
                    <Input
                      id="plan-discount"
                      type="number"
                      min={0}
                      max={90}
                      disabled={editContactSales}
                      value={editDiscount}
                      onChange={(e) => setEditDiscount(Number(e.target.value))}
                    />
                  </div>
                </div>
                <div className="grid gap-1.5">
                  <Label htmlFor="plan-desc">Description</Label>
                  <Input
                    id="plan-desc"
                    value={editDescription}
                    onChange={(e) => setEditDescription(e.target.value)}
                  />
                </div>
                <div className="flex flex-wrap gap-6 text-sm">
                  <label className="flex items-center gap-2">
                    <input
                      type="checkbox"
                      checked={editContactSales}
                      onChange={(e) => setEditContactSales(e.target.checked)}
                      className="size-4 accent-primary"
                    />
                    Contact NEXUS Team (Custom Offer)
                  </label>
                  <label className="flex items-center gap-2">
                    <input
                      type="checkbox"
                      checked={editActive}
                      onChange={(e) => setEditActive(e.target.checked)}
                      className="size-4 accent-primary"
                    />
                    Active / Visible
                  </label>
                </div>
                <div className="flex justify-end gap-2 border-t border-border/60 pt-3">
                  <Button type="button" variant="ghost" onClick={() => setEditing(null)}>
                    Cancel
                  </Button>
                  <Button type="submit" disabled={saving}>
                    {saving ? "Saving..." : "Save Plan"}
                  </Button>
                </div>
              </form>
            </CardContent>
          </Card>
        </div>
      )}
    </div>
  );
}
