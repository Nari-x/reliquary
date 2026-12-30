/* «Повторы», a place in the gallery's column: copies of one picture, the extra
   ones marked already, and pictures that are only alike, where the user says
   which one stays. The app finds them (dupes.py), the page asks by itself */

/* groups: {items: the files, the best one first; sure: they are copies; stays:
   the key of the one that stays, the others go ("": nothing goes); card};
   kept: how many groups were left as they are; held, tried: what the vault
   held when it was found out, or was to be (heldSig) */
const noDupes = () => ({ groups: [], kept: 0, held: "", tried: "", busy: false, timer: 0 });
let dup = noDupes();
const inDupes = () => gal.coll === "dupes";
const heldSig = () => `${state.stats.total} ${state.stats.size}`;
const extraOf = g => g.stays ? g.items.filter(i => i.key !== g.stays) : [];
const extras = () => dup.groups.flatMap(extraOf);

async function findDupes() {
  const mine = dup, held = heldSig(), id = items => items.map(i => i.key).join();
  if (mine.busy) return;
  mine.busy = true; mine.tried = held;
  try {
    const r = await api("/api/dupes"), was = new Map(mine.groups.map(g => [id(g.items), g]));
    // a group that was there already stays as the user has left it
    const group = sure => items => Object.assign(was.get(id(items)) || { stays: sure ? items[0].key : "" }, { items, sure });
    Object.assign(mine, { groups: [...r.same.map(group(true)), ...r.like.map(group(false))], kept: r.kept, held });
  } catch (e) { if (inDupes()) oops(e); }
  mine.busy = false;
  if (mine === dup) drawDupes();  // not locked meanwhile
}
// a few seconds after the vault was opened, and after each download
function dupesSoon() {
  if (dup.timer || [dup.held, dup.tried].includes(heldSig()) || state.sync.running) return;
  dup.timer = setTimeout(() => { dup.timer = 0; findDupes(); }, 4000);
}
function wipeDupes() { clearTimeout(dup.timer); dup = noDupes(); closeCmp(); $("#dupList").innerHTML = ""; }

