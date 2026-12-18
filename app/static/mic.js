// Sends microphone audio in small pieces (16-bit, 16 kHz).
registerProcessor("mic", class extends AudioWorkletProcessor {
  constructor() { super(); this.held = []; }
  process([input]) {
    if (input[0]) for (const v of input[0]) this.held.push(Math.max(-1, Math.min(1, v)) * 32767);
    if (this.held.length >= 320) {
      const out = Int16Array.from(this.held); this.held = [];
      this.port.postMessage(out.buffer, [out.buffer]);
    }
    return true;
  }
});
