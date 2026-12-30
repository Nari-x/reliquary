"""Russian strings of the interface that have no English yet.

    python tools/i18n_check.py        # list them (exit code 1 if any)
    python tools/i18n_check.py -v     # also show where each one comes from
    python tools/i18n_check.py --old  # the dictionary's lines nobody seems to
                                      # say any more: look before deleting

Collects every Russian string the page can show — text and title/placeholder
of ui/index.html, string literals of the page's scripts and of reliquary/*.py
(errors, log lines) — and runs each through the page's own translator (tr()
from lang.js with the dictionary from i18n-en.js, in Node). What still has
Cyrillic in it afterwards is printed: add it to i18n-en.js.

It reads code, not the running page, so it can miss a string glued from
pieces at run time and can flag one that never reaches the page (put those
in SKIP below). The final check is still the page itself in English mode.
Needs Node.js; uses no network.
"""
import ast
import glob
import json
import os
import re
import shutil
import subprocess
import sys
from html.parser import HTMLParser

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
UI = os.path.join(ROOT, "reliquary", "ui")
CYR = re.compile("[А-Яа-яЁё]")
HOLE = "\x00"  # stands for a value put in at run time
DICTIONARY = "i18n-en.js"

# Russian on purpose or never shown on the page: regexes over the string
SKIP = [
    r"^Русский$",                 # the language's own name in the switch
    r"^[КМГТ]?Б$",                # size units: fmtSize picks the language
    r"^Вход в \x00$",             # login window title: has its own English
]


def scripts():
    """The page's own scripts in the order index.html loads them, name ->
    code; without the dictionary."""
    with open(os.path.join(UI, "index.html"), encoding="utf-8") as f:
        names = re.findall(r'<script src="/static/([\w-]+\.js)">', f.read())
    out = {}
    for name in names:
        if name != DICTIONARY:
            with open(os.path.join(UI, "static", name), encoding="utf-8") as f:
                out[name] = f.read()
    return out


class Page(HTMLParser):
    """Text nodes and translated attributes, outside data-raw subtrees."""
    VOID = {"br", "img", "input", "meta", "link", "hr", "source", "wbr"}

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.out, self.stack = [], []

    def handle_starttag(self, tag, attrs):
        attrs = dict(attrs)
        # bool(): an empty stack would be kept itself, and be true once filled
        raw = "data-raw" in attrs or bool(self.stack and self.stack[-1][1])
        if tag not in self.VOID:
            self.stack.append((tag, raw))
        if not raw:
            self.out += [attrs[a] for a in ("title", "placeholder", "label",
                                            "aria-label") if attrs.get(a)]

    def handle_endtag(self, tag):
        while self.stack and self.stack.pop()[0] != tag:
            pass

    def handle_data(self, data):
        skip = self.stack and (self.stack[-1][1] or
                               self.stack[-1][0] in ("script", "style"))
        if not skip:
            self.out.append(data)


def from_html(text):
    p = Page()
    p.feed(text)
    return p.out


def from_python(path):
    with open(path, encoding="utf-8") as f:
        tree = ast.parse(f.read())
    docs = set()
    for node in ast.walk(tree):
        if isinstance(node, (ast.Module, ast.ClassDef, ast.FunctionDef,
                             ast.AsyncFunctionDef)) and node.body:
            first = node.body[0]
            if isinstance(first, ast.Expr) and isinstance(
                    first.value, ast.Constant):
                docs.add(id(first.value))
    out, inside = [], set()
    for node in ast.walk(tree):
        if isinstance(node, ast.JoinedStr):
            inside.update(id(v) for v in node.values)
            out.append("".join(
                v.value if isinstance(v, ast.Constant) else HOLE
                for v in node.values))
        elif (isinstance(node, ast.Constant) and isinstance(node.value, str)
              and id(node) not in docs and id(node) not in inside):
            # "…{}…".format(...) and "…%s…" % ... are holes as well
            out.append(re.sub(r"\{[^{}]*\}|%[sd]", HOLE, node.value))
    return out


def literals(text):
    """Every string and template of the code, templates inside a template's
    ${…} too: (is it a template, its text), with a hole for each ${…}."""
    out, n = [], len(text)
    word = re.compile(r"[\w$]+")

    def quoted(i):
        q, j = text[i], i + 1
        while text[j] != q:
            j += 2 if text[j] == "\\" else 1
        out.append((False, text[i + 1:j]))
        return j + 1

    def template(i):
        buf = []
        while text[i] != "`":
            if text.startswith("${", i):
                buf.append(HOLE)
                i = code(i + 2, True)
            else:
                step = 2 if text[i] == "\\" else 1
                buf.append(text[i:i + step])
                i += step
        out.append((True, "".join(buf)))
        return i + 1

    def regex(i):
        in_class = False
        while in_class or text[i] != "/":
            in_class = {"[": True, "]": False}.get(text[i], in_class)
            i += 2 if text[i] == "\\" else 1
        return i + 1

    def code(i, inner=False):
        """Up to the end, or to the } that closes a template's ${."""
        depth, before = 0, ""  # the last word or sign: / after it divides?
        while i < n:
            c, m = text[i], word.match(text, i)
            if text.startswith("//", i):
                i = (text + "\n").index("\n", i)
            elif text.startswith("/*", i):
                i = text.index("*/", i) + 2
            elif c in "\"'":
                i, before = quoted(i), "x"
            elif c == "`":
                i, before = template(i + 1), "x"
            elif c == "/" and (before in ("", "return", "typeof", "case")
                               or before in "(,=:[!&|?{};+-*%~^<>"):
                i, before = regex(i + 1), "x"
            elif m:
                i, before = m.end(), m[0]
            else:
                if c == "}" and inner and not depth:
                    return i + 1
                depth += (c == "{") - (c == "}")
                i, before = i + 1, before if c.isspace() else c
        return i

    code(0)
    return out


