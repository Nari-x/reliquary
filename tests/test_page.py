"""The page: its rules, its words, and pieces of its scripts at work in Node."""
import json
import os
import re
import urllib.request

from common import ROOT, http, in_node, new_app, page_code, test
from reliquary.gdl import NotLetIn


@test
def page_runs_only_its_own_scripts():
    app = new_app("csp")
    app.start()
    req = urllib.request.Request(f"http://127.0.0.1:{app.port}/",
                                 headers={"Cookie": f"lv={app.token}"})
    with urllib.request.urlopen(req, timeout=10) as r:
        csp, html = r.headers["Content-Security-Policy"], r.read().decode()
    script = re.search(r"script-src ([^;]+)", csp).group(1)
    assert script.strip() == "'self'", csp
    assert "object-src 'none'" in csp and "frame-ancestors 'none'" in csp
    # so nothing in the page itself may be inline code
    assert not re.search(r"<script(?![^>]*\bsrc=)[^>]*>", html)
    assert not re.search(r"\son[a-z]+\s*=", html) and "javascript:" not in html
    # each of them is there, and none is forgotten
    names = re.findall(r'(?:src|href)="/static/([^"]+)"', html)
    for name in names:
        assert http(app, f"/static/{name}")[0] == 200, name
    there = os.listdir(os.path.join(ROOT, "reliquary", "ui", "static"))
    assert sorted(names) == sorted(n for n in there if n.endswith((".js", ".css")))
    about = json.loads(http(app, "/api/about")[1])
    assert about["version"] and about["parts"][0]["version"]
    assert app.api_state(None)["version"] == about["version"]
    app.shutdown()
    # questions are the app's own (ask()): the browser's say «Сообщение с
    # 127.0.0.1…»
    js = page_code()
    found = re.findall(r"(?<![\w.])(?:confirm|prompt|alert)\((?!\))", js)
    assert not found, found
    # a lock takes the words off the page too, not only the pictures: every
    # box filled by its id is emptied, or says nothing about the vault
    wipe = js[js.index("function wipeUi()"):js.index("let creating = ")]
    assert "[data-html]" in wipe and "#app textarea" in wipe
    assert "gal.place = gal.before = null" in wipe and "wipeDupes()" in wipe
    assert '"#lbMarks"' in wipe and "closeLb()" in wipe
    filled = set(re.findall(r'\$\("(#\w+)"\)\.innerHTML = (?!"")', js))
    left = {b for b in filled if f'"{b}"' not in wipe}
    assert len(filled) > 10 and left <= {
        "#cmpMore",  # wipeDupes(): see the_page_marks_what_goes
        "#lbStage",  # closeLb()
        "#aboutParts", "#accTitle", "#winHint2"}, left
    # nor the browser's player and suggestions (playerBar, tagHints)
    assert not re.search(r"<video[^>]*\scontrols", js + html)
    assert "<datalist" not in js + html


@test
def instant_lock_works_from_a_switch():
    """«Ё» locks at once unless text is being typed: a switch or a slider
    that was just clicked has the focus as well."""
    in_node(r"""
const document = { activeElement: null };
const typing = new Function("document", cut("const isField = ", "// above everything:") + "; return typingText;")(document);
for (const [yes, tagName, type] of [[0, "BODY"], [0, "BUTTON", "submit"], [0, "INPUT", "checkbox"], [0, "INPUT", "range"], [1, "INPUT", "text"],
    [1, "INPUT", "password"], [1, "INPUT", "number"], [1, "TEXTAREA", "textarea"], [1, "SELECT", "select-one"], [1, "DIV", "a record"]]) {
  document.activeElement = { tagName, type, isContentEditable: type === "a record" };
  ok("typing", typing() === !!yes, tagName, type);
}
ok("the lock asks it", app.includes('(!typingText() && e.code === "Backquote")'));
""")


