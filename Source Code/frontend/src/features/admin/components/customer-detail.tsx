"use client";

import Link from "next/link";
import { useCallback, useEffect, useState } from "react";
import { ArrowLeft, Ban, Building2, Loader2, MailWarning, RotateCcw, ShieldAlert } from "lucide-react";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { ADMIN_ROUTES } from "@/config/routes";
import { useAuth } from "@/features/auth/auth-context";
import { SeverityBadge } from "@/features/admin/components/moderation-dashboard";
import {
  WHATSAPP_LABELS,
  formatAgo,
  formatCount,
  type CustomerDetail as Detail,
  type CustomerUser,
} from "@/features/admin/customers-types";
import {
  ACTION_LABELS,
  CATEGORY_LABELS,
  DEFAULT_WARNING,
  SOURCE_LABELS,
  formatWhen,
  type FlagCategory,
  type FlagSource,
  type ModerationAction,
} from "@/features/admin/moderation-types";
import { ApiError, api } from "@/lib/api";

function Stat({ label, value, hint }: { label: string; value: string; hint?: string }) {
  return (
    <div className="rounded-xl border border-border p-3">
      <p className="text-lg font-bold tabular-nums text-foreground">{value}</p>
      <p className="text-xs text-muted-foreground">{label}</p>
      {hint && <p className="text-xs text-muted-foreground">{hint}</p>}
    </div>
  );
}

function Row({ label, children }: { label: string; children: React.ReactNode }) {
  return (
    <div className="flex justify-between gap-3 py-1.5 text-sm">
      <span className="text-muted-foreground">{label}</span>
      <span className="text-right text-foreground">{children}</span>
    </div>
  );
}

