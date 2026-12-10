// Live head-to-head of the two ways to decide the caller's turns, against Gemini Live through the backend's
// /voice/live socket (the same path a WhatsApp call uses). A simulated caller is played in real time: background
// noise from the start, then a two-part question with a pause in the middle.
//
//   ours   - Gemini's own detection off (?turns=client); this bridge's VAD sends activity_start / activity_end and
//            only the caller's turns (what server.mjs does with VOICE_TURN_MODE=bridge).
//   google - Gemini's own detection (?turns=gemini, tuned by the backend's VOICE_LIVE_* settings) on raw audio.
//
// Per run it checks: did Gemini hear BOTH halves of the question, did the agent start talking before the caller
// finished (cut-off), how long the answer took after the question ended, and whether noise alone made it talk.
//
// Usage (inside the voice-bridge image, on the compose network, with the API running):
//   VOICE_LIVE_URL=ws://api:8000/api/v1/voice/live/<token> node tools/vad-live-test.mjs [scenario...] [--modes=ours,google] [--reps=N]
// Mint a token with app.api.voice.create_voice_call_token in the api container. Uses the tenant's Gemini key.
import WebSocket from "ws";
import { floatToPcm16Base64, resampleLinear } from "../audio/pcm.mjs";
import { CallAudioPipeline, loadVadConfig, SileroVad } from "../audio/vad.mjs";
import { concat, makeNoise, mixInto, readWav16k, scaleToDbfs, silence } from "../test/helpers/audio.mjs";

const BASE_URL = process.env.VOICE_LIVE_URL?.split("?")[0];
if (!BASE_URL) {
  console.error("Set VOICE_LIVE_URL=ws://api:8000/api/v1/voice/live/<token>");
  process.exit(2);
}
const args = process.argv.slice(2);
const reps = Number(args.find((a) => a.startsWith("--reps="))?.split("=")[1] ?? 1);
const modes = (args.find((a) => a.startsWith("--modes="))?.split("=")[1] ?? "ours,google").split(",");
const FIX = new URL("../test/fixtures/", import.meta.url).pathname;
const babble = readWav16k(`${FIX}babble.wav`);

// Two halves, said with a pause between them; each half has a word that shows whether Gemini heard it.
const PART1 = process.env.VAD_TEST_PART1 || "لو سمحت، كنت عايز أعرف مواعيد العمل عندكم إيه";
const PART2 = process.env.VAD_TEST_PART2 || "وكمان هل عندكم توصيل للبيت؟";
const HEARD1 = /مواعيد|ميعاد|المواعيد|مواعيدكم/;
const HEARD2 = /توصيل|بتوصل|توصلو|يوصل|دليفري/;
const PAUSE_MS = Number(process.env.VAD_TEST_PAUSE_MS || 600);

const vad = await SileroVad.load();
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
const url = (turns) => `${BASE_URL}?turns=${turns}`;

/** Trims leading/trailing near-silence (below -45 dBFS in 10 ms steps). */
function trim(x) {
  const loud = (o) => {
    let e = 0;
    for (let i = 0; i < 160 && o + i < x.length; i++) e += x[o + i] ** 2;
    return 10 * Math.log10(e / 160 + 1e-12) > -45;
  };
  let a = 0;
  let b = x.length - 160;
  while (a < b && !loud(a)) a += 160;
  while (b > a && !loud(b)) b -= 160;
  return x.slice(Math.max(0, a - 800), Math.min(x.length, b + 960));
}

/**
 * A sentence spoken by a natural voice: Gemini itself is asked to say it once and its audio is recorded. Robotic
 * test voices (espeak) are only half understood by Gemini, which makes its turn-taking erratic.
 */
