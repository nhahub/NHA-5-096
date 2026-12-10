"use client";

import Link from "next/link";
import { useCallback, useEffect, useState } from "react";
import { Inbox, LifeBuoy, Loader2, MessageCircleWarning, Search, Siren, UserCheck } from "lucide-react";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardHeader } from "@/components/ui/card";
import { Input } from "@/components/ui/input";
import { ADMIN_ROUTES } from "@/config/routes";
import { TicketPriorityBadge, TicketStatusBadge } from "@/features/support/components/ticket-parts";
import {
  ADMIN_STATUS_LABELS,
  CATEGORY_LABELS,
  SELECT,
  formatAgo,
  type AdminTicketList,
  type TicketStatus,
} from "@/features/support/support-types";
import { ApiError, api } from "@/lib/api";
import { cn } from "@/lib/utils";

type StatusFilter = "active" | TicketStatus | "all";
type View = "all" | "needs_reply" | "mine";
const PAGE_SIZE = 25;

function Stat({
  label,
  value,
  icon: Icon,
  active,
  tone,
  onClick,
}: {
  label: string;
  value: number | undefined;
  icon: typeof Inbox;
  active: boolean;
  tone?: string;
  onClick: () => void;
}) {
  return (
    <button
      type="button"
      aria-pressed={active}
      onClick={onClick}
      className={cn(
        "flex items-center gap-3 rounded-2xl border bg-card px-4 py-3 text-left transition-colors hover:border-primary/40",
        active ? "border-primary ring-1 ring-primary/30" : "border-border",
      )}
    >
      <span className={cn("rounded-xl bg-muted p-2.5", tone)}>
        <Icon className="size-4" />
      </span>
      <span>
        <span className="block text-2xl font-bold tabular-nums text-foreground">{value ?? "–"}</span>
        <span className="block text-xs text-muted-foreground">{label}</span>
      </span>
    </button>
  );
}

