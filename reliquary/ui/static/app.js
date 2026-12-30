/* The page as a whole: its tabs, what it asks the app all the time, the keys,
   files dropped on it, and its start. Loaded last */

async function refresh() {
  const at = locks, now = await api("/api/state");
  if (now.unlocked && at !== locks) return;  // asked before a lock: not to be drawn after it
  state = now;
  applyTheme(state.theme);
  applyLang(state.lang);
  if (!state.unlocked) return lockedOut();
  settings = state.settings;
  const st = state.stats;
  setHtml($("#statline"), `<b>${st.total.toLocaleString(LOC())} ${plural(st.total, "файл", "файла", "файлов")}</b>${fmtBytes(st.size)}`);
  renderColls();
  renderSiteFilter();
  renderAccFilter();
  renderSiteCards();
  renderSync(state.sync);
  renderBackup();
  renderCheck();
  renderRekey();
  renderTrash();
  renderBlocked();
  renderAuthors();
  renderAccounts();
  dupesSoon();
  playBackdrop();
}

async function poll() {
  try { await refresh(); } catch (e) {}
  const fast = state && state.sync && (state.sync.running || view === "sync" || (state.backup && state.backup.running)
    || (state.check && state.check.running) || (state.rekey && state.rekey.running));
  setTimeout(poll, fast ? 1200 : 10000);
}

// somebody is here: the auto-lock counts from the last of these
let lastPing = 0;
function ping() {
  if (state && state.unlocked) { lastPing = Date.now(); fetch("/api/ping", { method: "POST", body: "{}" }); }
}
for (const ev of ["mousemove", "keydown", "click", "wheel"])
  addEventListener(ev, () => { if (Date.now() - lastPing > 30000) ping(); }, { passive: true });
// a video being watched is activity too: without this a long one was cut off
// by the auto-lock (looping GIFs don't count, they play forever)
setInterval(() => { if ($$("video.play").some(v => !v.paused && !v.ended)) ping(); }, 30000);

/* ---------- tabs ---------- */
let opened = 0;  // when a tab was opened last
$$("nav button").forEach(b => b.onclick = () => {
  const id = b.dataset.view;
  // already there: its column goes or comes (not at the second click of a double one)
  if (id === "gallery" && view === id) { if (Date.now() - opened > 500) showShelf(!shelf.on); }
  else openView(id);
});
function openView(id) {
  opened = Date.now();
  if (view === "gallery") {
    if (id === view) return;
    gal.place = capturePlace(); seenTop = holdAt();  // while it is still on the screen
  }
  view = id;
  $$("nav button").forEach(b => b.classList.toggle("on", b.dataset.view === view));
  $$(".view").forEach(v => v.classList.toggle("hidden", v.id !== "v-" + view));
  $("#selbar").classList.toggle("hidden", !(view === "gallery" && gal.selecting)); tryOn(false);
  const place = gal.place;
  // back to the gallery as it was left; asked for something else (an
  // author, a run, the trash): from the top
  const back = view === "gallery" && place && (gal.items.length || inDupes()) && gal.sig === gallerySig();
  if (view === "gallery" && !back) resetGallery();
  $("#scroller").scrollTop = back ? place.top : 0;
  showTiles(); shelfTab();
  if (view === "settings") { saving.then(fillSettings); loadNetlog(); loadAbout(); }
  if (view === "sync") saving.then(fillNumbers);
  if (view === "history") loadHistory();
  refresh().then(() => {
    if (!place) return;
    if (back) { if (view === "gallery" && gal.place === place && place.data && place.data !== dataSig()) reloadInPlace(); }
    else if (!place.data) place.data = dataSig();  // just left: what the vault held then
  }).catch(() => {});
  saveView();
}
// over the tab the icon shows it, but not right after the click that opened it
const galTab = $("nav button[data-view=gallery]");
galTab.addEventListener("pointerenter", () => galTab.classList.toggle("again", view === "gallery"));
galTab.addEventListener("pointerleave", () => galTab.classList.remove("again"));

$("#scroller").addEventListener("scroll", () => {
  $$(".toolbar").forEach(bar => bar.classList.toggle("stuck", $("#scroller").scrollTop > 4));
  if ($("#bdVideo").paused) underVideo();
}, { passive: true });

// the tab and the gallery choice are kept in the vault's settings: after the
// next unlock the page opens where it was
let viewTimer = 0;
function saveView() { clearTimeout(viewTimer); viewTimer = setTimeout(putView, 300); }
async function putView() {
  clearTimeout(viewTimer); viewTimer = 0;
  if (!state || !state.unlocked || !settings) return;
  const lv = { view, coll: aside() ? backTo() : gal.coll, sync: dl.at };
  const old = settings.last_view || {};
  if (old.view === lv.view && old.coll === lv.coll && old.sync === lv.sync) return;
  await keep({ last_view: lv }).catch(() => {});
}
function restoreView() {
  const lv = (settings && settings.last_view) || {};
  gal.coll = "all";
  if (collOf(lv.coll) || places().some(([id]) => id === lv.coll)) gal.coll = lv.coll;
  dl.at = lv.sync || "";
  return $$(".view").some(v => v.id === "v-" + lv.view) ? lv.view : "gallery";  // there may be no such tab any more
}

