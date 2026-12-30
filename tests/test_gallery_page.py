"""The gallery on the page: its rows and tiles, the column, the search, the
chosen files; pieces of its scripts at work in Node."""
import os
import re

from common import PW, ROOT, in_node, new_app, raises, test
from reliquary.server import ApiError


ROWS_JS = r"""
const [GAP, EDGE, SIZE, shapeOf, rowsOf] = new Function(
  cut("const GAP = ", "function layoutRows(") + "; return [GAP, EDGE, SIZE, shapeOf, rowsOf];")();
let seed = 7; const rnd = () => (seed = seed * 16807 % 2147483647) / 2147483647;
const far = [];
const shapes = n => Array.from({ length: n }, () => rnd() < .06 ? null
  : shapeOf([{ w: 1920, h: 1080 }, { w: 1080, h: 1920 }, { w: 3, h: 4 }, { w: 4, h: 3 }, { w: 1, h: 1 },
             { w: 4000, h: 900 }, { w: 500, h: 4000 }, { w: 0, h: 0, r: 1.5 }, {}][Math.floor(rnd() * 9)]));
for (const width of [500, 771, 1271, 2500]) for (let size = SIZE.min; size <= SIZE.max; size += SIZE.step) {
  const list = shapes(400), out = rowsOf(list, width, size);
  ok("length", out.length === list.length, width, size);
  list.forEach((r, i) => {
    ok("heading", (r === null) === (out[i] === null), width, size, i);
    if (r !== null) {
      const [w, h] = out[i];
      ok("shape", w > EDGE && h > EDGE && Math.abs((w - EDGE) - r * (h - EDGE)) <= 1 + r, width, size, r, w, h);
    }
  });
  // walk like the browser does: what fits goes on, else a new row begins
  let x = 0, high = 0, ends = [];
  const end = last => { if (x) ends.push([x, high, last]); x = 0; };
  list.forEach((r, i) => {
    if (r === null) { end(true); return; }
    const [w, h] = out[i];
    if (x && x + GAP + w > width) end(false);
    ok("one height in a row", !x || h === high, width, size, i, h, high);
    x += (x ? GAP : 0) + w; high = h;
    ok("no wider than the gallery", x <= width, width, size, x);
  });
  end(true);
  for (const [x, h, last] of ends) {
    ok("no hole at the end", last || x === width, width, size, x);
    ok("the size of a last row", !last || x === width || h === size + EDGE, width, size, x, h);
    ok("not far too high", h <= size * 1.7 + EDGE + 1, width, size, h);
    if (!last) far.push(Math.abs(Math.log((h - EDGE) / size)));
  }
  // more files come at the end: only the row that wasn't full may change
  const more = rowsOf(list.concat(shapes(100)), width, size);
  let from = list.length - 1; while (from > 0 && list[from] !== null && out[from][1] === out[list.length - 1]?.[1]) from--;
  ok("what is above stays", JSON.stringify(more.slice(0, from - 12)) === JSON.stringify(out.slice(0, from - 12)), width, size);
}
const mean = far.reduce((a, b) => a + b, 0) / far.length;
ok("rows about as high as asked for", mean < .25, mean);
"""


@test
def rows_of_whole_pictures_fill_the_width():
    """«Целиком»: rowsOf() of the page, in Node."""
    in_node(ROWS_JS)


