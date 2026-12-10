"use client";

import Link from "next/link";
import { useCallback, useEffect, useState } from "react";
import { Ban, Building2, ChevronRight, Loader2, ShieldAlert, Siren } from "lucide-react";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { ADMIN_ROUTES } from "@/config/routes";
import { useAuth } from "@/features/auth/auth-context";
import {
  ACTION_LABELS,
  CATEGORY_LABELS,
  SEVERITY_STYLES,
  SOURCE_LABELS,
  formatWhen,
  type AbuseFlag,
  type FlagSeverity,
  type ModerationAction,
  type ModerationSummary,
  type Paged,
} from "@/features/admin/moderation-types";
import { ApiError, api } from "@/lib/api";
import { cn } from "@/lib/utils";

type StatusTab = "open" | "actioned" | "dismissed" | "all" | "audit";

const STATUS_TABS: { value: StatusTab; label: string; superAdminOnly?: boolean }[] = [
  { value: "open", label: "Open" },
  { value: "actioned", label: "Actioned" },
  { value: "dismissed", label: "Dismissed" },
  { value: "all", label: "All" },
  { value: "audit", label: "Audit log", superAdminOnly: true },
];

const PAGE_SIZE = 25;

export function SeverityBadge({ severity }: { severity: FlagSeverity }) {
  return (
    <Badge variant="outline" className={cn("capitalize", SEVERITY_STYLES[severity])}>
      {severity}
    </Badge>
  );
}

function StatCard({
  label,
  value,
  icon: Icon,
  tone,
}: {
  label: string;
  value: number | undefined;
  icon: typeof ShieldAlert;
  tone?: string;
}) {
  return (
    <Card>
      <CardContent className="flex items-center gap-3 py-4">
        <div className={cn("rounded-xl bg-muted p-2.5", tone)}>
          <Icon className="size-4" />
        </div>
        <div>
          <p className="text-2xl font-bold tabular-nums text-foreground">{value ?? "–"}</p>
          <p className="text-xs text-muted-foreground">{label}</p>
        </div>
      </CardContent>
    </Card>
  );
}

