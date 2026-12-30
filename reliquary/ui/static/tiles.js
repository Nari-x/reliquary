/* The tiles of the gallery: where each one stands, which of them are in the
   page, their previews and their size */

/* «Квадратами»: an even grid, the pictures cropped. «Целиком»: rows of about
   one height, every picture in its own shape. gal.size (px) is a square's
   least side or a row's height, so both looks are about as dense */
const GAP = 8, EDGE = 4;  // between the tiles; a tile's own border, both sides (app.css)
const SIZE = { min: 100, max: 440, step: 20 };
// width / height. A phone's screen (9:21) and two monitors' wallpaper (32:9)
// still fit whole; longer than that is cropped: a comic strip would be a thread
const shapeOf = e => Math.min(3.6, Math.max(.42, (e.w > 0 && e.h > 0 ? e.w / e.h : e.r) || 1));
/* shapes in order (null: a day's heading, it ends the row) -> [width, height,
   x] of each tile. A row ends where its height, stretched to the full width,
   comes closest to size, but never far above it (a portrait before a panorama
   would be higher than the screen); the last one keeps the size if it is far
   from full */
function rowsOf(shapes, width, size) {
  const out = new Array(shapes.length).fill(null);
  let row = [], sum = 0;
  const high = (n, sum) => (width - GAP * (n - 1) - EDGE * n) / sum;  // the pictures of a full row
  const close = last => {
    if (!row.length) return;
    let h = high(row.length, sum), x = 0, at = 0;
    if (last && h > size * 1.25) h = size;
    row.forEach((i, k) => {  // rounded so that together they are exactly the width
      x += shapes[i] * h + EDGE;
      out[i] = [Math.round(x) - at, Math.round(h + EDGE), at + GAP * k]; at = Math.round(x);
    });
    row = []; sum = 0;
  };
  shapes.forEach((r, i) => {
    if (r == null) { close(true); return; }
    if (row.length) {
      const without = high(row.length, sum), and = high(row.length + 1, sum + r);
      if (and <= size && size / and > without / size && without <= size * 1.7) close(false);
    }
    row.push(i); sum += r;
    if (high(row.length, sum) <= size) close(false);
  });
  close(true);
  return out;
}
// the same for squares
function squaresOf(shapes, width, size) {
  const n = Math.max(1, Math.floor((width + GAP) / (size + GAP))), side = (width - GAP * (n - 1)) / n;
  let k = 0;
  return shapes.map(r => { if (r == null) { k = 0; return null; } const at = k++ % n; return [side, side, at * (side + GAP)]; });
}
// «Заметки»: cards in columns, whatever the size and the look are
const cardsOf = (shapes, width) => squaresOf(shapes, width, 340).map(p => p && [p[0], 96, p[2]]);
const WAYS = { squares: squaresOf, whole: rowsOf, cards: cardsOf };
/* -> rows from the top down: { y, h, from, to } of the tiles from..to-1, or a
   day's heading over the tile from (to = from); x and w of every tile */
const HEAD = 19;  // a heading's height (app.css)
function placeTiles(items, width, size, way) {
  const x = new Float32Array(items.length), w = new Float32Array(items.length), rows = [], shapes = [];
  let day = "", i = 0, y = 0, row = null;
  for (const e of items) {
    if (e.day && e.day !== day) { day = e.day; shapes.push(null); }
    shapes.push(shapeOf(e));
  }
  for (const p of WAYS[way](shapes, width, size)) {
    if (!p) { y += rows.length ? 10 : 0; rows.push({ y, h: HEAD, from: i, to: i }); y += HEAD + 2 + GAP; continue; }
    if (!p[2]) { rows.push(row = { y, h: p[1], from: i, to: i }); y += p[1] + GAP; }
    x[i] = p[2]; w[i] = p[0]; row.to = ++i;
  }
  return { rows, x, w, height: Math.max(0, y - GAP) };
}
// rows from the top down -> the first of them for which past() is true
function firstRow(rows, past) {
  let a = 0, b = rows.length;
  while (a < b) { const m = (a + b) >> 1; past(rows[m]) ? b = m : a = m + 1; }
  return a;
}

/* Where every tile stands is worked out from the list alone (lay), and only
   the tiles near the screen are in the page (near: entry -> its element; a
   heading: by the key of the entry under it). So a gallery of 20 000 costs the
   engine no more than one of 200 */
