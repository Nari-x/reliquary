/* The gallery: what is asked for (filters, the search, the order) and how it
   comes. The tiles themselves are in tiles.js */

const gal = {
  // what is asked for (galleryQuery); with nothing narrowed down: WIDE
  coll: "all", site: "all", kind: "all", q: "", acc: "", period: "all", gone: "", run: null, author: null,
  sort: "liked", seed: 1, group: "1",
  // items: the tiles, a file or an album each; files: every file in order, for
  // the viewer. gen: whose answer is waited for, an older one is dropped
  items: [], files: [], total: 0, totalFiles: 0, done: false, loading: false, gen: 0, lengthsLeft: 0,
  // sig: what these are of (gallerySig); place: where the gallery was left;
  // before: the same and the filters, before the trash or «Повторы»; stale: once
  // the viewer closes the tiles are to be loaded anew, "top" or in "place"
  sig: "", place: null, before: null, stale: "",
  selecting: false, sel: new Set(), anchor: null,
  look: "squares", size: 180, width: 0,
  years: [], myTags: [],
};

/* ---------- loading ---------- */
function resetGallery() {
  // a page still on its way belongs to the old filters: dropped (loadMore)
  clearTimeout(lenTimer); gal.lengthsLeft = 0;
  gal.gen++; gal.loading = false; gal.sig = gallerySig(); gal.place = null;
  gal.items = []; gal.files = []; gal.total = 0; gal.totalFiles = 0; gal.anchor = null;
  gal.done = inDupes();  // these are no tiles
  $("#reshuffle").classList.toggle("hidden", gal.sort !== "random");
  clearTiles(); renderRunBanner(); renderAuthorBanner(); renderTrash(); renderChips();
  if (view === "gallery") $("#scroller").scrollTop = 0;  // the answer can be here before the page is drawn empty
  if (inDupes()) { drawDupes(); findDupes(); } else loadMore();
  saveView();
}
// something else is asked for: shown, from another tab too
function showGallery() { if (view === "gallery") resetGallery(); else openView("gallery"); }
// what the gallery shows, as the server is asked for it
function galleryQuery() {
  const p = new URLSearchParams({ coll: gal.coll, site: gal.site, kind: gal.kind });
  if (gal.run) p.set("run", gal.run.run);
  if (gal.author) p.set("author", `${gal.author.site}:${gal.author.id}`);
  if (gal.acc) p.set("account", gal.acc);
  if (gal.period !== "all") p.set("period", gal.period);
  if (gal.gone) p.set("gone", "1");
  return p;
}
// the same with the search and the order; part: how much of it
function itemsQuery(part) {
  const p = galleryQuery();
  for (const [k, v] of Object.entries({ q: gal.q, sort: gal.sort, group: gal.group, ...part })) p.set(k, v);
  if (gal.sort === "random") p.set("seed", gal.seed);
  return p;
}
async function loadMore() {
  if (gal.loading || gal.done) return;
  gal.loading = true;
  const gen = gal.gen;
  try {
    const p = itemsQuery({ offset: gal.items.length, limit: 500 });
    const data = await api("/api/items?" + p);
    if (gen !== gal.gen) return;  // the filters changed meanwhile
    if ("lengths_left" in data) { gal.lengthsLeft = data.lengths_left; if (data.lengths_left) watchLengths(p); }
    gal.total = data.total; gal.totalFiles = data.files;
    if (data.years) { gal.years = data.years; renderPeriod(); }
    if (data.my_tags) gal.myTags = data.my_tags;
    for (const e of data.items) {
      // day headings only make sense in "newest downloads first" order
      if (gal.sort === "liked" && !inNotes() && dayOf(e)) e.day = dayKey(dayOf(e));
      gal.items.push(e); gal.files.push(...filesOf(e));
    }
    if (gal.items.length >= data.total || !data.items.length) gal.done = true;
    layoutRows(); renderCount();
    const empty = $("#empty"), none = { trash: "Корзина пуста", notes: "Заметок пока нет" }[gal.coll];
    empty.classList.toggle("hidden", data.total > 0);
    empty.innerHTML = none && !narrowed() ? none : state && state.stats && state.stats.total ? "Ничего не найдено" : "Пока пусто. Добавь вход во вкладке <b>Аккаунты</b> и нажми <b>Скачать</b>.";
  } catch (e) {  // the next turn of the wheel tries again
    if (gen === gal.gen) { gal.loading = false; oops(e); }
    return;
  }
  gal.loading = false; showTiles(true);  // and more, if the end is still near
}

