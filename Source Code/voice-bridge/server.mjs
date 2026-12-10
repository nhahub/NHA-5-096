import crypto from "node:crypto";
import fs from "node:fs";
import path from "node:path";
import express from "express";
import QRCode from "qrcode";
import WebSocket from "ws";
import { VoipClient } from "baileys-caller";
import { CallMetrics } from "./audio/metrics.mjs";
import { downmix, floatToPcm16Base64, resampleLinear } from "./audio/pcm.mjs";
import { CallAudioPipeline, loadVadConfig, SileroVad } from "./audio/vad.mjs";

const PORT = Number(process.env.PORT || 3006);
const SESSIONS_ROOT = path.resolve(process.env.SESSIONS_DIR || "/app/sessions");
const API_KEY = process.env.VOICE_BRIDGE_API_KEY || process.env.WAHA_API_KEY || "nexus-local-waha-key";
const BACKEND_BASE_URL = (process.env.BACKEND_BASE_URL || "http://api:8000").replace(/\/$/, "");
const WEBHOOK_TOKEN = process.env.WAHA_WEBHOOK_TOKEN || "";
// Transcripts are message content: only logged at debug level (VOICE_BRIDGE_LOG_LEVEL=debug).
const DEBUG = String(process.env.VOICE_BRIDGE_LOG_LEVEL || "").toLowerCase() === "debug";
const debug = (...args) => {
  if (DEBUG) console.log(...args);
};
// How long after the last agent audio chunk the agent still counts as "talking" (playback tail).
const AGENT_TAIL_MS = 300;

fs.mkdirSync(SESSIONS_ROOT, { recursive: true });

// Voice activity detection (audio/vad.mjs). VOICE_TURN_MODE=bridge: this VAD decides when the caller's turn
// starts and ends and tells Gemini (whose own detection is off); gemini: Gemini decides from the raw audio. If the
// model cannot load, calls fall back to Gemini's detection.
const vadConfig = loadVadConfig();
let sileroVad = null;
try {
  sileroVad = await SileroVad.load();
} catch (err) {
  console.error("[voice-bridge] VAD model failed to load, Gemini will detect turns:", err?.message || err);
}
const TURN_MODE = sileroVad ? vadConfig.turnMode : "gemini";
console.log(
  `[voice-bridge] Turns decided by ${TURN_MODE === "bridge" ? "the bridge VAD" : "Gemini"}` +
    (sileroVad ? ` (denoise=${vadConfig.denoise})` : ""),
);

const app = express();
app.use(express.json());

/** @type {Map<string, any>} */
const sessions = new Map();
/** @type {Map<string, { chunks: Buffer[], ended: boolean }>} */
const audioStreams = new Map();
/** @type {Map<string, number>} */
const recentCallIds = new Map();

function requireApiKey(req, res, next) {
  if (!API_KEY) return next();
  const got = req.header("X-Api-Key") || "";
  if (got !== API_KEY) {
    return res.status(401).json({ error: "unauthorized" });
  }
  return next();
}

function createWavHeader(sampleRate = 24000, channels = 1, bitsPerSample = 16) {
  const header = Buffer.alloc(44);
  const byteRate = sampleRate * channels * (bitsPerSample / 8);
  const blockAlign = channels * (bitsPerSample / 8);
  header.write("RIFF", 0);
  header.writeUInt32LE(0xffffffff, 4);
  header.write("WAVE", 8);
  header.write("fmt ", 12);
  header.writeUInt32LE(16, 16);
  header.writeUInt16LE(1, 20); // PCM
  header.writeUInt16LE(channels, 22);
  header.writeUInt32LE(sampleRate, 24);
  header.writeUInt32LE(byteRate, 28);
  header.writeUInt16LE(blockAlign, 32);
  header.writeUInt16LE(bitsPerSample, 34);
  header.write("data", 36);
  header.writeUInt32LE(0xffffffff, 40);
  return header;
}

function extractDigits(jid) {
  const bare = String(jid || "").split("@")[0].split(":")[0];
  return bare.replace(/\D/g, "");
}

