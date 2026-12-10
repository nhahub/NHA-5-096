// End-to-end tests of the real pipeline (RNNoise + Silero + TurnGate) on recorded speech and generated noise.
// The audio is pushed in 20 ms chunks, like WhatsApp delivers it, against a simulated clock.
import assert from "node:assert/strict";
import { before, test } from "node:test";
import { CallAudioPipeline, loadVadConfig, SileroVad } from "../audio/vad.mjs";
import { concat, loopTo, makeNoise, mixInto, readWav16k, scaleToDbfs, silence, squeeze } from "./helpers/audio.mjs";

const FIX = new URL("./fixtures/", import.meta.url).pathname;
let vad;
let speechEn;
let speechAr;
let babble;

before(async () => {
  vad = await SileroVad.load();
  speechEn = readWav16k(`${FIX}speech_en.wav`); // ~4.7 s at -20 dBFS
  speechAr = readWav16k(`${FIX}speech_ar.wav`); // ~2.9 s at -20 dBFS
  babble = readWav16k(`${FIX}babble.wav`); // 7 s of 4 overlapping voices
});

/** Plays `samples` through a gate-mode pipeline; returns events (with stream time) and the forwarded audio. */
async function play(samples, { agentSpeaking = () => false } = {}) {
  let t = 0;
  const events = [];
  const forwarded = [];
  const timeline = []; // forwarded blocks and events, in the order they happened
  const pipeline = new CallAudioPipeline({
    config: loadVadConfig({}),
    vad,
    sink: (b) => {
      forwarded.push(b);
      timeline.push({ audio: b });
    },
    onEvent: (e) => {
      events.push(e);
      timeline.push({ event: e });
    },
    agentSpeaking,
    clock: () => t,
  });
  for (let o = 0; o + 320 <= samples.length; o += 320) {
    t = ((o + 320) / 16000) * 1000;
    await pipeline.push(samples.subarray(o, o + 320));
  }
  await pipeline.flush();
  pipeline.close();
  return { events, forwarded: concat(...forwarded), timeline };
}

/** Audio forwarded after the last event of the given type. */
function audioAfterLast(timeline, type) {
  let idx = -1;
  timeline.forEach((x, i) => {
    if (x.event?.type === type) idx = i;
  });
  return timeline.slice(idx + 1).filter((x) => x.audio).map((x) => x.audio);
}

const starts = (events) => events.filter((e) => e.type === "speech_start");
const ends = (events) => events.filter((e) => e.type === "speech_end");

function withBackground(speech, noise, leadS = 2, tailS = 3) {
  const total = Math.round((leadS + speech.length / 16000 + tailS) * 16000);
  return { audio: mixInto(loopTo(noise, total), speech, leadS * 16000), speechEndMs: (leadS * 16000 + speech.length) / 16 };
}

test("noise only: steady noise never opens a turn and Gemini only receives silence", async () => {
  for (const kind of ["white", "pink", "fan"]) {
    const { events, forwarded } = await play(makeNoise(kind, 5, -30));
    assert.equal(starts(events).length, 0, `${kind} noise must not count as speech`);
    assert.ok(forwarded.every((s) => s === 0), `${kind} noise must be replaced by silence`);
  }
});

test("noise only: background talking (TV / people nearby) does not open a turn", async () => {
  const { events } = await play(concat(silence(0.5), scaleToDbfs(loopTo(babble, 16000 * 8), -35)));
  // The first ~0.5 s are allowed to be mistaken (the background level is still unknown), nothing after.
  const late = starts(events).filter((e) => e.atMs > 1500);
  assert.equal(late.length, 0, `background talking opened ${late.length} turns`);
});

test("quiet room: English speech opens one turn and closes it promptly", async () => {
  const { audio, speechEndMs } = withBackground(speechEn, makeNoise("white", 1, -70));
  const { events } = await play(audio);
  assert.ok(starts(events).length >= 1);
  const last = ends(events).at(-1);
  assert.ok(last, "the turn must end");
  assert.ok(Math.abs(last.atMs - speechEndMs) < 400, `estimated end ${last.atMs} vs real ${speechEndMs}`);
});

test("quiet room: Arabic speech is detected", async () => {
  const { audio } = withBackground(speechAr, makeNoise("white", 1, -70));
  const { events } = await play(audio);
  assert.ok(starts(events).length >= 1);
  assert.ok(ends(events).length >= 1);
});