PLACES_JS = r"""
const page = { screen: 800 };
const { GAP, SIZE, HEAD, placeTiles, firstRow, wantedPics, pics, PICS, gal, set } = new Function("page", `
  let view = "gallery"; const gal = { items: [] }, $ = () => ({ clientHeight: page.screen }), inNotes = () => false;
  ${cut("const GAP = ", "function layoutRows(")} ${cut("const pics = {", "const b64 = ")}
  return { GAP, SIZE, HEAD, placeTiles, firstRow, wantedPics, pics, PICS, gal, set: (l, v) => { lay = l; view = v; } };`)(page);
let seed = 11; const rnd = () => (seed = seed * 16807 % 2147483647) / 2147483647;
const list = (n, days) => { let day = 0; return Array.from({ length: n }, (_, i) => {
  if (rnd() < days) day++;
  return { key: "k" + i, thumb: "t" + i, w: 400 + Math.floor(rnd() * 1600), h: 400 + Math.floor(rnd() * 1600), day: days ? "day " + day : undefined };
}); };

// where every tile stands: each once and in order, none over another
for (const way of ["squares", "whole", "cards"]) for (const width of [90, 500, 1271, 2500.4]) for (const size of [SIZE.min, 180, SIZE.max]) for (const days of [0, .02, .7]) {
  const items = list(300, days), at = [way, width, size, days], lay = placeTiles(items, width, size, way);
  let next = 0, bottom = 0, day;
  lay.rows.forEach((r, k) => {
    ok("over the one before", r.y >= bottom, at, k);
    bottom = r.y + r.h;
    if (r.from === r.to) {
      ok("a heading of another place", r.from === next && items[next].day !== day && r.h === HEAD, at, k);
      day = items[next].day; return;
    }
    ok("no heading", items[r.from].day === day, at, k);
    ok("order", r.from === next && r.to > r.from, at, k);
    let x = 0;
    for (let i = r.from; i < r.to; i++) {
      ok("one over another", Math.abs(lay.x[i] - x) < .01, at, i, lay.x[i], x);
      ok("two days in a row", items[i].day === day, at, i);
      x = lay.x[i] + lay.w[i] + GAP;
    }
    ok("wider than the gallery", x - GAP <= width + .01, at, k, x);
    next = r.to;
  });
  ok("all of them", next === items.length, at, next);
  ok("the height", lay.height === bottom, at, lay.height, bottom);
  for (let y = -50; y < lay.height + 50; y += 97) {
    const past = r => r.y + r.h > y, k = lay.rows.findIndex(past);
    ok("the row at that height", firstRow(lay.rows, past) === (k < 0 ? lay.rows.length : k), at, y);
  }
}
ok("nothing", JSON.stringify(placeTiles([], 500, 180, "whole").rows) === "[]" && placeTiles([], 500, 180, "squares").height === 0);

// which previews are asked for, and in which order
gal.items = list(4000, 0); gal.items[1500].thumb = "";
const lay = placeTiles(gal.items, 1271, 100, "squares"), num = t => +t.slice(1);
const seen = (from, to) => gal.items.filter((e, i) => { const r = lay.rows.find(r => r.to > i); return e.thumb && r.y + r.h > from && r.y < to; }).map(e => num(e.thumb));
const ask = (top, speed, most) => { lay.top = top; set(lay, "gallery"); pics.speed = speed; return wantedPics(most).map(num); };
const same = (a, b) => JSON.stringify(a) === JSON.stringify(b), sorted = a => [...a].sort((a, b) => a - b);
const mid = Math.round(lay.height / 2), S = page.screen;
ok("the first screen, from the top", same(ask(0, 0, 32), [...Array(32).keys()]));
for (const [what, speed, from, to, lead] of [["still", 0, -1.5, 5, 0], ["down", 20, -1.5, 5, 1], ["up", -20, -4, 2.5, -1], ["slowly up", -2, -4, 2.5, -.2]]) {
  const got = ask(mid, speed, 1e9), top = mid + lead * S, now = seen(top, top + S);
  ok("what is on the screen comes first", same(got.slice(0, now.length), now), what, got.slice(0, 5), now.slice(0, 5));
  ok("and what is around it", same(sorted(got), seen(top + from * S, top + to * S)), what, got.length);
  ok("no more than asked for", same(ask(mid, speed, 32), got.slice(0, 32)), what);
}
const all = ask(mid, 0, 1e9);
for (const n of all.slice(0, 40)) pics.kept.set("t" + n, "data:");
for (const n of all.slice(40, 72)) pics.asked.add("t" + n);
ok("what is here or on its way isn't asked for", same(ask(mid, 0, 1e9), all.slice(72)));
pics.kept.clear(); pics.asked.clear();
page.screen = 8000;  // more than there is room for: what is thrown out must not be asked for again
ok("only as much as is kept", ask(mid, 0, 1e9).length <= PICS.keep * .7 / 5e4 + 12, ask(mid, 0, 1e9).length);
lay.top = 0; set(lay, "history"); ok("another tab", wantedPics(32).length === 0);
"""


@test
def tiles_stand_where_they_should_and_previews_come_in_time():
    """placeTiles() and wantedPics() of the page, in Node."""
    in_node(PLACES_JS)