/* ---------- keys, the window ---------- */
// «?»: the keys (any layout that gives «?», or Shift+/ where it sits)
function keysHelp(open) { $("#keys").classList.toggle("hidden", !open); }
$("#keysOpen").onclick = () => keysHelp(true);
$("#keysClose").onclick = () => keysHelp(false);
$("#keys").addEventListener("click", e => { if (e.target.id === "keys") keysHelp(false); });
addEventListener("keydown", e => {
  if ($("#app").classList.contains("hidden") || asking()) return;
  const shown = !$("#keys").classList.contains("hidden");
  if (shown && e.key === "Escape") { e.preventDefault(); e.stopImmediatePropagation(); keysHelp(false); return; }
  if (typingText() || e.ctrlKey || e.altKey) return;
  if (e.key === "?" || (e.code === "Slash" && e.shiftKey)) {
    e.preventDefault(); e.stopImmediatePropagation(); keysHelp(!shown);
  }
}, true);
// Alt on its own (also the one in Alt+Shift, the layout switch) went on to
// the app window, and Windows put it into its hidden menu mode: the next key
// was eaten with an error beep. Taken here, it stays in the page; Alt+F4 and
// the layout switch still work (the OS handles those).
for (const type of ["keydown", "keyup"]) {
  addEventListener(type, e => { if (e.key === "Alt") e.preventDefault(); }, true);
}

addEventListener("pywebviewready", () => {
  if (settings) { renderAccForm(); renderSiteCards(); }  // logins in a window
  const picks = (button, field, then) => {
    $(button).classList.remove("hidden");
    $(button).onclick = async () => {
      const dir = await window.pywebview.api.pick_folder();
      if (dir) { $(field).value = dir; if (then) then(); }
    };
  };
  picks("#rsPick", "#rsDir");
  picks("#pickDir", "#exportDir", () => saveText("exportDir"));
  picks("#pickBackup", "#backupDir", () => saveText("backupDir"));
  $("#impApp").classList.remove("hidden"); $("#impWeb").classList.add("hidden");
  $("#bdFile").classList.remove("hidden");
  $("#bdFile").onclick = async () => { const [path] = await window.pywebview.api.pick_picture(); if (path) setBackdrop({ path }); };
  if (!("frame" in document.documentElement.dataset)) return;
  const watch = new MutationObserver(paintCorner);
  for (const el of [document.documentElement, ...["#app", "#ask", "#keys", "#dropVeil", "#lb", "#cmp"].map($)])
    watch.observe(el, { attributeFilter: ["data-theme", "class", "open"] });
  paintCorner();
});
// The window without a title bar: its buttons stand in the page's corner, and
// the app paints them on the colour the page has there (#corner in app.css)
let corner = "", painted = Promise.resolve();  // one after another: the last colour stays
function paintCorner() {
  const css = getComputedStyle($("#corner")).backgroundColor;
  if (css === corner) return;
  corner = css;
  painted = painted.then(() => window.pywebview.api.corner(...rgbOf(css))).catch(() => {});
}
// "rgb(27, 27, 27)", and of a mix "color(srgb 0.1 0.1 0.1)"
const rgbOf = css => css.match(/[\d.]+(e-\d+)?/g).slice(0, 3).map(n => Math.round(n * (css.startsWith("color") ? 255 : 1)));

/* ---------- files dropped on the window ---------- */
// Only the app window knows where a dropped file lies on the disk: run.py
// catches the drop and calls lvDropped() with the full paths. The page shows
// the veil and keeps the webview from opening the file instead of the app.
let dragDepth = 0;
const dragsFiles = e => !!e.dataTransfer && [...e.dataTransfer.types].includes("Files");
const canDrop = () => !!state && state.unlocked && !$("#app").classList.contains("hidden");
const veil = on => $("#dropVeil").classList.toggle("hidden", !on);
addEventListener("dragenter", e => { if (!dragsFiles(e)) return; e.preventDefault(); dragDepth++; if (canDrop()) veil(true); });
addEventListener("dragover", e => { if (!dragsFiles(e)) return; e.preventDefault(); e.dataTransfer.dropEffect = canDrop() ? "copy" : "none"; });
addEventListener("dragleave", e => { if (dragsFiles(e) && --dragDepth <= 0) { dragDepth = 0; veil(false); } });
addEventListener("drop", e => {
  if (!dragsFiles(e)) return;
  e.preventDefault(); dragDepth = 0; veil(false);
  if (canDrop() && !window.pywebview) toast("Перетаскивание работает в окне приложения. В браузере укажи путь во вкладке «Скачать» → «С компьютера».", true);
});
window.lvDropped = paths => {
  if (!canDrop() || !Array.isArray(paths) || !paths.length) return;
  closeLb(); openView("sync"); startImport(paths);
};

/* ---------- boot ---------- */
(async () => {
  try { await refresh(); } catch (e) {}
  if (state && state.unlocked) {
    enterApp();
    const tab = location.hash.slice(1);
    if (tab !== view && $$("nav button").some(b => b.dataset.view === tab)) openView(tab);
  } else showLock();
  poll();
})();
