/* The viewer: one file as large as it goes, and all that is known of it */

let lbIndex = -1, lbList = gal.items;  // the viewer: a file of which list
let lbWay = 1;  // the way it is leafed through: 1 onwards, -1 back
let lbBack = null;  // the record whose picture is looked at: { list, it, top }
let restTimer = 0;
const cur = () => lbList[lbIndex];

function openLb(idx, list) {
  lbList = list; lbIndex = idx; lbWay = 1; $("#lb").classList.remove("hidden"); renderLb(); playBackdrop();
}
function closeLb() {
  leaveSheet(); rememberPlace(lbVideo());
  $("#lb").classList.add("hidden"); $("#lbStage").innerHTML = ""; lbIndex = -1; lbBack = null; letGo(); pinFor(null); playBackdrop();
  if (inDupes()) drawDupes();  // a star may have been put on or taken off
  if (isFull() || fullBusy) fullOff();
  writing.then(afterWords);
}
// out of the viewer; from a picture of a record: back to the record
function leaveLb() {
  if (!lbBack) return closeLb();
  const { list, it, top } = lbBack;
  lbBack = null; openLb(list.indexOf(it), list); sheet.box.scrollTop = top;
}
async function stepLb(d, held) {  // held: the arrow is kept down
  let n = lbIndex + d;
  if (lbList === gal.files && n >= gal.files.length && !gal.done) await loadMore();
  if (n < 0 || n >= lbList.length) { lbNav(); return; }
  lbIndex = n; lbWay = d; renderLb(held);
}
// "3 / 120" and arrows that vanish at the ends (the gallery may still load more)
function lbNav() {
  const more = lbList === gal.files && !gal.done;
  const total = lbList === gal.files ? Math.max(gal.totalFiles, gal.files.length) : lbList.length;
  $("#lbCount").textContent = total > 1 ? `${lbIndex + 1} / ${total}` : "";
  $("#lbPrev").disabled = lbIndex <= 0;
  $("#lbNext").disabled = lbIndex >= lbList.length - 1 && !more;
}

/* the file the viewer is at. From the trash: only "bring back" and "delete for
   good"; a record of the user's own exists once it is saved */
const isRec = it => it.kind === "text", isNew = it => isRec(it) && !it.key;
function renderLb(held) {
  const it = cur(); if (!it) return;
  drawFile(it, held); drawButtons(it); drawWords(it); renderMine(it); drawPost(it); lbNav();
}
// drawn again after a tag, a star, a collection: what is there stays, a video
// goes on, a picture zoomed in stays so
function drawFile(it, held) {
  const st = $("#lbStage"), was = st.firstElementChild;
  if (was && was._it === it) return;
  leaveSheet(); rememberPlace(lbVideo());  // the record, the video being left
  st.classList.remove("vidle", "vwait"); clearTimeout(idleTimer); clearTimeout(restTimer);
  if (held && hasSmall(it)) return passBy(it);
  st.replaceChildren(isRec(it) ? sheetOf(it) : isPic(it) ? firstLook(it) : videoOf(it));
  st.firstElementChild._it = it;
  if (lbVideo()) wirePlayer(lbVideo(), it);
  zoomReset(); lookAhead(it);
}
const isPic = it => it.kind === "image" || it.ext === "gif";  // an imported .gif is a picture file
const dims = it => it.w && it.h ? `${it.w}×${it.h}` : "";
const hasSmall = it => it.thumb && it.w && it.h;
const smallOf = it => pics.kept.get(it.thumb) || `/thumb/${it.thumb}`;
// a preview takes the room of the file it stands for, or everything would jump
// once the file is there
function takeRoom(el, w, h) {
  if (!w || !h) return;
  el.classList.add("room"); el.style.setProperty("--w", w + "px"); el.style.setProperty("--r", w / h);
}
function videoOf(it) {
  const v = document.createElement("video");
  v.playsInline = v.autoplay = true;
  if (it.kind === "gif") v.loop = v.muted = true; else v.className = "play";
  if (it.thumb) v.poster = smallOf(it);
  takeRoom(v, it.w, it.h);
  v.addEventListener("loadedmetadata", () => takeRoom(v, v.videoWidth, v.videoHeight));  // the site may have been wrong, or silent
  v.src = `/blob/${it.blob}`;
  return v;
}