TRASH_JS = r"""
const kinds = ["all", "image", "video"].map(v => ({ dataset: { v }, lit: v === "all", classList: { toggle(c, on) { kinds.find(k => k.dataset.v === v).lit = on; } } }));
const el = { "#q": { value: "" } };
const page = { log: [], colls: ["all", "fav", "likes", "c1", "trash", "dupes"], place: null, el: id => el[id], kinds };
const { gal, WIDE, showColl, backTo, narrowed, shelf, tab } = new Function("page", `
  let view = "gallery", qTimer = 0; const gal = { coll: "all" }, $ = page.el, $$ = () => page.kinds;
  const said = what => (...a) => { page.log.push(a.length ? [what, ...a] : what); };
  const renderSiteFilter = () => {}, renderAccFilter = () => {}, renderPeriod = said("filters"), setSelecting = said("select");
  const resetGallery = said("top"), reloadInPlace = said("place"), capturePlace = () => page.place, openView = () => page.log.push("tab");
  const renderColls = () => { if (!page.colls.includes(gal.coll)) gal.coll = "all"; };
  ${cut("const chosen = ", "\n")}
  ${cut("function showGallery()", "\n")}
  ${cut("const shelf = {", "const collOf = ")}
  ${cut("const WIDE = ", "async function doDelete(")}
  return { gal, WIDE, showColl, backTo, narrowed, shelf, tab: v => { view = v; } };`)(page);
Object.assign(gal, WIDE);
const now = () => JSON.stringify([gal.coll, ...Object.keys(WIDE).map(k => gal[k])]);
const go = id => { page.log = []; showColl(id); return JSON.stringify(page.log); };
const lit = () => kinds.filter(k => k.lit).map(k => k.dataset.v).join();

// between collections the filters stay as they are
gal.site = "pixiv"; go("fav");
ok("a collection", now() === '["fav","pixiv","all","","","all","",null,null]' && JSON.stringify(page.log) === '["top"]', now(), page.log);
// into the trash with everything on, and back
Object.assign(gal, { kind: "video", q: "cat", acc: "a1", period: "2024", gone: "1", run: { run: 7 }, author: { site: "pixiv", id: "9" } });
el["#q"].value = "cat"; page.place = { top: 900 };
const was = now();
ok("narrowed", narrowed());
ok("opens from the top, nothing selected", go("trash") === '[["select",false],"filters","top"]', page.log);
ok("nothing narrows it", !narrowed() && gal.coll === "trash" && el["#q"].value === "" && lit() === "all", now(), lit());
Object.assign(gal, { kind: "image", q: "dog", period: "week" });
ok("the way back", backTo() === "fav" && go(backTo()) === '[["select",false],"filters",["place",{"top":900}]]', page.log);
ok("as it was", now() === was && el["#q"].value === "cat" && lit() === "video" && gal.before === null, now(), lit());
// out of it to another collection: the filters of the gallery, from the top
go("trash"); gal.q = "dog";
ok("elsewhere", go("likes") === '[["select",false],"filters","top"]' && now() === was.replace("fav", "likes") && gal.before === null, now(), page.log);
// opened from another tab: the place is the one the gallery was left at
tab("settings"); gal.place = { top: 500 }; page.place = { top: 1 };
ok("from the settings", go("trash") === '[["select",false],"filters","tab"]' && gal.before.place.top === 500, page.log, gal.before);
ok("and once more", go("trash") === '["tab"]' && gal.before.coll === "likes", page.log, gal.before);
tab("gallery");
ok("back to that place", go(backTo()) === '[["select",false],"filters",["place",{"top":500}]]', page.log);
// «Повторы» is a place like it: from one to the other, and only then back
gal.q = "cat"; page.place = { top: 70 };
ok("the repeats", go("dupes") === '[["select",false],"filters","top"]' && !narrowed() && gal.before.coll === "likes", page.log, gal.before);
page.place = { top: 1 };
ok("the trash after them", go("trash") === '[["select",false],"filters","top"]' && !narrowed() && gal.before.coll === "likes" && gal.before.q === "cat", page.log, gal.before);
go("dupes"); ok("back past both", go(backTo()) === '[["select",false],"filters",["place",{"top":70}]]' && gal.coll === "likes" && gal.q === "cat" && gal.before === null, page.log, now());
// a collection that is no more; nothing remembered at all
go("c1"); go("trash"); page.colls = page.colls.filter(c => c !== "c1"); go(backTo());
ok("gone meanwhile", gal.coll === "all" && gal.site === "pixiv", now());
go("trash"); gal.before = null; go(backTo());
ok("nothing remembered", gal.coll === "all" && !narrowed(), now());
// what can be done with a collection stays open while it is the one shown
Object.assign(shelf, { more: "likes", merge: true }); go("likes");
ok("its own", shelf.more === "likes" && shelf.merge); go("fav");
ok("another one", shelf.more === "" && !shelf.merge);
"""


@test
def the_trash_is_a_place_of_its_own():
    """chooseColl() and showColl() of the page, in Node: no filters on in the
    trash (or in «Повторы»), and those of the gallery are back when it is left."""
    in_node(TRASH_JS)


