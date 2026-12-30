/* The lock screen: a vault is opened, made or brought back from a backup; and
   what goes off the page when it is locked */

// drop every decrypted picture/video from the page, not just hide it: on an
// auto-lock a video in the viewer kept playing (with sound) behind the lock.
// The words go too: another vault may be the next one opened on this page
function wipeUi() {
  if (askDone) askDone(null);  // it may name a collection or an account
  if (document.activeElement) document.activeElement.blur();  // a field is saved when it is left: before it is emptied
  tipOff(); $("#tip").textContent = ""; gal.myTags = []; tagHints(false); hintsOff();
  $("#toast").className = "hidden"; $("#toast").textContent = "";
  $$("video").forEach(v => { try { v.pause(); v.removeAttribute("src"); v.load(); } catch (e) {} });
  closeLb(); setSelecting(false);
  gal.gen++; gal.loading = false;  // a page of tiles still on its way is not wanted
  gal.items = []; gal.files = []; gal.place = gal.before = null; lbList = gal.files; hist = [];
  wipeDupes(); clearTiles(); wipePics(); dropBackdrop();
  // what has data-html is drawn anew by the next refresh()
  const boxes = ["#grid", "#histList", "#spaceCards", "#runInfo", "#dupCount", "#dupRoom", "#authorName", "#authorInfo", "#log", "#est", "#dWhat",
    "#authorsSub", "#authorHint", "#linksHint", "#accAdd", "#accFields", "#netLog", "#tagSug", "#qSug",
    "#lbWho", "#lbMeta", "#lbText", "#lbTags", "#lbMyTags", "#lbMarks", "#lbColls", "#lbAlbum"].map(id => $(id));
  [...$$("[data-html]"), ...boxes].forEach(box => { box.innerHTML = ""; delete box.dataset.html; });
  syncWait = null; $("#syncchip").dataset.base = ""; tickWait();
  // typed and not sent, a search, the account in the form
  $$("#app input, #app textarea, #lb input, #lb textarea").forEach(f => { if (f.type !== "checkbox" && f.type !== "range") f.value = ""; });
  gal.q = ""; accSite = accEdit = null;
}
// newVault: "Новый сейф" was clicked (one more vault next to existing ones)
// restoring: «Восстановить из бэкапа» — a backup folder becomes a vault here
let creating = false, newVault = false, restoring = false;
let locks = 0;  // how many times the page was locked: what was asked for before is not drawn after it
const lockLabel = () => restoring ? "Восстановить" : creating ? "Создать" : "Открыть";
function lockInfo(text, ok) {
  const el = $("#lockInfo"); el.textContent = text;
  el.className = "lockinfo" + (ok ? " ok" : "") + (text ? "" : " hidden");
}
function showLock(wantNew, wantRestore) {
  locks++; wipeUi();
  $("#app").classList.add("hidden"); $("#lb").classList.add("hidden"); $("#lock").classList.remove("hidden");
  const first = state && !state.exists;
  restoring = !!wantRestore;
  newVault = !first && !!wantNew && !restoring;
  creating = !restoring && (first || newVault);
  $("#lockSub").textContent = restoring ? "Восстановление из бэкапа" : first ? "Создай пароль для нового хранилища"
    : newVault ? "Пароль для нового сейфа" : "Хранилище зашифровано";
  $("#rsRow").classList.toggle("hidden", !restoring);
  $("#restoreHint").classList.toggle("hidden", !restoring);
  $("#pw1").placeholder = restoring ? "Пароль от бэкапа" : "Пароль";
  $("#pw2").classList.toggle("hidden", !creating);
  $("#createHint").classList.toggle("hidden", !creating);
  $("#newVaultHint").classList.toggle("hidden", !newVault);
  $("#newVaultLink").classList.toggle("hidden", first || restoring);
  $("#newVaultLink").textContent = newVault ? "← Назад ко входу" : "Новый сейф";
  $("#restoreLink").classList.toggle("hidden", newVault);
  $("#restoreLink").textContent = restoring ? "← Назад" : "Восстановить из бэкапа";
  $("#lockBtn").textContent = lockLabel();
  $("#lockErr").textContent = ""; lockInfo("");
  $("#pw1").value = $("#pw2").value = ""; (restoring ? $("#rsDir") : $("#pw1")).focus();
}
// the vault has closed without the page: by the timer, or with Windows
function lockedOut() { if ($("#lock").classList.contains("hidden")) showLock(); }
$("#newVaultLink").onclick = () => showLock(!newVault);
$("#restoreLink").onclick = () => showLock(false, !restoring);
// the copy runs on the server; the lock screen shows how far it is, then
// opens the restored vault with the password just typed
async function restoreVault(pw) {
  await api("/api/restore", { dir: $("#rsDir").value.trim(), password: pw });
  for (;;) {
    await sleep(700);
    const r = (await api("/api/state")).restore;
    if (r.running) { lockInfo(`Копирую бэкап… ${r.done} из ${r.total} (${fmtBytes(r.bytes)})`); continue; }
    if (r.error) throw new Error("Не удалось восстановить: " + r.error);
    break;
  }
  lockInfo("✓ Бэкап восстановлен, открываю…", true);
  await api("/api/unlock", { password: pw });
}
$("#lockForm").onsubmit = async e => {
  e.preventDefault(); $("#lockErr").textContent = "";
  const pw = $("#pw1").value;
  if (creating && pw !== $("#pw2").value) { $("#lockErr").textContent = "Пароли не совпадают"; return; }
  $("#lockBtn").disabled = true; $("#lockBtn").textContent = "Проверяю…";
  $$(".locklinks button").forEach(b => b.disabled = true);
  try {
    if (restoring) await restoreVault(pw);
    else await api(creating ? "/api/create" : "/api/unlock", { password: pw });
    $("#pw1").value = $("#pw2").value = $("#rsDir").value = "";
    await refresh(); enterApp();
  } catch (err) { lockInfo(""); if (err.message !== "locked") $("#lockErr").textContent = err.message; }
  finally { $("#lockBtn").disabled = false; $("#lockBtn").textContent = lockLabel(); $$(".locklinks button").forEach(b => b.disabled = false); }
};
async function lockNow(panic, wantNew) {
  // a choice made a moment ago isn't written yet: before the vault closes
  const late = [viewTimer && putView(), lookTimer && putLook(), putTyped()].filter(Boolean);
  if (state) { state.unlocked = false; state.exists = true; }
  showLock(wantNew);
  if (panic && settings && settings.panic_minimize && window.pywebview) window.pywebview.api.minimize();
  await Promise.race([Promise.all([...late, writing]), sleep(500)]);  // (the last words of a record too: closeLb)
  await api("/api/lock", {}).catch(() => {});
}
$("#lockNow").onclick = () => lockNow(false);
$("#vaultNew").onclick = () => lockNow(false, true);
addEventListener("keydown", e => {
  if ($("#app").classList.contains("hidden")) return;
  if ((e.ctrlKey && e.code === "KeyL") || (!typingText() && e.code === "Backquote")) {
    e.preventDefault(); e.stopImmediatePropagation(); lockNow(true);
  }
}, true);

function enterApp() {
  opens++; showBackdrop();
  $("#lock").classList.add("hidden"); $("#app").classList.remove("hidden");
  setGroup(settings && settings.group_albums === false ? "0" : "1");
  setLook(settings && settings.tile_view, settings && settings.tile_size);
  dl.view = settings && settings.sync_view === "list" ? "list" : "side"; dl.shut = false; dl.own.clear(); openLog(false);
  narrow(WIDE); filtPanel(false);  // a fresh look for this vault: no filters of the one opened before
  shelf.on = !settings || settings.shelf !== false; shelfFold();
  const tab = restoreView();
  renderColls(); fillSettings(); renderSiteCards(); placeParts();
  if (tab === "gallery" && view === tab) resetGallery(); else openView(tab);
}
