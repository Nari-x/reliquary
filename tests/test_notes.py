"""The user's own words: tags and notes on files, marks on a spot of a picture or
a moment of a video, text records with pictures of the gallery in them."""
import json
import os
import time
import zipfile
from unittest.mock import patch

from common import PW, fake_items, in_node, new_app, raises, test, tmp
from reliquary.api.files import MAX_MARK, MAX_MARKS
from reliquary.api.records import MAX_RECORD, name_of
from reliquary.server import ApiError


@test
def own_tags_and_notes():
    app = new_app("notes")
    fake_items(app.vault, [(f"tw:{n}:1", "twitter", "a", "a1", "likes", None)
                           for n in range(1, 4)])
    note = lambda **b: app.api_note(b)
    assert note(keys=["tw:1:1"], note="  красивый фон  ", tags=["Фон", "фон", "a, b", "x" * 99])["done"] == 1
    one = app.vault.item("tw:1:1")
    assert one["note"] == "красивый фон" and one["my_tags"] == ["Фон", "a b", "x" * 60]
    # several files: tags are added and dropped, notes stay
    assert note(keys=["tw:1:1", "tw:2:1", "tw:3:1"], add=["цвет"], remove=["фон"])["done"] == 3
    assert app.vault.item("tw:1:1")["my_tags"] == ["a b", "x" * 60, "цвет"]
    assert app.vault.item("tw:1:1")["note"] == "красивый фон"
    assert note(keys=["tw:2:1"], add=["Цвет"])["done"] == 0            # already there
    # the search finds both, and the tags are offered in the input
    found = lambda text: sorted(i["key"] for i in app.api_items({"q": text})["items"])
    assert found("фон") == ["tw:1:1"] and found("цвет") == ["tw:1:1", "tw:2:1", "tw:3:1"]
    assert app.api_items({})["my_tags"][0] == "цвет"
    note(keys=["tw:1:1"], note="", tags=[])                           # cleared: the fields go
    assert "note" not in app.vault.item("tw:1:1") and "my_tags" not in app.vault.item("tw:1:1")
    raises(ApiError, note, keys=["tw:1:1", "tw:2:1"], note="one note for two")
    raises(ApiError, note, keys=["tw:1:1"], note="x" * 5001)
    raises(ApiError, note, keys=["tw:1:1"], tags="not a list")
    raises(ApiError, note, keys=[], add=["x"])
    # it survives a lock
    note(keys=["tw:3:1"], note="запомни")
    app.api_lock(None); app.api_unlock({"password": PW})
    assert app.vault.item("tw:3:1")["note"] == "запомни"


@test
def marks_on_a_spot_or_a_moment():
    app = new_app("marks")
    fake_items(app.vault, [("tw:1:1", "twitter", "sumi", "a1", "likes", None), ("tw:2:1", "twitter", "b", "a1", "likes", None)])
    mark = lambda *marks, keys=("tw:1:1",): app.api_note({"keys": list(keys), "marks": list(marks)})
    marks = lambda: app.vault.item("tw:1:1").get("marks")
    assert mark({"x": 0.123456, "y": 1, "text": " красивый свет "}, {"x": 0, "y": 0.5, "text": "  "})["done"] == 1
    assert marks() == [{"x": 0.1235, "y": 1, "text": "красивый свет"}]          # the empty one isn't kept
    assert mark({"t": 42.5, "text": "смена сцены", "more": "of somebody's"})["done"] == 1
    assert marks() == [{"t": 42.5, "text": "смена сцены"}]
    # a note leaves them alone, and they are found by the search
    app.api_note({"keys": ["tw:1:1"], "note": "весь ролик"})
    assert marks() and [i["key"] for i in app.api_items({"q": "сцены"})["items"]] == ["tw:1:1"]
    for wrong in ({"x": 1.2, "y": 0, "text": "a"}, {"x": 0.5, "text": "a"}, {"x": True, "y": 0, "text": "a"}, {"t": -1, "text": "a"},
                  {"t": "4", "text": "a"}, {"x": 0, "y": 0}, {"x": 0, "y": 0, "text": 5}, "text", None, {"text": "nowhere"},
                  {"t": float("nan"), "text": "a"}, {"t": 1, "text": "a" * (MAX_MARK + 1)}):
        raises(ApiError, mark, wrong)
    raises(ApiError, app.api_note, {"keys": ["tw:1:1"], "marks": "none"})
    assert f"Больше {MAX_MARKS} отметок" in str(raises(ApiError, mark, *[{"t": 1, "text": "a"}] * (MAX_MARKS + 1)))
    raises(ApiError, mark, {"t": 1, "text": "a"}, keys=("tw:1:1", "tw:2:1"))    # of one file, like the note
    assert marks() == [{"t": 42.5, "text": "смена сцены"}]
    # out of the vault with the file
    app.vault.update_settings({"export_dir": os.path.join(tmp, "marks-export")})
    app.vault.update_items(["tw:1:1"], blob=app.vault.put_bytes(b"a video"))
    mark({"t": 72.5, "text": "смена сцены"}, {"x": 0.25, "y": 0.5, "text": "свет"})
    name = app.api_export({"keys": ["tw:1:1"], "zip": True})
    with zipfile.ZipFile(os.path.join(name["dir"], name["file"])) as z:
        assert json.loads(z.read("info.json"))[0]["marks"] == ["1:12 смена сцены", "свет (25%, 50%)"]
    app.api_lock(None); app.api_unlock({"password": PW})
    assert len(marks()) == 2
    mark()
    assert marks() is None