CHOSEN_JS = r"""
const made = {}, el = id => made[id] = made[id] || { cls: new Set(), textContent: "", disabled: false, clicks: 0,
  click() { this.clicks++; if (this.onclick) this.onclick(); },
  classList: { contains: c => made[id].cls.has(c), remove: c => made[id].cls.delete(c), toggle: (c, on) => { made[id].cls[on ? "add" : "delete"](c); } } };
const acts = [el("act 1"), el("act 2")], page = { log: [], asked: [], at: { tagName: "BODY" } };
const { gal, toggleSel, renderCount, leaveGallery, see } = new Function("page", "el", "acts", `
  let view = "gallery", state = null; const LOC = () => "ru-RU", document = { get activeElement() { return page.at; } };
  const gal = { selecting: false, sel: new Set(), items: [], files: [], total: 0, totalFiles: 0, gen: 1 }, lbList = null, near = new Map();
  const $ = q => q.startsWith(":is(") ? page.over || null : el(q), $$ = q => q === "#selbar .act" ? acts : [el(q)];
  const asking = () => page.asks, typingText = () => page.typing, addEventListener = (type, f) => { page.key = f; };
  const itemsQuery = part => JSON.stringify(part), api = path => new Promise((done, fail) => page.asked.push({ path, done, fail }));
  const said = what => (...a) => { page.log.push(what); }, oops = said("oops"), resetGallery = said("anew"), closeLb = () => {}, leaveLb = closeLb, lbBack = null, refresh = async () => {}, layoutRows = closeLb, showTiles = closeLb, tryOn = closeLb;
  const inDupes = () => page.dupes, goneFromDupes = keys => page.log.push([...keys].join("")), findDupes = said("found");
  const filesOf = e => e.album || [e], allSel = e => filesOf(e).every(f => gal.sel.has(f.key)), nFiles = String, t = String;
  ${cut('$("#selToggle").onclick', '$("#selExport").onclick')}
  ${cut("function leaveGallery(keys)", "function renderTrash()")}
  return { gal, toggleSel, renderCount, leaveGallery, see: v => { view = v; } };`)(page, el, acts);
const word = () => el("#selAll").cls.has("all") ? "Снять все" : "Выбрать все";
const strip = () => [gal.selecting, !el("#selbar").cls.has("hidden"), el("#selCount").textContent, word(), ...acts.map(b => !b.disabled)].join("|");
const show = (...keys) => { gal.items = keys.map(key => ({ key })); gal.files = [...gal.items]; gal.total = gal.totalFiles = 5; };
const pick = i => toggleSel(gal.items[i], el("tile"));
el("#lb").cls.add("hidden"); show("a", "b", "c");

// in by one button, out by the other in its place and by the first of the strip
el("#selToggle").click();
ok("nothing chosen, nothing to press", strip() === "true|true|Отметь файлы|Выбрать все|false|false" && el("#selToggle").cls.has("hidden") && !el("#selEnd").cls.has("hidden"), strip());
pick(1); ok("one", strip() === "true|true|1 выбрано|Выбрать все|true|true" && el("#grid").cls.has("has-sel"), strip());
el(".sel-off").click();
ok("out", strip() === "false|false|Отметь файлы|Выбрать все|false|false" && !el("#selToggle").cls.has("hidden") && el("#selEnd").cls.has("hidden") && !gal.sel.size, strip());
// all: what the page has not come to yet too, asked for once
const all = async (keys, meanwhile) => { el("#selAll").click(); const a = page.asked.pop(); if (meanwhile) meanwhile(); keys ? a.done({ keys }) : a.fail(new Error("no")); await 0; await 0; await 0; return a.path; };
el("#selToggle").click(); [0, 1, 2].forEach(pick);
ok("those on the page are not all", word() === "Выбрать все", strip());
gal.totalFiles = 3; renderCount(); ok("a filter that finds just these", word() === "Снять все", strip()); gal.totalFiles = 5;
ok("asked", await all(["a", "b", "c", "d", "e"]) === '/api/items?{"keys":1}' && strip() === "true|true|5 выбрано|Снять все|true|true", strip());
el("#selAll").click(); ok("all off, and still choosing", strip() === "true|true|Отметь файлы|Выбрать все|false|false" && !page.asked.length, strip());
await all(["a"], () => { gal.gen++; }); ok("another filter meanwhile", !gal.sel.size);
await all(["a"], () => el(".sel-off").click()); ok("left meanwhile", !gal.sel.size && !gal.selecting);
el("#selToggle").click(); await all(null); ok("refused", !gal.sel.size && page.log.join() === "oops", page.log); page.log = [];
// Escape leads out, Delete is «Удалить»; each for what lies on top first
const press = (key, more = {}, at = "BODY") => { Object.assign(page, { over: null, asks: false, typing: false, at: { tagName: at } }, more); if (!gal.selecting) el("#selToggle").click();
  const n = el("#selDelete").clicks; page.key({ key, defaultPrevented: !!more.taken }); return [gal.selecting, el("#selDelete").clicks - n].join(); };
for (const [what, want, ...how] of [["Escape", "false,0", "Escape"], ["Delete", "true,1", "Delete"], ["a letter", "true,0", "x"], ["an open list took it", "true,0", "Escape", { taken: true }],
  ["the viewer", "true,0", "Escape", { over: {} }], ["the viewer's Delete", "true,0", "Delete", { over: {} }], ["a question", "true,0", "Escape", { asks: true }],
  ["typing", "true,0", "Delete", { typing: true }, "INPUT"], ["in an open list", "true,0", "Escape", { typing: true }, "OPTION"], ["after a list", "false,0", "Escape", { typing: true }, "SELECT"]])
  ok(what, press(...how) === want, press(...how));
see("sync"); ok("another tab", press("Escape") === "true,0"); see("gallery");
// gone from the page where it stands; loaded anew when it had not all of them, or has none left
const gone = (...keys) => { show("a", "b", "c"); page.log = []; leaveGallery(keys); return [gal.files.map(f => f.key).join(""), gal.totalFiles, ...page.log].join(); };
ok("one of them", gone("a") === "bc,4", gone("a"));
ok("with some from further down", gone("a", "d", "e") === "bc,4,anew", gone("a", "d", "e"));
ok("the last ones", gone("a", "b", "c") === ",2,anew", gone("a", "b", "c"));
// from «Повторы»: no tile of the gallery is touched
page.dupes = true; const repeat = gone("a", "x"); page.log = []; await 0; await 0;
ok("a repeat", repeat === "abc,5,ax" && page.log.join() === "found", repeat, page.log);
"""


