"use client";

import Link from "next/link";
import { useCallback, useEffect, useState } from "react";
import { ArrowLeft, Loader2, Send } from "lucide-react";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardHeader } from "@/components/ui/card";
import { CUSTOMER_ROUTES } from "@/config/routes";
import { TicketStatusBadge, TicketThread } from "@/features/support/components/ticket-parts";
import {
  CATEGORY_LABELS,
  DONE_STATUSES,
  STATUS_LABELS,
  TEXTAREA,
  formatWhen,
  type TicketDetail,
} from "@/features/support/support-types";
import { ApiError, api } from "@/lib/api";

export function SupportTicketView({ id }: { id: string }) {
  const [ticket, setTicket] = useState<TicketDetail | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [reply, setReply] = useState("");
  const [busy, setBusy] = useState<"reply" | "close" | null>(null);

  const load = useCallback(async () => {
    try {
      setTicket(await api.get<TicketDetail>(`/support/tickets/${id}`));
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
        .get<TicketDetail>(`/support/tickets/${id}`, { suppressUnauthorizedRedirect: true })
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

    const es = new EventSource(`/api/v1/support/tickets/${id}/stream`);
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

  async function send() {
    if (!reply.trim()) return;
    setBusy("reply");
    try {
      await api.post(`/support/tickets/${id}/messages`, { body: reply.trim() });
      setReply("");
      await load();
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Could not send your reply.");
    } finally {
      setBusy(null);
    }
  }

  async function close() {
    if (!window.confirm("Close this ticket? You can reopen it later by replying.")) return;
    setBusy("close");
    try {
      await api.post(`/support/tickets/${id}/close`, {});
      await load();
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Could not close this ticket.");
    } finally {
      setBusy(null);
    }
  }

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

  const done = DONE_STATUSES.includes(ticket.status);

  return (
    <div className="space-y-6">
      <BackLink />
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div className="min-w-0">
          <h1 className="flex flex-wrap items-center gap-2 text-xl font-bold tracking-tight text-foreground">
            <span className="tabular-nums text-muted-foreground">#{ticket.number}</span>
            <span dir="auto">{ticket.subject}</span>
          </h1>
          <p className="text-sm text-muted-foreground">
            {CATEGORY_LABELS[ticket.category]} · opened {formatWhen(ticket.created_at)}
          </p>
        </div>
        <div className="flex items-center gap-2">
          <span className="inline-flex items-center gap-1.5 rounded-full border border-emerald-500/30 bg-emerald-500/10 px-2.5 py-0.5 text-[11px] font-medium text-emerald-700 dark:text-emerald-300">
            <span className="size-1.5 animate-pulse rounded-full bg-emerald-500" />
            Live
          </span>
          <TicketStatusBadge status={ticket.status} labels={STATUS_LABELS} />
          {!done && (
            <Button size="sm" variant="outline" disabled={busy !== null} onClick={() => void close()}>
              {busy === "close" && <Loader2 className="size-4 animate-spin" />} Close ticket
            </Button>
          )}
        </div>
      </div>

      <Card>
        <CardHeader className="pb-0" />
        <CardContent className="space-y-5">
          <TicketThread
            messages={ticket.messages.map((m) => ({
              id: m.id,
              createdAt: m.created_at,
              author: m.is_you ? "You" : m.author_name,
              body: m.body,
              ownSide: m.author_side === "customer",
              fromTeam: m.author_side === "admin",
            }))}
          />

          <div className="space-y-2 border-t border-border pt-4">
            {ticket.status === "waiting_customer" && (
              <p className="text-sm text-muted-foreground">The NEXUS team is waiting for your answer.</p>
            )}
            {done && (
              <p className="text-sm text-muted-foreground">
                This ticket is {STATUS_LABELS[ticket.status].toLowerCase()}. Replying opens it again.
              </p>
            )}
            <textarea
              aria-label="Your reply"
              dir="auto"
              rows={4}
              maxLength={5000}
              placeholder="Write a reply…"
              value={reply}
              onChange={(e) => setReply(e.target.value)}
              className={TEXTAREA}
            />
            {error && (
              <p role="alert" className="text-sm text-destructive">
                {error}
              </p>
            )}
            <div className="flex justify-end">
              <Button disabled={!reply.trim() || busy !== null} onClick={() => void send()}>
                {busy === "reply" ? <Loader2 className="size-4 animate-spin" /> : <Send className="size-4" />}
                {done ? "Reply and reopen" : "Send reply"}
              </Button>
            </div>
          </div>
        </CardContent>
      </Card>
    </div>
  );
}

function BackLink() {
  return (
    <Link
      href={CUSTOMER_ROUTES.support}
      className="inline-flex items-center gap-1.5 text-sm text-muted-foreground hover:text-primary"
    >
      <ArrowLeft className="size-4" /> All tickets
    </Link>
  );
}