async function recordSentence(text) {
  const ws = new WebSocket(url("gemini"));
  const chunks = [];
  const said = [];
  let ready = false;
  let turns = 0;
  ws.on("message", (raw) => {
    const msg = JSON.parse(raw.toString());
    if (msg.type === "ready") ready = true;
    else if (msg.type === "turn_complete") turns += 1;
    else if (turns === 1 && msg.type === "audio" && msg.data) chunks.push(Buffer.from(msg.data, "base64"));
    else if (turns === 1 && msg.type === "agent_transcript" && msg.text) said.push(msg.text);
  });
  await new Promise((res, rej) => {
    ws.once("open", res);
    ws.once("error", rej);
  });
  const deadline = Date.now() + 40000;
  while ((!ready || turns < 1) && Date.now() < deadline) await sleep(50); // let the greeting finish
  ws.send(JSON.stringify({ type: "text", text: `Say this sentence out loud exactly, word for word, and nothing else: "${text}"` }));
  while (turns < 2 && Date.now() < deadline) await sleep(50);
  ws.close();
  const pcm = Buffer.concat(chunks);
  const f = new Float32Array(pcm.length >> 1);
  for (let i = 0; i < f.length; i++) f[i] = pcm.readInt16LE(i * 2) / 32768;
  return { audio: scaleToDbfs(trim(resampleLinear(f, 24000, 16000)), -20), said: said.join("").trim() };
}

const part1 = await recordSentence(PART1);
const part2 = await recordSentence(PART2);
const speech = concat(part1.audio, silence(PAUSE_MS / 1000), part2.audio);
console.log(
  `caller question (${(speech.length / 16000).toFixed(1)} s, natural voice, ${PAUSE_MS} ms pause): "${part1.said}" ... "${part2.said}"`,
);

const SCENARIOS = {
  quiet: { label: "quiet room", noise: () => makeNoise("white", 1, -70), speech },
  fan: { label: "fan / AC hum", noise: () => makeNoise("fan", 1, -30), speech },
  tv: { label: "TV / people talking", noise: () => scaleToDbfs(babble, -33), speech },
  "tv-loud": { label: "loud TV (7 dB below caller)", noise: () => scaleToDbfs(babble, -27), speech },
  "tv-only": { label: "TV, caller silent", noise: () => scaleToDbfs(babble, -33), speech: null },
};
const chosen = args.filter((a) => !a.startsWith("--"));
const scenarioNames = chosen.length ? chosen : Object.keys(SCENARIOS);