@test
def files_are_chosen_and_the_way_out_is_seen():
    """The strip under the gallery (files.js), in Node: what can be pressed on
    it, the keys, «Выбрать все» in a gallery scrolled only halfway."""
    with open(os.path.join(ROOT, "reliquary", "ui", "index.html"), encoding="utf-8") as f:
        strip = re.search(r'<div id="selbar".*?</div>', f.read(), re.S)[0]
    # a picture beside an empty word stands off the middle of its button
    assert "<span>Удалить</span>" in strip and "<span></span>" not in strip
    in_node(CHOSEN_JS)


SHELF_JS = r"""
const state = { collections: [], stats: {} }, gal = { coll: "all" };
const { collTree, hang, shelfColl, shelf, places } = new Function("state", "gal", `
  const LOC = () => "ru-RU";
  ${cut("function esc(s)", "\n")}
  ${cut("const svg = ", "const siteMeta = ")}
  ${cut("const PLACES = new Map(", "// what has just been opened")}
  return { collTree, hang, shelfColl, shelf, places };`)(state, gal);
// likes and whole authors are places only where they part the files
for (const [total, likes, authors, coll, want] of [
  [0, 0, 0, "all", "all fav"], [9, 9, 0, "all", "all fav"], [9, 7, 0, "all", "all fav likes"],
  [9, 5, 4, "trash", "all fav likes authors"], [9, 0, 9, "all", "all fav"], [9, 0, 3, "all", "all fav authors"],
  [9, 9, 0, "authors", "all fav authors"], [9, 9, 0, "likes", "all fav likes"]]) {  // the open one stays
  state.stats = { total, likes, authors, notes: 0 }; gal.coll = coll;
  ok("places", places().map(p => p[0]).join(" ") === want, total, likes, authors, coll, places());
}
// notes: once there is one, be it on every file; open, they stay when the last is gone
for (const [notes, coll, want] of [[1, "all", "all fav notes"], [9, "all", "all fav notes"], [0, "notes", "all fav notes"]]) {
  state.stats = { total: 9, likes: 9, authors: 0, notes }; gal.coll = coll;
  ok("notes", places().map(p => p[0]).join(" ") === want, notes, coll, places());
}
gal.coll = "all";
const coll = (name, i) => ({ id: "c" + i, name, count: i });
const show = nodes => nodes.map(n => n.name + (n.kids.length ? "(" + show(n.kids) + ")" : "")).join(", ");
for (const [names, tree] of [
  [["Арт", "Арт / Кошки", "Арт / Разные", "Мемы"], "Арт(Кошки, Разные), Мемы"],
  [["Арт / Кошки", "Мемы", "Арт"], "Мемы, Арт(Кошки)"],           // before the one it is in
  [["Арт / Кошки", "Арт / Собаки"], "Арт / Кошки, Арт / Собаки"],  // there is no «Арт»
  [["А", "А / Б / В", "А / Б / В / Г"], "А(Б / В(Г))"],            // the nearest there is
  [["А", "А/Б", "А /  В", "АБ/В"], "А(Б, В), АБ/В"],               // typed any way
  [["А", "А", "А / Б"], "А(Б), А"],                                // two of one name: once
  [["А", "А /", "/ А", "/", " / "], "А, А /, / А, /,  / "],        // nothing without a name
  [[], ""]])
  ok("tree", show(collTree(names.map(coll))) === tree, names, show(collTree(names.map(coll))));
// the lines before a row: does each level above go on, a branch or the last one
const row = (name, ...kids) => ({ row: lines => name + lines.replace(/<i(?: class="(.)")?><\/i>/g, (_, c) => c || "-") + " ", kids });
ok("lines", hang([row("A", row("B", row("C"), row("D")), row("E", row("F"))), row("G")]) === "A Bt Cvt Dve Ee F-e G ",
  hang([row("A", row("B", row("C"), row("D")), row("E", row("F"))), row("G")]));
// a name is somebody's text: nothing in it may become a part of the page
const evil = `<img src=x onerror="a('b')">&`;
state.collections = [coll(evil, 0), coll("Б", 1)];
const draw = () => hang(collTree(state.collections).map(shelfColl));
ok("closed", !/data-act/.test(draw()) && (draw().match(/data-more/g) || []).length === 2, draw());
shelf.more = "c1"; shelf.merge = true; gal.coll = "c0";
let html = draw();
ok("names are text", !/<img|onerror="/.test(html) && html.split("&lt;img src=x onerror=&quot;a(&#39;b&#39;)&quot;&gt;&amp;").length === 3, html);
ok("what can be done", ["rename", "zip", "merge", "into", "drop"].every(a => html.includes(`data-act="${a}" data-id="c1"`)) && !html.includes('data-act="rename" data-id="c0"'), html);
ok("into every other one", html.includes('data-into="c0"') && !html.includes('data-into="c1"'), html);
ok("the open one", (html.match(/aria-current/g) || []).length === 1 && /class="sr on own"/.test(html), html);
state.collections = [coll("Б", 1)]; html = draw();
ok("alone: nothing to merge with", html.includes('data-act="drop"') && !/data-act="(merge|into)"/.test(html), html);
"""


