"""«Повторы»: which pictures are copies, which variants, and what becomes of
them."""
import io
import os
import random
from itertools import combinations

from PIL import Image, ImageDraw

from common import PW, fake_items, flip_byte, in_node, new_app, picture, raises, run_import, test, tmp
from reliquary import dupes, media
from reliquary.server import ApiError


def drawing(seed, size=(900, 1200)):
    """Somebody in the middle of a white page, another one for each seed."""
    rnd, (w, h) = random.Random(seed), size
    im = Image.new("RGB", size, "white")
    d = ImageDraw.Draw(im)
    x = w / 2 + rnd.randint(-40, 40)
    d.rectangle((x - rnd.randint(150, 260), h * .35, x + rnd.randint(150, 260), h), fill=color(rnd))
    for _ in range(3):
        a, b = x + rnd.randint(-200, 200), h * rnd.uniform(.4, .9)
        d.ellipse((a - 90, b - 90, a + 90, b + 90), fill=color(rnd))
    d.ellipse((x - 170, h * .08, x + 170, h * rnd.uniform(.4, .6)), fill=color(rnd))
    d.ellipse((x - 110, h * .14, x + 110, h * .36), fill=color(rnd))
    for side in (-45, 45):
        d.ellipse((x + side - 20, h * .22, x + side + 20, h * .26), fill=(30, 30, 60))
    for _ in range(12):
        a, b = rnd.uniform(0, w), rnd.uniform(h * .3, h)
        d.line((a, b, a + rnd.randint(-200, 200), b + rnd.randint(-200, 200)), fill=(20, 20, 20), width=5)
    return im


def color(rnd):
    return tuple(rnd.randint(30, 235) for _ in "rgb")


def closed_eyes(im):
    """The same with one small thing changed, 2.5 % of its width."""
    im, (w, h) = im.copy(), im.size
    ImageDraw.Draw(im).rectangle((w * .44, h * .225, w * .465, h * .235), fill="white")
    return im


def marked(im):
    im, (w, h) = im.copy(), im.size
    ImageDraw.Draw(im).rectangle((w * .6, h * .93, w * .95, h * .96), fill=(250, 60, 60))
    return im


class Pile:
    """Files that are only told of: Finder takes nothing from a vault."""

    def __init__(self):
        self.items, self.previews, self.seen = [], {}, {}

    def add(self, im, post=None, kind="image", quality=88, **more):
        n = len(self.items)
        buf = io.BytesIO()
        im.save(buf, "JPEG", quality=quality)
        thumb, w, h = media.image_thumb(buf.getvalue())
        self.previews[n] = thumb
        self.items.append({"key": f"tw:{post or n}:{n}", "site": "twitter", "post_id": str(post or n), "kind": kind,
                           "thumb": n, "phash": dupes.dhash(thumb), "w": w, "h": h, "size": len(buf.getvalue()),
                           "order": n, **more})
        return n

    def groups(self, kept=()):
        """-> (copies, variants) by the numbers add() gave"""
        found = dupes.Finder(self.items, lambda i: self.previews[i["thumb"]], kept, self.seen).groups()
        return tuple([[i["thumb"] for i in g] for g in groups] for groups in found)


@test
def copies_are_told_from_variants():
    pile, art = Pile(), drawing(1)
    small = pile.add(art.resize((450, 600)), quality=75)
    big = pile.add(art, quality=95)
    eyes, mark = pile.add(closed_eyes(art)), pile.add(marked(art))
    assert len({pile.items[n]["phash"] for n in (small, big, eyes)}) == 1  # the hash knows no difference
    for seed in range(2, 40):
        pile.add(drawing(seed))
    copies, variants = pile.groups()
    assert copies == [[big, small]], copies  # the best one first
    assert [sorted(g) for g in variants] == [[big, eyes, mark]], variants
    # other colours, a paler one: variants as well
    pile = Pile()
    for im in (art, art.convert("L").convert("RGB"), art.point(lambda v: round(v * .88 + 26))):
        pile.add(im)
    copies, variants = pile.groups()
    assert copies == [] and [sorted(g) for g in variants] == [[0, 1, 2]], (copies, variants)


