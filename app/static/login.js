import { $, api } from "./common.js";
$("form").onsubmit = async e => {
  e.preventDefault(); $("problem").textContent = "";
  try { await api("login", { username: $("username").value, password: $("password").value }); location.href = "/staff"; }
  catch (error) { $("problem").textContent = error.message; $("password").value = ""; $("password").focus(); }
};
$("none").hidden = (await api("login")).accounts;