async function resolveCallerDigits(sock, call) {
  const candidates = [call?.from, call?.callCreator, call?.chatId]
    .map((v) => String(v || "").trim())
    .filter(Boolean);

  for (const raw of candidates) {
    if (raw.endsWith("@s.whatsapp.net") || raw.endsWith("@c.us")) {
      const d = extractDigits(raw);
      if (d) return d;
    }
    if (raw.endsWith("@lid") && sock?.signalRepository?.lidMapping?.getPNForLID) {
      const bareLid = `${raw.split("@")[0].split(":")[0]}@lid`;
      for (const lidTry of [bareLid, raw]) {
        try {
          const pn = await sock.signalRepository.lidMapping.getPNForLID(lidTry);
          if (pn) {
            const d = extractDigits(pn);
            if (d) return d;
          }
        } catch {
          // try next
        }
      }
    }
  }
  return extractDigits(candidates[0] || "");
}

async function placeAiVoiceCall(sessionName, phoneDigits, token) {
  const entry = sessions.get(sessionName);
  if (!entry || entry.status !== "WORKING" || !entry.client) {
    throw new Error("Voice WhatsApp session is not connected.");
  }

  console.log(`[voice-bridge] Placing WhatsApp voice call to ${phoneDigits} on session ${sessionName}`);
  let activeCall;
  try {
    activeCall = await entry.client.call(phoneDigits, {
      audioSource: "live",
      durationMs: 15 * 60 * 1000,
    });
  } catch (err) {
    if (String(err?.message || "").includes("already active")) {
      console.warn("[voice-bridge] Resetting stale active call before retrying...");
      entry.client.clearActiveCall?.();
      await new Promise((r) => setTimeout(r, 400));
      activeCall = await entry.client.call(phoneDigits, {
        audioSource: "live",
        durationMs: 15 * 60 * 1000,
      });
    } else {
      throw err;
    }
  }

  const wsBase = BACKEND_BASE_URL.replace(/^http:/, "ws:").replace(/^https:/, "wss:");
  const geminiWsUrl =
    `${wsBase}/api/v1/voice/live/${encodeURIComponent(token)}` + `?turns=${TURN_MODE === "bridge" ? "client" : "gemini"}`;
  let geminiWs = null;
  let wsReady = false;
  let callEnded = false;
  let loggedFirstIn = false;
  let turnAudioChunks = 0;
  let lastAgentAudioAt = 0;
  // After a barge-in the agent's queued voice is dropped; audio still in flight from Gemini for the interrupted
  // answer is dropped too until Gemini confirms the interruption or ends that turn.
  let suppressAgentAudio = false;
  const metrics = new CallMetrics();
  // Bridge mode: this VAD frames each caller turn with activity_start / activity_end and only the turn's audio is
  // sent. Gemini mode: raw audio, Gemini decides (the VAD only observes for the logs).
  const gating = TURN_MODE === "bridge";
  let activityOpen = false; // an activity_start was sent and its activity_end not yet

  const agentSpeaking = () =>
    (activeCall._pcmQueue?.length ?? 0) > 0 || Date.now() - lastAgentAudioAt < AGENT_TAIL_MS;

  const geminiOpen = () => wsReady && geminiWs && geminiWs.readyState === WebSocket.OPEN;
  const sendToGemini = (samples16k) => {
    if (!geminiOpen() || (gating && !activityOpen)) return;
    geminiWs.send(JSON.stringify({ type: "audio", data: floatToPcm16Base64(samples16k) }));
  };
  const sendActivity = (type) => {
    if (!gating || !geminiOpen()) return;
    if (type === "activity_start" && activityOpen) return;
    if (type === "activity_end" && !activityOpen) return;
    geminiWs.send(JSON.stringify({ type }));
    activityOpen = type === "activity_start";
  };

  const pipeline = new CallAudioPipeline({
    config: gating ? vadConfig : { ...vadConfig, mode: "observe" },
    vad: sileroVad,
    sink: sendToGemini,
    agentSpeaking,
    onEvent: (ev) => {
      if (ev.type === "speech_start") {
        metrics.speechStarted();
        // Sent before the turn's first audio (events come before the audio of the same block).
        sendActivity("activity_start");
        if (ev.bargeIn) {
          metrics.bargeIns += 1;
          console.log(`[voice-bridge] [vad] Caller barged in -> agent stops talking`);
          if (gating) {
            suppressAgentAudio = true;
            activeCall.clearPcm?.();
          }
        } else {
          debug(`[voice-bridge] [vad] Caller speech started`);
        }
      } else if (ev.type === "speech_end") {
        metrics.speechEnded(ev.atMs);
        sendActivity("activity_end");
        // Length only, no content: shows in the logs whether a caller's sentence was cut.
        console.log(
          `[voice-bridge] [vad] Caller turn ${(ev.durationMs / 1000).toFixed(1)} s, ended by ${ev.reason === "max_length" ? "the length limit" : "silence"}`,
        );
      } else if (ev.type === "start_rejected") {
        metrics.rejected(ev.agentSpeaking);
      }
    },
  });

  const connectGemini = () => {
    if (callEnded || geminiWs) return;
    console.log(`[voice-bridge] Call connected, opening Gemini Live WS for ${phoneDigits} (vad=${pipeline.mode})`);
    geminiWs = new WebSocket(geminiWsUrl);
    geminiWs.on("message", (raw) => {
      try {
        const msg = JSON.parse(raw.toString());
        if (msg.type === "ready") {
          wsReady = true;
          console.log(`[voice-bridge] Gemini Live ready for ${phoneDigits}`);
        } else if (msg.type === "user_transcript" && msg.text) {
          debug(`[voice-bridge] [T] User transcript: ${msg.text}`);
        } else if (msg.type === "agent_transcript" && msg.text) {
          debug(`[voice-bridge] [T] Agent transcript: ${msg.text}`);
        } else if (msg.type === "audio" && msg.data) {
          if (suppressAgentAudio) return;
          const now = Date.now();
          turnAudioChunks += 1;
          lastAgentAudioAt = now;
          const latency = metrics.agentAudio(now);
          if (latency !== null) {
            console.log(`[voice-bridge] [vad] Reply latency ${latency}ms (caller stopped talking -> agent voice)`);
          }
          activeCall.pushPcm24k?.(Buffer.from(msg.data, "base64"));
        } else if (msg.type === "turn_complete") {
          console.log(`[voice-bridge] [T] Turn complete (chunks=${turnAudioChunks}, qLen=${activeCall._pcmQueue?.length ?? 0})`);
          turnAudioChunks = 0;
          suppressAgentAudio = false;
        } else if (msg.type === "interrupted") {
          console.log(`[voice-bridge] [T] Interrupted -> flushing queue`);
          turnAudioChunks = 0;
          suppressAgentAudio = false;
          activeCall.clearPcm?.();
        }
      } catch {
        // ignore malformed frame
      }
    });
    geminiWs.on("close", () => {
      try {
        activeCall.end();
      } catch {
        // ignore
      }
    });
    geminiWs.on("error", (err) => {
      console.error("[voice-bridge] Gemini WS error:", err?.message || err);
    });
  };

  activeCall.on("connected", connectGemini);
  // Fallback if call is already active before listener attachment
  if (activeCall.state === 3) {
    connectGemini();
  }

  activeCall.on("audio", (pcmFloat32) => {
    if (!geminiWs && !callEnded) connectGemini();
    if (!loggedFirstIn) {
      loggedFirstIn = true;
      console.log(`[voice-bridge] [T] First caller audio frame: len=${pcmFloat32.length}, rate=${activeCall._playbackSampleRate}, ch=${activeCall._playbackChannels}`);
    }
    // WhatsApp may negotiate stereo or 48 kHz; the VAD and Gemini both work on 16 kHz mono.
    const mono = downmix(pcmFloat32, activeCall._playbackChannels || 1);
    pipeline.push(resampleLinear(mono, activeCall._playbackSampleRate || 16000, 16000));
  });

  const cleanup = () => {
    if (callEnded) return;
    callEnded = true;
    pipeline.close();
    console.log(`[voice-bridge] [vad] Call summary for ${phoneDigits}: ${JSON.stringify(metrics.summary())}`);
    activeCall.clearPcm?.();
    try {
      if (geminiWs && (geminiWs.readyState === WebSocket.OPEN || geminiWs.readyState === WebSocket.CONNECTING)) {
        geminiWs.close();
      }
    } catch {
      // ignore
    }
  };

  activeCall.on("ended", cleanup);

  return { callId: activeCall.callId };
}