@test
def words_of_ones_own_have_a_place():
    """«Заметки» in the column: files with a note or a mark and all records,
    what was written last on top."""
    app = new_app("notes-place")
    fake_items(app.vault, [(f"tw:{post}:{n}", "twitter", "a", "a1", "likes", None) for post in (1, 2) for n in (1, 2)])
    keys = lambda **q: [i["key"] for i in app.api_items({"coll": "notes", **q})["items"]]
    note = lambda key, **what: app.api_note({"keys": [key], **what})
    assert keys() == [] and app.stats()["notes"] == 0
    clock = iter(range(2_000_000_000, 2_000_001_000))
    with patch.object(time, "time", lambda: next(clock)):
        note("tw:2:2", note="первая"); note("tw:1:1", marks=[{"x": 0, "y": 0, "text": "вторая"}])
        record = app.api_record({"text": "третья"})["item"]["key"]
        note("tw:2:1", note="четвёртая")
        assert keys() == ["tw:2:1", record, "tw:1:1", "tw:2:2"], keys()         # each by itself, no album of two
        note("tw:2:2", tags=["тег"])                                            # a tag is no word of the note
        note("tw:1:1", note="снова")
        app.api_record({"key": record, "text": "третья, исправлена"})
        assert keys() == [record, "tw:1:1", "tw:2:1", "tw:2:2"], keys()
        assert app.stats()["notes"] == 4 and keys(q="исправлена") == [record]
        assert keys(sort="date") != keys() or keys(kind="text") == [record]
        note("tw:2:1", note=""); note("tw:1:1", note="", marks=[])
        assert keys() == [record, "tw:2:2"] and app.stats()["notes"] == 2
        assert "noted" not in app.vault.item("tw:2:1")
    # one written before the time was kept stands where its file came
    app.vault.update_items(["tw:1:2"], note="старая")
    assert keys() == [record, "tw:2:2", "tw:1:2"]
    app.api_delete({"keys": ["tw:2:2"]})
    assert keys() == [record, "tw:1:2"] and app.stats()["notes"] == 2


@test
def a_record_with_pictures_in_it():
    app = new_app("record-pictures")
    fake_items(app.vault, [("tw:1:1", "twitter", "sumi", "a1", "likes", None), ("tw:2:1", "twitter", "b", "a1", "likes", None)])
    for n in "12":
        app.vault.update_items([f"tw:{n}:1"], post_id=n, ext="jpg")
    write = lambda text, **more: app.api_record({"text": text, **more})["item"]
    lines = "![tw:1:1]\n# **Лис** Кицунэ\n- рыжий\n[x] нарисовать\n![tw:2:1]\n![tw:9:1]\nв строке ![tw:2:1] нет"
    one = write(lines)
    assert one["text"] == lines and one["filename"] == "Лис Кицунэ.txt"
    assert list(one["pics"]) == ["tw:1:1", "tw:2:1"] and one["pics"]["tw:1:1"]["author"] == "sumi"
    tile = app.api_items({"kind": "text"})["items"][0]
    assert list(tile["pics"]) == ["tw:1:1", "tw:2:1"] and "pics" not in app.vault.item(one["key"])
    # a record in a record (nothing on the page writes one) goes no deeper
    assert write(f"в себе самой\n![{one['key']}]", key=one["key"])["pics"] == {}
    write(lines, key=one["key"])
    # outside a key says nothing: the name the picture goes out under does
    app.vault.update_settings({"export_dir": os.path.join(tmp, "record-export")})
    for _ in range(2):  # the same record twice is one file
        out = app.api_export({"keys": [one["key"]]})
        assert (out["done"], out["failed"]) == (1, []) and os.listdir(os.path.join(out["dir"], "notes")) == ["Лис Кицунэ.txt"]
    with open(os.path.join(out["dir"], "notes", "Лис Кицунэ.txt"), encoding="utf-8") as f:
        text = f.read()
    assert text == lines.replace("\n![tw:2:1]\n", "\ntwitter/b/2_1.jpg\n").replace("![tw:1:1]", "twitter/sumi/1_1.jpg"), text
    # a deleted picture is only missing there
    app.api_delete({"keys": ["tw:1:1"]})
    assert list(app.api_items({"kind": "text"})["items"][0]["pics"]) == ["tw:2:1"]
    # named after what is written, not after the marks
    for text, name in (("- пункт", "пункт"), ("[ ] сделать", "сделать"), ("#тег и слова", "#тег и слова"), ("\n\n  **а**б ", "аб"),
                       ("a/b: c", "a_b_ c"), ("# \n[x] \nтретья", "третья")):
        assert name_of(text) == name, (text, name_of(text))
    assert name_of("![tw:1:1]")[:2] == "20"                                     # no words in it: the day


