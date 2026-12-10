"use client";

import Link from "next/link";
import { useCallback, useEffect, useState } from "react";
import {
  AlertCircle,
  ArrowRight,
  Bell,
  Bot,
  CheckCircle2,
  Flame,
  Loader2,
  MessageSquare,
  Power,
  RefreshCw,
  Send,
  Sparkles,
  Trophy,
  Users,
} from "lucide-react";
import { AutoDirText } from "@/components/shared/auto-dir-text";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { ApiError, api } from "@/lib/api";
import { cn } from "@/lib/utils";

interface DashboardData {
  kpis: {
    today_new_leads: number;
    week_new_leads: number;
    total_leads: number;
    qualified_leads: number;
    messages_sent: number;
    replies: number;
    hot_leads: number;
    won_leads: number;
    week_llm_cost_usd: number;
  };
  agent: {
    enabled: boolean;
    demo_mode: boolean;
    autonomy_mode: string;
    first_touch_mode: string;
    last_run: {
      id: string;
      kind: string;
      status: string;
      created_at: string;
      output_summary: Record<string, unknown> | null;
    } | null;
    next_scheduled_run: string | null;
  };
  attention: {
    pending_approvals: number;
    assisted_waiting: number;
    wants_management: number;
  };
  latest_hot_leads: {
    id: string;
    name: string;
    governorate: string | null;
    city: string | null;
    status: string;
    score: number | null;
    last_inbound_at: string | null;
  }[];
  latest_notifications: {
    id: string;
    lead_id: string | null;
    kind: string;
    title: string;
    body: string;
    read_at: string | null;
    created_at: string;
  }[];
  unread_notifications_count: number;
}

