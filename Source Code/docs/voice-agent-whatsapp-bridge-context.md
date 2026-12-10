# WhatsApp voice agent: how the call path works (context for debugging and alternatives)

Written 2026-12-09 from the code on branch `feat/voice-vad` and from what we saw in local and server logs.
Purpose: give enough context to judge whether the unreliable calls (delay, silence, calls that drop or never connect)
come from the WhatsApp bridge, and to search for fixes or a more reliable replacement.

---

## 1. Summary

- We do **not** use the official WhatsApp Business API for voice. A normal WhatsApp number is linked as a
  **companion device** ("Linked Devices", like WhatsApp Web) and driven by unofficial libraries:
  **Baileys** for the WhatsApp protocol and **baileys-caller** for the calls themselves.
- `baileys-caller` runs **WhatsApp Web's own VoIP engine** (a 9.8 MB `whatsapp.wasm` taken from WhatsApp Web) inside
  Node.js, and tunnels the call's UDP traffic to WhatsApp's relay servers through **WebRTC data channels**
  (`@roamhq/wrtc`, a native libwebrtc binding).
- **It can only make calls; it cannot answer them.** When someone calls the agent, the bridge **rejects** the call and
  **calls the person back** about 1–2 s later. Every "incoming" call is really two calls.
- The caller's audio goes to the backend, which proxies it to **Gemini Live** (`gemini-3.8-live`, native audio). The
  agent's voice comes back the same way and is injected into the WhatsApp call.
- All the call-related code is a one-person GitHub project (`baileys-caller`, version 0.1.0, not on npm), pinned to
  one commit and patched by us at install time. It lags behind WhatsApp Web: when WhatsApp changes its web VoIP stack
  or call signalling, it can break without warning.

## 2. The route of a call

```
Caller's phone (WhatsApp)
   │  1. calls the agent's number
   ▼
WhatsApp servers ──(call "offer" stanza over the WhatsApp Web socket)──► voice-bridge (Node 22, Docker)
                                                                          │ Baileys 7.1.1 receives the offer
                                                                          │ 2. rejectCall(offer)
                                                                          │ 3. POST /api/v1/webhooks/whatsapp/voice-call
                                                                          ▼
                                                                        backend (FastAPI) → returns a 1-hour JWT
                                                                          │
                                       4. after 1.2 s (2.2 s if the caller │ is on WhatsApp Desktop/Web)
                                          voice-bridge CALLS BACK ◄───────┘ baileys-caller VoipClient.call()
   ┌──────────────────────────────────────────────────────────────────────┘
   │  call signalling: Baileys stanzas (offer / accept / terminate …)
   │  media: Opus RTP made by whatsapp.wasm  ⇄  WebRTC data channels (@roamhq/wrtc)  ⇄  WhatsApp relay servers
   ▼                                                                       (UDP 3478/3480, DTLS, ICE)
Caller's phone rings, caller answers
   │
   │  caller audio:  WASM decodes Opus → Float32 16 kHz mono, 320-sample (20 ms) chunks → voice-bridge
   ▼
voice-bridge ── WebSocket ──► backend /api/v1/voice/live/{token}?turns=gemini|client ── WebSocket ──► Gemini Live
   (base64 PCM16 16 kHz)            (Python `websockets`, one Gemini session per call)          (v1beta BidiGenerateContent)
   ◄──────────────────────────────── agent audio: PCM16 24 kHz, base64 ◄──────────────────────────────┘
   │  resampled 24 kHz → 16 kHz in our patch, queued in 20 ms chunks (queue capped at 1500 chunks ≈ 30 s)
   ▼
whatsapp.wasm encodes Opus → relay → caller hears the agent
```

Outbound calls (the agent calls a lead first) use the same path from step 4, triggered by the backend through
`POST /api/sessions/{name}/call` on voice-bridge.

## 3. The components, one by one

### 3.1 WhatsApp side

