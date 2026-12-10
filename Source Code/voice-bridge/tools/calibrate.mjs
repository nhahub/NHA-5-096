// Prints Silero speech probabilities for the test fixtures and synthetic noises, raw and denoised.
// Run inside the voice-bridge image: node tools/calibrate.mjs
import { Denoiser } from "../audio/denoise.mjs";
import { BLOCK_SAMPLES, SileroVad } from "../audio/vad.mjs";
import { makeNoise, readWav16k, scaleToDbfs, loopTo, mixInto } from "../test/helpers/audio.mjs";

const vad = await SileroVad.load();
async function probs(samples, denoise) {
  const d = denoise ? new Denoiser() : null;
  const x = d ? d.process(samples) : samples;
  const s = vad.createStream();
  const out = [];
  for (let o = 0; o + BLOCK_SAMPLES <= x.length; o += BLOCK_SAMPLES) out.push(await s.probability(x.slice(o, o + BLOCK_SAMPLES)));
  d?.destroy();
  return out;
}
const stat = (p) => {
  const s = [...p].sort((a, b) => a - b);
  const frac = (t) => (p.filter((v) => v >= t).length / p.length * 100).toFixed(0) + "%";
  return `mean=${(p.reduce((a, b) => a + b, 0) / p.length).toFixed(2)} p90=${s[Math.floor(s.length * 0.9)].toFixed(2)} >=0.6:${frac(0.6)} >=0.8:${frac(0.8)}`;
};
const en = readWav16k("test/fixtures/speech_en.wav");
const babble = readWav16k("test/fixtures/babble.wav");
const cases = {
  "speech en (clean)": en,
  "speech ar (clean)": readWav16k("test/fixtures/speech_ar.wav"),
  "white -35dB": makeNoise("white", 5, -35),
  "pink -30dB": makeNoise("pink", 5, -30),
  "fan -30dB": makeNoise("fan", 5, -30),
  "babble -30dB (background TV/people)": scaleToDbfs(babble, -30),
  "babble -40dB": scaleToDbfs(babble, -40),
  "speech + pink -30dB": mixInto(makeNoise("pink", en.length / 16000, -30), en),
  "speech + babble -32dB": mixInto(scaleToDbfs(loopTo(babble, en.length), -32), en),
};
for (const [name, x] of Object.entries(cases)) {
  console.log(name.padEnd(38), "raw:", stat(await probs(x, false)), " | denoised:", stat(await probs(x, true)));
}