@test
def links_in_a_record_open():
    app = new_app("record-links")
    text = "смотри https://example.com/a?b=1&c=(2) и http://old.example/x"
    key = app.api_record({"text": text})["item"]["key"]
    opened = []
    with patch("webbrowser.open", opened.append):
        for url in ("https://example.com/a?b=1&c=(2)", "http://old.example/x"):
            app.api_open({"url": url})
        assert len(opened) == 2
        app.api_record({"text": 'file:///c:/x https://quote.example/"--flag https://two.example/a\\b'})
        for url in ("https://example.com/other", "http://x.com/a", "file:///c:/x", 'https://quote.example/"--flag',
                    "https://two.example/a\\b", "https://quote.example/ --flag"):
            raises(ApiError, app.api_open, {"url": url})
        app.api_delete({"keys": [key]})  # in the trash it is still read
        app.api_open({"url": "http://old.example/x"})
        assert len(opened) == 3


@test
def text_records_live_among_the_files():
    app = new_app("records")
    cid = app.api_collections({"action": "create", "name": "Персонаж"})["id"]
    fake_items(app.vault, [("tw:1:1", "twitter", "a", "a1", "likes", None)])
    rec = lambda **b: app.api_record(b)
    one = rec(text="Лис Кицунэ\r\nрыжий, девять хвостов\n\n", coll=cid)["item"]
    key = one["key"]
    assert key.startswith("nt:") and one["kind"] == "text" and one["site"] == "note"
    assert one["text"] == "Лис Кицунэ\nрыжий, девять хвостов"
    assert one["filename"] == "Лис Кицунэ.txt"
    with app.vault.open_blob(one["blob"]) as r:
        assert r.read_all().decode("utf-8") == one["text"]       # encrypted .txt
    assert app.vault.collections()[cid]["keys"] == [key]
    # a tile on top of the gallery, found by the search, not a "like"
    assert app.api_items({})["items"][0]["key"] == key
    assert [i["key"] for i in app.api_items({"q": "хвостов"})["items"]] == [key]
    assert [i["key"] for i in app.api_items({"coll": "likes"})["items"]] == ["tw:1:1"]
    # written here, not downloaded: not in the history of downloads
    assert sum(r["present"] for r in app.api_history(None)["runs"]) == 1
    # rewriting: a new blob, the old one leaves the disk
    old_blob = one["blob"]
    two = rec(key=key, text="Лис Кицунэ\nрыжий, девять хвостов, любит тофу")["item"]
    assert two["blob"] != old_blob and not os.path.exists(app.vault.blob_path(old_blob))
    assert [i["key"] for i in app.api_items({"q": "тофу"})["items"]] == [key]
    raises(ApiError, rec, text="   \n ")                         # nothing to keep
    raises(ApiError, rec, text="x" * (MAX_RECORD + 1))
    raises(ApiError, rec, key="tw:1:1", text="not a record")     # only records
    raises(ApiError, rec, text="x", coll="nope")
    # export: one "notes" folder, the text as it is
    out = os.path.join(tmp, "records-export")
    app.vault.update_settings({"export_dir": out})
    assert app.api_export({"keys": [key]})["done"] == 1
    with open(os.path.join(out, "notes", "Лис Кицунэ.txt"), encoding="utf-8") as f:
        assert f.read() == two["text"]
    # into the trash and back, and it survives a lock
    app.api_delete({"keys": [key]})
    assert not app.api_items({"q": "тофу"})["items"]
    app.vault.restore_items([key])
    app.api_lock(None); app.api_unlock({"password": PW})
    assert app.vault.item(key)["text"].endswith("тофу")