| Item | Details |
|---|---|
| Account type | A normal WhatsApp or WhatsApp Business **app** number, linked as a companion device by scanning a QR code (Linked Devices). Not the WhatsApp Business Platform / Cloud API. |
| Addressing | WhatsApp now identifies many users by **LID** (`<id>@lid`, e.g. `149937358696701:76@lid`) instead of the phone number. The `:76` part is the caller's device (phone, Desktop, Web). The bridge has to map a LID to a phone number to call back (`sock.signalRepository.lidMapping.getPNForLID`). |
| Session storage | Baileys multi-file auth state (`creds.json` + keys) in a Docker volume (`/app/sessions/<session>`). If WhatsApp logs the device out (we saw **401 logged out**), the volume is useless and the number has to be linked again. |
| Calls a companion device can do | WhatsApp Web/Desktop can make and take calls, but `baileys-caller` only implements **outgoing** 1:1 voice calls. |

### 3.2 Baileys: WhatsApp Web protocol

| Item | Value |
|---|---|
| Package | `@whiskeysockets/baileys` **7.1.1** (exact pin in `package-lock.json`) |
| What it does | Unofficial TypeScript client for the WhatsApp Web multi-device protocol: a WebSocket to WhatsApp's servers, Noise handshake, Signal end-to-end encryption, protobuf messages. Here it does the login (QR), keeps the connection alive, receives call offers (`ev.on("call")`, `status: "offer"`), rejects them (`sock.rejectCall`) and carries the call-signalling stanzas for baileys-caller. |
| Key dependencies | `libsignal` 7.0.1, `protobufjs` 7.6.6, `pino` 9.14.0, `@hapi/boom` 9.1.4 |
| Repo | https://github.com/WhiskeySockets/Baileys |
| Notes | Baileys itself does not carry call **media**. Version 7.x added the LID↔phone-number mapping store; with older versions the callback often failed because the caller's number was unknown. |

### 3.3 baileys-caller: the calls

| Item | Value |
|---|---|
| Package | `baileys-caller` **0.1.0**, author "ShellTear", **not on npm**, installed from git: `github.com/SheIITear/baileys-caller` at commit **`36c6e0a03d7d80723b4f203a45d4cb9e1a4b86f6`** (pinned) |
| Its own status (README) | ✅ outbound 1:1 voice calls, ✅ receive remote audio as Float32, ✅ mute / hang up. ❌ **inbound calls**, ❌ group calls, ❌ video |
| Peer dependency | `@whiskeysockets/baileys ^7.0.0-rc11` |
| Main parts (`dist/`) | `index.mjs`: `VoipClient` (connect, call, events) and `ActiveCall`. `signaling.mjs`: call stanzas over Baileys. `relay-transport.mjs`: media transport. `wasm-engine.mjs`: the VoIP engine. `audio-feeder.mjs`: plays files through ffmpeg. `worker-bootstrap.mjs`. |
| VoIP engine | `assets/wasm/whatsapp.wasm` (9,819,554 bytes) + `loader.js` + `worker-modules.js`, **copied from WhatsApp Web** at some date (the version of WhatsApp Web it came from is not recorded). Loaded inside a Node `vm.Context`, with a **20-thread `worker_threads` pool** imitating the browser's pthreads. It does Opus encode/decode, jitter buffer, call state machine. `VOIP_READY_TIMEOUT_MS` = 15 s. |
| Media transport | `RelayRtcTransport`: "tunnels UDP traffic to WhatsApp's edge relay servers via WebRTC data channels", "pre-negotiated SCTP, custom DTLS fingerprint, ICE restart on idle". Relay addresses, tokens and auth tokens come from WhatsApp in the call signalling. Ports 3478 / 3480. Connection timeout 20 s; ICE restart after 10 s idle; RTT poll every 1 s; 256 KB buffer. **IPv6 disabled by default.** |
| WebRTC | `@roamhq/wrtc` **0.10.0** (prebuilt native libwebrtc for Node; linux x64 and arm64) |
| Login / reconnect | Retries only the **515 "restart required"** error **before** the session first opens (up to 5 times). **After the session is open there is no reconnect logic**: if the WhatsApp socket drops later, the bridge stays dead until it is restarted. Baileys' logger is set to **silent**, so Baileys errors don't show in our logs. |
| Environment knobs | `CALL_RELAY_PORT_MODE` (`original` default, or `web`), `CALL_DISABLE_IPV6` (default on), `CALL_WASM_AB_PROPS_JSON` (WhatsApp A/B flags passed to the WASM), `CALL_DUMP_RELAY_PACKETS_PATH` (dump relay packets to a file, for debugging) |

### 3.4 Our patches to baileys-caller