LOCK_JS = r"""
const told = [], page = { told, sleeps: [], wait: [] };
const { lockNow, write } = new Function("page", `
  const { told } = page, state = { unlocked: true }, settings = {}, window = {}, viewTimer = 0, lookTimer = 0, putTyped = () => null, oops = () => told.push("failed");
  const showLock = () => { told.push("off the page"); write(async () => { await new Promise(r => page.wait.push(r)); told.push("the last words"); }); };
  const sleep = ms => new Promise(r => page.sleeps.push([ms, r])), api = async url => { told.push(url); };
  ${cut("let writing = ", "function saveSoon")} ${cut("async function lockNow(", '$("#lockNow").onclick')}
  return { lockNow, write };`)(page);
const soon = async () => { for (let i = 0; i < 20; i++) await null; };
const said = () => told.splice(0).join(" | ");
// the page is empty at once, the vault closes when the words are in it
let done = lockNow(); await soon(); ok("off the page first", said() === "off the page"); page.wait.shift()(); await done;
ok("then the words, then the lock", said() === "the last words | /api/lock");
// a save that hangs doesn't keep it open
done = lockNow(); await soon(); said(); ok("half a second at most", page.sleeps.at(-1)[0] === 500, page.sleeps.at(-1)[0]); page.sleeps.at(-1)[1](); await done;
ok("locked all the same", said() === "/api/lock");
"""


@test
def the_last_words_get_into_the_vault_before_it_closes():
    """A record or a mark left by a lock is saved first: lockNow() of the page."""
    in_node(LOCK_JS)


LANG_JS = r"""
const page = { observers: [] }, RAW = "[data-raw]";
// a piece of the page: its attributes and its text; raw: it is the user's own
const el = (attrs, raw, kids = []) => ({ nodeType: 1, attrs, kids, matches: () => !!raw, closest: () => raw ? {} : null, getAttribute: a => attrs[a] ?? null, setAttribute: (a, v) => { attrs[a] = v; } });
const words = (nodeValue, parentElement) => ({ nodeType: 3, nodeValue, parentElement });
page.document = { body: el({}), documentElement: {}, createTreeWalker: root => { const all = [...root.kids]; return { nextNode: () => all.shift() }; } };
page.window = { LV_EN: { "Заметки": "Notes", "Убрать тег": "Remove the tag", "{} шт.": "{} items", "{} из {}": "{1} of {}" } };
const { tr, t, applyLang } = new Function("page", `
  const { window, document } = page, NodeFilter = {}, MutationObserver = class { constructor(told) { page.told = told; } observe(root, what) { page.what = what; } takeRecords() {} };
  ${cut("const I18N = ", "/* What every part of the page stands on")}
  return { tr, t, applyLang };`)(page);
ok("Russian is as it is written", t("Заметки") === "Заметки"); applyLang("en");
for (const [ru, en] of [["Заметки", "Notes"], ["  Заметки ", "  Notes "], ["Заметки · 5 шт.", "Notes · 5 items"], ["Notes", "Notes"], ["Своё слово", "Своё слово"]]) ok("said in English", tr(ru) === en && t(ru) === en, ru, tr(ru));
// the page changes: its own words are translated, what the user wrote never is
const change = (type, target, more) => page.told([{ type, target, addedNodes: [], ...more }]);
const own = el({}, true), box = el({}), theirs = el({ title: "Заметки", placeholder: "Заметки" }, true), ours = el({ title: "Убрать тег", "aria-label": "Заметки", name: "Заметки" });
change("attributes", theirs); change("attributes", ours);
ok("a title of the user's own", theirs.attrs.title === "Заметки" && theirs.attrs.placeholder === "Заметки", theirs.attrs);
ok("a title", ours.attrs.title === "Remove the tag" && ours.attrs["aria-label"] === "Notes" && ours.attrs.name === "Заметки", ours.attrs);
const [a, b, c, d] = [words("Заметки", own), words("Заметки", box), words("Заметки", own), words("Заметки", box)];
change("characterData", a); change("characterData", b); change("childList", box, { addedNodes: [c, d] });
ok("words", [a, b, c, d].map(n => n.nodeValue).join() === "Заметки,Notes,Заметки,Notes", [a, b, c, d].map(n => n.nodeValue));
const inside = words("Заметки", box), more = el({ title: "Заметки" }); change("childList", box, { addedNodes: [el({ title: "Заметки" }, false, [inside, more]), theirs] });
ok("all that comes with them", inside.nodeValue === "Notes" && more.attrs.title === "Notes" && theirs.attrs.title === "Заметки");
ok("each of them is watched", page.what.attributeFilter.join() === "title,placeholder,label,aria-label");
"""


