"use client";

import { useEffect, useRef, useState } from "react";
import { AlertCircle, Loader2, Mic, MicOff, Phone, PhoneOff, Volume2 } from "lucide-react";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";

interface VoiceSessionInfo {
  company_name: string;
  lead_name: string | null;
  language: string;
  has_gemini_key: boolean;
}

interface TranscriptEntry {
  speaker: "user" | "agent";
  text: string;
}

function arrayBufferToBase64(buffer: ArrayBuffer): string {
  const bytes = new Uint8Array(buffer);
  let binary = "";
  for (let i = 0; i < bytes.byteLength; i += 1) {
    binary += String.fromCharCode(bytes[i]);
  }
  return btoa(binary);
}

function base64ToInt16(base64: string): Int16Array {
  const binary = atob(base64);
  const len = binary.length;
  const bytes = new Uint8Array(len);
  for (let i = 0; i < len; i += 1) {
    bytes[i] = binary.charCodeAt(i);
  }
  return new Int16Array(bytes.buffer);
}

export function VoiceCallClient({ token }: { token: string }) {
  const [info, setInfo] = useState<VoiceSessionInfo | null>(null);
  const [loading, setLoading] = useState(true);
  const [status, setStatus] = useState<"idle" | "connecting" | "live" | "ended">("idle");
  const [muted, setMuted] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [transcript, setTranscript] = useState<TranscriptEntry[]>([]);

  const wsRef = useRef<WebSocket | null>(null);
  const micStreamRef = useRef<MediaStream | null>(null);
  const captureCtxRef = useRef<AudioContext | null>(null);
  const playbackCtxRef = useRef<AudioContext | null>(null);
  const nextPlayTimeRef = useRef<number>(0);
  const mutedRef = useRef<boolean>(false);

  useEffect(() => {
    mutedRef.current = muted;
  }, [muted]);

  useEffect(() => {
    if (!token) return;
    fetch(`/api/v1/voice/session/${encodeURIComponent(token)}`)
      .then(async (r) => {
        if (!r.ok) {
          const err = await r.json().catch(() => ({}));
          throw new Error(err.message || "Invalid or expired voice call link.");
        }
        return r.json();
      })
      .then((data: VoiceSessionInfo) => setInfo(data))
      .catch((err: Error) => setError(err.message))
      .finally(() => setLoading(false));
  }, [token]);

  function stopCall() {
    if (wsRef.current) {
      wsRef.current.close();
      wsRef.current = null;
    }
    if (micStreamRef.current) {
      for (const t of micStreamRef.current.getTracks()) t.stop();
      micStreamRef.current = null;
    }
    if (captureCtxRef.current) {
      void captureCtxRef.current.close();
      captureCtxRef.current = null;
    }
    if (playbackCtxRef.current) {
      void playbackCtxRef.current.close();
      playbackCtxRef.current = null;
    }
    setStatus("ended");
  }

  useEffect(() => {
    return () => stopCall();
  }, []);

  async function startCall() {
    if (!token) return;
    setError(null);
    setStatus("connecting");
    setTranscript([]);

    try {
      const stream = await navigator.mediaDevices.getUserMedia({
        audio: {
          channelCount: 1,
          sampleRate: 16000,
          echoCancellation: true,
          noiseSuppression: true,
        },
      });
      micStreamRef.current = stream;

      const playbackCtx = new AudioContext({ sampleRate: 24000 });
      playbackCtxRef.current = playbackCtx;
      nextPlayTimeRef.current = playbackCtx.currentTime;

      const proto = window.location.protocol === "https:" ? "wss:" : "ws:";
      const ws = new WebSocket(`${proto}//${window.location.host}/api/v1/voice/live/${encodeURIComponent(token)}`);
      wsRef.current = ws;

      ws.onmessage = (ev) => {
        const msg = JSON.parse(ev.data) as { type: string; data?: string; text?: string; message?: string };
        if (msg.type === "ready") {
          setStatus("live");
        } else if (msg.type === "audio" && msg.data && playbackCtxRef.current) {
          const pcm16 = base64ToInt16(msg.data);
          const float32 = new Float32Array(pcm16.length);
          for (let i = 0; i < pcm16.length; i += 1) {
            float32[i] = pcm16[i] / 32768.0;
          }
          const ctx = playbackCtxRef.current;
          const audioBuf = ctx.createBuffer(1, float32.length, 24000);
          audioBuf.copyToChannel(float32, 0);
          const src = ctx.createBufferSource();
          src.buffer = audioBuf;
          src.connect(ctx.destination);
          const startAt = Math.max(ctx.currentTime, nextPlayTimeRef.current);
          src.start(startAt);
          nextPlayTimeRef.current = startAt + audioBuf.duration;
        } else if (msg.type === "interrupted" && playbackCtxRef.current) {
          nextPlayTimeRef.current = playbackCtxRef.current.currentTime;
        } else if (msg.type === "user_transcript" && msg.text) {
          setTranscript((prev) => [...prev, { speaker: "user", text: msg.text! }]);
        } else if (msg.type === "agent_transcript" && msg.text) {
          setTranscript((prev) => [...prev, { speaker: "agent", text: msg.text! }]);
        } else if (msg.type === "error") {
          setError(msg.message ?? "Voice connection error.");
          stopCall();
        }
      };

      ws.onclose = () => {
        setStatus((prev) => (prev === "idle" ? "idle" : "ended"));
      };

      const captureCtx = new AudioContext({ sampleRate: 16000 });
      captureCtxRef.current = captureCtx;
      const source = captureCtx.createMediaStreamSource(stream);
      const processor = captureCtx.createScriptProcessor(2048, 1, 1);
      processor.onaudioprocess = (e) => {
        if (mutedRef.current || !wsRef.current || wsRef.current.readyState !== WebSocket.OPEN) return;
        const input = e.inputBuffer.getChannelData(0);
        const pcm16 = new Int16Array(input.length);
        for (let i = 0; i < input.length; i += 1) {
          const s = Math.max(-1, Math.min(1, input[i]));
          pcm16[i] = s < 0 ? s * 0x8000 : s * 0x7fff;
        }
        wsRef.current.send(JSON.stringify({ type: "audio", data: arrayBufferToBase64(pcm16.buffer) }));
      };
      source.connect(processor);
      processor.connect(captureCtx.destination);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Could not access microphone.");
      stopCall();
    }
  }

  return (
    <div className="flex min-h-screen items-center justify-center bg-background p-4">
      <Card className="w-full max-w-lg border-border bg-card shadow-xl">
        <CardHeader>
          <div className="flex items-center justify-between gap-2">
            <CardTitle className="flex items-center gap-2 text-lg">
              <Volume2 className="size-5 text-primary" />
              {info?.company_name ?? "NEXUS"} Voice Agent
            </CardTitle>
            <Badge variant={status === "live" ? "default" : "secondary"} className="capitalize">
              {status === "live" ? "Live Call" : status}
            </Badge>
          </div>
          <CardDescription className="text-xs">
            Powered by Google Gemini 3.8 Live · Real-time bidirectional voice conversation
          </CardDescription>
        </CardHeader>

        <CardContent className="space-y-4">
          {error && (
            <div className="flex items-center gap-2 rounded-lg border border-red-500/30 bg-red-50 px-3 py-2 text-xs text-red-700 dark:bg-red-950/40 dark:text-red-200">
              <AlertCircle className="size-4 shrink-0" />
              <span>{error}</span>
            </div>
          )}

          {loading ? (
            <div className="flex items-center justify-center gap-2 py-8 text-xs text-muted-foreground">
              <Loader2 className="size-4 animate-spin text-primary" />
              Preparing voice session...
            </div>
          ) : (
            <>
              <div className="flex flex-wrap items-center justify-center gap-3 py-4">
                {status === "idle" || status === "ended" ? (
                  <Button
                    type="button"
                    size="lg"
                    disabled={!info?.has_gemini_key}
                    onClick={() => void startCall()}
                    className="gap-2 rounded-full bg-gradient-to-r from-[#10B981] to-[#84CC16] px-6 font-semibold text-[#0A140C]"
                  >
                    <Phone className="size-4" />
                    {status === "ended" ? "Call Again" : "Start Voice Call"}
                  </Button>
                ) : (
                  <>
                    <Button
                      type="button"
                      variant="outline"
                      size="lg"
                      onClick={() => setMuted((m) => !m)}
                      className="gap-2 rounded-full"
                    >
                      {muted ? <MicOff className="size-4 text-rose-500" /> : <Mic className="size-4 text-primary" />}
                      {muted ? "Unmute" : "Mute"}
                    </Button>
                    <Button
                      type="button"
                      variant="destructive"
                      size="lg"
                      onClick={stopCall}
                      className="gap-2 rounded-full"
                    >
                      <PhoneOff className="size-4" />
                      End Call
                    </Button>
                  </>
                )}
              </div>

              {transcript.length > 0 && (
                <div className="max-h-60 space-y-2 overflow-y-auto rounded-xl border border-border/70 bg-surface/50 p-3 text-xs">
                  {transcript.map((item, idx) => (
                    <div key={idx} className={item.speaker === "user" ? "text-right" : "text-left"}>
                      <span className="font-semibold text-foreground">
                        {item.speaker === "user" ? "You: " : "AI Voice Agent: "}
                      </span>
                      <span className="text-muted-foreground">{item.text}</span>
                    </div>
                  ))}
                </div>
              )}
            </>
          )}
        </CardContent>
      </Card>
    </div>
  );
}
