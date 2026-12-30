/* The user's own words on a file, by the side of it in the viewer: tags, a note,
   marks on a spot of a picture or on a moment of a video. Saved at once, found by
   the search */

function renderMine(it) {
  if (pin.it !== it) pinFor(it);
  $("#lbMine").classList.toggle("hidden", !!it.trashed || isNew(it));
  $("#lbNoted").classList.toggle("hidden", isRec(it));  // a record is its own note
  $("#lbMyTags").innerHTML = (it.my_tags || []).map((x, i) => `<span data-mt="${i}">${esc(x)}<b title="${esc(t("Убрать тег"))}">×</b></span>`).join("");
  $("#lbTagIn").value = "";
  if (document.activeElement !== $("#lbNote")) $("#lbNote").value = it.note || "";
  setTitle($("#lbPin"), lbVideo() ? "Отметить этот момент видео" : "Отметить место на картинке");
  drawMarks();
}
// note, marks or tags as they are now: on the page at once, to the app in turn
function saveMine(it, patch) {
  for (const [what, value] of Object.entries(patch)) {
    const field = what === "tags" ? "my_tags" : what;
    if (value.length) it[field] = value; else delete it[field];
  }
  return write(async () => {
    await api("/api/note", { keys: [it.key], ...patch });
    if (patch.tags) return;
    it.noted = Date.now() / 1000; wordsChanged(it); refresh();
  });
}
// on its tile at once; the order of «Заметки», where the last one is the first,
// is put right once the viewer closes
function wordsChanged(it) {
  const e = entryOf(it);
  if (e) updTile(e);
  if (inNotes() && !gal.stale) gal.stale = "place";
}
async function afterWords() {
  const { stale } = gal;
  gal.stale = "";
  if (!stale || !state.unlocked) return;
  await refresh();
  if (stale === "top") resetGallery(); else reloadInPlace();
}
$("#lbNote").addEventListener("change", () => {
  const it = cur(), note = $("#lbNote").value.trim();
  if (it && note !== (it.note || "")) saveMine(it, { note });
});
$("#lbNote").addEventListener("keydown", e => { if (e.key === "Escape") $("#lbNote").blur(); });

/* ---------- tags ---------- */
function setTags(it, tags) { saveMine(it, { tags }); renderMine(it); }
$("#lbMyTags").addEventListener("click", e => {
  const it = cur(), at = e.target.closest("[data-mt]"), tag = it && at && it.my_tags[at.dataset.mt];
  if (!tag) return;
  if (e.target.tagName === "B") setTags(it, it.my_tags.filter(x => x !== tag));
  else searchTag(tag);
});
function addTags(text) {
  const it = cur(); if (!it) return;
  const fresh = text.split(",").map(x => x.trim()).filter(Boolean);
  const have = it.my_tags || [];
  const tags = [...have, ...fresh.filter(x => !have.some(h => h.toLowerCase() === x.toLowerCase()))];
  if (tags.length !== have.length) setTags(it, tags);
  gal.myTags = [...fresh, ...gal.myTags.filter(x => !fresh.includes(x))];  // suggested from now on
  $("#lbTagIn").value = "";
}
/* tags used before, under the input: arrows and Enter, or a click */
function tagHints(show = true) {
  const box = $("#tagSug"), it = cur(), have = ((it && it.my_tags) || []).map(x => x.toLowerCase());
  const text = $("#lbTagIn").value.trim().toLowerCase();
  const list = show && it ? gal.myTags.filter(x => !have.includes(x.toLowerCase()) && x.toLowerCase().includes(text))
    .sort((a, b) => b.toLowerCase().startsWith(text) - a.toLowerCase().startsWith(text)).slice(0, 8) : [];
  box.innerHTML = list.map(x => `<div>${esc(x)}</div>`).join("");
  box.classList.toggle("hidden", !list.length);
}
$("#lbTagIn").addEventListener("focus", () => tagHints());
$("#lbTagIn").addEventListener("input", () => tagHints());
$("#lbTagIn").addEventListener("blur", () => tagHints(false));
$("#tagSug").addEventListener("mousedown", e => {
  e.preventDefault();  // the input keeps the focus
  if (e.target.parentElement === $("#tagSug")) { addTags(e.target.textContent); tagHints(false); }
});
$("#lbTagIn").addEventListener("keydown", e => {
  const items = $$("#tagSug div"), on = items.findIndex(x => x.classList.contains("on"));
  if ((e.key === "ArrowDown" || e.key === "ArrowUp") && items.length) {
    e.preventDefault();
    const n = on < 0 ? (e.key === "ArrowDown" ? 0 : items.length - 1) : (on + (e.key === "ArrowDown" ? 1 : items.length - 1)) % items.length;
    items.forEach((x, i) => x.classList.toggle("on", i === n));
  }
  else if (e.key === "Enter" || e.key === ",") { e.preventDefault(); addTags(e.key === "Enter" && on >= 0 ? items[on].textContent : $("#lbTagIn").value); tagHints(false); }
  else if (e.key === "Escape") $("#lbTagIn").blur();
});
$("#lbTagIn").addEventListener("change", () => { if ($("#lbTagIn").value.trim()) addTags($("#lbTagIn").value); });  // left without Enter