@test
def collections_stand_as_a_tree():
    """The column of the gallery: collTree() and what is drawn of it, in Node.
    A new name goes to what is inside too."""
    app = new_app("tree")
    coll = lambda **b: app.api_collections(b)["id"]
    names = lambda: [c["name"] for c in app.api_state(None)["collections"]]
    a, b, *_ = [coll(action="create", name=n) for n in (
        "Арт", "Арт / Кошки", "Арт/Коты / Рыжие", "Артист / 1", "Арт /", "Арт")]
    coll(action="rename", id=a, name="Р.и")
    assert names() == ["Р.и", "Р.и / Кошки", "Р.и / Коты / Рыжие", "Артист / 1", "Арт /", "Арт"]
    coll(action="rename", id=b, name=r"\\1 / Х")  # taken as it is
    assert names()[:3] == ["Р.и", r"\\1 / Х", "Р.и / Коты / Рыжие"]
    twin = coll(action="create", name="Р.и")  # the page hangs them on the first
    coll(action="rename", id=twin, name="Два")
    assert names()[2] == "Р.и / Коты / Рыжие"
    # the column is there until it is hidden; every vault remembers its own
    assert app.public_settings()["shelf"] is True
    app.api_settings({"shelf": False})
    raises(ApiError, app.api_settings, {"shelf": "no"})
    app.api_lock(None); app.api_unlock({"password": PW})
    assert app.public_settings()["shelf"] is False
    in_node(SHELF_JS)


