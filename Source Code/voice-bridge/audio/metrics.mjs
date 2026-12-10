// Per-call turn metrics: how long the caller waits between finishing a sentence and hearing the agent.

export class CallMetrics {
  #pendingSpeechEndAt = null;
  latencies = [];
  bargeIns = 0;
  rejectedStarts = 0;
  rejectedWhileAgent = 0;
  speechTurns = 0;

  /** The caller's speech ended at `atMs` (estimated real end, not the detection time). */
  speechEnded(atMs) {
    this.speechTurns += 1;
    this.#pendingSpeechEndAt = atMs;
  }

  /** The caller started speaking again before the agent answered: the previous wait no longer counts. */
  speechStarted() {
    this.#pendingSpeechEndAt = null;
  }

  /** First agent audio frame of a response. Returns the reply latency in ms, or null if none was pending. */
  agentAudio(nowMs) {
    if (this.#pendingSpeechEndAt === null) return null;
    const latency = Math.max(0, Math.round(nowMs - this.#pendingSpeechEndAt));
    this.#pendingSpeechEndAt = null;
    this.latencies.push(latency);
    return latency;
  }

  rejected(agentSpeaking) {
    this.rejectedStarts += 1;
    if (agentSpeaking) this.rejectedWhileAgent += 1;
  }

  summary() {
    const sorted = [...this.latencies].sort((a, b) => a - b);
    const pick = (q) => (sorted.length ? sorted[Math.min(sorted.length - 1, Math.floor(q * sorted.length))] : null);
    return {
      turns: this.speechTurns,
      replies: sorted.length,
      medianMs: pick(0.5),
      maxMs: sorted.length ? sorted[sorted.length - 1] : null,
      bargeIns: this.bargeIns,
      ignoredNoiseStarts: this.rejectedStarts,
      ignoredWhileAgentSpoke: this.rejectedWhileAgent,
    };
  }
}