`voice-bridge/scripts/patch-baileys-caller.mjs` runs at `npm install` (postinstall) and edits
`node_modules/baileys-caller/dist/*.mjs` by text search-and-replace. If the upstream code changes, the patch fails
the build. It:

0. Adds a **live audio input** to `ActiveCall`: `pushPcm24k(buffer)` resamples Gemini's 24 kHz PCM16 to the call's
   capture rate (16 kHz), cuts it into 20 ms chunks and queues them (`_pcmQueue`, cap 1500 chunks ≈ 30 s);
   `clearPcm()` empties it (used for barge-in).
1. Forwards the QR code to our server (`onQr`).
2. Exposes `getSocket()` and wires the Baileys `call` offer event to `onCallOffer` (needed for the reject + callback).
3. Clears the internal "active call" when a call ends. Without it the next call failed with "A call is already
   active". We still see `Resetting stale active call before retrying...` in logs, so this is not fully solved.
3b. Logs the playback and capture audio formats (`WASM PlaybackInit` / `CaptureInit`: 16 kHz, mono, 320 frames per chunk).
4. Adds the zero-latency `"live"` audio source (no ffmpeg), and `clearActiveCall()`.
5. Patches `wasm-engine.mjs` so a disconnect/reconnect clears the engine's static global callback listeners.

### 3.5 voice-bridge: our Node service

| Item | Value |
|---|---|
| Runtime | Docker `node:22-slim` + `ffmpeg`, `git`, `python3`, `make`, `g++` (to build native modules). Installed with `npm ci` from `package-lock.json`, so every build has the same versions. |
| Other packages | `express` 4.22.3 (HTTP API), `ws` 8.23.1 (WebSocket to the backend), `qrcode` 1.5.4, `@jitsi/rnnoise-wasm` 0.2.1 (noise suppression), `onnxruntime-node` 1.31.1 + Silero VAD v5.1.2 model (voice activity detection) |
| HTTP API (port 3006, `X-Api-Key`) | `POST /api/sessions` (start a session and its QR code), `GET /api/sessions/:name` (status), `GET /api/sessions/:name/qr`, `DELETE /api/sessions/:name` (log out and delete), `POST /api/sessions/:name/call` (`{phone, token}`: outbound call), `GET /health` |
| Incoming call | On an offer: ignore duplicates of the same call id for 60 s → resolve LID → phone number → `rejectCall` → ask the backend for a token → **call back after 1.2 s** (2.2 s if the caller's device id has `:`, i.e. WhatsApp Desktop/Web, which takes longer to clear the rejected call). |
| One call at a time | `baileys-caller` supports one active call per linked number. A second caller while a call is running is rejected and its callback fails. |
| Audio in | WASM gives Float32 frames (16 kHz mono, 320 samples). We downmix and resample if needed, then (VAD) denoise and send base64 PCM16 16 kHz to the backend. |
| Audio out | Gemini 24 kHz PCM16 → `pushPcm24k` → queue → WASM. Barge-in empties the queue. |
| Turn detection | `VOICE_TURN_MODE=gemini`: raw audio, Gemini's own voice-activity detection decides when the caller finished. `VOICE_TURN_MODE=bridge`: our VAD (RNNoise + Silero + a turn state machine) decides, and tells Gemini with `activity_start` / `activity_end`. See `voice-bridge/README.md`. |
| Logs to look at | `Incoming WhatsApp call…`, `Placing WhatsApp voice call…`, `Resetting stale active call…`, `WASM PlaybackInit/CaptureInit`, `Call connected, opening Gemini Live WS`, `Gemini Live ready`, `[T] Turn complete`, `[vad] Reply latency Xms`, `[vad] Caller turn X s`, `[vad] Call summary` |

### 3.6 Backend: token and Gemini proxy

| Item | Details |
|---|---|
| Stack | Python 3.12, FastAPI, `websockets` (client to Gemini) |
| `POST /api/v1/webhooks/whatsapp/voice-call` | Called by voice-bridge for each incoming call. Checks the API key, finds the tenant by the session name (`channel_connections`, channel `whatsapp_voice`), finds the lead by phone number, returns a **JWT valid 1 hour**. |
| `WS /api/v1/voice/live/{token}?turns=gemini\|client` | Opens one Gemini Live session per call and relays both ways. Client → Gemini: `audio`, `text`, `activity_start` / `activity_end`. Gemini → client: `ready`, `audio`, `user_transcript`, `agent_transcript`, `turn_complete`, `interrupted`. |
| Gemini setup | Model **`models/gemini-3.8-live`**, endpoint `wss://generativelanguage.googleapis.com/ws/google.ai.generativelanguage.v1beta.GenerativeService.BidiGenerateContent`, response modality AUDIO, voice **Aoede**, `languageCode` = business language (`ar-EG`), input and output transcription on, system prompt built from the business settings. Greeting is triggered by a text turn right after setup. |
| Gemini voice-activity detection | `turns=gemini`: start sensitivity LOW, end sensitivity LOW, prefix padding 500 ms, silence 800 ms (env `VOICE_LIVE_*`). `turns=client`: disabled, the bridge sends activity signals. |
| Gemini API key | The tenant's key from its LLM provider settings (or the server's `LLM_API_KEY` when it points to Google). |
| Known Gemini errors seen | `1011 (internal error) The service is currently unavailable` (the call then ends). Open forum reports for `gemini-3.8-live`: it invents words ("¿Qué?") from background noise at HIGH start sensitivity (Google confirmed it, no fix yet). |

