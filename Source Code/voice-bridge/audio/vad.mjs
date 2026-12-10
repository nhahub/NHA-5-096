// Voice activity detection for WhatsApp calls: decides when the caller is talking, so the bridge can tell Gemini
// Live exactly when the caller's turn starts and ends (Gemini's own detection is then switched off: one detector,
// one decision).
//
// Pipeline per call (16 kHz mono Float32):
//   caller audio -> RNNoise (denoise.mjs) -> Silero VAD, one probability per 32 ms block -> TurnGate
// "gate" mode: Gemini receives the caller's turns only (lightly denoised), framed by speech_start / speech_end.
// "observe" mode: the same detection runs for the logs, but Gemini gets the raw audio and judges turns itself.
import path from "node:path";
import { fileURLToPath } from "node:url";
import ort from "onnxruntime-node";
import { Denoiser } from "./denoise.mjs";
import { rmsDbfs } from "./pcm.mjs";

export const SAMPLE_RATE = 16000;
export const BLOCK_SAMPLES = 512; // Silero v5 block at 16 kHz
export const BLOCK_MS = (BLOCK_SAMPLES / SAMPLE_RATE) * 1000; // 32 ms
const CONTEXT_SAMPLES = 64; // Silero v5 expects the last 64 samples of the previous block in front of each block

const DEFAULT_MODEL_PATH = path.join(path.dirname(fileURLToPath(import.meta.url)), "..", "models", "silero_vad.onnx");

function envNumber(env, name, fallback) {
  const raw = env[name];
  if (raw === undefined || raw === "") return fallback;
  const n = Number(raw);
  return Number.isFinite(n) ? n : fallback;
}

/**
 * Reads the VOICE_* settings (see .env.example). Durations are rounded to whole 32 ms blocks.
 * VOICE_TURN_MODE=bridge (default): this VAD decides the turns ("gate"); gemini: Gemini decides, this VAD only
 * observes and the raw audio is forwarded.
 */
export function loadVadConfig(env = process.env) {
  const turnMode = String(env.VOICE_TURN_MODE || "bridge").toLowerCase() === "gemini" ? "gemini" : "bridge";
  const blocks = (ms) => Math.max(1, Math.round(ms / BLOCK_MS));
  return {
    turnMode,
    mode: turnMode === "bridge" ? "gate" : "observe",
    denoise: !["0", "false", "no", "off"].includes(String(env.VOICE_VAD_DENOISE ?? "true").toLowerCase()),
    // Share of the original audio mixed back into the denoised audio sent to Gemini: caps how much RNNoise may
    // remove (0.1 = at most ~20 dB) so it never makes the voice thin. Detection always uses the fully denoised audio.
    originalMix: Math.min(1, Math.max(0, envNumber(env, "VOICE_VAD_ORIGINAL_MIX", 0.1))),
    startThreshold: envNumber(env, "VOICE_VAD_START_THRESHOLD", 0.6),
    endThreshold: envNumber(env, "VOICE_VAD_END_THRESHOLD", 0.35),
    startBlocks: blocks(envNumber(env, "VOICE_VAD_START_MS", 96)),
    endBlocks: blocks(envNumber(env, "VOICE_VAD_END_MS", 800)),
    prerollBlocks: blocks(envNumber(env, "VOICE_VAD_PREROLL_MS", 320)),
    bargeInThreshold: envNumber(env, "VOICE_VAD_BARGE_IN_THRESHOLD", 0.8),
    bargeInBlocks: blocks(envNumber(env, "VOICE_VAD_BARGE_IN_MS", 256)),
    minSpeechDbfs: envNumber(env, "VOICE_VAD_MIN_SPEECH_DBFS", -55),
    snrDb: envNumber(env, "VOICE_VAD_SNR_DB", 10),
    continueSnrDb: envNumber(env, "VOICE_VAD_CONTINUE_SNR_DB", 3),
    rhythmBlocks: blocks(envNumber(env, "VOICE_VAD_RHYTHM_WINDOW_MS", 320)),
    rhythmDb: envNumber(env, "VOICE_VAD_RHYTHM_DB", 6),
    floorBlocks: blocks(envNumber(env, "VOICE_VAD_FLOOR_WINDOW_MS", 3000)),
    maxTurnBlocks: blocks(envNumber(env, "VOICE_VAD_MAX_TURN_MS", 15000)),
  };
}

