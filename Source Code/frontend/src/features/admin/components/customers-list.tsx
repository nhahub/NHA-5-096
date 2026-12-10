"use client";

import Link from "next/link";
import { useCallback, useEffect, useState } from "react";
import { Building2, ChevronRight, Loader2, Search } from "lucide-react";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardHeader } from "@/components/ui/card";
import { Input } from "@/components/ui/input";
import { ADMIN_ROUTES } from "@/config/routes";
import {
  WHATSAPP_LABELS,
  formatAgo,
  formatCount,
  type CustomerRow,
} from "@/features/admin/customers-types";
import type { Paged } from "@/features/admin/moderation-types";
import { ApiError, api } from "@/lib/api";
import { cn } from "@/lib/utils";

type StatusFilter = "all" | "active" | "suspended";
const PAGE_SIZE = 25;

function StatusBadge({ row }: { row: CustomerRow }) {
  if (row.suspended_at) {
    return <Badge variant="outline" className="border-destructive/30 bg-destructive/10 text-destructive">Suspended</Badge>;
  }
  if (!row.onboarding_completed) return <Badge variant="outline">Onboarding</Badge>;
  return row.agent_enabled ? <Badge>Agent on</Badge> : <Badge variant="outline">Agent off</Badge>;
}

export function CustomersList() {
  const [status, setStatus] = useState<StatusFilter>("all");
  const [query, setQuery] = useState("");
  const [search, setSearch] = useState("");
  const [page, setPage] = useState(1);
  const [data, setData] = useState<Paged<CustomerRow> | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    // Deep link from the dashboard: /admin/customers?status=suspended
    const wanted = new URLSearchParams(window.location.search).get("status");
    if (wanted === "active" || wanted === "suspended") {
      void Promise.resolve().then(() => setStatus(wanted));
    }
  }, []);

  const load = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      const params = new URLSearchParams({ status, page: String(page), page_size: String(PAGE_SIZE) });
      if (search) params.set("q", search);
      setData(await api.get<Paged<CustomerRow>>(`/admin/customers?${params.toString()}`));
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Could not load customers.");
    } finally {
      setLoading(false);
    }
  }, [status, search, page]);

  useEffect(() => {
    void Promise.resolve().then(() => load());
  }, [load]);

  const lastPage = Math.max(1, Math.ceil((data?.total ?? 0) / PAGE_SIZE));

  return (
    <div className="space-y-6">
      <div>
        <h1 className="flex items-center gap-2 text-xl font-bold tracking-tight text-foreground">
          <Building2 className="size-5 text-primary" /> Customers Management
        </h1>
        <p className="text-sm text-muted-foreground">
          Every customer workspace: who owns it, how much they use NEXUS, and whether anything is wrong.
        </p>
      </div>

      <Card>
        <CardHeader className="gap-3">
          <div className="flex flex-wrap items-center justify-between gap-3">
            <div className="flex flex-wrap gap-1.5" role="tablist" aria-label="Workspace status">
              {(["all", "active", "suspended"] as const).map((s) => (
                <Button
                  key={s}
                  role="tab"
                  aria-selected={status === s}
                  size="sm"
                  variant={status === s ? "default" : "outline"}
                  onClick={() => {
                    setStatus(s);
                    setPage(1);
                  }}
                  className="capitalize"
                >
                  {s}
                </Button>
              ))}
            </div>
            <form
              className="flex w-full gap-2 sm:w-80"
              onSubmit={(e) => {
                e.preventDefault();
                setSearch(query.trim());
                setPage(1);
              }}
            >
              <Input
                type="search"
                dir="auto"
                aria-label="Search customers"
                placeholder="Workspace, company or email"
                value={query}
                onChange={(e) => setQuery(e.target.value)}
              />
              <Button type="submit" size="sm" variant="outline" aria-label="Search">
                <Search className="size-4" />
              </Button>
            </form>
          </div>
          <p className="text-xs text-muted-foreground">
            {data ? `${formatCount(data.total)} workspace${data.total === 1 ? "" : "s"}` : " "}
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
            <p className="py-10 text-center text-sm text-muted-foreground">No customers found.</p>
          ) : (
            <div className={cn("overflow-x-auto", loading && "opacity-60")}>
              <table className="w-full text-sm">
                <thead>
                  <tr className="border-b border-border text-left text-xs text-muted-foreground">
                    <th className="py-2 pr-3 font-medium">Workspace</th>
                    <th className="py-2 pr-3 font-medium">Owner</th>
                    <th className="py-2 pr-3 font-medium">Status</th>
                    <th className="py-2 pr-3 font-medium">WhatsApp</th>
                    <th className="py-2 pr-3 text-right font-medium">Leads</th>
                    <th className="py-2 pr-3 text-right font-medium">Msgs (7 d)</th>
                    <th className="py-2 pr-3 font-medium">Last active</th>
                    <th className="py-2 font-medium">
                      <span className="sr-only">Open</span>
                    </th>
                  </tr>
                </thead>
                <tbody>
                  {data?.items.map((c) => (
                    <tr key={c.id} className="border-b border-border/60 last:border-0 hover:bg-muted/40">
                      <td className="py-2.5 pr-3">
                        <Link href={`${ADMIN_ROUTES.customers}/${c.id}`} className="font-medium hover:text-primary">
                          <span dir="auto">{c.company_name || c.name}</span>
                        </Link>
                        <p className="text-xs text-muted-foreground">
                          Joined {new Date(c.created_at).toLocaleDateString()}
                          {c.open_flags > 0 && (
                            <span className="ml-1.5 text-destructive">
                              · {c.open_flags} open flag{c.open_flags === 1 ? "" : "s"}
                            </span>
                          )}
                        </p>
                      </td>
                      <td className="py-2.5 pr-3">
                        {c.owner ? (
                          <>
                            <p dir="auto">{c.owner.full_name || "—"}</p>
                            <p className="text-xs text-muted-foreground">
                              {c.owner.email}
                              {c.owner.banned_at && <span className="ml-1 text-destructive">(banned)</span>}
                            </p>
                          </>
                        ) : (
                          <span className="text-muted-foreground">No owner</span>
                        )}
                      </td>
                      <td className="py-2.5 pr-3">
                        <StatusBadge row={c} />
                      </td>
                      <td className="py-2.5 pr-3 text-xs">
                        <span className={c.whatsapp_status === "error" ? "text-destructive" : "text-muted-foreground"}>
                          {WHATSAPP_LABELS[c.whatsapp_status] ?? c.whatsapp_status}
                        </span>
                      </td>
                      <td className="py-2.5 pr-3 text-right tabular-nums">{formatCount(c.leads_count)}</td>
                      <td className="py-2.5 pr-3 text-right tabular-nums">{formatCount(c.messages_7d)}</td>
                      <td className="py-2.5 pr-3 text-xs text-muted-foreground">{formatAgo(c.last_activity_at)}</td>
                      <td className="py-2.5 text-right">
                        <Link
                          href={`${ADMIN_ROUTES.customers}/${c.id}`}
                          aria-label={`Open ${c.company_name || c.name}`}
                          className="inline-flex text-muted-foreground hover:text-primary"
                        >
                          <ChevronRight className="size-4" />
                        </Link>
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
