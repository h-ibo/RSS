"use strict";

// No eval, no inline scripts or styles: the page runs under a strict CSP.
htmx.config.allowEval = false;
htmx.config.allowScriptTags = false;
htmx.config.selfRequestsOnly = true;
htmx.config.includeIndicatorStyles = false;
htmx.config.historyCacheSize = 0;

const lang = document.documentElement.lang;
const $ = (selector, root = document) => root.querySelector(selector);

// --- dates -----------------------------------------------------------------------------------

const format = (options) => new Intl.DateTimeFormat(lang, options);
const clock = format({ hour: "2-digit", minute: "2-digit" });
const relative = new Intl.RelativeTimeFormat(lang, { numeric: "auto" });
const capital = (text) => text.charAt(0).toLocaleUpperCase(lang) + text.slice(1);

function daysAgo(date) {
  const start = (d) => new Date(d.getFullYear(), d.getMonth(), d.getDate());
  return Math.round((start(new Date()) - start(date)) / 86400000);
}

function dateText(date, kind) {
  const days = daysAgo(date);
  if (kind === "time") return clock.format(date);
  if (kind === "date") return format({ day: "numeric", month: "long", weekday: "long" }).format(date);
  if (kind === "full") return format({ dateStyle: "long", timeStyle: "short" }).format(date);
  if (kind === "day") {
    return days < 2
      ? capital(relative.format(-days, "day"))
      : format({ day: "numeric", month: "long", weekday: "long" }).format(date);
  }
  if (days === 0) {
    const minutes = Math.max(0, Math.round((Date.now() - date) / 60000));
    return minutes < 60
      ? relative.format(-minutes, "minute")
      : relative.format(-Math.round(minutes / 60), "hour");
  }
  if (days === 1) return `${relative.format(-1, "day")} ${clock.format(date)}`;
  return format({ day: "numeric", month: "long" }).format(date);
}

function showDates(root = document) {
  for (const el of root.querySelectorAll("time[datetime]")) {
    const date = el.dateTime === "now" ? new Date() : new Date(el.dateTime);
    if (!isNaN(date)) el.textContent = dateText(date, el.dataset.format);
  }
}

// --- list and reader -------------------------------------------------------------------------

const panes = $("#panes");
const openId = () => $(".reader")?.dataset.id;

function markOpen() {
  const id = openId();
  panes.classList.toggle("reading", Boolean(id));
  for (const row of document.querySelectorAll(".row")) {
    row.classList.toggle("is-open", row.dataset.id === id);
  }
}

function closeReader() {
  $("#reader").replaceChildren();
  markOpen();
}

function reloadReader(id, tab) {
  htmx.ajax("GET", `/article/${id}/reader?tab=${tab}`, { target: "#reader" });
}

function reloadList() {
  htmx.ajax("GET", location.pathname + location.search, {
    target: "#list",
    select: "#list",
    swap: "outerHTML",
  });
}

function move(step) {
  const rows = [...document.querySelectorAll(".row")];
  const now = rows.findIndex((row) => row.dataset.id === openId());
  const next = rows[now < 0 ? 0 : now + step];
  if (!next) return;
  $(".headline", next).click();
  next.scrollIntoView({ block: "nearest" });
}

// --- status line -----------------------------------------------------------------------------

function showStatus(text) {
  const el = $("#status");
  if (!el) return;
  const { updated, updatedLabel, never } = el.dataset;
  el.textContent = text || (updated ? `${updatedLabel} ${clock.format(new Date(updated))}` : never);
}

function reloadSidebar() {
  const url = location.pathname + location.search;
  htmx.ajax("GET", url, { target: ".sidebar", select: ".sidebar", swap: "outerHTML" });
}

function showDownload(id, { done, total }) {
  const bar = $(`#${id}-bar`);
  if (!bar) return;
  bar.max = total;
  bar.value = done;
  $(`#${id}-text`).textContent = new Intl.NumberFormat(lang, { style: "percent" }).format(done / total);
}

// --- live events -----------------------------------------------------------------------------

// Puts the icon in place of the letter, if the server has one by now.
function showIcon(badge) {
  if (!badge) return;
  const image = new Image();
  image.className = "site-icon";
  image.alt = "";
  image.onload = () => badge.replaceWith(image);
  image.src = `/sources/${badge.dataset.source}/icon`;
}

