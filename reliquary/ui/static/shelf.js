/* The collections: the column on the left of the gallery (a list when it is
   hidden) and what can be done with one */

function collOptions(first) {
  return first + state.collections.map(c => `<option value="${c.id}" data-raw>${esc(c.name)} (${c.count})</option>`).join("")
    + `<option value="__new">+ Новая подборка…</option>`;
}
/* The column on the left of the gallery: what there is to show. The places that
   are always there, the collections as a tree, «Повторы», the trash. Three dots: what can
   be done with a collection, as branches under it. The tab of the open gallery
   hides the column and brings it back; without it the same places are a list
   over the tiles. What is shown is gal.coll, both only draw it */
const PLACES = new Map([["all", "Все файлы"], ["fav", "Избранное"], ["notes", "Заметки"], ["likes", "Лайки и закладки"], ["authors", "Авторы целиком"]]);
// «Заметки» stand there once there is one. The last two only where they part the
// files: with likes alone the first of them is «Все файлы» once more, the second
// one is empty
const places = () => [...PLACES].filter(([id]) => {
  const n = state.stats[id];
  return /^(all|fav)$/.test(id) || id === gal.coll || n > 0 && (id === "notes" || n < state.stats.total);
});
const SHELF_ICON = {
  all: `<rect x="4" y="4" width="6.8" height="6.8" rx="1.7"/><rect x="13.2" y="4" width="6.8" height="6.8" rx="1.7"/><rect x="4" y="13.2" width="6.8" height="6.8" rx="1.7"/><rect x="13.2" y="13.2" width="6.8" height="6.8" rx="1.7"/>`,
  fav: STAR, notes: NOTE,
  likes: `<path d="M12 19.6S4.4 15.3 4.4 9.8A4.1 4.1 0 0 1 12 7.6a4.1 4.1 0 0 1 7.6 2.2c0 5.5-7.6 9.8-7.6 9.8z"/>`,
  authors: `<circle cx="12" cy="8.2" r="3.9"/><path d="M4.6 20c.7-4 3.7-6 7.4-6s6.7 2 7.4 6"/>`,
  coll: `<use href="#icon-folder"/>`,
  dupes: `<rect x="4" y="4" width="11.5" height="11.5" rx="2.4"/><path d="M19.8 9.2v8.2a2.4 2.4 0 0 1-2.4 2.4H9.2"/>`,
  trash: `<use href="#icon-trash"/>`,
  more: `<path d="M5.5 12h.01M12 12h.01M18.5 12h.01"/>`,
  plus: `<path d="M12 5.5v13M5.5 12h13"/>`,
};
// more: whose actions are open; merge: the choice of another one, too; held:
// see showShelf()
const shelf = { on: true, more: "", merge: false, held: null };
function shelfFold() { shelf.more = ""; shelf.merge = false; }
const collOf = id => ((state && state.collections) || []).find(c => c.id === id);
/* «Арт / Кошки», the import's name for a folder inside a folder, hangs on
   «Арт» if there is such a collection -> [{c, name, kids}]. A new name of
   «Арт» takes them along: Vault.edit_collection, by the same rule */
function collTree(list) {
  const nodes = list.map(c => ({ c, name: c.name, kids: [] })), top = [];
  const named = new Map([...nodes].reverse().map(n => [n.name, n]));
  for (const n of nodes) {
    const whole = n.name;
    let up = null;
    for (let at = whole.lastIndexOf("/"); at > 0 && !up; at = whole.lastIndexOf("/", at - 1)) {
      const inner = whole.slice(at + 1).trim();
      if (inner && (up = named.get(whole.slice(0, at).trim()))) n.name = inner;
    }
    (up ? up.kids : top).push(n);
  }
  return top;
}
/* rows of a tree: nodes are {row(lines) -> html, kids}. lines: for every level
   above whether its line goes on further down, then the row's own turn */