/* The pictures around the one on the screen are read and drawn before they are
   asked for, so that leafing shows them at once: a large one takes up to half a
   second, and was seen coming. They wait in #lbAhead, which can't be seen: there
   the engine makes them ready at the size they are looked at. (im.decode() does
   it with every pixel they have, for twice the video memory.)
   ahead: their elements by the blob, the one on the screen among them */
const ahead = new Map();
function picture(it) {
  let im = ahead.get(it.blob);
  if (!im) {
    ahead.set(it.blob, im = imageAt(`/blob/${it.blob}`));
    im.there = new Promise(done => { im.onload = im.onerror = done; });  // a broken one is shown as it is
  }
  return im;
}
function imageAt(src) {
  const im = new Image();
  im.alt = ""; im.draggable = false; im.decoding = "sync"; im.src = src;  // sync: never drawn half there
  return im;
}
function previewOf(it) {
  const was = $("#lbStage").firstElementChild;
  if (was && was._of === it) return was;  // it was passing by, and the arrow was let go
  const im = imageAt(smallOf(it));
  im._of = it; takeRoom(im, it.w, it.h);
  return im;
}
// the arrow is held down: previews run by, the file comes once it is let go. A
// large one would stop them all while it is made ready
function passBy(it) {
  $("#lbStage").replaceChildren(previewOf(it)); zoomReset();
  restTimer = setTimeout(renderLb, 100);
}
// the picture, or its preview in its place until it is there
function firstLook(it) {
  const im = picture(it);
  im.decoding = "sync";
  if (im.complete || !hasSmall(it)) return im;
  const small = previewOf(it);
  im.there.then(() => { im._it = it; small.replaceWith(im); zoomApply(); });  // passed meanwhile, it has no place to give
  return small;
}
async function lookAhead(it) {
  const near = [0, lbWay, 2 * lbWay, -lbWay].map(d => lbList[lbIndex + d]).filter(x => x && isPic(x));
  letGo(near);
  // one after another: the one on the screen first, then those that are read already
  for (const x of near.sort((a, b) => ahead.has(b.blob) - ahead.has(a.blob))) {
    const im = picture(x);
    await im.there;
    if (cur() !== it) return;
    if (im.isConnected || x.ext === "gif") continue;  // a .gif would play there, unseen
    im.decoding = "async"; im.style.transform = "";
    $("#lbAhead").append(im);
  }
}
function letGo(but = []) {
  for (const [blob, im] of ahead)
    if (!but.some(x => x.blob === blob)) { im.remove(); im.removeAttribute("src"); ahead.delete(blob); }
}
function drawButtons(it) {
  const trashed = !!it.trashed, fresh = isNew(it), pic = !!lbImg() && !trashed;
  for (const id of ["#lbFav", "#lbColl", "#lbExport"]) $(id).classList.toggle("hidden", trashed || fresh);
  $("#lbDelete").classList.toggle("hidden", fresh);
  $("#lbRestore").classList.toggle("hidden", !trashed);
  $("#lbDelete").textContent = trashed ? "Удалить навсегда" : "Удалить";
  setTitle($("#lbDelete"), trashed ? "Стереть с диска (Del)" : "В корзину (Del)");
  $("#lbCopy").classList.toggle("hidden", !pic);
  $("#lbFav").classList.toggle("wide", !pic);
  $("#lbFav").classList.toggle("on", !!it.fav);
  $("#lbFav span").textContent = it.fav ? "В избранном" : "В избранное";
  $("#lbOpen").classList.toggle("hidden", !it.url);
  $("#lbColls").innerHTML = (it.colls || []).map(collOf).filter(Boolean)
    .map(c => `<span>${esc(c.name)}<b data-uc="${c.id}" title="${esc(t("Убрать из подборки"))}">×</b></span>`).join("");
}
$("#lbColls").addEventListener("click", async e => {
  const it = cur(), id = e.target.dataset.uc;
  if (!it || !id) return;
  try {
    await api("/api/collections", { action: "remove", id, keys: [it.key] });
    it.colls = it.colls.filter(x => x !== id);
    await refresh(); renderLb();
  } catch (err) { oops(err); }
});
// whose it is, from where, what it says
function drawWords(it) {
  const local = it.site === "local", rec = isRec(it), site = siteMeta(it.site);
  // a file from the computer: its name and folder instead of an author
  $("#lbWho").innerHTML = rec ? "" : local ? `${esc(it.filename || it.text)}<span class="muted"><b>${esc(it.author)}</b></span>`
    : `<b>${esc(it.author_name || it.author)}</b><span class="muted">@${esc(it.author)}</span>`;
  // the name (or the folder of a file from the computer) shows all their files
  const all = !!it.author && !it.trashed;
  $("#lbWho").classList.toggle("link", all);
  setTitle($("#lbWho"), all ? t(local ? "Все файлы из этой папки" : "Все файлы этого автора") : "");
  const date = it.date ? new Date(it.date).toLocaleString(LOC(), { dateStyle: "medium", timeStyle: "short" }) : "";
  const part = it.count > 1 ? `${it.num + 1 - site.first_num} из ${it.count}` : "";
  // another site's link: its own name (imgur…), not «Другие сайты»
  $("#lbMeta").textContent = [it.origin || site.title, date].filter(Boolean).join(" · ") + "\n"
    + [part, dims(it), it.duration && fmtLen(it.duration), !isNew(it) && fmtBytes(it.size)].filter(Boolean).join(" · ");
  // gone from where it came from (Syncer._gone): kept here all the same
  $("#lbGone").classList.toggle("hidden", !it.gone);
  $("#lbGone").textContent = it.gone ? t(`Нет на сайте с ${new Date(it.gone * 1000).toLocaleDateString(LOC(), { dateStyle: "medium" })}`) : "";
  $("#lbText").textContent = rec ? "" : it.text || "";
  $("#lbTags").innerHTML = (it.tags || []).map(x => `<span>${esc(x)}</span>`).join("");
}
$("#lbTags").addEventListener("click", e => { if (e.target.tagName === "SPAN") searchTag(e.target.textContent); });
// the other files of its post, and one tile for them all or a tile for each
function drawPost(it) {
  const entry = lbList === gal.files ? entryOf(it) : null, album = entry && entry.album;
  $("#lbAlbum").classList.toggle("hidden", !album);
  setHtml($("#lbAlbum"), !album ? "" : album.map((f, i) =>
    `<img data-i="${i}" class="${f === it ? "on" : ""}" src="/thumb/${f.thumb}" alt="" title="${i + 1} из ${album.length}">`).join(""));
  const split = $("#lbSplit");
  split.classList.toggle("hidden", !!it.trashed || !(album || it.split));
  split.textContent = album ? `Разъединить пост (${album.length})` : "Собрать пост обратно";
  setTitle(split, album ? "Показывать файлы этого поста в галерее по отдельности" : "Снова показывать файлы этого поста одной плиткой");
}
$("#lbAlbum").addEventListener("click", e => {
  const entry = cur() && entryOf(cur()), file = entry && entry.album && entry.album[e.target.dataset.i];
  if (file) { lbIndex = gal.files.indexOf(file); renderLb(); }
});
$("#lbWho").onclick = e => {
  const it = cur();
  if (it && $("#lbWho").classList.contains("link") && e.target.closest("b")) showAuthor(it);
};