@test
def somebody_else_is_no_variant():
    """A white page, a head, a body: by the hash they may be alike. What is
    dark in one of them is light in the other; or only the colours differ."""
    def figure(head, body):
        im = Image.new("RGB", (600, 800), "white")
        d = ImageDraw.Draw(im)
        d.rectangle((180, 360, 420, 800), fill=body)
        d.ellipse((190, 90, 410, 370), fill=head)
        return im
    dark, light, red, blue = (60,) * 3, (200,) * 3, (200, 90, 90), (60, 130, 240)
    for one, other in ((figure(dark, light), figure(light, dark)), (figure(red, red), figure(blue, blue))):
        pile = Pile()
        pile.add(one)
        pile.add(other)
        assert len(dupes.Finder(pile.items, None).pairs()) == 1
        assert pile.groups() == ([], []), pile.groups()


@test
def blank_pictures_are_no_repeats():
    """In the dark a shade is all the difference there is: what is told to be
    a copy there would go to the trash unasked."""
    pile = Pile()
    for shade in (0, 0, 255, 255):
        pile.add(Image.new("RGB", (400, 300), (shade,) * 3))
    blank = dupes.Look(pile.previews[0])
    assert pile.groups() == ([], []) and not blank.same(blank)
    night = Image.new("RGB", (400, 300), (20, 20, 20))
    ImageDraw.Draw(night).ellipse((100, 40, 300, 240), fill=(29, 29, 29))
    for x in (30, 330):  # one more thing in it, here or there
        im = night.copy()
        ImageDraw.Draw(im).ellipse((x, 230, x + 40, 270), fill=(27, 27, 27))
        pile.add(im)
    assert pile.groups() == ([], [[4, 5]]), pile.groups()
    pile.previews[pile.add(im)] = b"no picture"  # a damaged one is like nothing
    assert pile.groups() == ([], [[4, 5]]), pile.groups()


@test
def one_post_stands_together():
    """What an author put side by side is no repeat; of two albums with the
    same pictures one stays whole."""
    pile, arts = Pile(), [drawing(seed) for seed in (1, 2, 3)]
    pages = [arts[0], closed_eyes(arts[0]), arts[1], arts[2]]
    first = [pile.add(im, "a", quality=q) for im, q in zip(pages, (92, 90, 90, 90))]
    second = [pile.add(im, "b", quality=q) for im, q in zip(pages, (91, 91, 91, 91))]
    copies, variants = pile.groups()
    # both pages with that face, and no page of an album beside its variant
    assert sorted(map(sorted, copies)) == sorted(map(list, zip(first, second))), copies
    assert variants == [] and len({pile.items[g[0]]["post_id"] for g in copies}) == 1, (copies, variants)
    # a copy from the computer has no post to go to: the other one stays
    pile = Pile()
    pile.add(arts[0], site="local")
    pile.add(arts[0])
    assert pile.groups()[0] == [[1, 0]]
    pile.add(arts[0].resize((1800, 2400)), site="local")  # unless it is better
    assert [g[0] for g in pile.groups()[0]] == [2]


@test
def videos_are_only_alike():
    """One picture of each is known, and their ends may differ: nothing of
    them is marked to go."""
    pile, art = Pile(), drawing(1)
    for seconds in (61, 61.2, 75):
        pile.add(art, kind="video", duration=seconds)
    pile.add(art)  # a picture is no video
    copies, variants = pile.groups()
    assert copies == [] and [sorted(g) for g in variants] == [[0, 1]], (copies, variants)
    pile.add(art, kind="video")  # how long it is isn't known
    assert [sorted(g) for g in pile.groups()[1]] == [[0, 1, 4]], pile.groups()


