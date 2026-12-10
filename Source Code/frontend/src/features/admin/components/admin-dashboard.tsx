"use client";

import Link from "next/link";
import { useCallback, useEffect, useState } from "react";
import {
  Activity,
  AlertTriangle,
  Bot,
  Building2,
  ChevronRight,
  Cpu,
  DatabaseBackup,
  DollarSign,
  Flag,
  Globe,
  HardDrive,
  LifeBuoy,
  Loader2,
  Mail,
  MessageSquare,
  RefreshCw,
  ShieldAlert,
  UserCog,
  Users,
} from "lucide-react";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { Input } from "@/components/ui/input";
import { ADMIN_ROUTES, PROFILE_ROUTE } from "@/config/routes";
import { useAuth } from "@/features/auth/auth-context";
import {
  formatCount,
  type AdminOverview,
  type BackupItemOut,
  type DayPoint,
} from "@/features/admin/customers-types";
import { formatWhen } from "@/features/admin/moderation-types";
import { ApiError, api } from "@/lib/api";
import { cn } from "@/lib/utils";

function Kpi({
  label,
  value,
  hint,
  icon: Icon,
  tone,
  href,
}: {
  label: string;
  value: string;
  hint?: string;
  icon: typeof Users;
  tone?: string;
  href?: string;
}) {
  const body = (
    <Card className={cn("h-full", href && "transition-colors hover:border-primary/40")}>
      <CardContent className="flex items-start gap-3 py-4">
        <div className={cn("rounded-xl bg-muted p-2.5", tone)}>
          <Icon className="size-4" />
        </div>
        <div className="min-w-0">
          <p className="text-2xl font-bold tabular-nums text-foreground">{value}</p>
          <p className="text-xs font-medium text-foreground">{label}</p>
          {hint && <p className="mt-0.5 text-xs text-muted-foreground">{hint}</p>}
        </div>
      </CardContent>
    </Card>
  );
  return href ? (
    <Link href={href} className="block h-full rounded-xl focus-visible:ring-2 focus-visible:ring-ring">
      {body}
    </Link>
  ) : (
    body
  );
}

function shortDay(day: string): string {
  return new Date(`${day}T00:00:00Z`).toLocaleDateString(undefined, { month: "short", day: "numeric", timeZone: "UTC" });
}

/** One measure over 14 days: single-hue bars on a baseline, hover shows the exact value. */
function DailyBars({ title, points, pick }: { title: string; points: DayPoint[]; pick: (p: DayPoint) => number }) {
  const [hover, setHover] = useState<number | null>(null);
  const values = points.map(pick);
  const max = Math.max(1, ...values);
  const total = values.reduce((a, b) => a + b, 0);
  const shown = hover ?? values.length - 1;
  return (
    <div className="space-y-2">
      <div className="flex items-baseline justify-between gap-2">
        <p className="text-sm font-medium text-foreground">{title}</p>
        <p className="text-xs text-muted-foreground tabular-nums">
          {formatCount(total)} in 14 days
        </p>
      </div>
      <div
        className="relative flex h-28 items-end gap-[2px] border-b border-border"
        role="img"
        aria-label={`${title}: ${total} in the last 14 days`}
        onMouseLeave={() => setHover(null)}
      >
        {values.map((v, i) => (
          <div
            key={points[i].day}
            className="group flex h-full flex-1 cursor-default items-end"
            onMouseEnter={() => setHover(i)}
          >
            <div
              className={cn(
                "w-full rounded-t-[4px] bg-primary transition-opacity",
                hover !== null && hover !== i && "opacity-40",
              )}
              style={{ height: v === 0 ? 0 : `max(${(v / max) * 100}%, 3px)` }}
            />
          </div>
        ))}
      </div>
      <p className="text-xs text-muted-foreground tabular-nums" aria-live="polite">
        {shortDay(points[shown].day)}: <span className="font-medium text-foreground">{formatCount(values[shown])}</span>
      </p>
    </div>
  );
}