$("#lbClose").onclick = leaveLb;
$("#lbPrev").onclick = () => stepLb(-1);
$("#lbNext").onclick = () => stepLb(1);
$("#lbOpen").onclick = () => api("/api/open", { url: cur().url }).catch(oops);
$("#lbExport").onclick = () => doExport([cur().key]);
$("#lbDelete").onclick = () => doDelete([cur().key]);
$("#lbColl").onchange = () => addToColl($("#lbColl"), [cur().key]);
$("#lbSplit").onclick = async () => {
  const it = cur(), e = entryOf(it), split = !!(e && e.album);
  try {
    await api("/api/album", { post: it.post, split });
    const n = split ? e.album.length : 0;
    toast(split ? `Пост разъединён: ${n} ${plural(n, "отдельный файл", "отдельных файла", "отдельных файлов")}` : "Пост снова одной плиткой");
    closeLb(); resetGallery();
  } catch (err) { oops(err); }
};
$("#lbFav").onclick = async () => {
  const it = cur(); const on = !it.fav;
  try {
    await api("/api/fav", { keys: [it.key], on }); it.fav = on; renderLb();
    const e = entryOf(it); if (e) { if (e.album) e.fav = e.album[0].fav; updTile(e); }
    refresh();
  } catch (e) { oops(e); }
};
$("#lbStage").onclick = e => {
  if (pin.on) return pinAt(e);
  if (e.target !== $("#lbStage")) return;
  if (isFull()) { if (lbVideo()) playToggle(lbVideo()); return; }
  leaveLb();
};