TEXT_JS = r"""
const { lineOf, runsOf, seenIn, saidIn, linksIn, typeOver, erase, newLine, markLines, boldBetween, boldAt, tick, textBetween, textOf } = new Function(`
  ${cut("const KINDS = ", "/* ---------- how it looks")}
  ${cut("const endOf = (lines", "/* The editor of a record")}
  return { lineOf, runsOf, seenIn, saidIn, linksIn, typeOver, erase, newLine, markLines, boldBetween, boldAt, tick, textBetween, textOf };`)();
const P = (line, at) => ({ line, at });
// what a line is made of
for (const [src, mark, words, seen] of [
  ["text", "", "text", "text"], ["# a **b** c", "# ", "a **b** c", "a b c"], ["- x", "- ", "x", "x"], ["[x] done", "[x] ", "done", "done"],
  ["#no", "", "#no", "#no"], ["-5 degrees", "", "-5 degrees", "-5 degrees"], ["[y] a", "", "[y] a", "[y] a"], ["", "", "", ""], ["# ", "# ", "", ""],
  ["a ** b", "", "a ** b", "a ** b"], ["**** a", "", "**** a", "**** a"], ["![tw:12:1] and", "", "![tw:12:1] and", "![tw:12:1] and"]])
  ok("a line", lineOf(src).mark === mark && lineOf(src).words === words && seenIn(src) === seen, src, lineOf(src), seenIn(src));
ok("a picture", lineOf("![tw:a:b:12]").key === "tw:a:b:12" && seenIn("![tw:1:1]").length === 1 && !lineOf("![TW:1:1]").key);
ok("links", JSON.stringify(linksIn("see https://x.com/a_(b), or http://y.org/c?d=1&e=2. (https://z.io/q)").filter(p => p.url).map(p => p.url))
  === '["https://x.com/a_(b)","http://y.org/c?d=1&e=2","https://z.io/q"]', linksIn("see https://x.com/a_(b), or http://y.org/c?d=1&e=2. (https://z.io/q)"));
ok("all of the text is there", linksIn("a https://x.com/a. b").map(p => p.text).join("") === "a https://x.com/a. b" && !linksIn("https://").some(p => p.url));
ok("for a card", JSON.stringify(saidIn("![tw:1:1]\n\n# Name **b**\nSo.\n- one\n[x] two")) === '["Name b","So. one · two"]' && saidIn("").join() === ",", saidIn("![tw:1:1]\n\n# Name **b**\nSo.\n- one\n[x] two"));

// any place, any text: the letters around it stay, and the caret is after what was typed
let seed = 7; const rnd = n => (seed = seed * 16807 % 2147483647) % n, one = list => list[rnd(list.length)];
const MARKS = ["", "", "# ", "- ", "[ ] ", "[x] "], WORDS = ["", "a", "bc d", "**e**", "f **gh** i", "**j** **kl**", " m "];
const doc = () => Array.from({ length: 1 + rnd(5) }, () => one(MARKS) + one(WORDS) + one(WORDS));
const seen = lines => lines.map(seenIn).join("\n");
const bold = lines => lines.map(src => runsOf(lineOf(src).words).map(r => (r.bold ? "1" : "0").repeat(r.text.length)).join("")).join("\n");
const offset = (lines, p) => lines.slice(0, p.line).reduce((n, src) => n + seenIn(src).length + 1, p.at);
const place = lines => { const line = rnd(lines.length); return P(line, rnd(seenIn(lines[line]).length + 1)); };
for (let i = 0; i < 20000; i++) {
  const was = doc(), lines = [...was], text = one(["", "", "Z", "Z Y", "Z\nY", "\n", "Z\n\nY\n"]);
  let [a, b] = [place(was), place(was)];
  if (offset(was, a) > offset(was, b)) [a, b] = [b, a];
  if (!text && a.line === b.line && a.at === b.at) continue;
  const [from, to] = [offset(was, a), offset(was, b)], v = seen(was), at = typeOver(lines, a, b, text);
  // (whole lines, up to the start of the next: the words come in their place, on a line of their own)
  const whole = !a.at && !b.at && b.line > a.line && text, want = v.slice(0, from) + text + (whole ? "\n" : "") + v.slice(to);
  ok("typed", seen(lines) === want, was, a, b, text, lines);
  ok("the caret", offset(lines, at) === from + text.length && at.at <= seenIn(lines[at.line]).length, was, a, b, text, lines, at);
}
for (let i = 0; i < 5000; i++) {
  const was = doc(), lines = [...was];
  let [a, b] = [place(was), place(was)];
  if (offset(was, a) > offset(was, b)) [a, b] = [b, a];
  const [from, to] = [offset(was, a), offset(was, b)], v = bold(was), part = v.slice(from, to).replace(/\n/g, "");
  if (from === to) continue;
  const copy = textBetween(was, a, b); boldBetween(lines, a, b);
  const now = v.slice(from, to).replace(/[01]/g, /0/.test(part) ? "1" : "0");
  ok("bold", seen(lines) === seen(was) && bold(lines) === v.slice(0, from) + now + v.slice(to), was, a, b, lines);
  ok("copied", seen(copy.split("\n")) === seen(was).slice(from, to), was, a, b, copy);
  markLines(lines, a, b, one(["# ", "- ", "[ ] "])); ok("the letters stay", seen(lines) === seen(was), was, a, b, lines);
  // taken out and put back it is the same text, letter for letter
  const back = [...was], at = erase(back, a, b); typeOver(back, at, at, copy);
  ok("cut and pasted", seen(back) === seen(was) && bold(back) === bold(was), was, a, b, copy, back);
}
const does = (how, lines, a, b, ...more) => { const to = [how(lines, a, b, ...more)].flat()[0]; return lines.join("|") + " @" + to.line + ":" + to.at; };
for (const [name, got, want] of [
  // Enter: a list goes on, an empty point ends it, a heading is one line
  ["a point", does(newLine, ["- abc"], P(0, 3), P(0, 3)), "- abc|-  @1:0"], ["in the middle", does(newLine, ["[x] abc"], P(0, 1), P(0, 1)), "[x] a|[ ] bc @1:0"],
  ["an empty one", does(newLine, ["- a", "- "], P(1, 0), P(1, 0)), "- a| @1:0"], ["a heading", does(newLine, ["# abc"], P(0, 3), P(0, 3)), "# abc| @1:0"],
  ["before a line", does(newLine, ["# abc"], P(0, 0), P(0, 0)), "|# abc @1:0"], ["before a point", does(newLine, ["- abc"], P(0, 0), P(0, 0)), "- |- abc @1:0"],
  ["all of it", does(erase, ["# a", "- b"], P(0, 0), P(1, 1)), " @0:0"], ["a whole heading", does(erase, ["# a", "b"], P(0, 0), P(0, 1)), "# |b @0:0"],
  ["over what is chosen", does(newLine, ["- abcd"], P(0, 1), P(0, 3)), "- a|- d @1:0"],
  // pictures keep a line of their own
  ["before a picture", does(typeOver, ["![tw:1:1]"], P(0, 0), P(0, 0), "a"), "a|![tw:1:1] @0:1"], ["after it", does(typeOver, ["![tw:1:1]"], P(0, 1), P(0, 1), "a"), "![tw:1:1]|a @1:1"],
  ["instead of it", does(typeOver, ["![tw:1:1]", ""], P(0, 0), P(0, 1), "a"), "a| @0:1"], ["taken out", does(erase, ["a", "![tw:1:1]", "b"], P(1, 0), P(1, 1)), "a||b @1:0"],
  ["joined over it", does(erase, ["ab", "![tw:1:1]", "cd"], P(0, 1), P(2, 1)), "ad @0:1"], ["Backspace after it", does(erase, ["![tw:1:1]", "b"], P(0, 1), P(1, 0)), "![tw:1:1]|b @0:1"],
  // what is pasted at the start of a line brings its look along
  ["pasted", does(typeOver, [""], P(0, 0), P(0, 0), "# a\n- b\n![tw:1:1]\nc"), "# a|- b|![tw:1:1]|c @3:1"], ["into a point", does(typeOver, ["- "], P(0, 0), P(0, 0), "[ ] a\n[x] b"), "[ ] a|[x] b @1:1"],
  ["into words", does(typeOver, ["ab"], P(0, 1), P(0, 1), "[x] c"), "a[x] cb @0:6"],
  ["marks by hand", does(typeOver, ["-a"], P(0, 1), P(0, 1), " "), "- a @0:0"], ["bold by hand", does(typeOver, ["**ab*"], P(0, 5), P(0, 5), "*"), "**ab** @0:2"],
  // the look of lines
  ["a list", does(markLines, ["a", "- b", "![tw:1:1]", "# c"], P(0, 0), P(3, 1), "- "), "- a|- b|![tw:1:1]|- c @0:0"], ["and back", does(markLines, ["- a", "- b"], P(0, 0), P(1, 1), "- "), "a|b @0:0"],
  ["done stays done", does(markLines, ["[x] a", "b"], P(0, 0), P(1, 1), "[ ] "), "[x] a|[ ] b @0:0"], ["the next line isn't meant", does(markLines, ["a", "b"], P(0, 0), P(1, 0), "# "), "# a|b @0:0"],
  ["stars of one's own", does(boldBetween, ["a ** b"], P(0, 0), P(0, 6)), "a ** b @0:0"]])
  ok(name, got === want, got, want);
const todo = ["[ ] a", "b"]; tick(todo, 0); tick(todo, 1); ok("ticked", todo.join("|") === "[x] a|b"); tick(todo, 0); ok("and not", todo[0] === "[ ] a");
ok("bold goes on", boldAt(["**ab**c"], P(0, 2)) && !boldAt(["**ab**c"], P(0, 3)) && boldAt(["**ab**"], P(0, 0)) && !boldAt([""], P(0, 0)));
// kept: as it is, but for the empty end
for (const [lines, want] of [[["a", "", "- ", ""], "a"], [["", "# ", "[ ] "], ""], [["  a ", "b  "], "  a \nb"], [["![tw:1:1]", ""], "![tw:1:1]"], [["a", "", "b"], "a\n\nb"], [["- a", "- "], "- a"]])
  ok("kept", textOf(lines) === want, lines, textOf(lines));
"""


