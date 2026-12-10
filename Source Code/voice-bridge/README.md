# voice-bridge — WhatsApp Voice Agent sidecar

Links a WhatsApp number as a companion device (Baileys + `baileys-caller`, WhatsApp Web's own VoIP WASM stack) and
connects calls to the AI voice agent (Gemini Live, through the backend's `/api/v1/voice/live/{token}` socket).

`baileys-caller` cannot answer incoming calls, so an incoming call is rejected and the agent calls the caller back
(`handleIncomingOffer` in `server.mjs`). The backend issues the Gemini Live token
(`POST /api/v1/webhooks/whatsapp/voice-call`).

## Voice activity detection (VAD)

Gemini decides when the caller has finished talking by listening to the call audio. On a noisy line it keeps
waiting (seconds of delay), and noise can cut the agent off. The bridge therefore cleans the caller's audio before
Gemini hears it (`audio/`):

```
WhatsApp caller audio (16 kHz mono)
  -> RNNoise noise suppression            audio/denoise.mjs  (@jitsi/rnnoise-wasm)
  -> Silero VAD v5, one score per 32 ms   audio/vad.mjs      (onnxruntime-node, models/silero_vad.onnx)
  -> TurnGate: is this the caller talking?
       speech-like (Silero) AND clearly louder than the room's background level
  -> Gemini gets the cleaned speech, and exact silence everywhere else
```

- **Noise never holds a turn open.** Fans, hum, traffic are removed or scored as non-speech. Background *talking*
  (TV, people nearby) sounds like speech to any model, so the caller is told apart by level: they are close to the
  microphone, the room is not (`VOICE_VAD_SNR_DB`, default 10 dB above the background). Gemini receives silence once
  the caller stops, so its own end-of-turn detection fires after its usual pause.
- **Barge-in.** While the agent is talking, strong speech for ~256 ms stops it at once: the bridge drops the queued
  agent audio and any audio still arriving for the interrupted answer. Noise and echo stay below that bar.
- **Pre-roll.** The ~256 ms heard before a turn is confirmed is sent with it, so first syllables are not lost.
- **Fail-safe.** If the model cannot load, the bridge logs it and runs without VAD (raw audio, as before).

Settings: the `VOICE_VAD_*` variables in `.env.example` (all optional). `VOICE_VAD_MODE=observe` keeps the raw audio
but still logs what the detector sees, for before/after comparisons; `off` disables it.

### Logs

- `[vad] Reply latency 640ms (caller stopped talking -> agent voice)` — per answer: from the end of the caller's
  speech to the first agent audio.
- `[vad] Caller barged in -> agent stops talking`
- `[vad] Call summary for …: {"turns":…,"medianMs":…,"maxMs":…,"bargeIns":…,"ignoredNoiseStarts":…}`
- Transcripts are message content and only appear with `VOICE_BRIDGE_LOG_LEVEL=debug`.

## Tests

```bash
docker build -t nexus-voice-bridge:dev voice-bridge
docker run --rm -v "$PWD/voice-bridge/test:/app/test" nexus-voice-bridge:dev node --test test/*.test.mjs
```

- `test/turn-gate.test.mjs` — the turn logic with plain numbers.
- `test/pipeline.test.mjs` — the real models on recorded speech (`test/fixtures`, generated with espeak-ng) mixed
  with generated noise and background talking.

### Live check against Gemini (uses the tenant's Gemini key; dev only)

`tools/vad-live-test.mjs` plays a simulated caller (noise from the start, a question mixed in) into `/voice/live`
in real time, with the raw audio and through the gate, and prints how long Gemini took to answer after the
question ended, what it heard and answered, and whether noise alone made the agent respond. The caller's question
is an Egyptian-Arabic sentence spoken by Gemini's own voice, recorded at the start of the run (robotic test voices
are only half understood, which makes Gemini's turn-taking erratic); `VAD_TEST_QUESTION` changes it. Scenarios:
`quiet`, `fan`, `tv`, `tv-loud`, `tv-only`; modes: `raw`, `gate`, `gate-nodenoise`; `--reps=N` repeats each. With db, redis and api running
(`docker compose -f docker-compose.prod.yml -f docker-compose.local.yml up -d db redis && … up -d --no-deps api`),
mint a token with `app.api.voice.create_voice_call_token` in the api container, then:

```bash
docker run --rm --network nexus_default -e VOICE_LIVE_URL="ws://api:8000/api/v1/voice/live/<token>" \
  -v "$PWD/voice-bridge/test:/app/test" -v "$PWD/voice-bridge/tools:/app/tools" \
  nexus-voice-bridge:dev node tools/vad-live-test.mjs            # or: … quiet fan tv tv-only --modes=raw,gate
```

`tools/calibrate.mjs` prints the Silero scores of each fixture and noise (raw and denoised).

## Dependencies

`package-lock.json` pins every version, and the Dockerfile installs with `npm ci`, so the local x64 build and the
ARM64 server build run the same code. Baileys stays at 7.1.1 and `baileys-caller` at commit `36c6e0a` until they
are upgraded on purpose. `scripts/patch-baileys-caller.mjs` patches `baileys-caller` at install time.

`models/silero_vad.onnx` is Silero VAD v5.1.2 (MIT licence, https://github.com/snakers4/silero-vad),
SHA-256 `2623a2953f6ff3d2c1e61740c6cdb7168133479b267dfef114a4a3cc5bdd788f`.