test("fan / hum in the room: the turn closes ~0.8 s after the caller stops", async () => {
  const { audio, speechEndMs } = withBackground(speechEn, makeNoise("fan", 1, -32));
  const { events } = await play(audio);
  const last = ends(events).at(-1);
  assert.ok(last, "noise must not hold the turn open");
  const detectedAt = last.atMs + 24 * 32; // when the bridge actually decided
  assert.ok(detectedAt - speechEndMs < 1100, `turn closed ${detectedAt - speechEndMs} ms after speech ended`);
});

test("people talking in the background: the caller is still heard and the turn still closes", async () => {
  const { audio, speechEndMs } = withBackground(speechEn, scaleToDbfs(babble, -35));
  const { events, timeline } = await play(audio);
  assert.ok(starts(events).length >= 1, "the caller must be heard over the background");
  const last = ends(events).at(-1);
  assert.ok(last, "background talking must not hold the turn open");
  const detectedAt = last.atMs + 24 * 32;
  assert.ok(detectedAt - speechEndMs < 1300, `turn closed ${detectedAt - speechEndMs} ms after speech ended`);
  assert.ok(Math.abs(last.atMs - speechEndMs) < 400, `estimated end ${last.atMs} vs real ${speechEndMs}`);
  // After the turn closed, the background chatter is no longer sent to Gemini: only silence.
  // (Events are reported before the audio of the same block, so the first block after speech_end is the last
  // block of the turn itself.)
  const tail = audioAfterLast(timeline, "speech_end").slice(1);
  assert.ok(tail.length > 50, "the 3 s of chatter after the caller stopped were processed");
  assert.ok(tail.every((b) => b.every((s) => s === 0)), "chatter after the turn must be replaced by silence");
});

test("while the agent is talking, background noise does not interrupt it", async () => {
  const { events } = await play(makeNoise("pink", 4, -30), { agentSpeaking: () => true });
  assert.equal(events.filter((e) => e.type === "speech_start" && e.bargeIn).length, 0);
});

test("while the agent is talking, the caller speaking clearly does interrupt it", async () => {
  const { events } = await play(concat(silence(1), speechEn), { agentSpeaking: () => true });
  assert.ok(events.some((e) => e.type === "speech_start" && e.bargeIn));
});

/** Milliseconds of audio that reached Gemini (blocks that are not the silence sent outside turns). */
function sentMs(timeline) {
  return timeline.filter((x) => x.audio && x.audio.some((s) => s !== 0)).reduce((ms, x) => ms + x.audio.length / 16, 0);
}

for (const [room, noise] of [
  ["quiet room", () => makeNoise("white", 1, -70)],
  ["fan / hum", () => makeNoise("fan", 1, -35)],
  ["people talking in the background", () => scaleToDbfs(babble, -35)],
]) {
  test(`${room}: a long fluent sentence (6 s, no pauses) reaches Gemini complete, as one turn`, async () => {
    // The fixtures with their pauses squeezed out: continuous talking, the case that used to be cut after ~3 s.
    const fluent = concat(squeeze(speechEn), squeeze(speechAr), squeeze(speechEn)).subarray(0, 16000 * 6);
    const lead = 1.5;
    const { audio, speechEndMs } = withBackground(fluent, noise(), lead, 2);
    const { events, timeline } = await play(audio);
    assert.equal(starts(events).length, 1, `one turn, got ${JSON.stringify(events.filter((e) => e.type !== "start_rejected"))}`);
    assert.equal(ends(events).length, 1);
    assert.ok(Math.abs(ends(events)[0].atMs - speechEndMs) < 400, `ended at ${ends(events)[0].atMs}, speech ended ${speechEndMs}`);
    assert.ok(starts(events)[0].atMs <= lead * 1000 + 150, `turn started at ${starts(events)[0].atMs} ms`);
    const sent = sentMs(timeline);
    assert.ok(sent >= fluent.length / 16, `${sent} ms sent for ${fluent.length / 16} ms of speech: nothing dropped`);
  });
}

test("a sentence with a 600 ms pause in the middle stays one turn", async () => {
  const { audio } = withBackground(concat(squeeze(speechEn), silence(0.6), squeeze(speechAr)), makeNoise("white", 1, -70));
  const { events } = await play(audio);
  assert.equal(starts(events).length, 1);
  assert.equal(ends(events).length, 1);
});
