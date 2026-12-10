"use client";

import { useState, type FormEvent } from "react";
import { AlertTriangle, CheckCircle2, Plus, Sparkles, Trash2 } from "lucide-react";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { ApiError, api } from "@/lib/api";
import type { SequenceStepIn, SettingsOut } from "@/lib/settings-types";

export function OutreachSettingsPanel({
  settings,
  onUpdated,
}: {
  settings: SettingsOut;
  onUpdated: (next: SettingsOut) => void;
}) {
  const [steps, setSteps] = useState<SequenceStepIn[]>(
    settings.sequence_steps.length > 0
      ? settings.sequence_steps
      : [{ day_offset: 0, purpose: "first_touch", template: "intro" }],
  );
  const [saving, setSaving] = useState(false);
  const [message, setMessage] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);

  function addFollowupStep() {
    if (steps.length >= 4) return;
    const lastOffset = steps[steps.length - 1]?.day_offset ?? 0;
    setSteps([
      ...steps,
      { day_offset: lastOffset + 3, purpose: "followup", template: "followup" },
    ]);
  }

  function updateStep(index: number, patch: Partial<SequenceStepIn>) {
    setSteps(steps.map((s, idx) => (idx === index ? { ...s, ...patch } : s)));
  }

  function removeStep(index: number) {
    if (index === 0 || steps.length <= 1) return;
    setSteps(steps.filter((_, idx) => idx !== index));
  }

  async function handleSaveSequence(e: FormEvent<HTMLFormElement>) {
    e.preventDefault();
    setMessage(null);
    setError(null);
    setSaving(true);
    try {
      const updated = await api.put<SettingsOut>("/settings", {
        demo_mode: false,
        demo_whitelist: [],
        sequence_steps: steps,
      });
      onUpdated(updated);
      setMessage("Outreach sequence settings saved.");
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Could not save outreach settings.");
    } finally {
      setSaving(false);
    }
  }

  return (
    <div className="space-y-6">
      {message && (
        <div className="flex items-center gap-2 rounded-lg border border-emerald-500/30 bg-emerald-50 px-4 py-3 text-xs font-medium text-emerald-800 dark:bg-emerald-950/40 dark:text-emerald-200">
          <CheckCircle2 className="size-4 shrink-0" />
          <span>{message}</span>
        </div>
      )}

      {error && (
        <div className="flex items-center gap-2 rounded-lg border border-red-500/30 bg-red-50 px-4 py-3 text-xs font-medium text-red-700 dark:bg-red-950/40 dark:text-red-200">
          <AlertTriangle className="size-4 shrink-0" />
          <span>{error}</span>
        </div>
      )}

      <form onSubmit={handleSaveSequence}>
        <Card className="border-border/80 bg-card">
          <CardHeader>
            <div className="flex flex-wrap items-center justify-between gap-2">
              <div>
                <CardTitle className="flex items-center gap-2 text-base">
                  <Sparkles className="size-4 text-primary dark:text-lime-400" />
                  Outreach Sequence
                </CardTitle>
                <CardDescription>
                  Define follow-up timing and message steps for your automated outreach.
                </CardDescription>
              </div>
            </div>
          </CardHeader>
          <CardContent className="space-y-4">
            <div className="space-y-2">
              <Label>Outreach Sequence Steps</Label>
              {steps.map((step, index) => (
                <div
                  key={`${index}-${step.purpose}`}
                  className="grid items-end gap-3 rounded-xl border border-border/70 bg-surface/40 p-3 sm:grid-cols-[110px_1fr_1fr_auto] dark:border-[#223D27] dark:bg-[#0A140C]/50"
                >
                  <div className="space-y-1">
                    <Label className="text-xs">Day offset</Label>
                    <Input
                      type="number"
                      min={0}
                      max={30}
                      disabled={index === 0}
                      value={step.day_offset}
                      onChange={(e) => updateStep(index, { day_offset: Number(e.target.value) })}
                    />
                  </div>
                  <div className="space-y-1">
                    <Label className="text-xs">Purpose</Label>
                    <Input value={step.purpose} disabled />
                  </div>
                  <div className="space-y-1">
                    <Label className="text-xs">Template tag</Label>
                    <Input
                      value={step.template}
                      onChange={(e) => updateStep(index, { template: e.target.value })}
                    />
                  </div>
                  {index > 0 && (
                    <Button
                      type="button"
                      variant="ghost"
                      size="icon"
                      onClick={() => removeStep(index)}
                      className="text-muted-foreground hover:text-destructive"
                    >
                      <Trash2 className="size-4" />
                    </Button>
                  )}
                </div>
              ))}

              <div className="flex flex-wrap items-center justify-between gap-2 pt-2">
                {steps.length < 4 ? (
                  <Button type="button" variant="outline" size="sm" onClick={addFollowupStep}>
                    <Plus className="mr-1.5 size-3.5" /> Add Follow-up Step
                  </Button>
                ) : (
                  <span />
                )}
                <Button type="submit" disabled={saving}>
                  {saving ? "Saving..." : "Save Outreach Settings"}
                </Button>
              </div>
            </div>
          </CardContent>
        </Card>
      </form>
    </div>
  );
}
