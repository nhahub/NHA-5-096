# Plan: WhatsApp Voice Agent on real WhatsApp Web (headless Chrome)

Status: **plan only, nothing implemented.** Scope: local only; the server is not touched.

## 1. Goal and non-goals

**Goal:** when a lead calls the owner's WhatsApp number, the AI voice agent **answers the call directly** (no reject + call
back), with low delay and no stutter. The call is carried by WhatsApp's own Web client running in a real Chrome on our
server, instead of Baileys + `baileys-caller`.

**Non-goals (explicitly not touched):**
- **WAHA and the text agent.** No change to `waha` service, `app/adapters/channels/waha.py`, the WAHA webhook, or texting.
- The Gemini Live endpoint `/api/v1/voice/live/{token}` and the voice prompt.
- The frontend. The Channels page keeps its "Link WhatsApp (Voice Agent)" QR card as it is.
- `docs/CONTRACTS.md`. The voice sidecar's HTTP API is internal and not in the contracts; we keep it identical, so no
  contract change is needed.
- `deploy/` and the server. Production rollout is a later, separate step.

## 2. Key design decision: keep the sidecar's HTTP API identical

The backend talks to the voice sidecar only through these calls (all in `app/adapters/channels/voice_bridge.py`,
`app/api/channels.py`, `app/api/webhooks_whatsapp.py`):

| Direction | Call | Used for |
|---|---|---|
| backend → sidecar | `POST /api/sessions {name}` | start / restart a session |
| backend → sidecar | `GET /api/sessions/:name` → `{name, status, me, error}` | status: `STARTING`, `SCAN_QR_CODE`, `WORKING`, `FAILED`, `STOPPED` |
| backend → sidecar | `GET /api/sessions/:name/qr` → `{value: dataURL}` | QR image for the Channels page |
| backend → sidecar | `DELETE /api/sessions/:name` | disconnect (logs out and deletes the session) |
| backend → sidecar | `POST /api/sessions/:name/call {phone, token}` | outbound call (unused by any code path today) |
| sidecar → backend | `POST /api/v1/webhooks/whatsapp/voice-call {session, from, call_id}` + `X-Api-Key` → `{token, lead_id}` | ask for a Gemini Live token for this caller |
| sidecar → backend | WebSocket `/api/v1/voice/live/{token}` | the conversation: send `{"type":"audio","data":<PCM16 16 kHz b64>}`; receive `ready`, `audio` (PCM16 **24 kHz** b64), `user_transcript`, `agent_transcript`, `turn_complete`, `interrupted`, `error` |

The new service implements **exactly this API**, with the same session names (`voice_<tenant>`), the same statuses and
the same webhook. Result: **the backend needs no code change**; only `VOICE_BRIDGE_BASE_URL` points to the new service.
This is what makes the swap small and safe.

## 3. Architecture of the new service (`voice-web/`)

New top-level folder `voice-web/` (Node 22), next to `voice-bridge/`, which stays in the repo untouched.

```
lead's phone ──call──► WhatsApp servers ──► Chrome (WhatsApp Web, logged in by QR)
                                              │  WhatsApp's own calling code + Chrome's WebRTC/audio engine
                                              ▼
                              PulseAudio virtual speaker / virtual mic (per session)
                                              │  raw PCM
                                              ▼
                              voice-web Node service ──WS──► backend /voice/live/{token} ──► Gemini Live
```

### 3.1 Browser
- **Google Chrome stable** (not bare Chromium): it is a browser WhatsApp Web officially supports, with all codecs.
- Run **headed under Xvfb** (a virtual screen) rather than `--headless`. Headless Chrome identifies itself as
  `HeadlessChrome` and lacks some media features; headed-in-Xvfb is indistinguishable from a normal desktop Chrome.
- One Chrome **per connected number** (per tenant session), with its own persistent profile directory
  `/app/sessions/<name>/chrome-profile` on a volume, so the phone stays linked across restarts.
