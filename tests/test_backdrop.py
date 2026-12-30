"""The background of one's own (api/backdrop.py, backdrop.js)."""
import json
import os
import shutil

from PIL import Image

import run
from common import (MEDIA, PW, PW2, http, in_node, needs, new_app, picture, raises, run_import,
                    test, wait_for)
from reliquary import media
from reliquary.api import backdrop
from reliquary.server import ApiError

SEEN = ("backdrop_seen", "backdrop_at")


def files_of(app, *sizes):
    """Pictures of these sizes, imported -> (their folder, their keys)."""
    src = os.path.join(os.path.dirname(app.home), "src")
    os.makedirs(src)
    for n, size in enumerate(sizes):
        Image.new("RGB", size, (90, 20 * n, 40)).save(os.path.join(src, f"{n}.png"))
    run_import(app, [src])
    keys = {i["filename"]: i["key"] for i in app.vault.items()}
    return src, [keys[f"{n}.png"] for n in range(len(sizes))]


def put(app, kind="JPEG", **what):
    """-> (the background's blob, its size, how it stands)"""
    s = app.api_backdrop(what)["settings"]
    with app.vault.open_blob(s["backdrop"]) as r:
        im = media.open_image(r.read_all())
    assert im.format == kind
    return s["backdrop"], im.size, tuple(s[k] for k in SEEN)


@test
def the_background_is_a_picture_of_ones_own():
    app = new_app("backdrop")
    src, (wide, tall) = files_of(app, (3600, 2000), (300, 500))
    v = app.vault
    there = lambda blob: os.path.exists(v.blob_path(blob))
    # out of the gallery: no bigger than a screen takes, and seen as the page
    # finds right, whatever was set for the last one
    app.api_settings({"backdrop_seen": 70, "backdrop_at": 0})
    first, (w, h), how = put(app, key=wide)
    assert 0.99 < w * h / backdrop.PX < 1.01 and how == (0, 50), (w, h, how)
    # of the computer, and a tall one: its upper part
    second, size, how = put(app, path=os.path.join(src, "1.png"))
    assert size == (300, 500) and how == (0, 20) and not there(first)
    # what is no picture changes nothing
    note = app.api_record({"text": "no picture"})["item"]["key"]
    with open(os.path.join(src, "torn.png"), "wb") as f:
        f.write(picture()[:60])
    most, backdrop.MOST = backdrop.MOST, 100  # bytes
    try:
        for wrong in ({"path": os.path.join(src, "0.png")}, {"path": os.path.join(src, "torn.png")},
                      {"path": __file__}, {"path": src}, {"path": "nowhere.png"}, {"key": note},
                      {"key": "nope"}):
            assert "фон не сделать" in str(raises(ApiError, app.api_backdrop, wrong)), wrong
    finally:
        backdrop.MOST = most
    raises(ApiError, app.api_backdrop, {"key": [wide]})
    raises(ApiError, app.api_backdrop, {"path": 7})
    # its files are set by nothing else: the last one's is deleted
    app.api_settings({"backdrop": "../settings", "backdrop_video": tall})
    assert v.settings["backdrop"] == second and there(second) and not v.settings["backdrop_video"]
    for name in SEEN:
        for wrong in (-1, 101, "50", None, True):
            raises(ApiError, app.api_settings, {name: wrong})
    # the file is where the vault's others are walked: not now
    app._busy = lambda: "Идёт бэкап"
    for what in ({"key": tall}, {}):
        assert "бэкап" in str(raises(ApiError, app.api_backdrop, what))
    del app._busy
    # nothing behind the words, unless one asks for it
    assert v.settings["backdrop_plates"] is False
    app.api_settings({"backdrop_plates": True})
    assert app.public_settings()["backdrop_plates"] is True
    raises(ApiError, app.api_settings, {"backdrop_plates": "yes"})
    # the theme's again
    assert app.api_backdrop({})["settings"]["backdrop"] == "" and not there(second)