/* copy: the app itself puts the picture on the clipboard (Ctrl+V into a
   chat), kept out of Windows' clipboard history and cloud clipboard, and
   wiped when the vault locks */
$("#lbCopy").onclick = async () => {
  const it = cur(); if (!it || $("#lbCopy").classList.contains("hidden")) return;
  try {
    const r = await api("/api/copy", { key: it.key });
    toast(r.frame ? "Скопирован первый кадр GIF — вставь Ctrl+V" : "Картинка скопирована — вставь Ctrl+V");
  } catch (e) { oops(e); }
};

/* zoom: the wheel zooms at the cursor, a double click shows the picture at
   its own size (and back), dragging moves a zoomed picture. Only a CSS
   transform: nothing is decoded or stored anew. */
const zoom = { s: 1, x: 0, y: 0, drag: null };
const lbImg = () => $("#lbStage > img");  // (not one that stands in a record)
function zoomApply() {
  const im = lbImg();
  if (im) im.style.transform = zoom.s > 1 ? `translate(${zoom.x}px, ${zoom.y}px) scale(${zoom.s})` : "";
  $("#lbStage").classList.toggle("zoomed", zoom.s > 1);
  placeSpots();
}
function zoomReset() { zoom.s = 1; zoom.x = zoom.y = 0; zoom.drag = null; zoomApply(); }
// keep the middle of the stage covered, so the picture can't be lost off-screen
function zoomClamp(base, size) {
  const st = $("#lbStage").getBoundingClientRect(), cx = st.left + st.width / 2, cy = st.top + st.height / 2;
  zoom.x = Math.min(cx - base.x, Math.max(cx - base.x - size.w * zoom.s, zoom.x));
  zoom.y = Math.min(cy - base.y, Math.max(cy - base.y - size.h * zoom.s, zoom.y));
}
function zoomGeom(im) {  // where the picture is and how big, unzoomed (transform-origin 0 0)
  const r = im.getBoundingClientRect();
  return { base: { x: r.left - zoom.x, y: r.top - zoom.y }, size: { w: r.width / zoom.s, h: r.height / zoom.s } };
}
function zoomAt(s, px, py) {
  const im = lbImg(); if (!im) return;
  s = Math.min(Math.max(s, 1), 12);
  if (s <= 1.01) { zoomReset(); return; }
  const { base, size } = zoomGeom(im);
  if (px == null) { px = base.x + zoom.x + size.w * zoom.s / 2; py = base.y + zoom.y + size.h * zoom.s / 2; }
  // the point under the cursor stays under it
  zoom.x = px - base.x - (px - base.x - zoom.x) * s / zoom.s;
  zoom.y = py - base.y - (py - base.y - zoom.y) * s / zoom.s;
  zoom.s = s; zoomClamp(base, size); zoomApply();
}
$("#lbStage").addEventListener("wheel", e => {
  if (!lbImg()) return;
  e.preventDefault();
  zoomAt(zoom.s * (e.deltaY < 0 ? 1.25 : 0.8), e.clientX, e.clientY);
}, { passive: false });
$("#lbStage").addEventListener("dblclick", e => {
  const im = lbImg(); if (!im || e.target !== im) return;
  if (zoom.s > 1) { zoomReset(); return; }
  const shown = im.getBoundingClientRect().width;
  zoomAt(Math.max(im.naturalWidth / shown, 2), e.clientX, e.clientY);  // its own size, or at least twice
});
$("#lbStage").addEventListener("mousedown", e => {
  const im = lbImg(); if (!im || e.target !== im || zoom.s <= 1 || pin.on || e.button !== 0) return;
  e.preventDefault(); zoom.drag = { x: e.clientX - zoom.x, y: e.clientY - zoom.y, ...zoomGeom(im) };
  $("#lbStage").classList.add("dragging");
});
addEventListener("mousemove", e => {
  if (!zoom.drag) return;
  zoom.x = e.clientX - zoom.drag.x; zoom.y = e.clientY - zoom.drag.y;
  zoomClamp(zoom.drag.base, zoom.drag.size); zoomApply();
});
addEventListener("mouseup", () => { if (zoom.drag) { zoom.drag = null; $("#lbStage").classList.remove("dragging"); } });