export function ModerationDashboard() {
  const { user } = useAuth();
  const isSuperAdmin = user?.role === "super_admin";

  const [tab, setTab] = useState<StatusTab>("open");
  const [severity, setSeverity] = useState<FlagSeverity | "">("");
  const [page, setPage] = useState(1);
  const [summary, setSummary] = useState<ModerationSummary | null>(null);
  const [flags, setFlags] = useState<Paged<AbuseFlag> | null>(null);
  const [actions, setActions] = useState<Paged<ModerationAction> | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);

  const load = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      const sum = await api.get<ModerationSummary>("/admin/moderation/summary");
      setSummary(sum);
      if (tab === "audit") {
        setActions(await api.get<Paged<ModerationAction>>(`/admin/moderation/actions?page=${page}&page_size=50`));
      } else {
        const params = new URLSearchParams({ status: tab, page: String(page), page_size: String(PAGE_SIZE) });
        if (severity) params.set("severity", severity);
        setFlags(await api.get<Paged<AbuseFlag>>(`/admin/moderation/flags?${params.toString()}`));
      }
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Could not load moderation data.");
    } finally {
      setLoading(false);
    }
  }, [tab, severity, page]);

  useEffect(() => {
    void Promise.resolve().then(() => load());
  }, [load]);

  const visibleTabs = STATUS_TABS.filter((t) => !t.superAdminOnly || isSuperAdmin);
  const total = tab === "audit" ? (actions?.total ?? 0) : (flags?.total ?? 0);
  const pageSize = tab === "audit" ? 50 : PAGE_SIZE;
  const lastPage = Math.max(1, Math.ceil(total / pageSize));

  return (
    <div className="space-y-6">
      <div>
        <h1 className="flex items-center gap-2 text-xl font-bold tracking-tight text-foreground">
          <ShieldAlert className="size-5 text-destructive" /> Moderation
        </h1>
        <p className="text-sm text-muted-foreground">
          Customers who tried to misuse the AI agent: hidden instructions, fake discounts, asking it to lie. Only
          NEXUS admins see this page; the customer never sees these flags.
        </p>
      </div>

      <div className="grid grid-cols-2 gap-3 lg:grid-cols-4">
        <StatCard label="Open flags" value={summary?.open_flags} icon={ShieldAlert} />
        <StatCard label="High severity, open" value={summary?.open_high} icon={Siren} tone="text-destructive" />
        <StatCard label="Banned users" value={summary?.banned_users} icon={Ban} />
        <StatCard label="Suspended workspaces" value={summary?.suspended_workspaces} icon={Building2} />
      </div>

      <Card>
        <CardHeader className="gap-3">
          <div className="flex flex-wrap items-center justify-between gap-3">
            <div className="flex flex-wrap gap-1.5" role="tablist" aria-label="Flag status">
              {visibleTabs.map((t) => (
                <Button
                  key={t.value}
                  role="tab"
                  aria-selected={tab === t.value}
                  size="sm"
                  variant={tab === t.value ? "default" : "outline"}
                  onClick={() => {
                    setTab(t.value);
                    setPage(1);
                  }}
                >
                  {t.label}
                </Button>
              ))}
            </div>
            {tab !== "audit" && (
              <select
                aria-label="Severity"
                value={severity}
                onChange={(e) => {
                  setSeverity(e.target.value as FlagSeverity | "");
                  setPage(1);
                }}
                className="h-8 rounded-lg border border-input bg-surface/70 px-2 text-sm"
              >
                <option value="">All severities</option>
                <option value="high">High</option>
                <option value="medium">Medium</option>
                <option value="low">Low</option>
              </select>
            )}
          </div>
          <CardTitle className="text-sm">{tab === "audit" ? "Every admin action" : "Flags"}</CardTitle>
          <CardDescription>
            {tab === "audit"
              ? "Who warned, banned or suspended whom, and why. Visible to Super Admins only."
              : "Newest first. Open a flag to see what the customer typed and to act on it."}
          </CardDescription>
        </CardHeader>
        <CardContent>
          {error && <p className="mb-3 rounded-lg bg-destructive/10 px-3 py-2 text-sm text-destructive">{error}</p>}
          {loading ? (
            <div className="flex items-center justify-center gap-2 py-12 text-sm text-muted-foreground">
              <Loader2 className="size-4 animate-spin" /> Loading…
            </div>
          ) : tab === "audit" ? (
            <AuditTable rows={actions?.items ?? []} />
          ) : (
            <FlagsTable rows={flags?.items ?? []} />
          )}

          {total > pageSize && (
            <div className="mt-4 flex items-center justify-end gap-2 text-xs text-muted-foreground">
              <span>
                Page {page} of {lastPage}
              </span>
              <Button size="sm" variant="outline" disabled={page <= 1} onClick={() => setPage(page - 1)}>
                Previous
              </Button>
              <Button size="sm" variant="outline" disabled={page >= lastPage} onClick={() => setPage(page + 1)}>
                Next
              </Button>
            </div>
          )}
        </CardContent>
      </Card>
    </div>
  );
}

