// Debug helper: prints the turn events and levels for speech over background chatter.
import { CallAudioPipeline, loadVadConfig, SileroVad } from "../audio/vad.mjs";
import { loopTo, mixInto, readWav16k, scaleToDbfs } from "../test/helpers/audio.mjs";
const level = Number(process.argv[2] ?? -35);
const vad = await SileroVad.load();
const speech = readWav16k("test/fixtures/speech_en.wav");
const babble = scaleToDbfs(readWav16k("test/fixtures/babble.wav"), level);
const total = Math.round((2 + speech.length / 16000 + 3) * 16000);
const audio = mixInto(loopTo(babble, total), speech, 32000);
let t = 0;
const p = new CallAudioPipeline({ config: loadVadConfig({}), vad, sink: () => {}, onEvent: (e) => console.log(JSON.stringify({ ...e, atMs: Math.round(e.atMs), t })), clock: () => t });
for (let o = 0; o + 320 <= audio.length; o += 320) { t = ((o + 320) / 16); await p.push(audio.subarray(o, o + 320)); }
await p.flush();
console.log("speech from 2000ms to", Math.round(2000 + speech.length / 16), "ms; total", Math.round(total / 16));
