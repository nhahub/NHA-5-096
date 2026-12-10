"use client";

import Link from "next/link";
import { useRouter } from "next/navigation";
import { useCallback, useEffect, useRef, useState, type FormEvent, type KeyboardEvent } from "react";
import {
  AlertCircle,
  ArrowLeft,
  Check,
  CheckCheck,
  ExternalLink,
  Globe,
  History,
  Loader2,
  MapPin,
  MessageCircle,
  PauseCircle,
  Pencil,
  Phone,
  PlayCircle,
  Plus,
  Send,
  Sparkles,
  Star,
  StickyNote,
  Trash2,
  Trophy,
  X,
  XCircle,
} from "lucide-react";
import { AutoDirText } from "@/components/shared/auto-dir-text";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { CUSTOMER_ROUTES } from "@/config/routes";
import { ApiError, api } from "@/lib/api";
import type {
  LeadContactOut,
  LeadDetailOut,
  LeadMessageOut,
  LeadNoteOut,
  LeadOutcomeOut,
} from "@/lib/leads-types";
import { ContactTypeValues, LeadStatusValues, type ContactType, type LeadStatus } from "@/lib/types";
import { cn } from "@/lib/utils";
import { DELETE_LEAD_BUTTON_CLASS, DeleteLeadDialog } from "./delete-lead-dialog";

/** Statuses of a message the background worker has not sent yet. */
const PENDING_SEND = ["queued", "approved"];
const SEND_POLL_MS = 2000;
const SEND_POLL_TRIES = 24; // about a minute
const CHAT_REFRESH_MS = 2000;

/** Why a message was not sent, in words the owner can act on. */
const SEND_ERRORS: Record<string, string> = {
  channel_not_connected: "WhatsApp is not connected. Connect it via QR code in Settings → Channels.",
  not_on_whatsapp: "This number is not on WhatsApp.",
  no_mobile: "This lead has no mobile number.",
  opted_out: "This lead opted out.",
  agent_paused: "The AI agent is paused for this lead.",
  daily_cap_reached: "Today's sending limit is reached. It will be sent tomorrow.",
  outside_quiet_hours: "Outside your sending hours. It goes out at the next allowed time.",
};

function sendErrorText(code: string | null): string {
  if (!code) return "WhatsApp did not accept the message.";
  return SEND_ERRORS[code] ?? `WhatsApp did not accept the message (${code.replace(/_/g, " ")}).`;
}

function getInitials(name: string): string {
  const parts = name.trim().split(/\s+/).filter(Boolean);
  if (parts.length === 0) return "?";
  if (parts.length === 1) return parts[0].slice(0, 2).toUpperCase();
  return (parts[0][0] + parts[1][0]).toUpperCase();
}

function formatChatTime(iso: string): string {
  return new Date(iso).toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" });
}

type DetailTab = "notes" | "insights" | "history";

