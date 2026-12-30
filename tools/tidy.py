"""Keeps the code in order: tells of what the tests of the program don't.

    python tools/tidy.py        # list it (exit code 1 if there is any)

- names made nowhere, imported or set for nothing, functions, constants and
  addresses of the API that nobody uses;
- the same for the page's scripts (tidy.js), and besides: they are loaded one
  after another, so none may need a later one while it loads;
- styles of what the page doesn't have; ids it has twice, or is asked for
  without having them;
- files of over 600 lines, functions of over 65: usually two in one (a file
  that is longer for a reason stands in ROOM, with the reason); files that
  don't begin with what they are about.

Reads the code, runs none of it. The page's scripts take Node.js. A name that
only looks unused, because it is put together at run time or called from
outside, is better made plain in the code than excused here.
"""
import ast
import builtins
import glob
import os
import re
import shutil
import subprocess
import symtable
import sys
from collections import Counter

import i18n_check
from i18n_check import ROOT, UI

PROGRAM = ("run.py", "reliquary/**/*.py")
AROUND = ("tools/*.py", "tests/*.py")
STYLES = "reliquary/ui/static/app.css"
LINES, LONG = 600, 65  # (tidy.js has LONG for the page's functions)
ROOM = {
    "reliquary/sites.py": 1300,  # a class for each site, one like another
    "reliquary/vault.py": 1150,  # all that is done under the vault's lock
    STYLES: 1050,                # by topics, under headings
    "reliquary/ui/static/i18n-en.js": 1500,  # a dictionary
}
# a function under one of these is still called by its name; any other
# decorator (@test, @check, gallery-dl's @add) takes it somewhere itself
PLAIN = {"property", "staticmethod", "classmethod", "contextmanager"}


def paths(*patterns):
    return [os.path.relpath(path, ROOT).replace(os.sep, "/")
            for pattern in patterns
            for path in sorted(glob.glob(os.path.join(ROOT, pattern), recursive=True))]


def text_of(path):
    with open(os.path.join(ROOT, path), encoding="utf-8-sig") as f:
        return f.read()


def walk(node, into=lambda n: True):
    """The nodes inside node, without what is in those that into() refuses."""
    for child in ast.iter_child_nodes(node):
        yield child
        if into(child):
            yield from walk(child, into)


# --- Python ------------------------------------------------------------------

def made_nowhere(code, path):
    """Names read somewhere in the file that nothing in it makes."""
    tables = [symtable.symtable(code, path, "exec")]
    made, read = {*dir(builtins), "__file__"}, {}
    for table in tables:
        tables += table.get_children()  # they come up later in this loop
        top = table is tables[0]
        for name in table.get_symbols():
            if top and (name.is_assigned() or name.is_imported() or name.is_namespace()) \
                    or name.is_declared_global() and name.is_assigned():
                made.add(name.get_name())
            if name.is_referenced() and (top or name.is_global()):
                read.setdefault(name.get_name(), table.get_lineno())
    for name, line in read.items():
        if name not in made:
            yield line, f"{name} is made nowhere"


def read_by_nobody(code, tree):
    """Imports and local names that nothing reads."""
    def reads(node):
        return {n.id for n in walk(node) if isinstance(n, ast.Name)
                and not isinstance(n.ctx, ast.Store)}
    # (what __all__ names is there for others)
    lines, all_read = code.splitlines(), reads(tree) | {
        one.value for n in tree.body if isinstance(n, ast.Assign)
        and getattr(n.targets[0], "id", "") == "__all__"
        for one in n.value.elts}
    for n in walk(tree):
        if isinstance(n, (ast.Import, ast.ImportFrom)):
            for one in n.names:
                name = (one.asname or one.name).split(".")[0]
                if name not in all_read and "noqa" not in lines[n.lineno - 1]:
                    yield n.lineno, f"{name} is imported for nothing"
        elif isinstance(n, ast.FunctionDef):
            read = reads(n)
            for other in walk(n):  # these belong to somebody else
                if isinstance(other, (ast.Global, ast.Nonlocal)):
                    read.update(other.names)
            for one in walk(n, lambda x: not isinstance(x, (ast.FunctionDef, ast.ClassDef))):
                if isinstance(one, ast.Name) and isinstance(one.ctx, ast.Store) \
                        and one.id not in read and one.id[0] != "_":
                    yield one.lineno, f"{one.id} is read by nobody"


def names_given(tree):
    """(line, name) of a file's functions, classes and constants that are of
    use only by their name."""
    made = {n.name for n in walk(tree) if isinstance(n, ast.ClassDef)}
    for n in walk(tree):
        if isinstance(n, ast.ImportFrom) and (n.level or n.module == "common"):
            made.update(one.asname or one.name for one in n.names)
    called = set()  # methods that somebody else's base class may call
    for n in walk(tree):
        if isinstance(n, ast.ClassDef) and any(
                ast.unparse(base) not in made for base in n.bases):
            called.update(n.body)
    for n in walk(tree):
        if isinstance(n, (ast.FunctionDef, ast.ClassDef)) and n not in called:
            if all(ast.unparse(d).split(".")[-1] in PLAIN for d in n.decorator_list):
                yield n.lineno, n.name
        elif isinstance(n, ast.Assign) and n in tree.body:
            for one in walk(n):
                if isinstance(one, ast.Name) and isinstance(one.ctx, ast.Store):
                    yield n.lineno, one.id


