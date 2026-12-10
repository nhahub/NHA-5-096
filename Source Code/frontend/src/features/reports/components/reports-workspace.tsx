"use client";

import { useCallback, useEffect, useState } from "react";
import {
  AlertCircle,
  BarChart3,
  Filter,
  Loader2,
  RefreshCw,
  TrendingUp,
} from "lucide-react";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { Input } from "@/components/ui/input";
import { ApiError, api } from "@/lib/api";
import { cn } from "@/lib/utils";

interface Kpi {
  value: number | null;
  previous: number | null;
  delta: number | null;
  definition: string;
}

interface SummaryOut {
  from_date: string;
  to_date: string;
  previous_from: string;
  previous_to: string;
  cost_is_estimated: boolean;
  kpis: Record<string, Kpi>;
}

interface FunnelStage {
  stage: string;
  count: number;
  rate_from_previous: number | null;
}

interface FunnelOut {
  stages: FunnelStage[];
}

interface SegmentRow {
  segment: string;
  contacted: number;
  replied: number;
  positive: number;
  won: number;
  reply_rate: number | null;
  positive_reply_rate: number | null;
}

interface SegmentsOut {
  by: string;
  rows: SegmentRow[];
}

interface TimeseriesOut {
  metric: string;
  points: { day: string; value: number }[];
}

function isoDateDaysAgo(days: number): string {
  const d = new Date();
  d.setDate(d.getDate() - days);
  return d.toISOString().slice(0, 10);
}

function fmtPct(v: number | null | undefined): string {
  if (v === null || v === undefined) return "—";
  return `${Math.round(v * 100)}%`;
}