export function LeadDetailWorkspace({ leadId }: { leadId: string }) {
  const router = useRouter();
  const [lead, setLead] = useState<LeadDetailOut | null>(null);
  const [canSendDirect, setCanSendDirect] = useState(false);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [message, setMessage] = useState<string | null>(null);

  const [updatingStatus, setUpdatingStatus] = useState(false);
  const [togglingPause, setTogglingPause] = useState(false);
  const [activeTab, setActiveTab] = useState<DetailTab>("notes");

  // Add contact
  const [contactType, setContactType] = useState<ContactType>("mobile");
  const [contactValue, setContactValue] = useState("");
  const [addingContact, setAddingContact] = useState(false);

  // Edit / Delete contact
  const [editingContactId, setEditingContactId] = useState<string | null>(null);
  const [editContactType, setEditContactType] = useState<ContactType>("mobile");
  const [editContactValue, setEditContactValue] = useState("");
  const [savingContactId, setSavingContactId] = useState<string | null>(null);
  const [deletingContactId, setDeletingContactId] = useState<string | null>(null);

  // Add note
  const [noteBody, setNoteBody] = useState("");
  const [addingNote, setAddingNote] = useState(false);

  // WhatsApp message composer
  const [msgBody, setMsgBody] = useState("");
  const [sendingMsg, setSendingMsg] = useState(false);
  const [watchSendId, setWatchSendId] = useState<string | null>(null);
  const chatEndRef = useRef<HTMLDivElement | null>(null);

  // Outcome modal
  const [outcomeModal, setOutcomeModal] = useState<"won" | "lost" | null>(null);
  const [dealValue, setDealValue] = useState("");
  const [dealReason, setDealReason] = useState("");
  const [savingOutcome, setSavingOutcome] = useState(false);

  // Delete lead dialog
  const [deleteOpen, setDeleteOpen] = useState(false);

  const loadLead = useCallback(async () => {
    try {
      const res = await api.get<LeadDetailOut>(`/leads/${leadId}`, {
        suppressUnauthorizedRedirect: true,
      });
      setLead(res);
      const open = Boolean(res.window_expires_at && new Date(res.window_expires_at).getTime() > Date.now());
      setCanSendDirect(res.can_send_direct ?? open);
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Could not load lead details.");
    } finally {
      setLoading(false);
    }
  }, [leadId]);

  useEffect(() => {
    void Promise.resolve().then(() => loadLead());
  }, [loadLead]);

  // Periodically refresh conversation so real inbound WhatsApp replies appear live
  useEffect(() => {
    const timer = window.setInterval(() => {
      void api
        .get<LeadDetailOut>(`/leads/${leadId}`, { suppressUnauthorizedRedirect: true })
        .then((res) => {
          setLead(res);
          const open = Boolean(res.window_expires_at && new Date(res.window_expires_at).getTime() > Date.now());
          setCanSendDirect(res.can_send_direct ?? open);
        })
        .catch(() => undefined);
    }, CHAT_REFRESH_MS);
    return () => window.clearInterval(timer);
  }, [leadId]);

  // Auto-scroll to bottom when messages change
  const msgCount = lead?.messages?.length ?? 0;
  useEffect(() => {
    chatEndRef.current?.scrollIntoView({ behavior: "smooth" });
  }, [msgCount]);

  // Follow newly sent message until WhatsApp confirms delivery or reports an error
  useEffect(() => {
    if (!watchSendId) return;
    let cancelled = false;
    let tries = 0;
    const timer = window.setInterval(() => {
      tries += 1;
      void api
        .get<LeadDetailOut>(`/leads/${leadId}`, { suppressUnauthorizedRedirect: true })
        .then((res) => {
          if (cancelled) return;
          setLead(res);
          const sent = res.messages?.find((m) => m.id === watchSendId);
          if (sent && !PENDING_SEND.includes(sent.status)) {
            window.clearInterval(timer);
            setWatchSendId(null);
            if (sent.status === "sent" || sent.status === "delivered" || sent.status === "read") {
              setError(null);
            } else {
              setError(`Not sent: ${sendErrorText(sent.error)}`);
            }
          } else if (sent?.error === "outside_quiet_hours") {
            window.clearInterval(timer);
            setWatchSendId(null);
            setMessage(sendErrorText(sent.error));
          } else if (tries >= SEND_POLL_TRIES) {
            window.clearInterval(timer);
            setWatchSendId(null);
          }
        })
        .catch(() => undefined);
    }, SEND_POLL_MS);
    return () => {
      cancelled = true;
      window.clearInterval(timer);
    };
  }, [watchSendId, leadId]);

  async function handleStatusChange(nextStatus: LeadStatus) {
    if (!lead || nextStatus === lead.status) return;
    setError(null);
    setMessage(null);
    setUpdatingStatus(true);
    try {
      const updated = await api.patch<LeadDetailOut>(
        `/leads/${lead.id}`,
        { status: nextStatus },
        { suppressUnauthorizedRedirect: true },
      );
      setLead(updated);
      setMessage(`Status updated to "${nextStatus.replace(/_/g, " ")}".`);
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Could not update status.");
    } finally {
      setUpdatingStatus(false);
    }
  }

  async function handleTogglePause() {
    if (!lead) return;
    setError(null);
    setMessage(null);
    setTogglingPause(true);
    try {
      const updated = await api.patch<LeadDetailOut>(
        `/leads/${lead.id}`,
        { agent_paused: !lead.agent_paused },
        { suppressUnauthorizedRedirect: true },
      );
      setLead(updated);
      setMessage(updated.agent_paused ? "AI agent paused for this lead." : "AI agent resumed for this lead.");
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Could not toggle AI agent.");
    } finally {
      setTogglingPause(false);
    }
  }

  async function handleAddContact(e: FormEvent<HTMLFormElement>) {
    e.preventDefault();
    if (!lead || !contactValue.trim()) return;
    setError(null);
    setAddingContact(true);
    try {
      const created = await api.post<LeadContactOut>(
        `/leads/${lead.id}/contacts`,
        { type: contactType, value: contactValue.trim() },
        { suppressUnauthorizedRedirect: true },
      );
      setLead((prev) => (prev ? { ...prev, contacts: [...prev.contacts, created] } : prev));
      setContactValue("");
      setMessage("Contact added.");
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Could not add contact.");
    } finally {
      setAddingContact(false);
    }
  }

  function startEditContact(c: LeadContactOut) {
    setEditingContactId(c.id);
    setEditContactType(c.type as ContactType);
    setEditContactValue(c.value);
    setError(null);
  }

  async function handleSaveContact(contactId: string) {
    if (!lead || !editContactValue.trim()) return;
    setError(null);
    setSavingContactId(contactId);
    try {
      const updated = await api.patch<LeadContactOut>(
        `/leads/${lead.id}/contacts/${contactId}`,
        { type: editContactType, value: editContactValue.trim() },
        { suppressUnauthorizedRedirect: true },
      );
      setLead((prev) =>
        prev ? { ...prev, contacts: prev.contacts.map((c) => (c.id === contactId ? updated : c)) } : prev,
      );
      setEditingContactId(null);
      setMessage("Contact updated.");
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Could not update contact.");
    } finally {
      setSavingContactId(null);
    }
  }

  async function handleSetPrimaryContact(c: LeadContactOut) {
    if (!lead || c.is_primary) return;
    setError(null);
    setSavingContactId(c.id);
    try {
      const updated = await api.patch<LeadContactOut>(
        `/leads/${lead.id}/contacts/${c.id}`,
        { is_primary: true },
        { suppressUnauthorizedRedirect: true },
      );
      setLead((prev) =>
        prev
          ? {
              ...prev,
              contacts: prev.contacts.map((item) =>
                item.id === c.id
                  ? updated
                  : item.type === c.type
                    ? { ...item, is_primary: false }
                    : item,
              ),
            }
          : prev,
      );
      setMessage("Primary contact updated.");
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Could not set primary contact.");
    } finally {
      setSavingContactId(null);
    }
  }

  async function handleDeleteContact(contactId: string) {
    if (!lead) return;
    setError(null);
    setDeletingContactId(contactId);
    try {
      await api.delete(`/leads/${lead.id}/contacts/${contactId}`, {
        suppressUnauthorizedRedirect: true,
      });
      await loadLead();
      setMessage("Contact deleted.");
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Could not delete contact.");
    } finally {
      setDeletingContactId(null);
    }
  }

  async function handleAddNote(e: FormEvent<HTMLFormElement>) {
    e.preventDefault();
    if (!lead || !noteBody.trim()) return;
    setError(null);
    setAddingNote(true);
    try {
      const created = await api.post<LeadNoteOut>(
        `/leads/${lead.id}/notes`,
        { body: noteBody.trim() },
        { suppressUnauthorizedRedirect: true },
      );
      setLead((prev) => (prev ? { ...prev, notes: [created, ...prev.notes] } : prev));
      setNoteBody("");
      setMessage("Note saved.");
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Could not add note.");
    } finally {
      setAddingNote(false);
    }
  }

  async function sendWhatsAppMessage() {
    if (!lead || !msgBody.trim() || sendingMsg) return;
    setError(null);
    setMessage(null);
    setSendingMsg(true);
    try {
      const created = await api.post<LeadMessageOut>(
        `/leads/${lead.id}/messages`,
        { body: msgBody.trim() },
        { suppressUnauthorizedRedirect: true },
      );
      setLead((prev) =>
        prev ? { ...prev, messages: [...(prev.messages ?? []), created] } : prev,
      );
      setMsgBody("");
      if (PENDING_SEND.includes(created.status)) {
        setWatchSendId(created.id);
      }
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Could not send message.");
    } finally {
      setSendingMsg(false);
    }
  }

  function handleSendMessage(e: FormEvent<HTMLFormElement>) {
    e.preventDefault();
    void sendWhatsAppMessage();
  }

  function handleComposerKeyDown(e: KeyboardEvent<HTMLTextAreaElement>) {
    if (e.key === "Enter" && !e.shiftKey) {
      e.preventDefault();
      void sendWhatsAppMessage();
    }
  }

  async function handleSaveOutcome() {
    if (!lead || !outcomeModal) return;
    setError(null);
    setSavingOutcome(true);
    try {
      const saved = await api.post<LeadOutcomeOut>(
        `/leads/${lead.id}/outcome`,
        {
          outcome: outcomeModal,
          value_egp: outcomeModal === "won" && dealValue.trim() ? Number(dealValue) : null,
          reason: dealReason.trim() || null,
        },
        { suppressUnauthorizedRedirect: true },
      );
      setLead((prev) =>
        prev
          ? {
              ...prev,
              status: outcomeModal,
              agent_paused: true,
              outcome: saved,
            }
          : prev,
      );
      setOutcomeModal(null);
      setDealValue("");
      setDealReason("");
      setMessage(`Deal marked as ${saved.outcome.toUpperCase()}.`);
      await loadLead();
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Could not record deal outcome.");
    } finally {
      setSavingOutcome(false);
    }
  }

  if (loading) {
    return (
      <div className="flex min-h-[320px] items-center justify-center gap-2 text-sm text-muted-foreground">
        <Loader2 className="size-4 animate-spin text-primary" />
        Loading lead details...
      </div>
    );
  }

  if (!lead) {
    return (
      <div className="space-y-3">
        <Link href="/leads" className="inline-flex items-center gap-1.5 text-xs text-primary hover:underline">
          <ArrowLeft className="size-3.5" />
          Back to Leads
        </Link>
        <p className="rounded-lg border border-red-500/30 bg-red-50 px-4 py-3 text-sm text-red-700 dark:bg-red-950/50 dark:text-red-200">
          {error ?? "Lead not found."}
        </p>
      </div>
    );
  }

  const primaryMobile =
    lead.contacts.find((c) => c.type === "mobile" && c.is_primary)?.value ??
    lead.contacts.find((c) => c.type === "mobile")?.value ??
    null;

  return (
    <div className="space-y-4">
      {/* Compact Top Bar */}
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div className="flex items-center gap-2">
          <Link
            href="/leads"
            className="inline-flex items-center gap-1.5 rounded-lg border border-border/80 bg-card px-3 py-1.5 text-xs font-medium text-muted-foreground hover:text-foreground dark:border-[#223D27]"
          >
            <ArrowLeft className="size-3.5" />
            All Leads
          </Link>
          <Link
            href="/pipeline"
            className="inline-flex items-center gap-1 rounded-lg px-2.5 py-1.5 text-xs font-medium text-muted-foreground hover:text-foreground"
          >
            Pipeline
          </Link>
        </div>

        <div className="flex flex-wrap items-center gap-2">
          <select
            aria-label="Lead status"
            disabled={updatingStatus}
            value={lead.status}
            onChange={(e) => void handleStatusChange(e.target.value as LeadStatus)}
            className="h-8 rounded-lg border border-input bg-card px-2.5 text-xs capitalize dark:border-[#223D27] dark:bg-[#112014]"
          >
            {LeadStatusValues.map((s) => (
              <option key={s} value={s}>
                {s.replace(/_/g, " ")}
              </option>
            ))}
          </select>

          <Button
            type="button"
            size="sm"
            variant="outline"
            disabled={togglingPause}
            onClick={() => void handleTogglePause()}
          >
            {lead.agent_paused ? (
              <>
                <PlayCircle className="mr-1.5 size-3.5 text-emerald-500" />
                Resume AI
              </>
            ) : (
              <>
                <PauseCircle className="mr-1.5 size-3.5 text-amber-500" />
                Pause AI
              </>
            )}
          </Button>

          <Button
            type="button"
            size="sm"
            onClick={() => {
              setOutcomeModal("won");
              setDealValue(lead.outcome?.value_egp ? String(lead.outcome.value_egp) : "");
              setDealReason(lead.outcome?.reason ?? "");
            }}
            className="bg-gradient-to-r from-[#10B981] to-[#84CC16] font-semibold text-[#0A140C]"
          >
            <Trophy className="mr-1.5 size-3.5" />
            Won
          </Button>

          <Button
            type="button"
            size="sm"
            variant="outline"
            onClick={() => {
              setOutcomeModal("lost");
              setDealValue("");
              setDealReason(lead.outcome?.reason ?? "");
            }}
            className="border-rose-500/40 text-rose-600 hover:bg-rose-500/10 dark:text-rose-300"
          >
            <XCircle className="mr-1.5 size-3.5" />
            Lost
          </Button>

          <Button
            type="button"
            size="icon-sm"
            variant="outline"
            title="Delete Lead"
            aria-label="Delete Lead"
            onClick={() => setDeleteOpen(true)}
            className={DELETE_LEAD_BUTTON_CLASS}
          >
            <Trash2 className="size-3.5" />
          </Button>
        </div>
      </div>

      {message && (
        <p className="rounded-lg border border-lime-500/30 bg-lime-50 px-3 py-2 text-xs text-lime-800 dark:bg-lime-950/60 dark:text-lime-200">
          {message}
        </p>
      )}
      {error && (
        <p className="rounded-lg border border-red-500/30 bg-red-50 px-3 py-2 text-xs text-red-700 dark:bg-red-950/50 dark:text-red-200">
          {error}
        </p>
      )}

      {/* Clean Lead Summary Card */}
      <Card className="border-border/80 bg-card">
        <CardContent className="flex flex-wrap items-center justify-between gap-4 p-4 sm:p-5">
          <div className="space-y-1.5">
            <div className="flex flex-wrap items-center gap-2">
              <AutoDirText as="h1" className="text-xl font-bold text-foreground">
                {lead.name}
              </AutoDirText>
              <Badge variant="secondary" className="capitalize">
                {lead.status.replace(/_/g, " ")}
              </Badge>
              {lead.score !== null && (
                <Badge variant="outline" className="gap-1">
                  <Star className="size-3 fill-amber-400 text-amber-400" />
                  {lead.score}/10
                </Badge>
              )}
              {lead.agent_paused && (
                <Badge variant="outline" className="border-amber-500/40 text-amber-600 dark:text-amber-300">
                  AI Paused
                </Badge>
              )}
            </div>
            <div className="flex flex-wrap items-center gap-4 text-xs text-muted-foreground">
              {lead.category && <span>{lead.category}</span>}
              {(lead.city || lead.governorate) && (
                <span className="inline-flex items-center gap-1">
                  <MapPin className="size-3.5" />
                  {[lead.address, lead.city, lead.governorate].filter(Boolean).join(", ")}
                </span>
              )}
              {lead.website && (
                <a
                  href={lead.website}
                  target="_blank"
                  rel="noreferrer"
                  className="inline-flex items-center gap-1 text-primary hover:underline dark:text-lime-300"
                >
                  <Globe className="size-3.5" />
                  Website
                  <ExternalLink className="size-3" />
                </a>
              )}
              {lead.google_maps_url && (
                <a
                  href={lead.google_maps_url}
                  target="_blank"
                  rel="noreferrer"
                  className="inline-flex items-center gap-1 text-primary hover:underline dark:text-lime-300"
                >
                  Google Maps
                  <ExternalLink className="size-3" />
                </a>
              )}
            </div>
          </div>

          {lead.outcome && (
            <div
              className={cn(
                "rounded-xl border px-3.5 py-2 text-xs",
                lead.outcome.outcome === "won"
                  ? "border-emerald-500/40 bg-emerald-500/10 text-emerald-700 dark:text-lime-200"
                  : "border-rose-500/40 bg-rose-500/10 text-rose-700 dark:text-rose-200",
              )}
            >
              <p className="font-semibold uppercase">Deal {lead.outcome.outcome}</p>
              {lead.outcome.value_egp !== null && (
                <p>Value: {lead.outcome.value_egp.toLocaleString()} EGP</p>
              )}
              {lead.outcome.reason && <p className="text-[11px] opacity-85">{lead.outcome.reason}</p>}
            </div>
          )}
        </CardContent>
      </Card>

      {/* Main 2-Column Workspace */}
      <div className="grid gap-5 lg:grid-cols-12">
        {/* Left Column: Contacts + Tabbed Details (Notes / AI Insights / History) */}
        <div className="space-y-5 lg:col-span-5">
          {/* Contacts */}
          <Card className="border-border/80 bg-card">
            <CardHeader className="pb-3">
              <CardTitle className="flex items-center justify-between text-base">
                <span className="flex items-center gap-2">
                  <Phone className="size-4 text-primary dark:text-lime-400" />
                  Contacts ({lead.contacts.length})
                </span>
              </CardTitle>
            </CardHeader>
            <CardContent className="space-y-3">
              {!lead.contacts.some((c) => c.type === "mobile" && c.on_whatsapp !== false) && (
                <div className="rounded-lg border border-amber-500/40 bg-amber-500/5 px-3 py-2 text-xs text-muted-foreground dark:border-amber-400/30">
                  {lead.contacts.some((c) => c.type === "mobile")
                    ? "WhatsApp could not reach this lead's mobile number."
                    : "Add a mobile number below to chat with this lead on WhatsApp."}
                </div>
              )}

              {lead.contacts.length === 0 ? (
                <p className="text-xs text-muted-foreground">No contacts yet.</p>
              ) : (
                <div className="space-y-2">
                  {lead.contacts.map((c) => {
                    const isEditing = editingContactId === c.id;
                    const isBusy = savingContactId === c.id || deletingContactId === c.id;

                    if (isEditing) {
                      return (
                        <div
                          key={c.id}
                          className="space-y-2 rounded-lg border border-primary/40 bg-surface/60 p-2.5 dark:border-lime-400/40 dark:bg-[#0A140C]"
                        >
                          <div className="flex flex-wrap items-center gap-2">
                            <select
                              aria-label="Edit contact type"
                              value={editContactType}
                              onChange={(e) => setEditContactType(e.target.value as ContactType)}
                              className="h-8 rounded-md border border-input bg-background px-2 text-xs capitalize dark:border-[#223D27] dark:bg-[#112014]"
                            >
                              {ContactTypeValues.map((ct) => (
                                <option key={ct} value={ct}>
                                  {ct.replace(/_/g, " ")}
                                </option>
                              ))}
                            </select>
                            <Input
                              value={editContactValue}
                              onChange={(e) => setEditContactValue(e.target.value)}
                              className="h-8 min-w-[140px] flex-1 font-mono text-xs"
                            />
                          </div>
                          <div className="flex justify-end gap-1.5">
                            <Button
                              type="button"
                              size="xs"
                              variant="outline"
                              disabled={isBusy}
                              onClick={() => setEditingContactId(null)}
                            >
                              Cancel
                            </Button>
                            <Button
                              type="button"
                              size="xs"
                              disabled={isBusy || !editContactValue.trim()}
                              onClick={() => void handleSaveContact(c.id)}
                            >
                              {savingContactId === c.id ? (
                                <Loader2 className="mr-1 size-3 animate-spin" />
                              ) : (
                                <Check className="mr-1 size-3" />
                              )}
                              Save
                            </Button>
                          </div>
                        </div>
                      );
                    }

                    return (
                      <div
                        key={c.id}
                        className="group flex items-center justify-between gap-2 rounded-lg border border-border/70 bg-surface/40 px-3 py-2 text-xs dark:border-[#223D27] dark:bg-[#0A140C]/55"
                      >
                        <div className="min-w-0 space-y-1">
                          <div className="flex items-center gap-2">
                            <Badge variant="outline" className="text-[10px] capitalize">
                              {c.type.replace(/_/g, " ")}
                            </Badge>
                            <span className="truncate font-mono text-foreground">{c.value}</span>
                          </div>
                          <div className="flex flex-wrap items-center gap-1.5">
                            {c.is_primary && <Badge className="h-4 px-1.5 text-[10px]">Primary</Badge>}
                            {c.on_whatsapp === true && (
                              <Badge variant="outline" className="h-4 px-1.5 text-[10px] text-emerald-700 dark:text-emerald-400">
                                On WhatsApp
                              </Badge>
                            )}
                            {c.on_whatsapp === false && (
                              <Badge variant="outline" className="h-4 border-amber-500/60 px-1.5 text-[10px] text-amber-700 dark:text-amber-400">
                                Not on WhatsApp
                              </Badge>
                            )}
                          </div>
                        </div>

                        <div className="flex shrink-0 items-center gap-1">
                          {!c.is_primary && (
                            <Button
                              type="button"
                              size="xs"
                              variant="ghost"
                              disabled={isBusy}
                              onClick={() => void handleSetPrimaryContact(c)}
                              className="h-7 px-2 text-[11px] text-muted-foreground hover:text-foreground"
                            >
                              Set Primary
                            </Button>
                          )}
                          <Button
                            type="button"
                            size="icon-xs"
                            variant="ghost"
                            title="Edit contact"
                            aria-label="Edit contact"
                            disabled={isBusy}
                            onClick={() => startEditContact(c)}
                          >
                            <Pencil className="size-3.5 text-muted-foreground" />
                          </Button>
                          <Button
                            type="button"
                            size="icon-xs"
                            variant="ghost"
                            title="Delete contact"
                            aria-label="Delete contact"
                            disabled={isBusy}
                            onClick={() => void handleDeleteContact(c.id)}
                            className="text-rose-600 hover:bg-rose-500/10 hover:text-rose-700 dark:text-rose-400"
                          >
                            {deletingContactId === c.id ? (
                              <Loader2 className="size-3.5 animate-spin" />
                            ) : (
                              <Trash2 className="size-3.5" />
                            )}
                          </Button>
                        </div>
                      </div>
                    );
                  })}
                </div>
              )}

              <form
                onSubmit={handleAddContact}
                className="flex flex-wrap items-center gap-2 border-t border-border/60 pt-3 dark:border-[#223D27]"
              >
                <select
                  aria-label="Contact type"
                  value={contactType}
                  onChange={(e) => setContactType(e.target.value as ContactType)}
                  className="h-9 rounded-lg border border-input bg-surface/70 px-2.5 text-xs capitalize dark:border-[#223D27] dark:bg-[#0A140C]"
                >
                  {ContactTypeValues.map((ct) => (
                    <option key={ct} value={ct}>
                      {ct.replace(/_/g, " ")}
                    </option>
                  ))}
                </select>
                <Input
                  placeholder="Phone, email, or link..."
                  value={contactValue}
                  onChange={(e) => setContactValue(e.target.value)}
                  className="h-9 min-w-[140px] flex-1 text-xs"
                />
                <Button type="submit" size="sm" disabled={addingContact || !contactValue.trim()}>
                  <Plus className="mr-1 size-3.5" />
                  {addingContact ? "Adding..." : "Add"}
                </Button>
              </form>
            </CardContent>
          </Card>

          {/* Tabbed Details: Notes / AI Insights / History */}
          <Card className="border-border/80 bg-card">
            <CardHeader className="pb-2">
              <div className="flex flex-wrap items-center gap-1 rounded-lg border border-border/70 bg-surface/50 p-1 dark:border-[#223D27] dark:bg-[#0A140C]/60">
                <button
                  type="button"
                  onClick={() => setActiveTab("notes")}
                  className={cn(
                    "inline-flex flex-1 items-center justify-center gap-1.5 rounded-md px-2.5 py-1.5 text-xs font-medium transition",
                    activeTab === "notes"
                      ? "bg-card text-foreground shadow-sm dark:bg-[#182E1C]"
                      : "text-muted-foreground hover:text-foreground",
                  )}
                >
                  <StickyNote className="size-3.5" />
                  Notes ({lead.notes.length})
                </button>
                <button
                  type="button"
                  onClick={() => setActiveTab("insights")}
                  className={cn(
                    "inline-flex flex-1 items-center justify-center gap-1.5 rounded-md px-2.5 py-1.5 text-xs font-medium transition",
                    activeTab === "insights"
                      ? "bg-card text-foreground shadow-sm dark:bg-[#182E1C]"
                      : "text-muted-foreground hover:text-foreground",
                  )}
                >
                  <Sparkles className="size-3.5" />
                  Insights ({lead.score_reasons.length})
                </button>
                <button
                  type="button"
                  onClick={() => setActiveTab("history")}
                  className={cn(
                    "inline-flex flex-1 items-center justify-center gap-1.5 rounded-md px-2.5 py-1.5 text-xs font-medium transition",
                    activeTab === "history"
                      ? "bg-card text-foreground shadow-sm dark:bg-[#182E1C]"
                      : "text-muted-foreground hover:text-foreground",
                  )}
                >
                  <History className="size-3.5" />
                  History ({lead.history?.length ?? 0})
                </button>
              </div>
            </CardHeader>

            <CardContent className="pt-2">
              {activeTab === "notes" && (
                <div className="space-y-3">
                  <form onSubmit={handleAddNote} className="space-y-2">
                    <textarea
                      rows={2}
                      dir="auto"
                      placeholder="Add an internal note..."
                      value={noteBody}
                      onChange={(e) => setNoteBody(e.target.value)}
                      className="w-full rounded-lg border border-input bg-surface/70 px-3 py-2 text-xs dark:border-[#223D27] dark:bg-[#0A140C]"
                    />
                    <div className="flex justify-end">
                      <Button type="submit" size="sm" disabled={addingNote || !noteBody.trim()}>
                        <Plus className="mr-1 size-3.5" />
                        {addingNote ? "Saving..." : "Add Note"}
                      </Button>
                    </div>
                  </form>

                  {lead.notes.length === 0 ? (
                    <p className="text-xs text-muted-foreground">No notes yet.</p>
                  ) : (
                    <div className="max-h-56 space-y-2 overflow-y-auto pr-1">
                      {lead.notes.map((n) => (
                        <div
                          key={n.id}
                          className="rounded-lg border border-border/70 bg-surface/40 p-2.5 text-xs dark:border-[#223D27] dark:bg-[#0A140C]/55"
                        >
                          <AutoDirText as="p" className="whitespace-pre-wrap text-foreground">
                            {n.body}
                          </AutoDirText>
                          <p className="mt-1 text-[10px] text-muted-foreground">
                            {new Date(n.created_at).toLocaleString()}
                          </p>
                        </div>
                      ))}
                    </div>
                  )}
                </div>
              )}

              {activeTab === "insights" && (
                <div className="space-y-2 text-xs text-muted-foreground">
                  {lead.disqualify_reason && (
                    <p className="rounded-lg border border-rose-500/30 bg-rose-500/10 px-3 py-2 text-rose-700 dark:text-rose-200">
                      Disqualified: {lead.disqualify_reason}
                    </p>
                  )}
                  {lead.score_reasons.length === 0 && !lead.disqualify_reason ? (
                    <p>No AI qualification insights recorded for this lead yet.</p>
                  ) : (
                    <ul className="list-disc space-y-1.5 pl-4">
                      {lead.score_reasons.map((r, idx) => (
                        <li key={idx}>
                          <AutoDirText as="span">{r}</AutoDirText>
                        </li>
                      ))}
                    </ul>
                  )}
                </div>
              )}

              {activeTab === "history" && (
                <div>
                  {!lead.history || lead.history.length === 0 ? (
                    <p className="text-xs text-muted-foreground">No status transitions recorded yet.</p>
                  ) : (
                    <div className="max-h-60 space-y-2 overflow-y-auto pr-1">
                      {lead.history.map((h, idx) => (
                        <div
                          key={idx}
                          className="flex flex-wrap items-center justify-between gap-2 rounded-lg border border-border/70 bg-surface/40 px-3 py-2 text-xs dark:border-[#223D27] dark:bg-[#0A140C]/55"
                        >
                          <div>
                            <span className="font-medium text-foreground capitalize">
                              {h.from_status ? `${h.from_status.replace(/_/g, " ")} → ` : ""}
                              {h.to_status.replace(/_/g, " ")}
                            </span>
                            <p className="text-[11px] text-muted-foreground">
                              {h.reason} · by {h.actor}
                            </p>
                          </div>
                          <span className="text-[10px] text-muted-foreground">
                            {new Date(h.created_at).toLocaleString()}
                          </span>
                        </div>
                      ))}
                    </div>
                  )}
                </div>
              )}
            </CardContent>
          </Card>
        </div>

        {/* Right Column: Nested WhatsApp Chat */}
        <div className="lg:col-span-7">
          <div className="flex h-[640px] flex-col overflow-hidden rounded-2xl border border-border/80 bg-card shadow-sm dark:border-[#223D27]">
            {/* WhatsApp Header */}
            <div className="flex items-center justify-between gap-3 border-b border-border/70 bg-[#F0F2F5] px-4 py-3 dark:border-[#223D27] dark:bg-[#202C33]">
              <div className="flex min-w-0 items-center gap-3">
                <div className="relative flex size-10 shrink-0 items-center justify-center rounded-full bg-emerald-600 text-xs font-bold text-white">
                  {getInitials(lead.name)}
                  <span
                    className={cn(
                      "absolute -right-0.5 -bottom-0.5 flex size-4 items-center justify-center rounded-full border-2 border-[#F0F2F5] dark:border-[#202C33]",
                      canSendDirect ? "bg-[#25D366]" : "bg-amber-500",
                    )}
                  >
                    <MessageCircle className="size-2.5 text-white" />
                  </span>
                </div>
                <div className="min-w-0">
                  <AutoDirText as="p" className="truncate text-sm font-semibold text-foreground">
                    {lead.name}
                  </AutoDirText>
                  <p className="truncate font-mono text-[11px] text-muted-foreground">
                    {primaryMobile ?? "No mobile number added"}
                  </p>
                </div>
              </div>

              {canSendDirect ? (
                <Badge className="shrink-0 bg-[#25D366]/15 text-[#075E54] hover:bg-[#25D366]/20 dark:bg-[#25D366]/20 dark:text-[#25D366]">
                  WhatsApp Connected
                </Badge>
              ) : (
                <Link
                  href="/settings?tab=channels"
                  className="shrink-0 rounded-full border border-amber-500/40 bg-amber-500/10 px-2.5 py-1 text-[11px] font-medium text-amber-700 hover:bg-amber-500/20 dark:text-amber-300"
                >
                  Connect WhatsApp →
                </Link>
              )}
            </div>

            {/* WhatsApp Chat Canvas */}
            <div
              className="flex-1 space-y-2.5 overflow-y-auto px-4 py-4"
              style={{
                backgroundColor: "var(--wa-canvas, undefined)",
              }}
            >
              <div className="min-h-full space-y-2.5 rounded-xl bg-[#EFEAE2] p-3.5 dark:bg-[#0B141A]">
                {!lead.messages || lead.messages.length === 0 ? (
                  <div className="flex h-full min-h-[380px] items-center justify-center">
                    <span className="rounded-lg bg-white/90 px-3.5 py-1.5 text-xs text-muted-foreground shadow-xs dark:bg-[#182229]">
                      Start chatting with {lead.name} directly on WhatsApp.
                    </span>
                  </div>
                ) : (
                  lead.messages.map((m) => {
                    const isOutbound = m.direction === "outbound";
                    const isFailed = m.status === "failed" || m.status === "blocked";
                    const isPending = PENDING_SEND.includes(m.status);
                    return (
                      <div
                        key={m.id}
                        className={cn(
                          "flex flex-col",
                          isOutbound ? "items-end" : "items-start",
                        )}
                      >
                        <div
                          className={cn(
                            "max-w-[82%] rounded-xl px-3.5 py-2 text-[13px] shadow-xs",
                            isOutbound
                              ? "rounded-tr-xs bg-[#D9FDD3] text-[#111B21] dark:bg-[#005C4B] dark:text-[#E9EDEF]"
                              : "rounded-tl-xs bg-white text-[#111B21] dark:bg-[#202C33] dark:text-[#E9EDEF]",
                          )}
                        >
                          <AutoDirText as="p" className="whitespace-pre-wrap leading-relaxed">
                            {m.body}
                          </AutoDirText>

                          {isOutbound && isFailed && (
                            <p role="alert" className="mt-1.5 flex items-center gap-1 text-[11px] font-medium text-rose-600 dark:text-rose-300">
                              <AlertCircle className="size-3 shrink-0" />
                              {sendErrorText(m.error)}
                            </p>
                          )}

                          {isOutbound && m.status === "queued" && m.error === "outside_quiet_hours" && (
                            <p className="mt-1 text-[11px] opacity-75">{sendErrorText(m.error)}</p>
                          )}

                          <div className="mt-1 flex items-center justify-end gap-1 text-[10px] opacity-65">
                            <span>{formatChatTime(m.sent_at ?? m.created_at)}</span>
                            {isOutbound && (
                              <span aria-label={m.status} className="inline-flex items-center">
                                {isFailed ? (
                                  <AlertCircle className="size-3 text-rose-600 dark:text-rose-300" />
                                ) : isPending ? (
                                  <Loader2 className="size-3 animate-spin" />
                                ) : m.status === "read" ? (
                                  <CheckCheck className="size-3.5 text-[#53BDEB]" />
                                ) : m.status === "delivered" ? (
                                  <CheckCheck className="size-3.5" />
                                ) : (
                                  <Check className="size-3.5" />
                                )}
                              </span>
                            )}
                          </div>
                        </div>
                      </div>
                    );
                  })
                )}
                <div ref={chatEndRef} />
              </div>
            </div>

            {/* WhatsApp Composer */}
            <form
              onSubmit={handleSendMessage}
              className="flex items-end gap-2 border-t border-border/70 bg-[#F0F2F5] px-3 py-2.5 dark:border-[#223D27] dark:bg-[#202C33]"
            >
              <textarea
                rows={1}
                dir="auto"
                disabled={sendingMsg || lead.status === "opted_out"}
                placeholder={
                  lead.status === "opted_out"
                    ? "This lead opted out and cannot be messaged."
                    : "Write a message..."
                }
                value={msgBody}
                onChange={(e) => setMsgBody(e.target.value)}
                onKeyDown={handleComposerKeyDown}
                className="max-h-28 min-h-[40px] flex-1 resize-none rounded-xl border border-border/60 bg-white px-3.5 py-2 text-sm text-[#111B21] placeholder:text-muted-foreground focus:outline-none disabled:opacity-60 dark:border-[#2A3942] dark:bg-[#2A3942] dark:text-[#E9EDEF]"
              />
              <Button
                type="submit"
                size="icon"
                disabled={sendingMsg || !msgBody.trim() || lead.status === "opted_out"}
                aria-label="Send WhatsApp message"
                className="size-10 shrink-0 rounded-full bg-[#25D366] text-white hover:bg-[#1EBE5D]"
              >
                {sendingMsg ? <Loader2 className="size-4 animate-spin" /> : <Send className="size-4" />}
              </Button>
            </form>
          </div>
        </div>
      </div>

      {/* Won / Lost Outcome Modal */}
      {outcomeModal && (
        <div
          className="fixed inset-0 z-50 flex items-center justify-center bg-black/60 p-4 backdrop-blur-sm"
          onClick={() => setOutcomeModal(null)}
        >
          <div
            role="dialog"
            aria-modal="true"
            onClick={(e) => e.stopPropagation()}
            className="w-full max-w-md rounded-2xl border border-border bg-card p-5 shadow-2xl dark:border-[#223D27] dark:bg-[#112014]"
          >
            <div className="mb-4 flex items-center justify-between">
              <div className="flex items-center gap-2">
                {outcomeModal === "won" ? (
                  <Trophy className="size-5 text-emerald-500" />
                ) : (
                  <XCircle className="size-5 text-rose-500" />
                )}
                <h3 className="text-sm font-semibold text-foreground">
                  Record Deal Outcome ({outcomeModal === "won" ? "Won" : "Lost"})
                </h3>
              </div>
              <Button type="button" size="icon-sm" variant="ghost" onClick={() => setOutcomeModal(null)}>
                <X className="size-4" />
              </Button>
            </div>

            <div className="space-y-3">
              {outcomeModal === "won" && (
                <div className="grid gap-1.5">
                  <Label htmlFor="detail-deal-value" className="text-xs">
                    Deal Value (EGP, optional)
                  </Label>
                  <Input
                    id="detail-deal-value"
                    type="number"
                    min={0}
                    placeholder="e.g. 25000"
                    value={dealValue}
                    onChange={(e) => setDealValue(e.target.value)}
                  />
                </div>
              )}
              <div className="grid gap-1.5">
                <Label htmlFor="detail-deal-reason" className="text-xs">
                  Reason / Notes (optional)
                </Label>
                <textarea
                  id="detail-deal-reason"
                  rows={3}
                  dir="auto"
                  value={dealReason}
                  onChange={(e) => setDealReason(e.target.value)}
                  className="w-full rounded-lg border border-input bg-surface/70 px-3 py-2 text-sm dark:border-[#223D27] dark:bg-[#0A140C]"
                />
              </div>
            </div>

            <div className="mt-4 flex justify-end gap-2">
              <Button type="button" variant="outline" size="sm" onClick={() => setOutcomeModal(null)}>
                Cancel
              </Button>
              <Button
                type="button"
                size="sm"
                disabled={savingOutcome}
                onClick={() => void handleSaveOutcome()}
                className={cn(
                  outcomeModal === "won"
                    ? "bg-gradient-to-r from-[#10B981] to-[#84CC16] font-semibold text-[#0A140C]"
                    : "bg-rose-600 text-white hover:bg-rose-700",
                )}
              >
                {savingOutcome ? "Saving..." : `Confirm ${outcomeModal === "won" ? "Won" : "Lost"}`}
              </Button>
            </div>
          </div>
        </div>
      )}
      {deleteOpen && (
        <DeleteLeadDialog
          lead={lead}
          onClose={() => setDeleteOpen(false)}
          onDeleted={() => router.push(CUSTOMER_ROUTES.leads)}
        />
      )}
    </div>
  );
}