@test
def the_background_is_one_of_the_vaults_files():
    """It lies there encrypted: nobody's to the page without the password, but
    not to what looks for the files that are nobody's."""
    app = new_app("backdropvault")
    _, (one, two) = files_of(app, (400, 300), (300, 200))
    v, drive = app.vault, os.path.join(os.path.dirname(app.home), "usb")
    os.makedirs(drive)
    v.update_settings({"backup_dir": drive})
    app.start()
    code, answer = http(app, "/api/backdrop", {"key": one})
    blob = json.loads(answer)["settings"]["backdrop"]
    assert code == 200 and http(app, "/thumb/" + blob)[1][:2] == b"\xff\xd8"
    app.api_lock(None)
    assert http(app, "/thumb/" + blob)[0] == http(app, "/api/backdrop", {})[0] == 401
    assert blob not in json.dumps(app.api_state(None))
    app.api_unlock({"password": PW})  # sweeps out what nothing points to
    assert v.settings["backdrop"] == blob and http(app, "/thumb/" + blob)[0] == 200
    assert not v.orphans()
    # a backup has it, and is behind when it is another one
    app.api_backup({})
    wait_for(app.backup)
    behind = lambda: (app.api_check({"action": "backup"}), wait_for(app.checker))[1].behind
    assert behind() == 0
    blob = put(app, key=two)[0]
    assert behind() == 1
    # a new key for all the files, this one too
    app.api_password({"old": PW, "new": PW2, "rekey": True})
    assert wait_for(app.rekey).ok and http(app, "/thumb/" + blob)[0] == 200
    app.shutdown()


@test
def a_video_moves_behind_it_all():
    """From its place in the gallery, over a frame of it: that one is left when
    the video goes."""
    needs(shutil.which("ffmpeg"), "ffmpeg")
    app = new_app("backdropvideo")
    app.start()
    run_import(app, [os.path.join(MEDIA, "silent.mp4")])
    _, (still,) = files_of(app, (300, 200))
    (key, blob), = [(i["key"], i["blob"]) for i in app.vault.items() if i["kind"] == "video"]
    moves = lambda: app.public_settings()["backdrop_video"]
    frame, size, _ = put(app, key=key)
    assert size[0] > 100 and moves() == blob and frame != blob
    app.api_delete({"keys": [key]})
    assert moves() == "" and app.public_settings()["backdrop"] == frame
    app.api_trash({"action": "restore", "keys": [key]})
    assert moves() == blob
    put(app, key=still)
    assert moves() == "" and not app.vault.settings["backdrop_video"]
    app.shutdown()


@test
def a_gif_moves_there_too():
    app = new_app("backdropgif")
    src, _ = files_of(app, (30, 20))
    frames = [Image.new("RGB", (40, 60), colour) for colour in ("red", "blue")]
    path = lambda name: os.path.join(src, name)
    frames[0].save(path("moves.gif"), save_all=True, append_images=frames[1:])
    frames[0].save(path("stands.gif"))
    run_import(app, [path("moves.gif")])
    (key,) = [i["key"] for i in app.vault.items() if i["filename"] == "moves.gif"]
    with open(path("moves.gif"), "rb") as f:
        whole = f.read()
    for what in ({"key": key}, {"path": path("moves.gif")}):
        blob, size, how = put(app, "GIF", **what)
        assert app.vault.read_small(blob) == whole and size == (40, 60) and how == (0, 20)
    assert put(app, path=path("stands.gif"))[1] == (40, 60)


@test
def the_window_asks_for_one_picture():
    app, asked = new_app("backdroppick"), []

    class Window:
        def create_file_dialog(self, kind, **how):
            asked.append(how)
            return ("C:\\a.png",) if len(asked) == 1 else None
    api = run.JsApi(app)
    api._window = Window()
    assert api.pick_picture() == ["C:\\a.png"] and api.pick_picture() == []
    assert not asked[0]["allow_multiple"] and "*.png" in asked[0]["file_types"][0]
    assert "*.mp4" not in asked[0]["file_types"][0]
    api.pick_files()
    assert asked[2]["allow_multiple"] and "*.png" in asked[2]["file_types"][0] and "*.mp4" in asked[2]["file_types"][0]