/* sorted by length while old videos' lengths are still being found (once,
   on the server): the count says how many are left, the order is put right
   when they are all known */
let lenTimer = 0;
function watchLengths(p) {
  clearTimeout(lenTimer);
  const gen = gal.gen;
  lenTimer = setTimeout(async () => {
    if (gen !== gal.gen || view !== "gallery") return;
    try {
      p.set("offset", 0); p.set("limit", 1);
      const left = (await api("/api/items?" + p)).lengths_left || 0;
      if (gen !== gal.gen) return;
      if (left) { gal.lengthsLeft = left; renderCount(); watchLengths(p); }
      else reloadInPlace();
    } catch (e) {}
  }, 2500);
}

/* the place in the gallery: what it shows (gallerySig), what the vault holds
   (dataSig) and the tiles on the screen, by key */
const gallerySig = () => JSON.stringify([gal.coll, gal.site, gal.kind, gal.q, gal.sort, gal.group, gal.run && gal.run.run,
  gal.author && [gal.author.site, gal.author.id], gal.acc, gal.period, gal.gone, gal.sort === "random" ? gal.seed : 0]);
const dataSig = () => JSON.stringify([state.stats.total, state.stats.size, state.stats.fav, state.stats.gone, state.trash.count,
  state.collections.map(c => [c.id, c.count])]);
function capturePlace() {
  const s = $("#scroller"), top = -gridTop(), seen = [];
  for (let r = firstRow(lay.rows, r => r.y + r.h > top); r < lay.rows.length && lay.rows[r].y < top + s.clientHeight; r++)
    for (let i = lay.rows[r].from; i < lay.rows[r].to; i++) seen.push({ key: gal.items[i].key, dy: lay.rows[r].y - top });
  return { top: s.scrollTop, seen, count: gal.items.length };
}
// the files changed (a download ended, something was deleted): loaded anew,
// and back to the same tiles, or to the top if that is where it was
async function reloadInPlace(p = capturePlace()) {
  if (inDupes()) return findDupes();
  resetGallery();
  if (p.top < 400) return;
  const gen = gal.gen;
  const find = () => {
    for (const { key, dy } of p.seen) {
      const i = gal.items.findIndex(e => filesOf(e).some(f => f.key === key));
      if (i >= 0) return [i, dy];
    }
    return null;
  };
  // found, and enough loaded below it to scroll that far
  const ready = () => { at = find(); const r = at && rowOf(at[0]); return r && lay.height - r.y + at[1] >= $("#scroller").clientHeight; };
  let at = null;
  while (gen === gal.gen && !ready() && !gal.done && gal.items.length < p.count + 600) {
    const had = gal.items.length;
    if (gal.loading) await sleep(20); else { await loadMore(); if (gal.items.length === had && !gal.loading) break; }
  }
  if (gen !== gal.gen || !at || view !== "gallery") return;
  $("#scroller").scrollTop += gridTop() + rowOf(at[0]).y - at[1];
  showTiles();
}

/* ---------- filters ---------- */
for (const [row, key] of [["#fKind", "kind"], ["#fSite", "site"], ["#fGone", "gone"]])
  onChoice(row, v => { gal[key] = v; chosen(row, v); resetGallery(); });
function setGroup(v) { gal.group = v; chosen("#fGroup", v); }
// remembered in the vault settings, so it stays after a restart
onChoice("#fGroup", v => { setGroup(v); resetGallery(); keep({ group_albums: v === "1" }).catch(() => {}); });

