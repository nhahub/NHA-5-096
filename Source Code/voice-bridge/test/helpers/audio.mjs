// Test/tool helpers: WAV I/O and synthetic noise. Not used by the running bridge.
import fs from "node:fs";
import { downmix, resampleLinear } from "../../audio/pcm.mjs";

/** Reads a PCM16 WAV file and returns 16 kHz mono Float32 audio. */
export function readWav16k(file) {
  const buf = fs.readFileSync(file);
  if (buf.toString("ascii", 0, 4) !== "RIFF" || buf.toString("ascii", 8, 12) !== "WAVE") {
    throw new Error(`${file} is not a WAV file`);
  }
  let offset = 12;
  let channels = 1;
  let rate = 16000;
  let bits = 16;
  while (offset + 8 <= buf.length) {
    const id = buf.toString("ascii", offset, offset + 4);
    let size = buf.readUInt32LE(offset + 4);
    const body = offset + 8;
    if (id === "fmt ") {
      channels = buf.readUInt16LE(body + 2);
      rate = buf.readUInt32LE(body + 4);
      bits = buf.readUInt16LE(body + 14);
    } else if (id === "data") {
      if (bits !== 16) throw new Error(`${file}: only 16-bit PCM is supported`);
      if (size === 0xffffffff || body + size > buf.length) size = buf.length - body; // streamed WAVs
      const n = Math.floor(size / 2);
      const samples = new Float32Array(n);
      for (let i = 0; i < n; i++) samples[i] = buf.readInt16LE(body + i * 2) / 32768;
      return resampleLinear(downmix(samples, channels), rate, 16000);
    }
    offset = body + size + (size % 2);
  }
  throw new Error(`${file}: no data chunk`);
}

/** Writes 16 kHz mono Float32 audio as a PCM16 WAV file. */
export function writeWav16k(file, samples) {
  const data = Buffer.alloc(samples.length * 2);
  for (let i = 0; i < samples.length; i++) {
    const s = Math.max(-1, Math.min(1, samples[i]));
    data.writeInt16LE(Math.round(s < 0 ? s * 0x8000 : s * 0x7fff), i * 2);
  }
  const header = Buffer.alloc(44);
  header.write("RIFF", 0);
  header.writeUInt32LE(36 + data.length, 4);
  header.write("WAVE", 8);
  header.write("fmt ", 12);
  header.writeUInt32LE(16, 16);
  header.writeUInt16LE(1, 20);
  header.writeUInt16LE(1, 22);
  header.writeUInt32LE(16000, 24);
  header.writeUInt32LE(32000, 28);
  header.writeUInt16LE(2, 32);
  header.writeUInt16LE(16, 34);
  header.write("data", 36);
  header.writeUInt32LE(data.length, 40);
  fs.writeFileSync(file, Buffer.concat([header, data]));
}

/** Deterministic pseudo-random generator, so tests are repeatable. */
export function rng(seed = 12345) {
  let s = seed >>> 0;
  return () => {
    s = (s * 1664525 + 1013904223) >>> 0;
    return s / 4294967296;
  };
}

/** Synthetic background noise at 16 kHz, scaled to an RMS level in dBFS. */
export function makeNoise(kind, seconds, levelDbfs, seed = 7) {
  const n = Math.round(seconds * 16000);
  const out = new Float32Array(n);
  const rand = rng(seed);
  if (kind === "white") {
    for (let i = 0; i < n; i++) out[i] = rand() * 2 - 1;
  } else if (kind === "pink") {
    // Paul Kellet's economy pink-noise filter
    let b0 = 0, b1 = 0, b2 = 0;
    for (let i = 0; i < n; i++) {
      const w = rand() * 2 - 1;
      b0 = 0.99765 * b0 + w * 0.099046;
      b1 = 0.963 * b1 + w * 0.2965164;
      b2 = 0.57 * b2 + w * 1.0526913;
      out[i] = b0 + b1 + b2 + w * 0.1848;
    }
  } else if (kind === "fan") {
    // Mains hum with harmonics plus low rumble: an air conditioner or fan
    let lp = 0;
    for (let i = 0; i < n; i++) {
      const t = i / 16000;
      lp = 0.98 * lp + 0.02 * (rand() * 2 - 1);
      out[i] = 0.5 * Math.sin(2 * Math.PI * 100 * t) + 0.25 * Math.sin(2 * Math.PI * 200 * t) +
        0.12 * Math.sin(2 * Math.PI * 300 * t) + 3 * lp;
    }
  } else {
    throw new Error(`unknown noise kind ${kind}`);
  }
  return scaleToDbfs(out, levelDbfs);
}

export function scaleToDbfs(samples, levelDbfs) {
  let sum = 0;
  for (let i = 0; i < samples.length; i++) sum += samples[i] * samples[i];
  const rms = Math.sqrt(sum / Math.max(1, samples.length)) || 1;
  const gain = 10 ** (levelDbfs / 20) / rms;
  const out = new Float32Array(samples.length);
  for (let i = 0; i < samples.length; i++) out[i] = samples[i] * gain;
  return out;
}

/** Repeats `samples` until it is `length` long. */
export function loopTo(samples, length) {
  const out = new Float32Array(length);
  for (let i = 0; i < length; i++) out[i] = samples[i % samples.length];
  return out;
}

/** Adds `b` into `a` starting at sample `at` (returns a new array as long as `a`). */
export function mixInto(a, b, at = 0) {
  const out = Float32Array.from(a);
  for (let i = 0; i < b.length && at + i < out.length; i++) out[at + i] += b[i];
  return out;
}

export function concat(...parts) {
  const out = new Float32Array(parts.reduce((n, p) => n + p.length, 0));
  let o = 0;
  for (const p of parts) {
    out.set(p, o);
    o += p.length;
  }
  return out;
}

export function silence(seconds) {
  return new Float32Array(Math.round(seconds * 16000));
}

/** Removes the pauses (10 ms frames under -50 dBFS) from speech: continuous, fluent talking. */
export function squeeze(x) {
  const out = [];
  for (let o = 0; o + 160 <= x.length; o += 160) {
    const frame = x.subarray(o, o + 160);
    let e = 0;
    for (const v of frame) e += v * v;
    if (10 * Math.log10(e / 160 + 1e-12) > -50) out.push(...frame);
  }
  return Float32Array.from(out);
}