@test
def writing_changes_only_what_it_is_meant_to():
    """The lines of a record under any typing, erasing, pasting: records.js."""
    in_node(TEXT_JS)


SAVE_JS = r"""
const told = [], page = { told, fail: "", sheet: null, at: [{ line: 0, at: 0 }, { line: 0, at: 0 }], caret: null };
const { saveRec, readBack, gal } = new Function("page", `
  const { told } = page, gal = { coll: "all", stale: "" }, state = {}, cur = () => page.open, renderLb = () => {}, oops = e => told.push("said: " + e.message), t = x => x;
  const collOf = id => id === "c1", drawSheet = () => {}, wordsChanged = it => told.push("its tile"), sheet = page.sheet = { said: {}, box: { children: [], childNodes: [] }, lines: [""] };
  const marked = () => page.at, setCaret = (...at) => { page.caret = at; }, drawBar = () => {}, keepStep = () => told.push("a step"), saveSoon = () => told.push("soon");
  const api = async (url, body) => {
    if (page.fail) throw new Error(page.fail);
    told.push(JSON.stringify(body)); return { item: { key: body.key || "nt:1:1", text: body.text, kind: "text" } };
  };
  ${cut("const KINDS = ", "// the links in a run")} ${cut("const seenIn = ", "// for a card")} ${cut("function alike(", "const lettersIn")} ${cut("const endOf = (lines", "const boldAt")}
  ${cut("function readBack()", "function sheetKeys(")} ${cut("let writing = ", "function saveSoon")} ${cut("function saveRec(", '$("#newRec").onclick')}
  return { saveRec, readBack, gal };`)(page);
const said = () => told.splice(0).join(" | ");
const rec = { key: "nt:9:1", kind: "text", text: "a" };
await saveRec(rec, "a"); ok("as it was: nothing to send", said() === "" && !("draft" in rec));
// one after another, the last words last
const first = saveRec(rec, "ab"), last = saveRec(rec, "abc"); ok("opened again at once: with the last words", rec.draft === "abc"); await first; ok("while they wait, too", rec.draft === "abc", rec); await last;
ok("both, in turn", said() === '{"key":"nt:9:1","text":"ab"} | its tile | {"key":"nt:9:1","text":"abc"} | its tile' && rec.text === "abc" && !("draft" in rec), rec);
// it didn't work: the words are not lost, the next save brings them
page.fail = "no room"; await saveRec(rec, "abcd"); ok("told, and kept", said() === "said: no room" && rec.draft === "abcd" && rec.text === "abc", rec);
page.fail = ""; await saveRec(rec, "abcd"); ok("then saved", said().includes('"abcd"') && rec.text === "abcd" && !("draft" in rec), rec);
// a new one comes into being with its first words, in the collection that is open
const fresh = { key: null, kind: "text", text: "" }; gal.coll = "c1";
await saveRec(fresh, ""); ok("nothing written, nothing made", said() === "" && !fresh.key);
await saveRec(fresh, "x"); ok("made", said() === '{"text":"x","coll":"c1"}' && fresh.key === "nt:1:1" && gal.stale === "top", fresh);
await saveRec(fresh, "xy"); ok("the same one from now on", said() === '{"key":"nt:1:1","text":"xy"} | its tile', fresh);
await saveRec({ ...rec, trashed: 1 }, "z"); ok("in the trash it is only read", said() === "");

// what the engine wrote by itself: a letter made of several keys, a line of its own
const look = (src, text = seenIn(src), first = src[0] === "!") => ({ _src: src, textContent: text, firstChild: first ? { _key: "tw:1:1" } : {}, remove() { this.gone = true; } });
const own = text => ({ textContent: text, remove() { this.gone = true; } });
const seenIn = src => src.replace(/^# |\*\*/g, "");
for (const [name, lines, els, want, there] of [
  ["a letter in a bold word", ["# a **bc** d"], [look("# a **bc** d", "a béc d")], "# a **béc** d"],
  ["taken away", ["a **bc** d"], [look("a **bc** d", "a  d")], "a  d"],
  ["as it was", ["a **b** c", "- "], [look("a **b** c"), look("- ", "")], "a **b** c|- "],
  ["after a picture", ["a", "![tw:1:1]"], [look("a"), look("![tw:1:1]", "éé")], "a|![tw:1:1]|éé", "2:2"], ["before it", ["![tw:1:1]"], [look("![tw:1:1]", "é", false)], "é|![tw:1:1]", "0:1"],
  ["a line that isn't ours", ["a"], [look("a"), own("é"), own("")], "a|é"],
  ["all of it is gone", ["a"], [], ""]]) {
  Object.assign(page.sheet, { lines, box: { childNodes: els } }); page.at = [there ? { line: 0, at: 0 } : { line: 5, at: 9 }, { line: 0, at: 0 }]; readBack();
  const now = page.sheet.lines, same = now.join() === lines.join();
  ok(name, now.join("|") === want && said() === (same ? "" : "a step | soon") && els.every(el => !!el.gone === !("_src" in el)), now);
  const [{ line, at }] = page.caret; ok("the caret", there ? line + ":" + at === there : line < now.length && page.caret[1].line === 0, name, page.caret);
}
"""