// gallery filter: sites that have files or accounts
function renderSiteFilter() {
  const have = new Set(Object.keys(state.stats.by).map(k => k.split(":")[0]));
  (settings.accounts || []).forEach(a => have.add(a.site));
  const list = state.sites.filter(s => have.has(s.id));
  const html = `<button data-v="all">Все</button>` + list.map(s => `<button data-v="${s.id}">${esc(s.title)}</button>`).join("");
  setHtml($("#fSite"), html); chosen("#fSite", gal.site);
}

/* a period of the posts' dates: the last week / month / year, or one year */
function renderPeriod() {
  const opts = [["all", "За всё время"], ["week", "За неделю"], ["month", "За месяц"], ["year", "За год"],
    ...gal.years.map(y => [String(y), String(y)])];
  if (gal.period !== "all" && !opts.some(o => o[0] === gal.period)) opts.push([gal.period, gal.period]);
  const html = opts.map(([v, l]) => `<option value="${esc(v)}">${esc(l)}</option>`).join("");
  const sel = $("#fPeriod");
  setHtml(sel, html);
  sel.value = gal.period;
  renderChips();
}
$("#fPeriod").onchange = () => { gal.period = $("#fPeriod").value; resetGallery(); };

/* what one login brought: shown when there is more than one account */
function renderAccFilter() {
  const accs = settings.accounts || [];
  const sel = $("#fAcc");
  sel.closest(".frow").classList.toggle("hidden", accs.length < 2);
  if (gal.acc && !accs.some(a => a.id === gal.acc)) gal.acc = "";
  const html = `<option value="">Все аккаунты</option>` + accs.map(a => `<option value="${esc(a.id)}">${esc(siteMeta(a.site).title)}: ${accName(a)}</option>`).join("");
  setHtml(sel, html);
  sel.value = gal.acc;
  renderChips();
}
$("#fAcc").onchange = () => { gal.acc = $("#fAcc").value; resetGallery(); };

// "random": one seed per shuffle, so the pages of one look don't repeat files
const newSeed = () => { gal.seed = 1 + Math.floor(Math.random() * 2e9); };
$("#sort").onchange = () => { gal.sort = $("#sort").value; if (gal.sort === "random") newSeed(); resetGallery(); };
$("#reshuffle").onclick = () => { newSeed(); resetGallery(); };

/* «Фильтры»: a panel under the toolbar. What is on in it is never hidden: a
   number on the button, and a chip for each beside the counter */
const FILTERS = {
  site: { off: "all", label: () => esc(t(siteMeta(gal.site).title)) },
  acc: { off: "", label: () => { const a = (settings.accounts || []).find(x => x.id === gal.acc); return a ? `${esc(siteMeta(a.site).title)}: <span data-raw>${accName(a)}</span>` : ""; } },
  period: { off: "all", label: () => { const o = $("#fPeriod").selectedOptions[0]; return esc(o ? o.textContent : gal.period); } },
  gone: { off: "", label: () => esc(t("Нет на сайте")) },
};
function filtPanel(open) {
  $("#filtPanel").classList.toggle("hidden", !open);
  $("#filtBtn").setAttribute("aria-expanded", open);
}
function renderChips() {
  // «Нет на сайте»: shown once a full pass has found such files
  $("#fGoneRow").classList.toggle("hidden", !gal.gone && !(state && state.stats && state.stats.gone));
  chosen("#fGone", gal.gone);
  const on = Object.keys(FILTERS).filter(k => gal[k] !== FILTERS[k].off);
  $("#filtNum").classList.toggle("hidden", !on.length);
  $("#filtNum").textContent = on.length;
  setHtml($("#filtChips"), on.map(k => `<button class="chip" data-f="${k}" title="Снять фильтр"><span>${FILTERS[k].label()}</span>${svg(`<use href="#icon-x"/>`)}</button>`).join("")
    + (on.length > 1 ? `<button class="reset" data-f="*">Сбросить</button>` : ""));
}
$("#filtChips").addEventListener("click", e => {
  const b = e.target.closest("[data-f]");
  if (!b) return;
  for (const k of b.dataset.f === "*" ? Object.keys(FILTERS) : [b.dataset.f]) gal[k] = FILTERS[k].off;
  renderSiteFilter(); renderAccFilter(); renderPeriod(); resetGallery();
});
$("#filtBtn").onclick = () => { renderChips(); filtPanel($("#filtPanel").classList.contains("hidden")); };
document.addEventListener("mousedown", e => {
  const path = e.composedPath();
  if (!path.includes($("#filtPanel")) && !path.includes($("#filtBtn"))) filtPanel(false);
});
addEventListener("keydown", e => {
  if (e.key !== "Escape" || document.activeElement.tagName === "OPTION" || $("#filtPanel").classList.contains("hidden") || !$("#lb").classList.contains("hidden")) return;
  e.preventDefault(); filtPanel(false); $("#filtBtn").focus();
});