const noTiles = () => ({ rows: [], x: [], w: [], height: 0, a: 0, b: -1 });
let lay = noTiles(), pass = 0;
const near = new Map();
// the grid's top edge, from the top of what the scroller shows
const gridTop = () => $("#grid").getBoundingClientRect().top - $("#scroller").getBoundingClientRect().top;
const rowOf = i => lay.rows[firstRow(lay.rows, r => r.to > i)];
function layoutRows(anew) {
  const g = $("#grid");
  if (anew || !gal.width) gal.width = Math.floor(g.getBoundingClientRect().width);
  if (!gal.width) return;  // another tab is open: done on the way back (rowsEye)
  lay = Object.assign(noTiles(), placeTiles(gal.items, gal.width, gal.size, inNotes() ? "cards" : gal.look));
  g.style.height = lay.height + "px";
}
function clearTiles() {
  for (const d of near.values()) dropTile(d);
  near.clear(); lay = noTiles(); held = seenTop = shelf.held = null;
  $("#grid").innerHTML = ""; $("#grid").style.height = "";
  // one that wasn't there is asked for again: the check may have repaired it
  for (const [id, url] of pics.kept) if (!url) pics.kept.delete(id);
}
// out of the page: its pictures and a playing video are let go at once
function dropTile(d) {
  d.querySelectorAll("video").forEach(v => { v.pause(); v.removeAttribute("src"); v.load(); });
  d.querySelectorAll("img").forEach(im => im.removeAttribute("src"));
  d.remove();
}
function showTiles(anew) {
  const s = $("#scroller"), high = s.clientHeight;
  if (view !== "gallery" || !gal.width || !high) return;
  const top = lay.top = -gridTop(), { rows } = lay;
  const a = firstRow(rows, r => r.y + r.h > top - high * 1.5);
  const b = Math.min(rows.length, firstRow(rows, r => r.y > top + high * 2.5)) - 1;
  if (anew || a !== lay.a || b !== lay.b) {
    lay.a = a; lay.b = b; pass++;
    const frag = document.createDocumentFragment();
    const stand = (key, make, x, y, w, h) => {
      let d = near.get(key);
      if (!d) { near.set(key, d = make()); frag.appendChild(d); }
      d.pass = pass; d.y = y;
      if (d.x !== x) d.style.left = (d.x = x) + "px";
      if (d.topAt !== y) d.style.top = (d.topAt = y) + "px";
      if (d.w !== w) { d.style.width = (d.w = w) + "px"; d.classList.toggle("slim", w < 84); }
      if (d.h !== h) d.style.height = (d.h = h) + "px";
    };
    for (let r = a; r <= b; r++) {
      const { y, h, from, to } = rows[r];
      if (from === to) stand(gal.items[from].key, () => dayHead(gal.items[from]), 0, y, gal.width, h);
      for (let i = from; i < to; i++) stand(gal.items[i], () => tile(gal.items[i]), lay.x[i], y, lay.w[i], h);
    }
    for (const [key, d] of near) if (d.pass !== pass) { near.delete(key); dropTile(d); }
    $("#grid").appendChild(frag);
  }
  askPics();
  // the list itself comes long before its end is near: at the smallest size a
  // quick turn of the wheel passes 500 tiles in a third of a second
  if (!gal.done && lay.height - top - high < Math.max(6000, high * 6)) loadMore();
}
function dayHead(e) {
  const h = document.createElement("div");
  h.className = "dayhdr"; h.innerHTML = `<span>${dayLabel(dayOf(e))}</span>`;
  return h;
}

/* The previews. One request for each, in the order of the tiles, could not
   keep up with the wheel, and the browser went on fetching what was long
   scrolled past. They come in bundles (server.py, Thumbs): first what is on
   the screen, or will be in a moment, then what is ahead, a little of what is
   behind. As data: addresses, for the engine many times quicker than a
   request or a blob: each. Kept in memory only, and gone when the vault locks */