async function handleIncomingOffer(sessionName, call, sock) {
  const callId = String(call?.id || "");
  const now = Date.now();
  if (callId) {
    const seenAt = recentCallIds.get(callId);
    if (seenAt && now - seenAt < 60_000) return;
    recentCallIds.set(callId, now);
    for (const [k, ts] of recentCallIds) {
      if (now - ts > 60_000) recentCallIds.delete(k);
    }
  }
  const digits = await resolveCallerDigits(sock, call);
  console.log(`[voice-bridge] Incoming WhatsApp call from ${call.from} (${digits}) on ${sessionName}`);
  try {
    await sock.rejectCall(call.id, call.from);
  } catch (err) {
    console.warn("[voice-bridge] rejectCall failed:", err?.message || err);
  }
  if (!digits) return;

  try {
    const headers = { "Content-Type": "application/json", "X-Api-Key": API_KEY };
    if (WEBHOOK_TOKEN) headers["X-Nexus-Webhook-Token"] = WEBHOOK_TOKEN;
    const resp = await fetch(`${BACKEND_BASE_URL}/api/v1/webhooks/whatsapp/voice-call`, {
      method: "POST",
      headers,
      body: JSON.stringify({
        session: sessionName,
        from: digits,
        call_id: call.id,
      }),
    });
    if (!resp.ok) {
      console.error("[voice-bridge] Backend voice-call webhook returned", resp.status);
      return;
    }
    const data = await resp.json();
    if (!data?.token) return;
    // Companion devices (WhatsApp Desktop / Web, e.g. ":67@lid") take slightly longer to clear rejected calls
    const isCompanionDevice = String(call?.from || "").includes(":");
    const callbackDelayMs = isCompanionDevice ? 2200 : 1200;
    setTimeout(() => {
      placeAiVoiceCall(sessionName, digits, data.token).catch((err) => {
        console.error("[voice-bridge] Auto-callback failed:", err?.message || err);
      });
    }, callbackDelayMs);
  } catch (err) {
    console.error("[voice-bridge] Error handling incoming offer:", err?.message || err);
  }
}