addEventListener("keydown", e => {
  if ($("#lb").classList.contains("hidden") || asking()) return;
  if (isField(e.target)) return;  // its own, also when it has just been left by it: Esc leaves the words first
  // the player: space, M, Shift+arrows, < > (plain arrows still go to
  // the next file); preventDefault, or a focused button / the video itself
  // would take the key too
  const v = lbVideo();
  if (v && !e.ctrlKey && !e.altKey) {
    if (e.code === "Space") { e.preventDefault(); playToggle(v); return; }
    if (e.code === "KeyM") { v.muted = !v.muted; toast(v.muted ? "Звук выключен" : "Звук включён"); return; }
    if (e.shiftKey && (e.key === "ArrowRight" || e.key === "ArrowLeft")) {
      e.preventDefault();
      v.currentTime = Math.max(0, Math.min(v.duration || 0, v.currentTime + (e.key === "ArrowRight" ? 5 : -5)));
      return;
    }
    if (e.key === ">" || e.key === "<" || e.code === "Period" && e.shiftKey || e.code === "Comma" && e.shiftKey) {
      const up = e.key === ">" || e.code === "Period";
      const i = RATES.indexOf(v.playbackRate), now = i < 0 ? RATES.indexOf(1) : i;
      const r = RATES[Math.max(0, Math.min(RATES.length - 1, now + (up ? 1 : -1)))];
      v.playbackRate = r;
      toast(`Скорость ${rateText(r)}`);
      return;
    }
  }
  if (e.key === "Escape" && (isFull() || fullBusy)) fullSet(false);
  else if (e.key === "Escape" && pin.on) pinning(false);
  else if (e.key === "Escape") leaveLb();
  else if (e.key === "ArrowRight") stepLb(1, e.repeat);
  else if (e.key === "ArrowLeft") stepLb(-1, e.repeat);
  else if (e.key === "Delete") $("#lbDelete").click();
  else if (e.code === "KeyF" && !e.ctrlKey && !cur().trashed) $("#lbFav").click();
  else if (e.code === "KeyC" && e.ctrlKey && !String(getSelection())) { e.preventDefault(); $("#lbCopy").click(); }  // a selected post text copies as usual
  else if (e.key === "+" || e.key === "=") zoomAt(zoom.s * 1.25);
  else if (e.key === "-") zoomAt(zoom.s * 0.8);
  else if (e.key === "0") zoomReset();
});