@test
def what_the_user_wrote_is_never_translated():
    """The translator of the page (lang.js) and the parts it leaves alone."""
    in_node(LANG_JS)


TIP_JS = r"""
const timers = [], on = {}, page = { list: false };  // list: one to choose from is open
const box = { style: {}, shown: false, matches: () => box.shown, showPopover() { box.shown = true; }, hidePopover() { box.shown = false; }, getBoundingClientRect: () => ({ width: 90, height: 30 }) };
const thing = (title, open = false) => ({ title, innerText: "", isConnected: true, matches: () => open, contains(x) { return x === this || x.owner === this; },
  closest(s) { return s === "[title]" && this.title ? this : null; }, removeAttribute() { this.title = ""; }, getBoundingClientRect: () => ({ left: 0, width: 100, top: 10, bottom: 40 }) });
new Function("page", `
  const { box, on } = page, $ = s => s === "#tip" ? box : s === "select:open" && page.list ? {} : null, innerWidth = 900, innerHeight = 700;
  const setTimeout = f => page.timers.push(f), clearTimeout = n => { page.timers[n - 1] = null; };
  const addEventListener = (ev, f) => { on[ev] = f; }, document = { addEventListener, documentElement: { addEventListener } };
  ${cut("function onTop(el)", "function toast(")}
  ${cut("const tip = {", "/* ---------- words and numbers")}`)(Object.assign(page, { box, on, timers }));
const over = target => { on.pointerover({ target }); timers.splice(0).forEach(f => f && f()); return box.shown ? box.textContent : ""; };

const list = thing("What to show"), panel = thing("Site, account", true), star = thing("Favourite"), ground = thing("");
ok("a note", over(star) === "Favourite" && star.title === "", box.textContent);
ok("gone, and the title is back", over(ground) === "" && star.title === "Favourite");
// a list is open: the mouse on its edge is on the button too, and the note would cover the first line
page.list = true; ok("not over a list", over(list) === "", box.textContent);
ok("nor the system's own", list.title === "");
ok("nor for what is beside it", over(star) === "" && list.title === "What to show");
page.list = false; over(ground); ok("closed again", over(list) === "What to show");
ok("not over an open panel", over(panel) === "" && panel.title === "", box.textContent);
over(ground); ok("its title too", panel.title === "Site, account");
"""


@test
def a_hint_never_lies_over_an_open_list():
    """The page's own notes for titles (tip in base.js), in Node."""
    in_node(TIP_JS)


@test
def the_limits_stand_where_the_downloads_are():
    """«Лимиты и расписание» in «Скачать»: its numbers are there, the proxy
    (logins and updates go through it too) stays in the settings."""
    with open(os.path.join(ROOT, "reliquary", "ui", "index.html"), encoding="utf-8") as f:
        html = f.read()
    part = lambda name: re.search(rf'<section[^>]*id="{name}".*?</section>', html, re.S)[0]
    has = lambda name: [i for i in ("maxVideo", "minFree", "autoSync", "autolock", "proxy")
                        if f'id="{i}"' in part(name)]
    assert has("v-sync") == ["maxVideo", "minFree", "autoSync"]
    assert has("v-settings") == ["autolock", "proxy"]
    in_node(r"""
const line = new Function(cut("const limitsLine = ", ";") + "; return limitsLine;")();
for (const [mb, hours, want] of [[0, 0, "Размер видео и таймер"], [50, 0, "Видео до 50 МБ"], [0, 6, "Новое каждые 6 ч"], [50, .5, "До 50 МБ · каждые 0.5 ч"]])
  ok("line", line({ max_video_mb: mb, auto_sync_hours: hours }) === want, mb, hours, line({ max_video_mb: mb, auto_sync_hours: hours }));
""")