function startSession(sessionName) {
  const existing = sessions.get(sessionName);
  if (existing && (existing.status === "STARTING" || existing.status === "SCAN_QR_CODE" || existing.status === "WORKING")) {
    return existing;
  }

  const authDir = path.join(SESSIONS_ROOT, sessionName);
  fs.mkdirSync(authDir, { recursive: true });

  const entry = {
    name: sessionName,
    status: "STARTING",
    qrDataUrl: null,
    me: null,
    client: null,
    lastError: null,
  };
  sessions.set(sessionName, entry);

  const client = new VoipClient({
    authDir,
    onQr: async (qrText) => {
      try {
        entry.qrDataUrl = await QRCode.toDataURL(qrText, { width: 360, margin: 2 });
        entry.status = "SCAN_QR_CODE";
      } catch (err) {
        console.error("[voice-bridge] QR render error:", err);
      }
    },
    onOpen: (user) => {
      entry.status = "WORKING";
      entry.qrDataUrl = null;
      const digits = extractDigits(user?.id);
      entry.me = {
        id: digits ? `${digits}@c.us` : user?.id || null,
        pushName: user?.name || null,
      };
      console.log(`[voice-bridge] Session ${sessionName} connected as ${entry.me.id}`);
    },
    onCallOffer: (call, sock) => {
      void handleIncomingOffer(sessionName, call, sock);
    },
  });
  entry.client = client;

  client
    .connect()
    .then(() => {
      const sock = client.getSocket?.();
      if (sock?.user && entry.status !== "WORKING") {
        entry.status = "WORKING";
        entry.qrDataUrl = null;
        const digits = extractDigits(sock.user.id);
        entry.me = {
          id: digits ? `${digits}@c.us` : sock.user.id,
          pushName: sock.user.name || null,
        };
      }
    })
    .catch((err) => {
      entry.status = "FAILED";
      entry.lastError = err?.message || String(err);
      console.error(`[voice-bridge] Session ${sessionName} failed:`, entry.lastError);
    });

  return entry;
}

