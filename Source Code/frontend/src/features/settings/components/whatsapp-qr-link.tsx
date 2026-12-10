"use client";

import { useEffect, useRef, useState } from "react";
import { Loader2, QrCode, RefreshCw } from "lucide-react";
import { Button } from "@/components/ui/button";
import { ApiError, api } from "@/lib/api";

interface WhatsAppQrOut {
  status: string; // STARTING | SCAN_QR_CODE | WORKING | FAILED | UNAVAILABLE
  qr_data_url?: string | null;
  waha_available: boolean;
  error?: string | null;
}

/** How often the QR is fetched again. WhatsApp rotates the code about every 20 seconds. */
export const QR_POLL_MS = 3000;
/** A request that takes longer than this counts as failed (a hung gateway must not leave a spinner forever). */
export const QR_REQUEST_TIMEOUT_MS = 30000;
/** Network/5xx errors in a row that are retried quietly before the error and Retry button show. */
export const QR_MAX_TRANSIENT_ERRORS = 3;
/** With no QR code for this long, say so and offer Retry (polling continues). */
export const QR_SLOW_AFTER_MS = 45000;

const STATUS_LABEL: Record<string, string> = {
  STARTING: "preparing the code",
  SCAN_QR_CODE: "waiting for you to scan",
  FAILED: "preparing a new code",
  WORKING: "linked",
  UNAVAILABLE: "not available",
};

function errorMessage(err: unknown): string {
  if (err instanceof DOMException && err.name === "AbortError") {
    return "The server took too long to answer.";
  }
  if (err instanceof ApiError) return err.message;
  return "Could not reach the server.";
}

function isTransient(err: unknown): boolean {
  if (!(err instanceof ApiError)) return true; // network error or timeout
  return err.status >= 500 || err.status === 408 || err.status === 429;
}

/**
 * Links a WhatsApp number by QR code (Linked Devices). Polls GET /channels/whatsapp/qr every 3 seconds while
 * mounted; the backend creates, starts or restarts the gateway session as needed and saves the connection as soon as
 * the phone scans the code, then `onLinked` runs. Each poll shows the current code, so an expired code is replaced
 * by the next one. Short network errors are retried; when the code cannot be created the reason and a Retry button
 * show. Shared by the setup wizard and Settings → Link your WhatsApp.
 */
export function WhatsAppQrLink({
  onLinked,
  endpoint = "/channels/whatsapp/qr",
  title = "Link your WhatsApp",
}: {
  onLinked: () => void;
  endpoint?: string;
  title?: string;
}) {
  const [status, setStatus] = useState("STARTING");
  const [image, setImage] = useState<string | null>(null);
  const [refreshing, setRefreshing] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [slow, setSlow] = useState(false);
  const [attempt, setAttempt] = useState(0);

  // Kept in a ref so a parent re-render with a new callback does not restart polling mid-request.
  const onLinkedRef = useRef(onLinked);
  useEffect(() => {
    onLinkedRef.current = onLinked;
  }, [onLinked]);

  useEffect(() => {
    let cancelled = false;
    let timer: ReturnType<typeof setTimeout> | null = null;
    let controller: AbortController | null = null;
    let failures = 0;
    let lastQrAt = Date.now();

    const schedule = () => {
      timer = setTimeout(() => void poll(), QR_POLL_MS);
    };

    const poll = async () => {
      controller = new AbortController();
      const ctrl = controller;
      const timeout = setTimeout(() => ctrl.abort(), QR_REQUEST_TIMEOUT_MS);
      try {
        const res = await api.get<WhatsAppQrOut>(endpoint, { signal: ctrl.signal });
        if (cancelled) return;
        failures = 0;
        setStatus(res.status);
        setError(res.error ?? null);
        if (res.status === "WORKING") {
          setSlow(false);
          onLinkedRef.current();
          return;
        }
        if (!res.waha_available || res.status === "UNAVAILABLE") {
          setImage(null);
          setRefreshing(false);
          setSlow(false);
          return; // the message and Retry button show
        }
        if (res.qr_data_url) {
          lastQrAt = Date.now();
          setImage(res.qr_data_url);
          setRefreshing(false);
          setSlow(false);
        } else if (res.status === "SCAN_QR_CODE") {
          // The gateway is drawing the next code: keep the old one dimmed until it arrives.
          setRefreshing(true);
        } else {
          setImage(null);
          setRefreshing(false);
        }
        if (!res.qr_data_url && Date.now() - lastQrAt > QR_SLOW_AFTER_MS) setSlow(true);
        schedule();
      } catch (err) {
        if (cancelled) return;
        failures += 1;
        if (isTransient(err) && failures < QR_MAX_TRANSIENT_ERRORS) {
          schedule();
          return;
        }
        setStatus("UNAVAILABLE");
        setImage(null);
        setRefreshing(false);
        setSlow(false);
        setError(errorMessage(err));
      } finally {
        clearTimeout(timeout);
      }
    };

    void poll();
    return () => {
      cancelled = true;
      if (timer) clearTimeout(timer);
      controller?.abort();
    };
  }, [attempt, endpoint]);

  const unavailable = status === "UNAVAILABLE";
  const retry = () => {
    setStatus("STARTING");
    setImage(null);
    setRefreshing(false);
    setError(null);
    setSlow(false);
    setAttempt((n) => n + 1);
  };

  return (
    <div className="flex flex-col items-center gap-6 rounded-xl border border-border/80 bg-surface/60 p-5 sm:flex-row dark:border-[#223D27]">
      <div className="relative flex size-60 shrink-0 items-center justify-center overflow-hidden rounded-2xl border border-dashed border-emerald-500/50 bg-white p-3 text-emerald-700 sm:size-64">
        {image ? (
          <>
            {/* eslint-disable-next-line @next/next/no-img-element */}
            <img
              src={image}
              alt="WhatsApp QR Code"
              className={`size-full object-contain ${refreshing ? "opacity-30" : ""}`}
            />
            {refreshing && (
              <Loader2
                aria-label="Refreshing the QR code"
                className="absolute size-10 animate-spin text-emerald-600"
              />
            )}
          </>
        ) : unavailable ? (
          <QrCode className="size-24 opacity-60" />
        ) : (
          <Loader2 aria-label="Loading the QR code" className="size-10 animate-spin text-emerald-600" />
        )}
      </div>
      <div className="space-y-2 text-sm text-muted-foreground">
        <p className="text-base font-semibold text-foreground">{title}</p>
        <p>1. Open WhatsApp on your phone.</p>
        <p>2. Tap Menu &gt; Linked Devices &gt; Link a device.</p>
        <p>3. Scan this QR code ({STATUS_LABEL[status] ?? status.replace(/_/g, " ").toLowerCase()}).</p>
        {(unavailable || slow) && (
          <div className="space-y-1.5 pt-1" role="alert">
            <p className="text-[11px] text-amber-600 dark:text-amber-400">
              {unavailable
                ? "The QR code could not be created. Try again, or link your WhatsApp later from Settings."
                : "The QR code is taking longer than usual. Keep waiting, or try again."}
            </p>
            {unavailable && error && <p className="text-[10px] text-muted-foreground">{error}</p>}
            <Button type="button" variant="outline" size="xs" onClick={retry}>
              <RefreshCw className="mr-1 size-3" />
              Try again
            </Button>
          </div>
        )}
      </div>
    </div>
  );
}
