// Unit tests for the turn-taking logic, with plain numbers (no model).
import assert from "node:assert/strict";
import { test } from "node:test";
import { CallMetrics } from "../audio/metrics.mjs";
import { BLOCK_MS, BLOCK_SAMPLES, loadVadConfig, TurnGate } from "../audio/vad.mjs";

const config = loadVadConfig({}); // defaults

/** A 32 ms block of a sine wave at the given level (dBFS). */
function blockAt(db) {
  const amp = 10 ** (db / 20) * Math.SQRT2;
  const b = new Float32Array(BLOCK_SAMPLES);
  for (let i = 0; i < b.length; i++) b[i] = amp * Math.sin((2 * Math.PI * 220 * i) / 16000);
  return b;
}

function run(gate, steps, ctx = {}) {
  const events = [];
  const outputs = [];
  steps.forEach(([prob, db], i) => {
    const r = gate.step(prob, blockAt(db), { nowMs: i * BLOCK_MS, ...ctx });
    for (const e of r.events) events.push({ ...e, index: i });
    outputs.push(...r.output);
  });
  return { events, outputs };
}

const repeat = (n, step) => Array.from({ length: n }, () => step);

test("defaults: the bridge decides turns; 96 ms to start, 800 ms of silence to end, 256 ms barge-in", () => {
  assert.equal(config.turnMode, "bridge");
  assert.equal(config.mode, "gate");
  assert.equal(config.startBlocks, 3);
  assert.equal(config.endBlocks, 25);
  assert.equal(config.bargeInBlocks, 8);
  assert.equal(loadVadConfig({ VOICE_TURN_MODE: "gemini" }).mode, "observe");
});

test("speech starts after 3 confident blocks and ends after 25 quiet ones (800 ms)", () => {
  const gate = new TurnGate(config);
  const { events } = run(gate, [...repeat(20, [0.02, -70]), ...repeat(15, [0.95, -20]), ...repeat(27, [0.05, -70])]);
  const types = events.map((e) => e.type);
  assert.deepEqual(types, ["speech_start", "speech_end"]);
  assert.equal(events[0].index, 22); // 3rd speech block
  assert.equal(events[0].bargeIn, false);
  assert.equal(events[1].index, 35 + 24); // 25th quiet block
  assert.equal(events[1].reason, "silence");
  assert.equal(events[1].durationMs, 15 * BLOCK_MS);
  // The estimated end is the first quiet block, not the detection moment.
  assert.equal(events[1].atMs, 35 * BLOCK_MS);
});

test("noise that does not sound like speech never opens a turn and is forwarded as silence", () => {
  const gate = new TurnGate(config);
  const { events, outputs } = run(gate, repeat(60, [0.1, -25]));
  assert.equal(events.length, 0);
  assert.equal(outputs.length, 60);
  assert.ok(outputs.every((b) => b.every((s) => s === 0)));
});

test("a short click or cough (2 blocks) is rejected", () => {
  const gate = new TurnGate(config);
  const { events } = run(gate, [...repeat(20, [0.02, -70]), [0.9, -20], [0.9, -20], ...repeat(10, [0.02, -70])]);
  assert.deepEqual(events.map((e) => e.type), ["start_rejected"]);
  assert.equal(gate.speaking, false);
});

test("pre-roll: the blocks heard before the decision are forwarded with the first speech", () => {
  const gate = new TurnGate(config);
  const steps = [...repeat(20, [0.02, -70]), ...repeat(3, [0.95, -20])];
  const { outputs } = run(gate, steps);
  // 20 silent blocks forwarded as zeros, then the 2 undecided speech blocks as zeros, then the pre-roll burst
  // (the last quiet blocks + the 3 speech blocks).
  assert.equal(outputs.length, 20 + 2 + config.prerollBlocks);
  const last = outputs[outputs.length - 1];
  assert.ok(last.some((s) => s !== 0));
});

test("while the agent talks, only strong and sustained speech barges in", () => {
  const gate = new TurnGate(config);
  const weak = run(gate, [...repeat(20, [0.02, -70]), ...repeat(20, [0.7, -20])], { agentSpeaking: true });
  assert.ok(!weak.events.some((e) => e.type === "speech_start"), "0.7 is below the barge-in threshold");

  const gate2 = new TurnGate(config);
  const short = run(gate2, [...repeat(20, [0.02, -70]), ...repeat(5, [0.95, -20]), [0.02, -70]], { agentSpeaking: true });
  assert.ok(!short.events.some((e) => e.type === "speech_start"), "160 ms is too short to interrupt");

  const gate3 = new TurnGate(config);
  const real = run(gate3, [...repeat(20, [0.02, -70]), ...repeat(8, [0.95, -20])], { agentSpeaking: true });
  const start = real.events.find((e) => e.type === "speech_start");
  assert.ok(start);
  assert.equal(start.bargeIn, true);
});