def used_by_nobody():
    """What the program has and neither it nor the page nor a tool mentions;
    what the tools and the tests have and none of all these does."""
    page = "\n".join(i18n_check.scripts().values())
    everything = {path: text_of(path) for path in paths(*PROGRAM, *AROUND)}

    def words(*but):
        return Counter(re.findall(r"\w+", "\n".join(
            [page, text_of("tools/reliquary.spec"), *(
                code for path, code in everything.items() if not path.startswith(but))])))
    without_tests, all_words = words("tests/"), words("-")
    for path, code in everything.items():
        said = without_tests if path in paths(*PROGRAM) else all_words
        # names are put together too: f"_finish_{site}", "api_" + address
        begun = ("__", *(word for word in said if word[-1] == "_" and len(word) > 2))
        for line, name in names_given(ast.parse(code)):
            if said[name] < 2 and not name.startswith(begun):
                yield f"{path}:{line}: {name} is used by nobody"


def api():
    """What the page asks for, the table in web.py and App's methods: the
    same three times."""
    asked = {address.rstrip("/") for address in re.findall(
        r"/api/([\w/]+)", "\n".join(i18n_check.scripts().values()))} - {"ping"}
    table = {address for n in walk(ast.parse(text_of("reliquary/web.py")))
             if isinstance(n, ast.Call) and ast.unparse(n.func) == "_routes"
             for address in n.args[0].value.split()}
    methods = {name for path in paths(*PROGRAM)
               for name in re.findall(r"def api_(\w+)", text_of(path))}
    yield from (f"the page asks for /api/{a}: not in the table" for a in sorted(asked - table))
    yield from (f"/api/{a} is asked for by nobody" for a in sorted(table - asked))
    named = {a.replace("/", "_") for a in table}
    yield from (f"api_{m}: the method or its address is missing" for m in sorted(named ^ methods))


def python():
    for path in paths(*PROGRAM, *AROUND):
        code = text_of(path)
        for line, what in [*made_nowhere(code, path), *read_by_nobody(code, ast.parse(code))]:
            yield f"{path}:{line}: {what}"
    yield from used_by_nobody()


# --- the page -----------------------------------------------------------------

def scripts():
    """What tidy.js tells of the page's scripts."""
    done = subprocess.run(
        ["node", "--expose-internals", os.path.join(ROOT, "tools", "tidy.js"),
         *(os.path.join(UI, "static", name) for name in i18n_check.scripts())],
        capture_output=True, text=True, encoding="utf-8")
    yield from (done.stdout + (done.stderr if done.returncode else "")).splitlines()


def looks():
    html, page = text_of("reliquary/ui/index.html"), "\n".join(i18n_check.scripts().values())
    css = re.sub(r"(?s)/\*.*?\*/", lambda m: "\n" * m[0].count("\n"), text_of(STYLES))
    words = set(re.findall(r"[\w-]+", html + page))
    for m in re.finditer(r"([^{};]+)\{", css):
        for name in re.findall(r"[.#][A-Za-z_][\w-]*", re.sub(r"\[.*?\]", "", m[1])):
            if name[1:] not in words:
                line = css[:m.start(1)].count("\n") + 1
                yield f"{STYLES}:{line}: nothing is {name}"
    # colours, sizes and movements with a name of their own
    said = Counter(re.findall(r"--[a-z][\w-]*", css + html + page + text_of("reliquary/sites.py")))
    said.update(re.findall(r"(?<=animation: )[\w-]+|(?<=@keyframes )[\w-]+", css))
    for name in re.findall(r"--[a-z][\w-]*|(?<=@keyframes )[\w-]+", css):
        if said[name] < 2:
            yield f"{STYLES}: {name} is used by nobody"
    ids = Counter(re.findall(r'\bid="([\w-]+)"', html))
    yield from (f"index.html: #{name} is there twice" for name, n in ids.items() if n > 1)
    there = {*ids, *re.findall(r'\bid="([\w-]+)"', page)}
    for name in sorted({*re.findall(r"""\$\$?\(["'`]#([\w-]+)""", page)} - there):
        yield f"the page has no #{name}"


# --- how much in one place ------------------------------------------------------

def sizes():
    for path in paths(*PROGRAM, *AROUND, "reliquary/ui/*.html", "reliquary/ui/static/*.js", STYLES):
        code = text_of(path)
        lines = code.count("\n")
        if lines > ROOM.get(path, LINES):
            yield f"{path}: {lines} lines"
        if not code.startswith(('"""', "/*", "//", "<!doctype")):
            yield f"{path}: doesn't begin with what it is about"
    for path in paths(*PROGRAM):
        for n in walk(ast.parse(text_of(path))):
            if isinstance(n, ast.FunctionDef) and n.end_lineno - n.lineno >= LONG:
                yield f"{path}:{n.lineno}: {n.name} has {n.end_lineno - n.lineno + 1} lines"


def main():
    parts = [python, api, looks, sizes]
    if shutil.which("node"):
        parts.append(scripts)
    else:
        print("no Node.js: the page's scripts are not looked at")
    found = [line for part in parts for line in part()]
    print("\n".join(found) if found else "all in order")
    return 1 if found else 0


if __name__ == "__main__":
    sys.exit(main())
