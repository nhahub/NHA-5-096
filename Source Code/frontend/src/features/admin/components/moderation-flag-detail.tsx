"use client";

import Link from "next/link";
import { useCallback, useEffect, useState } from "react";
import {
  ArrowLeft,
  Ban,
  Building2,
  CheckCircle2,
  Loader2,
  MailWarning,
  RotateCcw,
  ShieldAlert,
  UserRound,
  XCircle,
} from "lucide-react";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { ADMIN_ROUTES } from "@/config/routes";
import { useAuth } from "@/features/auth/auth-context";
import { SeverityBadge } from "@/features/admin/components/moderation-dashboard";
import {
  ACTION_LABELS,
  CATEGORY_LABELS,
  DEFAULT_WARNING,
  SOURCE_LABELS,
  formatWhen,
  type AbuseFlagDetail,
} from "@/features/admin/moderation-types";
import { ApiError, api } from "@/lib/api";

const TEXTAREA =
  "w-full rounded-lg border border-input bg-surface/70 px-3 py-2 text-sm dark:border-[#223D27] dark:bg-[#0A140C]";

export function ModerationFlagDetail({ flagId }: { flagId: string }) {
  const { user } = useAuth();
  const isSuperAdmin = user?.role === "super_admin";

  const [flag, setFlag] = useState<AbuseFlagDetail | null>(null);
  const [loading, setLoading] = useState(true);
  const [busy, setBusy] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);

  const [warning, setWarning] = useState(DEFAULT_WARNING);
  const [banReason, setBanReason] = useState("");
  const [suspendReason, setSuspendReason] = useState("");

  const load = useCallback(async () => {
    try {
      setFlag(await api.get<AbuseFlagDetail>(`/admin/moderation/flags/${flagId}`));
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Could not load this flag.");
    } finally {
      setLoading(false);
    }
  }, [flagId]);

  useEffect(() => {
    void Promise.resolve().then(() => load());
  }, [load]);

  async function run(key: string, path: string, body: object, done: string, confirmText?: string) {
    if (confirmText && !window.confirm(confirmText)) return;
    setBusy(key);
    setError(null);
    setNotice(null);
    try {
      await api.post(path, body);
      setNotice(done);
      await load();
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "That action failed.");
    } finally {
      setBusy(null);
    }
  }

  if (loading) {
    return (
      <div className="flex items-center justify-center gap-2 py-20 text-sm text-muted-foreground">
        <Loader2 className="size-4 animate-spin" /> Loading…
      </div>
    );
  }
  if (!flag) {
    return <p className="rounded-lg bg-destructive/10 px-3 py-2 text-sm text-destructive">{error ?? "Not found."}</p>;
  }

  const target = flag.user;
  const banned = Boolean(target?.banned_at);
  const suspended = Boolean(flag.workspace.suspended_at);

  return (
    <div className="space-y-6">
      <Link
        href={ADMIN_ROUTES.moderation}
        className="inline-flex items-center gap-1 text-sm text-muted-foreground hover:text-foreground"
      >
        <ArrowLeft className="size-4" /> Moderation
      </Link>

      <div className="flex flex-wrap items-start justify-between gap-3">
        <div>
          <h1 className="flex items-center gap-2 text-xl font-bold tracking-tight text-foreground">
            <ShieldAlert className="size-5 text-destructive" /> {SOURCE_LABELS[flag.source]}
          </h1>
          <p className="text-sm text-muted-foreground">
            {formatWhen(flag.created_at)}
            {flag.lead_name && (
              <>
                {" · lead "}
                <span dir="auto" className="text-foreground">
                  {flag.lead_name}
                </span>
              </>
            )}
          </p>
        </div>
        <div className="flex flex-wrap items-center gap-2">
          <SeverityBadge severity={flag.severity} />
          <Badge variant={flag.status === "open" ? "default" : "outline"} className="capitalize">
            {flag.status}
          </Badge>
        </div>
      </div>

      {notice && (
        <p className="flex items-center gap-2 rounded-lg bg-primary/10 px-3 py-2 text-sm text-primary">
          <CheckCircle2 className="size-4" /> {notice}
        </p>
      )}
      {error && <p className="rounded-lg bg-destructive/10 px-3 py-2 text-sm text-destructive">{error}</p>}

      <div className="grid gap-6 lg:grid-cols-[1fr_340px]">
        <div className="space-y-6">
          <Card>
            <CardHeader>
              <CardTitle className="text-sm">What they typed</CardTitle>
              <CardDescription>
                Exactly as the customer entered it. Our AI guards stopped it; this is for your review.
              </CardDescription>
            </CardHeader>
            <CardContent className="space-y-3">
              <pre
                dir="auto"
                className="rounded-lg border bg-muted/50 p-3 font-sans text-sm whitespace-pre-wrap break-words text-foreground"
              >
                {flag.excerpt}
              </pre>
              <div className="flex flex-wrap gap-1.5">
                {flag.categories.map((c) => (
                  <Badge key={c} variant="secondary">
                    {CATEGORY_LABELS[c]}
                  </Badge>
                ))}
              </div>
              {flag.details.matches && flag.details.matches.length > 0 && (
                <ul className="space-y-1 text-xs text-muted-foreground">
                  {flag.details.matches.map((m, i) => (
                    <li key={i}>
                      <span className="font-medium text-foreground">{CATEGORY_LABELS[m.category]}</span> in{" "}
                      <code>{m.field}</code>:{" "}
                      <mark dir="auto" className="rounded bg-destructive/15 px-1 text-destructive">
                        {m.match}
                      </mark>
                    </li>
                  ))}
                </ul>
              )}
              {flag.details.backfilled && (
                <p className="text-xs text-muted-foreground">
                  Found by the backfill scan: this happened before flags existed, so the user shown is the
                  workspace owner.
                </p>
              )}
            </CardContent>
          </Card>

          <Card>
            <CardHeader>
              <CardTitle className="text-sm">Other flags from this customer ({flag.user_flag_count} in total)</CardTitle>
            </CardHeader>
            <CardContent>
              {flag.other_flags.length === 0 ? (
                <p className="text-sm text-muted-foreground">This is the only one.</p>
              ) : (
                <ul className="divide-y">
                  {flag.other_flags.map((o) => (
                    <li key={o.id} className="flex items-start justify-between gap-3 py-2">
                      <div className="min-w-0">
                        <p className="text-xs text-muted-foreground">
                          {formatWhen(o.created_at)} · {SOURCE_LABELS[o.source]}
                        </p>
                        <p dir="auto" className="line-clamp-2 text-sm break-words">
                          {o.excerpt}
                        </p>
                      </div>
                      <Link
                        href={ADMIN_ROUTES.moderationDetail(o.id)}
                        className="shrink-0 text-xs font-medium text-primary hover:underline"
                      >
                        Open
                      </Link>
                    </li>
                  ))}
                </ul>
              )}
            </CardContent>
          </Card>

          <Card>
            <CardHeader>
              <CardTitle className="text-sm">History</CardTitle>
              <CardDescription>Every admin action on this customer.</CardDescription>
            </CardHeader>
            <CardContent>
              {flag.history.length === 0 ? (
                <p className="text-sm text-muted-foreground">No action taken yet.</p>
              ) : (
                <ul className="space-y-3">
                  {flag.history.map((a) => (
                    <li key={a.id} className="border-l-2 border-primary/40 pl-3">
                      <p className="text-sm font-medium">{ACTION_LABELS[a.action]}</p>
                      <p className="text-xs text-muted-foreground">
                        {formatWhen(a.created_at)} · {a.actor_email} (
                        {a.actor_role === "super_admin" ? "Super Admin" : "Admin"})
                      </p>
                      {a.message && (
                        <p dir="auto" className="mt-1 text-xs whitespace-pre-wrap text-muted-foreground">
                          {a.message}
                        </p>
                      )}
                    </li>
                  ))}
                </ul>
              )}
            </CardContent>
          </Card>
        </div>

        <div className="space-y-6">
          <Card>
            <CardHeader>
              <CardTitle className="flex items-center gap-2 text-sm">
                <UserRound className="size-4" /> Customer
              </CardTitle>
            </CardHeader>
            <CardContent className="space-y-2 text-sm">
              {target ? (
                <>
                  <p className="font-medium">{target.full_name || "—"}</p>
                  <p className="text-muted-foreground">{target.email}</p>
                  <p className="text-xs text-muted-foreground capitalize">Role: {target.role}</p>
                  {banned && (
                    <p className="rounded-lg bg-destructive/10 px-2 py-1 text-xs text-destructive">
                      Banned {formatWhen(target.banned_at as string)}: {target.banned_reason}
                    </p>
                  )}
                </>
              ) : (
                <p className="text-muted-foreground">The user is unknown for this flag.</p>
              )}
              <div className="flex items-center gap-2 border-t pt-2">
                <Building2 className="size-4 text-muted-foreground" />
                <span>{flag.workspace.name}</span>
              </div>
              {suspended && (
                <p className="rounded-lg bg-destructive/10 px-2 py-1 text-xs text-destructive">
                  Workspace suspended: {flag.workspace.suspended_reason}
                </p>
              )}
            </CardContent>
          </Card>

          {target && (
            <Card>
              <CardHeader>
                <CardTitle className="flex items-center gap-2 text-sm">
                  <MailWarning className="size-4" /> Send a warning
                </CardTitle>
                <CardDescription>Appears in the customer&apos;s notification bell inside NEXUS.</CardDescription>
              </CardHeader>
              <CardContent className="space-y-2">
                <textarea
                  aria-label="Warning message"
                  dir="auto"
                  rows={7}
                  value={warning}
                  onChange={(e) => setWarning(e.target.value)}
                  className={TEXTAREA}
                />
                <Button
                  className="w-full"
                  disabled={busy !== null || warning.trim().length < 5}
                  onClick={() =>
                    void run(
                      "warn",
                      `/admin/moderation/users/${target.id}/warn`,
                      { message: warning.trim(), flag_id: flag.id },
                      `Warning sent to ${target.email}.`,
                    )
                  }
                >
                  {busy === "warn" && <Loader2 className="size-4 animate-spin" />} Send warning
                </Button>
              </CardContent>
            </Card>
          )}

          {target && (
            <Card className="border-destructive/30">
              <CardHeader>
                <CardTitle className="flex items-center gap-2 text-sm text-destructive">
                  <Ban className="size-4" /> {banned ? "Ban" : "Ban this user"}
                </CardTitle>
                <CardDescription>
                  A banned user cannot log in or use the API. Other users in the workspace keep working.
                </CardDescription>
              </CardHeader>
              <CardContent className="space-y-2">
                {banned ? (
                  isSuperAdmin ? (
                    <Button
                      variant="outline"
                      className="w-full"
                      disabled={busy !== null}
                      onClick={() =>
                        void run(
                          "unban",
                          `/admin/moderation/users/${target.id}/unban`,
                          { reason: "Lifted from the moderation page" },
                          `${target.email} can log in again.`,
                          `Lift the ban on ${target.email}?`,
                        )
                      }
                    >
                      {busy === "unban" ? <Loader2 className="size-4 animate-spin" /> : <RotateCcw className="size-4" />}{" "}
                      Lift ban
                    </Button>
                  ) : (
                    <p className="text-xs text-muted-foreground">Only a Super Admin can lift a ban.</p>
                  )
                ) : (
                  <>
                    <Label htmlFor="ban-reason" className="text-xs">
                      Reason (kept in the audit log)
                    </Label>
                    <Input
                      id="ban-reason"
                      dir="auto"
                      value={banReason}
                      onChange={(e) => setBanReason(e.target.value)}
                      placeholder="e.g. repeated prompt injection after a warning"
                    />
                    <Button
                      variant="destructive"
                      className="w-full"
                      disabled={busy !== null || banReason.trim().length < 3}
                      onClick={() =>
                        void run(
                          "ban",
                          `/admin/moderation/users/${target.id}/ban`,
                          { reason: banReason.trim(), flag_id: flag.id },
                          `${target.email} is banned.`,
                          `Ban ${target.email}? They will be logged out and cannot log in.`,
                        )
                      }
                    >
                      {busy === "ban" && <Loader2 className="size-4 animate-spin" />} Ban user
                    </Button>
                  </>
                )}
              </CardContent>
            </Card>
          )}

          <Card>
            <CardHeader>
              <CardTitle className="flex items-center gap-2 text-sm">
                <Building2 className="size-4" /> Workspace
              </CardTitle>
              <CardDescription>
                Suspending blocks every user of “{flag.workspace.name}” and stops its AI agent.
              </CardDescription>
            </CardHeader>
            <CardContent className="space-y-2">
              {!isSuperAdmin ? (
                <p className="text-xs text-muted-foreground">Only a Super Admin can suspend a whole workspace.</p>
              ) : suspended ? (
                <Button
                  variant="outline"
                  className="w-full"
                  disabled={busy !== null}
                  onClick={() =>
                    void run(
                      "unsuspend",
                      `/admin/moderation/tenants/${flag.workspace.id}/unsuspend`,
                      { reason: "Restored from the moderation page" },
                      "Workspace restored. The owner turns the agent back on in Settings.",
                      `Restore “${flag.workspace.name}”?`,
                    )
                  }
                >
                  {busy === "unsuspend" ? <Loader2 className="size-4 animate-spin" /> : <RotateCcw className="size-4" />}{" "}
                  Restore workspace
                </Button>
              ) : (
                <>
                  <Input
                    aria-label="Suspension reason"
                    dir="auto"
                    value={suspendReason}
                    onChange={(e) => setSuspendReason(e.target.value)}
                    placeholder="Reason"
                  />
                  <Button
                    variant="destructive"
                    className="w-full"
                    disabled={busy !== null || suspendReason.trim().length < 3}
                    onClick={() =>
                      void run(
                        "suspend",
                        `/admin/moderation/tenants/${flag.workspace.id}/suspend`,
                        { reason: suspendReason.trim(), flag_id: flag.id },
                        "Workspace suspended and its agent stopped.",
                        `Suspend the whole workspace “${flag.workspace.name}”? All its users are blocked.`,
                      )
                    }
                  >
                    {busy === "suspend" && <Loader2 className="size-4 animate-spin" />} Suspend workspace
                  </Button>
                </>
              )}
            </CardContent>
          </Card>

          {flag.status === "open" && (
            <Button
              variant="ghost"
              className="w-full text-muted-foreground"
              disabled={busy !== null}
              onClick={() =>
                void run(
                  "dismiss",
                  `/admin/moderation/flags/${flag.id}/dismiss`,
                  { note: "Not abuse" },
                  "Flag dismissed.",
                )
              }
            >
              {busy === "dismiss" ? <Loader2 className="size-4 animate-spin" /> : <XCircle className="size-4" />} Not
              abuse — dismiss
            </Button>
          )}
        </div>
      </div>
    </div>
  );
}
