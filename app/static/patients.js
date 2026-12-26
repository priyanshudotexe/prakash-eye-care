import { $, api, button, day, el, header, item, line, when } from "./common.js";
const CHECKS = ["consent", "do_not_call", "glaucoma_listed"], TEXT = ["name", "phone", "village", "village_hi", "birth_year", "last_glaucoma_check"];
let current = null, latest = 0;

async function act(work, done = "") {
  $("problem").textContent = $("saved").textContent = "";
  try { await work(); $("saved").textContent = done; } catch (e) { $("problem").textContent = e.message; $("problem").scrollIntoView({ block: "center" }); }
}
async function find() {
  const mine = ++latest, rows = await api("patients?search=" + encodeURIComponent($("search").value));
  if (mine !== latest) return;      // a newer search has started
  $("list").replaceChildren(...(rows.length ? rows.map(p => {
    const b = button(`${p.name}, ${p.village}, ${p.phone}`, () => act(() => open(p.id)));
    b.classList.add("name"); b.setAttribute("aria-pressed", p.id === current);
    return b;
  }) : [line("No patients found.", "soft")]), rows.length === 100 ? line("Showing the first 100. Search to narrow the list.", "soft") : "");
}
function fill(p) {
  for (const f of TEXT) $("form").elements[f].value = p[f] ?? "";
  for (const f of CHECKS) $("form").elements[f].checked = !!p[f];
  $("consented").textContent = p.consent_date ? `(${day(p.consent_date)})` : "";
}
async function open(id) {
  const p = await api(`patients/${id}`), today = new Date().toLocaleDateString("en-CA", { timeZone: "Asia/Kolkata" });
  current = id; fill(p);
  $("title").textContent = p.name; $("card").hidden = $("more").hidden = false;
  $("due").textContent = p.next_check ? `${day(p.next_check.due_date)}${p.next_check.status === "booked" ? " (booked)" : p.next_check.due_date < today ? " (missed)" : ""}` : "None set.";
  $("advised").checked = !!p.surgery_advised;
  $("next").reset(); $("visit").reset();
  $("next").elements.due_date.min = $("visit").elements.date.max = $("visit").elements.date.value = today;
  $("visits").replaceChildren(...(p.visits.length ? p.visits.map(v => item(el("div", { className: "row" },
    el("b", { textContent: day(v.date) }), el("span", { textContent: v.type + (v.procedure ? `: ${v.procedure}` : "") }),
    button("Remove", () => confirm("Remove this visit? The next check-up date is not changed back.") && act(async () => { await api(`patients/${id}/visits/${v.id}/remove`, {}); await open(id); }, "Visit removed.")))))
    : [line("No visits yet.", "soft")]));
  $("bookings").replaceChildren(...(p.appointments.length ? p.appointments.map(a => item(line(`${when(a.start)}, ${a.type}`),
    a.status === "booked" ? null : line(`Cancelled by ${a.cancelled_by}`, "soft"))) : [line("No bookings.", "soft")]));
  await find();
}
const changed = (path, body, done) => act(async () => { await api(`patients/${current}/${path}`, body); await open(current); }, done);
$("form").onsubmit = e => {
  e.preventDefault();
  const f = $("form").elements, body = { ...Object.fromEntries(TEXT.map(k => [k, f[k].value.trim()])), ...Object.fromEntries(CHECKS.map(k => [k, f[k].checked])) };
  body.birth_year = Number(body.birth_year); body.last_glaucoma_check ||= null;
  act(async () => open((await api(current ? `patients/${current}` : "patients", body)).id), "Saved.");
};
$("next").onsubmit = e => { e.preventDefault(); changed("next-check", { due_date: e.target.elements.due_date.value }, "Check-up date set."); };
$("clear").onclick = () => changed("next-check", { due_date: null }, "Check-up cleared.");
$("visit").onsubmit = e => {
  e.preventDefault(); const f = e.target.elements;
  changed("visits", { date: f.date.value, type: f.type.value, procedure: f.procedure.value.trim() || null, glaucoma: f.glaucoma.checked }, "Visit added.");
};
$("advised").onchange = e => changed("advise-surgery", { on: e.target.checked }, "Saved.");
$("add").onclick = () => { current = null; fill({}); $("title").textContent = "New patient"; $("card").hidden = false; $("more").hidden = true;
  $("problem").textContent = $("saved").textContent = ""; $("form").elements.name.focus(); act(find); };
$("search").oninput = () => act(find);
const me = await header();
$("advised").disabled = me.role !== "doctor"; $("doctoronly").textContent = me.role === "doctor" ? "" : "(only a doctor can change this)";
await act(find);
