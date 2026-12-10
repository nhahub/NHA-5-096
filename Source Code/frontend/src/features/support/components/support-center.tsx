"use client";

import Link from "next/link";
import { useRouter } from "next/navigation";
import { useCallback, useEffect, useState } from "react";
import { Bot, ChevronRight, LifeBuoy, Loader2, Plus, Send, TicketPlus } from "lucide-react";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { CUSTOMER_ROUTES } from "@/config/routes";
import { FormattedMessage, TicketStatusBadge } from "@/features/support/components/ticket-parts";
import {
  CATEGORY_LABELS,
  SELECT,
  STATUS_LABELS,
  formatAgo,
  type Ticket,
  type TicketCategory,
  type TicketDetail,
  type TicketPage,
} from "@/features/support/support-types";
import { ApiError, api } from "@/lib/api";
import { cn } from "@/lib/utils";

type Tab = "active" | "closed" | "all";
const TABS: { value: Tab; label: string }[] = [
  { value: "active", label: "Open" },
  { value: "closed", label: "Closed" },
  { value: "all", label: "All" },
];
const PAGE_SIZE = 20;

interface AiChatMessage {
  role: "user" | "assistant";
  content: string;
}

interface AiTriageResponse {
  reply: string;
  needs_escalation: boolean;
  suggested_category: TicketCategory;
  suggested_subject: string;
  reason: string;
}

function AiSupportAssistant({ onCancel }: { onCancel: () => void }) {
  const router = useRouter();
  const [messages, setMessages] = useState<AiChatMessage[]>([
    {
      role: "assistant",
      content:
        "Hi! I'm the NEXUS AI Support Assistant. Ask me any question about WhatsApp linking, ICP, Leads, Outreach, Workspaces, or your account. If your issue needs an admin (technical bugs, billing, or account access), I'll help you open a support ticket.",
    },
  ]);
  const [input, setInput] = useState("");
  const [thinking, setThinking] = useState(false);
  const [escalation, setEscalation] = useState<{
    subject: string;
    category: TicketCategory;
    reason: string;
  } | null>(null);
  const [escalating, setEscalating] = useState(false);
  const [error, setError] = useState<string | null>(null);

  async function sendToAi(e: React.FormEvent) {
    e.preventDefault();
    const text = input.trim();
    if (!text || thinking) return;

    const nextMessages: AiChatMessage[] = [...messages, { role: "user", content: text }];
    setMessages(nextMessages);
    setInput("");
    setError(null);
    setThinking(true);

    try {
      const res = await api.post<AiTriageResponse>("/support/ai-chat", {
        messages: nextMessages.slice(1),
      });
      setMessages((prev) => [...prev, { role: "assistant", content: res.reply }]);
      if (res.needs_escalation) {
        setEscalation({
          subject: res.suggested_subject || text.slice(0, 80),
          category: res.suggested_category || "other",
          reason: res.reason,
        });
      }
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Could not reach the AI support assistant.");
    } finally {
      setThinking(false);
    }
  }

  async function openEscalatedTicket(e: React.FormEvent) {
    e.preventDefault();
    if (!escalation || escalation.subject.trim().length < 3 || escalating) return;
    setEscalating(true);
    setError(null);
    const transcript =
      "--- AI Support Transcript ---\n\n" +
      messages
        .slice(1)
        .map((m) => `${m.role === "user" ? "Customer" : "AI Assistant"}: ${m.content}`)
        .join("\n\n");
    try {
      const ticket = await api.post<TicketDetail>("/support/tickets", {
        subject: escalation.subject.trim(),
        category: escalation.category,
        body: transcript.slice(0, 5000),
      });
      router.push(CUSTOMER_ROUTES.supportDetail(ticket.id));
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Could not open your support ticket.");
      setEscalating(false);
    }
  }

  return (
    <Card>
      <CardHeader className="flex flex-row items-start justify-between gap-3">
        <div>
          <CardTitle className="flex items-center gap-2 text-base">
            <Bot className="size-4 text-primary" />
            AI Support Assistant
          </CardTitle>
          <CardDescription>
            Chat with our AI assistant first. Technical, billing, or account-specific issues can be escalated to a live support ticket.
          </CardDescription>
        </div>
        <Button type="button" variant="outline" size="sm" onClick={onCancel}>
          Close
        </Button>
      </CardHeader>
      <CardContent className="space-y-4">
        <div className="max-h-80 space-y-3 overflow-y-auto rounded-xl border border-border/70 bg-surface/40 p-4">
          {messages.map((m, idx) => (
            <div
              key={idx}
              className={cn(
                "flex flex-col gap-1 rounded-xl px-3.5 py-2.5 text-sm",
                m.role === "user"
                  ? "ml-auto max-w-[85%] bg-primary text-primary-foreground"
                  : "mr-auto max-w-[88%] border border-border/70 bg-card text-foreground",
              )}
            >
              <span className="text-[10px] font-semibold uppercase opacity-75">
                {m.role === "user" ? "You" : "NEXUS AI"}
              </span>
              <FormattedMessage text={m.content} />
            </div>
          ))}
          {thinking && (
            <div className="mr-auto flex items-center gap-2 rounded-xl border border-border/70 bg-card px-3.5 py-2 text-xs text-muted-foreground">
              <Loader2 className="size-3.5 animate-spin" />
              Thinking...
            </div>
          )}
        </div>

        <form onSubmit={(e) => void sendToAi(e)} className="flex items-center gap-2">
          <Input
            dir="auto"
            value={input}
            onChange={(e) => setInput(e.target.value)}
            placeholder="Describe your question or issue..."
            disabled={thinking}
            className="flex-1"
          />
          <Button type="submit" disabled={!input.trim() || thinking}>
            <Send className="mr-1.5 size-4" />
            Send
          </Button>
        </form>

        {escalation && (
          <form
            onSubmit={(e) => void openEscalatedTicket(e)}
            className="space-y-3 rounded-xl border border-primary/30 bg-primary/5 p-4"
          >
            <div className="flex items-center gap-2 text-sm font-semibold text-foreground">
              <TicketPlus className="size-4 text-primary" />
              Ready to open a support ticket with the NEXUS team
            </div>
            {escalation.reason && <p className="text-xs text-muted-foreground">{escalation.reason}</p>}
            <div className="grid gap-3 sm:grid-cols-[1fr_200px]">
              <div className="space-y-1">
                <Label htmlFor="esc-subject" className="text-xs">Ticket Subject</Label>
                <Input
                  id="esc-subject"
                  required
                  minLength={3}
                  maxLength={200}
                  value={escalation.subject}
                  onChange={(e) => setEscalation({ ...escalation, subject: e.target.value })}
                />
              </div>
              <div className="space-y-1">
                <Label htmlFor="esc-category" className="text-xs">Topic</Label>
                <select
                  id="esc-category"
                  value={escalation.category}
                  onChange={(e) =>
                    setEscalation({ ...escalation, category: e.target.value as TicketCategory })
                  }
                  className={cn(SELECT, "w-full")}
                >
                  {(Object.keys(CATEGORY_LABELS) as TicketCategory[]).map((c) => (
                    <option key={c} value={c}>
                      {CATEGORY_LABELS[c]}
                    </option>
                  ))}
                </select>
              </div>
            </div>
            <div className="flex justify-end">
              <Button type="submit" disabled={escalating || escalation.subject.trim().length < 3}>
                {escalating && <Loader2 className="mr-1.5 size-4 animate-spin" />}
                Open Support Ticket
              </Button>
            </div>
          </form>
        )}

        {error && (
          <p role="alert" className="rounded-lg border border-destructive/30 bg-destructive/10 px-3 py-2 text-sm text-destructive">
            {error}
          </p>
        )}
      </CardContent>
    </Card>
  );
}