SHOWN = r'\b(?:title|placeholder|label|aria-label)="([^"]*)"'


def from_js(text):
    """What the page may show of the code's literals: markup is cut on its
    tags, what stands in their attributes and between them counts."""
    out = []
    for template, s in literals(text):
        if not CYR.search(s):
            continue
        if template:  # user text inside it: drop data-raw elements
            s = re.sub(r"<(\w+)[^>]*\bdata-raw\b[^>]*>.*?</\1>", "", s,
                       flags=re.S)
        out += re.findall(SHOWN, s)
        out += re.split(r"<[^>]*>", re.sub(SHOWN, "", s))
    return [s.replace("\\n", "\n").replace('\\"', '"') for s in out]


NODE = r"""
const fs = require("fs");
const [dictFile, langFile] = process.argv.slice(1);
globalThis.window = {};
(0, eval)(fs.readFileSync(dictFile, "utf8"));
const lang = fs.readFileSync(langFile, "utf8");
const a = lang.indexOf("const I18N ="), b = lang.indexOf("const t = ");
if (a < 0 || b < a) { console.error("tr() not found in lang.js"); process.exit(2); }
const tr = new Function(lang.slice(a, b) + "; i18nLoad(arguments[0]); return tr;")(window.LV_EN);
const items = JSON.parse(fs.readFileSync(0, "utf8"));
process.stdout.write(JSON.stringify(
  { out: items.map(v => v.map(s => tr(s))), keys: Object.keys(window.LV_EN) }));
"""


def variants(s):
    """The string as the page may see it: holes filled, and a hole at an
    end left empty (", пауза 5 с" is often glued on only sometimes)."""
    full = s.replace(HOLE, "7")
    trimmed = s.strip(HOLE).replace(HOLE, "7").strip()
    return [full] + ([trimmed] if trimmed and trimmed != full else [])


def pieces(s):
    """The Russian parts between the holes: glued into a sentence that the
    dictionary has as a whole."""
    return [p.strip(" .,:;·—-\n") for p in s.split(HOLE) if CYR.search(p)]


def collect():
    """{a Russian string the page may show: the file it comes from}"""
    found = {}

    def take(strings, where):
        for s in strings:
            # the page trims, and a hole at either end may be empty
            s = s.strip()
            if CYR.search(s) and not any(re.search(p, s) for p in SKIP):
                found.setdefault(s, where)

    with open(os.path.join(UI, "index.html"), encoding="utf-8") as f:
        take(from_html(f.read()), "index.html")
    for name, text in scripts().items():
        take(from_js(text), name)
    code = os.path.join(ROOT, "reliquary")
    for path in sorted(glob.glob(os.path.join(code, "**", "*.py"), recursive=True)):
        take(from_python(path), os.path.relpath(path, code))
    return found


def translate(strings):
    """(what the page makes of each: a list, the dictionary's own lines)"""
    res = subprocess.run(
        ["node", "-e", NODE, os.path.join(UI, "static", DICTIONARY),
         os.path.join(UI, "static", "lang.js")],
        input=json.dumps([variants(s) for s in strings]),
        capture_output=True, text=True, encoding="utf-8")
    if res.returncode:
        sys.exit(res.stderr.strip() or "node failed")
    got = json.loads(res.stdout)
    return got["out"], got["keys"]


def glued(s, keys, page):
    """Code glues sentences: a piece of one that the dictionary has as a whole
    will do. One word with a capital is a label («Вход» is no part of «Вход
    через…»), unless a sentence starts with it: «Повреждено: файлов — {}»"""
    if page:
        return False
    word = s.strip(HOLE + " .,:;·—-")
    if re.fullmatch("[А-ЯЁ][а-яё]+", word):
        return any(k.startswith(word + ":") for k in keys)
    return all(any(p in k for k in keys) for p in pieces(s))


def left_over(found, keys):
    """The dictionary's lines that the code has no such words for: something
    was taken out and its line forgotten, or it is glued from pieces."""
    def plain(s):
        return re.sub(r"\s+", " ", s.replace(HOLE, "{}")).lower()
    said = "\n".join(map(plain, found))
    for key in keys:
        parts = [p.strip(" .,:;·—-«»()+") for p in plain(key).split("{}")]
        if any(p not in said for p in parts if CYR.search(p)):
            yield key


def main():
    if not shutil.which("node"):
        sys.exit("Node.js is needed (the check runs the page's translator)")
    found = collect()
    outs, keys = translate(found)
    if "--old" in sys.argv[1:]:
        print("\n".join(left_over(found, keys)))
        return 0
    left = [(s, english[0]) for s, english in zip(found, outs)
            if all(CYR.search(en) for en in english)
            and not glued(s, keys, found[s] == "index.html")]
    for s, en in left:
        shown = s.replace(HOLE, "{}").replace("\n", "\\n")
        print(f"  {shown}" + (f"\n      [{found[s]}] -> {en}" if "-v" in sys.argv[1:] else ""))
    print(f"{len(found)} Russian strings, without English: {len(left)}")
    return 1 if left else 0


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    sys.exit(main())