async function runOnce(name, mode) {
  const sc = SCENARIOS[name];
  const ours = mode === "ours";
  const ws = new WebSocket(url(ours ? "client" : "gemini"));
  const t0 = Date.now();
  const now = () => Date.now() - t0;
  let ready = false;
  let greetingDone = false;
  let agentPlaybackUntil = 0; // simulated playback of the agent's voice on the caller's phone
  let speechStartAt = null;
  let speechEndAt = null;
  let earlyReplies = 0; // the agent started answering before the caller finished the question
  let firstReplyAt = null;
  const heard = [];
  const answer = [];
  const agentTurns = [];
  let inAgentTurn = false;

  ws.on("message", (raw) => {
    const msg = JSON.parse(raw.toString());
    if (msg.type === "ready") ready = true;
    else if (msg.type === "audio" && msg.data) {
      const ms = (Buffer.from(msg.data, "base64").length / 2 / 24000) * 1000;
      agentPlaybackUntil = Math.max(agentPlaybackUntil, now()) + ms;
      if (greetingDone && !inAgentTurn) {
        inAgentTurn = true;
        agentTurns.push(now());
        if (speechStartAt !== null && speechEndAt === null) earlyReplies += 1;
        if (speechEndAt !== null && firstReplyAt === null) firstReplyAt = now();
      }
    } else if (msg.type === "turn_complete") {
      greetingDone = true;
      inAgentTurn = false;
    } else if (msg.type === "interrupted") {
      inAgentTurn = false;
    } else if (msg.type === "user_transcript" && msg.text) heard.push(msg.text);
    else if (msg.type === "agent_transcript" && msg.text && speechStartAt !== null) answer.push(msg.text);
  });
  await new Promise((res, rej) => {
    ws.once("open", res);
    ws.once("error", rej);
  });
  const readyBy = Date.now() + 20000;
  while (!ready && ws.readyState === WebSocket.OPEN && Date.now() < readyBy) await sleep(20);
  if (!ready) {
    ws.terminate();
    return { name, mode, failed: "the voice session did not start" };
  }

  const sendJson = (obj) => ws.readyState === WebSocket.OPEN && ws.send(JSON.stringify(obj));
  let activityOpen = false;
  const send = (samples) => {
    if (ours && !activityOpen) return;
    sendJson({ type: "audio", data: floatToPcm16Base64(samples) });
  };
  const pipeline = ours
    ? new CallAudioPipeline({
        config: loadVadConfig({}),
        vad,
        sink: send,
        agentSpeaking: () => now() < agentPlaybackUntil + 300,
        onEvent: (ev) => {
          if (ev.type === "speech_start" && !activityOpen) {
            sendJson({ type: "activity_start" });
            activityOpen = true;
          } else if (ev.type === "speech_end" && activityOpen) {
            sendJson({ type: "activity_end" });
            activityOpen = false;
          }
        },
      })
    : null;

  // The caller's microphone is open from the start: background noise plays during the greeting too.
  const noise = sc.noise();
  let pos = 0;
  const nextChunk = (src) => {
    const out = new Float32Array(320);
    for (let i = 0; i < 320; i++) out[i] = src[(pos + i) % src.length];
    pos += 320;
    return out;
  };
  let speechPos = -1;
  let stopAt = Infinity;
  let next = Date.now();
  for (;;) {
    const t = now();
    if (t > 50000 || t > stopAt) break;
    // Start the question once the greeting has finished playing, plus a short pause.
    if (sc.speech && speechPos < 0 && greetingDone && t > agentPlaybackUntil + 800) {
      speechPos = 0;
      speechStartAt = t;
    }
    if (!sc.speech && greetingDone && stopAt === Infinity && t > agentPlaybackUntil + 300) stopAt = t + 12000;
    let chunk = nextChunk(noise);
    if (sc.speech && speechPos >= 0 && speechPos < sc.speech.length) {
      chunk = mixInto(chunk, sc.speech.subarray(speechPos, speechPos + 320));
      speechPos += 320;
      if (speechPos >= sc.speech.length) {
        speechEndAt = now();
        stopAt = speechEndAt + 15000;
      }
    }
    if (pipeline) pipeline.push(chunk);
    else send(chunk);
    if (firstReplyAt !== null && now() > firstReplyAt + 3000) break; // long enough to read the answer
    next += 20;
    await sleep(Math.max(0, next - Date.now()));
  }
  pipeline?.close();
  ws.close();

  const heardText = heard.join("").trim();
  if (!sc.speech) return { name, mode, falseResponses: agentTurns.length, heard: heardText };
  return {
    name,
    mode,
    heardBoth: HEARD1.test(heardText) && HEARD2.test(heardText),
    earlyReplies,
    replyLatencyMs: firstReplyAt === null ? null : firstReplyAt - speechEndAt,
    heard: heardText,
    answer: answer.join("").trim().slice(0, 100),
  };
}

const results = [];
for (const name of scenarioNames) {
  for (let rep = 0; rep < reps; rep++) {
    for (const mode of modes) {
      process.stdout.write(`running ${name} / ${mode} ... `);
      const r = await runOnce(name, mode);
      results.push(r);
      console.log(JSON.stringify(r));
      await sleep(1500);
    }
  }
}

const median = (xs) => {
  const s = [...xs].sort((a, b) => a - b);
  return s.length ? s[Math.floor((s.length - 1) / 2)] : null;
};
console.log(`\n${"scenario".padEnd(30)}${"mode".padEnd(8)}result`);
for (const name of scenarioNames) {
  for (const mode of modes) {
    const rs = results.filter((r) => r.name === name && r.mode === mode && !r.failed);
    const failed = results.filter((r) => r.name === name && r.mode === mode && r.failed).length;
    let line;
    if (!SCENARIOS[name].speech) {
      line = `agent talked on its own ${rs.reduce((n, r) => n + r.falseResponses, 0)}x in ${rs.length} runs`;
    } else {
      const lat = rs.map((r) => r.replyLatencyMs).filter((x) => x !== null);
      line =
        `heard the whole question ${rs.filter((r) => r.heardBoth).length}/${rs.length}, ` +
        `cut in mid-question ${rs.filter((r) => r.earlyReplies > 0).length}/${rs.length}, ` +
        `no answer ${rs.filter((r) => r.replyLatencyMs === null).length}/${rs.length}, ` +
        `answer after ${lat.length ? `${median(lat)} ms (median)` : "-"}`;
    }
    if (failed) line += `, ${failed} sessions failed`;
    console.log(`${SCENARIOS[name].label.padEnd(30)}${mode.padEnd(8)}${line}`);
  }
}
process.exit(0);
