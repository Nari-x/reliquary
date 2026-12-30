/* What is done with files: the chosen ones, export, the trash */

/* ---------- selection ---------- */
$("#selToggle").onclick = () => setSelecting(true);
$$(".sel-off").forEach(b => b.onclick = () => setSelecting(false));
function setSelecting(on) {
  if (on) tryOn(false);
  gal.selecting = on; gal.anchor = null;
  if (!on) { gal.sel.clear(); $$(".tile.sel").forEach(d => d.classList.remove("sel")); }
  $("#grid").classList.toggle("selecting", on);
  $("#selToggle").classList.toggle("hidden", on); $("#selEnd").classList.toggle("hidden", !on);
  $("#selbar").classList.toggle("hidden", !on); updSel();
}
// selecting an album tile selects every file of the post
function toggleSel(e, el) {
  const on = !allSel(e);
  filesOf(e).forEach(f => on ? gal.sel.add(f.key) : gal.sel.delete(f.key));
  el.classList.toggle("sel", on); updSel();
}
// Shift: everything from the tile clicked last up to this one gets selected
function pickTile(e, el, range) {
  const idx = gal.items.indexOf(e);
  if (range && gal.anchor != null && gal.anchor !== idx && gal.items[gal.anchor]) {
    const [a, b] = gal.anchor < idx ? [gal.anchor, idx] : [idx, gal.anchor];
    for (let i = a; i <= b; i++) {
      filesOf(gal.items[i]).forEach(f => gal.sel.add(f.key));
      const d = near.get(gal.items[i]); if (d) d.classList.add("sel");
    }
    updSel();
  } else toggleSel(e, el);
  gal.anchor = idx;
}
function updSel() {
  const n = gal.sel.size, all = allPicked();
  $("#selCount").textContent = n ? `${n.toLocaleString(LOC())} выбрано` : "Отметь файлы";
  $("#selAll").classList.toggle("all", all);  // «Снять все» instead of «Выбрать все»
  $$("#selbar .act").forEach(b => { b.disabled = !n; });
  $("#grid").classList.toggle("has-sel", n > 0);  // the rest dims only then
}
/* all that is found, also what the page has not scrolled to yet: the keys of
   those come from the app */
const allPicked = () => gal.sel.size > 0 && gal.sel.size >= gal.totalFiles && gal.files.every(f => gal.sel.has(f.key));
$("#selAll").onclick = async () => {
  if (allPicked()) gal.sel.clear();
  else {
    const gen = gal.gen;
    try {
      const { keys } = await api("/api/items?" + itemsQuery({ keys: 1 }));
      if (gen !== gal.gen || !gal.selecting) return;
      keys.forEach(k => gal.sel.add(k));
    } catch (e) { return oops(e); }
  }
  $$(".tile").forEach(d => d.classList.toggle("sel", gal.sel.size > 0)); updSel();
};
// one press does one thing: an open list, a question, the viewer come first
const forPage = e => !(e.defaultPrevented || asking() || $(":is(#lb, #keys):not(.hidden)") || (typingText() && document.activeElement.tagName !== "SELECT"));
addEventListener("keydown", e => {
  if (!gal.selecting || view !== "gallery" || !forPage(e)) return;
  if (e.key === "Escape") setSelecting(false);
  else if (e.key === "Delete") $("#selDelete").click();
});
$("#selExport").onclick = () => doExport([...gal.sel]);
$("#selZip").onclick = () => doZip({ keys: [...gal.sel], zip: true }, gal.sel.size);
function doZip(body, n) {
  if (!n && !body.coll) return;
  toast(n ? `Собираю архив: ${nFiles(n)}…` : "Собираю архив…");
  exported(body, r => `Готово: ${r.file} → ${r.dir}`);
}
$("#selDelete").onclick = () => doDelete([...gal.sel]);
$("#selFav").onclick = async () => {
  const keys = [...gal.sel]; if (!keys.length) return;
  try { await api("/api/fav", { keys, on: true }); toast(`В избранном: ${keys.length}`); setSelecting(false); reloadInPlace(); refresh(); }
  catch (e) { oops(e); }
};
$("#selColl").onchange = () => addToColl($("#selColl"), [...gal.sel]);
$("#selUncoll").onclick = async () => {
  const keys = [...gal.sel]; if (!keys.length) return;
  try { await api("/api/collections", { action: "remove", id: gal.coll, keys }); setSelecting(false); await refresh(); reloadInPlace(); }
  catch (e) { oops(e); }
};

$("#selTag").onclick = async () => {
  const keys = [...gal.sel]; if (!keys.length) return;
  const tag = await ask(t("Свой тег для выбранных файлов"), { ok: "Добавить", input: "", max: 60 }); if (!tag) return;
  try {
    const r = await api("/api/note", { keys, add: [tag] });
    toast(t(`Тег «${tag}» добавлен: ${nFiles(r.done)}`));
    setSelecting(false); resetGallery();
  } catch (e) { oops(e); }
};

