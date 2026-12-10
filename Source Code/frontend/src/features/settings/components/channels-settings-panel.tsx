"use client";

import { useCallback, useEffect, useState } from "react";
import {
  AlertTriangle,
  CheckCircle2,
  ExternalLink,
  Link2,
  Loader2,
  Mail,
  MessageCircle,
  PhoneCall,
  RefreshCw,
  Send,
  Share2,
  X,
} from "lucide-react";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { ApiError, api } from "@/lib/api";
import type { SettingsOut } from "@/lib/settings-types";
import { cn } from "@/lib/utils";
import { WhatsAppQrLink } from "./whatsapp-qr-link";

interface ChannelStatusItem {
  channel: string;
  status: "connected" | "error" | "disconnected" | string;
  provider?: string | null;
  account_label?: string | null;
  auth_mode?: string | null;
  display_phone_number?: string | null;
  last_checked_at?: string | null;
  last_error?: string | null;
}

interface ChannelsListOut {
  items: ChannelStatusItem[];
  webhook_url: string;
}

type ModalChannel = "whatsapp" | "whatsapp_voice" | null;

const WHATSAPP_CHANNELS: Record<
  "whatsapp" | "whatsapp_voice",
  {
    title: string;
    description: string;
    qrEndpoint: string;
    modalTitle: string;
    changeTitle: string;
    buttonLabel: string;
    accentClass: string;
  }
> = {
  whatsapp: {
    title: "WhatsApp (Text Agent)",
    description: "Send & receive WhatsApp messages, run AI text conversations, and follow up automatically.",
    qrEndpoint: "/channels/whatsapp/qr",
    modalTitle: "Link WhatsApp (Text Agent)",
    changeTitle: "Change WhatsApp Text number",
    buttonLabel: "Link Text WhatsApp",
    accentClass: "bg-emerald-500/15 text-emerald-600 dark:text-emerald-400",
  },
  whatsapp_voice: {
    title: "WhatsApp (Voice Agent)",
    description: "Connect the same or a separate WhatsApp number for live AI Voice Agent calls inside WhatsApp.",
    qrEndpoint: "/channels/whatsapp-voice/qr",
    modalTitle: "Link WhatsApp (Voice Agent)",
    changeTitle: "Change WhatsApp Voice number",
    buttonLabel: "Link Voice WhatsApp",
    accentClass: "bg-violet-500/15 text-violet-600 dark:text-violet-400",
  },
};

function WhatsAppIcon({ isVoice = false }: { isVoice?: boolean }) {
  return isVoice ? (
    <PhoneCall className="size-5 text-violet-600 dark:text-violet-400" />
  ) : (
    <MessageCircle className="size-5 text-emerald-600 dark:text-emerald-400" />
  );
}

const COMING_SOON_CHANNELS = [
  {
    id: "telegram",
    title: "Telegram",
    description: "Connect your Telegram bot or business account to automate replies and lead qualification.",
    icon: Send,
    accentClass: "bg-sky-500/15 text-sky-600 dark:text-sky-400",
  },
  {
    id: "email",
    title: "Email",
    description: "Send automated outreach sequences and handle lead replies from your business mailbox.",
    icon: Mail,
    accentClass: "bg-amber-500/15 text-amber-600 dark:text-amber-400",
  },
  {
    id: "facebook",
    title: "Facebook",
    description: "Connect Facebook Messenger & Page leads to respond instantly with AI.",
    icon: Share2,
    accentClass: "bg-blue-500/15 text-blue-600 dark:text-blue-400",
  },
] as const;