SITE_JS = r"""
const site = { id: "twitter", title: "X", color: "red", letter: "X", kinds: ["image"], sources: [{ id: "likes", label: "Лайки" }], qualities: [], post_limits: [] };
const page = { dl: { view: "side", own: new Set(), lists: new Set() } };
const sitePart = new Function("page", `
  const { dl } = page, I18N = { lang: "ru" }, t = String, window = {}, TUNE = "", siteMeta = () => page.site;
  const settings = { sites: { twitter: { kinds: { image: true }, sources: { likes: true } } } };
  ${cut("const glue = ", "function fmtTime")} ${cut("function plural", "/* ---------- drawing")}
  ${cut("const svg = ", "const STAR = ")} ${cut("const accName = ", "/* ---------- questions")}
  ${cut("const loginDead = ", "// under the account's name")} ${cut("const fixButton = ", "function renderAccForm")}
  ${cut("const nAccounts = ", "// how tall the site's videos")} ${cut("// an account: on or off", "const TUNE = ")}
  return sitePart;`)(page);
page.site = site;
const acc = (name, more) => ({ id: name, name, site: "twitter", on: true, own: [], login: { ok: true }, sources: { likes: true }, kinds: { image: true }, ...more });
// what is seen of a site: its tile, its switch, the part it opens, the accounts' rows
const seen = (accs, authors = []) => {
  const html = sitePart(site, accs, authors), text = x => x.replace(/<[^>]*>/g, "").replace(/\s+/g, " ").trim();
  const [tile, body] = html.split('<div class="dbody"'), turn = tile.match(/<input[^>]*data-site-on="twitter" (checked)?/);
  return { html, dim: html.startsWith('<article class="dsec off"'), small: text(tile.match(/<small>.*?<\/small>/)[0]), num: text((tile.match(/<span class="num.*?<\/span>/) || [""])[0]),
    turn: turn ? !!turn[1] : null, who: text(body.match(/<small>.*?<\/small>/)[0]), go: html.includes("data-sync"), rows: (body.match(/class="darow/g) || []).length, switches: (body.match(/data-acc-on/g) || []).length };
};
const is = (what, got, want) => { for (const k in want) ok(what + ": " + k, got[k] === want[k], got[k]); };
const off = { on: false }, author = { on: true };

is("one account", seen([acc("inkfan")]), { dim: false, turn: true, small: "Лайки", who: "inkfan", num: "", go: true, rows: 0 });
is("a name nobody knows", seen([acc("аккаунт X", { nameless: true })]), { who: "1 аккаунт", rows: 0 });
is("a name from the site", seen([acc("<b>x</b>")]), { who: "&lt;b&gt;x&lt;/b&gt;" });
is("switched off", seen([acc("inkfan", off)]), { dim: true, turn: false, small: "Выключен", who: "inkfan", go: false, rows: 0 });
is("but its authors are not", seen([acc("inkfan", off)], [{ on: false }, author]), { dim: true, turn: false, small: "Только авторы" });
is("nor are they on", seen([acc("inkfan", off)], [{ on: false }]), { small: "Выключен" });
is("a login that is over", seen([acc("inkfan", { login: { ok: false, why: "сайт не принял вход" } })]), { turn: true, rows: 1, switches: 0 });
is("a choice of its own", seen([acc("inkfan", { own: ["kinds"] })]), { rows: 1, switches: 0 });
is("two", seen([acc("a"), acc("b")]), { dim: false, turn: true, who: "2 аккаунта", num: "2", rows: 2, switches: 2 });
is("one of two", seen([acc("a", off), acc("b")]), { dim: false, turn: true, small: "Лайки", go: true });
is("none of two", seen([acc("a", off), acc("b", off)]), { dim: true, turn: false, small: "Все выключены", go: false, rows: 2, switches: 2 });
is("only authors", seen([], [author]), { dim: false, turn: null, small: "Только авторы", who: "Только авторы", rows: 0 });
page.dl.view = "list";
is("in the list one", seen([acc("inkfan")]), { small: "inkfan: лайки", turn: true, num: "" });
is("in the list two", seen([acc("a"), acc("b")]), { small: "2 аккаунта: лайки", num: "" });
is("in the list off", seen([acc("inkfan", off)]), { small: "inkfan: лайки", turn: false, dim: true });
ok("translated by itself", sitePart(site, [acc("inkfan")], []).includes("<span>лайки</span></small>"));
is("in the list authors", seen([], [author]), { small: "Только авторы", turn: null });

// its playlists: how many are taken stands beside the sources, the list of them under both
page.dl.view = "side"; site.lists = true;
const list = (id, title, on) => ({ id, title, on }), cats = list("PL1", "<b>Cats", true), later = list("WL", "Позже", false);
const lists = accs => { const html = sitePart(site, accs, []), tile = (html.match(/<button data-lists.*?<\/button>/) || [""])[0];
  return { html, tile: tile.replace(/<[^>]*>/g, ""), on: tile.includes('class="on"'), open: tile.includes('aria-expanded="true"'),
    rows: (html.match(/data-raw>[^<]*<\/label>/g) || []).length, ask: (html.match(/(Взять|Обновить) список/) || [""])[0], small: seen(accs).small }; };
is("nobody has asked", lists([acc("a")]), { tile: "Плейлисты", on: false, open: false, rows: 0, small: "Лайки" });
is("some are taken", lists([acc("a", { lists: [cats, later] }), acc("b", { ...off, lists: [cats] })]), { tile: "Плейлисты: 1", on: true, rows: 0, small: "Лайки, плейлисты: 1" });
ok("nobody's", !sitePart(site, [], [author]).includes("data-lists"));
page.dl.lists.add("twitter");
is("open, not known yet", lists([acc("a")]), { open: true, rows: 0, ask: "Взять список" });
is("open", lists([acc("a", { lists: [cats, later] })]), { rows: 2, ask: "Обновить список" });
const one = lists([acc("a", { lists: [cats] })]).html, two = lists([acc("a", { lists: [cats] }), acc("b", { lists: [cats] })]).html;
ok("a title is text", one.includes(">&lt;b&gt;Cats</label>") && !one.includes("<b>Cats"));
ok("whose they are, when there are several", two.includes('<div class="dlbl" data-raw>a</div>') && !one.includes('<div class="dlbl" data-raw>'));
"""