const pics = { kept: new Map(), size: 0, asked: new Set(), lanes: 0, round: 0, speed: 0, y: 0, at: 0 };
const PICS = { lanes: 3, bundle: 32, keep: 64e6 };
function askPics() {
  while (pics.lanes < PICS.lanes) {
    const ids = wantedPics(PICS.bundle);
    if (!ids.length) return;
    bundle(ids);
  }
}
// the previews not here yet, the most needed first
function wantedPics(most) {
  const { rows } = lay, high = $("#scroller").clientHeight, ids = [];
  if (view !== "gallery" || !rows.length) return ids;
  const down = pics.speed >= 0, lead = Math.max(-high, Math.min(high, pics.speed * 80));
  let room = PICS.keep * .7;  // what is wanted at once always fits: nothing is thrown out to be asked again
  const row = r => {
    for (let i = rows[r].from; i < rows[r].to; i++) {
      const id = gal.items[i].thumb, got = pics.kept.get(id);
      if (!id) continue;
      room -= got == null ? 5e4 : got.length;
      if (got == null && !pics.asked.has(id)) ids.push(id);
    }
    return room > 0 && ids.length < most;
  };
  const top = lay.top + lead, ahead = high * (down ? 5 : 2.5), behind = high * (down ? 1.5 : 4);
  let next = firstRow(rows, r => r.y + r.h > top), prev = next - 1;
  while (next < rows.length && rows[next].y < top + high) if (!row(next++)) return ids.slice(0, most);
  for (;;) {
    const more = next < rows.length && rows[next].y < top + ahead, less = prev >= 0 && rows[prev].y + rows[prev].h > top - behind;
    if (!more && !less) return ids;
    for (let k = down ? 2 : 1; k-- && next < rows.length && rows[next].y < top + ahead;) if (!row(next++)) return ids.slice(0, most);
    for (let k = down ? 1 : 2; k-- && prev >= 0 && rows[prev].y + rows[prev].h > top - behind;) if (!row(prev--)) return ids.slice(0, most);
  }
}
const b64 = Uint8Array.prototype.toBase64 ? u => u.toBase64()
  : u => { let s = ""; for (let i = 0; i < u.length; i += 8192) s += String.fromCharCode.apply(null, u.subarray(i, i + 8192)); return btoa(s); };
async function bundle(ids) {
  const { round } = pics;
  pics.lanes++; ids.forEach(id => pics.asked.add(id));
  let data = null, locked = false;
  try {
    const r = await fetch("/thumbs?ids=" + ids.join(","));
    locked = r.status === 401;
    if (r.ok) data = new Uint8Array(await r.arrayBuffer());
  } catch (e) {}
  if (round !== pics.round) return;  // the vault got locked meanwhile
  pics.lanes--; ids.forEach(id => pics.asked.delete(id));
  if (!data) { if (!locked) setTimeout(askPics, 1000); return; }
  const v = new DataView(data.buffer);
  let at = 0;
  for (const id of ids) {
    const n = v.getUint32(at), url = n ? "data:image/jpeg;base64," + b64(data.subarray(at + 4, at + 4 + n)) : "";  // "": there is none
    at += 4 + n; pics.kept.set(id, url); pics.size += url.length;
  }
  for (const d of near.values()) if (d.want) showPic(d);
  if (pics.size > PICS.keep) forgetPics();
  askPics();
}
function showPic(d) {
  const url = pics.kept.get(d.want);
  if (url == null) return;
  const im = d.querySelector("img");
  if (url && im) im.src = url;
  d.want = null;
}
// the oldest go, but for those around the screen
function forgetPics() {
  const { rows } = lay, high = $("#scroller").clientHeight, stay = new Set();
  for (let r = firstRow(rows, r => r.y + r.h > lay.top - high * 5); r < rows.length && rows[r].y < lay.top + high * 6; r++)
    for (let i = rows[r].from; i < rows[r].to; i++) stay.add(gal.items[i].thumb);
  for (const [id, url] of pics.kept) {
    if (pics.size < PICS.keep * .85) return;
    if (!stay.has(id)) { pics.kept.delete(id); pics.size -= url.length; }
  }
}
function wipePics() { pics.round++; pics.kept.clear(); pics.asked.clear(); pics.size = pics.lanes = pics.speed = 0; }
$("#scroller").addEventListener("scroll", () => {
  const y = $("#scroller").scrollTop, now = performance.now(), gone = now - pics.at;
  pics.speed = gone > 200 ? 0 : gone > 0 ? pics.speed * .6 + (y - pics.y) / gone * .4 : pics.speed;  // px in a ms
  pics.y = y; pics.at = now;
  showTiles();
}, { passive: true });

/* the tiles change their size under the user: what is on the screen stays
   there. holdAt: the tile at that point of the screen (none given: the first
   one seen) and which part of it is there; holdTo: brings it back there */
