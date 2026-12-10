// Small PCM helpers shared by the voice pipeline. All audio inside the pipeline is mono Float32 in [-1, 1].

/** Mixes interleaved multi-channel Float32 audio down to mono. */
export function downmix(samples, channels) {
  if (!channels || channels <= 1) return samples;
  const frames = Math.floor(samples.length / channels);
  const mono = new Float32Array(frames);
  for (let i = 0; i < frames; i++) {
    let sum = 0;
    for (let ch = 0; ch < channels; ch++) sum += samples[i * channels + ch];
    mono[i] = sum / channels;
  }
  return mono;
}

/** Linear-interpolation resampler (good enough for speech between 16, 24 and 48 kHz). */
export function resampleLinear(samples, fromRate, toRate) {
  if (!fromRate || fromRate === toRate) return samples;
  const ratio = fromRate / toRate;
  const outLen = Math.floor(samples.length / ratio);
  const out = new Float32Array(outLen);
  for (let i = 0; i < outLen; i++) {
    const pos = i * ratio;
    const idx = Math.floor(pos);
    const frac = pos - idx;
    const s0 = samples[idx] ?? 0;
    const s1 = idx + 1 < samples.length ? samples[idx + 1] : s0;
    out[i] = s0 + (s1 - s0) * frac;
  }
  return out;
}

/** Float32 [-1, 1] -> little-endian PCM16 base64 (what the backend's /voice/live socket expects). */
export function floatToPcm16Base64(samples) {
  const int16 = new Int16Array(samples.length);
  for (let i = 0; i < samples.length; i++) {
    const s = Math.max(-1, Math.min(1, samples[i]));
    int16[i] = s < 0 ? s * 0x8000 : s * 0x7fff;
  }
  return Buffer.from(int16.buffer, int16.byteOffset, int16.byteLength).toString("base64");
}

/** Root-mean-square level of a block, in dBFS (-Infinity for digital silence). */
export function rmsDbfs(samples) {
  if (!samples.length) return -Infinity;
  let sum = 0;
  for (let i = 0; i < samples.length; i++) sum += samples[i] * samples[i];
  const rms = Math.sqrt(sum / samples.length);
  return rms > 0 ? 20 * Math.log10(rms) : -Infinity;
}