/* ---------- marks ----------
   it.marks: { x, y, text } on a picture, in parts of its sides, or { t, text }
   in a video, in seconds. The pin in the corner of the note makes one: where the
   next click on the picture is, or where the video stands. Their words are a list
   under the note; the dots lie on the picture only while the mouse moves there */

// it: whose they are; on: that click is waited for; fresh: a mark that has no
// words yet; play: the video goes on once it has them
const pin = { it: null, on: false, fresh: null, play: false };
const marksOf = it => [...(it.marks || []), ...(pin.fresh ? [pin.fresh] : [])].sort((a, b) => (a.t ?? 0) - (b.t ?? 0));
const lbPic = () => $("#lbStage").firstElementChild;  // the picture, or a video without the player
function pinning(on) {
  pin.on = on; $("#lb").classList.toggle("pinning", on); $("#lbPin").classList.toggle("on", on);
}
// another file is looked at, or none
function pinFor(it) { Object.assign(pin, { it, fresh: null, play: false }); pinning(false); spotsEye.disconnect(); }
$("#lbPin").onclick = () => {
  const v = lbVideo();
  if (v) { pin.play = !v.paused; v.pause(); newMark({ t: Math.round(v.currentTime * 10) / 10 }); }
  else { pinning(!pin.on); if (pin.on) toast("Кликни по месту на картинке"); }
};
// the click that was waited for; beside the picture it is a change of mind
function pinAt(e) {
  const r = lbPic().getBoundingClientRect(), x = (e.clientX - r.left) / r.width, y = (e.clientY - r.top) / r.height;
  $("#toast").className = "hidden";  // it has been done
  if (x >= 0 && x <= 1 && y >= 0 && y <= 1) newMark({ x, y }); else pinning(false);
}
function newMark(m) {
  pin.fresh = { ...m, text: "" }; pinning(false); drawMarks(); wordsAt(pin.fresh).focus();
}
// its words as they are now; without any it goes
function setMark(row) {
  const { it } = pin, m = row._m, text = row.querySelector("textarea").value.trim(), all = marksOf(it);
  if (m === pin.fresh) { pin.fresh = null; pin.play = false; }
  if (text === m.text) return;
  m.text = text; saveMine(it, { marks: all.filter(x => x.text) });
}