/** Blocks (~0.5 s) of audio the background tracker needs before any turn may start. */
export const FLOOR_WARMUP_BLOCKS = 16;

/**
 * Background level of the room. Background talking (TV, people nearby) scores as speech in any speech model, so
 * the caller is told apart by level: their voice is close to the microphone and clearly louder than the room.
 *
 * The level is a low percentile (30th) of the last few seconds, and it learns only while the caller is NOT
 * talking (the textbook rule of noise trackers: update during speech absence, hold during speech). Otherwise a
 * long sentence slowly becomes its own "background" and gets cut off.
 */
class NoiseFloor {
  #levels = [];
  #size;

  constructor(size) {
    this.#size = size;
  }

  add(db) {
    this.#levels.push(Number.isFinite(db) ? db : -120);
    if (this.#levels.length > this.#size) this.#levels.shift();
  }

  reset() {
    this.#levels = [];
  }

  get ready() {
    return this.#levels.length >= FLOOR_WARMUP_BLOCKS;
  }

  /** Background level in dBFS (its quiet moments, 30th percentile), or -Infinity before the warm-up. */
  get db() {
    return this.percentile(0.3);
  }

  /** The background's loud moments (80th percentile): what the caller must beat to keep a turn going. */
  get loudDb() {
    return this.percentile(0.8);
  }

  percentile(q) {
    if (!this.ready) return -Infinity;
    const s = [...this.#levels].sort((a, b) => a - b);
    return s[Math.min(s.length - 1, Math.floor(s.length * q))];
  }
}

/**
 * Speech rhythm: how much the loudness moved over the last ~320 ms (max - min level, in dB). Speech rises and
 * falls with every syllable (energy modulated around 4 Hz, often 10-30 dB); fans, hum, hiss and line noise stay
 * within a few dB. Used to START a turn only: a held vowel or "mmm" is steady for a moment and must never end one.
 */
class Rhythm {
  #levels = [];
  #size;

  constructor(size) {
    this.#size = size;
  }

  /** Adds a block level; levels under -70 dBFS count as -70 so residual hiss after denoising reads as flat. */
  add(db) {
    this.#levels.push(Math.max(-70, Number.isFinite(db) ? db : -120));
    if (this.#levels.length > this.#size) this.#levels.shift();
  }

  get db() {
    if (this.#levels.length < 2) return 0;
    return Math.max(...this.#levels) - Math.min(...this.#levels);
  }
}

/** Silero VAD v5. One ONNX session is shared; each call gets its own recurrent state via createStream(). */
export class SileroVad {
  #session;
  #sr;

  constructor(session) {
    this.#session = session;
    this.#sr = new ort.Tensor("int64", BigInt64Array.from([BigInt(SAMPLE_RATE)]), []);
  }

  static async load(modelPath = DEFAULT_MODEL_PATH) {
    const session = await ort.InferenceSession.create(modelPath, {
      intraOpNumThreads: 1,
      interOpNumThreads: 1,
      graphOptimizationLevel: "all",
    });
    return new SileroVad(session);
  }

  createStream() {
    const session = this.#session;
    const sr = this.#sr;
    let state = new ort.Tensor("float32", new Float32Array(2 * 128), [2, 1, 128]);
    let context = new Float32Array(CONTEXT_SAMPLES);
    return {
      /** Speech probability (0..1) of one 512-sample block. */
      async probability(block) {
        const input = new Float32Array(CONTEXT_SAMPLES + BLOCK_SAMPLES);
        input.set(context, 0);
        input.set(block, CONTEXT_SAMPLES);
        const out = await session.run({
          input: new ort.Tensor("float32", input, [1, input.length]),
          state,
          sr,
        });
        state = out.stateN;
        context = block.slice(BLOCK_SAMPLES - CONTEXT_SAMPLES);
        return out.output.data[0];
      },
    };
  }
}

/**
 * Turn-taking state machine, fed one Silero probability per 32 ms block. Pure logic (no model, no clock of its
 * own) so it can be unit-tested with plain numbers.
 *
 * Strict to start: `startBlocks` blocks that are speech (Silero >= startThreshold), loud (above minSpeechDbfs and
 * snrDb above the room) and rhythmic (loudness moved >= rhythmDb in the last ~320 ms). While the agent talks the
 * bar is higher (bargeInThreshold for bargeInBlocks), so echo and noise don't interrupt it. The blocks heard
 * before the decision (pre-roll) are released with the first speech, so the first syllable is not lost.
 *
 * Lenient to continue: the turn goes on while blocks are speech-like (>= endThreshold) and louder than the
 * background's loud moments by continueSnrDb (the room's levels are frozen while the caller talks). The caller's
 * syllables clear that easily; background talking alone does not, so it cannot hold the turn open. `endBlocks` (~800 ms) of anything else
 * ends the turn, so breaths and short pauses are kept inside it. A turn longer than maxTurnBlocks ends anyway and
 * the room level is measured again (a TV that starts mid-turn could otherwise hold it open forever).
 */
export class TurnGate {
  #cfg;
  #speaking = false;
  #candidate = 0;
  #quiet = 0;
  #turnBlocks = 0;
  #preroll = [];
  #floor;
  #rhythm;

  constructor(cfg) {
    this.#cfg = cfg;
    this.#floor = new NoiseFloor(cfg.floorBlocks ?? 94);
    this.#rhythm = new Rhythm(cfg.rhythmBlocks ?? 10);
  }

  get speaking() {
    return this.#speaking;
  }

  /** Current background level estimate in dBFS (for logs and tests). */
  get noiseFloorDb() {
    return this.#floor.db;
  }

  /** Current speech-rhythm value in dB (for logs and tests). */
  get rhythmDb() {
    return this.#rhythm.db;
  }

  /**
   * @param {number} prob speech probability of this block
   * @param {Float32Array} block the (denoised) audio of this block
   * @param {{agentSpeaking?: boolean, nowMs?: number}} ctx
   * @returns {{output: Float32Array[], events: object[]}} audio to forward (speech or silence) and turn events
   */
  step(prob, block, ctx = {}) {
    const cfg = this.#cfg;
    const nowMs = ctx.nowMs ?? 0;
    const output = [];
    const events = [];

    const db = rmsDbfs(block);
    this.#rhythm.add(db);
    const floorDb = this.#floor.db;

    if (!this.#speaking) {
      const threshold = ctx.agentSpeaking ? cfg.bargeInThreshold : cfg.startThreshold;
      const needed = ctx.agentSpeaking ? cfg.bargeInBlocks : cfg.startBlocks;
      const loud = this.#floor.ready && db >= cfg.minSpeechDbfs && db >= floorDb + cfg.snrDb;
      const rhythmic = this.#rhythm.db >= (cfg.rhythmDb ?? 0);
      this.#preroll.push(block);
      if (this.#preroll.length > Math.max(cfg.prerollBlocks, needed)) this.#preroll.shift();

      if (prob >= threshold && loud && rhythmic) {
        this.#candidate += 1;
        if (this.#candidate >= needed) {
          this.#speaking = true;
          this.#candidate = 0;
          this.#quiet = 0;
          this.#turnBlocks = needed;
          output.push(...this.#preroll);
          this.#preroll = [];
          events.push({ type: "speech_start", bargeIn: !!ctx.agentSpeaking, atMs: nowMs - (needed - 1) * BLOCK_MS });
          return { output, events };
        }
      } else {
        if (this.#candidate > 0) {
          events.push({ type: "start_rejected", blocks: this.#candidate, agentSpeaking: !!ctx.agentSpeaking });
          this.#candidate = 0;
        }
      }
      // The room's level is learned only from blocks that are not the caller talking.
      if (this.#candidate === 0) this.#floor.add(db);
      output.push(new Float32Array(block.length));
      return { output, events };
    }

    // Speaking: forward the audio (breaths and pauses included).
    output.push(block);
    this.#turnBlocks += 1;
    const stillTalking = prob >= cfg.endThreshold && db >= this.#floor.loudDb + (cfg.continueSnrDb ?? 0);
    this.#quiet = stillTalking ? 0 : this.#quiet + 1;
    const tooLong = this.#turnBlocks >= (cfg.maxTurnBlocks ?? Infinity);
    if (this.#quiet >= cfg.endBlocks || tooLong) {
      events.push({
        type: "speech_end",
        reason: tooLong ? "max_length" : "silence",
        atMs: nowMs - this.#quiet * BLOCK_MS + BLOCK_MS,
        durationMs: Math.round((this.#turnBlocks - this.#quiet) * BLOCK_MS),
      });
      if (tooLong) this.#floor.reset(); // re-measure the room: something loud started during the turn
      this.#speaking = false;
      this.#quiet = 0;
      this.#turnBlocks = 0;
      this.#preroll = [];
    }
    return { output, events };
  }
}

/**
 * Per-call pipeline: denoise -> 512-sample blocks -> Silero -> TurnGate. Audio is processed strictly in order;
 * every turn event goes to `onEvent` before the audio of the same block goes to `sink`.
 */
export class CallAudioPipeline {
  #cfg;
  #denoiser;
  #stream;
  #gate;
  #pending = new Float32Array(0);
  #pendingRaw = new Float32Array(0);
  #chain = Promise.resolve();
  #sink;
  #onEvent;
  #agentSpeaking;
  #closed = false;
  #clock;

  /**
   * @param {object} opts
   * @param {ReturnType<typeof loadVadConfig>} opts.config
   * @param {SileroVad | null} opts.vad
   * @param {(block: Float32Array) => void} opts.sink receives audio to forward to Gemini
   * @param {(event: object) => void} [opts.onEvent]
   * @param {() => boolean} [opts.agentSpeaking] whether the agent's voice is playing right now
   * @param {() => number} [opts.clock] current time in ms (tests replace it with a simulated clock)
   */
  constructor({ config, vad, sink, onEvent, agentSpeaking, clock }) {
    this.#clock = clock ?? Date.now;
    this.#cfg = config;
    this.#sink = sink;
    this.#onEvent = onEvent ?? (() => {});
    this.#agentSpeaking = agentSpeaking ?? (() => false);
    if (vad) {
      this.#denoiser = config.denoise ? new Denoiser() : null;
      this.#stream = vad.createStream();
      this.#gate = new TurnGate(config);
    }
  }

  /** "gate", "observe", or "off" (no model: raw audio passes straight through). */
  get mode() {
    return this.#gate ? this.#cfg.mode : "off";
  }

  /** Queues one chunk of 16 kHz mono caller audio. */
  push(samples) {
    if (this.#closed) return this.#chain;
    if (!this.#gate) {
      this.#sink(samples);
      return this.#chain;
    }
    if (this.#cfg.mode === "observe") this.#sink(samples);
    this.#chain = this.#chain.then(() => this.#process(samples)).catch((err) => {
      console.error("[voice-bridge] VAD pipeline error:", err?.message || err);
    });
    return this.#chain;
  }

  async #process(samples) {
    if (this.#closed) return;
    const cleaned = this.#denoiser ? this.#denoiser.process(samples) : samples;
    const merged = concat(this.#pending, cleaned);
    // The original audio, aligned with the denoised audio, for the light mix sent to Gemini.
    const raw = concat(this.#pendingRaw, samples);
    const mix = this.#denoiser ? this.#cfg.originalMix ?? 0 : 0;
    let offset = 0;
    while (offset + BLOCK_SAMPLES <= merged.length) {
      const block = merged.slice(offset, offset + BLOCK_SAMPLES);
      const prob = await this.#stream.probability(block);
      if (this.#closed) return;
      const { output, events } = this.#gate.step(prob, block, {
        agentSpeaking: this.#agentSpeaking(),
        nowMs: this.#clock(),
      });
      for (const ev of events) this.#onEvent(ev);
      if (this.#cfg.mode === "gate") {
        for (const out of output) this.#sink(mix > 0 && out === block ? blend(block, raw, offset, mix) : out);
      }
      offset += BLOCK_SAMPLES;
    }
    this.#pending = merged.slice(offset);
    this.#pendingRaw = raw.slice(offset);
  }

  /** Waits for queued audio to be processed. */
  flush() {
    return this.#chain;
  }

  close() {
    this.#closed = true;
    this.#denoiser?.destroy();
    this.#denoiser = null;
  }
}

function concat(a, b) {
  const out = new Float32Array(a.length + b.length);
  out.set(a, 0);
  out.set(b, a.length);
  return out;
}

/** (1 - mix) * denoised + mix * original, for one block. */
function blend(block, raw, offset, mix) {
  const out = new Float32Array(block.length);
  for (let i = 0; i < block.length; i++) out[i] = (1 - mix) * block[i] + mix * (raw[offset + i] ?? 0);
  return out;
}
