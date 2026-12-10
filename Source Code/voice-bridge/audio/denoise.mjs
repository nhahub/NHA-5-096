// RNNoise noise suppression for 16 kHz mono speech.
//
// RNNoise works on 10 ms frames of 48 kHz audio (480 samples, int16 scale). The call audio is 16 kHz, so each 10 ms
// block (160 samples) is upsampled x3, denoised, and brought back down with a 3-sample average. 20 ms WhatsApp
// chunks (320 samples) split into exactly two RNNoise frames, so the denoiser adds no buffering delay.
import createRNNWasmModuleSync from "@jitsi/rnnoise-wasm/dist/rnnoise-sync.js";

const FRAME_16K = 160;
const FRAME_48K = 480;
const INT16_SCALE = 32768;

let rnnoiseModule = null;
function getModule() {
  if (!rnnoiseModule) rnnoiseModule = createRNNWasmModuleSync();
  return rnnoiseModule;
}

export class Denoiser {
  #mod;
  #state;
  #ptr;
  #pending = new Float32Array(0);
  #lastSample = 0;

  constructor() {
    this.#mod = getModule();
    this.#state = this.#mod._rnnoise_create();
    this.#ptr = this.#mod._malloc(FRAME_48K * 4);
  }

  /**
   * Denoises 16 kHz mono Float32 audio. Returns the denoised samples that are ready; with input lengths that are a
   * multiple of 160 (10 ms) the output always has the same length as the input.
   */
  process(samples) {
    const merged = new Float32Array(this.#pending.length + samples.length);
    merged.set(this.#pending, 0);
    merged.set(samples, this.#pending.length);
    const frames = Math.floor(merged.length / FRAME_16K);
    const out = new Float32Array(frames * FRAME_16K);
    for (let f = 0; f < frames; f++) {
      const block = merged.subarray(f * FRAME_16K, (f + 1) * FRAME_16K);
      out.set(this.#processFrame(block), f * FRAME_16K);
    }
    this.#pending = merged.slice(frames * FRAME_16K);
    return out;
  }

  #processFrame(block16k) {
    // HEAPF32 can be replaced when the WASM memory grows, so take a fresh view every frame.
    const heap = new Float32Array(this.#mod.HEAPF32.buffer, this.#ptr, FRAME_48K);
    for (let i = 0; i < FRAME_16K; i++) {
      const prev = i === 0 ? this.#lastSample : block16k[i - 1];
      const cur = block16k[i];
      // Interpolate between the previous and the current sample so the upsampled signal stays continuous.
      heap[i * 3] = (prev + (cur - prev) / 3) * INT16_SCALE;
      heap[i * 3 + 1] = (prev + ((cur - prev) * 2) / 3) * INT16_SCALE;
      heap[i * 3 + 2] = cur * INT16_SCALE;
    }
    this.#lastSample = block16k[FRAME_16K - 1];
    this.#mod._rnnoise_process_frame(this.#state, this.#ptr, this.#ptr);
    const out = new Float32Array(FRAME_16K);
    for (let i = 0; i < FRAME_16K; i++) {
      out[i] = (heap[i * 3] + heap[i * 3 + 1] + heap[i * 3 + 2]) / (3 * INT16_SCALE);
    }
    return out;
  }

  destroy() {
    if (this.#state) {
      this.#mod._rnnoise_destroy(this.#state);
      this.#mod._free(this.#ptr);
      this.#state = 0;
      this.#ptr = 0;
    }
  }
}
