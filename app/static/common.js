// Text always goes in as text, never as HTML.
export function el(tag, props = {}, ...children) {
  const node = Object.assign(document.createElement(tag), props);
  node.append(...children.filter(c => c !== null && c !== undefined));
  return node;
}
export async function api(path, body) {
  const options = body === undefined ? {} : body instanceof FormData ? { method: "POST", body } : {
    method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) };
  const response = await fetch("/api/" + path, options);
  const data = await response.json().catch(() => ({}));
  if (response.status === 401 && location.pathname !== "/login") location.href = "/login";
  if (!response.ok) throw new Error(typeof data.detail === "string" ? data.detail : "That did not work. Check the values and try again.");
  return data;
}
export const plain = s => s.replaceAll("_", " ");
export const button = (text, onclick, main) => el("button", { type: "button", textContent: text, onclick, className: main ? "main" : "" });
export const item = (...c) => el("div", { className: "item" }, ...c);
export const line = (text, cls = "") => el("div", { textContent: text, className: cls });
export const day = iso => new Date(iso.slice(0, 10) + "T00:00").toLocaleDateString("en-IN", { day: "numeric", month: "short", year: "numeric" });
export const when = iso => new Date(iso).toLocaleString("en-IN", { timeZone: "Asia/Kolkata", weekday: "short", day: "numeric", month: "short", hour: "numeric", minute: "2-digit" });
export const $ = id => document.getElementById(id);
// Shows who is signed in, on every page that has a header.
export async function header() {
  const me = await api("me");
  document.querySelector("header").append(el("span", { className: "note", textContent: me.demo
    ? "Demo. Made-up patients, no real calls, medical wording not approved by a doctor."
    : "Being set up. Not for real patient calls yet." }),
    el("span", { className: "me", textContent: `${me.name} (${me.role})` }),
    el("button", { textContent: "Sign out", onclick: async () => { await api("logout", {}); location.href = "/login"; } }));
  return me;
}