/* ---------- export ---------- */
function doExport(keys) {
  if (!keys.length) return;
  toast(`Экспорт ${keys.length}…`);
  exported({ keys }, r => `Готово: ${r.done} файлов → ${r.dir}`);
}
async function exported(body, done) {
  try {
    const r = await api("/api/export", body), bad = r.failed.length;
    toast(done(r) + (bad ? `, ошибок: ${bad}` : ""), bad > 0);
  } catch (e) { oops(e); }
}

/* ---------- the trash ---------- */
/* «Удалить» only moves a file there (it stays on the disk and can
   be brought back); from the trash itself the deletion is for good.
   It is a place of its own, as «Повторы» are: it opens with nothing narrowed
   down (the number on its button counts all that is in it), and however it is
   left, the filters there were come back, and in the same collection the same
   place, too */
const WIDE = { site: "all", kind: "all", q: "", acc: "", period: "all", gone: "", run: null, author: null };
const inTrash = () => gal.coll === "trash", inNotes = () => gal.coll === "notes";
const aside = (id = gal.coll) => /^(trash|dupes)$/.test(id);
const backTo = () => gal.before ? gal.before.coll : "all";
const narrowed = () => Object.keys(WIDE).some(k => gal[k] !== WIDE[k]);
function narrow(to) {
  for (const k in WIDE) gal[k] = to[k];
  clearTimeout(qTimer); $("#q").value = gal.q;
  chosen("#fKind", gal.kind);
  renderSiteFilter(); renderAccFilter(); renderPeriod();
}
// -> the place to go back to, if this is where one was before the trash
function chooseColl(id) {
  let place = null;
  if (id !== gal.coll && (aside() || aside(id))) {
    setSelecting(false);  // what can be done with the files is not the same there
    if (!aside()) {
      gal.before = { coll: gal.coll, place: view === "gallery" ? capturePlace() : gal.place };
      for (const k in WIDE) gal.before[k] = gal[k];
    }
    if (aside(id)) narrow(WIDE);
    else {
      if (id === backTo()) place = gal.before && gal.before.place;
      narrow(gal.before || WIDE); gal.before = null;
    }
  }
  if (id !== shelf.more) shelfFold();
  gal.coll = id; renderColls();
  return place;
}
function showColl(id) {
  const place = chooseColl(id);
  if (view === "gallery" && place) reloadInPlace(place); else showGallery();
}

const askTrash = n => n < 2 || ask(t(`Удалить в корзину: ${nFiles(n)}? Там они пролежат ${state.trash.days} дней, их можно вернуть.`), { ok: "В корзину" });
async function doDelete(keys) {
  if (!keys.length) return;
  const forever = view === "gallery" && inTrash(), n = keys.length;
  if (forever) { if (!await ask(t(`Удалить навсегда: ${nFiles(n)}? Вернуть будет нельзя, и повторно они скачиваться не будут.`), { ok: "Удалить навсегда", kill: true })) return; }
  else if (!await askTrash(n)) return;
  try {
    if (forever) await api("/api/trash", { action: "purge", keys }); else await api("/api/delete", { keys });
    toast(forever ? "Удалено навсегда" : `В корзине: ${nFiles(n)}`);
    leaveGallery(keys);
  } catch (e) { oops(e); }
}
async function doRestore(keys) {
  if (!keys.length) return;
  try {
    const r = await api("/api/trash", { action: "restore", keys });
    toast(`Возвращено из корзины: ${nFiles(r.done)}`);
    leaveGallery(keys);  // they leave the trash view
  } catch (e) { oops(e); }
}
/* files that left what is shown (deleted, or brought back from the trash) go
   from the page where it stands: the scroll stays, and an open viewer moves
   on to the next file, inside the same album while it has any */
