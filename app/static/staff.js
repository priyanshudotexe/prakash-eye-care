import { $, api, el, header } from "./common.js";
const when = iso => new Date(iso).toLocaleString("en-IN", { timeZone: "Asia/Kolkata", weekday: "short", day: "numeric", month: "short", hour: "numeric", minute: "2-digit" });
const plain = s => s.replaceAll("_", " ");
const button = (text, work, main) => el("button", { textContent: text, className: main ? "main" : "", onclick: () => act(work) });
const item = (...c) => el("div", { className: "item" }, ...c);
const line = (text, cls = "") => el("div", { textContent: text, className: cls });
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
  const card = item(line(`${s.name}: waiting for approval`), ...rows,
    rows.length ? null : line("No numbered medicine lines were found.", "soft"),
    el("div", { className: "row" }, rows.length ? button("Approve", () => api(`prescriptions/${s.id}/approve`, { items: values() }), true) : null,
      button("Reject", () => api(`prescriptions/${s.id}/reject`, {}))));
  card.dataset.pending = "1";
  return card;
}
async function load() {
  const d = await api("staff");
  const names = { agent_on: "Agent answers calls", operator_free: "Operator is free to take calls", any_hour: "Demo: allow calls at any hour" };
  $("switches").replaceChildren(...Object.entries(d.switches).map(([k, on]) =>
    el("label", {}, el("input", { type: "checkbox", checked: on, onchange: e => act(() => api(`switches/${k}`, { on: e.target.checked })) }), " " + names[k])));
  list("handovers", d.handovers.map(h => {
    const node = item(el("b", { textContent: `${h.urgency === "urgent" ? "Urgent: " : ""}${h.reason}` }), line(h.summary),
      line(`${h.phone}, ${when(h.created_at)}, ${h.live ? "call forwarded" : "call back needed"}`, "soft"), button("Done", () => api(`handovers/${h.id}/resolve`, {})));
    if (h.urgency === "urgent") node.classList.add("urgent");
    return node;
  }), "Nobody is waiting.");
  list("appointments", d.appointments.map(a => item(el("b", { textContent: when(a.start) }), line(`${a.name}, ${a.type}`), line(a.phone, "soft"))), "No bookings yet. Make one from the call page.");
  const reason = { follow_up: "Missed follow-up", glaucoma: "Glaucoma check due" };
  list("outbound", d.outbound.map(o => item(el("div", { className: "row" }, el("b", { textContent: o.name }), el("span", { textContent: reason[o.reason] }),
    el("span", { className: "tag", textContent: `${plain(o.status)}, tried ${o.attempts}` }),
    ["queued", "retry"].includes(o.status) ? el("a", { href: `/?dial=${o.id}`, textContent: "Make this call and play the patient" }) : null))), "No calls waiting.");
  if (!$("patient").options.length) {
    $("patient").append(...d.patients.map(p => el("option", { value: p.id, textContent: p.name })));
    $("document").value = d.sample;
  }
  list("scans", d.prescriptions.map(scanCard), "No prescriptions yet.");
  list("patients", d.patients.map(p => item(line(p.name), el("label", {}, el("input", { type: "checkbox", checked: !!p.surgery_advised,
    onchange: e => act(() => api(`patients/${p.id}/advise-surgery`, { on: e.target.checked })) }), " Doctor has advised cataract surgery"))), "No patients.");
  list("playbooks", d.playbooks.map(p => item(line(p.text), line(`${plain(p.topic)}, version ${p.version}, approved by: ${p.approved_by || "nobody yet"}`, "soft"))), "None.");
  list("calls", d.calls.map(c => item(el("details", {}, el("summary", { textContent: `${when(c.started_at)}, ${c.direction === "in" ? "from" : "to"} ${c.phone}: ${plain(c.outcome)}` }),
    ...c.transcript.map(t => line(`${t.who === "agent" ? "Agent" : "Caller"}: ${t.text}`))))), "No calls yet.");
}
$("jobs").onclick = () => act(async () => { const r = await api("jobs/run", {}); $("found").textContent = `Added ${r.follow_ups} follow-up and ${r.glaucoma} glaucoma calls.`; });
$("scan").onclick = () => act(() => api("prescriptions", { patient_id: Number($("patient").value), document: $("document").value }));
const me = await header();
await act(async () => {});