function holdAt(x, y) {
  const s = $("#scroller");
  if (y == null && s.scrollTop < 60) return null;  // at the very top it stays at the top
  const line = y == null ? 56 : y - s.getBoundingClientRect().top;  // 56: right under the toolbar
  const at = line - gridTop(), left = $("#grid").getBoundingClientRect().left;
  const row = lay.rows[firstRow(lay.rows, r => r.to > r.from && r.y + r.h > at)];
  if (!row) return null;
  let i = row.from;
  if (x != null) while (i < row.to - 1 && lay.x[i + 1] <= x - left) i++;
  return { e: gal.items[i], line, part: Math.min(1, Math.max(0, (at - row.y) / row.h)) };
}
function holdTo(h) {
  const i = h ? gal.items.indexOf(h.e) : -1;
  if (i < 0 || !lay.rows.length) return;
  const row = rowOf(i);
  $("#scroller").scrollTop += gridTop() + row.y + row.h * h.part - h.line;
}
function applyLook() {
  chosen("#fLook", gal.look); slide($("#fSize"), gal.size);
  layoutRows(true);
}
function setLook(look, size, hold) {
  gal.look = look === "whole" ? "whole" : "squares";
  gal.size = Math.min(SIZE.max, Math.max(SIZE.min, +size || 180));
  applyLook(); holdTo(hold); showTiles(true); sharpSoon();
}
onChoice("#fLook", look => { if (look !== gal.look) { setLook(look, gal.size, holdAt()); saveLook(); } });
// x, y: where the mouse is (the wheel); the tile there holds still all the way
let held = null;
const stepped = size => Math.min(SIZE.max, Math.max(SIZE.min, SIZE.min + Math.round((size - SIZE.min) / SIZE.step) * SIZE.step));
function resizeTiles(size, x, y) {
  size = stepped(size);
  if (size === gal.size) return;
  if (!held || Date.now() - held.at > 700 || held.x !== x || held.y !== y) held = { tile: holdAt(x, y), x, y };
  held.at = Date.now();
  setLook(gal.look, size, held.tile); saveLook();
}
$("#fSize").oninput = () => resizeTiles(+$("#fSize").value);
$("#fSize").addEventListener("pointerup", () => $("#fSize").blur());  // the arrow keys are the page's again
/* Ctrl + wheel. A listener that may stop the scrolling is there only while
   Ctrl is held: with it the browser waits for the page at every turn */
let turned = 0, turnedAt = 0;
function wheelSize(e) {
  if (!e.ctrlKey || view !== "gallery") return;
  e.preventDefault();
  if (inNotes()) return;  // the cards have one size
  if (Date.now() - turnedAt > 300) turned = 0;
  turnedAt = Date.now(); turned += e.deltaY;
  if (Math.abs(turned) < 50) return;  // a touchpad comes in small steps
  // squares: on to where their number in a row changes, else nothing is seen
  const wide = $("#grid").clientWidth + GAP, inRow = size => Math.floor(wide / (size + GAP));
  let size = turned < 0 ? gal.size * 1.12 : gal.size / 1.12;
  if (gal.look === "squares") while (size > SIZE.min && size < SIZE.max && inRow(stepped(size)) === inRow(gal.size)) size += turned < 0 ? SIZE.step : -SIZE.step;
  resizeTiles(size, e.clientX, e.clientY); turned = 0;
}
let ctrlHeld = false;
function wheelReady(on) {
  if (on === ctrlHeld) return;
  ctrlHeld = on;
  if (on) $("#scroller").addEventListener("wheel", wheelSize, { passive: false });
  else $("#scroller").removeEventListener("wheel", wheelSize);
}
addEventListener("keydown", e => { if (e.key === "Control") wheelReady(true); });
addEventListener("keyup", e => { if (e.key === "Control") wheelReady(false); });
addEventListener("blur", () => wheelReady(false));
// kept in the vault's settings, written once the slider stands still
let lookTimer = 0;
function saveLook() { clearTimeout(lookTimer); lookTimer = setTimeout(putLook, 500); }
async function putLook() {
  clearTimeout(lookTimer); lookTimer = 0;
  if (!state || !state.unlocked || !settings || (settings.tile_view === gal.look && settings.tile_size === gal.size && settings.shelf === shelf.on)) return;
  await keep({ tile_view: gal.look, tile_size: gal.size, shelf: shelf.on }).catch(() => {});
}
/* the window got wider or narrower: other rows. What was seen last (seenTop,
   noted when the scrolling stops) is looked for after that */
