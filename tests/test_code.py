"""The code itself: kept in order (tools/tidy.py), and its words in English."""
import os
import shutil
import subprocess
import sys
from unittest.mock import patch

from common import ROOT, needs, new_app, raises, test, tmp
import i18n_check
import tidy
from reliquary.server import ApiError
from reliquary.sites import SITES
from reliquary.sync.plan import plan


def run_tool(name):
    return subprocess.run([sys.executable, os.path.join(ROOT, "tools", name)],
                          capture_output=True, text=True, encoding="utf-8")


@test
def the_code_is_in_order():
    needs(shutil.which("node"), "Node.js")  # it knows the page's language
    res = run_tool("tidy.py")
    assert res.returncode == 0, res.stdout + res.stderr


@test
def disorder_is_noticed():
    def told(lines):
        return [line if isinstance(line, str) else line[1] for line in lines]

    code = """
import os, re
from threading import Thread
from .jobs import Job, somebodys
def used(a):
    global made
    made = a
    left = [b for b in re.x]
    seen = 1
    def inner():
        return seen, missing
    return inner
@somebodys.own
def taken(): pass
class Theirs(Thread):
    def run(self): pass
class Ours(Job):
    @property
    def run(self): pass
"""
    tree = tidy.ast.parse(code)
    assert told(tidy.made_nowhere(code, "x.py")) == ["missing is made nowhere"]
    assert told(tidy.read_by_nobody(code, tree)) == ["os is imported for nothing", "left is read by nobody"]
    assert sorted(name for _, name in tidy.names_given(tree)) == ["Ours", "Theirs", "inner", "run", "used"]
    # the same files with a little more in them
    more = {
        "run.py": "\n\ndef lost_one():\n" + "    pass\n" * 70,
        tidy.STYLES: "\n.no-such-class, #app { color: var(--no-such) }\n@keyframes no-such { }",
        "reliquary/ui/index.html": "<p id=\"app\">",
        "reliquary/web.py": "\n_routes('nobody/asks')\n",
        "reliquary/fetch.py": "\n" * tidy.LINES}
    plain = tidy.text_of
    with patch.object(tidy, "text_of", lambda path: plain(path) + more.get(path, "")):
        assert "lost_one is used by nobody" in "".join(tidy.used_by_nobody())
        assert told(tidy.api()) == ["/api/nobody/asks is asked for by nobody",
                                    "api_nobody_asks: the method or its address is missing"]
        looks = told(tidy.looks())
        assert len(looks) == 4 and "nothing is .no-such-class" in looks[0], looks
        assert "index.html: #app is there twice" in looks
        sizes = told(tidy.sizes())
        assert len(sizes) == 2 and "lines" in sizes[0] and "lost_one has 71 lines" in sizes[1], sizes
    with patch.object(tidy, "text_of", lambda path: "\n" + plain(path)):
        assert "run.py: doesn't begin with what it is about" in tidy.sizes()
    # the page's scripts, as if there were these two
    needs(shutil.which("node"), "Node.js")
    scripts = {"a.js": """const one = 1, { two = lost } = window.x;
let late = other;
function f(a, { b, ...more } = {}) { const idle = 1; for (const x of more) f(x, two); return { one, a: () => b }; }
f(late, (() => later)());
""", "b.js": "const other = 1, later = 2;\nconst one = 3;\nfunction nobody() {" + "\n" * 70 + "}"}
    folder = os.path.join(tmp, "tidy-page")
    os.makedirs(os.path.join(folder, "static"))
    for name, text in scripts.items():
        with open(os.path.join(folder, "static", name), "w", encoding="utf-8") as f:
            f.write(text)
    with patch.object(tidy, "UI", folder), patch.object(i18n_check, "scripts", lambda: scripts):
        assert told(tidy.scripts()) == [
            "b.js:2: one is in a.js already",
            "a.js:1: lost is made nowhere",
            "a.js:2: needs other while loading, but b.js comes later",
            "a.js:3: idle is read by nobody",
            "b.js:3: a function of 71 lines",
            "b.js:3: nobody is read by nobody"], told(tidy.scripts())


@test
def every_russian_string_has_english():
    needs(shutil.which("node"), "Node.js")  # the page's own translator runs in it
    res = run_tool("i18n_check.py")
    assert res.returncode == 0, res.stdout + res.stderr
    # it once skipped the whole of index.html and said that all was well
    with open(os.path.join(i18n_check.UI, "index.html"), encoding="utf-8") as f:
        seen = i18n_check.from_html(f.read())
    assert {"Галерея", "Целиком", "Поиск: автор, текст, теги, заметки"} <= \
        {x.strip() for x in seen}
    # … and what stood in a template inside another one
    code = ("a = `<b title=\"${x ? 'Раз' : `Два ${y}`}\">${z.map(q => "
            "`<i>Три</i>${q / 2 ? ' title=\"Пять\"' : \"\"}`)}"
            "<u data-raw>Имя</u></b>`; // `Нет\n"
            "b = /[\"`/]/.test(a) ? `Шесть` : \"\"; /* 'Нет' */")
    got = {x.strip(i18n_check.HOLE + " ") for x in i18n_check.from_js(code)}
    assert got - {""} == {"Раз", "Два", "Три", "Пять", "Шесть"}, got


@test
def what_a_login_lacks_is_said_in_english():
    # glued as they are said, so the check above can't know them whole
    needs(shutil.which("node"), "Node.js")
    app, said = new_app("lacks"), []
    for site in SITES.values():
        whole = {key: "x" for key, _, _, _ in site.fields}
        for gone in (*whole, None):
            fields = {key: value for key, value in whole.items() if key != gone}
            acc = {"id": "a", "site": site.id, "on": True, "fields": fields}
            said += plan({"accounts": [acc]}, {site.id})[1]
            if site.problem(acc):
                said.append(str(raises(ApiError, app.api_accounts, {"action": "add", "site": site.id, "fields": fields})))
    page, _ = i18n_check.translate(said)
    left = [(ru, en) for ru, (en, *_) in zip(said, page) if i18n_check.CYR.search(en)]
    assert len(said) > 20 and not left, (len(said), left)