### 3.7 Hosting

| Item | Details |
|---|---|
| Production | Oracle Cloud VPS, **ARM64 (aarch64)**, Docker Compose (`docker-compose.prod.yml`), services `api`, `worker`, `web`, `db` (Postgres 16), `redis`, `voice-bridge`. voice-bridge image is built on the server (`nexus-voice-bridge:<tag>`). |
| Development | Windows 11, Docker Desktop (x64), `docker-compose.prod.yml` + `docker-compose.local.yml`. |
| Network needs of the bridge | Outbound TCP 443 to WhatsApp (Baileys WebSocket), outbound **UDP** to WhatsApp relays (WebRTC; ports 3478/3480), outbound 443 to Google (through the backend). The container is on Docker's bridge network (NAT). |
| Same WASM on ARM64 | `whatsapp.wasm` is platform-neutral; `@roamhq/wrtc` and `onnxruntime-node` ship ARM64 binaries. CPU per call: the WASM engine (20 worker threads) + WebRTC + (bridge VAD mode) RNNoise and Silero. |

## 4. Where delay and dropped calls can come from

Rough per-step delay budget, from our logs and tests:

| Step | Typical | Notes |
|---|---|---|
| Call → offer reaches the bridge | < 1 s | Over the Baileys WebSocket |
| Reject + backend token | ~0.1–0.3 s | |
| Wait before the callback | 1.2 s / 2.2 s | Fixed delay so WhatsApp clears the rejected call |
| Callback rings until answered | the caller's speed | |
| Relay / WebRTC connect | up to 20 s timeout | If ICE or the data channel to the relay fails, the call never gets audio |
| Gemini session open | ~0.5–1.5 s | `Gemini Live ready` in logs; greeting follows |
| Caller stops talking → agent voice | 1.1–2 s measured | Turn detection (0.8 s of silence) + Gemini answer time. Earlier, before the VAD work, 5–15 s on noisy calls. |
| Agent audio playout | 20 ms chunks | Queue can grow if Gemini sends faster than real time |

Things we have actually seen:

1. **Calls that work locally but loop on the server:** two of our agent numbers (one local, one on the server)
   called each other. Each rejected the other's call and called back, forever. There is no loop guard.
2. **"Resetting stale active call"**: after a call ends badly, the library still thinks a call is active; the next
   call needs a reset (patch 3 does not cover every case).
3. **The same offer arriving several times** (three `Incoming WhatsApp call` lines for one call, with three
   `Placing … call` lines): duplicates with different ids get past the 60 s duplicate filter.
4. **401 logged out**: WhatsApp dropped the linked device; the number had to be linked again. No automatic recovery
   or alert.
5. **No reconnect after the socket drops** (see 3.3): a network blip leaves the agent offline until a restart.
6. **Gemini `1011 service unavailable`** mid-call: the call ends.
7. Calls from **WhatsApp Desktop/Web** misbehave more (the callback needs the longer 2.2 s delay; the Desktop client
   is slower to clear a rejected call).
8. **Unpinned dependencies** (fixed now): earlier builds pulled whatever Baileys / baileys-caller was newest,
   so the server and local machine could differ.