function hang(nodes, up) {
  return nodes.map((n, i) => {
    const last = i === nodes.length - 1;
    const lines = up ? up.map(on => `<i${on ? ' class="v"' : ""}></i>`).join("") + `<i class="${last ? "e" : "t"}"></i>` : "";
    return n.row(lines) + hang(n.kids, up ? [...up, !last] : []);
  }).join("");
}
function shelfPlace(id, icon, name, n, lines = "", tail = "", raw = "") {
  // Tab stops at the open one, the arrows go on from there
  const on = id === gal.coll;
  return `<div class="sr${on ? " on" : ""}${on || id === shelf.more ? " own" : ""}">${lines}<button class="go"${raw} data-go="${esc(id)}" ${on ? 'aria-current="true"' : 'tabindex="-1"'}>${svg(SHELF_ICON[icon])}<span>${name}</span><b>${n}</b></button>${tail}</div>`;
}
// what can be done with a collection; the last word: which other one it goes into
function shelfAct(act, id, name, title, kids = [], more = "") {
  return { kids, row: lines => `<div class="sr act">${lines}<button class="go" tabindex="-1" data-act="${act}" data-id="${esc(id)}"${more}${title ? ` title="${title}"` : ""}><span>${name}</span></button></div>` };
}
function shelfColl(n) {
  const { id, count } = n.c, open = shelf.more === id, others = state.collections.filter(c => c.id !== id);
  const acts = !open ? [] : [
    shelfAct("rename", id, "Переименовать"),
    shelfAct("zip", id, "Сохранить архивом", "Вся подборка одним архивом .zip в папку экспорта — с файлом описаний (автор, ссылка, теги, заметки)"),
    ...(others.length ? [shelfAct("merge", id, "Объединить с другой", "Перенести все файлы этой подборки в другую и удалить эту",
      shelf.merge ? others.map(c => shelfAct("into", id, esc(c.name), "", [], ` data-raw data-into="${esc(c.id)}"`)) : [], ` aria-expanded="${shelf.merge}"`)] : []),
    shelfAct("drop", id, "Удалить подборку", "Сами файлы останутся"),
  ];
  const dots = `<button class="dots" tabindex="-1" data-more="${esc(id)}" aria-expanded="${open}" aria-label="Что сделать с подборкой" title="Что сделать с подборкой">${svg(SHELF_ICON.more)}</button>`;
  return { kids: [...acts, ...n.kids.map(shelfColl)], row: lines => shelfPlace(id, "coll", esc(n.name), count.toLocaleString(LOC()), lines, dots, " data-raw") };
}
// what has just been opened is brought into view, its collection first of all
function shelfSee() {
  const acts = $$("#shelf .act"), dots = $("#shelf .dots[aria-expanded=true]");
  if (acts.length) acts[acts.length - 1].scrollIntoView({ block: "nearest" });
  if (dots) dots.scrollIntoView({ block: "nearest" });
}
// drawn anew the focus stays on the row where it was
function fillShelf(box, html) {
  const a = document.activeElement, was = box.contains(a) ? JSON.stringify(a.dataset) : "";
  if (box.dataset.html === html) return;
  setHtml(box, html);
  const same = was && [...box.querySelectorAll("button")].find(b => JSON.stringify(b.dataset) === was);
  if (same) same.focus({ preventScroll: true });
}
function renderColls() {
  if (!aside() && !PLACES.has(gal.coll) && !collOf(gal.coll)) gal.coll = "all";  // deleted, or gone into another one
  if (!collOf(shelf.more)) shelfFold();
  const num = n => n ? n.toLocaleString(LOC()) : "", counts = { ...state.stats, all: state.stats.total };
  const end = [["dupes", "Повторы", extras().length], ["trash", "Корзина", state.trash.count]];
  fillShelf($("#shelfList"), places().map(([id, name]) => shelfPlace(id, id, name, num(counts[id]))).join("")
    + `<div class="sh"><span>Подборки</span><button data-new title="Новая подборка" aria-label="Новая подборка">${svg(SHELF_ICON.plus)}</button></div>`
    + hang(collTree(state.collections).map(shelfColl)));
  fillShelf($("#shelfEnd"), end.map(([id, name, n]) => shelfPlace(id, id, name, num(n))).join(""));
  const option = (id, name, n, raw = "") => `<option value="${esc(id)}"${raw}>${name}${n ? ` (${n})` : ""}</option>`;
  setHtml($("#coll"), places().map(([id, name]) => option(id, name, id !== "all" && counts[id])).join("")
    + (state.collections.length ? `<optgroup label="Подборки">${state.collections.map(c => option(c.id, esc(c.name), String(c.count), " data-raw")).join("")}</optgroup>` : "")
    + `<option value="__new">+ Новая подборка…</option>` + end.map(e => option(...e)).join(""));
  $("#coll").value = gal.coll;
  $("#v-gallery").classList.toggle("dupes", inDupes()); $("#v-gallery").classList.toggle("notes", inNotes());
  setHtml($("#sort option"), inNotes() || inTrash() ? "Недавние" : "Новые лайки");  // what came there last
  $("#shelf").classList.toggle("hidden", !shelf.on);
  for (const id of ["#coll", "#trashBtn"]) $(id).classList.toggle("hidden", shelf.on);
  $("#collClear").classList.toggle("hidden", shelf.on || gal.coll === "all");
  shelfTab();
  $("#selUncoll").classList.toggle("hidden", !collOf(gal.coll));
  for (const id of ["#selColl", "#lbColl"]) {
    setHtml($(id), collOptions(`<option value="">В подборку…</option>`));
    $(id).value = "";
  }
}
// the tab of the open gallery says what one more click on it does
function shelfTab() {
  const tab = $("nav button[data-view=gallery]"), here = view === "gallery";
  if (here) tab.setAttribute("aria-expanded", shelf.on); else tab.removeAttribute("aria-expanded");
  setTitle(tab, here ? shelf.on ? "Скрыть колонку" : "Показать колонку" : "");
}
// the column stands beside the tiles: they get another width, and what is on
// the screen stays there. Hidden and shown again without scrolling: the very
// same place, not the row the tile has moved to
function showShelf(on) {
  const s = $("#scroller"), hold = shelf.held && shelf.held.top === s.scrollTop ? shelf.held.hold : holdAt();
  shelf.on = on; renderColls();
  layoutRows(true); holdTo(hold); showTiles(true); sharpSoon(); saveLook();
  shelf.held = { hold, top: s.scrollTop };
}
$("#shelf").addEventListener("click", async e => {
  const b = e.target.closest("button");
  if (!b) return;
  const { go, more, act, id, into } = b.dataset;
  if (go) showColl(go);
  else if (more) { const open = shelf.more !== more; shelfFold(); if (open) shelf.more = more; renderColls(); shelfSee(); }
  else if (act === "merge") { shelf.merge = !shelf.merge; renderColls(); shelfSee(); }
  else if (act) { const c = collOf(id), to = collOf(into); shelfFold(); renderColls(); if (c) COLL_ACT[act](c, to); }
  else if ("new" in b.dataset) { const made = await newCollection(); if (made) showColl(made); }
});
const dotsOf = row => row && row.querySelector(".dots");
$("#shelf").addEventListener("contextmenu", e => {
  const dots = dotsOf(e.target.closest(".sr"));
  if (dots) { e.preventDefault(); dots.click(); }
});
// up and down from row to row; right and left: into what can be done and back
$("#shelf").addEventListener("keydown", e => {
  const at = e.target.closest(".sr"), rows = [...$$("#shelf .sr")], i = rows.indexOf(at);
  if (!at || e.ctrlKey || e.altKey || e.metaKey) return;
  const to = { ArrowDown: rows[i + 1], ArrowUp: rows[i - 1], Home: rows[0], End: rows[rows.length - 1] }[e.key];
  const owner = rows.find(r => dotsOf(r) && dotsOf(r).dataset.more === shelf.more);
  if (to) to.querySelector(".go").focus();
  else if (e.key === "ArrowRight" && dotsOf(at) && at !== owner) { dotsOf(at).click(); $("#shelf .act .go").focus(); }
  else if (/^(ArrowLeft|Escape)$/.test(e.key) && owner) {
    owner.querySelector(".go").focus(); shelfFold(); renderColls();
  } else return;
  e.preventDefault(); e.stopPropagation();
});
// a name that doesn't fit is told in full
$("#shelf").addEventListener("pointerover", e => {
  const go = e.target.closest(".go[data-raw]"), name = go && go.querySelector("span");
  if (name && tip.el !== go) go.title = name.scrollWidth > name.clientWidth ? name.textContent : "";
});
const COLL_INSIDE = "Можно положить её внутрь другой: «Арт / Кошки».";
async function newCollection() {
  const name = await ask(t("Название подборки"), { ok: "Создать", input: "", hint: t(COLL_INSIDE) });
  if (!name) return null;
  try { const r = await api("/api/collections", { action: "create", name }); await refresh(); return r.id; }
  catch (e) { oops(e); return null; }
}
async function addToColl(sel, keys) {
  let id = sel.value; sel.value = "";
  if (!id || !keys.length) return;
  if (id === "__new") { id = await newCollection(); if (!id) return; }
  try {
    await api("/api/collections", { action: "add", id, keys });
    const c = collOf(id);
    toast(`Добавлено в «${c ? c.name : "подборку"}»: ${keys.length}`);
    const chosen = new Set(keys);
    gal.files.forEach(it => { if (chosen.has(it.key) && !it.colls.includes(id)) it.colls.push(id); });
    await refresh(); if (!$("#lb").classList.contains("hidden")) renderLb();
  } catch (e) { oops(e); }
}
$("#coll").onchange = async () => {
  const id = $("#coll").value;
  $("#coll").value = gal.coll;  // «Новая…» is no collection
  const to = id === "__new" ? await newCollection() : id;
  if (to) showColl(to);
};
const COLL_ACT = {
  async rename(c) {
    const name = await ask(t("Новое название"), { ok: "Сохранить", input: c.name, hint: t(COLL_INSIDE) }); if (!name) return;
    try { await api("/api/collections", { action: "rename", id: c.id, name }); refresh(); } catch (e) { oops(e); }
  },
  zip(c) { doZip({ coll: c.id }, c.count); },
  async into(from, to) {
    if (!to || !await ask(t(`Перенести все файлы из «${from.name}» в «${to.name}» и удалить «${from.name}»? Сами файлы останутся.`), { ok: "Перенести" })) return;
    try {
      await api("/api/collections", { action: "merge", id: to.id, from: from.id });
      const seen = [from.id, to.id].includes(gal.coll);
      if (seen) gal.coll = to.id;  // before refresh(): the one merged away is gone there
      if (gal.before && gal.before.coll === from.id) gal.before.coll = to.id;
      await refresh(); if (seen) resetGallery();
      toast(t(`Подборки объединены в «${to.name}»`));
    } catch (e) { oops(e); }
  },
  async drop(c) {
    if (!await ask(t(`Удалить подборку «${c.name}»? Сами файлы останутся в хранилище.`), { ok: "Удалить", kill: true })) return;
    try {
      await api("/api/collections", { action: "delete", id: c.id });
      const seen = gal.coll === c.id;
      await refresh(); if (seen) resetGallery();
    } catch (e) { oops(e); }
  },
};
// ✕ only clears the choice (back to all files)
$("#collClear").onclick = () => showColl("all");