@test
def words_are_saved_whatever_happens():
    """The saving of a record, and what the engine writes by itself: editor.js."""
    in_node(SAVE_JS)


PICK_JS = r"""
// what the vault has: records, which have no picture to show, then pictures
let files = [], asked = [];
const kids = [], shown = () => kids.filter(b => !b.off).length;
const box = { children: kids, clientHeight: 170, get scrollHeight() { return Math.max(170, 80 * Math.ceil(shown() / 8)); },
  append: (...more) => kids.push(...more), replaceChildren: (...all) => kids.splice(0, kids.length, ...all) };
const picker = { offsetWidth: 600, querySelector: s => s === ".found" ? box : { value: "" } };
const page = { sheet: { picker }, document: { createElement: () => { const b = { classList: { toggle: (_, off) => { b.off = off; } } }; return b; } },
  api: async url => { const at = +new URLSearchParams(url.split("?")[1]).get("offset"); asked.push(at); return { items: files.slice(at, at + 60), total: files.length }; } };
const findFiles = new Function("page", `const { sheet, api, document } = page, longOf = () => "", esc = x => x, t = x => x, oops = e => { throw e; };
  ${cut("async function findFiles", "// under the line with")} return findFiles;`)(page);
const vault = (records, pictures) => [...Array(records + pictures)].map((_, i) => ({ thumb: i < records ? "" : "t" + i }));
for (const [name, has, want] of [["pictures on top", vault(0, 200), "0"], ["records on top", vault(100, 90), "0 60"], ["records alone", vault(130, 0), "0 60 120"], ["nothing", [], "0"]]) {
  files = has; asked = []; await findFiles(); await new Promise(r => setTimeout(r, 20));
  ok(name, asked.join(" ") === want && !box._busy, asked, shown());
}
files = vault(130, 0); asked = []; picker.offsetWidth = 0; await findFiles(); await new Promise(r => setTimeout(r, 20));
ok("closed meanwhile", asked.join() === "0", asked);
"""


