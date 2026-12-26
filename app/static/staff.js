import { $, api, button, day, el, header, item, line, plain, when } from "./common.js";
const act_button = (text, work, main) => button(text, () => act(work), main);
function list(id, rows, empty) { $(id).replaceChildren(...(rows.length ? rows : [line(empty, "soft")])); }

async function act(work) {
  $("problem").textContent = "";
  try { await work(); await load(); } catch (e) { $("problem").textContent = e.message; $("problem").scrollIntoView({ block: "center" }); }
}
function scanCard(s) {
  const done = s.status !== "pending";
  if (done) return item(line(`${s.name}: ${s.status}`), ...s.items.map(i => line(`${i.medicine}, ${i.eye} eye, ${i.drops} drop, ${i.times_per_day} times a day, ${i.days} days`, "soft")));
  const rows = s.items.map(i => {
    const box = (label, key, type) => el("label", { textContent: label }, el("input", { name: key, type, min: 1, value: i[key] ?? "" }));
    const eye = el("select", { name: "eye" }, ...["", "right", "left", "both"].map(v => el("option", { value: v, textContent: v || "choose" })));
    eye.value = i.eye ?? "";
    return el("div", { className: "drug" }, box("Medicine", "medicine", "text"), el("label", { textContent: "Eye" }, eye),
      box("Drops", "drops", "number"), box("Times a day", "times_per_day", "number"), box("Days", "days", "number"));
  });
  const values = () => rows.map(r => Object.fromEntries([...r.querySelectorAll("input,select")].map(f =>
    [f.name, f.type === "number" ? (f.value === "" ? null : Number(f.value)) : f.value || null])));
  const card = item(line(`${s.name}: waiting for approval`), el("div", { className: "scan soft", textContent: s.raw_text }), ...rows,
    rows.length ? null : line("No numbered medicine lines were found.", "soft"),
    el("div", { className: "row" }, rows.length ? act_button("Approve", () => api(`prescriptions/${s.id}/approve`, { items: values() }), true) : null,
      act_button("Reject", () => api(`prescriptions/${s.id}/reject`, {}))));
  card.dataset.pending = "1";
  return card;
}
// One card per topic: what callers hear now, and the new version waiting for the doctor.
function wording(all) {
  const topics = [...new Set(all.map(p => p.topic))];
  $("wording").replaceChildren(...topics.map(topic => {
    const versions = all.filter(p => p.topic === topic), now = versions.find(p => p.approved_by);
    const waiting = versions[0].approved_by ? null : versions[0];
    const box = el("textarea", { className: "short", lang: "hi", maxLength: 500, value: (waiting || now).text });
    box.setAttribute("aria-label", `New wording: ${plain(topic)}`);
    const old = versions.filter(p => p.approved_by && p !== now);
    return item(el("b", { textContent: plain(topic) }),
      now ? line(`Callers hear: ${now.text}`) : line("Nothing approved: callers go to a person instead."),
      now ? line(`Version ${now.version}, approved by ${now.approved_by}, ${day(now.approved_on)}`, "soft") : null,
      waiting ? el("div", { className: "waiting" }, line(`Waiting for the doctor: ${waiting.text}`),
        line(waiting.written_by ? `Written by ${waiting.written_by}` : "Placeholder that came with the program", "soft"),
        el("div", { className: "row" }, me.role === "doctor" ? act_button("Approve this wording", () => api(`wording/${topic}/approve`, { text: waiting.text }), true) : null,
          now ? act_button("Discard", () => api(`wording/${topic}/discard`, {})) : null)) : null,
      el("details", {}, el("summary", { textContent: "Write a new version" }), box,
        act_button("Save for approval", () => api(`wording/${topic}`, { text: box.value }))),
      old.length ? el("details", {}, el("summary", { textContent: `Older versions (${old.length})` }),
        ...old.map(p => line(`${p.version}. ${p.text} (${p.approved_by}, ${day(p.approved_on)})`, "soft"))) : null);
  }));
}
async function load() {
  const d = await api("staff");
  const names = { agent_on: "Agent answers calls", operator_free: "Operator is free to take calls", any_hour: "Demo: allow calls at any hour" };
  $("switches").replaceChildren(...Object.entries(d.switches).map(([k, on]) =>
    el("label", {}, el("input", { type: "checkbox", checked: on, onchange: e => act(() => api(`switches/${k}`, { on: e.target.checked })) }), " " + names[k])));
  $("calendar").textContent = d.calendar === "google" ? "Connected to the doctor's Google Calendar." : d.calendar === "demo" ? "Using the demo calendar, not Google." : `${d.calendar}. Callers who want a booking go to a person.`;
  $("calendar").classList.toggle("bad", !["google", "demo"].includes(d.calendar));
  list("handovers", d.handovers.map(h => {
    const node = item(el("b", { textContent: `${h.urgency === "urgent" ? "Urgent: " : ""}${h.reason}` }), line(h.summary),
      line(`${h.phone}, ${when(h.created_at)}, ${h.live ? "call forwarded" : "call back needed"}`, "soft"), act_button("Done", () => api(`handovers/${h.id}/resolve`, {})));
    if (h.urgency === "urgent") node.classList.add("urgent");
    return node;
  }), "Nobody is waiting.");
  list("appointments", d.appointments.map(a => item(el("b", { textContent: when(a.start) }), line(`${a.name}, ${a.type}`), line(a.phone, "soft"),
    act_button("Cancel booking", async () => { if (confirm(`Cancel ${a.name}, ${when(a.start)}? The patient is not told automatically.`)) await api(`appointments/${a.id}/cancel`, {}); }))), "No bookings yet. Make one from the call page.");
  const reason = { follow_up: "Missed follow-up", glaucoma: "Glaucoma check due" };
  list("outbound", d.outbound.map(o => item(el("div", { className: "row" }, el("b", { textContent: o.name }), el("span", { textContent: reason[o.reason] }),
    el("span", { className: "tag", textContent: `${plain(o.status)}, tried ${o.attempts}` }),
    ["queued", "retry"].includes(o.status) ? el("a", { href: `/?dial=${o.id}`, textContent: "Make this call and play the patient" }) : null))), "No calls waiting.");
  if (!$("patient").options.length) {
    $("patient").append(...d.patients.map(p => el("option", { value: p.id, textContent: p.name })));
    if (d.demo) $("document").value = d.sample;
    $("photos").hidden = !d.scanner; $("typed").open = !d.scanner;
  }
  list("scans", d.prescriptions.map(scanCard), "No prescriptions yet.");
  if (!$("wording").contains(document.activeElement)) wording(d.playbooks);
  list("calls", d.calls.map(c => item(el("details", {}, el("summary", { textContent: `${when(c.started_at)}, ${c.direction === "in" ? "from" : "to"} ${c.phone}: ${plain(c.outcome)}` }),
    ...c.transcript.map(t => line(`${t.who === "agent" ? "Agent" : "Caller"}: ${t.text}`))))), "No calls yet.");
}
$("jobs").onclick = () => act(async () => { const r = await api("jobs/run", {}); $("found").textContent = `Added ${r.follow_ups} follow-up and ${r.glaucoma} glaucoma calls.`; });
$("read").onclick = () => act(async () => {
  const photo = $("photo").files[0];
  if (!photo) throw new Error("Choose a photo first.");
  const form = new FormData(); form.append("patient_id", $("patient").value); form.append("photo", photo);
  $("read").disabled = true; $("read").textContent = "Reading…";
  try { await api("prescriptions/photo", form); $("photo").value = ""; } finally { $("read").disabled = false; $("read").textContent = "Read photo"; }
});
$("scan").onclick = () => act(() => api("prescriptions", { patient_id: Number($("patient").value), document: $("document").value }));
const me = await header();
await act(async () => {});