TAB_JS = r"""
const page = { log: [], now: 1000, sig: "a" }, thing = () => ({ classList: { toggle() {} }, scrollTop: 0 });
const tabs = ["gallery", "sync"].map(view => ({ ...thing(), dataset: { view } }));
const { shelf, at } = new Function("page", "tabs", "thing", `
  let view = "gallery", seenTop = null; const gal = { items: [1], sig: "a", place: null }, box = thing();
  const said = what => (...a) => { page.log.push(what); return a[0]; }, Date = { now: () => page.now };
  const $ = () => box, $$ = sel => sel === "nav button" ? tabs : [], shelf = { on: true };
  const showShelf = on => { shelf.on = on; page.log.push(on ? "comes" : "goes"); };
  const resetGallery = () => { page.log.push("top"); gal.place = null; }, gallerySig = () => page.sig, dataSig = () => "d", capturePlace = () => ({ top: 500 });
  const holdAt = () => null, showTiles = () => {}, shelfTab = () => {}, saveView = () => {}, tryOn = () => {}, reloadInPlace = said("place"), refresh = () => Promise.resolve();
  const saving = Promise.resolve(), fillNumbers = () => {};
  ${cut("let opened = 0;", "// over the tab the icon")}
  return { shelf, at: () => [view, box.scrollTop] };`)(page, tabs, thing);
const click = (i, wait) => { page.now += wait; page.log = []; tabs[i].onclick(); return page.log.join(); };
ok("goes, and the gallery stays as it is", click(0, 9000) === "goes" && !shelf.on && at().join() === "gallery,0", page.log);
ok("comes", click(0, 200) === "comes" && shelf.on, page.log);
ok("another tab", click(1, 9000) === "" && at()[0] === "sync", page.log);
ok("once more there: nothing about the column", click(1, 9000) === "" && shelf.on, page.log);
ok("back where it was", click(0, 9000) === "" && at().join() === "gallery,500", page.log, at());
ok("the second click of a double one", click(0, 150) === "" && shelf.on, page.log);
ok("the next one counts", click(0, 600) === "goes" && !shelf.on, page.log);
click(1, 9000); page.sig = "b";
ok("asked for something else meanwhile", click(0, 9000) === "top" && at().join() === "gallery,0" && !shelf.on, page.log, at());
// the tiles get another width: hidden and shown again they must be where they were
const go = new Function("page", `
  const box = { scrollTop: 900 }, $ = () => box, shelf = { on: true, held: null };
  const holdAt = () => "the tile at " + box.scrollTop, holdTo = h => { page.log.push(h); box.scrollTop = +h.slice(12) + (shelf.on ? 0 : 7); };
  const renderColls = () => {}, layoutRows = renderColls, showTiles = renderColls, sharpSoon = renderColls, saveLook = renderColls;
  ${cut("function showShelf(on)", '$("#shelf").addEventListener("click"')}
  return (on, by = 0) => { page.log = []; box.scrollTop += by; showShelf(on); return page.log + " -> " + box.scrollTop; };`)(page);
ok("hidden", go(false) === "the tile at 900 -> 907", page.log);
ok("shown at once: the very same place", go(true) === "the tile at 900 -> 900", page.log);
ok("scrolled meanwhile: from there", go(false, 50) === "the tile at 950 -> 957" && go(true, 100) === "the tile at 1057 -> 1057", page.log);
"""


@test
def the_tab_of_the_open_gallery_hides_its_column():
    in_node(TAB_JS)


