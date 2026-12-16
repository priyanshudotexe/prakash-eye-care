import { $, api, el } from "./common.js";
const LINES = ["haan", "nahi", "appointment chahiye", "pehla", "motiyabind ka operation karana hai",
  "agli jaanch kab hai", "mera parcha samjhao", "aankh mein jalan hai", "achanak dikhai nahi de raha",
  "kisi se baat karao", "phir se boliye"];
let call = null, patients = [], busy = false;

function voice() { // only voices stored on this computer: nothing is sent out
  return window.speechSynthesis?.getVoices().find(v => v.lang.startsWith("hi") && v.localService);
}
function checkVoice() {
  $("aloud").disabled = !voice();
  $("aloud").parentElement.title = voice() ? "" : "This browser has no Hindi voice installed";
}
function bubble(who, text) {
  $("talk").append(el("div", { className: who === "system" ? "system" : "said " + who, lang: who === "system" ? "en" : "hi", textContent: text }));
  $("talk").scrollTop = $("talk").scrollHeight;
}
function controls() {
  for (const id of ["say", "send"]) $(id).disabled = !call || busy;
  for (const b of $("chips").children) b.disabled = !call || busy;
  $("hang").disabled = !call; $("start").disabled = $("phone").disabled = !!call || busy;
}
const ENDINGS = { transferred: "Forwarded to the operator", callback: "Ended. The hospital will call back", booked: "Ended with a booking",
  dropped: "Caller hung up", completed: "Call ended", wrong_person: "Ended. Wrong person", do_not_call: "Ended. No more calls to this patient" };
function show(result) {
  if (result.reply) {
    bubble("agent", result.reply);
    if ($("aloud").checked && voice()) {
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
const say = text => act(async () => { bubble("caller", text); show(await api(`calls/${call}/say`, { text })); });
function who() {
  const p = patients.find(p => p.phone === $("phone").value);
  $("who").replaceChildren(...(p ? [el("p", {}, el("b", { textContent: p.name })),
    el("div", { textContent: `Village: ${p.village}. Born: ${p.birth_year}.` }),
    el("div", { className: "soft", textContent: "The agent asks for one of these before sharing anything from the record." }),
    p.surgery_advised ? el("div", { textContent: "The doctor has advised cataract surgery." }) : null,
    p.glaucoma_listed ? el("div", { textContent: "On the glaucoma list." }) : null].filter(Boolean)
    : [el("p", { textContent: "A new caller. The hospital has no record of this number." })]));
}
$("start").onclick = () => act(async () => { $("talk").replaceChildren(); show(await api("calls", { phone: $("phone").value })); });
$("hang").onclick = () => act(async () => { window.speechSynthesis?.cancel(); show(await api(`calls/${call}/hangup`, {})); });
$("form").onsubmit = e => { e.preventDefault(); const t = $("say").value.trim(); if (t && call && !busy) { $("say").value = ""; say(t); } };
$("phone").onchange = who;
$("chips").append(...LINES.map(t => el("button", { type: "button", textContent: t, onclick: () => say(t) })));
window.speechSynthesis?.addEventListener("voiceschanged", checkVoice);
checkVoice(); controls();
await act(async () => {
  patients = await api("demo-patients");
  $("phone").append(...patients.map(p => el("option", { value: p.phone, textContent: `${p.name} (${p.phone})` })),
    el("option", { value: "9111111111", textContent: "New caller (9111111111)" }));
  const dial = new URLSearchParams(location.search).get("dial");
  if (dial) {
    history.replaceState(null, "", "/");
    $("title").textContent = "The hospital is calling you";
    const result = await api(`outbound/${encodeURIComponent(dial)}/dial`, {});
    $("phone").value = result.phone;
    show(result);
  }
  who();
});