@test
def a_site_is_switched_beside_its_name():
    """sitePart() of the page, in Node: one account is named on top and needs
    no switch of its own, several have one each under the site's."""
    in_node(SITE_JS)


@test
def a_login_is_over_or_the_site_wants_something():
    """Only the first is helped by logging in again; of the second the page
    tells what the site has said (gdl/logins.py)."""
    in_node(r"""
const page = new Function("esc", "fmtTime", cut("const loginDead = ", "const byWindow") + cut("function loginNote", "function renderAccounts") +
  "return { over: loginOver, word: loginWord, note: loginNote };")(s => String(s).replace(/</g, "&lt;"), () => "today");
const acc = (why, more) => ({ on: true, login: { ok: !why, why, at: 1 }, ...more });
for (const [a, over, word, note] of [
    [acc(OVER), true, "Вход устарел", "Вход устарел · today"],
    [acc(OVER + " (ответ 401)"), true, "Вход устарел", "Вход устарел · today"],
    [acc("Bluesky просит <код>"), false, "Вход не работает", "Bluesky просит &lt;код> · today"],
    [acc(""), false, "Вход не работает", "✓ Вход работает · today"],
    [acc(OVER, { problem: "Нет куки" }), true, "Нет входа", "Нет куки"]])
  ok("said", page.over(a) === over && page.word(a) === word && page.note(a).includes(`>${note}</small>`), a, page.word(a), page.note(a));
""".replace("OVER", json.dumps(NotLetIn.default)))