/* ---------- the search ---------- */
let qTimer;
function searchNow() { clearTimeout(qTimer); if (gal.q !== $("#q").value) { gal.q = $("#q").value; resetGallery(); } }
// a click on a tag: «#blue_hair », the files with that very tag
const tagWord = tag => "#" + tag.replace(/^[#\s]+/, "").trim().replace(/\s+/g, "_") + " ";
function searchTag(tag) {
  const same = gal.q === tagWord(tag) && view === "gallery";
  clearTimeout(qTimer); $("#q").value = gal.q = tagWord(tag); closeLb();
  if (!same) showGallery();
}

/* what a word begun in the search may be: tags and authors of what is shown
   now, so whatever is picked is there. A tag goes into the search, an author
   becomes the filter that a click on the name sets. Arrows and Enter, or a click */
const sug = { list: [], on: -1, gen: 0, timer: 0, typed: "", rest: "" };
function hintsOff() { clearTimeout(sug.timer); sug.gen++; sug.list = []; drawHints(-1); }
async function askHints() {
  const f = $("#q"), at = f.selectionStart, typed = f.value.slice(0, at), rest = f.value.slice(at), gen = ++sug.gen;
  if (!/\S$/.test(typed) || /^\S/.test(rest)) return hintsOff();  // only at the end of a word
  try {
    const p = galleryQuery(); p.set("typed", typed); p.set("rest", rest);
    const found = (await api("/api/suggest?" + p)).hints;
    if (gen !== sug.gen || document.activeElement !== f) return;
    Object.assign(sug, { list: found, typed, rest }); drawHints(-1);
  } catch (e) {}  // the search itself goes on
}
// where the last n words of a text begin
function wordsFrom(text, n) {
  let at = text.length;
  for (; n > 0; n--) { at = text.slice(0, at).trimEnd().length; while (at && /\S/.test(text[at - 1])) at--; }
  return at;
}
// a name with what was typed standing out in it
function lit(name, piece) {
  const plain = s => s.toLowerCase().replace(/[_\s]+/g, " "), i = plain(name).indexOf(piece = plain(piece).replace(/^[#@]/, ""));
  return i < 0 || !piece || plain(name).length !== name.length ? esc(name)
    : `${esc(name.slice(0, i))}<b>${esc(name.slice(i, i + piece.length))}</b>${esc(name.slice(i + piece.length))}`;
}
function drawHints(on) {
  const box = $("#qSug"), f = $("#q"), shown = sug.list.length > 0;
  sug.on = on;
  box.innerHTML = sug.list.map((h, i) => {
    const piece = sug.typed.slice(wordsFrom(sug.typed, h.words)), name = h.tag || h.name || h.author;
    return `<div id="qs${i}" role="option" data-i="${i}" aria-selected="${i === on}"${i === on ? ' class="on"' : ""}>`
      + (h.author ? siteIcon(siteMeta(h.site)) : `<i class="sicon plain tag" aria-hidden="true">#</i>`)
      + `<span data-raw>${lit(name, piece)}${h.author && h.author !== name ? ` <i>@${lit(h.author, piece)}</i>` : ""}</span>`
      + `<small>${h.n.toLocaleString(LOC())}</small></div>`;
  }).join("");
  box.classList.toggle("hidden", !shown);
  f.setAttribute("aria-expanded", shown);
  if (on < 0) f.removeAttribute("aria-activedescendant"); else f.setAttribute("aria-activedescendant", "qs" + on);
}
function pickHint(h) {
  const f = $("#q"), before = sug.typed.slice(0, wordsFrom(sug.typed, h.words)) + (h.author ? "" : tagWord(h.tag));
  f.value = before + sug.rest.trimStart(); f.setSelectionRange(before.length, before.length);
  hintsOff(); clearTimeout(qTimer);
  if (h.author) gal.author = { site: h.site, id: h.author, name: h.name || h.author };
  gal.q = f.value; resetGallery();
}
$("#q").addEventListener("input", () => {
  clearTimeout(qTimer); qTimer = setTimeout(searchNow, 250);
  clearTimeout(sug.timer); sug.timer = setTimeout(askHints, 80);
  if (sug.on >= 0) drawHints(-1);
});
$("#q").addEventListener("blur", hintsOff);
$("#q").addEventListener("keydown", e => {
  const n = sug.list.length, step = { ArrowDown: 1, ArrowUp: -1 }[e.key];
  if (e.isComposing || e.ctrlKey || e.altKey || e.metaKey) return;
  if (step && n) { e.preventDefault(); drawHints((sug.on + 1 + step + n + 1) % (n + 1) - 1); }  // and out of the list again
  else if (e.key === "ArrowDown") askHints();
  else if (e.key === "Enter") { if (sug.on >= 0) pickHint(sug.list[sug.on]); else { hintsOff(); searchNow(); } }
  else if (e.key === "Escape" && n) { e.preventDefault(); e.stopPropagation(); hintsOff(); }
});
$("#qSug").addEventListener("mousedown", e => {
  e.preventDefault();  // the search keeps the focus
  const row = e.target.closest("[data-i]");
  if (row && !e.button) pickHint(sug.list[+row.dataset.i]);
});

/* ---------- one author, one run ---------- */
// a click on the name in the viewer
function showAuthor(it) {
  if (aside()) chooseColl(backTo());
  gal.author = { site: it.site, id: it.author, name: it.author_name || it.author };
  closeLb(); showGallery();
}
function renderAuthorBanner() {
  const a = gal.author;
  $("#authorBanner").classList.toggle("hidden", !a);
  if (!a) return;
  $("#authorName").textContent = a.name;
  // the nick is the author's own text (data-raw); the site's name is ours
  $("#authorInfo").textContent = (a.site === "local" ? "" : "@" + a.id + " · ") + t(siteMeta(a.site).title);
  // «Следить за автором»: our sites whose authors can be downloaded whole
  const sm = siteMeta(a.site), known = (settings.authors || []).some(x => x.site === a.site && x.id.toLowerCase() === String(a.id).toLowerCase());
  $("#authorFollow").classList.toggle("hidden", !sm.author || sm.local || known || !a.id);
}
$("#authorFollow").onclick = async () => {
  const a = gal.author;
  if (a && await authorsCall({ action: "follow", site: a.site, id: a.id })) { toast("Добавлен в «Авторы целиком» (вкладка «Скачать»)"); renderAuthorBanner(); }
};
$("#authorClear").onclick = () => { gal.author = null; resetGallery(); };

function showRun(r) {
  if (aside()) chooseColl(backTo());
  gal.run = r; $("#q").value = gal.q = "";
  showGallery();
}
function renderRunBanner() {
  const r = gal.run;
  $("#runBanner").classList.toggle("hidden", !r);
  if (!r) return;
  const ts = r.started || r.finished;
  $("#runWhen").textContent = ts ? `${dayLabel(ts)}, ${hhmm(ts)}` : `№${r.run}`;
  $("#runInfo").textContent = Object.keys(r.sources || {}).join(", ");
}
$("#runClear").onclick = () => { gal.run = null; resetGallery(); };
$("#runBack").onclick = () => { gal.run = null; openView("history"); };
