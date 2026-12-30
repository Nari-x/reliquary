/* What every part of the page stands on: its state, the talk with the app,
   notes and questions, formats, drawings.

   The page's scripts are plain ones and share one scope. index.html loads them
   one after another, so what runs right away (outside of functions) may use
   only the scripts before it. */

const $ = s => document.querySelector(s);
const $$ = s => [...document.querySelectorAll(s)];

/* ---------- what the page knows ---------- */
let state = null, settings = null;  // /api/state as it was asked last; the open vault's settings
let view = "gallery";  // the open tab

/* ---------- the app ---------- */
async function api(path, body) {
  const opt = body === undefined ? {} : { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) };
  const r = await fetch(path, opt);
  let data = {};
  try { data = await r.json(); } catch (e) {}
  if (r.status === 401 && data.locked) { lockedOut(); throw new Error("locked"); }
  if (!r.ok) throw new Error(data.error || ("HTTP " + r.status));
  return data;
}
// into the vault's settings, one after another: what is set last is written
// last. The page goes on with what the app made of it. (path: what else
// changes them)
let saving = Promise.resolve(), opens = 0;  // opens: how many times a vault was opened on this page
function keep(patch, path = "/api/settings") {
  const at = locks, vault = opens;
  const done = saving.then(() => {
    if (vault !== opens) throw new Error("locked");  // it waited so long that another one may be open
    return api(path, patch);
  }).then(r => { if (at === locks) settings = r.settings; return r; });
  saving = done.catch(() => {});
  return done;
}

const sleep = ms => new Promise(r => setTimeout(r, ms));

/* ---------- notes and hints ---------- */
// a key pressed here is the field's own (an open list has the focus on an option)
const isField = el => el.isContentEditable || /^(INPUT|TEXTAREA|SELECT|OPTION)$/.test(el.tagName);
// a switch or a slider keeps the focus after a click but takes no letters: the
// instant lock («Ё») and «?» must work there
const typingText = () => { const a = document.activeElement; return isField(a) && !/^(checkbox|radio|range)$/.test(a.type || ""); };
// above everything: an open question, the full-screen viewer
function onTop(el) { try { if (el.matches(":popover-open")) el.hidePopover(); el.showPopover(); } catch (e) {} }
function toast(msg, isErr) {
  const box = $("#toast"); box.textContent = msg; box.className = isErr ? "err" : ""; onTop(box);
  clearTimeout(toast.timer); toast.timer = setTimeout(() => box.className = "hidden", 3500);
}
// what went wrong. "locked" is no news: the lock screen is there instead
function oops(e) { if (e.message !== "locked") toast(e.message, true); }
/* titles in the app's own look instead of the system's yellow-ish note: the
   title is off the element as long as the mouse is on it, then put back */
const tip = { el: null, text: "", timer: 0 };
function tipHide() {
  clearTimeout(tip.timer);
  try { if ($("#tip").matches(":popover-open")) $("#tip").hidePopover(); } catch (e) {}
}
function tipOff() {
  tipHide();
  if (tip.el && !tip.el.title) tip.el.title = tip.text;
  tip.el = null;
}
// a list or a panel is open, and the note would lie over it (the edge of a list
// counts as its button). A tab's column stands beside the tab, not under it
function tipInWay(el) {
  try { return $("select:open") || el.matches("[aria-expanded=true]:not(nav *)"); } catch (e) { return false; }
}
// a title that says something else now: the mouse may be on it
function setTitle(el, text) { if (tip.el === el) tip.text = text; else el.title = text; }
document.addEventListener("pointerover", e => {
  if (e.pointerType === "touch" || !e.target.closest) return;
  if (tip.el && tip.el.contains(e.target)) return;
  tipOff();
  const el = e.target.closest("[title]");
  if (!el || !el.title || el.title === el.innerText.trim()) return;
  tip.el = el; tip.text = el.title; el.removeAttribute("title");
  tip.timer = setTimeout(() => {
    if (tip.el !== el || !el.isConnected) return tipOff();
    if (tipInWay(el)) return;
    const box = $("#tip"), r = el.getBoundingClientRect();
    box.textContent = tip.text; onTop(box);
    const b = box.getBoundingClientRect(), left = Math.min(innerWidth - b.width - 8, Math.max(8, r.left + r.width / 2 - b.width / 2));
    const under = r.bottom + 7 + b.height < innerHeight;
    box.style.left = left + "px"; box.style.top = (under ? r.bottom + 7 : Math.max(8, r.top - b.height - 7)) + "px";
  }, 450);
});
document.documentElement.addEventListener("pointerleave", tipOff);
for (const ev of ["pointerdown", "keydown", "wheel", "blur"]) addEventListener(ev, tipHide, { capture: true, passive: true });