@test
def alike_is_found_among_many():
    """The short way (Finder.near) comes to what comparing each picture with
    each does. In a big vault it leaves out what too many have in common."""
    rnd, items = random.Random(3), []

    def add(bits):
        items.append({"key": f"tw:{len(items)}:1", "kind": "image", "phash": f"{bits:016x}", "size": -len(items)})

    for _ in range(300):
        bits = rnd.getrandbits(64)
        for _ in range(rnd.choice((1, 1, 2, 3))):
            add(bits)
            for bit in rnd.sample(range(64), rnd.randrange(10)):  # so far is the next one from it
                bits ^= 1 << bit

    def found():
        return dupes.Finder(items, None).pairs()
    want = {(a, b): (int(items[a]["phash"], 16) ^ int(items[b]["phash"], 16)).bit_count()
            for a, b in combinations(range(len(items)), 2)}
    want = {pair: bits for pair, bits in want.items() if bits <= dupes.BITS}
    pairs = found()
    assert len(want) > 100 and set(pairs) == set(want) and len(pairs) == len(want)
    assert [want[p] for p in pairs] == sorted(want.values())  # the closest first
    for _ in range(3):
        add(0)  # blank ones
    assert found() == pairs
    for _ in range(400):  # a white page: the same quarter in each of them
        add(rnd.getrandbits(48) << 16)
    for apart in (1 << 16, 0x3_0003_0003 << 16):  # alike in all of it; in nothing but that quarter
        bits = rnd.getrandbits(48) << 16
        add(bits)
        add(bits ^ apart)
    assert len(found()) == len(pairs) + 2
    usual, dupes.WORK = dupes.WORK, 5000
    try:
        assert len(found()) == len(pairs) + 1
    finally:
        dupes.WORK = usual


@test
def repeats_of_a_vault():
    app = new_app("dupes")
    folder, art = os.path.join(tmp, "dup", "Пары"), drawing(1)
    os.makedirs(folder)
    art.save(os.path.join(folder, "big.png"))
    art.resize((600, 800)).save(os.path.join(folder, "small.jpg"), quality=75)
    marked(art).save(os.path.join(folder, "mark.jpg"), quality=90)
    drawing(2).save(os.path.join(folder, "other.png"))
    run_import(app, [folder])
    v = app.vault
    keys = {i["filename"]: i["key"] for i in v.items()}

    def shown():
        r = app.api_dupes({})
        return [[i["filename"] for i in g] for g in r["same"]], [sorted(i["filename"] for i in g) for g in r["like"]], r["kept"]
    assert shown() == ([["big.png", "small.jpg"]], [["big.png", "mark.jpg"]], 0), shown()
    # files from before there were hashes get theirs; a preview that can't be
    # read is asked only once
    v.update_items(keys.values(), phash=None)
    flip_byte(v.blob_path(v.item(keys["other.png"])["thumb"]))
    assert shown()[0] == [["big.png", "small.jpg"]] and v.item(keys["other.png"])["phash"] == "x"
    # «Оставить обе»: not asked about again, after a restart as well
    app.api_dupes_keep({"keys": [keys["big.png"], keys["mark.jpg"]]})
    assert shown() == ([["big.png", "small.jpg"]], [], 1), shown()
    app.api_lock({})
    assert app._alike == {}
    app.api_unlock({"password": PW})
    assert shown()[1:] == ([], 1)
    app.api_dupes_keep({"again": True})
    assert shown()[1:] == ([["big.png", "mark.jpg"]], 0)
    for body in ({}, {"keys": [keys["big.png"]]}, {"keys": [keys["big.png"]] * 2}, {"keys": "all"}):
        raises(ApiError, app.api_dupes_keep, body)
    # the copy goes, and what was told of it holds for the one that stays
    app.api_dupes_keep({"keys": [keys["small.jpg"], keys["mark.jpg"]]})
    r = app.api_dupes_drop({"groups": [[keys["big.png"], keys["small.jpg"]]]})
    assert r["done"] == 1 and shown() == ([], [], 1), shown()
    for groups in (None, "ab", [[]], [[keys["big.png"]]], [["a", 1]]):
        raises(ApiError, app.api_dupes_drop, {"groups": groups})