export function ReportsWorkspace() {
  const [fromDate, setFromDate] = useState(() => isoDateDaysAgo(29));
  const [toDate, setToDate] = useState(() => isoDateDaysAgo(0));
  const [segmentBy, setSegmentBy] = useState<"governorate" | "category" | "score_band">("governorate");
  const [metric, setMetric] = useState<"sourced" | "contacted" | "replies" | "won">("sourced");

  const [summary, setSummary] = useState<SummaryOut | null>(null);
  const [funnel, setFunnel] = useState<FunnelOut | null>(null);
  const [segments, setSegments] = useState<SegmentsOut | null>(null);
  const [series, setSeries] = useState<TimeseriesOut | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);

  const loadReports = useCallback(async () => {
    setError(null);
    try {
      const qs = `from=${encodeURIComponent(fromDate)}&to=${encodeURIComponent(toDate)}`;
      const [sumRes, funRes, segRes, tsRes] = await Promise.all([
        api.get<SummaryOut>(`/reports/summary?${qs}`),
        api.get<FunnelOut>(`/reports/funnel?${qs}`),
        api.get<SegmentsOut>(`/reports/segments?by=${segmentBy}&${qs}`),
        api.get<TimeseriesOut>(`/reports/timeseries?metric=${metric}&${qs}`),
      ]);
      setSummary(sumRes);
      setFunnel(funRes);
      setSegments(segRes);
      setSeries(tsRes);
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Could not load reports.");
    } finally {
      setLoading(false);
    }
  }, [fromDate, toDate, segmentBy, metric]);

  useEffect(() => {
    let active = true;
    const qs = `from=${encodeURIComponent(fromDate)}&to=${encodeURIComponent(toDate)}`;
    Promise.all([
      api.get<SummaryOut>(`/reports/summary?${qs}`),
      api.get<FunnelOut>(`/reports/funnel?${qs}`),
      api.get<SegmentsOut>(`/reports/segments?by=${segmentBy}&${qs}`),
      api.get<TimeseriesOut>(`/reports/timeseries?metric=${metric}&${qs}`),
    ])
      .then(([sumRes, funRes, segRes, tsRes]) => {
        if (!active) return;
        setError(null);
        setSummary(sumRes);
        setFunnel(funRes);
        setSegments(segRes);
        setSeries(tsRes);
      })
      .catch((err) => {
        if (active) setError(err instanceof ApiError ? err.message : "Could not load reports.");
      })
      .finally(() => {
        if (active) setLoading(false);
      });
    return () => {
      active = false;
    };
  }, [fromDate, toDate, segmentBy, metric]);

  const kpis = summary?.kpis ?? {};
  const maxFunnel = Math.max(1, ...(funnel?.stages.map((s) => s.count) ?? [1]));
  const maxSeries = Math.max(1, ...(series?.points.map((p) => p.value) ?? [1]));

  return (
    <div className="space-y-6">
      {/* Header & Date Range */}
      <div className="flex flex-wrap items-center justify-between gap-4">
        <div>
          <h1 className="text-2xl font-bold tracking-tight text-foreground">Reports &amp; Analytics</h1>
          <p className="mt-1 text-sm text-muted-foreground">
            Conversion funnel and segment performance across your sales pipeline.
          </p>
        </div>

        <div className="flex flex-wrap items-center gap-2">
          {[7, 30, 90].map((d) => (
            <Button
              key={d}
              type="button"
              size="sm"
              variant="outline"
              onClick={() => {
                setFromDate(isoDateDaysAgo(d - 1));
                setToDate(isoDateDaysAgo(0));
              }}
            >
              {d}d
            </Button>
          ))}
          <Input
            type="date"
            value={fromDate}
            onChange={(e) => setFromDate(e.target.value)}
            className="h-8 w-36 text-xs"
          />
          <span className="text-xs text-muted-foreground">→</span>
          <Input
            type="date"
            value={toDate}
            onChange={(e) => setToDate(e.target.value)}
            className="h-8 w-36 text-xs"
          />
          <Button
            type="button"
            variant="outline"
            size="sm"
            onClick={() => {
              setLoading(true);
              void loadReports();
            }}
          >
            <RefreshCw className={cn("mr-1.5 size-3.5", loading && "animate-spin")} />
            Refresh
          </Button>
        </div>
      </div>

      {error && (
        <div className="flex items-center gap-2 rounded-lg border border-red-500/30 bg-red-50 px-4 py-3 text-xs text-red-700 dark:bg-red-950/40 dark:text-red-200">
          <AlertCircle className="size-4 shrink-0" />
          <span>{error}</span>
        </div>
      )}

      {loading && !summary ? (
        <div className="flex min-h-[240px] items-center justify-center gap-2 text-sm text-muted-foreground">
          <Loader2 className="size-4 animate-spin text-primary" />
          Loading analytics...
        </div>
      ) : (
        <>
          {/* KPI Summary Grid */}
          <div className="grid gap-4 sm:grid-cols-2 lg:grid-cols-4">
            {[
              { key: "sourced", label: "Sourced Leads", fmt: (v: number | null) => String(v ?? 0) },
              { key: "qualified_rate", label: "Qualified Rate", fmt: fmtPct },
              { key: "contacted", label: "Contacted", fmt: (v: number | null) => String(v ?? 0) },
              { key: "reply_rate", label: "Reply Rate", fmt: fmtPct },
              { key: "positive", label: "Positive Replies", fmt: (v: number | null) => String(v ?? 0) },
              { key: "win_rate", label: "Win Rate", fmt: fmtPct },
              {
                key: "pipeline_value_egp",
                label: "Pipeline Value (EGP)",
                fmt: (v: number | null) => `${Math.round(v ?? 0).toLocaleString()} EGP`,
              },
            ].map((item) => {
              const kpi = kpis[item.key];
              return (
                <Card key={item.key} title={kpi?.definition} className="border-border/80 bg-card">
                  <CardHeader className="pb-1.5">
                    <CardDescription className="text-xs">{item.label}</CardDescription>
                    <CardTitle className="text-2xl font-bold">{item.fmt(kpi?.value ?? null)}</CardTitle>
                  </CardHeader>
                  <CardContent className="text-[11px] text-muted-foreground">
                    Previous: {item.fmt(kpi?.previous ?? null)}
                  </CardContent>
                </Card>
              );
            })}
          </div>

          {/* Funnel + Timeseries */}
          <div className="grid gap-6 lg:grid-cols-2">
            <Card className="border-border/80 bg-card">
              <CardHeader>
                <CardTitle className="flex items-center gap-2 text-base">
                  <Filter className="size-4 text-primary dark:text-lime-400" />
                  Conversion Funnel
                </CardTitle>
                <CardDescription>Stage progression for leads sourced in this range.</CardDescription>
              </CardHeader>
              <CardContent className="space-y-3">
                {(funnel?.stages ?? []).map((stage) => {
                  const pct = Math.round((stage.count / maxFunnel) * 100);
                  return (
                    <div key={stage.stage} className="space-y-1 text-xs">
                      <div className="flex items-center justify-between">
                        <span className="font-semibold capitalize text-foreground">
                          {stage.stage.replace(/_/g, " ")}
                        </span>
                        <span className="text-muted-foreground">
                          <strong className="text-foreground">{stage.count}</strong>
                          {stage.rate_from_previous !== null
                            ? ` (${Math.round(stage.rate_from_previous * 100)}% of prev)`
                            : ""}
                        </span>
                      </div>
                      <div className="h-2.5 w-full overflow-hidden rounded-full bg-surface-secondary">
                        <div
                          className="h-full rounded-full bg-gradient-to-r from-[#10B981] to-[#84CC16]"
                          style={{ width: `${pct}%` }}
                        />
                      </div>
                    </div>
                  );
                })}
              </CardContent>
            </Card>

            <Card className="border-border/80 bg-card">
              <CardHeader>
                <div className="flex flex-wrap items-center justify-between gap-2">
                  <div>
                    <CardTitle className="flex items-center gap-2 text-base">
                      <TrendingUp className="size-4 text-primary dark:text-lime-400" />
                      Daily Trend
                    </CardTitle>
                    <CardDescription>Daily counts across the selected window.</CardDescription>
                  </div>
                  <div className="flex gap-1">
                    {(["sourced", "contacted", "replies", "won"] as const).map((m) => (
                      <Button
                        key={m}
                        type="button"
                        size="sm"
                        variant={metric === m ? "default" : "outline"}
                        onClick={() => setMetric(m)}
                        className="h-7 px-2.5 text-[11px] capitalize"
                      >
                        {m}
                      </Button>
                    ))}
                  </div>
                </div>
              </CardHeader>
              <CardContent>
                <div className="flex h-48 items-end gap-1 pt-4">
                  {(series?.points ?? []).map((pt) => {
                    const h = Math.max(4, Math.round((pt.value / maxSeries) * 100));
                    return (
                      <div
                        key={pt.day}
                        title={`${pt.day}: ${pt.value}`}
                        className="group relative flex h-full flex-1 flex-col justify-end"
                      >
                        <div
                          className="w-full rounded-t bg-emerald-500/80 transition-colors group-hover:bg-lime-400"
                          style={{ height: `${h}%` }}
                        />
                      </div>
                    );
                  })}
                </div>
                {series && series.points.length > 0 && (
                  <div className="mt-2 flex justify-between text-[10px] text-muted-foreground">
                    <span>{series.points[0]?.day}</span>
                    <span>{series.points[series.points.length - 1]?.day}</span>
                  </div>
                )}
              </CardContent>
            </Card>
          </div>

          {/* Segment Performance */}
          <div>
            <Card className="border-border/80 bg-card">
              <CardHeader>
                <div className="flex flex-wrap items-center justify-between gap-2">
                  <div>
                    <CardTitle className="flex items-center gap-2 text-base">
                      <BarChart3 className="size-4 text-primary dark:text-lime-400" />
                      Segment Performance
                    </CardTitle>
                    <CardDescription>Breakdown of contacted leads by segment.</CardDescription>
                  </div>
                  <div className="flex gap-1">
                    {(
                      [
                        { id: "governorate", label: "Governorate" },
                        { id: "category", label: "Category" },
                        { id: "score_band", label: "Score Band" },
                      ] as const
                    ).map((opt) => (
                      <Button
                        key={opt.id}
                        type="button"
                        size="sm"
                        variant={segmentBy === opt.id ? "default" : "outline"}
                        onClick={() => setSegmentBy(opt.id)}
                        className="h-7 px-2.5 text-[11px]"
                      >
                        {opt.label}
                      </Button>
                    ))}
                  </div>
                </div>
              </CardHeader>
              <CardContent>
                {!segments || segments.rows.length === 0 ? (
                  <p className="py-6 text-center text-xs text-muted-foreground">
                    No contacted leads in this range yet.
                  </p>
                ) : (
                  <div className="overflow-x-auto">
                    <table className="w-full text-left text-xs">
                      <thead>
                        <tr className="border-b border-border text-muted-foreground">
                          <th className="py-2 font-semibold">Segment</th>
                          <th className="py-2 font-semibold">Contacted</th>
                          <th className="py-2 font-semibold">Replied</th>
                          <th className="py-2 font-semibold">Positive</th>
                          <th className="py-2 font-semibold">Won</th>
                        </tr>
                      </thead>
                      <tbody>
                        {segments.rows.map((r) => (
                          <tr key={r.segment} className="border-b border-border/50">
                            <td className="py-2 font-medium">{r.segment}</td>
                            <td className="py-2">{r.contacted}</td>
                            <td className="py-2">
                              {r.replied} ({fmtPct(r.reply_rate)})
                            </td>
                            <td className="py-2">{r.positive}</td>
                            <td className="py-2 font-semibold text-emerald-600 dark:text-lime-400">{r.won}</td>
                          </tr>
                        ))}
                      </tbody>
                    </table>
                  </div>
                )}
              </CardContent>
            </Card>
          </div>
        </>
      )}
    </div>
  );
}

