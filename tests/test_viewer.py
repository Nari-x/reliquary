"""The viewer: one file after another, in Node."""
from common import in_node, test

LEAF_JS = r"""
// the page as far as the viewer needs it. A picture is there when the check says so
const made = [];
class El {
  constructor(tagName = "IMG") { Object.assign(this, { tagName, kids: [], times: 0, complete: false, css: {}, on: {}, style: { setProperty: (k, v) => { this.css[k] = v; } }, classList: { add() {}, remove() {} } }); }
  get isConnected() { return !!this.box; }
  get firstElementChild() { return this.kids[0] || null; }
  set src(v) { this.at = v; made.push(this); }
  removeAttribute() { this.at = null; }
  remove() { if (this.box) this.box.kids = this.box.kids.filter(x => x !== this); this.box = null; }
  append(el) { el.remove(); this.kids.push(el); el.box = this; }
  replaceChildren(el) { this.times++; [...this.kids].forEach(x => x.remove()); if (el) this.append(el); }
  replaceWith(el) { if (this.box) this.box.replaceChildren(el); }
  set innerHTML(html) { this.replaceChildren(); }
  addEventListener(ev, f) { this.on[ev] = f; }
}
const stage = new El("DIV"), box = new El("DIV"), timers = [];
const files = [...Array(14)].map((_, i) => ({ key: "k" + i, kind: "image", ext: "jpg", blob: "b" + i, thumb: "t" + i, w: 3000, h: 2000 }));
const left = [];  // what the records and the notes were told
const { openLb, stepLb, closeLb, leaveLb, openPicture, renderLb, ahead, at } = new Function("page", `
  const { Image, stage, box, files, timers } = page, gal = { files, items: [], done: true }, document = { createElement: () => new Image("VIDEO") };
  const other = { classList: { add() {}, remove() {}, contains: () => false } }, $ = id => ({ "#lbStage": stage, "#lbAhead": box })[id] || other;
  const pics = { kept: new Map([["t5", "data:t5"]]) }, setTimeout = f => timers.push(f), clearTimeout = n => { timers[n - 1] = null; }, esc = x => x, t = x => x, loadMore = () => {};
  let idleTimer = 0, fullBusy = false, sheet = null; const inDupes = () => false, writing = Promise.resolve();
  const sheetOf = it => { sheet = { it, lines: it.text.split("\\n"), box: { scrollTop: 0 } }; return new Image("DIV"); };
  const leaveSheet = () => { if (sheet) page.left.push(sheet.it.key); sheet = null; }, afterWords = () => page.left.push("closed");
  const [lbVideo, isFull, fullOff, rememberPlace, wirePlayer, zoomReset, zoomApply, drawButtons, drawWords, renderMine, drawPost, lbNav, playBackdrop, pinFor] = Array(14).fill(() => {});
  ${cut("let lbIndex = -1", "function lbNav()")}
  ${cut("const isRec = ", "function drawButtons(")}
  ${cut("const KINDS = ", "// words -> runs")} ${cut("function openPicture(", "// a cross in the corner")}
  return { openLb, stepLb, closeLb, leaveLb, openPicture: (key, top) => { sheet.box.scrollTop = top; openPicture(key); }, renderLb, ahead, at: () => [cur(), lbList, sheet] };`)({ Image: El, stage, box, files, timers, left });
const soon = async () => { for (let i = 0; i < 12; i++) await null; };
const asked = () => made.splice(0).map(im => im.at).join(" ");
const shown = () => stage.firstElementChild && stage.firstElementChild.at;
const waiting = () => box.kids.map(im => im.at.slice(6)).sort().join();
const come = async (n, how = "onload") => { const im = ahead.get("b" + n); im.complete = true; im[how](); await soon(); };

openLb(5, files);
ok("its preview first, in its room", shown() === "data:t5" && stage.firstElementChild.css["--w"] === "3000px" && stage.firstElementChild.css["--r"] === 1.5, shown(), stage.firstElementChild.css);
ok("nothing else is asked for before it is there", asked() === "/blob/b5 data:t5");
await come(5); ok("then itself, and the next one", shown() === "/blob/b5" && asked() === "/blob/b6", shown());
const drawn = stage.times; renderLb(); ok("a star, a tag: it stays as it is", stage.times === drawn);
await come(6); await come(7); ok("one more, and the one before", asked() === "/blob/b7 /blob/b4", [...ahead.keys()]);
await come(4); ok("they are drawn, out of sight", waiting() === "b4,b6,b7" && box.kids.every(im => im.decoding === "async"), waiting());
// onwards: at once, with no preview; the one left waits as it was before the zoom
const four = ahead.get("b4"); stage.firstElementChild.style.transform = "scale(3)"; stepLb(1);
ok("at once", shown() === "/blob/b6" && stage.firstElementChild.decoding === "sync", shown());
await soon(); ok("one is let go, one more is asked for", four.at === null && waiting() === "b5,b7" && asked() === "/blob/b8", waiting());
ok("not zoomed", ahead.get("b5").style.transform === "");
await come(8); stepLb(-1); await soon();
ok("back", shown() === "/blob/b5" && asked() === "/blob/b4", shown(), [...ahead.keys()]);
await come(4); ok("two of the ones before", asked() === "/blob/b3" && [...ahead.keys()].join() === "b5,b6,b4,b3", [...ahead.keys()]);
// faster than they come: what was passed neither appears nor brings its neighbours
stepLb(-1); stepLb(-1); ok("a preview is asked for if it isn't kept", shown() === "/thumb/t3" && asked() === "/thumb/t3", shown());
const late = ahead.get("b3"); stepLb(-1); asked(); late.onload(); await soon();
ok("passed", shown() === "/thumb/t2" && asked() === "", shown());
// a broken one is shown as it is, those around it come all the same
await come(2, "onerror"); ok("broken", shown() === "/blob/b2" && asked() === "/blob/b1", shown());
// closed: nothing is kept
const kept = [...ahead.values()]; closeLb(); await soon();
ok("let go", ahead.size === 0 && !box.kids.length && kept.every(im => im.at === null) && !shown() && asked() === "", shown());
// the arrow is held down: previews run by, a video's too, and nothing is read for them
files[8].kind = "video"; openLb(5, files); await come(5); ok("opened anew: onwards", asked().endsWith(" /blob/b6"));
for (const n of [6, 7, 8, 9]) {
  stepLb(1, true); await soon();
  ok("runs by", shown() === "/thumb/t" + n && stage.firstElementChild.tagName === "IMG" && stage.firstElementChild.css["--r"] === 1.5, n, shown());
}
ok("only previews", asked() === "/thumb/t6 /thumb/t7 /thumb/t8 /thumb/t9", [...ahead.keys()]);
const last = stage.firstElementChild, rest = timers.filter(f => f); ok("one is waited for", rest.length === 1, rest.length);
rest[0](); await soon(); ok("let go: the same preview, and the file is read", stage.firstElementChild === last && asked() === "/blob/b9", shown());
await come(9); ok("and shown", shown() === "/blob/b9" && asked() === "/blob/b10", shown());
closeLb(); asked();
// a video takes its room at once too; a .gif next to it is read, and doesn't play yet
Object.assign(files[9], { kind: "video", w: 0, h: 0 }); files[10].ext = "gif"; openLb(9, files); await soon();
const v = stage.firstElementChild;
ok("a video", v.tagName === "VIDEO" && v.at === "/blob/b9" && v.poster === "/thumb/t9" && !v.css["--w"] && asked() === "/blob/b9 /blob/b10", v.css);
Object.assign(v, { videoWidth: 640, videoHeight: 320 }); v.on.loadedmetadata();
ok("its size, once it is known", v.css["--w"] === "640px" && v.css["--r"] === 2, v.css);
await come(10); ok("a .gif", asked() === "/blob/b11" && waiting() === "", waiting());
// the next one is the same file: it isn't taken from the screen
files[1].blob = "b0"; openLb(0, files); await come(0); ok("the same file", shown() === "/blob/b0" && waiting() === "", shown(), waiting());
// nothing to show in its place, or no telling how large: the picture itself
files[12].thumb = null; files[13].w = 0;
for (const n of [12, 13]) { openLb(n, files); ok("no preview", shown() === "/blob/b" + n, n, shown()); }
// a record: what is written is kept when it is left, and closing waits for that
closeLb(); await soon(); left.length = 0;
const pic = files[3], other = { ...files[4], key: "elsewhere" };  // one is in the gallery, too
const rec = { key: "nt:1:1", kind: "text", text: "a\n![tw:k3:1]\n![tw:gone:1]\n![tw:else:1]", pics: { "tw:k3:1": { ...pic, key: "tw:k3:1" }, "tw:else:1": other } };
Object.assign(pic, { key: "tw:k3:1" }); files[7] = rec; openLb(7, files);
ok("its page", stage.firstElementChild.tagName === "DIV" && at()[2].it === rec); stepLb(1); ok("left", left.join() === "nt:1:1", left);
// its pictures as large as they go: those that are there, with the gallery's own; the way out leads back
stepLb(-1); left.length = 0; openPicture("tw:else:1", 120);
ok("its pictures", at()[0] === other && at()[1].length === 2 && at()[1][0] === pic && left.join() === "nt:1:1", at()[1], left);
leaveLb(); ok("back in the record, where it was", at()[0] === rec && at()[1] === files && at()[2].box.scrollTop === 120, at()[2]);
leaveLb(); await soon(); ok("and out", !at()[0] && !shown() && left.join() === "nt:1:1,nt:1:1,closed", left);
openLb(7, files); openPicture("tw:k3:1", 0); closeLb(); openLb(2, files); leaveLb(); ok("closed from a picture: the next one doesn't lead there", !at()[0], at()[0]);
"""