export function ChannelsSettingsPanel(_props: {
  settings?: SettingsOut;
  onUpdated?: (next: SettingsOut) => void;
}) {
  const [channels, setChannels] = useState<Record<string, ChannelStatusItem>>({});
  const [loadingChannels, setLoadingChannels] = useState(true);
  const [activeModal, setActiveModal] = useState<ModalChannel>(null);

  // "Change number": confirm first, then unlink the current number and show a fresh QR code.
  const [confirmChange, setConfirmChange] = useState(false);
  const [modalBusy, setModalBusy] = useState(false);

  const [message, setMessage] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);

  const loadChannels = useCallback(async () => {
    try {
      const res = await api.get<ChannelsListOut>("/channels");
      const map: Record<string, ChannelStatusItem> = {};
      for (const item of res.items) {
        map[item.channel] = item;
      }
      setChannels(map);
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Could not load channel connections.");
    } finally {
      setLoadingChannels(false);
    }
  }, []);

  useEffect(() => {
    let active = true;
    api
      .get<ChannelsListOut>("/channels")
      .then((res) => {
        if (!active) return;
        const map: Record<string, ChannelStatusItem> = {};
        for (const item of res.items) {
          map[item.channel] = item;
        }
        setChannels(map);
      })
      .catch((err) => {
        if (!active) return;
        setError(err instanceof ApiError ? err.message : "Could not load channel connections.");
      })
      .finally(() => {
        if (active) setLoadingChannels(false);
      });
    return () => {
      active = false;
    };
  }, []);

  const handleQrLinked = useCallback(() => {
    setActiveModal(null);
    setMessage("WhatsApp linked successfully.");
    void loadChannels();
  }, [loadChannels]);

  function openModal(ch: ModalChannel, { change = false }: { change?: boolean } = {}) {
    setError(null);
    setMessage(null);
    setConfirmChange(change);
    setActiveModal(ch);
  }

  async function handleConfirmChange() {
    if (!activeModal) return;
    setModalBusy(true);
    setError(null);
    try {
      // Unlinks the current number (and logs the QR device out) so the new phone can scan.
      await api.delete(`/channels/${activeModal}`);
      await loadChannels();
      setConfirmChange(false);
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Could not unlink the current number.");
      setActiveModal(null);
    } finally {
      setModalBusy(false);
    }
  }

  async function handleDisconnect(channelKey: "whatsapp" | "whatsapp_voice") {
    setError(null);
    setMessage(null);
    try {
      await api.delete(`/channels/${channelKey}`);
      setMessage(`Disconnected ${WHATSAPP_CHANNELS[channelKey].title}.`);
      await loadChannels();
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Could not disconnect channel.");
    }
  }

  const renderWhatsAppCard = (channelKey: "whatsapp" | "whatsapp_voice") => {
    const meta = WHATSAPP_CHANNELS[channelKey];
    const conn = channels[channelKey];
    const isConnected = conn?.status === "connected";

    return (
      <Card
        key={channelKey}
        className={cn(
          "flex flex-col justify-between border-border/80 bg-card transition-colors",
          isConnected && "border-emerald-500/40 dark:border-lime-400/40",
        )}
      >
        <CardHeader className="pb-3">
          <div className="flex items-start justify-between gap-2">
            <div className="flex items-center gap-2.5">
              <div className={cn("flex size-9 items-center justify-center rounded-xl", meta.accentClass)}>
                <WhatsAppIcon isVoice={channelKey === "whatsapp_voice"} />
              </div>
              <CardTitle className="text-sm font-bold">{meta.title}</CardTitle>
            </div>
            <Badge
              variant={isConnected ? "default" : "secondary"}
              className={cn(
                "text-[10px]",
                isConnected && "bg-emerald-500/15 text-emerald-700 dark:bg-lime-500/20 dark:text-lime-300",
              )}
            >
              {isConnected ? "Connected" : "Not connected"}
            </Badge>
          </div>
          <CardDescription className="mt-2 text-xs leading-relaxed">{meta.description}</CardDescription>
        </CardHeader>
        <CardContent className="pt-0">
          {isConnected ? (
            <div className="space-y-2">
              <div className="flex items-center justify-between gap-2 rounded-lg border border-border/70 bg-surface/60 px-3 py-2 text-xs dark:border-[#223D27] dark:bg-[#0A140C]/60">
                <span dir="auto" className="truncate font-medium text-foreground">
                  {conn?.display_phone_number || conn?.account_label || "Connected"}
                </span>
                <button
                  type="button"
                  onClick={() => void handleDisconnect(channelKey)}
                  className="text-[11px] font-semibold text-rose-600 hover:underline dark:text-rose-400"
                >
                  Disconnect
                </button>
              </div>
              <Button
                type="button"
                variant="outline"
                size="sm"
                onClick={() => openModal(channelKey, { change: true })}
                className="w-full justify-center text-xs"
              >
                <RefreshCw className="mr-1.5 size-3.5" />
                Change number
              </Button>
            </div>
          ) : (
            <Button
              type="button"
              onClick={() => openModal(channelKey)}
              className="w-full justify-center bg-[#122616] text-xs font-semibold text-white hover:bg-[#1B3821] dark:bg-lime-500 dark:text-[#0A140C] dark:hover:bg-lime-400"
            >
              {meta.buttonLabel}
              <ExternalLink className="ml-1.5 size-3.5" />
            </Button>
          )}
        </CardContent>
      </Card>
    );
  };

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

      {/* Main Layout: Channels Grid */}
      <div className="space-y-4">
        <div>
          <h2 className="flex items-center gap-2 text-lg font-bold text-foreground">
            <Link2 className="size-4 text-primary dark:text-lime-400" />
            Channels
          </h2>
          <p className="mt-0.5 text-xs text-muted-foreground">
            Connect messaging and communication channels for your AI agent. WhatsApp is live today; additional channels are coming soon.
          </p>
        </div>

        {loadingChannels ? (
          <div className="flex min-h-[200px] items-center justify-center gap-2 text-xs text-muted-foreground">
            <Loader2 className="size-4 animate-spin text-primary" />
            Loading channels...
          </div>
        ) : (
          <div className="grid gap-4 sm:grid-cols-2 lg:grid-cols-3">
            {renderWhatsAppCard("whatsapp")}
            {renderWhatsAppCard("whatsapp_voice")}
            {COMING_SOON_CHANNELS.map((ch) => {
              const Icon = ch.icon;
              return (
                <Card
                  key={ch.id}
                  className="flex flex-col justify-between border-border/80 bg-card/70 opacity-85"
                >
                  <CardHeader className="pb-3">
                    <div className="flex items-start justify-between gap-2">
                      <div className="flex items-center gap-2.5">
                        <div className={cn("flex size-9 items-center justify-center rounded-xl", ch.accentClass)}>
                          <Icon className="size-5" />
                        </div>
                        <CardTitle className="text-sm font-bold">{ch.title}</CardTitle>
                      </div>
                      <Badge variant="secondary" className="text-[10px]">
                        Coming Soon
                      </Badge>
                    </div>
                    <CardDescription className="mt-2 text-xs leading-relaxed">{ch.description}</CardDescription>
                  </CardHeader>
                  <CardContent className="pt-0">
                    <Button type="button" variant="outline" disabled className="w-full justify-center text-xs">
                      Coming Soon
                    </Button>
                  </CardContent>
                </Card>
              );
            })}
          </div>
        )}
      </div>

      {/* Authorization Pop-up Modal */}
      {activeModal && (
        <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/60 p-4 backdrop-blur-sm">
          <div className="w-full max-w-2xl rounded-2xl border border-border bg-card p-6 shadow-2xl dark:border-[#223D27]">
            <div className="mb-4 flex items-center justify-between gap-2">
              <div className="flex items-center gap-2.5">
                <WhatsAppIcon isVoice={activeModal === "whatsapp_voice"} />
                <h3 className="text-base font-bold text-foreground">
                  {channels[activeModal]?.status === "connected" || confirmChange
                    ? WHATSAPP_CHANNELS[activeModal].changeTitle
                    : WHATSAPP_CHANNELS[activeModal].modalTitle}
                </h3>
              </div>
              <Button type="button" variant="ghost" size="icon" onClick={() => setActiveModal(null)}>
                <X className="size-4" />
              </Button>
            </div>

            {confirmChange ? (
              <div className="space-y-4">
                <p className="text-sm text-muted-foreground">
                  Unlink{" "}
                  <span dir="auto" className="font-semibold text-foreground">
                    {channels[activeModal]?.display_phone_number ||
                      channels[activeModal]?.account_label ||
                      "the current number"}
                  </span>{" "}
                  and link a new one? The agent cannot use this channel until the new number is linked.
                </p>
                <div className="flex justify-end gap-2">
                  <Button type="button" variant="outline" disabled={modalBusy} onClick={() => setActiveModal(null)}>
                    Cancel
                  </Button>
                  <Button
                    type="button"
                    disabled={modalBusy}
                    onClick={() => void handleConfirmChange()}
                    className="bg-gradient-to-r from-[#10B981] to-[#84CC16] font-semibold text-[#0A140C]"
                  >
                    {modalBusy && <Loader2 className="mr-1.5 size-3.5 animate-spin" />}
                    Unlink &amp; show QR code
                  </Button>
                </div>
              </div>
            ) : (
              <div className="space-y-4">
                <WhatsAppQrLink
                  endpoint={WHATSAPP_CHANNELS[activeModal].qrEndpoint}
                  title={WHATSAPP_CHANNELS[activeModal].modalTitle}
                  onLinked={handleQrLinked}
                />
                <div className="flex justify-end pt-1">
                  <Button type="button" variant="outline" onClick={() => setActiveModal(null)}>
                    Cancel
                  </Button>
                </div>
              </div>
            )}
          </div>
        </div>
      )}
    </div>
  );
}