function listen() {
  const events = new EventSource("/events");
  const on = (name, handler) =>
    events.addEventListener(name, (event) => handler(JSON.parse(event.data)));

  on("pull", (data) => showDownload("pull", data));
  on("pull_end", () => {
    if ($("#ai-status")) htmx.ajax("GET", "/ai/status", { target: "#ai-status" });
  });
  on("update_progress", (data) => showDownload("update", data));
  on("update", () => {
    if ($("#update")) htmx.ajax("GET", "/update/status", { target: "#update", swap: "outerHTML" });
    if (panes) reloadSidebar();
  });
  on("icon", ({ id }) => showIcon($(`.badge[data-source="${id}"]`)));
  on("hello", () => document.querySelectorAll(".badge[data-source]").forEach(showIcon));
  if (!panes) return;

  on("progress", ({ text, busy, updated }) => {
    if (updated) $("#status").dataset.updated = updated;
    showStatus(text);
    $("#refresh").disabled = busy;
  });
  on("article", ({ id }) => {
    const row = document.getElementById(`row-${id}`);
    if (row) htmx.ajax("GET", `/article/${id}/row`, { target: row, swap: "outerHTML" });
    if (openId() === String(id)) reloadReader(id, $(".reader").dataset.tab);
  });
  on("detail", ({ id, text }) => {
    const live = $("#live");
    if (live && openId() === String(id)) live.textContent = text;
  });
  on("list", reloadList);
  // Something changed between drawing the page and this (re)connection.
  on("hello", ({ version }) => {
    if (String(version) !== panes.dataset.version) reloadList();
    panes.dataset.version = version;
  });
}

// --- input -----------------------------------------------------------------------------------

document.addEventListener("click", (event) => {
  const button = event.target.closest("button");
  if (!button) return;
  if (button.dataset.action === "close") setTimeout(closeReader); // after htmx has sent its request
  if (button.dataset.action === "disable") setTimeout(() => (button.disabled = true));
  if (button.id === "theme") {
    const root = document.documentElement;
    const dark =
      root.dataset.theme === "dark" ||
      (root.dataset.theme === "system" && matchMedia("(prefers-color-scheme: dark)").matches);
    root.dataset.theme = dark ? "light" : "dark";
    htmx.ajax("POST", "/settings/theme", { values: { theme: root.dataset.theme }, swap: "none" });
  }
});

document.addEventListener("submit", (event) => {
  const text = event.target.dataset.busy;
  const button = $("button", event.target);
  if (text && button) {
    button.textContent = text;
    event.target.classList.add("busy");
    setTimeout(() => (button.disabled = true));
  }
});

document.addEventListener("htmx:beforeRequest", (event) => {
  const el = event.detail.elt;
  if (el.dataset?.busy) {
    el.dataset.label = el.textContent;
    el.textContent = el.dataset.busy;
    el.disabled = true;
  }
});
document.addEventListener("htmx:afterRequest", (event) => {
  const el = event.detail.elt;
  if (el.dataset?.label) {
    el.textContent = el.dataset.label;
    el.disabled = false;
  }
  if (event.detail.pathInfo.requestPath.endsWith("/star")) reloadSidebar();
});

document.addEventListener("keydown", (event) => {
  if (event.ctrlKey || event.metaKey || event.altKey) return;
  if (event.target.closest("input, select, textarea")) return;
  const key = event.key.toLowerCase();
  if (key === "escape") {
    if (openId()) closeReader();
    else $("[data-key=escape]")?.click();
  } else if (!panes) return;
  else if (key === "j") move(1);
  else if (key === "k") move(-1);
  else if (key === "r") $("#refresh").click();
  else if ("dosm".includes(key)) $(`.reader [data-key="${key}"]`)?.click();
});

document.addEventListener("htmx:afterSettle", () => {
  showDates();
  if (panes) markOpen();
});

for (const el of document.querySelectorAll("data[value]")) {
  el.textContent = new Intl.NumberFormat(lang).format(el.value);
}
showDates();
showStatus($("#status")?.textContent.trim());
setInterval(showDates, 60000);
listen();
