import { act, fireEvent, render, screen } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { QR_POLL_MS, QR_SLOW_AFTER_MS, WhatsAppQrLink } from "./whatsapp-qr-link";

type Reply = Record<string, unknown> | Error;

const QR_A = "data:image/png;base64,QUFB";
const QR_B = "data:image/png;base64,QkJC";

function json(body: Record<string, unknown>, status = 200): Response {
  return new Response(JSON.stringify(body), { status, headers: { "content-type": "application/json" } });
}

/** fetch answers the queued replies in order; the last one repeats. */
function mockFetch(replies: Reply[]) {
  let i = 0;
  const fn = vi.fn<(url: string, init?: RequestInit) => Promise<Response>>(async () => {
    const reply = replies[Math.min(i, replies.length - 1)];
    i += 1;
    if (reply instanceof Error) throw reply;
    return json(reply);
  });
  vi.stubGlobal("fetch", fn);
  return fn;
}

/** Let pending promises settle, then move the clock. */
async function tick(ms = 0) {
  await act(async () => {
    await vi.advanceTimersByTimeAsync(ms);
  });
}

const qrImage = () => screen.queryByAltText("WhatsApp QR Code") as HTMLImageElement | null;

describe("WhatsAppQrLink", () => {
  beforeEach(() => vi.useFakeTimers());
  afterEach(() => {
    vi.useRealTimers();
    vi.unstubAllGlobals();
  });

  it("keeps polling through a FAILED session and shows the QR when it arrives", async () => {
    const fetchMock = mockFetch([
      { status: "FAILED", waha_available: true },
      { status: "STARTING", waha_available: true },
      { status: "SCAN_QR_CODE", qr_data_url: QR_A, waha_available: true },
    ]);
    render(<WhatsAppQrLink onLinked={() => {}} />);
    await tick();
    expect(qrImage()).toBeNull();
    expect(screen.queryByRole("alert")).toBeNull();

    await tick(QR_POLL_MS);
    await tick(QR_POLL_MS);

    expect(qrImage()?.src).toBe(QR_A);
    expect(fetchMock).toHaveBeenCalledTimes(3);
    expect(fetchMock.mock.calls[0][0]).toBe("/api/v1/channels/whatsapp/qr");
  });

  it("shows the reason and a Try again button when the QR cannot be created, and Try again recovers", async () => {
    mockFetch([
      {
        status: "UNAVAILABLE",
        waha_available: false,
        error: "The WhatsApp gateway could not create the QR code (HTTP 422). Try again.",
      },
      { status: "SCAN_QR_CODE", qr_data_url: QR_A, waha_available: true },
    ]);
    render(<WhatsAppQrLink onLinked={() => {}} />);
    await tick();

    expect(screen.getByRole("alert")).toHaveTextContent("The QR code could not be created");
    expect(screen.getByText(/HTTP 422/)).toBeInTheDocument();

    await act(async () => {
      fireEvent.click(screen.getByRole("button", { name: /try again/i }));
    });
    await tick();

    expect(qrImage()?.src).toBe(QR_A);
    expect(screen.queryByRole("alert")).toBeNull();
  });

  it("retries short network errors quietly", async () => {
    mockFetch([
      new TypeError("Failed to fetch"),
      new TypeError("Failed to fetch"),
      { status: "SCAN_QR_CODE", qr_data_url: QR_A, waha_available: true },
    ]);
    render(<WhatsAppQrLink onLinked={() => {}} />);
    await tick();
    await tick(QR_POLL_MS);
    await tick(QR_POLL_MS);

    expect(qrImage()?.src).toBe(QR_A);
    expect(screen.queryByRole("alert")).toBeNull();
  });

  it("shows an error and Try again after repeated network errors instead of a spinner forever", async () => {
    mockFetch([new TypeError("Failed to fetch")]);
    render(<WhatsAppQrLink onLinked={() => {}} />);
    await tick();
    await tick(QR_POLL_MS);
    await tick(QR_POLL_MS);

    expect(screen.getByRole("alert")).toHaveTextContent("Could not reach the server.");
    expect(screen.getByRole("button", { name: /try again/i })).toBeInTheDocument();
  });

  it("shows a server error (5xx) as a message after retrying", async () => {
    vi.stubGlobal(
      "fetch",
      vi.fn(async () => json({ detail: "Internal Server Error" }, 500)),
    );
    render(<WhatsAppQrLink onLinked={() => {}} />);
    await tick();
    await tick(QR_POLL_MS);
    await tick(QR_POLL_MS);

    expect(screen.getByRole("alert")).toHaveTextContent("Internal Server Error");
  });

  it("replaces an expired QR with the next one, keeping the old one dimmed while it is drawn", async () => {
    mockFetch([
      { status: "SCAN_QR_CODE", qr_data_url: QR_A, waha_available: true },
      { status: "SCAN_QR_CODE", qr_data_url: null, waha_available: true },
      { status: "SCAN_QR_CODE", qr_data_url: QR_B, waha_available: true },
    ]);
    render(<WhatsAppQrLink onLinked={() => {}} />);
    await tick();
    expect(qrImage()?.src).toBe(QR_A);

    await tick(QR_POLL_MS);
    expect(qrImage()?.src).toBe(QR_A);
    expect(screen.getByLabelText("Refreshing the QR code")).toBeInTheDocument();

    await tick(QR_POLL_MS);
    expect(qrImage()?.src).toBe(QR_B);
    expect(screen.queryByLabelText("Refreshing the QR code")).toBeNull();
  });

  it("says so and offers Try again when no QR comes for a long time", async () => {
    mockFetch([{ status: "STARTING", waha_available: true }]);
    render(<WhatsAppQrLink onLinked={() => {}} />);
    await tick();
    expect(screen.queryByRole("alert")).toBeNull();

    for (let t = 0; t <= QR_SLOW_AFTER_MS; t += QR_POLL_MS) await tick(QR_POLL_MS);

    expect(screen.getByRole("alert")).toHaveTextContent("taking longer than usual");
    expect(screen.getByRole("button", { name: /try again/i })).toBeInTheDocument();
  });

  it("calls onLinked once the phone has scanned", async () => {
    mockFetch([
      { status: "SCAN_QR_CODE", qr_data_url: QR_A, waha_available: true },
      { status: "WORKING", waha_available: true },
    ]);
    const onLinked = vi.fn();
    render(<WhatsAppQrLink onLinked={onLinked} />);
    await tick();
    await tick(QR_POLL_MS);

    expect(onLinked).toHaveBeenCalledTimes(1);
  });
});
