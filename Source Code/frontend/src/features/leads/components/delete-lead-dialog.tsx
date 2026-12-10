"use client";

import { useState } from "react";
import { Trash2, X } from "lucide-react";
import { AutoDirText } from "@/components/shared/auto-dir-text";
import { Button } from "@/components/ui/button";
import { ApiError, api } from "@/lib/api";

/** The outline rose classes the lead pages use for destructive header buttons (as "Mark Lost"). */
export const DELETE_LEAD_BUTTON_CLASS =
  "border-rose-500/40 text-rose-600 hover:bg-rose-500/10 dark:text-rose-300";

/**
 * Delete confirmation shared by the lead page and the Leads list side panel. DELETE /leads/{id} hides the
 * lead everywhere (leads, pipeline, dashboard) and pauses its agent; its history is kept.
 * Render it only while open.
 */
export function DeleteLeadDialog({
  lead,
  onClose,
  onDeleted,
}: {
  lead: { id: string; name: string };
  onClose: () => void;
  onDeleted: () => void | Promise<void>;
}) {
  const [deleting, setDeleting] = useState(false);
  const [error, setError] = useState<string | null>(null);

  function close() {
    if (!deleting) onClose();
  }

  async function handleDelete() {
    setError(null);
    setDeleting(true);
    try {
      await api.delete(`/leads/${lead.id}`, { suppressUnauthorizedRedirect: true });
      await onDeleted();
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Could not delete lead.");
      setDeleting(false);
    }
  }

  return (
    <div
      className="fixed inset-0 z-50 flex items-center justify-center bg-black/60 p-4 backdrop-blur-sm"
      onClick={close}
    >
      <div
        role="dialog"
        aria-modal="true"
        aria-labelledby="delete-lead-title"
        onClick={(e) => e.stopPropagation()}
        className="w-full max-w-md rounded-2xl border border-border bg-card p-5 shadow-2xl dark:border-[#223D27] dark:bg-[#112014]"
      >
        <div className="mb-4 flex items-center justify-between">
          <div className="flex items-center gap-2">
            <Trash2 className="size-5 text-rose-500" />
            <h3 id="delete-lead-title" className="text-sm font-semibold text-foreground">
              Delete Lead
            </h3>
          </div>
          <Button type="button" size="icon-sm" variant="ghost" aria-label="Close" disabled={deleting} onClick={close}>
            <X className="size-4" />
          </Button>
        </div>

        <div className="space-y-2 text-sm text-muted-foreground">
          <p>
            Delete <AutoDirText className="font-semibold text-foreground">{lead.name}</AutoDirText>?
          </p>
          <p className="text-xs">
            It disappears from your leads, pipeline and dashboard, and the AI agent stops contacting it. Its
            history is kept, so the agent will not find and add it again.
          </p>
        </div>

        {error && (
          <p className="mt-3 rounded-lg border border-red-500/30 bg-red-50 px-3 py-2 text-xs text-red-700 dark:bg-red-950/50 dark:text-red-200">
            {error}
          </p>
        )}

        <div className="mt-4 flex justify-end gap-2">
          <Button type="button" variant="outline" size="sm" disabled={deleting} onClick={close}>
            Cancel
          </Button>
          <Button
            type="button"
            size="sm"
            disabled={deleting}
            onClick={() => void handleDelete()}
            className="bg-rose-600 text-white hover:bg-rose-700"
          >
            {deleting ? "Deleting..." : "Delete Lead"}
          </Button>
        </div>
      </div>
    </div>
  );
}