- Flags: `--lang=en-US` (stable button labels), `--use-fake-ui-for-media-stream` (auto-allow the microphone),
  `--autoplay-policy=no-user-gesture-required`, `--disable-background-timer-throttling`,
  `--disable-renderer-backgrounding`, `--disable-backgrounding-occluded-windows` (a background tab must not slow audio).

### 3.2 Driving WhatsApp Web: `whatsapp-web.js` + our own call code
- Use **whatsapp-web.js** (the library WAHA's `WEBJS` engine is built on) only for the session lifecycle:
  QR string, `authenticated`, `ready`, `disconnected`/logged-out events, and the **`call` event**, which gives the
  caller's id (`from`), call id, and `isVideo` from WhatsApp's internal state — far more reliable than scraping the
  screen for the number.
- Pin an exact version. It uses Puppeteer; we point it at Google Chrome (`executablePath`) with `headless: false`.
- We never send messages from this session; texting stays on WAHA.
- **Answering:** on the `call` event we click WhatsApp Web's own **Accept** button through Puppeteer (`client.pupPage`).
  Selectors are found by accessible role/label (`button[aria-label="Accept"]` etc.) with a small ordered list of
  fallbacks, kept in one file (`selectors.mjs`) so a WhatsApp UI change is a one-file fix.
  If whatsapp-web.js exposes an internal accept function in the pinned version, prefer it and keep the click as fallback.
- Video calls: declined (`call.reject()`), as today's bridge cannot do video either.

### 3.3 Audio in and out: PulseAudio per session
WhatsApp Web's calling engine plays the caller's voice through the normal browser audio output and reads the
"microphone" through `getUserMedia`. We give each Chrome its own virtual devices instead of touching WhatsApp's code:

- A PulseAudio server runs in the container. For session `X` we create:
  - a null sink `spk_X` (Chrome's speaker) → we record its monitor: **caller → us**;
  - a null sink `mic_X` whose monitor is exposed as source `micsrc_X` (Chrome's microphone) → we play into it:
    **agent → caller**.
- Chrome `X` is started with `PULSE_SINK=spk_X` and `PULSE_SOURCE=micsrc_X`, so sessions never hear each other.
- Capture: `parec --device=spk_X.monitor --format=s16le --rate=16000 --channels=1 --latency-msec=20` → 20 ms chunks
  → base64 → `{"type":"audio"}` to the backend WS (PulseAudio does the resampling).
- Playback: Gemini's 24 kHz PCM → `pacat --device=mic_X --format=s16le --rate=24000 --channels=1 --latency-msec=40`.
  On `interrupted`, kill and restart the `pacat` writer (drops queued agent audio instantly, same as `clearPcm` today).
- Why PulseAudio rather than JavaScript hooks in the page: it does not depend on how WhatsApp's code handles audio
  internally, so a WhatsApp Web update cannot break the audio path. Extra delay is about 20–40 ms.
- Mic processing: WhatsApp requests echo cancellation / noise suppression on the mic. Our "mic" is clean TTS, so this is
  harmless; if the spike shows it degrades the agent's voice, an init script disables those constraints.

### 3.4 Call flow (inbound)
1. `call` event (audio, 1:1) → resolve caller digits (`from` may be `@c.us` or `@lid`; whatsapp-web.js
   `getContactLidAndPhone` / contact lookup resolves the phone number) → dedupe by call id (60 s, as today).
2. `POST /api/v1/webhooks/whatsapp/voice-call` → `{token}`. If the backend refuses (unknown session, error), **do not
   answer**; the call keeps ringing on the owner's phone (the human can take it).
3. Open the Gemini Live WS **before** answering and wait for `ready` (≤ 5 s), so the agent can greet immediately.
4. Click **Accept**. Start `parec`/`pacat`. Gemini greets.
5. Bridge audio both ways until: the caller hangs up (call-ended UI / whatsapp-web.js event), the WS closes, or the
   15 min cap. Then hang up from our side (click **End call** if still active), stop `parec`/`pacat`, close the WS.
6. Logs per call (no transcripts at INFO, per CLAUDE.md rule 9): call id, answered-in ms, duration, end reason,
   time-to-first-agent-audio.

The owner's phone also rings; whichever device answers first takes the call. We answer within ~1–2 s.

### 3.5 Session lifecycle (same API as today)
- `POST /api/sessions` → spawn Pulse devices + Chrome + whatsapp-web.js client → `STARTING`.
- whatsapp-web.js `qr` → render data URL with `qrcode` (already used) → `SCAN_QR_CODE` (QR refreshes about every 20 s;
  the Channels page already polls).
- `ready` → `WORKING`, `me = {id: "<digits>@c.us", pushName}`.
- logged out / crash → `FAILED` with `error`; the backend's next poll restarts it (existing behaviour).
- **New (fixes known gaps of the old bridge):** automatic reconnect with back-off if Chrome crashes or the page
  disconnects without a logout; a watchdog that restarts a Chrome that stops responding; a lock-file cleanup
  (`SingletonLock`) on start so a restarted container can reopen the profile.
- On boot, restore every session folder that has a profile (as today).
- `DELETE` → log out in WhatsApp Web, close Chrome, remove Pulse devices, delete the folder.
- `POST /call`: returns `501 not_supported` (outbound calls are out of scope; nothing calls it today).

### 3.6 Files
```
voice-web/
  package.json          pinned: whatsapp-web.js, puppeteer-core, express, qrcode, ws
  Dockerfile            node:22-bookworm + google-chrome-stable + xvfb + pulseaudio + fonts (incl. Arabic)
  entrypoint.sh         start Xvfb and PulseAudio (system-less, no auth inside the container), then node
  server.mjs            HTTP API (identical to voice-bridge), session registry, boot restore
  session.mjs           one tenant session: Chrome + whatsapp-web.js client + state machine + reconnect
  audio.mjs             Pulse device create/remove, parec capture, pacat playback, interrupt flush
  call.mjs              inbound call handling: token, Gemini WS, accept, bridge, hang-up, metrics
  selectors.mjs         every WhatsApp Web UI selector in one place
  test/                 unit tests (state machine, call flow with fakes, audio framing)
  README.md
```

## 4. Isolating the Baileys bridge (not deleting it)

- `docker-compose.local.yml`: give the `voice-bridge` service `profiles: ["legacy-voice"]`, so `docker compose up`
  no longer starts it (it still builds/runs with `--profile legacy-voice`). Add the `voice-web` service
  (port `127.0.0.1:3007:3007`, `shm_size: 1gb` for Chrome, volume `nexus_voice_web_sessions`).
- `api` env in the local override: `VOICE_BRIDGE_BASE_URL: http://voice-web:3007`.
- Rollback = point `VOICE_BRIDGE_BASE_URL` back to `http://voice-bridge:3006` and start the legacy profile.
- `docker-compose.prod.yml` and `deploy/deploy.sh` are **not changed now** (server untouched). They need the same two
  edits at production time; listed in §9.

## 5. Backend: no code change, two small follow-ups
- No change required (same API). Optional cosmetic: docstrings that say "Baileys" in `voice_bridge.py` and
  `channels.py` → "voice sidecar".
- **Existing linked voice sessions are Baileys credentials and cannot be reused.** After the swap, the tenant must link
  once more. Because `whatsapp_voice_qr_status` only ever upgrades a row to `connected`, the Channels page would keep
  showing "connected" while the new service has no session. Local fix for testing: Disconnect the Voice channel and
  link again. (Later improvement, separate change: when the sidecar reports `SCAN_QR_CODE` for a row marked
  `connected`, mark it `disconnected`.)
- Turn detection: start with Gemini's own detection. The tuned settings (LOW/LOW/500/800, `ar-EG`) from the uncommitted
  `feat/voice-vad` work are a separate change and can be brought in after measuring.

## 6. Implementation steps (in order, each verified before the next)

**Step 0 — Spike (go / no-go, ~1 day).** Throwaway script, Chrome on the dev machine via the container:
1. Link a test number by QR in Chrome-in-Xvfb inside Docker.
2. Call it from a phone: does WhatsApp Web ring? (Web calling is rolling out gradually — **if our account has no Web
   calling, the plan stops here**.)
3. Click Accept by script; confirm two-way audio through the Pulse virtual devices (play a WAV in, record the caller).
4. Measure: ring → answered, and mouth-to-ear delay both ways.
Go criteria: answers reliably 10/10, audio both ways, added delay < 150 ms vs a normal WhatsApp call.

**Step 1 — Container + session lifecycle:** Dockerfile, entrypoint, `server.mjs` + `session.mjs`; QR → WORKING via
the existing Channels page; restart keeps the link; logout works.

**Step 2 — Audio module:** Pulse devices per session, capture/playback, interrupt flush; unit tests with fake streams.

**Step 3 — Call handling:** `call.mjs` end to end with Gemini; hang-up both directions; dedupe; refusal path.

**Step 4 — Robustness:** reconnect/back-off, watchdog, boot restore, two sessions at once (no audio cross-talk),
container restart mid-call.

**Step 5 — Compose isolation (§4), README, `.env.example`, `docs/ai-dev-log.md`.**

## 7. Testing
- **Unit (CI-safe, no WhatsApp, no Gemini):** session state machine; call flow with a fake whatsapp-web.js client and a
  fake backend WS; audio chunking/flush; selector fallback order. `npm test` in `voice-web/`.
- **Backend:** `uv run poe check` must stay green (no backend change expected).
- **Manual, local, with the demo tenant and our own test phones only (CLAUDE.md rule 7):**
  1. Link by QR, restart the container, still linked.
  2. Call from Android, from iPhone, from WhatsApp Desktop — answered directly, agent greets.
  3. Talk over the agent (barge-in), long silence, hang up from each side.
  4. 10 calls in a row: count answered / failed, median answer time and reply delay; compare with the Baileys bridge.
  5. Two tenants linked at once, simultaneous calls.
  6. Kill Chrome mid-idle → auto-recovers; log out from the phone → status `FAILED`, Channels page shows re-link.

## 8. Risks and mitigations
| Risk | Mitigation |
|---|---|
| WhatsApp Web calling not enabled on our account / not in Chrome on Linux | Step 0 decides before any real work |
| WhatsApp Web UI change breaks the Accept click | selectors in one file with fallbacks; health check that alerts when an incoming call is not answered within 5 s |
| whatsapp-web.js breaks on a WhatsApp Web update | pin version; same exposure WAHA already has; update like WAHA does |
| RAM: ~400–600 MB per connected number | fine locally and for tens of tenants; capacity plan before production |
| Ban risk (unofficial automation) | same as today; this session only answers calls, sends no messages |
| Linked-device limit (4 per number) | phone + WAHA + voice-web = 3; owner keeps one slot for their own WhatsApp Web/Desktop |
| Chrome profile lock after crash | remove `Singleton*` lock files on start |

## 9. Later, not in this change
- Production: same compose edits in `docker-compose.prod.yml`, `deploy/deploy.sh` service list, server capacity check
  (team review; the server is untouched now).
- Mark voice row `disconnected` when the sidecar loses the link (§5).
- Bring in tuned Gemini turn detection from `feat/voice-vad` if measurements show it helps.
- Optional: retire `voice-bridge/` entirely once voice-web has run reliably for a while.

## 10. Git
- New branch `feat/voice-web` cut from `develop`; commits prefixed with the task id. No push to `main`/`develop`.
- The uncommitted VAD work on `feat/voice-vad` is left as it is (stash/commit decision is the user's).