@test
def a_word_goes_with_its_number_in_both_languages():
    in_node(r"""
const I18N = {}, plural = new Function("I18N", cut("function plural(", "const nFiles") + "return n => plural(n, 'one', 'few', 'many');")(I18N);
const said = lang => { I18N.lang = lang; return [1, 2, 5, 11, 12, 21, 22, 31, 111, 0].map(plural).join(" "); };
ok("Russian", said("ru") === "one few many many many one few one many many", said("ru"));
ok("English", said("en") === "one" + " many".repeat(9), said("en"));
""")


@test
def the_page_explains_what_was_refused():
    in_node(r"""
const box = {}, $ = id => box[id] = box[id] || {}, esc = s => String(s).replace(/</g, "&lt;");
const load = new Function("api", "$", "esc", "hhmm", cut("async function loadNetlog()", '$("#netRefresh")') + "return loadNetlog;");
const rows = how => [["x.com", "окно входа"], ["<b>new", how]].map(([host, how]) => ({ host, how, owner: null, count: 1, last: 1 }));
for (const [hosts, lines, refused] of [[[], 0, false], [rows("сеть"), 3, false], [rows("заблокировано"), 3, true]]) {
  await load(async () => ({ hosts, since: 0 }), $, esc, () => "00:48")();
  const html = box["#netLog"].innerHTML;
  ok("rows", (html.match(/<tr>/g) || []).length === lines, html);
  ok("the note", /туда ничего не ушло/.test(html) === refused, html);
  ok("a name is text", !html.includes("<b>"), html);
}
""")


@test
def settings_go_in_turn_and_a_lock_is_no_news():
    in_node(r"""
const sent = [], said = [], turn = () => new Promise(r => setImmediate(r));
let screens = 0, there = false;  // the lock screen: how often it came up, whether it is there now
const fetch = (path, opt) => new Promise(done => sent.push({ path, body: opt.body && JSON.parse(opt.body),
  answer: (data, status = 200) => done({ ok: status < 400, status, json: async () => data }) }));
const page = new Function("fetch", "toast", "showLock", "$", `
  let locks = 0, settings = null;
  ${cut("async function api(", "const sleep = ")}
  ${cut("function oops(e)", "\n")}
  ${cut("function lockedOut()", "\n")}
  return { api, keep, oops, lock: () => locks++, open: () => opens++, now: () => settings };`)(
  fetch, text => said.push(text), () => { screens++; there = true; }, () => ({ classList: { contains: () => !there } }));
// one after another; the page goes on with what the program made of it
const first = page.keep({ proxy: "socks5://a" }), second = page.keep({ proxy: "" });
await turn();
ok("the second waits", sent.length === 1 && sent[0].body.proxy === "socks5://a");
sent[0].answer({ settings: { proxy: "socks5h://a" } }); await first; await turn();
ok("and goes", sent.length === 2 && sent[1].body.proxy === "" && page.now().proxy === "socks5h://a", page.now());
sent[1].answer({ settings: { proxy: "" } }); await second;
ok("the last word is the last one's", page.now().proxy === "", page.now());
// one that is refused doesn't hold up the next
const wrong = page.keep({ theme: "?" }), right = page.keep({ theme: "jade" });
await turn(); sent[2].answer({ error: "theme" }, 400);
ok("refused", await wrong.catch(e => e.message) === "theme"); await turn();
sent[3].answer({ settings: { theme: "jade" } }); await right;
ok("the next one went", page.now().theme === "jade");
// locked, and another vault opened: an answer from before is not drawn, and what was still waiting is not written there
const late = page.keep({ a: 1 }), waiting = page.keep({ a: 2 });
await turn(); page.lock(); page.open();
sent[4].answer({ settings: { theme: "of the other vault" } }); await late;
ok("not drawn", page.now().theme === "jade");
ok("not written", await waiting.catch(e => e.message) === "locked" && sent.length === 5);
// the vault has locked itself: the lock screen says so, and nothing else does
for (const n of [5, 6]) {
  const asked = page.api("/api/items"); sent[n].answer({ locked: true }, 401);
  page.oops(await asked.catch(e => e));
}
ok("once: a password may be half typed there", screens === 1 && !said.length, screens, said);
page.oops(new Error("HTTP 500")); ok("a real one is told", said.join() === "HTTP 500", said);
""")