/* ---------- the cards ---------- */
function drawDupes() {
  countDupes();
  for (const id of ["#dupTop", "#dupHint"]) $(id).classList.toggle("hidden", !dup.groups.length);
  $("#dupNone").classList.toggle("hidden", dup.groups.length > 0);
  $("#dupNone").textContent = dup.held ? "Повторов нет. Новые появятся здесь сами после скачивания" : "Ищу повторы…";
  $("#dupKept").classList.toggle("hidden", !dup.kept);
  $("#dupKept span").textContent = `Оставлено как есть: ${dup.kept}`;
  const cards = dup.groups.map(dupCard), there = $$("#dupList .dp");
  if (cards.length === there.length && cards.every((c, i) => c === there[i])) return;  // nothing new: a double click may be under way
  $("#dupList").replaceChildren(...[true, false].filter(sure => dup.groups.some(g => g.sure === sure)).map(sure => {
    const part = document.createElement("section"), grid = document.createElement("div");
    part.innerHTML = `<div class="dp-hdr"><b>${sure ? "Одинаковые" : "Похожие"}</b><span>${sure ? "лучшая останется, лишние уже отмечены" : "нажми на ту, что останется"}</span></div>`;
    grid.className = "dp-grid"; grid.append(...cards.filter(c => c.g.sure === sure)); part.append(grid);
    return part;
  }));
}
function countDupes() {
  renderColls();  // the number in the column
  const n = extras().length;
  $("#dupCount").textContent = n ? `Лишних копий: ${n}` : "Лишних копий нет";
  $("#dupRoom").textContent = n ? `освободится ${fmtBytes(extras().reduce((sum, i) => sum + (i.size || 0), 0))}` : "";
  $("#dupDrop").disabled = !n;  // there all the same: the cards don't move when the first one is marked
}
function dupCard(g) {
  const n = g.items.length, card = document.createElement("div");
  const html = `<div class="dp-row">${g.items.map(dupCell).join("")}</div><div class="dp-do">
    <button data-do="look">${g.items.every(isPic) ? "Сравнить" : "Посмотреть"}</button>
    <button data-do="keep">${n > 2 ? "Оставить все" : g.items[0].kind === "video" ? "Оставить оба" : "Оставить обе"}</button></div>`;
  if (g.html === html) return g.card;  // one that is there already is only moved: its pictures aren't read again
  card.className = n > 3 ? "dp wide many" : n > 2 ? "dp wide" : "dp"; card.innerHTML = html;
  Object.assign(g, { card, html }); card.g = g;
  markCard(g);
  return card;
}
function dupCell(it) {
  const sm = siteMeta(it.site), long = longOf(it);
  return `<button class="dc"><span class="im"><img src="/thumb/${it.thumb}" alt="" loading="lazy">
    <span class="site ${it.site}" style="color:${sm.color}">${esc(sm.letter)}</span>${long ? `<span class="badge">${long}</span>` : ""}
    ${it.fav ? `<span class="fav">${svg(STAR, "star")}</span>` : ""}${svg(SHELF_ICON.trash, "bin")}</span>
    <b>${dims(it) || fmtBytes(it.size)}</b><small>${dims(it) && fmtBytes(it.size) + " · "}<span data-raw>${esc(it.author_name || it.author)}</span></small></button>`;
}
function markCard(g) {
  g.card.querySelectorAll(".dc").forEach((cell, i) => {
    const on = g.items[i].key === g.stays;
    cell.classList.toggle("stays", on); cell.classList.toggle("gone", !on && !!g.stays);
    cell.setAttribute("aria-pressed", on);
    setTitle(cell, on ? "Этот файл останется. Двойной клик откроет его" : "Оставить этот файл. Двойной клик откроет его");
  });
}
// key: of the one that stays; the same one again: nothing goes
function choose(g, key) { g.stays = g.stays === key ? "" : key; markCard(g); countDupes(); }
function leaveOut(groups) { dup.groups = dup.groups.filter(g => !groups.includes(g)); drawDupes(); }
$("#dupList").addEventListener("click", e => {
  const card = e.target.closest(".dp"), b = e.target.closest("button"), cell = b && b.closest(".dc");
  if (!b || e.detail > 1) return;
  const { g } = card, i = cell ? [...card.querySelectorAll(".dc")].indexOf(cell) : -1;
  g.was = g.stays;
  if (cell) choose(g, g.items[i].key);
  else if (b.dataset.do === "keep") keepAll(g);
  else if (g.items.every(isPic)) openCmp(g);
  else openLb(0, g.items);
});
$("#dupList").addEventListener("dblclick", e => {
  const cell = e.target.closest(".dc");
  if (!cell) return;
  const { g } = cell.closest(".dp");
  g.stays = g.was; markCard(g); countDupes();  // the first of the two clicks chose something
  openLb([...g.card.querySelectorAll(".dc")].indexOf(cell), g.items);
});
async function keepAll(g) {
  try { await api("/api/dupes/keep", { keys: g.items.map(i => i.key) }); dup.kept++; leaveOut([g]); }
  catch (e) { oops(e); }
}
$("#dupAgain").onclick = async () => {
  try { await api("/api/dupes/keep", { again: true }); findDupes(); }
  catch (e) { oops(e); }
};
$("#dupDrop").onclick = async () => {
  const groups = dup.groups.filter(g => g.stays);
  if (!await askTrash(extras().length)) return;
  try {
    const r = await api("/api/dupes/drop", { groups: groups.map(g => [g.stays, ...extraOf(g).map(i => i.key)]) });
    toast(`В корзине: ${nFiles(r.done)}`);
    leaveOut(groups); await refresh(); findDupes();
  } catch (e) { oops(e); }
};
// deleted in the viewer
function goneFromDupes(gone) {
  leaveOut(dup.groups.filter(g => g.items.some(i => gone.has(i.key))));
}

/* ---------- two pictures, one over the other ----------
   Left of the line is the best one, right of it another one of its group. The
   wheel brings both nearer: then they go along with the mouse */
