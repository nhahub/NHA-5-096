import fs from "node:fs";
import path from "node:path";

const target = path.resolve("node_modules/baileys-caller/dist/index.mjs");
if (!fs.existsSync(target)) {
  console.log("[patch-baileys-caller] dist/index.mjs not found, skipping.");
  process.exit(0);
}

let code = fs.readFileSync(target, "utf8");
if (code.includes("__nexus_patched__")) {
  console.log("[patch-baileys-caller] already patched.");
  process.exit(0);
}

// 0. Add dynamic sample-rate PCM24k -> captureRate Float32 queue on ActiveCall
const activeCallCtorNeedle = "    _audioSource = \"silence\";";
if (!code.includes(activeCallCtorNeedle)) {
  throw new Error("[patch-baileys-caller] Could not find _audioSource on ActiveCall");
}
code = code.replace(
  activeCallCtorNeedle,
  `    _audioSource = "silence";
    _captureSampleRate = 16000;
    _captureChannels = 1;
    _captureFramesPerChunk = 320;
    _playbackSampleRate = 16000;
    _playbackChannels = 1;
    _pcmQueue = [];
    _pcmRemainder = new Float32Array(0);
    clearPcm = () => { this._pcmQueue.length = 0; this._pcmRemainder = new Float32Array(0); };
    pushPcm24k = (buf) => {
        if (this.#ended || !buf || buf.length < 2) return;
        const inSamples = buf.length >> 1;
        const targetRate = this._captureSampleRate || 16000;
        const channels = this._captureChannels || 1;
        const chunkSamples = (this._captureFramesPerChunk || 320) * channels;
        const ratio = 24000 / targetRate;
        const outMonoLen = Math.floor(inSamples / ratio);
        if (outMonoLen <= 0) return;
        const resampled = new Float32Array(outMonoLen * channels);
        for (let i = 0; i < outMonoLen; i++) {
            const pos = i * ratio;
            const idx = Math.floor(pos);
            const frac = pos - idx;
            const s0 = buf.readInt16LE(idx * 2) / 32768;
            const s1 = idx + 1 < inSamples ? buf.readInt16LE((idx + 1) * 2) / 32768 : s0;
            const val = s0 + (s1 - s0) * frac;
            if (channels === 1) {
                resampled[i] = val;
            } else {
                for (let ch = 0; ch < channels; ch++) resampled[i * channels + ch] = val;
            }
        }
        const merged = new Float32Array(this._pcmRemainder.length + resampled.length);
        merged.set(this._pcmRemainder, 0);
        merged.set(resampled, this._pcmRemainder.length);
        let offset = 0;
        while (offset + chunkSamples <= merged.length) {
            if (this._pcmQueue.length > 1500) this._pcmQueue.shift(); // cap ~30s safety
            this._pcmQueue.push(merged.subarray(offset, offset + chunkSamples));
            offset += chunkSamples;
        }
        this._pcmRemainder = merged.subarray(offset);
    };`,
);

// 1. Forward update.qr to config.onQr if provided
const qrNeedle = "if (update.qr) {";
if (!code.includes(qrNeedle)) {
  throw new Error("[patch-baileys-caller] Could not find update.qr hook");
}
code = code.replace(
  qrNeedle,
  `if (update.qr) {\n                        this.#config.onQr?.(update.qr);`,
);

// 2. Expose getSocket() and wire call.offer -> config.onCallOffer
const openNeedle = 'if (update.connection === "open") {';
if (!code.includes(openNeedle)) {
  throw new Error("[patch-baileys-caller] Could not find connection open hook");
}
code = code.replace(
  openNeedle,
  `if (update.connection === "open") {\n                        this.#config.onOpen?.(this.#sock?.user);\n                        this.#sock.ev.on("call", (calls) => {\n                            for (const c of calls || []) {\n                                if (c?.status === "offer") this.#config.onCallOffer?.(c, this.#sock);\n                            }\n                        });`,
);

// 3. Clear #activeCall when a call ends so subsequent calls never fail with "A call is already active."
const activeCallNeedle = "this.#activeCall = call;";
if (!code.includes(activeCallNeedle)) {
  throw new Error("[patch-baileys-caller] Could not find #activeCall assignment");
}
code = code.replace(
  activeCallNeedle,
  `this.#activeCall = call;\n        call.on("ended", () => { if (this.#activeCall === call) this.#activeCall = null; });`,
);

// 3b. Capture playback audio config and log capture/playback init params
const playbackCallbackNeedle = "onAudioPlaybackData: (audioData) => this.#activeCall?._emitAudio(audioData),";
if (code.includes(playbackCallbackNeedle)) {
  code = code.replace(
    playbackCallbackNeedle,
    `onAudioPlaybackInit: (cfg) => { console.log("[voice-bridge] WASM PlaybackInit:", JSON.stringify(cfg)); if (this.#activeCall) { this.#activeCall._playbackSampleRate = cfg?.sampleRate || 16000; this.#activeCall._playbackChannels = cfg?.channels || 1; } },\n                ${playbackCallbackNeedle}`,
  );
}