// Internal streaming WAV endpoint consumed by ffmpeg in baileys-caller AudioFeeder
app.get("/internal/audio/:callKey", (req, res) => {
  const streamState = audioStreams.get(req.params.callKey);
  if (!streamState) {
    return res.status(404).end();
  }
  res.writeHead(200, {
    "Content-Type": "audio/wav",
    "Cache-Control": "no-cache",
    Connection: "keep-alive",
  });
  res.write(createWavHeader(24000, 1, 16));

  const SILENCE_20MS = Buffer.alloc(960); // 24000 Hz * 0.02s * 2 bytes
  const timer = setInterval(() => {
    if (streamState.ended || res.destroyed) {
      clearInterval(timer);
      if (!res.destroyed) res.end();
      return;
    }
    if (streamState.chunks.length > 0) {
      while (streamState.chunks.length > 0) {
        const buf = streamState.chunks.shift();
        if (buf && buf.length > 0) res.write(buf);
      }
    } else {
      res.write(SILENCE_20MS);
    }
  }, 20);

  req.on("close", () => clearInterval(timer));
});

app.get("/health", (_req, res) => {
  res.json({ ok: true });
});

app.post("/api/sessions", requireApiKey, (req, res) => {
  const name = String(req.body?.name || "").trim();
  if (!name) return res.status(400).json({ error: "missing_name" });
  const entry = startSession(name);
  return res.json({ name: entry.name, status: entry.status, me: entry.me });
});

app.get("/api/sessions/:name", requireApiKey, (req, res) => {
  const entry = sessions.get(req.params.name);
  if (!entry) return res.status(404).json({ error: "not_found" });
  return res.json({
    name: entry.name,
    status: entry.status,
    me: entry.me,
    error: entry.lastError,
  });
});

app.get("/api/sessions/:name/qr", requireApiKey, (req, res) => {
  const entry = sessions.get(req.params.name);
  if (!entry) return res.status(404).json({ error: "not_found" });
  if (!entry.qrDataUrl) return res.status(404).json({ error: "qr_not_ready" });
  return res.json({ value: entry.qrDataUrl });
});

app.delete("/api/sessions/:name", requireApiKey, (req, res) => {
  const name = req.params.name;
  const entry = sessions.get(name);
  if (entry?.client) {
    try {
      entry.client.clearActiveCall?.();
    } catch {
      // ignore
    }
    try {
      entry.client.disconnect();
    } catch {
      // ignore
    }
  }
  sessions.delete(name);
  recentCallIds.clear();
  const authDir = path.join(SESSIONS_ROOT, name);
  if (fs.existsSync(authDir)) {
    fs.rmSync(authDir, { recursive: true, force: true });
  }
  return res.json({ ok: true });
});

app.post("/api/sessions/:name/call", requireApiKey, async (req, res) => {
  const phone = extractDigits(req.body?.phone || "");
  const token = String(req.body?.token || "").trim();
  if (!phone || !token) return res.status(400).json({ error: "missing_phone_or_token" });
  try {
    const result = await placeAiVoiceCall(req.params.name, phone, token);
    return res.json({ ok: true, ...result });
  } catch (err) {
    return res.status(409).json({ error: err?.message || "call_failed" });
  }
});

// Auto-restore existing sessions on boot
for (const dir of fs.readdirSync(SESSIONS_ROOT, { withFileTypes: true })) {
  if (dir.isDirectory() && fs.existsSync(path.join(SESSIONS_ROOT, dir.name, "creds.json"))) {
    console.log(`[voice-bridge] Restoring session ${dir.name}`);
    startSession(dir.name);
  }
}

app.listen(PORT, "0.0.0.0", () => {
  console.log(`[voice-bridge] Listening on port ${PORT}`);
});