9. Noise-related delay (fixed by the VAD / Gemini tuning work on `feat/voice-vad`, being tested on phones).

## 5. How to tell if the bridge is the culprit

- Compare timestamps in `docker logs voice-bridge` for one call: offer → `Placing` → `WASM CaptureInit` → `Call
  connected` → `Gemini Live ready` → first `[T] Turn complete`. A long gap before `Call connected` is the WhatsApp
  call / relay side; a long gap after it is Gemini or turn detection.
- `CALL_DUMP_RELAY_PACKETS_PATH=/app/sessions/relay.log` makes `baileys-caller` write relay packet activity; check
  `receivedPackets` going to zero (relay / ICE problem) versus audio still flowing.
- Try `CALL_RELAY_PORT_MODE=web` (uses the WhatsApp Web client's relay port) and `CALL_DISABLE_IPV6=0` on the server.
- Turn the Baileys logger back on (it is `silent` in `baileys-caller`'s `connect()`), to see disconnects and stream
  errors.
- Watch CPU on the ARM64 VPS during a call (`docker stats`): the WASM engine uses 20 threads.
- Make the same call from the server and from a local machine (with **different** agent numbers and no cross-calling)
  to separate network or VPS problems from library problems.

## 6. Alternatives worth researching

Check each one's current state; these change quickly.

1. **Official WhatsApp Business Calling API (Meta Cloud API, "WhatsApp Business Calling").** Meta's own voice calling
   for business numbers: users can call the business and the business can call users (with permission), with media
   over WebRTC (and SIP through partners). Official, so no linked-device hacks, no reject-and-callback, and no ban
   risk. Needs a WhatsApp Business Account on the Cloud API, a verified business, a number moved to the platform (it
   can't stay in the WhatsApp app), and per-minute pricing; check which countries (Egypt) are enabled.
   - Search: "WhatsApp Business Calling API", "WhatsApp Cloud API voice calling webhook WebRTC", "WhatsApp calling SIP".
2. **Voice-agent frameworks that already connect to the official Calling API:** check **Pipecat** (has worked on a
   WhatsApp calling transport), **LiveKit** (SIP / telephony; check WhatsApp support), and BSPs/CPaaS that resell
   WhatsApp calling (Twilio, Vonage, Infobip, 360dialog, Gupshup). They handle the WebRTC/SIP media and you plug in
   Gemini Live.
   - Search: "Pipecat WhatsApp transport", "LiveKit WhatsApp calling SIP", "Twilio WhatsApp business calling".
3. **Keep the unofficial route but harden it:**
   - newer `baileys-caller` commits or forks (inbound call support would remove the reject + callback);
   - a newer `whatsapp.wasm` from current WhatsApp Web;
   - an auto-reconnect and logged-out alert around Baileys;
   - a loop guard (never auto-callback a number that is itself an agent, or one called back in the last N seconds);
   - one bridge per number with a health check.
   - Search: "baileys voip", "baileys-caller", "whatsapp web voip wasm node", "Baileys call offer rejectCall LID".
4. **Plain phone calls instead of WhatsApp calls** (Twilio / Vonage / a local Egyptian SIP trunk + Gemini Live or
   Pipecat). This is the most reliable media path, but it costs money per minute, and the leads see a phone number,
   not WhatsApp.

Risk to keep in mind: running a normal WhatsApp account through an unofficial client is against WhatsApp's terms and
the number can be banned. The official Calling API avoids that.

## 7. Where things are in the repo

| Path | What |
|---|---|
| `voice-bridge/server.mjs` | Sessions, incoming offer → reject → callback, call ↔ Gemini audio bridge |
| `voice-bridge/scripts/patch-baileys-caller.mjs` | Our install-time patches to baileys-caller |
| `voice-bridge/audio/` | Noise suppression, VAD, turn detection, metrics |
| `voice-bridge/package.json`, `package-lock.json` | Exact versions |
| `voice-bridge/Dockerfile` | Image (node:22-slim + build tools) |
| `backend/app/api/voice.py` | Token, `/voice/live` WebSocket proxy, Gemini setup |
| `backend/app/api/webhooks_whatsapp.py` (`/voice-call`) | Token for an incoming call |
| `docker-compose.prod.yml` | Server deployment (`voice-bridge` service, sessions volume) |
