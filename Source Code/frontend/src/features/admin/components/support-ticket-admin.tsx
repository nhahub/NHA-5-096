"use client";

import Link from "next/link";
import { useCallback, useEffect, useState } from "react";
import { ArrowLeft, Building2, Loader2, Send, ShieldAlert, UserRound } from "lucide-react";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { Label } from "@/components/ui/label";
import { ADMIN_ROUTES } from "@/config/routes";
import { useAuth } from "@/features/auth/auth-context";
import { TicketPriorityBadge, TicketStatusBadge, TicketThread } from "@/features/support/components/ticket-parts";
import {
  ADMIN_STATUS_LABELS,
  CATEGORY_LABELS,
  SELECT,
  TEXTAREA,
  formatAgo,
  formatWhen,
  type AdminTicketDetail,
  type TicketPriority,
  type TicketStatus,
} from "@/features/support/support-types";
import { ApiError, api } from "@/lib/api";
import { cn } from "@/lib/utils";

const STATUSES = Object.keys(ADMIN_STATUS_LABELS) as TicketStatus[];
const PRIORITIES: TicketPriority[] = ["low", "normal", "high", "urgent"];

export function SupportTicketAdmin({ id }: { id: string }) {
  const { user } = useAuth();
  const [ticket, setTicket] = useState<AdminTicketDetail | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);
  const [busy, setBusy] = useState<string | null>(null);
  const [reply, setReply] = useState("");
  const [statusAfter, setStatusAfter] = useState<TicketStatus>("waiting_customer");

  const load = useCallback(async () => {
    try {
      setTicket(await api.get<AdminTicketDetail>(`/admin/support/tickets/${id}`));
      setError(null);
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Could not load this ticket.");
    } finally {
      setLoading(false);
    }
  }, [id]);

  useEffect(() => {
    void Promise.resolve().then(() => load());
  }, [load]);

  useEffect(() => {
    const syncSilent = () => {
      void api
        .get<AdminTicketDetail>(`/admin/support/tickets/${id}`, { suppressUnauthorizedRedirect: true })
        .then((latest) => {
          setTicket((prev) => {
            if (
              prev &&
              prev.messages.length === latest.messages.length &&
              prev.status === latest.status &&
              prev.last_message_at === latest.last_message_at
            ) {
              return prev;
            }
            return latest;
          });
        })
        .catch(() => {});
    };

    const es = new EventSource(`/api/v1/admin/support/tickets/${id}/stream`);
    es.onmessage = (event) => {
      try {
        const parsed = JSON.parse(event.data) as { type?: string };
        if (parsed.type && parsed.type !== "connected") {
          syncSilent();
        }
      } catch {
        // ignore keepalive/malformed frames
      }
    };
    const interval = window.setInterval(syncSilent, 2000);
    return () => {
      es.close();
      window.clearInterval(interval);
    };
  }, [id]);

  async function run(label: string, action: () => Promise<unknown>, done: string) {
    setBusy(label);
    setError(null);
    setNotice(null);
    try {
      await action();
      await load();
      setNotice(done);
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "That did not work. Try again.");
    } finally {
      setBusy(null);
    }
  }

  const update = (patch: Record<string, string>, done: string) =>
    run("update", () => api.patch(`/admin/support/tickets/${id}`, patch), done);

  if (loading) {
    return (
      <div className="flex justify-center py-16 text-muted-foreground">
        <Loader2 className="size-5 animate-spin" />
      </div>
    );
  }
  if (!ticket) {
    return (
      <div className="space-y-4">
        <BackLink />
        <p role="alert" className="text-sm text-destructive">
          {error ?? "Ticket not found."}
        </p>
      </div>
    );
  }

  const assignedToMe = ticket.assignee?.id === user?.id;
  const workspaceName = ticket.workspace.company_name || ticket.workspace.name;

  return (
    <div className="space-y-6">
      <BackLink />
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div className="min-w-0">
          <h1 className="flex flex-wrap items-center gap-2 text-xl font-bold tracking-tight text-foreground">
            <span className="tabular-nums text-muted-foreground">#{ticket.number}</span>
            <span dir="auto">{ticket.subject}</span>
            <TicketPriorityBadge priority={ticket.priority} />
          </h1>
          <p className="text-sm text-muted-foreground">
            {CATEGORY_LABELS[ticket.category]} · <span dir="auto">{workspaceName}</span> · opened{" "}
            {formatWhen(ticket.created_at)}
          </p>
        </div>
        <div className="flex items-center gap-2">
          <span className="inline-flex items-center gap-1.5 rounded-full border border-emerald-500/30 bg-emerald-500/10 px-2.5 py-0.5 text-[11px] font-medium text-emerald-700 dark:text-emerald-300">
            <span className="size-1.5 animate-pulse rounded-full bg-emerald-500" />
            Live
          </span>
          <TicketStatusBadge status={ticket.status} labels={ADMIN_STATUS_LABELS} />
        </div>
      </div>

      {(error || notice) && (
        <p
          role={error ? "alert" : "status"}
          className={cn(
            "rounded-lg border px-3 py-2 text-sm",
            error
              ? "border-destructive/30 bg-destructive/10 text-destructive"
              : "border-primary/30 bg-primary/10 text-primary",
          )}
        >
          {error ?? notice}
        </p>
      )}

      <div className="grid gap-6 lg:grid-cols-[1fr_320px]">
        <Card>
          <CardHeader>
            <CardTitle className="text-sm">Conversation</CardTitle>
            <CardDescription>
              The customer sees replies from “NEXUS Support”, not your name.
            </CardDescription>
          </CardHeader>
          <CardContent className="space-y-5">
            <TicketThread
              messages={ticket.messages.map((m) => ({
                id: m.id,
                createdAt: m.created_at,
                author: m.author_side === "admin" ? `${m.author_name} (NEXUS)` : m.author_name,
                detail: m.author_email,
                body: m.body,
                ownSide: m.author_side === "admin",
                fromTeam: m.author_side === "admin",
              }))}
            />
            <div className="space-y-2 border-t border-border pt-4">
              <Label htmlFor="admin-reply">Reply to the customer</Label>
              <textarea
                id="admin-reply"
                dir="auto"
                rows={5}
                maxLength={5000}
                placeholder="Explain what is wrong and how to fix it…"
                value={reply}
                onChange={(e) => setReply(e.target.value)}
                className={TEXTAREA}
              />
              <div className="flex flex-wrap items-center justify-end gap-2">
                <label className="flex items-center gap-2 text-xs text-muted-foreground">
                  Then mark as
                  <select
                    aria-label="Status after sending"
                    value={statusAfter}
                    onChange={(e) => setStatusAfter(e.target.value as TicketStatus)}
                    className={SELECT}
                  >
                    {STATUSES.map((s) => (
                      <option key={s} value={s}>
                        {ADMIN_STATUS_LABELS[s]}
                      </option>
                    ))}
                  </select>
                </label>
                <Button
                  disabled={!reply.trim() || busy !== null}
                  onClick={() =>
                    void run(
                      "reply",
                      async () => {
                        await api.post(`/admin/support/tickets/${id}/messages`, {
                          body: reply.trim(),
                          status: statusAfter,
                        });
                        setReply("");
                      },
                      "Reply sent. The customer gets a notification.",
                    )
                  }
                >
                  {busy === "reply" ? <Loader2 className="size-4 animate-spin" /> : <Send className="size-4" />}
                  Send reply
                </Button>
              </div>
            </div>
          </CardContent>
        </Card>

        <div className="space-y-4">
          <Card>
            <CardHeader>
              <CardTitle className="text-sm">Ticket</CardTitle>
            </CardHeader>
            <CardContent className="space-y-3 text-sm">
              <div className="space-y-1">
                <Label htmlFor="ticket-status">Status</Label>
                <select
                  id="ticket-status"
                  value={ticket.status}
                  disabled={busy !== null}
                  onChange={(e) => void update({ status: e.target.value }, "Status updated.")}
                  className={cn(SELECT, "w-full")}
                >
                  {STATUSES.map((s) => (
                    <option key={s} value={s}>
                      {ADMIN_STATUS_LABELS[s]}
                    </option>
                  ))}
                </select>
              </div>
              <div className="space-y-1">
                <Label htmlFor="ticket-priority">Priority</Label>
                <select
                  id="ticket-priority"
                  value={ticket.priority}
                  disabled={busy !== null}
                  onChange={(e) => void update({ priority: e.target.value }, "Priority updated.")}
                  className={cn(SELECT, "w-full capitalize")}
                >
                  {PRIORITIES.map((p) => (
                    <option key={p} value={p}>
                      {p}
                    </option>
                  ))}
                </select>
              </div>
              <div className="space-y-1">
                <p className="text-xs font-medium text-muted-foreground">Assigned to</p>
                <div className="flex items-center justify-between gap-2">
                  <span>{ticket.assignee ? (assignedToMe ? "You" : ticket.assignee.full_name || ticket.assignee.email) : "Nobody"}</span>
                  {assignedToMe ? (
                    <Button size="sm" variant="outline" disabled={busy !== null} onClick={() => void update({ assign: "none" }, "Unassigned.")}>
                      Unassign
                    </Button>
                  ) : (
                    <Button size="sm" variant="outline" disabled={busy !== null} onClick={() => void update({ assign: "me" }, "Assigned to you.")}>
                      Assign to me
                    </Button>
                  )}
                </div>
              </div>
              <p className="text-xs text-muted-foreground">
                Last message {formatAgo(ticket.last_message_at)}{" "}
                {ticket.last_message_by === "customer" ? "from the customer" : "from NEXUS"}
              </p>
            </CardContent>
          </Card>

          <Card>
            <CardHeader>
              <CardTitle className="flex items-center gap-2 text-sm">
                <Building2 className="size-4" /> Customer
              </CardTitle>
            </CardHeader>
            <CardContent className="space-y-3 text-sm">
              <div>
                <Link href={ADMIN_ROUTES.customerDetail(ticket.workspace.id)} className="font-medium hover:text-primary">
                  <span dir="auto">{workspaceName}</span>
                </Link>
                {ticket.workspace.suspended_at && (
                  <p className="mt-1 flex items-center gap-1.5 text-xs text-destructive">
                    <ShieldAlert className="size-3.5" /> Workspace suspended
                  </p>
                )}
              </div>
              {ticket.requester && (
                <div className="flex items-start gap-2">
                  <UserRound className="mt-0.5 size-4 text-muted-foreground" />
                  <div>
                    <p dir="auto">{ticket.requester.full_name || "—"}</p>
                    <p className="text-xs text-muted-foreground">{ticket.requester.email}</p>
                    {ticket.requester.banned_at && <p className="text-xs text-destructive">Banned</p>}
                  </div>
                </div>
              )}
            </CardContent>
          </Card>

          {ticket.recent_tickets.length > 0 && (
            <Card>
              <CardHeader>
                <CardTitle className="text-sm">Other tickets from this workspace</CardTitle>
              </CardHeader>
              <CardContent>
                <ul className="space-y-2 text-sm">
                  {ticket.recent_tickets.map((t) => (
                    <li key={t.id} className="flex items-center justify-between gap-2">
                      <Link href={ADMIN_ROUTES.supportDetail(t.id)} className="min-w-0 truncate hover:text-primary">
                        <span className="text-xs tabular-nums text-muted-foreground">#{t.number}</span>{" "}
                        <span dir="auto">{t.subject}</span>
                      </Link>
                      <TicketStatusBadge status={t.status} labels={ADMIN_STATUS_LABELS} />
                    </li>
                  ))}
                </ul>
              </CardContent>
            </Card>
          )}
        </div>
      </div>
    </div>
  );
}

function BackLink() {
  return (
    <Link
      href={ADMIN_ROUTES.support}
      className="inline-flex items-center gap-1.5 text-sm text-muted-foreground hover:text-primary"
    >
      <ArrowLeft className="size-4" /> Support inbox
    </Link>
  );
}
