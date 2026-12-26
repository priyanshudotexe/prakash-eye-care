import { $, api, el, header, item, line, when } from "./common.js";
// goal is a percentage, or null when the PRD has not set one yet.
function card(name, { done, of }, goal, none, ...notes) {
  const share = of ? 100 * done / of : null, short = share !== null && goal !== null && share < goal;
  return item(el("div", { className: "row" }, el("b", { textContent: name }),
    el("span", { className: short ? "tag low" : "tag", textContent: of ? `${Math.floor(share)}% (${done} of ${of})` : none })),
    line(goal === null ? "Target: set after the first weeks." : `Target: ${goal}%${goal === 100 ? "" : " or more"}.${short ? " Below target." : ""}`, "soft"), ...notes.map(n => typeof n === "string" ? line(n, "soft") : n));
}
async function load() {
  $("problem").textContent = "";
  try {
    const days = $("days").value, r = await api("results" + (days ? `?days=${days}` : ""));
    $("calls").textContent = `${r.calls} finished calls`;
    $("measures").replaceChildren(
      card("Routine calls finished without a person", r.alone, 60, "No calls yet", "Incoming calls, leaving out emergencies. A caller who hung up early, or anyone staff must call back, counts as not finished."),
      card("Red-flag calls sent to a person", r.red_flags, 100, "None yet", `Checked again with the present word list, so it cannot find words missing from that list. Symptoms after surgery sent to a person: ${r.after_surgery}.`,
        ...r.red_flags.missed.map(m => el("div", { className: "bad", textContent: `Call this person now: ${m.phone}, ${when(m.started_at)}` }))),
      card("Missed follow-ups that ended in a booking", r.follow_ups, null, "No finished calls yet", `Still to be called: ${r.follow_ups.waiting}.`));
    $("cancelled").textContent = `Staff cancelled ${r.cancelled} of ${r.booked} bookings in this period, which may point to mistakes.`;
  } catch (e) { $("problem").textContent = e.message; }
}
$("days").onchange = load;
await header(); await load();