function FlagsTable({ rows }: { rows: AbuseFlag[] }) {
  if (rows.length === 0) {
    return <p className="py-12 text-center text-sm text-muted-foreground">No flags here. 🎉</p>;
  }
  return (
    <div className="overflow-x-auto">
      <table className="w-full min-w-[760px] text-sm">
        <thead>
          <tr className="border-b text-left text-xs text-muted-foreground">
            <th className="py-2 pr-3 font-medium">When</th>
            <th className="py-2 pr-3 font-medium">Customer</th>
            <th className="py-2 pr-3 font-medium">What happened</th>
            <th className="py-2 pr-3 font-medium">What they typed</th>
            <th className="py-2 pr-3 font-medium">Severity</th>
            <th className="py-2" />
          </tr>
        </thead>
        <tbody>
          {rows.map((f) => (
            <tr key={f.id} className="border-b last:border-0 hover:bg-muted/40">
              <td className="py-3 pr-3 align-top text-xs whitespace-nowrap text-muted-foreground">
                {formatWhen(f.created_at)}
              </td>
              <td className="py-3 pr-3 align-top">
                <p className="font-medium text-foreground">{f.user?.full_name || "Unknown user"}</p>
                <p className="text-xs text-muted-foreground">{f.user?.email ?? "—"}</p>
                <p className="text-xs text-muted-foreground">{f.workspace.name}</p>
                <div className="mt-1 flex flex-wrap gap-1">
                  {f.user?.banned_at && (
                    <Badge variant="destructive" className="text-[10px]">
                      Banned
                    </Badge>
                  )}
                  {f.workspace.suspended_at && (
                    <Badge variant="destructive" className="text-[10px]">
                      Workspace suspended
                    </Badge>
                  )}
                </div>
              </td>
              <td className="py-3 pr-3 align-top">
                <p className="text-xs text-muted-foreground">{SOURCE_LABELS[f.source]}</p>
                <div className="mt-1 flex flex-wrap gap-1">
                  {f.categories.map((c) => (
                    <Badge key={c} variant="secondary" className="text-[10px]">
                      {CATEGORY_LABELS[c]}
                    </Badge>
                  ))}
                </div>
              </td>
              <td className="max-w-[280px] py-3 pr-3 align-top">
                <p dir="auto" className="line-clamp-3 text-xs break-words text-foreground">
                  {f.excerpt}
                </p>
              </td>
              <td className="py-3 pr-3 align-top">
                <SeverityBadge severity={f.severity} />
                {f.status !== "open" && <p className="mt-1 text-[11px] text-muted-foreground capitalize">{f.status}</p>}
              </td>
              <td className="py-3 text-right align-top">
                <Link
                  href={ADMIN_ROUTES.moderationDetail(f.id)}
                  className="inline-flex items-center gap-1 text-xs font-medium text-primary hover:underline"
                >
                  Review <ChevronRight className="size-3" />
                </Link>
              </td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

function AuditTable({ rows }: { rows: ModerationAction[] }) {
  if (rows.length === 0) {
    return <p className="py-12 text-center text-sm text-muted-foreground">No admin actions yet.</p>;
  }
  return (
    <div className="overflow-x-auto">
      <table className="w-full min-w-[680px] text-sm">
        <thead>
          <tr className="border-b text-left text-xs text-muted-foreground">
            <th className="py-2 pr-3 font-medium">When</th>
            <th className="py-2 pr-3 font-medium">Action</th>
            <th className="py-2 pr-3 font-medium">By</th>
            <th className="py-2 pr-3 font-medium">Customer</th>
            <th className="py-2 font-medium">Message / reason</th>
          </tr>
        </thead>
        <tbody>
          {rows.map((a) => (
            <tr key={a.id} className="border-b last:border-0">
              <td className="py-3 pr-3 align-top text-xs whitespace-nowrap text-muted-foreground">
                {formatWhen(a.created_at)}
              </td>
              <td className="py-3 pr-3 align-top font-medium">
                {a.flag_id ? (
                  <Link href={ADMIN_ROUTES.moderationDetail(a.flag_id)} className="hover:underline">
                    {ACTION_LABELS[a.action]}
                  </Link>
                ) : (
                  ACTION_LABELS[a.action]
                )}
              </td>
              <td className="py-3 pr-3 align-top text-xs">
                {a.actor_email}
                <p className="text-muted-foreground">{a.actor_role === "super_admin" ? "Super Admin" : "Admin"}</p>
              </td>
              <td className="py-3 pr-3 align-top text-xs">
                {a.target_email ?? "—"}
                <p className="text-muted-foreground">{a.workspace_name}</p>
              </td>
              <td className="max-w-[320px] py-3 align-top">
                <p dir="auto" className="line-clamp-3 text-xs whitespace-pre-wrap text-muted-foreground">
                  {a.message || "—"}
                </p>
              </td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}
