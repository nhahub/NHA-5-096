"use client";

import { useCallback, useEffect, useState } from "react";
import { AlertCircle, Brain, CheckCircle2, Loader2, PowerOff, RefreshCw, Sparkles } from "lucide-react";
import { AutoDirText } from "@/components/shared/auto-dir-text";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { ApiError, api } from "@/lib/api";

interface InsightVersionOut {
  id: string;
  version: number;
  is_active: boolean;
  insights: string[];
  icp_suggestions: string[];
  caveats: string[];
  stats: Record<string, unknown>;
  created_at: string;
}

interface RunBrief {
  id: string;
  status: string;
  trigger: string;
  created_at: string;
  finished_at: string | null;
  error: string | null;
  output_summary: Record<string, unknown> | null;
}

interface InsightsOut {
  active: InsightVersionOut | null;
  history: InsightVersionOut[];
  latest_run: RunBrief | null;
  outcomes: number;
  min_outcomes: number;
}

export function InsightsCard({ compact = false }: { compact?: boolean }) {
  const [data, setData] = useState<InsightsOut | null>(null);
  const [loading, setLoading] = useState(true);
  const [running, setRunning] = useState(false);
  const [disabling, setDisabling] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);

  const loadInsights = useCallback(async () => {
    try {
      const res = await api.get<InsightsOut>("/insights");
      setData(res);
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Could not load learned insights.");
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    let active = true;
    api
      .get<InsightsOut>("/insights")
      .then((res) => {
        if (active) setData(res);
      })
      .catch((err) => {
        if (active) setError(err instanceof ApiError ? err.message : "Could not load learned insights.");
      })
      .finally(() => {
        if (active) setLoading(false);
      });
    return () => {
      active = false;
    };
  }, []);

  async function handleRerun() {
    setRunning(true);
    setError(null);
    setNotice(null);
    try {
      const started = await api.post<{ run_id: string }>("/insights/run", {});
      setNotice("Feedback analysis started...");
      for (let i = 0; i < 30; i += 1) {
        await new Promise((r) => setTimeout(r, 2000));
        const run = await api.get<{ status: string; error?: string | null }>(`/runs/${started.run_id}`);
        if (run.status === "succeeded") {
          setNotice("Insights updated successfully.");
          await loadInsights();
          return;
        }
        if (run.status === "failed" || run.status === "cancelled") {
          setError(run.error ?? `Insights run ${run.status}.`);
          await loadInsights();
          return;
        }
      }
      await loadInsights();
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Could not run insights.");
    } finally {
      setRunning(false);
    }
  }

  async function handleDisable(id: string) {
    setDisabling(true);
    setError(null);
    setNotice(null);
    try {
      await api.post(`/insights/${id}/deactivate`, {});
      setNotice("Smart targeting paused. NEXUS will score leads using your saved target profile only.");
      await loadInsights();
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Could not disable insights.");
    } finally {
      setDisabling(false);
    }
  }

  const activeVersion = data?.active ?? null;
  const canRun = (data?.outcomes ?? 0) >= (data?.min_outcomes ?? 3);

  return (
    <Card className="border-border/80 bg-card">
      <CardHeader className="pb-3">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <div className="flex items-center gap-2">
            <div className="flex size-8 items-center justify-center rounded-xl bg-primary/15 text-primary dark:bg-lime-500/15 dark:text-lime-300">
              <Brain className="size-4" />
            </div>
            <div>
              <CardTitle className="flex items-center gap-2 text-base">
                Smart Targeting Tips
                {activeVersion && (
                  <Badge variant="default" className="text-[10px]">
                    Auto-improving
                  </Badge>
                )}
              </CardTitle>
              <CardDescription className="text-xs">
                Based on your Won &amp; Lost deals — helps NEXUS prioritize leads most likely to buy.
              </CardDescription>
            </div>
          </div>

          <div className="flex items-center gap-2">
            {activeVersion && (
              <Button
                type="button"
                variant="outline"
                size="sm"
                disabled={disabling}
                onClick={() => void handleDisable(activeVersion.id)}
              >
                <PowerOff className="mr-1.5 size-3.5 text-rose-500" />
                Pause Auto-Priority
              </Button>
            )}
            <Button
              type="button"
              size="sm"
              disabled={running || !canRun}
              onClick={() => void handleRerun()}
              className="bg-gradient-to-r from-[#10B981] to-[#84CC16] font-semibold text-[#0A140C]"
            >
              {running ? <Loader2 className="mr-1.5 size-3.5 animate-spin" /> : <RefreshCw className="mr-1.5 size-3.5" />}
              {running ? "Updating..." : "Refresh Tips"}
            </Button>
          </div>
        </div>
      </CardHeader>

      <CardContent className="space-y-3 text-xs">
        {error && (
          <div className="flex items-center gap-2 rounded-lg border border-red-500/30 bg-red-50 px-3 py-2 text-red-700 dark:bg-red-950/40 dark:text-red-200">
            <AlertCircle className="size-3.5 shrink-0" />
            <span>{error}</span>
          </div>
        )}
        {notice && (
          <div className="flex items-center gap-2 rounded-lg border border-emerald-500/30 bg-emerald-50 px-3 py-2 text-emerald-800 dark:bg-emerald-950/40 dark:text-emerald-200">
            <CheckCircle2 className="size-3.5 shrink-0" />
            <span>{notice}</span>
          </div>
        )}

        {loading ? (
          <div className="flex items-center gap-2 py-4 text-muted-foreground">
            <Loader2 className="size-4 animate-spin text-primary" />
            Loading insights...
          </div>
        ) : !activeVersion ? (
          <div className="rounded-xl border border-dashed border-border/80 bg-surface/40 px-4 py-5 text-center text-muted-foreground dark:border-[#223D27]">
            <Sparkles className="mx-auto mb-1.5 size-5 text-muted-foreground/60" />
            {canRun ? (
              <p>No active targeting tips yet. Click Refresh Tips to analyze your Won &amp; Lost deals.</p>
            ) : (
              <p>
                Mark at least {data?.min_outcomes ?? 3} deals as Won or Lost in Pipeline to unlock Smart Targeting Tips.
              </p>
            )}
          </div>
        ) : (
          <div className="space-y-3">
            <div className="space-y-1.5">
              <p className="text-[11px] font-semibold text-muted-foreground uppercase">What&apos;s Working Best</p>
              <ul className="space-y-1.5">
                {(compact ? activeVersion.insights.slice(0, 3) : activeVersion.insights).map((item, idx) => (
                  <li
                    key={idx}
                    className="rounded-lg border border-border/70 bg-surface/50 px-3 py-2 text-foreground dark:border-[#223D27] dark:bg-[#0A140C]/55"
                  >
                    <AutoDirText as="span">{item}</AutoDirText>
                  </li>
                ))}
              </ul>
            </div>

            {!compact && activeVersion.icp_suggestions.length > 0 && (
              <div className="space-y-1.5 border-t border-border/60 pt-2.5 dark:border-[#223D27]">
                <p className="text-[11px] font-semibold text-muted-foreground uppercase">
                  Suggested Target Updates
                </p>
                <ul className="list-disc space-y-1 pl-4 text-muted-foreground">
                  {activeVersion.icp_suggestions.map((s, idx) => (
                    <li key={idx}>
                      <AutoDirText as="span">{s}</AutoDirText>
                    </li>
                  ))}
                </ul>
              </div>
            )}
          </div>
        )}
      </CardContent>
    </Card>
  );
}