export function CustomerDetail({ id }: { id: string }) {
  const { user } = useAuth();
  const isSuperAdmin = user?.role === "super_admin";
  const [data, setData] = useState<Detail | null>(null);
  const [loading, setLoading] = useState(true);
  const [busy, setBusy] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);

  const load = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      setData(await api.get<Detail>(`/admin/customers/${id}`));
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Could not load this customer.");
    } finally {
      setLoading(false);
    }
  }, [id]);

  useEffect(() => {
    void Promise.resolve().then(() => load());
  }, [load]);

  async function act(key: string, done: string, call: () => Promise<unknown>) {
    setBusy(key);
    setError(null);
    setNotice(null);
    try {
      await call();
      setNotice(done);
      await load();
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "That did not work. Try again.");
    } finally {
      setBusy(null);
    }
  }

  function warn(u: CustomerUser) {
    const message = window.prompt(`Message to ${u.email} (shown in their notifications):`, DEFAULT_WARNING);
    if (!message || message.trim().length < 5) return;
    void act(`warn:${u.id}`, `Warning sent to ${u.email}.`, () =>
      api.post(`/admin/moderation/users/${u.id}/warn`, { message: message.trim() }),
    );
  }

  function ban(u: CustomerUser) {
    const reason = window.prompt(`Why are you banning ${u.email}? They will not be able to log in.`);
    if (!reason || reason.trim().length < 3) return;
    void act(`ban:${u.id}`, `${u.email} is banned.`, () =>
      api.post(`/admin/moderation/users/${u.id}/ban`, { reason: reason.trim() }),
    );
  }

  function unban(u: CustomerUser) {
    if (!window.confirm(`Lift the ban on ${u.email}?`)) return;
    void act(`unban:${u.id}`, `Ban lifted for ${u.email}.`, () =>
      api.post(`/admin/moderation/users/${u.id}/unban`, { reason: "" }),
    );
  }

  function suspend() {
    if (!data) return;
    const reason = window.prompt(
      `Suspend ${data.name}? Every user is locked out and the AI agent stops. Reason:`,
    );
    if (!reason || reason.trim().length < 3) return;
    void act("suspend", "Workspace suspended.", () =>
      api.post(`/admin/moderation/tenants/${data.id}/suspend`, { reason: reason.trim() }),
    );
  }

  function restore() {
    if (!data || !window.confirm(`Restore ${data.name}? Users can log in again; the agent stays off.`)) return;
    void act("restore", "Workspace restored. The owner must turn the agent back on.", () =>
      api.post(`/admin/moderation/tenants/${data.id}/unsuspend`, { reason: "" }),
    );
  }

  if (!data) {
    return (
      <div className="space-y-4">
        <Link href={ADMIN_ROUTES.customers} className="inline-flex items-center gap-1 text-sm text-muted-foreground hover:text-primary">
          <ArrowLeft className="size-4" /> Customers
        </Link>
        {loading ? (
          <div className="flex justify-center py-16 text-muted-foreground">
            <Loader2 className="size-5 animate-spin" />
          </div>
        ) : (
          <p role="alert" className="text-sm text-destructive">{error ?? "Customer not found."}</p>
        )}
      </div>
    );
  }

  const { usage, settings } = data;
  const whatsapp = data.channels.find((c) => c.channel === "whatsapp");

  return (
    <div className="space-y-6">
      <Link href={ADMIN_ROUTES.customers} className="inline-flex items-center gap-1 text-sm text-muted-foreground hover:text-primary">
        <ArrowLeft className="size-4" /> Customers
      </Link>

      <div className="flex flex-wrap items-start justify-between gap-3">
        <div>
          <h1 className="flex items-center gap-2 text-xl font-bold tracking-tight text-foreground">
            <Building2 className="size-5 text-primary" />
            <span dir="auto">{settings?.company_name || data.name}</span>
            {data.suspended_at && (
              <Badge variant="outline" className="border-destructive/30 bg-destructive/10 text-destructive">
                Suspended
              </Badge>
            )}
          </h1>
          <p className="text-sm text-muted-foreground">
            Workspace “<span dir="auto">{data.name}</span>” · joined {formatWhen(data.created_at)} · last active{" "}
            {formatAgo(usage.last_activity_at).toLowerCase()}
          </p>
          {data.suspended_at && (
            <p className="mt-1 text-sm text-destructive">
              Suspended {formatWhen(data.suspended_at)}
              {data.suspended_reason && <>: <span dir="auto">{data.suspended_reason}</span></>}
            </p>
          )}
        </div>
        {isSuperAdmin && (
          data.suspended_at ? (
            <Button variant="outline" onClick={restore} disabled={busy !== null}>
              <RotateCcw className="size-4" /> Restore workspace
            </Button>
          ) : (
            <Button variant="outline" className="text-destructive" onClick={suspend} disabled={busy !== null}>
              <ShieldAlert className="size-4" /> Suspend workspace
            </Button>
          )
        )}
      </div>

      {error && (
        <p role="alert" className="rounded-lg border border-destructive/30 bg-destructive/10 px-3 py-2 text-sm text-destructive">
          {error}
        </p>
      )}
      {notice && (
        <p role="status" className="rounded-lg border border-primary/30 bg-primary/5 px-3 py-2 text-sm text-foreground">
          {notice}
        </p>
      )}

      <div className="grid grid-cols-2 gap-3 md:grid-cols-4">
        <Stat label="Leads" value={formatCount(usage.leads_total)} />
        <Stat
          label="Messages sent"
          value={formatCount(usage.messages_sent_total)}
          hint={`${usage.messages_sent_7d} this week`}
        />
        <Stat
          label="Replies received"
          value={formatCount(usage.messages_received_total)}
          hint={`${usage.messages_received_7d} this week`}
        />
        <Stat
          label="AI runs this week"
          value={formatCount(usage.runs_7d)}
          hint={`${usage.runs_failed_7d} failed · ${usage.messages_failed_7d} msgs failed`}
        />
      </div>

      <div className="grid gap-4 lg:grid-cols-3">
        <Card className="lg:col-span-2">
          <CardHeader>
            <CardTitle className="text-base">Users</CardTitle>
            <CardDescription>
              Everyone who can log in to this workspace. Warn and ban act on one person; suspending the workspace
              locks out everyone.
            </CardDescription>
          </CardHeader>
          <CardContent>
            <ul className="divide-y divide-border">
              {data.users.map((u) => (
                <li key={u.id} className="flex flex-wrap items-center justify-between gap-2 py-2.5">
                  <div className="min-w-0">
                    <p dir="auto" className="font-medium">
                      {u.full_name || "—"} <span className="text-xs font-normal capitalize text-muted-foreground">({u.role})</span>
                    </p>
                    <p className="text-xs text-muted-foreground">{u.email}</p>
                    {u.banned_at && (
                      <p className="text-xs text-destructive">
                        Banned {formatWhen(u.banned_at)}
                        {u.banned_reason && <>: <span dir="auto">{u.banned_reason}</span></>}
                      </p>
                    )}
                  </div>
                  <div className="flex flex-wrap gap-1.5">
                    <Button size="sm" variant="outline" disabled={busy !== null} onClick={() => warn(u)}>
                      <MailWarning className="size-3.5" /> Warn
                    </Button>
                    {u.banned_at ? (
                      isSuperAdmin && (
                        <Button size="sm" variant="outline" disabled={busy !== null} onClick={() => unban(u)}>
                          <RotateCcw className="size-3.5" /> Lift ban
                        </Button>
                      )
                    ) : (
                      <Button size="sm" variant="outline" className="text-destructive" disabled={busy !== null} onClick={() => ban(u)}>
                        <Ban className="size-3.5" /> Ban
                      </Button>
                    )}
                  </div>
                </li>
              ))}
            </ul>
          </CardContent>
        </Card>

        <Card>
          <CardHeader>
            <CardTitle className="text-base">Setup</CardTitle>
          </CardHeader>
          <CardContent className="divide-y divide-border">
            <Row label="AI agent">{settings?.agent_enabled ? "On" : "Off"}</Row>
            <Row label="Onboarding">{settings?.onboarding_completed ? "Done" : "Not finished"}</Row>
            <Row label="Approval mode">{settings?.autonomy_mode.replace(/_/g, " ") ?? "—"}</Row>
            <Row label="Demo mode">{settings?.demo_mode ? "On (test phone only)" : "Off"}</Row>
            <Row label="Language">{settings?.language ?? "—"}</Row>
            <Row label="Website">
              {settings?.website ? (
                <a href={settings.website} target="_blank" rel="noopener noreferrer nofollow" className="hover:text-primary">
                  {settings.website.replace(/^https?:\/\//, "")}
                </a>
              ) : (
                "—"
              )}
            </Row>
            <Row label="WhatsApp">
              <span className={whatsapp?.status === "error" ? "text-destructive" : undefined}>
                {WHATSAPP_LABELS[whatsapp?.status ?? "not_set_up"] ?? whatsapp?.status}
              </span>
            </Row>
            {whatsapp?.last_error && <p className="py-1.5 text-xs text-destructive">{whatsapp.last_error}</p>}
            <Row label="LLM cost (30 d)">${Number(usage.llm_cost_usd_30d).toFixed(2)}</Row>
          </CardContent>
        </Card>
      </div>

      <div className="grid gap-4 lg:grid-cols-2">
        <Card>
          <CardHeader>
            <CardTitle className="text-base">Leads by status</CardTitle>
          </CardHeader>
          <CardContent>
            {usage.leads_total === 0 ? (
              <p className="py-4 text-center text-sm text-muted-foreground">No leads yet.</p>
            ) : (
              <ul className="space-y-1.5">
                {Object.entries(usage.leads_by_status)
                  .sort((a, b) => b[1] - a[1])
                  .map(([status, n]) => (
                    <li key={status} className="flex items-center gap-3 text-sm">
                      <span className="w-28 shrink-0 capitalize text-muted-foreground">{status.replace(/_/g, " ")}</span>
                      <div className="h-2 flex-1 rounded-full bg-muted">
                        <div className="h-2 rounded-full bg-primary" style={{ width: `${(n / usage.leads_total) * 100}%` }} />
                      </div>
                      <span className="w-10 text-right tabular-nums">{n}</span>
                    </li>
                  ))}
              </ul>
            )}
          </CardContent>
        </Card>

        <Card>
          <CardHeader>
            <CardTitle className="text-base">Moderation flags</CardTitle>
            <CardDescription>Latest 10. Open one to see the full text and act on it.</CardDescription>
          </CardHeader>
          <CardContent>
            {data.flags.length === 0 ? (
              <p className="py-4 text-center text-sm text-muted-foreground">No flags.</p>
            ) : (
              <ul className="divide-y divide-border">
                {data.flags.map((f) => (
                  <li key={f.id}>
                    <Link href={`${ADMIN_ROUTES.moderation}/${f.id}`} className="block space-y-1 py-2.5 hover:text-primary">
                      <div className="flex flex-wrap items-center gap-1.5 text-xs">
                        <SeverityBadge severity={f.severity} />
                        <span className="capitalize text-muted-foreground">{f.status}</span>
                        <span className="text-muted-foreground">· {SOURCE_LABELS[f.source as FlagSource] ?? f.source}</span>
                        <span className="text-muted-foreground">· {formatWhen(f.created_at)}</span>
                      </div>
                      <p className="text-xs text-muted-foreground">
                        {f.categories.map((c) => CATEGORY_LABELS[c as FlagCategory] ?? c).join(", ")}
                      </p>
                      <p dir="auto" className="line-clamp-2 text-sm">{f.excerpt}</p>
                    </Link>
                  </li>
                ))}
              </ul>
            )}
          </CardContent>
        </Card>
      </div>

      <Card>
        <CardHeader>
          <CardTitle className="text-base">Admin history</CardTitle>
          <CardDescription>Warnings, bans and suspensions for this workspace.</CardDescription>
        </CardHeader>
        <CardContent>
          {data.history.length === 0 ? (
            <p className="py-4 text-center text-sm text-muted-foreground">No admin actions yet.</p>
          ) : (
            <ul className="divide-y divide-border">
              {data.history.map((h) => (
                <li key={h.id} className="py-2.5 text-sm">
                  <p>
                    <span className="font-medium">
                      {ACTION_LABELS[h.action as ModerationAction["action"]] ?? h.action}
                    </span>
                    {h.target_email && <span className="text-muted-foreground"> · {h.target_email}</span>}
                  </p>
                  <p className="text-xs text-muted-foreground">
                    by {h.actor_email ?? "unknown"} · {formatWhen(h.created_at)}
                  </p>
                  {h.message && <p dir="auto" className="mt-1 line-clamp-2 text-xs">{h.message}</p>}
                </li>
              ))}
            </ul>
          )}
        </CardContent>
      </Card>
    </div>
  );
}