test("background talking (TV, people) at a steady level is learned as background and ignored", () => {
  const gate = new TurnGate(config);
  // 2 s of background chatter that sounds exactly like speech, but at -35 dBFS.
  const background = run(gate, repeat(63, [0.98, -35]));
  assert.ok(!background.events.some((e) => e.type === "speech_start"));
  assert.ok(Math.abs(gate.noiseFloorDb - -35) < 1);
});

test("the caller is heard over background talking, and the turn ends when only the background is left", () => {
  const gate = new TurnGate(config);
  const steps = [
    ...repeat(63, [0.98, -35]), // background chatter
    ...repeat(30, [0.99, -20]), // caller speaks over it (15 dB louder)
    ...repeat(30, [0.98, -35]), // caller stops, chatter goes on
  ];
  const { events } = run(gate, steps);
  const start = events.find((e) => e.type === "speech_start");
  const end = events.find((e) => e.type === "speech_end");
  assert.ok(start && end, "one full turn");
  assert.equal(start.index, 63 + 2);
  assert.equal(end.index, 93 + 24, "turn ends 800 ms after the caller stops, even though the chatter continues");
});

/** Speech-like blocks: syllables (-20 dB) and dips (-32 dB), with a short breath (-60 dB, not speech) every 40. */
function sentence(n) {
  return Array.from({ length: n }, (_, i) => (i % 40 >= 36 ? [0.1, -60] : i % 4 < 2 ? [0.97, -20] : [0.9, -32]));
}

test("a long sentence (10 s) is one turn: the caller's own voice never becomes the background", () => {
  const gate = new TurnGate(config);
  const { events } = run(gate, [...repeat(30, [0.02, -70]), ...sentence(312), ...repeat(30, [0.02, -70])]);
  assert.deepEqual(events.map((e) => e.type), ["speech_start", "speech_end"], JSON.stringify(events));
  assert.equal(events[1].index, 30 + 312 + 24, "ends 800 ms after the sentence, not in the middle");
  assert.ok(gate.noiseFloorDb < -65, `background stays at the room level, got ${gate.noiseFloorDb}`);
});

test("pauses and breaths shorter than 800 ms stay inside the turn", () => {
  const gate = new TurnGate(config);
  const steps = [...repeat(30, [0.02, -70]), ...sentence(30), ...repeat(20, [0.02, -70]), ...sentence(30), ...repeat(30, [0.02, -70])];
  const { events } = run(gate, steps);
  assert.deepEqual(events.map((e) => e.type), ["speech_start", "speech_end"], "a 640 ms pause does not split it");
});

test("a held vowel or 'mmm' (steady speech) does not end the turn", () => {
  const gate = new TurnGate(config);
  const { events } = run(gate, [...repeat(30, [0.02, -70]), ...sentence(10), ...repeat(60, [0.9, -22])]);
  assert.deepEqual(events.map((e) => e.type), ["speech_start"]);
  assert.equal(gate.speaking, true);
});

test("a loud steady sound cannot start a turn, even if the model calls it speech (no speech rhythm)", () => {
  const gate = new TurnGate(config);
  // A machine switches on (not speech-like at first), then stays perfectly steady while the model scores it 0.9.
  const { events } = run(gate, [...repeat(30, [0.02, -70]), ...repeat(10, [0.2, -20]), ...repeat(60, [0.9, -20])]);
  assert.ok(!events.some((e) => e.type === "speech_start"), JSON.stringify(events));
});

test("a turn held open by something loud ends at the 15 s limit and the room is measured again", () => {
  const gate = new TurnGate(config);
  const { events } = run(gate, [...repeat(30, [0.02, -70]), ...sentence(10), ...repeat(500, [0.9, -20])]);
  const end = events.find((e) => e.type === "speech_end");
  assert.ok(end, "the turn must end");
  assert.equal(end.reason, "max_length");
  assert.equal(gate.speaking, false);
});

test("metrics: reply latency is measured from the end of the caller's speech", () => {
  const m = new CallMetrics();
  m.speechEnded(1000);
  assert.equal(m.agentAudio(1650), 650);
  assert.equal(m.agentAudio(1700), null, "only the first chunk of a reply counts");
  m.speechEnded(5000);
  m.speechStarted(); // caller kept talking: no reply was owed yet
  assert.equal(m.agentAudio(9000), null);
  m.rejected(true);
  m.bargeIns += 1;
  assert.deepEqual(m.summary(), {
    turns: 2,
    replies: 1,
    medianMs: 650,
    maxMs: 650,
    bargeIns: 1,
    ignoredNoiseStarts: 1,
    ignoredWhileAgentSpoke: 1,
  });
});