const cmp = { g: null, right: null, at: 50, zoom: 1 };
function openCmp(g) {
  cmp.g = g; cmp.zoom = 1;
  $("#cmpMore").innerHTML = g.items.length < 3 ? "" : g.items.slice(1).map(it => `<button data-key="${esc(it.key)}"><img src="/thumb/${it.thumb}" alt=""></button>`).join("");
  $("#cmpBoth").textContent = g.items.length > 2 ? "Оставить все" : "Оставить обе";
  $("#cmp").classList.remove("hidden");
  cmpWith(g.items[1]); cmpLine(50); $("#cmpPic").focus({ preventScroll: true });
}
function closeCmp() {
  if (!cmp.g) return;
  $("#cmp").classList.add("hidden");
  cmp.g.card.querySelector("[data-do]").focus({ preventScroll: true });
  for (const id of ["#cmpA", "#cmpB"]) { $(id).removeAttribute("src"); $(id).style.backgroundImage = ""; }
  for (const id of ["#cmpWhoA", "#cmpWhoB", "#cmpMore"]) $(id).innerHTML = "";
  cmp.g = cmp.right = null;
}
function cmpWith(right) {
  const left = cmp.g.items[0], who = it => `<b>${dims(it) || fmtBytes(it.size)}</b>${dims(it) && " · " + fmtBytes(it.size)}<small>${esc(it.origin || siteMeta(it.site).title)} · <span data-raw>${esc(it.author_name || it.author)}</span></small>`;
  cmp.right = right;
  // a very long one: there is room beside it, for looking at it closer
  $("#cmpPic").style.setProperty("--r", Math.max(.6, Math.min(2.5, left.w / left.h || 1)));
  for (const [im, box, it] of [["#cmpA", "#cmpWhoA", left], ["#cmpB", "#cmpWhoB", right]]) {
    $(im).style.backgroundImage = `url(/thumb/${it.thumb})`;  // until the file itself is there
    $(im).src = `/blob/${it.blob}`; $(box).innerHTML = who(it);
  }
  $$("#cmpMore button").forEach(b => b.classList.toggle("on", b.dataset.key === right.key));
  cmpZoom(cmp.zoom);
}
function cmpLine(at) {
  cmp.at = Math.max(0, Math.min(100, at));
  $("#cmpPic").style.setProperty("--at", cmp.at + "%"); $("#cmpPic").setAttribute("aria-valuenow", Math.round(cmp.at));
}
function cmpZoom(zoom, e) {
  const box = $("#cmpPic"), r = box.getBoundingClientRect();
  cmp.zoom = zoom < 1.05 ? 1 : Math.min(zoom, 12);
  box.style.setProperty("--zoom", cmp.zoom);
  if (e) box.style.setProperty("--spot", `${(e.clientX - r.left) / r.width * 100}% ${(e.clientY - r.top) / r.height * 100}%`);
}
$("#cmpPic").addEventListener("pointerdown", e => {
  if (e.button) return;
  $("#cmpPic").setPointerCapture(e.pointerId); cmpDrag(e);
});
$("#cmpPic").addEventListener("pointermove", e => { if (e.buttons & 1) cmpDrag(e); else if (cmp.zoom > 1) cmpZoom(cmp.zoom, e); });
function cmpDrag(e) { const r = $("#cmpPic").getBoundingClientRect(); cmpLine((e.clientX - r.left) / r.width * 100); }
$("#cmp").addEventListener("wheel", e => { e.preventDefault(); cmpZoom(cmp.zoom * (e.deltaY < 0 ? 1.25 : .8), e); }, { passive: false });
$("#cmp").addEventListener("click", e => {
  const { g, right } = cmp, b = e.target.closest("button");
  if (e.target.id === "cmp" || e.target.closest("#cmpClose")) return closeCmp();
  if (!b) return;
  if (b.dataset.key) return cmpWith(g.items.find(i => i.key === b.dataset.key));
  closeCmp();
  if (b.id === "cmpBoth") return keepAll(g);
  g.stays = ""; choose(g, (b.id === "cmpLeft" ? g.items[0] : right).key);
});
addEventListener("keydown", e => {
  if (!cmp.g || asking() || $("#keys:not(.hidden)")) return;
  const step = { ArrowLeft: -4, ArrowRight: 4 }[e.key];
  if (e.key === "Escape") closeCmp(); else if (step) cmpLine(cmp.at + step); else return;
  e.preventDefault();
});
