import { $, api, el, header } from "./common.js";
import { voiceCall } from "./voice.js";
const LINES = ["haan", "nahi", "appointment chahiye", "subah 11 baje", "koi bhi samay", "motiyabind ka operation karana hai",
  "agli jaanch kab hai", "mera parcha samjhao", "aankh mein jalan hai", "achanak dikhai nahi de raha",
  "kisi se baat karao", "phir se boliye"];
let call = null, patients = [], busy = false, line = null, dial = null;

function voice() { // only voices stored on this computer: nothing is sent out
  return window.speechSynthesis?.getVoices().find(v => v.lang.startsWith("hi") && v.localService);
}
function checkVoice() {
  controls();
  $("aloud").parentElement.title = voice() ? "" : "This browser has no Hindi voice installed";
}
function bubble(who, text) {
  $("talk").append(el("div", { className: who === "system" ? "system" : "said " + who, lang: who === "system" ? "en" : "hi", textContent: text }));
  $("talk").scrollTop = $("talk").scrollHeight;
}
function controls() {
  for (const id of ["say", "send"]) $(id).disabled = !call || busy;
  for (const b of $("chips").children) b.disabled = !call || busy;
  $("hang").disabled = !call; $("start").disabled = !!call || !!line || busy;
  $("phone").disabled = $("start").disabled || !!dial;
  $("speak").disabled = $("start").disabled || !$("speak").dataset.ready;
  $("aloud").disabled = !voice() || !!line;
}
const ENDINGS = { transferred: "Forwarded to the operator", callback: "Ended. The hospital will call back", booked: "Ended with a booking",
  dropped: "Caller hung up", completed: "Call ended", wrong_person: "Ended. Wrong person", do_not_call: "Ended. No more calls to this patient" };
function show(result) {
  if (result.reply) {
    bubble("agent", result.reply);
    if (!line && $("aloud").checked && voice()) {
      speechSynthesis.cancel();
      speechSynthesis.speak(Object.assign(new SpeechSynthesisUtterance(result.reply), { voice: voice(), lang: "hi-IN", rate: .9 }));
    }
  }
  $("did").replaceChildren(
    el("div", { textContent: "Tools: " + (result.tools.join(", ") || "none yet") }),
    el("div", { textContent: "Approved wording: " + (result.playbooks.join(", ") || "none yet") }));
  call = result.ended ? null : result.id;
  if (result.ended) bubble("system", ENDINGS[result.outcome] || "Call ended");
}
async function act(work) {
  busy = true; $("problem").textContent = ""; controls();
  try { await work(); } catch (e) { $("problem").textContent = e.message; }
  busy = false; controls(); if (call) $("say").focus();
}
function heard(m) {
  if (m.type === "heard") bubble("caller", m.text);
  if (m.type === "update") { $("phone").value = m.phone; who(); show(m); }
  if (m.type === "error") $("problem").textContent = m.message;
  controls();
}
function lineClosed() {
  if (call) bubble("system", "Call ended");
  line = call = null; controls();
}
const say = text => line ? line.say(text) : act(async () => { bubble("caller", text); show(await api(`calls/${call}/say`, { text })); });
function who() {
  const p = patients.find(p => p.phone === $("phone").value);
  $("who").replaceChildren(...(p ? [el("p", {}, el("b", { textContent: p.name })),
    el("div", { textContent: `Village: ${p.village}. Born: ${p.birth_year}.` }),
    el("div", { className: "soft", textContent: "The agent asks for one of these before sharing anything from the record." }),
    p.recent_surgery ? el("div", { textContent: "Had eye surgery recently, so any eye problem goes to a person." }) : null,
    p.surgery_advised ? el("div", { textContent: "The doctor has advised cataract surgery." }) : null,
    p.glaucoma_listed ? el("div", { textContent: "On the glaucoma list." }) : null].filter(Boolean)
    : [el("p", { textContent: "A new caller. The hospital has no record of this number." })]));
}
$("start").onclick = () => act(async () => {
  $("talk").replaceChildren();
  const outbound = dial, phone = $("phone").value;
  if ($("speak").checked) line = await voiceCall(outbound ? { outbound } : { phone }, heard, lineClosed);
  else show(outbound ? await api(`outbound/${encodeURIComponent(outbound)}/dial`, {}) : await api("calls", { phone }));
  dial = null; $("start").textContent = "Start call"; $("title").textContent = outbound ? "The hospital called you" : "Call the hospital";
});
$("hang").onclick = () => line ? line.hangUp() : act(async () => { window.speechSynthesis?.cancel(); show(await api(`calls/${call}/hangup`, {})); });
$("form").onsubmit = e => { e.preventDefault(); const t = $("say").value.trim(); if (t && call && !busy) { $("say").value = ""; say(t); } };
$("phone").onchange = who;
$("chips").append(...LINES.map(t => el("button", { type: "button", textContent: t, onclick: () => say(t) })));
window.speechSynthesis?.addEventListener("voiceschanged", checkVoice);
checkVoice(); controls();
header();
await act(async () => {
  patients = await api("demo-patients");
  $("phone").append(el("option", { value: "9111111111", textContent: "New caller (9111111111)" }),
    ...patients.map(p => el("option", { value: p.phone, textContent: `${p.name} (${p.phone})` })));
  dial = new URLSearchParams(location.search).get("dial");
  if (dial) {
    history.replaceState(null, "", "/");
    $("title").textContent = "The hospital is calling you";
    $("start").textContent = "Answer";
    const row = (await api("staff")).outbound.find(o => String(o.id) === dial);
    if (row) $("phone").value = row.phone;
  }
  who();
  const services = await api("voice");
  if (services.available) $("speak").dataset.ready = "1";
  $("speak").checked = !!$("speak").dataset.ready;
  $("voicenote").textContent = $("speak").checked
    ? "Speaking sends your voice to Sarvam. Do not use real patient details."
    : "To speak instead of typing, add a Sarvam key. The README explains how.";
  $("voicenote").textContent += services.gemini ? " What the caller says also goes to Google Gemini, except names and identity answers."
    : " Gemini is off, so simple keyword rules are used.";
});