@test
def a_copy_leaves_what_is_on_it():
    app = new_app("merge")
    v, blob = app.vault, app.vault.put_bytes(picture())
    names = ("best", "copy", "worse", "variant", "far", "lost")
    fake_items(v, [(f"tw:{n}:1", "twitter", "ann", "", "likes", "") for n in names])
    best, copy, worse, variant, far, lost = (f"tw:{n}:1" for n in names)
    v.update_items([best, copy, worse, variant, far], blob=blob)
    v.update_items([best], note="mine", my_tags=["Ink"], tags=["cat"])
    v.update_items([copy], fav=True, note="from the show", my_tags=["ink", "wall"], tags=["cat", "moon"])
    v.update_items([worse], note="mine", marks=[{"x": 1, "y": 0, "text": "her hat"}, {"x": 0, "y": 0, "text": "light"}])
    v.update_items([best], marks=[{"x": 1, "y": 0, "text": "her hat"}])
    one, two = (v.edit_collection("create", name=n) for n in ("One", "Two"))
    v.edit_collection("add", one, keys=[far, copy, variant])
    v.edit_collection("add", two, keys=[worse, best])
    v.keep_apart([copy, far])
    # the variant stays, and its better one, with all that came to it, goes there
    assert v.merge_items([[best, copy, worse, "tw:nobody:1"], [variant, best]]) == 3
    item = v.item(variant)
    assert item["fav"] and sorted(item["note"].split("\n")) == ["from the show", "mine"], item
    assert sorted(t.lower() for t in item["my_tags"]) == ["ink", "wall"] and item["tags"] == ["cat", "moon"], item
    assert sorted(m["text"] for m in item["marks"]) == ["her hat", "light"], item
    colls = {c["name"]: c["keys"] for c in v.collections().values()}
    assert colls == {"One": [far, variant], "Two": [variant]}, colls
    assert v.kept_apart() == [[variant, far]]
    assert {i["key"] for i in v.items()} == {variant, far, lost}
    # brought back, a copy is what and where it was
    assert v.restore_items([copy]) == 1 and v.item(copy)["my_tags"] == ["ink", "wall"]
    assert copy in v.collections()[one]["keys"] and copy not in v.collections()[two]["keys"]
    # nothing goes for a file that isn't really there, or for itself
    for groups in ([[lost, far]], [["tw:nobody:1", far]], [[far, far]], []):
        assert v.merge_items(groups) == 0 and v.item(far), groups
    assert v.merge_items([[far, copy], [copy, far]]) == 1 and v.item(far)
    # purged for good, it is forgotten by «Оставить обе» as well
    v.keep_apart([variant, copy, far])
    v.keep_apart([best, worse])
    v.purge_trash()
    v.keep_apart([far, lost])
    assert v.kept_apart() == [[variant, far], [variant, copy, far], [far, lost]], v.kept_apart()