HINTS_JS = r"""
const el = () => ({ on: {}, attr: {}, value: "", innerHTML: "", hidden: true, selectionStart: 0,
  addEventListener(type, f) { this.on[type] = f; }, setAttribute(k, v) { this.attr[k] = String(v); }, removeAttribute(k) { delete this.attr[k]; },
  classList: { toggle: (c, off) => { box.hidden = off; } }, setSelectionRange(a) { this.selectionStart = a; } });
const q = el(), box = el(), timers = new Map(), log = [], asked = [];
const page = { gal: { q: "", author: null }, $: id => ({ "#q": q, "#qSug": box })[id], document: { activeElement: q },
  api: path => new Promise(done => asked.push([new URLSearchParams(path.split("?")[1]), hints => done({ hints })])),
  setTimeout: (f, ms) => { timers.set(timers.n = (timers.n || 0) + 1, f); return timers.n; }, clearTimeout: n => timers.delete(n) };
const { sug, hintsOff, wordsFrom, lit, tagWord } = new Function("page", "log", `
  const { gal, $, document, api, setTimeout, clearTimeout } = page, LOC = () => "ru-RU";
  const resetGallery = () => log.push([gal.q, gal.author && gal.author.id]), closeLb = () => {}, galleryQuery = () => new URLSearchParams({ site: "all" });
  const siteMeta = id => ({ id }), siteIcon = s => "[" + s.id + "]";
  ${cut("function esc(s)", "\n")}
  ${cut("let qTimer;", "/* ---------- one author")}
  return { sug, hintsOff, wordsFrom, lit, tagWord };`)(page, log);
const run = () => { const all = [...timers.values()]; timers.clear(); all.forEach(f => f()); };
const type = (text, at = text.length) => { q.value = text; q.selectionStart = at; q.on.input(); };
const key = (k, more) => { const e = { key: k, ...more, preventDefault() { this.kept = true; }, stopPropagation() { this.stopped = true; } }; q.on.keydown(e); return e; };
const answer = async hints => { asked.pop()[1](hints); await 0; await 0; await 0; };

for (const [text, n, want] of [["cat blue  ha", 1, "cat blue  "], ["cat blue  ha", 2, "cat "], ["ha", 1, ""], ["  a b", 2, "  "], ["a b", 9, ""], ["", 1, ""]])
  ok("wordsFrom", text.slice(0, wordsFrom(text, n)) === want, text, n);
for (const [name, piece, want] of [["Blue_hair", "blue ha", "<b>Blue_ha</b>ir"], ["fox", "#fo", "<b>fo</b>x"], ["Neko", "zz", "Neko"], ["fox", "", "fox"], ["a  b", "b", "a  b"],
  ["<i>&", "<I", "<b>&lt;i</b>&gt;&amp;"], ["黒猫", "猫", "黒<b>猫</b>"], ["\u0130x", "x", "\u0130x"]])
  ok("lit", lit(name, piece) === want, name, piece, lit(name, piece));
ok("tagWord", tagWord(" #Blue   hair ") === "#Blue_hair " && tagWord("fox") === "#fox ", tagWord(" #Blue   hair "));
const blue = { tag: "blue hair", n: 1200, words: 2 }, hat = { tag: "hat", n: 1, words: 1 }, kuro = { author: "kuro", site: "pixiv", name: "<Neko>", n: 2, words: 1 };
// typed: asked once for the last of the letters, the search goes on by itself
type("cat b"); type("cat blue ha"); run();
ok("asked", asked.length === 1 && asked[0][0].get("typed") === "cat blue ha" && asked[0][0].get("site") === "all" && log.pop()[0] === "cat blue ha", asked, log);
await answer([blue, hat, kuro]);
ok("drawn", !box.hidden && (box.innerHTML.match(/role="option"/g) || []).length === 3 && box.innerHTML.includes("<b>blue ha</b>ir") && q.attr["aria-expanded"] === "true", box.innerHTML);
ok("a name is text", box.innerHTML.includes("[pixiv]") && box.innerHTML.includes("&lt;Neko&gt; <i>@kuro</i>"), box.innerHTML);
// down, down, down, out of the list, and in from below
const at = [1, 2, 3, 4, 5].map(() => { key("ArrowDown"); return sug.on; }); key("ArrowUp"); key("ArrowUp");
ok("arrows", at.join() === "0,1,2,-1,0" && sug.on === 2 && q.attr["aria-activedescendant"] === "qs2", at, sug.on, q.attr);
key("ArrowDown"); key("ArrowDown"); key("Enter", { isComposing: true });
ok("a letter being composed", sug.on === 0 && log.length === 0, sug.on, log);
key("Enter");
ok("picked", q.value === "cat #blue_hair " && q.selectionStart === q.value.length && box.hidden && log.join() === "cat #blue_hair ,", q.value, log); log.length = 0;
// in the middle; by the mouse; the search keeps the focus
type("ha #snow", 2); run(); await answer([hat]); log.length = 0;
let e = { target: { closest: () => ({ dataset: { i: "0" } }) }, button: 0, preventDefault() { this.kept = true; } }; box.on.mousedown(e);
ok("in the middle", e.kept && q.value === "#hat #snow" && q.selectionStart === 5 && log.length === 1, q.value, q.selectionStart, log); log.length = 0;
// an author is a filter, not a word
type("fox @ku"); run(); await answer([kuro]); log.length = 0; key("ArrowUp"); key("Enter");
ok("an author", q.value === "fox " && page.gal.author.site === "pixiv" && page.gal.author.name === "<Neko>" && log.join() === "fox ,kuro", q.value, page.gal, log); log.length = 0;
// Enter with nothing chosen: the search at once; Escape closes only the list
type("fox f"); run(); await answer([hat]); log.length = 0; type("fox fo"); key("Enter");
ok("at once", box.hidden && log.length === 1 && page.gal.q === "fox fo" && !timers.size, log, timers.size); log.length = 0;
type("fox"); run(); await answer([hat]);
ok("Escape", key("Escape").stopped && box.hidden && !key("Escape").stopped && q.value === "fox");
key("ArrowDown"); await answer([hat]); ok("asked for again", !box.hidden);
// late answers, a word's middle, a space: no list
type("fox g"); run(); q.on.blur(); page.document.activeElement = null; await answer([hat]); ok("left", box.hidden && !sug.list.length);
page.document.activeElement = q; type("foxes", 3); run(); type("fox "); run(); ok("not asked", !asked.length && box.hidden, asked.length);
type("fo"); run(); const old = asked.pop(); type("fox"); run(); await answer([kuro]); old[1]([hat]); await 0; await 0; await 0;
ok("the last one counts", sug.list.length === 1 && sug.list[0] === kuro);
hintsOff(); ok("off", box.innerHTML === "" && box.hidden && q.attr["aria-expanded"] === "false" && !("aria-activedescendant" in q.attr), q.attr);
"""


@test
def the_search_is_picked_from_with_keys():
    """The list under the search, in Node: what is asked and drawn, where the
    picked word goes, the keys."""
    in_node(HINTS_JS)