@test
def pictures_for_a_record_are_found_below_other_records():
    in_node(PICK_JS)


MARKS_JS = r"""
// as much of a page as the marks need: boxes in boxes, and what has the focus
const told = [], html = [], timers = [], page = { active: null, video: null };
const simple = (el, s) => s[0] === "#" ? el.id === s.slice(1) : s[0] === "." ? el.classes().includes(s.slice(1)) : el.tagName === s.toUpperCase();
const inside = el => el.kids.flatMap(x => [x, ...inside(x)]);
const find = (el, path) => path.split(/[ >]+/).reduce((found, s) => found.flatMap(x => inside(x).filter(y => simple(y, s))), [el]);
class El {
  constructor(tag, id) {
    Object.assign(this, { tagName: tag.toUpperCase(), id, kids: [], box: null, className: "", dataset: {}, on: {}, value: "", words: "" });
    this.style = { setProperty: (k, v) => { this.style[k] = v; } };
    this.classList = { toggle: (c, on) => { this.className = [...this.classes().filter(x => x !== c), ...(on ? [c] : [])].join(" "); },
      add: c => this.classList.toggle(c, true), remove: c => this.classList.toggle(c, false) };
  }
  classes() { return this.className.split(" ").filter(Boolean); }
  get children() { return this.kids; }
  get firstElementChild() { return this.kids[0] || null; }
  set textContent(text) { this.words = String(text); }
  set innerHTML(code) {
    html.push(code);
    this.replaceChildren(...[...code.matchAll(/<(button|b|textarea)([^>]*)>(.*?)<\/\1>/g)].map(([, tag, more, words]) =>
      Object.assign(new El(tag), { className: (/class="([^"]*)"/.exec(more) || ["", ""])[1], words })));
  }
  append(...all) { for (const x of all) { if (x instanceof El) { x.remove(); this.kids.push(x); x.box = this; } else this.words += x; } }
  replaceChildren(...all) { [...this.kids].forEach(x => x.remove()); this.append(...all); }
  remove() { if (page.active && this.contains(page.active)) page.active = null; if (this.box) this.box.kids = this.box.kids.filter(x => x !== this); this.box = null; }
  contains(x) { return !!x && (x === this || this.contains(x.box)); }
  closest(s) { return simple(this, s) ? this : this.box && this.box.closest(s); }
  querySelector(s) { return find(this, s)[0] || null; }
  querySelectorAll(s) { return find(this, s); }
  getBoundingClientRect() { return this.rect || this.box.getBoundingClientRect(); }
  addEventListener(ev, f) { this.on[ev] = f; }
  focus() { if (page.active !== this) { if (page.active) page.active.blur(); page.active = this; fire(this, "focusin"); } }
  blur() { if (page.active === this) { page.active = null; fire(this, "focusout"); } }
}
function fire(target, type, more) {
  let on = true;
  const e = { target, preventDefault() {}, stopPropagation() { on = false; }, ...more };
  for (let el = target; el && on; el = el.box) for (const f of [el.on[type], el["on" + type]]) if (f) f(e);
}
const body = new El("body"), lb = new El("div", "lb"), stage = new El("div", "lbStage"), marks = new El("div", "lbMarks"), button = new El("button", "lbPin"), around = new El("div");
around.className = "stage"; body.append(lb, new El("div", "toast")); lb.append(around, marks, button); around.append(stage);
stage.rect = { left: 0, top: 0, width: 1000, height: 800 };
const { pin, pinFor, pinAt, drawMarks, markNear } = new Function("page", `
  const { body, told, find } = page, $ = s => find(body, s)[0] || null, $$ = s => find(body, s), svg = () => "", toast = s => told.push(s);
  const document = { createElement: tag => new page.El(tag), get activeElement() { return page.active || body; } }, ResizeObserver = class { observe() {} disconnect() {} };
  const setTimeout = f => page.timers.push(f), clearTimeout = () => {}, lbVideo = () => page.video, refresh = () => {}, entryOf = () => null, inNotes = () => false, gal = {}, oops = e => told.push(e);
  const api = async (url, what) => { told.push(url + " " + JSON.stringify(what)); };
  ${cut("function clock(", "const fmtLen")} ${cut("function saveMine(", "async function afterWords")} ${cut("let writing = ", "function saveSoon")} ${cut("const pin = {", "/* The viewer's own player")}
  return { pin, pinFor, pinAt, drawMarks, markNear };`)(Object.assign(page, { El, find, body, told, timers }));
const soon = async () => { timers.splice(0).forEach(f => f()); for (let i = 0; i < 12; i++) await null; };
const said = () => told.splice(0).join(" | "), saved = all => `/api/note {"keys":["tw:1:1"],"marks":${JSON.stringify(all)}}`;
const rows = () => marks.kids.map(r => r.kids[0].words + " " + r.querySelector("textarea").value).join(" | ");
const dots = () => find(stage, ".spots > div").map(d => [d.words, d.kids.map(x => x.words).join(), d.style.left, d.style.top, d.className].join(" ").trim()).join(" | ");
const words = n => marks.kids[n].querySelector("textarea");
const write = async (el, text, key) => { el.focus(); el.value = text; if (key) fire(el, "keydown", { key }); else el.blur(); await soon(); };

// on a picture: a list under the note, and the dots where it lies
const it = { key: "tw:1:1", marks: [{ x: .5, y: .5, text: "one" }, { x: 1, y: 0, text: "<img src=x>" }] }, [one, two] = it.marks;
const picture = new El("img"); picture.rect = { left: 100, top: 50, width: 600, height: 300 }; stage.append(picture);
pinFor(it); drawMarks();
ok("the list", rows() === "1 one | 2 <img src=x>", rows());
ok("the dots", dots() === "1 one 400px 200px | 2 <img src=x> 700px 50px flip", dots());
ok("their words are no code of the page", !html.join("").includes("<img"), html);
// a new one: where the click on the picture is
fire(button, "click"); ok("waits for a click", pin.on && lb.className === "pinning" && said() === "Кликни по месту на картинке", lb.className);
pinAt({ clientX: 250, clientY: 125 }); ok("its words are asked for", !pin.on && page.active === words(2) && rows().endsWith("| 3 ") && !said(), rows());
const three = { x: .25, y: .25, text: "three" };
await write(words(2), "  three ", "Enter"); ok("kept", said() === saved([one, two, three]) && rows().endsWith("3 three") && dots().includes("3 three 250px 125px"), rows(), dots());
// a change of mind: beside the picture, no words, Esc
fire(button, "click"); said(); pinAt({ clientX: 50, clientY: 125 }); ok("beside it", !pin.on && !pin.fresh && marks.kids.length === 3);
fire(button, "click"); said(); pinAt({ clientX: 250, clientY: 125 }); await write(words(3), " "); ok("no words, no mark", marks.kids.length === 3 && !said(), rows());
await write(words(0), "changed", "Escape"); ok("Esc: as it was", rows().startsWith("1 one |") && !said(), rows());
await write(words(0), "more"); Object.assign(one, { text: "more" }); ok("changed", said() === saved([one, two, three]) && rows().startsWith("1 more"), rows());
// one is written: the list is not drawn anew under the hand
const field = words(1); field.focus(); drawMarks(); ok("left alone", words(1) === field && page.active === field && find(stage, ".on").length === 1); field.blur(); await soon();
fire(marks.kids[1].kids[2], "click"); await soon(); ok("taken away", said() === saved([one, three]) && rows() === "1 more | 2 three", rows());
await write(words(0), ""); ok("emptied: it goes", said() === saved([three]) && rows() === "1 three", rows());
await write(words(0), ""); ok("the last one", said() === saved([]) && !("marks" in it) && !dots() && !find(stage, ".spots").length, it);
fire(button, "click"); pinFor({ key: "tw:2:1" }); ok("another file: no click is waited for", !pin.on && !lb.className); said();

// in a video: by the time, with ticks on the line of the player
const film = page.video = { paused: false, currentTime: 12.34, duration: 100, plays: 0, pause() { this.paused = true; }, async play() { this.paused = false; this.plays++; } };
const line = new El("div"), later = { t: 30, text: "later" }; line.className = "vline"; stage.replaceChildren(line);
const ticks = () => find(line, "i").map(x => +x.style["--at"].toFixed(3)).join();
pinFor(Object.assign(it, { marks: [later] })); drawMarks(); ok("a tick", ticks() === "0.3" && rows() === "0:30 later" && !dots(), ticks());
fire(button, "click"); ok("where it stands", film.paused && page.active === words(0) && rows() === "0:12  | 0:30 later", rows());
await write(words(0), "now", "Enter"); ok("and on it goes", said() === saved([{ t: 12.3, text: "now" }, later]) && film.plays === 1 && ticks() === "0.123,0.3", ticks());
film.pause(); fire(button, "click"); await write(words(1), "x", "Escape"); ok("one that stood stays so", film.paused && film.plays === 1 && marks.kids.length === 2 && !said(), rows());
fire(marks.kids[1].kids[0], "click"); ok("to its moment", film.currentTime === 30);
ok("beside the mouse", markNear(29, 2) === later && markNear(13, 40).text === "now" && !markNear(20, 2));
"""


@test
def marks_on_the_page():
    """Made, changed and taken away, on a picture and in a video: notes.js."""
    in_node(MARKS_JS)