BACKDROP_JS = r"""
const made = {}, el = id => made[id] = made[id] || { cls: new Set(["hidden"]), style: { setProperty() {} }, min: 5, max: 100, value: "",
  classList: { toggle: (c, on) => el(id).cls[on ? "add" : "delete"](c), contains: c => el(id).cls.has(c) }, scrollIntoView() { this.seen = true; }, setPointerCapture() {}, click() { this.onclick(); } };
const cls = new Set(), body = { style: { cssText: "" }, classList: { add: c => cls.add(c), remove: c => cls.delete(c), toggle: (c, on) => cls[on ? "add" : "delete"](c) } };
// a picture of so many grey points of each kind, drawn as 24 x 24
const pics = [], points = (...kinds) => kinds.flatMap(([grey, n]) => Array(n).fill(grey));
class Image { constructor() { pics.push(this); Object.assign(this, { naturalWidth: 1400, naturalHeight: 2100, grey: points([250, 576]) }); }
  decode() { return new Promise((yes, no) => { this.come = yes; this.lost = no; }); } }
class OffscreenCanvas { getContext() { let im; return { drawImage: x => { im = x; }, getImageData: () => ({ data: im.grey.flatMap(g => [g, g, g, 255]) }) }; } }
// the video, and the canvases with its frame: under the buttons of the gallery and of «Повторы»
const v = Object.assign(el("#bdVideo"), { paused: true, waits: new Map(), n: 0, videoWidth: 640, videoHeight: 360, removeAttribute(name) { delete this[name]; }, load() {},
  play() { this.paused = false; return Promise.resolve(); }, pause() { this.paused = true; },
  requestVideoFrameCallback(f) { this.waits.set(++this.n, f); return this.n; }, cancelVideoFrameCallback(n) { this.waits.delete(n); } });
const frame = () => { const [[n, f]] = v.waits; v.waits.delete(n); f(); }, canvas = stuck => ({ stuck, width: 0, height: 0, drawn: 0, getContext() { return { drawImage: () => { this.drawn++; } }; } });
const env = { ground: "rgb(21, 21, 21)", asked: [], log: [], aside: false, focus: true, on: {}, under: [canvas(false), canvas(true)] };
const page = new Function("env", "$", "document", "Image", "OffscreenCanvas", `
  let settings = {}; const getComputedStyle = () => ({ backgroundColor: env.ground });
  const $$ = which => env.under.filter(c => c.stuck || !which.startsWith(".stuck"));
  const addEventListener = (type, f) => { env.on[type] = f; }, forPage = () => !env.busy, oops = e => env.log.push(e);
  const said = what => (...a) => { env.log.push([what, ...a].join(" ")); }, setSelecting = said("selecting"), openView = said("open"), chooseColl = said("go"), aside = () => env.aside, backTo = () => "all";
  const keep = (patch, path) => { env.asked.push([path || "settings", patch]); Object.assign(settings, env.answer || (path ? {} : patch)); return Promise.resolve(); };
  ${cut("function slide(", "\n")}
  ${cut("const rgbOf = ", "\n")}
  ${cut("const backdrop = {", "/* «Аккаунты»: the sites")}
  return { backdrop, showBackdrop, playBackdrop, fairShare, setBackdrop, tryOn, lock: dropBackdrop, set: s => { settings = s; } };`)(env, el, { body, hasFocus: () => env.focus }, Image, OffscreenCanvas);
const { backdrop, fairShare } = page, turn = () => new Promise(r => setImmediate(r));
const css = () => [[...cls].join(), body.style.cssText].join(" | "), shown = id => !el(id).cls.has("hidden");
const own = (blob, seen, at) => `own-bg | --own: url(/thumb/${blob}); --seen: ${seen}%; --at: ${at}%`;
const of = (backdrop, backdrop_seen = 0, backdrop_at = 50) => ({ backdrop, backdrop_seen, backdrop_at });

// how much of it is seen: the brightest places decide under a dark theme, the darkest under a light one, a few points don't
for (const [ground, kinds, want] of [["rgb(21, 21, 21)", [[250, 576]], 39], ["rgb(21, 21, 21)", [[10, 576]], 85], ["rgb(21, 21, 21)", [[21, 576]], 85],
  ["rgb(21, 21, 21)", [[250, 28], [21, 548]], 85], ["rgb(21, 21, 21)", [[250, 29], [21, 547]], 39], ["color(srgb 0.0824 0.0824 0.0824)", [[250, 576]], 39],
  ["rgb(210, 220, 223)", [[10, 576]], 43], ["rgb(210, 220, 223)", [[250, 576]], 85], ["rgb(210, 220, 223)", [[10, 28], [250, 548]], 85], ["rgb(210, 220, 223)", [[10, 29], [250, 547]], 43]]) {
  env.ground = ground; ok("seen", fairShare({ grey: points(...kinds) }) === want, ground, kinds, fairShare({ grey: points(...kinds) }));
}
env.ground = "rgb(21, 21, 21)";
// the vault is opened: no ink while it is on its way, then the picture
page.set(of("aa")); let done = page.showBackdrop();
ok("on its way", css() === "own-bg | " && pics[0].src === "/thumb/aa" && !shown("#bdOff"), css());
pics[0].come(); await done;
ok("there", css() === own("aa", 39, 50) && el("#bdSeen").value === 39 && shown("#bdOff") && shown("#bdHow") && el("#bdPic").tabIndex === 0, css());
page.set({ ...of("aa", 60, 10), backdrop_plates: true }); await page.showBackdrop();
ok("with plates", css() === own("aa", 60, 10).replace("own-bg", "own-bg,plates") && el("#bdPlates").checked === true, css());
page.set(of("aa", 60, 10)); await page.showBackdrop();
ok("as it was set, and not asked for again", css() === own("aa", 60, 10) && el("#bdPlates").checked === false && pics.length === 1, css());
// another one: the last one stays till it is here; two at once: the second, whichever comes first
page.set(of("bb")); done = page.showBackdrop(); ok("the last one still", css() === own("aa", 60, 10), css());
page.set(of("cc")); const third = page.showBackdrop();
pics[2].come(); await third; pics[1].come(); await done;
ok("the one chosen last", css() === own("cc", 39, 50), css());
// a lock leaves nothing of it, and what comes after it is not drawn
backdrop.plates = true; page.tryOn(true); page.lock(); ok("wiped", css() === " | " && !backdrop.im && !shown("#bdOff") && !shown("#tryBar") && el("#bdPic").tabIndex === -1, css());
page.set(of("dd")); done = page.showBackdrop(); page.lock(); pics[3].come(); await done; ok("too late", css() === " | " && !backdrop.im, css());
// lost, none at all, and a program that knows of none: the ink
page.set(of("ee")); done = page.showBackdrop(); pics[4].lost(); await done; ok("lost", css() === " | ", css());
page.set(of("")); await page.showBackdrop(); page.set({}); await page.showBackdrop(); ok("the ink", css() === " | " && pics.length === 5, css());

// a video: a frame of it, till the first of its own is here; the same under the buttons, where tiles go under them
const film = video => { page.set({ ...of("vv"), backdrop_video: video }); return page.showBackdrop(); }, empty = () => env.under.every(c => !c.width);
done = film("m1"); ok("not without its frame", !v.src); pics[5].come(); await done;
ok("its frame", css() === own("vv", 39, 50) && v.src === "/blob/m1" && !v.paused && v.waits.size === 1, css());
frame(); ok("it moves", css() === own("vv", 39, 50).replace("own-bg", "own-bg,own-video") && v.waits.size === 1 && env.under.map(c => [c.width, c.height, c.drawn]).join(" ") === "0,0,0 640,360,1", css(), env.under);
for (const [what, off, on] of [["another window", () => { env.focus = false; env.on.blur(); }, () => { env.focus = true; env.on.focus(); }],
  ["the viewer", () => { el("#lb").cls.delete("hidden"); page.playBackdrop(); }, () => { el("#lb").cls.add("hidden"); page.playBackdrop(); }]]) {
  off(); ok("it stands: " + what, v.paused && cls.has("own-video")); on(); ok("it goes on: " + what, !v.paused); }
await film("m2"); ok("another one, a frame at a time", v.src === "/blob/m2" && v.waits.size === 1 && !cls.has("own-video") && empty()); frame();
await film(""); ok("in the trash: its frame is left", css() === own("vv", 39, 50) && !("src" in v) && v.paused && !v.waits.size && empty(), css());
await film("m1"); frame(); delete v.src; page.lock();  // (wipeUi empties every video of the page first)
ok("wiped, the video too", css() === " | " && v.paused && !v.waits.size && empty(), css());

// choosing: out of the gallery, a click after another till it is enough
env.aside = true; el("#bdGallery").onclick();
ok("in the gallery, not in its trash", env.log.join() === "selecting false,go all,open gallery" && shown("#tryBar") && backdrop.trying, env.log);
env.answer = of("ff"); page.setBackdrop({ key: "k" }); await turn(); pics[6].come(); await turn();
ok("asked", JSON.stringify(env.asked) === '[["/api/backdrop",{"key":"k"}]]' && css() === own("ff", 39, 50) && backdrop.trying, env.asked, css());
const key = name => env.on.keydown({ key: name });
env.log = []; env.busy = true; key("Escape"); ok("something lies on top", !env.log.length); env.busy = false;
key("x"); ok("another key", !env.log.length);
key("Escape"); ok("enough", env.log.join() === "open settings" && el("#bdCard").seen, env.log);
page.tryOn(false); env.log = []; key("Escape"); ok("only while choosing", !env.log.length, env.log);
// how much, which part: at once on the page, kept when it is let go
env.answer = null; env.asked = []; el("#bdSeen").value = "72"; el("#bdSeen").oninput();
ok("moved", css() === own("ff", 72, 50) && !env.asked.length, css());
el("#bdSeen").onchange(); ok("kept", JSON.stringify(env.asked.pop()) === '["settings",{"backdrop_seen":72}]');
// something behind the words, or nothing
el("#bdPlates").checked = true; el("#bdPlates").onchange();
ok("plates", css() === own("ff", 72, 50).replace("own-bg", "own-bg,plates") && JSON.stringify(env.asked.pop()) === '["settings",{"backdrop_plates":true}]', css());
el("#bdPlates").checked = false; el("#bdPlates").onchange(); ok("and none", css() === own("ff", 72, 50) && env.asked.pop()[1].backdrop_plates === false, css());
// 1400 x 2100 in a window of 198 x 126: 171 of its height are out of sight, 17.1 are a tenth of them
const box = Object.assign(el("#bdPic"), { clientWidth: 198, clientHeight: 126 }), drag = (dx, dy) => {
  box.onpointerdown({ currentTarget: box, pointerId: 1, clientX: 50, clientY: 50 }); if (!box.onpointermove) return "still";
  box.onpointermove({ clientX: 50 + dx, clientY: 50 + dy }); box.onlostpointercapture(); return Math.round(backdrop.at * 10) / 10; };
ok("down", drag(40, 17.1) === 40 && css() === own("ff", 72, backdrop.at) && !box.onpointermove, backdrop.at, css());
ok("kept", env.asked.length === 1 && env.asked.pop()[1].backdrop_at === backdrop.at, env.asked);
ok("up, and no farther", drag(0, -34.2) === 60 && drag(0, -900) === 100 && drag(0, 900) === 0, backdrop.at);
Object.assign(backdrop.im, { naturalWidth: 4000, naturalHeight: 1260 }); ok("a wide one goes aside", drag(20.2, 90) === 0 && drag(-20.2, 90) === 10, backdrop.at);
Object.assign(backdrop.im, { naturalWidth: 1980, naturalHeight: 1260 }); ok("all of it is seen", drag(30, 30) === "still");
let taken = 0; const press = key => { env.asked = []; box.onkeydown({ key, preventDefault() { taken++; } }); return Math.round(backdrop.at); };
ok("the arrows", press("ArrowDown") === 15 && press("ArrowLeft") === 10 && taken === 2 && env.asked.length === 1, backdrop.at);
ok("no other key", press("Tab") === 10 && taken === 2 && !env.asked.length);
page.lock(); press("ArrowUp"); ok("nothing to move", drag(0, 9) === "still" && taken === 2 && !env.asked.length);

// a click on a tile, while choosing and at any other time
const did = [], click = new Function("did", "backdrop", `const d = { it: { key: "k" } }, it = d.it, files = [it], gal = { files };
  const setBackdrop = from => did.push(from.key), setSelecting = () => did.push("select"), pickTile = setSelecting, openLb = () => did.push("open");
  ${cut("d.onclick = ev => {", "if (!card")} return () => d.onclick({});`)(did, backdrop);
click(); backdrop.trying = true; click(); ok("a tile", did.join() === "open,k", did);
// who ends the choosing, who draws it, wipes it, stops the video and starts it again
for (const [where, what] of [["function openView(id)", "tryOn(false)"], ["function setSelecting(on)", "if (on) tryOn(false)"], ["function wipeUi()", "dropBackdrop()"],
  ["function enterApp()", "showBackdrop()"], ["function applyTheme(name)", "drawBackdrop()"], ["function openLb(idx, list)", "playBackdrop()"],
  ["function closeLb()", "playBackdrop()"], ["async function refresh()", "playBackdrop()"], [`bar.classList.toggle("stuck"`, "underVideo()"]]) ok("wired", cut(where, "\n}").includes(what), where);
"""


@test
def the_page_shows_the_background_and_wipes_it():
    """backdrop.js, in Node."""
    in_node(BACKDROP_JS)