function ActivityTable({ points }: { points: DayPoint[] }) {
  return (
    <div className="overflow-x-auto">
      <table className="w-full text-sm">
        <thead>
          <tr className="border-b border-border text-left text-xs text-muted-foreground">
            <th className="py-1.5 pr-3 font-medium">Day</th>
            <th className="py-1.5 pr-3 text-right font-medium">Messages sent</th>
            <th className="py-1.5 pr-3 text-right font-medium">Replies received</th>
            <th className="py-1.5 text-right font-medium">New workspaces</th>
          </tr>
        </thead>
        <tbody className="tabular-nums">
          {[...points].reverse().map((p) => (
            <tr key={p.day} className="border-b border-border/60 last:border-0">
              <td className="py-1.5 pr-3">{shortDay(p.day)}</td>
              <td className="py-1.5 pr-3 text-right">{p.messages_sent}</td>
              <td className="py-1.5 pr-3 text-right">{p.messages_received}</td>
              <td className="py-1.5 text-right">{p.signups}</td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

export function AdminDashboard() {
  const { user } = useAuth();
  const isSuperAdmin = user?.role === "super_admin";

  const [data, setData] = useState<AdminOverview | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [asTable, setAsTable] = useState(false);
  const [creatingBackup, setCreatingBackup] = useState(false);
  const [flaggingId, setFlaggingId] = useState<string | null>(null);
  const [flagNote, setFlagNote] = useState("");
  const [backupNotice, setBackupNotice] = useState<string | null>(null);

  const load = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      setData(await api.get<AdminOverview>("/admin/overview"));
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Could not load the dashboard.");
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    void Promise.resolve().then(() => load());
  }, [load]);

  async function handleCreateBackup() {
    setCreatingBackup(true);
    setBackupNotice(null);
    setError(null);
    try {
      const created = await api.post<BackupItemOut>("/admin/backups", {});
      setBackupNotice(
        `Backup created (${(created.size_bytes / 1024).toFixed(1)} KB)${
          created.drive_synced ? " and queued for Google Drive." : " on server."
        }`,
      );
      await load();
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Could not create backup.");
    } finally {
      setCreatingBackup(false);
    }
  }

  async function handleFlagBackup(id: string) {
    if (flagNote.trim().length < 3) return;
    setError(null);
    try {
      await api.post(`/admin/backups/${id}/flag`, { issue_note: flagNote.trim() });
      setFlaggingId(null);
      setFlagNote("");
      setBackupNotice("Backup issue flagged for review.");
      await load();
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Could not flag backup issue.");
    }
  }

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div>
          <h1 className="text-xl font-bold tracking-tight text-foreground">
            {isSuperAdmin ? "Super Admin Dashboard" : "Admin Dashboard"}
          </h1>
          <p className="text-sm text-muted-foreground">
            Platform health, customer activity, support queue, and operations at a glance.
          </p>
        </div>
        <div className="flex flex-wrap items-center gap-2">
          <Button size="sm" variant="outline" render={<Link href={ADMIN_ROUTES.support} />}>
            <LifeBuoy className="mr-1.5 size-4" />
            Support
            {data && data.tickets_needs_reply > 0 && (
              <Badge className="ml-1.5 bg-amber-500/20 px-1.5 py-0 text-[10px] text-amber-700 dark:text-amber-300">
                {data.tickets_needs_reply}
              </Badge>
            )}
          </Button>
          {isSuperAdmin && (
            <>
              <Button size="sm" variant="outline" render={<Link href={ADMIN_ROUTES.llmProviders} />}>
                <Cpu className="mr-1.5 size-4" />
                LLM Providers
              </Button>
              <Button size="sm" variant="outline" render={<Link href={ADMIN_ROUTES.searchSources} />}>
                <Globe className="mr-1.5 size-4" />
                Search Sources
              </Button>
              <Button size="sm" variant="outline" render={<Link href={ADMIN_ROUTES.billing} />}>
                <DollarSign className="mr-1.5 size-4" />
                Billing
              </Button>
            </>
          )}
          <Button size="sm" variant="outline" onClick={() => void load()} disabled={loading}>
            {loading ? <Loader2 className="mr-1.5 size-3.5 animate-spin" /> : <RefreshCw className="mr-1.5 size-3.5" />}
            Refresh
          </Button>
        </div>
      </div>

      {error && (
        <p role="alert" className="rounded-lg border border-destructive/30 bg-destructive/10 px-3 py-2 text-sm text-destructive">
          {error}
        </p>
      )}

      {!data ? (
        loading && (
          <div className="flex justify-center py-16 text-muted-foreground">
            <Loader2 className="size-5 animate-spin" />
          </div>
        )
      ) : (
        <>
          <div className="grid grid-cols-2 gap-3 lg:grid-cols-4">
            <Kpi
              label="Customer workspaces"
              value={formatCount(data.workspaces_total)}
              hint={`+${data.workspaces_new_7d} this week · ${data.workspaces_active_7d} active`}
              icon={Building2}
              href={ADMIN_ROUTES.customers}
            />
            <Kpi
              label="Customer users"
              value={formatCount(data.users_total)}
              hint={data.users_banned ? `${data.users_banned} banned` : "None banned"}
              icon={Users}
            />
            <Kpi
              label="Messages this week"
              value={formatCount(data.messages_sent_7d)}
              hint={`${formatCount(data.messages_received_7d)} replies received`}
              icon={MessageSquare}
            />
            <Kpi
              label="Open moderation flags"
              value={formatCount(data.open_flags)}
              hint={`${data.open_high_flags} high severity`}
              icon={ShieldAlert}
              tone={data.open_high_flags ? "text-destructive" : undefined}
              href={ADMIN_ROUTES.moderation}
            />
            <Kpi
              label="AI agents on"
              value={formatCount(data.agents_enabled)}
              hint={`${data.whatsapp_connected} WhatsApp connected`}
              icon={Bot}
            />
            <Kpi
              label="Leads"
              value={formatCount(data.leads_total)}
              hint={`+${formatCount(data.leads_new_7d)} this week`}
              icon={Users}
            />
            <Kpi
              label="AI runs this week"
              value={formatCount(data.runs_7d)}
              hint={
                isSuperAdmin && data.llm_cost_usd_30d !== null
                  ? `${data.runs_failed_7d} failed · $${Number(data.llm_cost_usd_30d).toFixed(2)} LLM cost (30 d)`
                  : `${data.runs_failed_7d} failed`
              }
              icon={Bot}
              tone={data.runs_failed_7d ? "text-amber-600 dark:text-amber-300" : undefined}
            />
            <Kpi
              label="Tickets waiting reply"
              value={formatCount(data.tickets_needs_reply)}
              hint={data.tickets_urgent ? `${data.tickets_urgent} urgent` : "Support queue"}
              icon={LifeBuoy}
              tone={data.tickets_needs_reply ? "text-amber-600 dark:text-amber-300" : undefined}
              href={ADMIN_ROUTES.support}
            />
          </div>

          <div className="grid gap-4 lg:grid-cols-2">
            <Card>
              <CardHeader>
                <CardTitle className="flex items-center gap-2 text-base">
                  <Activity className="size-4 text-primary" /> System Health & Providers
                </CardTitle>
                <CardDescription>
                  API latency {data.system_health.api_latency_ms} ms · PostgreSQL & Redis connectivity · Live provider status.
                </CardDescription>
              </CardHeader>
              <CardContent className="space-y-3">
                <div className="flex flex-wrap gap-2">
                  <Badge variant={data.system_health.db_ok ? "default" : "destructive"}>
                    PostgreSQL: {data.system_health.db_ok ? "Healthy" : "Down"}
                  </Badge>
                  <Badge variant={data.system_health.redis_ok ? "default" : "destructive"}>
                    Redis: {data.system_health.redis_ok ? "Healthy" : "Down"}
                  </Badge>
                  <Badge variant="outline">API Response: {data.system_health.api_latency_ms} ms</Badge>
                </div>

                <div className="grid gap-3 sm:grid-cols-2">
                  <div className="rounded-xl border border-border/70 bg-surface/40 p-3">
                    <div className="flex items-center justify-between">
                      <span className="text-xs font-semibold text-foreground">LLM Providers</span>
                      <Badge variant={data.system_health.llm_active > 0 ? "default" : "secondary"}>
                        {data.system_health.llm_active}/{data.system_health.llm_total} active
                      </Badge>
                    </div>
                    {data.system_health.llm_items.length === 0 ? (
                      <p className="mt-1.5 text-xs text-amber-600 dark:text-amber-300">
                        No LLM providers configured (mock fallback active).
                      </p>
                    ) : (
                      <ul className="mt-2 space-y-1">
                        {data.system_health.llm_items.slice(0, 4).map((p) => (
                          <li key={p.id} className="flex items-center justify-between text-xs">
                            <span className="truncate text-foreground">{p.name}</span>
                            <span className={p.status === "up" ? "text-emerald-600 dark:text-lime-300" : "text-destructive"}>
                              {p.status}
                            </span>
                          </li>
                        ))}
                      </ul>
                    )}
                  </div>

                  <div className="rounded-xl border border-border/70 bg-surface/40 p-3">
                    <div className="flex items-center justify-between">
                      <span className="text-xs font-semibold text-foreground">Search Sources</span>
                      <Badge variant={data.system_health.search_active > 0 ? "default" : "secondary"}>
                        {data.system_health.search_active}/{data.system_health.search_total} active
                      </Badge>
                    </div>
                    {data.system_health.search_items.length === 0 ? (
                      <p className="mt-1.5 text-xs text-amber-600 dark:text-amber-300">No search sources configured.</p>
                    ) : (
                      <ul className="mt-2 space-y-1">
                        {data.system_health.search_items.slice(0, 4).map((s) => (
                          <li key={s.id} className="flex items-center justify-between text-xs">
                            <span className="truncate text-foreground">{s.name}</span>
                            <span className={s.status === "up" ? "text-emerald-600 dark:text-lime-300" : "text-muted-foreground"}>
                              {s.status}
                            </span>
                          </li>
                        ))}
                      </ul>
                    )}
                  </div>
                </div>
              </CardContent>
            </Card>

            <Card>
              <CardHeader className="flex flex-row items-start justify-between gap-2">
                <div>
                  <CardTitle className="flex items-center gap-2 text-base">
                    <LifeBuoy className="size-4 text-primary" /> Support Waiting for Response
                  </CardTitle>
                  <CardDescription>Tickets where the customer sent the last message.</CardDescription>
                </div>
                <Button size="sm" variant="ghost" render={<Link href={ADMIN_ROUTES.support} />}>
                  View all
                </Button>
              </CardHeader>
              <CardContent>
                {data.unanswered_tickets.length === 0 ? (
                  <p className="py-6 text-center text-sm text-muted-foreground">
                    All support tickets have been answered.
                  </p>
                ) : (
                  <ul className="divide-y divide-border">
                    {data.unanswered_tickets.map((t) => (
                      <li key={t.id}>
                        <Link
                          href={ADMIN_ROUTES.supportDetail(t.id)}
                          className="flex items-center justify-between gap-3 py-2.5 hover:text-primary"
                        >
                          <div className="min-w-0">
                            <p className="truncate text-sm font-medium text-foreground">
                              #{t.number} · {t.subject}
                            </p>
                            <p className="text-xs text-muted-foreground">
                              {t.workspace_name} · {t.priority}
                            </p>
                          </div>
                          <span className="shrink-0 text-xs text-muted-foreground">
                            {formatWhen(t.last_message_at)}
                          </span>
                        </Link>
                      </li>
                    ))}
                  </ul>
                )}
              </CardContent>
            </Card>
          </div>

          <Card>
            <CardHeader className="flex flex-row flex-wrap items-start justify-between gap-3">
              <div>
                <CardTitle className="flex items-center gap-2 text-base">
                  <DatabaseBackup className="size-4 text-primary" /> Database Backups
                </CardTitle>
                <CardDescription>
                  Server retention: {data.backups.server_retention_days} days · Google Drive retention:{" "}
                  {data.backups.drive_retention_months} months
                  {data.backups.last_backup_at
                    ? ` · Last backup ${formatWhen(data.backups.last_backup_at)}`
                    : " · No backups created yet"}
                </CardDescription>
              </div>
              <Button size="sm" onClick={() => void handleCreateBackup()} disabled={creatingBackup}>
                {creatingBackup ? (
                  <Loader2 className="mr-1.5 size-3.5 animate-spin" />
                ) : (
                  <DatabaseBackup className="mr-1.5 size-3.5" />
                )}
                Create Backup Now
              </Button>
            </CardHeader>
            <CardContent className="space-y-4">
              {backupNotice && (
                <p className="rounded-lg border border-lime-500/30 bg-lime-50 px-3 py-2 text-xs text-lime-800 dark:bg-lime-950/60 dark:text-lime-200">
                  {backupNotice}
                </p>
              )}

              {isSuperAdmin && !data.backups.drive_connected && (
                <div className="flex flex-wrap items-center justify-between gap-3 rounded-xl border border-amber-500/30 bg-amber-50/70 p-3.5 dark:bg-amber-950/30">
                  <div className="space-y-0.5">
                    <p className="text-sm font-semibold text-foreground">
                      Connect Gmail to enable 6-month Google Drive backups
                    </p>
                    <p className="text-xs text-muted-foreground">
                      Backups are stored on the server for 7 days. Connect your Gmail in Profile so NEXUS also stores backups in your Google Drive ({data.backups.drive_folder_name}) for 6 months.
                    </p>
                  </div>
                  <Button size="sm" render={<Link href={PROFILE_ROUTE} />}>
                    <Mail className="mr-1.5 size-3.5" />
                    Connect Gmail
                  </Button>
                </div>
              )}

              {isSuperAdmin && data.backups.drive_connected && (
                <div className="flex items-center gap-2 rounded-xl border border-primary/25 bg-primary/5 px-3.5 py-2.5 text-xs text-foreground">
                  <HardDrive className="size-4 text-primary" />
                  <span>
                    Google Drive backup destination connected: <strong>{data.backups.drive_email}</strong> (Folder:{" "}
                    <code className="font-mono">{data.backups.drive_folder_name}</code> · 6-month retention)
                  </span>
                </div>
              )}

              {!isSuperAdmin && (
                <div className="flex items-center gap-2 rounded-xl border border-border/70 bg-surface/40 px-3.5 py-2.5 text-xs text-muted-foreground">
                  <HardDrive className="size-4" />
                  <span>
                    Off-site Google Drive destination is managed by Super Admin (
                    {data.backups.drive_connected ? "Configured" : "Not connected yet"}).
                  </span>
                </div>
              )}

              {data.backups.recent_backups.length === 0 ? (
                <p className="py-3 text-center text-sm text-muted-foreground">
                  No backups recorded yet. Click &ldquo;Create Backup Now&rdquo; to run the first snapshot.
                </p>
              ) : (
                <div className="divide-y divide-border rounded-xl border border-border/70">
                  {data.backups.recent_backups.map((b) => (
                    <div key={b.id} className="space-y-2 p-3 text-xs">
                      <div className="flex flex-wrap items-center justify-between gap-2">
                        <div className="flex flex-wrap items-center gap-2">
                          <Badge
                            variant={
                              b.status === "completed"
                                ? "default"
                                : b.status === "issue_flagged"
                                  ? "secondary"
                                  : "destructive"
                            }
                          >
                            {b.status}
                          </Badge>
                          <span className="font-mono text-foreground">{b.server_path}</span>
                          <span className="text-muted-foreground">{(b.size_bytes / 1024).toFixed(1)} KB</span>
                          {b.drive_synced && <Badge variant="outline">Google Drive</Badge>}
                        </div>
                        <div className="flex items-center gap-2">
                          <span className="text-muted-foreground">{formatWhen(b.created_at)}</span>
                          <Button
                            type="button"
                            size="sm"
                            variant="ghost"
                            onClick={() => {
                              setFlaggingId(flaggingId === b.id ? null : b.id);
                              setFlagNote(b.issue_note ?? "");
                            }}
                          >
                            <Flag className="mr-1 size-3" />
                            Raise Issue
                          </Button>
                        </div>
                      </div>
                      {b.issue_note && (
                        <p className="text-amber-700 dark:text-amber-300">Issue: {b.issue_note}</p>
                      )}
                      {flaggingId === b.id && (
                        <div className="flex items-center gap-2 pt-1">
                          <Input
                            value={flagNote}
                            onChange={(e) => setFlagNote(e.target.value)}
                            placeholder="Describe the backup issue..."
                            className="h-8 text-xs"
                          />
                          <Button size="sm" onClick={() => void handleFlagBackup(b.id)}>
                            Submit
                          </Button>
                        </div>
                      )}
                    </div>
                  ))}
                </div>
              )}
            </CardContent>
          </Card>

          {isSuperAdmin && data.finance && (
            <Card>
              <CardHeader>
                <CardTitle className="flex items-center gap-2 text-base">
                  <DollarSign className="size-4 text-primary" /> Finance & API Cost Analytics
                </CardTitle>
                <CardDescription>Visible to Super Admin only. LLM API spend across all workspaces.</CardDescription>
              </CardHeader>
              <CardContent className="space-y-5">
                <div className="grid gap-3 sm:grid-cols-4">
                  <div className="rounded-xl border border-border/70 bg-surface/40 p-3">
                    <p className="text-xs text-muted-foreground">30-Day LLM Cost</p>
                    <p className="mt-1 text-xl font-bold tabular-nums">
                      ${Number(data.finance.llm_cost_usd_30d).toFixed(2)}
                    </p>
                  </div>
                  <div className="rounded-xl border border-border/70 bg-surface/40 p-3">
                    <p className="text-xs text-muted-foreground">7-Day LLM Cost</p>
                    <p className="mt-1 text-xl font-bold tabular-nums">
                      ${Number(data.finance.llm_cost_usd_7d).toFixed(2)}
                    </p>
                  </div>
                  <div className="rounded-xl border border-border/70 bg-surface/40 p-3">
                    <p className="text-xs text-muted-foreground">Today&apos;s API Cost</p>
                    <p className="mt-1 text-xl font-bold tabular-nums">
                      ${Number(data.finance.llm_cost_usd_today).toFixed(2)}
                    </p>
                  </div>
                  <div className="rounded-xl border border-border/70 bg-surface/40 p-3">
                    <p className="text-xs text-muted-foreground">Avg Cost / AI Run</p>
                    <p className="mt-1 text-xl font-bold tabular-nums">
                      ${Number(data.finance.avg_cost_per_run_30d).toFixed(4)}
                    </p>
                  </div>
                </div>
              </CardContent>
            </Card>
          )}

          {isSuperAdmin && data.admin_insights && (
            <Card>
              <CardHeader className="flex flex-row items-start justify-between gap-2">
                <div>
                  <CardTitle className="flex items-center gap-2 text-base">
                    <UserCog className="size-4 text-primary" /> Admin Team Activity (Last 7 Days)
                  </CardTitle>
                  <CardDescription>
                    Visible to Super Admin only. Last login, estimated active hours, support replies, and moderation actions.
                  </CardDescription>
                </div>
                <Button size="sm" variant="ghost" render={<Link href={ADMIN_ROUTES.admins} />}>
                  Manage Admins
                </Button>
              </CardHeader>
              <CardContent>
                <div className="overflow-x-auto">
                  <table className="w-full text-sm">
                    <thead>
                      <tr className="border-b border-border text-left text-xs text-muted-foreground">
                        <th className="py-2 pr-3 font-medium">Admin</th>
                        <th className="px-3 py-2 font-medium">Role</th>
                        <th className="px-3 py-2 font-medium">Last Login</th>
                        <th className="px-3 py-2 text-right font-medium">Est. Hours (7d)</th>
                        <th className="px-3 py-2 text-right font-medium">Tickets Replied</th>
                        <th className="px-3 py-2 text-right font-medium">Moderation</th>
                        <th className="py-2 pl-3 text-right font-medium">Status</th>
                      </tr>
                    </thead>
                    <tbody className="divide-y divide-border/60">
                      {data.admin_insights.map((a) => (
                        <tr key={a.id}>
                          <td className="py-2.5 pr-3">
                            <p className="font-medium text-foreground">{a.full_name || "Admin"}</p>
                            <p className="text-xs text-muted-foreground">{a.email}</p>
                          </td>
                          <td className="px-3 py-2.5">
                            <Badge variant="outline">
                              {a.role === "super_admin" ? "Super Admin" : "Platform Admin"}
                            </Badge>
                          </td>
                          <td className="px-3 py-2.5 text-xs text-muted-foreground">
                            {a.last_login_at ? formatWhen(a.last_login_at) : "Never recorded"}
                          </td>
                          <td className="px-3 py-2.5 text-right tabular-nums">{a.hours_worked_7d.toFixed(1)} h</td>
                          <td className="px-3 py-2.5 text-right tabular-nums">{a.tickets_replied_7d}</td>
                          <td className="px-3 py-2.5 text-right tabular-nums">{a.moderation_actions_7d}</td>
                          <td className="py-2.5 pl-3 text-right">
                            <Badge variant={a.is_active ? "default" : "destructive"}>
                              {a.is_active ? "Active" : "Disabled"}
                            </Badge>
                          </td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              </CardContent>
            </Card>
          )}

          <Card>
            <CardHeader className="flex flex-row flex-wrap items-start justify-between gap-2">
              <div>
                <CardTitle className="text-base">Last 14 days</CardTitle>
                <CardDescription>Daily totals across all customers (UTC days). Hover a bar for its value.</CardDescription>
              </div>
              <Button size="sm" variant="ghost" onClick={() => setAsTable((v) => !v)}>
                {asTable ? "Show as charts" : "Show as table"}
              </Button>
            </CardHeader>
            <CardContent>
              {asTable ? (
                <ActivityTable points={data.daily} />
              ) : (
                <div className="grid gap-6 md:grid-cols-3">
                  <DailyBars title="Messages sent" points={data.daily} pick={(p) => p.messages_sent} />
                  <DailyBars title="Replies received" points={data.daily} pick={(p) => p.messages_received} />
                  <DailyBars title="New workspaces" points={data.daily} pick={(p) => p.signups} />
                </div>
              )}
            </CardContent>
          </Card>

          <div className="grid gap-4 lg:grid-cols-2">
            <Card>
              <CardHeader>
                <CardTitle className="flex items-center gap-2 text-base">
                  <AlertTriangle className="size-4 text-amber-600 dark:text-amber-300" /> Needs attention
                </CardTitle>
                <CardDescription>Failed AI runs or messages, WhatsApp errors and open high flags.</CardDescription>
              </CardHeader>
              <CardContent>
                {data.attention.length === 0 ? (
                  <p className="py-6 text-center text-sm text-muted-foreground">Nothing needs attention right now.</p>
                ) : (
                  <ul className="divide-y divide-border">
                    {data.attention.map((a) => (
                      <li key={a.id}>
                        <Link
                          href={`${ADMIN_ROUTES.customers}/${a.id}`}
                          className="flex items-center justify-between gap-3 py-2.5 hover:text-primary"
                        >
                          <div className="min-w-0">
                            <p dir="auto" className="truncate font-medium">{a.name}</p>
                            <p className="text-xs text-muted-foreground">{a.reasons.join(" · ")}</p>
                          </div>
                          <ChevronRight className="size-4 shrink-0 text-muted-foreground" />
                        </Link>
                      </li>
                    ))}
                  </ul>
                )}
              </CardContent>
            </Card>

            <Card>
              <CardHeader>
                <CardTitle className="text-base">Newest customers</CardTitle>
                <CardDescription>The latest workspaces to sign up.</CardDescription>
              </CardHeader>
              <CardContent>
                {data.recent_signups.length === 0 ? (
                  <p className="py-6 text-center text-sm text-muted-foreground">No customers yet.</p>
                ) : (
                  <ul className="divide-y divide-border">
                    {data.recent_signups.map((w) => (
                      <li key={w.id}>
                        <Link
                          href={`${ADMIN_ROUTES.customers}/${w.id}`}
                          className="flex items-center justify-between gap-3 py-2.5 hover:text-primary"
                        >
                          <div className="min-w-0">
                            <p dir="auto" className="truncate font-medium">{w.name}</p>
                            <p className="truncate text-xs text-muted-foreground">{w.owner_email ?? "No owner"}</p>
                          </div>
                          <span className="shrink-0 text-xs text-muted-foreground">{formatWhen(w.created_at)}</span>
                        </Link>
                      </li>
                    ))}
                  </ul>
                )}
              </CardContent>
            </Card>
          </div>
        </>
      )}
    </div>
  );
}