export function SupportCenter() {
  const [tab, setTab] = useState<Tab>("active");
  const [page, setPage] = useState(1);
  const [creating, setCreating] = useState(false);
  const [data, setData] = useState<TicketPage<Ticket> | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);

  const load = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      const params = new URLSearchParams({ status: tab, page: String(page), page_size: String(PAGE_SIZE) });
      setData(await api.get<TicketPage<Ticket>>(`/support/tickets?${params.toString()}`));
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Could not load your tickets.");
    } finally {
      setLoading(false);
    }
  }, [tab, page]);

  useEffect(() => {
    void Promise.resolve().then(() => load());
  }, [load]);

  const lastPage = Math.max(1, Math.ceil((data?.total ?? 0) / PAGE_SIZE));

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div>
          <h1 className="flex items-center gap-2 text-xl font-bold tracking-tight text-foreground">
            <LifeBuoy className="size-5 text-primary" /> Support
          </h1>
          <p className="text-sm text-muted-foreground">Ask the NEXUS team for help and follow their answers.</p>
        </div>
        {!creating && (
          <Button onClick={() => setCreating(true)}>
            <Plus className="size-4" /> Ask AI / New ticket
          </Button>
        )}
      </div>

      {creating && <AiSupportAssistant onCancel={() => setCreating(false)} />}

      <Card>
        <CardHeader className="gap-3">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <CardTitle className="text-base">Your tickets</CardTitle>
            <div className="flex gap-1.5" role="tablist" aria-label="Ticket status">
              {TABS.map((t) => (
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
          </div>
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
            <div className="py-10 text-center text-sm text-muted-foreground">
              {tab === "closed" ? "No closed tickets." : "No open tickets. Need help? Open a new ticket."}
            </div>
          ) : (
            <ul className={cn("divide-y divide-border/70", loading && "opacity-60")}>
              {data?.items.map((t) => (
                <li key={t.id}>
                  <Link
                    href={CUSTOMER_ROUTES.supportDetail(t.id)}
                    className="flex items-center gap-3 rounded-lg px-1 py-3 hover:bg-muted/40"
                  >
                    <div className="min-w-0 flex-1">
                      <p className="flex flex-wrap items-center gap-2">
                        <span className="text-xs tabular-nums text-muted-foreground">#{t.number}</span>
                        <span dir="auto" className={cn("truncate text-sm", t.has_new_reply ? "font-bold" : "font-medium")}>
                          {t.subject}
                        </span>
                        {t.has_new_reply && <Badge>New reply</Badge>}
                      </p>
                      <p className="mt-0.5 text-xs text-muted-foreground">
                        {CATEGORY_LABELS[t.category]} · {t.message_count} message{t.message_count === 1 ? "" : "s"} ·
                        updated {formatAgo(t.last_message_at)}
                      </p>
                    </div>
                    <TicketStatusBadge status={t.status} labels={STATUS_LABELS} />
                    <ChevronRight className="size-4 shrink-0 text-muted-foreground" />
                  </Link>
                </li>
              ))}
            </ul>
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