export function SupportInbox() {
  const [view, setView] = useState<View>("all");
  const [status, setStatus] = useState<StatusFilter>("active");
  const [urgentOnly, setUrgentOnly] = useState(false);
  const [query, setQuery] = useState("");
  const [search, setSearch] = useState("");
  const [page, setPage] = useState(1);
  const [data, setData] = useState<AdminTicketList | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);

  const load = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      const params = new URLSearchParams({ status, page: String(page), page_size: String(PAGE_SIZE) });
      if (view === "needs_reply") params.set("needs_reply", "true");
      if (view === "mine") params.set("mine", "true");
      if (urgentOnly) params.set("priority", "urgent");
      if (search) params.set("q", search);
      setData(await api.get<AdminTicketList>(`/admin/support/tickets?${params.toString()}`));
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Could not load tickets.");
    } finally {
      setLoading(false);
    }
  }, [status, view, search, page, urgentOnly]);

  useEffect(() => {
    void Promise.resolve().then(() => load());
  }, [load]);

  useEffect(() => {
    const es = new EventSource("/api/v1/admin/support/stream");
    es.onmessage = (event) => {
      try {
        const parsed = JSON.parse(event.data) as { type?: string };
        if (parsed.type && parsed.type !== "connected") {
          void load();
        }
      } catch {
        // ignore
      }
    };
    return () => {
      es.close();
    };
  }, [load]);

  function pick(next: View, urgent = false) {
    setView(next);
    setUrgentOnly(urgent);
    setStatus("active");
    setPage(1);
  }

  const lastPage = Math.max(1, Math.ceil((data?.total ?? 0) / PAGE_SIZE));

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div>
          <h1 className="flex items-center gap-2 text-xl font-bold tracking-tight text-foreground">
            <LifeBuoy className="size-5 text-primary" /> Support Tickets
          </h1>
          <p className="text-sm text-muted-foreground">
            Problems customers reported. Answer them here; the customer is notified inside NEXUS.
          </p>
        </div>
        <Button variant="outline" size="sm" onClick={() => void load()} disabled={loading}>
          Refresh
        </Button>
      </div>

      <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-4">
        <Stat
          label="Open tickets"
          value={data?.counts.active}
          icon={Inbox}
          active={view === "all" && !urgentOnly && status === "active"}
          onClick={() => pick("all")}
        />
        <Stat
          label="Need a reply"
          value={data?.counts.needs_reply}
          icon={MessageCircleWarning}
          tone="text-sky-600 dark:text-sky-400"
          active={view === "needs_reply"}
          onClick={() => pick("needs_reply")}
        />
        <Stat
          label="Urgent"
          value={data?.counts.urgent}
          icon={Siren}
          tone="text-destructive"
          active={urgentOnly}
          onClick={() => pick("all", true)}
        />
        <Stat
          label="Assigned to me"
          value={data?.counts.mine}
          icon={UserCheck}
          tone="text-primary"
          active={view === "mine"}
          onClick={() => pick("mine")}
        />
      </div>

      <Card>
        <CardHeader className="gap-3">
          <div className="flex flex-wrap items-center justify-between gap-3">
            <select
              aria-label="Status"
              value={status}
              onChange={(e) => {
                setStatus(e.target.value as StatusFilter);
                setPage(1);
              }}
              className={SELECT}
            >
              <option value="active">All open</option>
              {(Object.keys(ADMIN_STATUS_LABELS) as TicketStatus[]).map((s) => (
                <option key={s} value={s}>
                  {ADMIN_STATUS_LABELS[s]}
                </option>
              ))}
              <option value="all">Every ticket</option>
            </select>
            <form
              className="flex w-full gap-2 sm:w-96"
              onSubmit={(e) => {
                e.preventDefault();
                setSearch(query.trim());
                setPage(1);
              }}
            >
              <Input
                type="search"
                dir="auto"
                aria-label="Search tickets"
                placeholder="Subject, #number, workspace or email"
                value={query}
                onChange={(e) => setQuery(e.target.value)}
              />
              <Button type="submit" size="sm" variant="outline" aria-label="Search">
                <Search className="size-4" />
              </Button>
            </form>
          </div>
          <p className="text-xs text-muted-foreground">
            {data ? `${data.total} ticket${data.total === 1 ? "" : "s"}` : " "}
            {search && <> matching “{search}”</>}
          </p>
        </CardHeader>
        <CardContent>
          {error && (
            <p role="alert" className="mb-3 rounded-lg border border-destructive/30 bg-destructive/10 px-3 py-2 text-sm text-destructive">
              {error}
            </p>
          )}
          {loading && !data ? (
            <div className="flex justify-center py-10 text-muted-foreground">
              <Loader2 className="size-5 animate-spin" />
            </div>
          ) : data && data.items.length === 0 ? (
            <p className="py-10 text-center text-sm text-muted-foreground">No tickets here.</p>
          ) : (
            <div className={cn("overflow-x-auto", loading && "opacity-60")}>
              <table className="w-full text-sm">
                <thead>
                  <tr className="border-b border-border text-left text-xs text-muted-foreground">
                    <th className="py-2 pr-3 font-medium">Ticket</th>
                    <th className="py-2 pr-3 font-medium">Customer</th>
                    <th className="py-2 pr-3 font-medium">Status</th>
                    <th className="py-2 pr-3 font-medium">Assigned</th>
                    <th className="py-2 font-medium">Last message</th>
                  </tr>
                </thead>
                <tbody>
                  {data?.items.map((t) => (
                    <tr key={t.id} className="border-b border-border/60 last:border-0 hover:bg-muted/40">
                      <td className="py-2.5 pr-3">
                        <Link href={ADMIN_ROUTES.supportDetail(t.id)} className="group block">
                          <span className="flex items-center gap-2">
                            {t.needs_reply && (
                              <span className="size-2 shrink-0 rounded-full bg-sky-500" aria-label="Needs a reply" />
                            )}
                            <span className="text-xs tabular-nums text-muted-foreground">#{t.number}</span>
                            <span dir="auto" className="font-medium group-hover:text-primary">
                              {t.subject}
                            </span>
                            <TicketPriorityBadge priority={t.priority} />
                          </span>
                          <span className="text-xs text-muted-foreground">
                            {CATEGORY_LABELS[t.category]} · {t.message_count} message{t.message_count === 1 ? "" : "s"}
                          </span>
                        </Link>
                      </td>
                      <td className="py-2.5 pr-3">
                        <p dir="auto">{t.workspace.company_name || t.workspace.name}</p>
                        <p className="text-xs text-muted-foreground">{t.requester?.email ?? "—"}</p>
                      </td>
                      <td className="py-2.5 pr-3">
                        <TicketStatusBadge status={t.status} labels={ADMIN_STATUS_LABELS} />
                      </td>
                      <td className="py-2.5 pr-3 text-xs text-muted-foreground">
                        {t.assignee ? t.assignee.full_name || t.assignee.email : "Nobody"}
                      </td>
                      <td className="py-2.5 text-xs text-muted-foreground">
                        {formatAgo(t.last_message_at)}
                        <span className="block">{t.last_message_by === "customer" ? "from customer" : "from NEXUS"}</span>
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
          {data && data.total > PAGE_SIZE && (
            <div className="mt-4 flex items-center justify-between text-sm">
              <Button size="sm" variant="outline" disabled={page <= 1} onClick={() => setPage((p) => p - 1)}>
                Previous
              </Button>
              <span className="text-muted-foreground">
                Page {page} of {lastPage}
              </span>
              <Button size="sm" variant="outline" disabled={page >= lastPage} onClick={() => setPage((p) => p + 1)}>
                Next
              </Button>
            </div>
          )}
        </CardContent>
      </Card>
    </div>
  );
}