let seenTop = null, seenTimer = 0;
$("#scroller").addEventListener("scroll", () => {
  clearTimeout(seenTimer); seenTimer = setTimeout(() => { if (view === "gallery") { seenTop = holdAt(); sharpSoon(); } }, 200);
}, { passive: true });
const rowsEye = new ResizeObserver(() => {
  const w = Math.floor($("#grid").getBoundingClientRect().width);
  if (w && w !== gal.width) { layoutRows(true); holdTo(seenTop); showTiles(true); sharpSoon(); }
  else showTiles();  // only higher
});
rowsEye.observe($("#grid")); rowsEye.observe($("#scroller"));

/* The stored previews are 420 px wide: too few for a big tile or a dense
   screen. Once the scrolling stops, such tiles on the screen get a sharper
   one, made from the file itself (/view): a few at a time, from the middle of
   the screen outwards; what is scrolled past is never asked for */
const sharp = { busy: 0, timer: 0 };
function sharpSoon() { clearTimeout(sharp.timer); sharp.timer = setTimeout(sharpen, 180); }
// which one the tile needs: 1, 2 (server.py, Views) or none
function sharpNeed(d, im) {
  const it = d.it, w = im.naturalWidth, h = im.naturalHeight;
  if (!it || !it.blob || d.dull || d.still || !im.complete || !w) return 0;
  if (it.w && it.h && it.w * it.h < w * h * 1.4) return 0;  // the file itself has no more
  const k = Math.max((d.w - EDGE) / w, (d.h - EDGE) / h) * devicePixelRatio;
  if (k < 1.35) return 0;
  const p = w * h * k * k < 600e3 ? 1 : 2;
  return p > (d.sharp || 0) ? p : 0;
}
function sharpen() {
  if (view !== "gallery" || sharp.busy >= 3) return;
  const top = -gridTop(), high = $("#scroller").clientHeight, want = [];
  for (const d of near.values()) {
    if (d.y + d.h < top - 200 || d.y > top + high + 200) continue;
    const im = d.querySelector("img"), p = im ? sharpNeed(d, im) : 0;
    if (p) want.push({ d, p, far: Math.abs(d.y + d.h / 2 - top - high / 2) });
  }
  want.sort((a, b) => a.far - b.far).slice(0, 3 - sharp.busy).forEach(({ d, p }) => sharpLoad(d, p));
}
async function sharpLoad(d, p) {
  const im = new Image(), was = d.sharp || 0;
  sharp.busy++; d.sharp = p; im.alt = ""; im.src = `/view/${d.it.blob}?p=${p}`;
  try {
    await im.decode();
    // the element itself takes the place: its address given to the old one
    // would be fetched again. Gone or played meanwhile: not now
    const old = d.isConnected && !d.still && d.querySelector("img");
    if (old) old.replaceWith(im); else d.sharp = was;
  } catch (e) { d.dull = true; }
  finally { sharp.busy--; sharpen(); }
}