@test
def leafing_through_the_viewer_waits_for_nothing():
    """The pictures around the open one are read and drawn ahead: firstLook()
    and lookAhead() of the page, in Node."""
    in_node(LEAF_JS)


KEYS_JS = r"""
// a field that is left by its own Esc has lost the focus before the viewer hears of the key
const log = [], body = { tagName: "BODY" };
const press = new Function("page", `
  const { log, document } = page, $ = id => ({ classList: { contains: () => false }, click: () => log.push(id) }), pin = { on: false };
  const [asking, lbVideo, isFull, zoomAt, zoomReset] = Array(5).fill(() => {}), cur = () => ({}), leaveLb = () => log.push("out"), stepLb = d => log.push(d), fullBusy = false;
  ${cut("const isField = ", "const typingText")}
  const heard = e => { ${cut('if ($("#lb").classList.contains("hidden") || asking()) return;', 'else if (e.key === "0") zoomReset()')} };
  return (target, key, code) => { heard({ target, key, code, preventDefault() {} }); return log.splice(0).join(); };`)({ log, document: { activeElement: body } });
for (const field of [{ tagName: "TEXTAREA" }, { tagName: "INPUT" }, { tagName: "DIV", isContentEditable: true }])
  ok("a key in a field is its own", !press(field, "Escape") && !press(field, "f", "KeyF") && !press(field, "ArrowRight"), field);
ok("beside it they are the viewer's", press(body, "Escape") === "out" && press(body, "f", "KeyF") === "#lbFav" && press(body, "ArrowRight") === "1");
"""


@test
def esc_leaves_the_words_first():
    in_node(KEYS_JS)