const captureInitNeedle = "this.#capturePtr = this.#engine.malloc(this.#captureChunkBytes);";
if (code.includes(captureInitNeedle)) {
  code = code.replace(
    captureInitNeedle,
    `${captureInitNeedle}\n        console.log("[voice-bridge] WASM CaptureInit:", JSON.stringify({ sampleRate: this.#captureSampleRate, channels: this.#captureChannels, framesPerChunk: this.#captureFramesPerChunk }));\n        if (this.#activeCall) { this.#activeCall._captureSampleRate = this.#captureSampleRate; this.#activeCall._captureChannels = this.#captureChannels; this.#activeCall._captureFramesPerChunk = this.#captureFramesPerChunk; }`,
  );
}

// 4. Support zero-latency "live" audioSource without ffmpeg, clear #activeCall on capture stop, expose clearActiveCall() + getSocket()
const captureStartNeedle = `const audioSource = this.#activeCall?._audioSource ?? "silence";
        this.#feeder = new AudioFeeder(this.#captureSampleRate, this.#captureChannels, this.#captureFramesPerChunk, (chunk) => {
            if (this.#engine && this.#capturePtr)
                this.#engine.sendAudioData(chunk, this.#capturePtr);
        }, audioSource);
        this.#feeder.start();`;
if (!code.includes(captureStartNeedle)) {
  throw new Error("[patch-baileys-caller] Could not find #handleAudioCaptureStart body");
}
code = code.replace(
  captureStartNeedle,
  `const audioSource = this.#activeCall?._audioSource ?? "silence";
        if (audioSource === "live") {
            const sampleRate = this.#captureSampleRate || 16000;
            const framesPerChunk = this.#captureFramesPerChunk || 320;
            const channels = this.#captureChannels || 1;
            const intervalMs = (framesPerChunk / sampleRate) * 1000;
            const silence = new Float32Array(framesPerChunk * channels);
            let stopped = false;
            let nextAt = performance.now();
            let timer = null;
            const tick = () => {
                if (stopped) return;
                const chunk = this.#activeCall?._pcmQueue?.shift() ?? silence;
                if (this.#engine && this.#capturePtr) {
                    this.#engine.sendAudioData(chunk, this.#capturePtr);
                }
                nextAt += intervalMs;
                const now = performance.now();
                if (now - nextAt > 100) nextAt = now; // prevent burst catch-up after stall
                const delay = Math.max(0, nextAt - now);
                timer = setTimeout(tick, delay);
            };
            timer = setTimeout(tick, 0);
            this.#feeder = { stop: () => { stopped = true; if (timer) clearTimeout(timer); } };
        } else {
            this.#feeder = new AudioFeeder(this.#captureSampleRate, this.#captureChannels, this.#captureFramesPerChunk, (chunk) => {
                if (this.#engine && this.#capturePtr)
                    this.#engine.sendAudioData(chunk, this.#capturePtr);
            }, audioSource);
            this.#feeder.start();
        }`,
);

const stopNeedle = "this.#feeder?.stop();";
if (code.includes(stopNeedle)) {
  code = code.replace(
    stopNeedle,
    `${stopNeedle}\n        this.#activeCall?._forceEnd("capture_stopped");`,
  );
}

const disconnectNeedle = "disconnect = () => {";
if (!code.includes(disconnectNeedle)) {
  throw new Error("[patch-baileys-caller] Could not find disconnect method");
}
code = code.replace(
  disconnectNeedle,
  `getSocket = () => this.#sock; // __nexus_patched__\n    clearActiveCall = () => { try { this.#activeCall?.end(); } catch {} try { this.#activeCall?._forceEnd("reset"); } catch {} this.#activeCall = null; };\n    disconnect = () => {`,
);

fs.writeFileSync(target, code, "utf8");
console.log("[patch-baileys-caller] Patched baileys-caller/dist/index.mjs successfully.");

// 5. Patch wasm-engine.mjs so disconnect/reconnect clears static #globalCallbackListeners
const wasmTarget = path.resolve("node_modules/baileys-caller/dist/wasm-engine.mjs");
if (fs.existsSync(wasmTarget)) {
  let wasmCode = fs.readFileSync(wasmTarget, "utf8");
  if (!wasmCode.includes("__nexus_wasm_patched__")) {
    const initNeedle = "if (!_a.#globalCallbacksRegistered)\n            this.#registerGlobalCallbacks();";
    if (!wasmCode.includes(initNeedle)) {
      throw new Error("[patch-baileys-caller] Could not find #globalCallbacksRegistered check in wasm-engine.mjs");
    }
    wasmCode = wasmCode.replace(
      initNeedle,
      `_a.#globalCallbackListeners.clear(); // __nexus_wasm_patched__\n        _a.#globalCallbacksRegistered = false;\n        this.#registerGlobalCallbacks();`,
    );

    const destroyNeedle = "destroy = () => {";
    if (!wasmCode.includes(destroyNeedle)) {
      throw new Error("[patch-baileys-caller] Could not find destroy() in wasm-engine.mjs");
    }
    wasmCode = wasmCode.replace(
      destroyNeedle,
      `destroy = () => {\n        _a.#globalCallbackListeners.clear();\n        _a.#globalCallbacksRegistered = false;`,
    );

    fs.writeFileSync(wasmTarget, wasmCode, "utf8");
    console.log("[patch-baileys-caller] Patched baileys-caller/dist/wasm-engine.mjs successfully.");
  }
}
