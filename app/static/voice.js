// One spoken call. on(message) gets the server's JSON; closed() runs once at the end.
export async function voiceCall(query, on, closed) {
  let stream;
  try {
    stream = await navigator.mediaDevices.getUserMedia({ audio: { channelCount: 1, echoCancellation: true, noiseSuppression: true, autoGainControl: false } });
  } catch { throw new Error("The microphone is blocked or missing. Allow it in the browser, or untick “Speak” and type."); }
  const input = new AudioContext({ sampleRate: 16000 }), output = new AudioContext();
  const playing = new Set();
  let next = 0, done = false, ws;
  const finish = () => {
    if (done) return;
    done = true;
    stream.getTracks().forEach(t => t.stop());
    input.close();
    // Let the last sentence finish before closing the speaker.
    setTimeout(() => { output.close(); closed(); }, Math.max(0, next - output.currentTime) * 1000 + 100);
  };
  const silence = () => { playing.forEach(s => s.stop()); playing.clear(); next = 0; };
  try {
    await input.audioWorklet.addModule("/static/mic.js");
    ws = new WebSocket(`ws://${location.host}/api/voice?${new URLSearchParams(query)}`);
    ws.binaryType = "arraybuffer";
    await new Promise((ok, no) => { ws.onopen = ok; ws.onerror = () => no(new Error("The call could not connect. Is the demo still running?")); });
  } catch (e) { stream.getTracks().forEach(t => t.stop()); input.close(); output.close(); throw e; }
  const mic = new AudioWorkletNode(input, "mic");
  mic.port.onmessage = e => ws.readyState === 1 && ws.send(e.data);
  input.createMediaStreamSource(stream).connect(mic);
  ws.onclose = finish;
  ws.onmessage = e => {
    if (typeof e.data === "string") {
      const m = JSON.parse(e.data);
      return m.type === "clear" ? silence() : on(m);
    }
    const pcm = new Int16Array(e.data);
    if (!pcm.length) return;
    const buffer = output.createBuffer(1, pcm.length, 24000);
    buffer.copyToChannel(Float32Array.from(pcm, v => v / 32768), 0);
    const source = output.createBufferSource();
    source.buffer = buffer; source.connect(output.destination);
    next = Math.max(next, output.currentTime + .08);
    source.start(next); next += buffer.duration;
    playing.add(source); source.onended = () => playing.delete(source);
  };
  return { say: text => ws.send(JSON.stringify({ say: text })), hangUp: () => { silence(); ws.close(); } };
}