/* ---------- a tile ---------- */
const filesOf = e => e.album || [e];
const longOf = it => it.kind === "gif" ? "GIF" : it.kind !== "video" ? "" : it.duration ? `▶ ${fmtLen(it.duration)}` : "▶ видео";
const allSel = e => filesOf(e).every(f => gal.sel.has(f.key));
// what the user wrote on a file: the note, its marks
const wordsOn = it => [it.note, ...(it.marks || []).map(m => ("t" in m ? clock(m.t) + " " : "") + m.text)].filter(Boolean).join("\n");
function tile(it) {
  const d = document.createElement("div"), files = filesOf(it), card = inNotes();
  d.className = "tile" + (allSel(it) ? " sel" : "");
  d.it = files[0]; d.want = it.thumb; d.dull = card || it.kind === "text";  // the previews are enough
  if (card) drawCard(d, it); else drawTile(d, it, files);
  showPic(d);
  d.onclick = ev => {
    if (backdrop.trying) { setBackdrop({ key: d.it.key }); return; }
    // Ctrl or Shift on a tile starts the selection right there
    if (!gal.selecting && (ev.shiftKey || ev.ctrlKey)) setSelecting(true);
    if (gal.selecting) { pickTile(it, d, ev.shiftKey); return; }
    openLb(gal.files.indexOf(files[0]), gal.files);
  };
  if (!card && (it.kind === "video" || it.kind === "gif")) hoverPlay(d, it);
  return d;
}
const picOf = it => it.thumb ? `<img alt="">` : `<div class="noimg">${it.kind === "image" ? svg(`<rect x="3.5" y="5" width="17" height="14" rx="2"/><circle cx="9" cy="10" r="1.6"/><path d="M4 17l5-4.5 4 3.5 3-2.5 4 3.5"/>`) : "▶"}</div>`;
function drawTile(d, it, files) {
  const n = files.length, sm = siteMeta(it.site), words = files.map(wordsOn).filter(Boolean).join("\n\n");
  // sorted by size: what the tile takes; a video: its length when known
  const badge = gal.sort === "size" ? esc(fmtBytes(files.reduce((s, f) => s + (f.size || 0), 0)))
    : longOf(it) || (n === 1 && it.count > 1 ? esc(`${it.num + 1 - sm.first_num}/${it.count}`) : "");
  const rec = it.kind === "text";  // a record of the user: its first lines on the tile
  const ends = (words ? `<span class="has-note" title="${esc(words.length > 300 ? words.slice(0, 300) + "…" : words)}" data-raw>${svg(NOTE)}</span>` : "")
    + (n > 1 ? `<span class="alb" title="Пост из ${n} файлов">⧉ ${n}</span>` : "");
  d.classList.toggle("album", n > 1);
  d.innerHTML = (rec ? `<div class="rec" data-raw></div>` : picOf(it))
    + `<span class="site ${it.site}" style="color:${sm.color}"${it.origin ? ` title="${esc(it.origin)}"` : ""}>${esc(sm.letter)}</span>`
    + (badge ? `<span class="badge">${badge}</span>` : "")
    + (files.some(f => f.fav) ? `<span class="fav">${svg(STAR, "star")}</span>` : "")
    + (rec ? "" : `<div class="author" data-raw>${esc(it.author_name || it.author)}</div>`)
    + (ends && `<div class="ends">${ends}</div>`);
  if (rec) d.firstElementChild.append(...recordHead(it));
}
/* «Заметки»: a file with what is written on it; a record by its first line and
   the rest of it */
function drawCard(d, it) {
  const rec = it.kind === "text", [name, text] = rec ? saidIn(it.text) : ["", wordsOn(it)], long = longOf(it);
  const day = dayLabel(it.noted || it.edited || it.added);
  d.classList.add("slip");
  d.innerHTML = (rec ? "" : `<span class="pic">${picOf(it)}${long ? `<i>${long}</i>` : ""}</span>`)
    + `<div class="words" data-raw>${name ? `<b>${esc(name)}</b>` : ""}<p>${esc(text.slice(0, 300))}</p>`
    + `<small>${rec ? t("Запись") : esc(it.author_name || it.author)} · ${low(t(day))}</small></div>`;
}
// a video tile plays, muted, while the mouse is on it (Settings → Вид); an
// imported .gif shows its animation instead of the still preview
function hoverPlay(d, it) {
  let timer = null;
  const stop = () => {
    clearTimeout(timer); timer = null;
    const v = d.querySelector("video.hov"); if (v) { v.pause(); v.removeAttribute("src"); v.load(); v.remove(); }
    if (d.still) { d.querySelector("img").src = d.still; d.still = null; }
  };
  d.addEventListener("mouseenter", () => {
    if (!settings || settings.hover_play === false || gal.selecting) return;
    timer = setTimeout(() => {
      if (!d.isConnected) return;  // scrolled far away meanwhile
      if (it.ext === "gif") {
        const im = d.querySelector("img"); if (im && im.src && !d.still) { d.still = im.src; im.src = `/blob/${it.blob}`; }
        return;
      }
      const v = document.createElement("video");
      v.className = "hov"; v.muted = true; v.loop = true; v.playsInline = true; v.autoplay = true;
      v.src = `/blob/${it.blob}`;
      d.insertBefore(v, d.querySelector(".site"));
    }, 350);  // a mouse passing over the grid doesn't start a dozen videos
  });
  d.addEventListener("mouseleave", stop);
}
// the tile entry (file or album) a file of gal.files belongs to
const entryOf = f => gal.items.find(e => e === f || (e.album && e.album.includes(f)));
function updTile(e) {
  const old = near.get(e);
  if (old) { near.delete(e); dropTile(old); showTiles(true); }
}

const dayOf = e => e.trashed || e.added;  // of a tile: in the trash, when it was deleted