function leaveGallery(keys) {
  setSelecting(false);
  if (inDupes()) { closeLb(); goneFromDupes(new Set(keys)); refresh().then(findDupes); return; }
  const fromLb = !$("#lb").classList.contains("hidden") && lbList === gal.files;
  const next = fromLb ? fileAfter(cur(), new Set(keys)) : null;
  const seen = gal.totalFiles; dropFiles(new Set(keys));
  if (lbBack) keys.forEach(k => { delete lbBack.it.pics[k]; });
  if (fromLb && next) { lbIndex = gal.files.indexOf(next); renderLb(); } else leaveLb();
  refresh();
  // the last ones: the "empty" note; not all of them were on the page yet: anew
  if (!gal.items.length || seen - gal.totalFiles < keys.length) resetGallery();
}
// where the viewer goes when f and the other gone files are gone
function fileAfter(f, gone) {
  const e = f && entryOf(f);
  if (e && e.album) {
    const pos = e.album.indexOf(f);
    const rest = e.album.filter(x => !gone.has(x.key));
    if (rest.length) return e.album.slice(pos + 1).find(x => !gone.has(x.key)) || rest[rest.length - 1];
  }
  const i = gal.files.indexOf(f);
  return gal.files.slice(i + 1).find(x => !gone.has(x.key)) || gal.files.slice(0, i).reverse().find(x => !gone.has(x.key)) || null;
}
function dropFiles(gone) {
  for (let i = gal.files.length - 1; i >= 0; i--) if (gone.has(gal.files[i].key)) gal.files.splice(i, 1);  // lbList is this same array
  for (let i = gal.items.length - 1; i >= 0; i--) {
    const e = gal.items[i], files = filesOf(e), rest = files.filter(f => !gone.has(f.key));
    if (rest.length === files.length) continue;
    gal.totalFiles -= files.length - rest.length;
    if (rest.length) {
      // an album keeps its tile; its first file may be another now (gal.files
      // holds the album's own objects, so a lone one becomes the entry itself)
      const ne = rest.length > 1 ? Object.assign({}, rest[0], { album: rest }) : rest[0];
      ne.day = e.day;
      gal.items[i] = ne;
    } else { gal.items.splice(i, 1); gal.total--; }
  }
  layoutRows(); showTiles(true); renderCount();
}
function renderCount() {
  $("#count").textContent = (gal.totalFiles > gal.total ? `${gal.total} шт. · ${nFiles(gal.totalFiles)}` : `${gal.total} шт.`)
    + (gal.lengthsLeft ? ` · ${t(`узнаю длину видео, ещё ${gal.lengthsLeft}`)}` : "");
  updSel();  // «Выбрать все» goes by what is found
}
function renderTrash() {
  const { count, size, days } = (state && state.trash) || { count: 0, size: 0, days: 30 }, on = inTrash();
  $("#trashBanner").classList.toggle("hidden", !on);
  $("#trashInfo").textContent = count ? `В корзине ${nFiles(count)} · ${fmtBytes(size)}. Файл стирается насовсем через ${days} дней после удаления.`
    : `Корзина пуста. Удалённые файлы лежат здесь ${days} дней.`;
  $("#trashEmpty").classList.toggle("hidden", !count);
  $("#trashBtn").classList.toggle("on", on);
  $("#trashBtn span").textContent = on ? "Закрыть корзину" : "Корзина";
  setTitle($("#trashBtn"), on ? "Вернуться туда, где галерея была до корзины" : "Удалённые файлы: их можно вернуть или стереть насовсем");
  $("#trashNum").textContent = on ? "" : count || "";
  for (const id of ["#selFav", "#selTag", "#selInto", "#selExport", "#selZip"]) $(id).classList.toggle("hidden", on);
  $("#selRestore").classList.toggle("hidden", !on);
  $("#selDelete span").textContent = on ? "Удалить навсегда" : "Удалить";
  setTitle($("#selDelete"), on ? "Стереть с диска: вернуть будет нельзя" : "В корзину: оттуда файлы можно вернуть");
  $("#trashDays").textContent = days;
  $("#trashStatus").className = "status" + (count ? "" : " ok");
  $("#trashStatus").textContent = count ? `Сейчас в корзине: ${nFiles(count)} · ${fmtBytes(size)}` : "Корзина пуста";
}
$("#selRestore").onclick = () => doRestore([...gal.sel]);
$("#lbRestore").onclick = () => doRestore([cur().key]);
$("#trashEmpty").onclick = async () => {
  if (!await ask(t(`Очистить корзину? Удалятся навсегда: ${nFiles(state.trash.count)}.`), { ok: "Очистить", kill: true })) return;
  try { await api("/api/trash", { action: "empty" }); toast("Корзина очищена"); setSelecting(false); await refresh(); resetGallery(); }
  catch (e) { oops(e); }
};
/* files deleted for good are never downloaded again: unless this is asked */
const blocked = () => (state && state.trash && state.trash.blocked) || {};  // by site
const nBlocked = () => Object.values(blocked()).reduce((sum, n) => sum + n, 0);
function renderBlocked() {
  const n = nBlocked(), parts = Object.entries(blocked()).sort((x, y) => y[1] - x[1]).map(([site, k]) => `${t(site)}: ${k}`).join(", ");
  $("#blockedInfo").textContent = n ? `${t("Удалены насовсем и больше не скачиваются")}: ${nFiles(n)} (${parts})` : "";
  $("#unblock").classList.toggle("hidden", !n);
}
$("#unblock").onclick = async () => {
  const n = nBlocked();
  if (!n || !await ask(t(`Разрешить скачать снова: ${nFiles(n)}? Эти файлы удалены насовсем, поэтому сейчас не скачиваются. После этого они вернутся при следующем скачивании, если ещё есть на сайтах. Следующий проход по этим сайтам будет полным, то есть дольше обычного.`), { ok: "Разрешить" })) return;
  try { const r = await api("/api/trash", { action: "unblock" }); toast(`Снова можно скачать: ${nFiles(r.done)}`); await refresh(); }
  catch (e) { oops(e); }
};
$("#trashOpen").onclick = () => showColl("trash");
$("#trashBtn").onclick = () => showColl(inTrash() ? backTo() : "trash");