export function DashboardWorkspace() {
  const [data, setData] = useState<DashboardData | null>(null);
  const [loading, setLoading] = useState(true);
  const [togglingAgent, setTogglingAgent] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const loadDashboard = useCallback(async () => {
    setError(null);
    try {
      const res = await api.get<DashboardData>("/dashboard");
      setData(res);
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Could not load dashboard.");
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    let active = true;
    api
      .get<DashboardData>("/dashboard")
      .then((res) => {
        if (active) setData(res);
      })
      .catch((err) => {
        if (active) setError(err instanceof ApiError ? err.message : "Could not load dashboard.");
      })
      .finally(() => {
        if (active) setLoading(false);
      });
    return () => {
      active = false;
    };
  }, []);

  async function handleToggleAgent() {
    if (!data) return;
    setTogglingAgent(true);
    setError(null);
    try {
      await api.put("/settings", { agent_enabled: !data.agent.enabled });
      await loadDashboard();
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Could not toggle AI agent.");
    } finally {
      setTogglingAgent(false);
    }
  }

  if (loading) {
    return (
      <div className="flex min-h-[300px] items-center justify-center gap-2 text-sm text-muted-foreground">
        <Loader2 className="size-4 animate-spin text-primary" />
        Loading dashboard...
      </div>
    );
  }

  if (!data) {
    return (
      <div className="rounded-lg border border-red-500/30 bg-red-50 px-4 py-3 text-sm text-red-700 dark:bg-red-950/40 dark:text-red-200">
        {error ?? "Could not load dashboard."}
      </div>
    );
  }

  const { kpis, agent, attention, latest_hot_leads, latest_notifications } = data;
  const totalAttention = attention.pending_approvals + attention.assisted_waiting + attention.wants_management;

  return (
    <div className="space-y-6">
      {/* Header + Agent Master Switch */}
      <div className="flex flex-wrap items-center justify-between gap-4">
        <div>
          <h1 className="text-2xl font-bold tracking-tight text-foreground">Command Dashboard</h1>
          <p className="mt-1 text-sm text-muted-foreground">
            Monitor your AI SDR pipeline, pending approvals, and hot lead escalations.
          </p>
        </div>

        <div className="flex flex-wrap items-center gap-2.5">
          <Button
            type="button"
            variant="outline"
            size="sm"
            onClick={() => {
              setLoading(true);
              void loadDashboard();
            }}
          >
            <RefreshCw className="mr-1.5 size-3.5" />
            Refresh
          </Button>
          <Button
            type="button"
            size="sm"
            disabled={togglingAgent}
            onClick={() => void handleToggleAgent()}
            className={cn(
              "font-semibold",
              agent.enabled
                ? "bg-emerald-600 text-white hover:bg-emerald-700 dark:bg-lime-500 dark:text-[#0A140C]"
                : "bg-zinc-700 text-white hover:bg-zinc-800",
            )}
          >
            {togglingAgent ? <Loader2 className="mr-1.5 size-3.5 animate-spin" /> : <Power className="mr-1.5 size-3.5" />}
            Agent: {agent.enabled ? "ON (Active)" : "OFF (Paused)"}
          </Button>
        </div>
      </div>

      {error && (
        <div className="flex items-center gap-2 rounded-lg border border-red-500/30 bg-red-50 px-4 py-3 text-xs text-red-700 dark:bg-red-950/40 dark:text-red-200">
          <AlertCircle className="size-4 shrink-0" />
          <span>{error}</span>
        </div>
      )}

      {/* Agent Status Strip */}
      <Card className="border-border/80 bg-card">
        <CardContent className="flex flex-wrap items-center justify-between gap-4 py-4 text-xs">
          <div className="flex flex-wrap items-center gap-3">
            <div className="flex size-9 items-center justify-center rounded-xl bg-primary/15 text-primary dark:bg-lime-500/15 dark:text-lime-300">
              <Bot className="size-5" />
            </div>
            <div>
              <p className="font-semibold text-foreground">
                AI SDR Status:{" "}
                <span className={agent.enabled ? "text-emerald-600 dark:text-lime-400" : "text-amber-600"}>
                  {agent.enabled ? "Running" : "Paused"}
                </span>
              </p>
              <p className="text-muted-foreground">
                Autonomy: <span className="font-medium capitalize">{agent.autonomy_mode.replace(/_/g, " ")}</span> ·
                First Touch: <span className="font-medium capitalize">{agent.first_touch_mode.replace(/_/g, " ")}</span>
                {agent.demo_mode ? " · Demo Sandbox ON" : ""}
              </p>
            </div>
          </div>

          <div className="flex flex-wrap items-center gap-4 text-muted-foreground">
            {agent.last_run && (
              <Link href={`/activity/${agent.last_run.id}`} className="hover:text-primary hover:underline">
                Last run: <span className="font-semibold capitalize">{agent.last_run.kind.replace(/_/g, " ")}</span> (
                {agent.last_run.status})
              </Link>
            )}
            {agent.next_scheduled_run && (
              <span>Next scheduled: {new Date(agent.next_scheduled_run).toLocaleString()}</span>
            )}
          </div>
        </CardContent>
      </Card>

      {/* KPI Grid */}
      <div className="grid gap-4 sm:grid-cols-2 lg:grid-cols-4">
        <Card className="border-border/80 bg-card">
          <CardHeader className="pb-2">
            <CardDescription className="flex items-center justify-between text-xs">
              Total Leads
              <Users className="size-4 text-muted-foreground" />
            </CardDescription>
            <CardTitle className="text-2xl font-bold">{kpis.total_leads}</CardTitle>
          </CardHeader>
          <CardContent className="text-xs text-muted-foreground">
            +{kpis.today_new_leads} today · {kpis.qualified_leads} qualified
          </CardContent>
        </Card>

        <Card className="border-border/80 bg-card">
          <CardHeader className="pb-2">
            <CardDescription className="flex items-center justify-between text-xs">
              Outreach Sent
              <Send className="size-4 text-muted-foreground" />
            </CardDescription>
            <CardTitle className="text-2xl font-bold">{kpis.messages_sent}</CardTitle>
          </CardHeader>
          <CardContent className="text-xs text-muted-foreground">
            {kpis.replies} inbound replies received
          </CardContent>
        </Card>

        <Card className="border-border/80 bg-card">
          <CardHeader className="pb-2">
            <CardDescription className="flex items-center justify-between text-xs">
              Hot Leads
              <Flame className="size-4 text-amber-500" />
            </CardDescription>
            <CardTitle className="text-2xl font-bold">{kpis.hot_leads}</CardTitle>
          </CardHeader>
          <CardContent className="text-xs text-muted-foreground">
            Interested, requesting offer, or escalation
          </CardContent>
        </Card>

        <Card className="border-border/80 bg-card">
          <CardHeader className="pb-2">
            <CardDescription className="flex items-center justify-between text-xs">
              Won Deals &amp; Cost
              <Trophy className="size-4 text-emerald-500" />
            </CardDescription>
            <CardTitle className="text-2xl font-bold">{kpis.won_leads}</CardTitle>
          </CardHeader>
          <CardContent className="text-xs text-muted-foreground">
            7-day LLM cost: \${kpis.week_llm_cost_usd.toFixed(4)}
          </CardContent>
        </Card>
      </div>

      {/* Attention + Hot Leads + Latest Notifications */}
      <div className="grid gap-6 lg:grid-cols-2">
        {/* Needs Your Attention */}
        <Card className="border-border/80 bg-card">
          <CardHeader>
            <div className="flex items-center justify-between">
              <CardTitle className="flex items-center gap-2 text-base">
                <Sparkles className="size-4 text-amber-500" />
                Needs Your Attention
              </CardTitle>
              <Badge variant={totalAttention > 0 ? "default" : "secondary"}>{totalAttention} items</Badge>
            </div>
            <CardDescription>Items waiting for human review or escalation follow-up.</CardDescription>
          </CardHeader>
          <CardContent className="space-y-3 text-xs">
            <Link
              href="/outreach"
              className="flex items-center justify-between rounded-xl border border-border/80 bg-surface/50 px-4 py-3 hover:border-primary/40 dark:border-[#223D27] dark:bg-[#0A140C]/60"
            >
              <div>
                <p className="font-semibold text-foreground">Pending Message Approvals</p>
                <p className="text-muted-foreground">Review AI drafts before sending</p>
              </div>
              <div className="flex items-center gap-2">
                <Badge variant="secondary">{attention.pending_approvals}</Badge>
                <ArrowRight className="size-3.5 text-muted-foreground" />
              </div>
            </Link>

            <Link
              href="/outreach"
              className="flex items-center justify-between rounded-xl border border-border/80 bg-surface/50 px-4 py-3 hover:border-primary/40 dark:border-[#223D27] dark:bg-[#0A140C]/60"
            >
              <div>
                <p className="font-semibold text-foreground">Assisted WhatsApp Queue</p>
                <p className="text-muted-foreground">Messages ready for manual send</p>
              </div>
              <div className="flex items-center gap-2">
                <Badge variant="secondary">{attention.assisted_waiting}</Badge>
                <ArrowRight className="size-3.5 text-muted-foreground" />
              </div>
            </Link>

            <Link
              href="/pipeline"
              className="flex items-center justify-between rounded-xl border border-border/80 bg-surface/50 px-4 py-3 hover:border-primary/40 dark:border-[#223D27] dark:bg-[#0A140C]/60"
            >
              <div>
                <p className="font-semibold text-foreground">Management Escalations</p>
                <p className="text-muted-foreground">Leads asking for human / manager follow-up</p>
              </div>
              <div className="flex items-center gap-2">
                <Badge variant="secondary">{attention.wants_management}</Badge>
                <ArrowRight className="size-3.5 text-muted-foreground" />
              </div>
            </Link>

            {latest_hot_leads.length > 0 && (
              <div className="space-y-2 border-t border-border/60 pt-3 dark:border-[#223D27]">
                <p className="text-[11px] font-semibold text-muted-foreground uppercase">Latest Hot Leads</p>
                {latest_hot_leads.map((lead) => (
                  <Link
                    key={lead.id}
                    href={`/leads/${lead.id}`}
                    className="flex items-center justify-between rounded-lg border border-border/70 px-3 py-2 hover:bg-surface/60 dark:border-[#223D27]"
                  >
                    <div className="min-w-0">
                      <AutoDirText as="p" className="truncate font-semibold text-foreground">
                        {lead.name}
                      </AutoDirText>
                      <p className="text-[11px] text-muted-foreground">
                        {[lead.city, lead.governorate].filter(Boolean).join(", ") || "Egypt"}
                      </p>
                    </div>
                    <Badge variant="outline" className="text-[10px] capitalize">
                      {lead.status.replace(/_/g, " ")}
                    </Badge>
                  </Link>
                ))}
              </div>
            )}
          </CardContent>
        </Card>

        {/* Recent Notifications & Activity */}
        <Card className="border-border/80 bg-card">
          <CardHeader>
            <div className="flex items-center justify-between">
              <CardTitle className="flex items-center gap-2 text-base">
                <Bell className="size-4 text-primary dark:text-lime-400" />
                Recent Alerts &amp; Activity
              </CardTitle>
            </div>
            <CardDescription>Real-time owner alerts, escalations, and channel events.</CardDescription>
          </CardHeader>
          <CardContent>
            {latest_notifications.length === 0 ? (
              <div className="py-10 text-center text-xs text-muted-foreground">
                <CheckCircle2 className="mx-auto mb-2 size-7 text-muted-foreground/50" />
                No alerts yet. Escalations and hot lead replies will appear here.
              </div>
            ) : (
              <div className="space-y-2.5">
                {latest_notifications.map((n) => (
                  <div
                    key={n.id}
                    className={cn(
                      "rounded-xl border px-3.5 py-2.5 text-xs",
                      n.read_at
                        ? "border-border/60 bg-surface/30 dark:border-[#223D27]"
                        : "border-amber-500/30 bg-amber-500/5",
                    )}
                  >
                    <div className="flex items-start justify-between gap-2">
                      <AutoDirText as="p" className="font-semibold text-foreground">
                        {n.title}
                      </AutoDirText>
                      <span className="shrink-0 text-[10px] text-muted-foreground">
                        {new Date(n.created_at).toLocaleString()}
                      </span>
                    </div>
                    {n.body && (
                      <AutoDirText as="p" className="mt-1 text-muted-foreground">
                        {n.body}
                      </AutoDirText>
                    )}
                    {n.lead_id && (
                      <Link
                        href={`/leads/${n.lead_id}`}
                        className="mt-1.5 inline-flex items-center gap-1 text-[11px] font-semibold text-primary hover:underline"
                      >
                        <MessageSquare className="size-3" />
                        Open Lead
                      </Link>
                    )}
                  </div>
                ))}
              </div>
            )}
          </CardContent>
        </Card>
      </div>
    </div>
  );
}
