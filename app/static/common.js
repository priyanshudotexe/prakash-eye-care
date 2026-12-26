// Text always goes in as text, never as HTML.
export function el(tag, props = {}, ...children) {
  const node = Object.assign(document.createElement(tag), props);
  node.append(...children.filter(c => c !== null && c !== undefined));
  return node;
}
export async function api(path, body) {
  const options = body === undefined ? {} : {
    method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) };
  const response = await fetch("/api/" + path, options);
  const data = await response.json().catch(() => ({}));
  if (response.status === 401 && location.pathname !== "/login") location.href = "/login";
  if (!response.ok) throw new Error(typeof data.detail === "string" ? data.detail : "That did not work. Check the values and try again.");
  return data;
}
export const $ = id => document.getElementById(id);
// Shows who is signed in, on every page that has a header.
export async function header() {
  const me = await api("me");
  document.querySelector("header").append(el("span", { className: "me", textContent: `${me.name} (${me.role})` }),
    el("button", { textContent: "Sign out", onclick: async () => { await api("logout", {}); location.href = "/login"; } }));
  return me;
}