/* the list under the note */
const marksBox = $("#lbMarks"), rowOfMark = e => e.target.closest(".mk");
const wordsAt = m => [...marksBox.children].find(row => row._m === m).querySelector("textarea");
function drawMarks() {
  if (!pin.it || marksBox.contains(document.activeElement)) return;  // one is being written
  const all = marksOf(pin.it);
  marksBox.replaceChildren(...all.map((m, i) => {
    const row = document.createElement("div");
    row._m = m; row.className = "mk";
    row.innerHTML = ("t" in m ? `<button class="at" title="Перейти к этому моменту">${clock(m.t)}</button>` : `<b>${i + 1}</b>`)
      + `<textarea rows="1" maxlength="500" aria-label="Отметка"></textarea><button class="x" title="Убрать отметку" aria-label="Убрать отметку">${svg(`<use href="#icon-x"/>`)}</button>`;
    row.querySelector("textarea").value = m.text;
    return row;
  }));
  drawSpots(all); drawTicks();
}
marksBox.addEventListener("mousedown", e => { if (e.target.closest("button")) e.preventDefault(); });  // the words keep the focus
marksBox.addEventListener("click", e => {
  const row = rowOfMark(e), v = lbVideo();
  if (e.target.closest(".at") && v) v.currentTime = row._m.t;
  if (!e.target.closest(".x")) return;
  const field = row.querySelector("textarea");
  field.value = ""; field.blur(); setMark(row); row.remove(); drawMarks();
});
marksBox.addEventListener("focusin", e => litSpot(rowOfMark(e)._m));
marksBox.addEventListener("focusout", e => {
  if (e.target.tagName === "TEXTAREA") setMark(rowOfMark(e));
  setTimeout(drawMarks, 0);  // once the focus is where it goes: into another one the list stays as it is
});
marksBox.addEventListener("keydown", e => {
  const done = e.key === "Enter" && !e.shiftKey && !e.isComposing, off = e.key === "Escape", goOn = pin.play;
  if (e.target.tagName !== "TEXTAREA" || !done && !off) return;
  e.preventDefault(); e.stopPropagation();
  if (off) e.target.value = rowOfMark(e)._m.text;
  e.target.blur();
  if (goOn && lbVideo()) lbVideo().play().catch(() => {});
});
marksBox.addEventListener("pointerover", e => { if (!marksBox.contains(document.activeElement)) litSpot(rowOfMark(e) && rowOfMark(e)._m); });
marksBox.addEventListener("pointerleave", () => { if (!marksBox.contains(document.activeElement)) litSpot(null); });

/* the dots over the picture, each with its words beside it */
function drawSpots(all) {
  const spots = all.filter(m => "x" in m), box = document.createElement("div");
  $$("#lbStage .spots").forEach(x => x.remove()); spotsEye.disconnect();
  if (!spots.length) return;
  box.className = "spots"; box.dataset.raw = "";
  box.append(...spots.map((m, i) => {
    const dot = document.createElement("div"), words = document.createElement("span");
    dot._m = m; words.textContent = m.text;
    dot.append(i + 1, ...(m.text ? [words] : []));
    dot.onclick = () => wordsAt(m).focus();
    return dot;
  }));
  $("#lbStage").append(box); placeSpots();
  spotsEye.observe($("#lbStage")); spotsEye.observe(lbPic());
}
// where the picture lies now: zoomed, moved, in a window of another size
function placeSpots() {
  const box = $("#lbStage .spots");
  if (!box) return;
  const r = lbPic().getBoundingClientRect(), s = box.getBoundingClientRect();
  box.classList.toggle("hidden", !r.width);  // not here yet
  for (const dot of box.children) {
    const x = r.left - s.left + dot._m.x * r.width;
    dot.style.left = x + "px"; dot.style.top = r.top - s.top + dot._m.y * r.height + "px";
    dot.classList.toggle("flip", x > s.width / 2);
  }
}
const spotsEye = new ResizeObserver(placeSpots);
function litSpot(m) { $$("#lbStage .spots > div").forEach(dot => dot.classList.toggle("on", dot._m === m)); }
let spotsTimer = 0;
$("#lb .stage").addEventListener("pointermove", () => {
  $("#lbStage").classList.add("spotted"); clearTimeout(spotsTimer);
  spotsTimer = setTimeout(() => $("#lbStage").classList.remove("spotted"), 1800);
});

/* …and the ticks on the line of the player */
function drawTicks() {
  const v = lbVideo(), line = $("#lbStage .vline");
  if (!v || !line) return;
  line.querySelectorAll("i").forEach(x => x.remove());
  if (Number.isFinite(v.duration)) line.append(...marksOf(pin.it).map(m => {
    const tick = document.createElement("i");
    tick.style.setProperty("--at", m.t / v.duration);
    return tick;
  }));
}
// the mark at that moment, or a little beside it
const markNear = (at, beside) => marksOf(pin.it).filter(m => Math.abs(m.t - at) < beside)
  .sort((a, b) => Math.abs(a.t - at) - Math.abs(b.t - at))[0];