PAGE_JS = r"""
const page = { asked: [], said: [], timers: [], drawn: 0, held: [45, 900], running: false, sure: true, el: {} };
const element = () => ({ textContent: "", innerHTML: "", css: {}, attr: {}, style: { setProperty(k, v) { this[k] = v; } }, cls: new Set(["hidden"]), focus() {}, onclick: null,
  classList: { add: c => {}, remove: c => {} }, setAttribute(k, v) { this.attr[k] = v; }, removeAttribute(k) { this[k] = ""; }, addEventListener() {}, setPointerCapture() {},
  getBoundingClientRect: () => ({ left: 100, top: 50, width: 400, height: 200 }) });
const its = new Function("page", "element", `
  const state = { stats: { get total() { return page.held[0]; }, get size() { return page.held[1]; } }, sync: { get running() { return page.running; } } };
  const $ = id => page.el[id] = page.el[id] || element(), $$ = () => [], gal = { coll: "dupes" }, t = x => x, nFiles = String, fmtBytes = String, fmtLen = String;
  const api = (path, body) => new Promise((done, fail) => page.asked.push({ path, body, done, fail }));
  const said = x => page.said.push(x.message || x), oops = said, toast = said, refresh = async () => said("refresh"), askTrash = async n => { said("sure? " + n); return page.sure; };
  const drawDupes = () => { page.drawn++; }, setTimeout = f => page.timers.push(f), clearTimeout = () => { page.timers = []; };
  const siteMeta = site => ({ color: "#fff", letter: "X", title: site }), SHELF_ICON = { trash: "" };
  ${cut("function esc(s)", "\n")}
  ${cut("const svg = ", "const siteMeta = ")}
  ${cut("const longOf = ", "\n")}
  ${cut("const dims = ", "\n")}
  ${cut("const noDupes = ", "/* ---------- the cards")}
  ${cut("function dupCell(it)", "function markCard(g)")}
  ${cut("function leaveOut(groups)", "\n")}
  ${cut("async function keepAll(g)", '$("#cmpPic").addEventListener("pointerdown"')}
  return { findDupes, dupesSoon, wipeDupes, extras, dupCell, keepAll, goneFromDupes, cmp, openCmp, cmpWith, cmpLine, cmpZoom, drop: () => $("#dupDrop").onclick(), again: () => $("#dupAgain").onclick(), now: () => dup };`)(page, element);
const soon = async () => { for (let i = 0; i < 9; i++) await null; };
const files = names => [...names].map(key => ({ key, size: 10, w: 800, h: 600, thumb: "t" + key, blob: "b" + key, site: "pixiv", author: "ann" }));
const show = () => its.now().groups.map(g => (g.sure ? "=" : "~") + g.items.map(i => i.key + (g.stays === i.key ? "!" : "")).join("")).join(" ");
const answer = async (same, like, kept = 0) => { page.asked.shift().done({ same: same.map(files), like: like.map(files), kept }); await soon(); };

its.findDupes(); its.findDupes();
ok("asked for once", page.asked.length === 1 && page.asked[0].path === "/api/dupes", page.asked);
await answer(["ab", "cde"], ["fg"], 2);
ok("of copies the best one stays, of the others nothing is marked", show() === "=a!b =c!de ~fg" && its.now().kept === 2, show());
ok("these go", its.extras().map(i => i.key).join("") === "bde", its.extras());
// what was chosen stays so when they are looked for again; with one file more it is another group
const first = its.now().groups[0];
its.now().groups.forEach((g, i) => { g.stays = ["b", "", "g"][i]; });
its.findDupes(); await answer(["cde", "ab"], ["fg", "hi"]);
ok("as the user has left it", show() === "=cde =ab! ~fg! ~hi" && its.now().groups[1] === first, show());
its.findDupes(); await answer(["abc"], ["fg"]);
ok("another group", show() === "=a!bc ~fg!", show());
// into the trash: the one that stays is named first, the copies go before the alike
page.sure = false; await its.drop();
ok("not sure", !page.asked.length && page.said.join() === "sure? 3", page.said);
page.sure = true; page.said = []; its.drop(); await soon();
const { path, body, done } = page.asked.shift();
ok("sent", path === "/api/dupes/drop" && JSON.stringify(body) === '{"groups":[["a","b","c"],["g","f"]]}', path, body);
done({ done: 3 }); await soon();
ok("gone, and looked for again", show() === "" && page.said.join() === "sure? 3,В корзине: 3,refresh" && page.asked.length === 1, show(), page.said);
await answer(["ab"], ["cd", "ef"]);
// «Оставить обе», and all of them back; one deleted in the viewer
its.keepAll(its.now().groups[1]); await soon(); const kept = page.asked.shift(); kept.done({ ok: true }); await soon();
ok("kept", kept.path === "/api/dupes/keep" && kept.body.keys.join("") === "cd" && show() === "=a!b ~ef" && its.now().kept === 1, kept, show());
its.again(); await soon(); page.asked.shift().done({ ok: true }); await soon(); await answer(["ab"], ["cd", "ef"]);
ok("shown again", show() === "=a!b ~cd ~ef" && its.now().kept === 0, show());
its.goneFromDupes(new Set(["e", "x"])); ok("its group goes with it", show() === "=a!b ~cd", show());
// asked for before a lock: nothing of it is drawn after it
its.openCmp(Object.assign(its.now().groups[0], { card: { querySelector: element } }));
its.findDupes(); page.timers.push(1); its.wipeDupes(); const drawn = page.drawn; await answer(["ab"], []);
ok("locked", show() === "" && page.drawn === drawn && !page.timers.length && its.cmp.g === null, show(), page.drawn, page.timers);
const left = Object.entries(page.el).filter(([, e]) => /ann|pixiv|thumb/.test(e.innerHTML + e.style.backgroundImage) || e.src).map(e => e[0]);
ok("nothing left on the page", page.el["#cmpA"].src === "" && !left.length, left);
// by itself: once, not during a run, and not over and over after an error
const timers = (times = 3) => { page.timers = []; its.now().timer = 0; for (let i = 0; i < times; i++) its.dupesSoon(); return page.timers.length; };
page.running = true; ok("a run", timers() === 0); page.running = false; ok("once", timers() === 1);
page.timers.pop()(); ok("while it looks", timers() === 0 && page.asked.length === 1);
await answer([], []); ok("nothing new since", timers() === 0);
page.held = [46, 950]; ok("new files", timers() === 1);
page.timers.pop()(); page.said = []; page.asked.shift().fail(new Error("no")); await soon();
ok("refused", page.said.join() === "no" && timers() === 0, page.said); page.held = [47, 960]; ok("until there is something new", timers() === 1);
// names are somebody's text
const evil = '<img src=x onerror="a(1)">', it = { ...files("a")[0], author_name: evil, origin: evil, kind: "video", duration: 0 };
ok("a card", !its.dupCell(it).includes("<img src=x") && its.dupCell(it).includes("&lt;img src=x") && its.dupCell(it).includes("▶ видео"), its.dupCell(it));
ok("no size known", its.dupCell({ ...it, w: null }).includes('<b>10</b><small><span data-raw>'), its.dupCell({ ...it, w: null }));
its.openCmp({ items: [it, { ...it, key: "b", h: 0 }, { ...it, key: evil }] });
ok("nor here", page.el["#cmpWhoA"].innerHTML.startsWith("<b>800×600</b> · 10<small>") && page.el["#cmpWhoB"].innerHTML.startsWith("<b>10</b><small>"), page.el["#cmpWhoB"].innerHTML);
for (const id of ["#cmpWhoA", "#cmpWhoB", "#cmpMore"]) ok(id, !/<img src=x|="<img/.test(page.el[id].innerHTML) && page.el[id].innerHTML.length > 50, page.el[id].innerHTML);
// the line stays on the picture; nearer by the wheel, round the mouse
const pic = page.el["#cmpPic"], css = pic.style;
its.cmpLine(130); ok("right", css["--at"] === "100%" && pic.attr["aria-valuenow"] === 100); its.cmpLine(-4); ok("left", css["--at"] === "0%");
its.cmpZoom(2, { clientX: 200, clientY: 100 }); ok("nearer", css["--zoom"] === 2 && css["--spot"] === "25% 25%", css);
its.cmpZoom(99); ok("not too near", its.cmp.zoom === 12); its.cmpZoom(.5); ok("nor away", its.cmp.zoom === 1 && css["--zoom"] === 1);
for (const [w, h, r] of [[1600, 1200, 4 / 3], [700, 7000, .6], [9000, 900, 2.5], [null, null, 1]]) { its.openCmp({ items: [{ ...it, w, h }, it] }); ok("its shape", css["--r"] === r, w, h, css["--r"]); }
"""


@test
def the_page_marks_what_goes():
    """«Повторы» of the page (dupes.js), in Node: what is marked and sent, what
    is asked for by itself, what a lock leaves of it, the two over each other."""
    in_node(PAGE_JS)
