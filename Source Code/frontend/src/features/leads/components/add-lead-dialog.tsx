"use client";

import { useState, type FormEvent } from "react";
import { Plus, X } from "lucide-react";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { ApiError, api } from "@/lib/api";
import type { LeadSummaryOut } from "@/lib/leads-types";

type NewLeadForm = {
  name: string;
  category: string;
  phone: string;
  city: string;
  governorate: string;
  website: string;
  address: string;
};

const EMPTY_NEW_LEAD: NewLeadForm = {
  name: "",
  category: "",
  phone: "",
  city: "",
  governorate: "",
  website: "",
  address: "",
};

const NEW_LEAD_FIELDS: {
  key: keyof NewLeadForm;
  label: string;
  placeholder?: string;
  type?: "tel" | "url";
}[] = [
  { key: "name", label: "Business Name" },
  { key: "category", label: "Category (optional)", placeholder: "e.g. Kids clothing store" },
  { key: "phone", label: "Mobile Number", placeholder: "e.g. 010 1234 5678", type: "tel" },
  { key: "city", label: "City (optional)" },
  { key: "governorate", label: "Governorate (optional)", placeholder: "e.g. Cairo" },
  { key: "website", label: "Website (optional)", placeholder: "https://", type: "url" },
  { key: "address", label: "Address (optional)" },
];

const REQUIRED_NEW_LEAD_FIELDS: (keyof NewLeadForm)[] = ["name", "phone"];

/**
 * "Add Lead" modal shared by the Leads page and the Pipeline board. A new lead is created with
 * status `new` (POST /leads), so it lands in the pipeline's "New & Qualified" column.
 * Render it only while open: each opening starts from an empty form.
 */
export function AddLeadDialog({
  onClose,
  onCreated,
}: {
  onClose: () => void;
  onCreated: (lead: LeadSummaryOut) => void | Promise<void>;
}) {
  const [newLead, setNewLead] = useState<NewLeadForm>(EMPTY_NEW_LEAD);
  const [adding, setAdding] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const complete = REQUIRED_NEW_LEAD_FIELDS.every((key) => newLead[key].trim() !== "");

  function close() {
    if (!adding) onClose();
  }

  async function handleSubmit(e: FormEvent<HTMLFormElement>) {
    e.preventDefault();
    if (!complete) return;
    setError(null);
    setAdding(true);
    try {
      const payload = Object.fromEntries(
        Object.entries(newLead)
          .map(([key, value]) => [key, value.trim()])
          .filter(([, value]) => value !== ""),
      );
      const created = await api.post<LeadSummaryOut>("/leads", payload, {
        suppressUnauthorizedRedirect: true,
      });
      await onCreated(created);
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Could not add lead.");
      setAdding(false);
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
        aria-labelledby="add-lead-title"
        onClick={(e) => e.stopPropagation()}
        className="max-h-[85vh] w-full max-w-md overflow-y-auto rounded-2xl border border-border bg-card p-5 shadow-2xl dark:border-[#223D27] dark:bg-[#112014]"
      >
        <div className="mb-4 flex items-center justify-between">
          <div className="flex items-center gap-2">
            <Plus className="size-5 text-primary dark:text-lime-400" />
            <h3 id="add-lead-title" className="text-sm font-semibold text-foreground">
              Add Lead
            </h3>
          </div>
          <Button type="button" size="icon-sm" variant="ghost" aria-label="Close" disabled={adding} onClick={close}>
            <X className="size-4" />
          </Button>
        </div>

        <form onSubmit={(e) => void handleSubmit(e)} className="space-y-3">
          {NEW_LEAD_FIELDS.map((field) => (
            <div key={field.key} className="grid gap-1.5">
              <Label htmlFor={`new-lead-${field.key}`} className="text-xs">
                {field.label}
              </Label>
              <Input
                id={`new-lead-${field.key}`}
                type={field.type ?? "text"}
                dir={field.type ? undefined : "auto"}
                required={REQUIRED_NEW_LEAD_FIELDS.includes(field.key)}
                autoFocus={field.key === "name"}
                placeholder={field.placeholder}
                value={newLead[field.key]}
                onChange={(e) => setNewLead((prev) => ({ ...prev, [field.key]: e.target.value }))}
              />
            </div>
          ))}

          {error && (
            <p className="rounded-lg border border-red-500/30 bg-red-50 px-3 py-2 text-xs text-red-700 dark:bg-red-950/50 dark:text-red-200">
              {error}
            </p>
          )}

          <div className="flex justify-end gap-2 pt-1">
            <Button type="button" variant="outline" size="sm" disabled={adding} onClick={close}>
              Cancel
            </Button>
            <Button type="submit" size="sm" disabled={adding || !complete}>
              {adding ? "Adding..." : "Add Lead"}
            </Button>
          </div>
        </form>
      </div>
    </div>
  );
}