/* ---------- words and numbers ---------- */
function clock(s) {  // 75.9 -> "1:15", 3725 -> "1:02:05"
  const h = Math.floor(s / 3600), m = Math.floor(s / 60) % 60, two = x => String(x).padStart(2, "0");
  return (h ? `${h}:${two(m)}` : m) + ":" + two(Math.floor(s) % 60);
}
const fmtLen = s => clock(Math.round(s));
function fmtBytes(n) {
  if (!n) return "0";
  const u = I18N.lang === "en" ? ["B", "KB", "MB", "GB", "TB"] : ["Б", "КБ", "МБ", "ГБ", "ТБ"]; let i = 0;
  while (n >= 1024 && i < u.length - 1) { n /= 1024; i++; }
  return n.toFixed(i > 1 ? 1 : 0) + "\u00a0" + u[i];
}
// a number stays on one line with its word. (Not in English: the dictionary
// knows the words by plain spaces)
const glue = s => I18N.lang === "en" ? s : s.replace(/ /g, "\u00a0");
function fmtTime(ts) { return new Date(ts * 1000).toLocaleString(LOC(), { day: "numeric", month: "short", hour: "2-digit", minute: "2-digit" }).replace(/ /g, "\u00a0"); }
// "Сегодня" / "Вчера" / "2 ноября" (+ year when it is not this year)
function dayLabel(ts) {
  const d = new Date(ts * 1000), now = new Date();
  const day = x => new Date(x.getFullYear(), x.getMonth(), x.getDate()).getTime();
  const diff = Math.round((day(now) - day(d)) / 86400000);
  if (diff === 0) return "Сегодня";
  if (diff === 1) return "Вчера";
  return d.toLocaleDateString(LOC(), d.getFullYear() === now.getFullYear() ? { day: "numeric", month: "long" } : { day: "numeric", month: "long", year: "numeric" });
}
const dayKey = ts => new Date(ts * 1000).toDateString();
const hhmm = ts => new Date(ts * 1000).toLocaleTimeString(LOC(), { hour: "2-digit", minute: "2-digit" });
function plural(n, one, few, many) {
  if (I18N.lang === "en") return n === 1 ? one : many;  // the word may stand apart from its number: «31 файл», but 31 files
  const m10 = n % 10, m100 = n % 100; return m10 === 1 && m100 !== 11 ? one : m10 >= 2 && m10 <= 4 && (m100 < 12 || m100 > 14) ? few : many;
}
const nFiles = n => glue(`${n} ${plural(n, "файл", "файла", "файлов")}`);
const low = x => x ? x[0].toLowerCase() + x.slice(1) : x, cap = x => x ? x[0].toUpperCase() + x.slice(1) : x;
function esc(s) { return String(s ?? "").replace(/[&<>"']/g, c => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c])); }

/* ---------- drawing ---------- */
// drawn only when it is something else now -> whether it was
function setHtml(box, html) {
  if (box.dataset.html === html) return false;
  box.innerHTML = html; box.dataset.html = html;
  return true;
}
/* a row of buttons of which one is chosen (.seg): which one; and what to do
   when another is */
const chosen = (row, v) => $$(row + " button").forEach(b => b.classList.toggle("on", b.dataset.v === v));
const onChoice = (row, done) => $(row).addEventListener("click", e => { const b = e.target.closest("button"); if (b) done(b.dataset.v); });
// a slider at a value, its line lit up to there
function slide(range, value) { range.value = value; range.style.setProperty("--p", (range.value - range.min) / (range.max - range.min) * 100 + "%"); }
// drawings: the lines alone, .ico gives them a button's size
const svg = (d, cls) => `<svg${cls ? ` class="${cls}"` : ""} viewBox="0 0 24 24" aria-hidden="true">${d}</svg>`;
const ico = d => svg(d, "ico");
const STAR = `<path d="M12 3.8l2.5 5.1 5.6.8-4.05 3.95.95 5.6L12 16.6l-5 2.65.95-5.6L3.9 9.7l5.6-.8z"/>`;
const NOTE = `<path d="M5 6.2A2.2 2.2 0 0 1 7.2 4h9.6A2.2 2.2 0 0 1 19 6.2v7.3L13.5 19H7.2A2.2 2.2 0 0 1 5 16.8z"/><path d="M19 13.5h-3.3a2.2 2.2 0 0 0-2.2 2.2V19M8.5 8.5h7M8.5 12h3.5"/>`;

const siteMeta = id => ((state && state.sites) || []).find(s => s.id === id)
  || { id, title: id, letter: "?", color: "var(--muted)", first_num: 1, kinds: [], sources: [], fields: [], post_limits: [], qualities: [] };
// (the program's own words for a login nobody could tell the name of)
const accName = a => esc(a.nameless ? t(a.name) : a.name);
const siteIcon = s => `<i class="sicon" style="color:${s.color}" aria-hidden="true">${esc(s.letter)}</i>`;

/* ---------- questions ----------
   ask(text, {ok, kill}) -> true / false: the app's own window instead of the
   browser's confirm(), which is headed «Сообщение с 127.0.0.1…». Up to the
   first «?» (not one inside a quoted name) is the question, the rest goes
   below it in smaller type.
   ask(text, {ok, input: "what is there now", max, empty}) -> the text or null.
   kill: something goes for good: a red button, and Enter means «Отмена».
   The page goes on living behind it (refresh() too), unlike with confirm() */
let askDone = null;
const asking = () => !!askDone;
function ask(text, { ok, kill = false, hint = "", input = null, max = 80, empty = false }) {
  if (askDone) return Promise.resolve(input === null ? false : null);
  const box = $("#ask"), field = $("#askInput"), yes = $("#askYes");
  const m = hint ? [0, text, hint] : /^((?:[^?«“]|«[^»]*»|“[^”]*”|\?(?!\s))+\?)\s+([\s\S]+)$/.exec(text) || [0, text, ""];
  $("#askTitle").textContent = m[1]; $("#askText").textContent = m[2];
  field.classList.toggle("hidden", input === null);
  field.value = input || ""; field.maxLength = max;
  yes.textContent = ok; yes.className = kill ? "kill" : "primary";
  return new Promise(done => {
    askDone = v => {
      askDone = null; box.close();
      $("#askTitle").textContent = $("#askText").textContent = field.value = "";
      done(v);
    };
    const no = () => askDone && askDone(input === null ? false : null);
    const sure = () => {
      if (!askDone) return;
      if (input === null) return askDone(true);
      const v = field.value.trim();
      if (v || empty) askDone(v); else field.focus();
    };
    yes.onclick = sure; $("#askNo").onclick = no;
    field.onkeydown = e => { if (e.key === "Enter" && !e.isComposing) { e.preventDefault(); sure(); } };
    box.oncancel = e => { e.preventDefault(); no(); };  // Esc
    // beside the window: a question is dropped; typed text is not lost that way
    box.onmousedown = e => {
      if (e.target !== box) return;
      const r = box.getBoundingClientRect();
      if (e.clientX >= r.left && e.clientX <= r.right && e.clientY >= r.top && e.clientY <= r.bottom) return;
      e.preventDefault(); if (input === null) no();
    };
    box.showModal();
    if (input !== null) field.select(); else (kill ? $("#askNo") : yes).focus();
  });
}
