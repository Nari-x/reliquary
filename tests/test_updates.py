"""New versions: of the downloaders, of the program itself."""
import hashlib
import io
import json
import os
import shutil
import subprocess
import sys
import zipfile
from types import SimpleNamespace as NS

import requests

from common import PW, ROOT, new_app, raises, test, tmp
from reliquary import loaders, update
from reliquary.server import ApiError
import sign


@test
def downloaders_update_from_pypi():
    """«Обновить загрузчики»: a newer wheel is checked by sha256, unpacked
    beside (never over) the one in use and taken at the next start; a
    broken one falls back to the built-in. A made-up package, no internet."""
    libs = os.path.join(tmp, "libs")

    def wheel(files):
        buf = io.BytesIO()
        with zipfile.ZipFile(buf, "w") as zf:
            for name, text in files.items():
                zf.writestr(name, text)
        return buf.getvalue()
    meta = {"demo_pkg-2.0.dist-info/METADATA": "Name: demo-pkg\nVersion: 2.0\n"}
    good = wheel({"demo_pkg/__init__.py": "VALUE = 2\n", **meta,
                  "demo_pkg-2.0.data/scripts/run": "x"})
    pypi = {}

    class Resp:
        def __init__(self, body):
            self.body = body

        def raise_for_status(self):
            pass

        def json(self):
            return self.body

        def iter_content(self, n):
            yield self.body

        def close(self):
            pass

    class Session:
        def __init__(self):
            self.asked = []

        def get(self, url, **kw):
            self.asked.append(url)
            return Resp(pypi[url])

    def publish(body, digest=None, url=None):
        url = url or loaders.FILES + "packages/demo_pkg-2.0-py3-none-any.whl"
        pypi[loaders.INDEX.format("demo-pkg")] = {
            "info": {"version": "2.0"},
            "urls": [{"packagetype": "sdist", "filename": "demo_pkg-2.0.tar.gz"},
                     {"packagetype": "bdist_wheel", "url": url,
                      "filename": "demo_pkg-2.0-py3-none-any.whl",
                      "digests": {"sha256": digest or hashlib.sha256(body).hexdigest()}}]}
        pypi[url] = body

    real = loaders.PROJECTS
    loaders.PROJECTS = {"demo-pkg": "demo_pkg"}
    said = []
    try:
        # a file that doesn't match its sha256, odd paths, a foreign host:
        # nothing is staged
        for body, digest, url in ((good, "0" * 64, None),
                                  (wheel({"demo_pkg/__init__.py": "", "../evil.py": "x", **meta}), None, None),
                                  (good, None, "https://evil.example/demo.whl")):
            publish(body, digest, url)
            row = loaders.update(libs, session=Session())[0]
            assert row["status"] == "error" and row["error"], row
            assert not os.path.exists(os.path.join(libs, "demo-pkg.next"))
        assert not os.path.exists(os.path.join(tmp, "evil.py"))
        # a good one: staged for the next start, not over what runs now
        publish(good)
        s = Session()
        row = loaders.update(libs, session=s)[0]
        assert row["status"] == "staged" and row["latest"] == "2.0", row
        assert loaders.status(libs)["demo-pkg"]["next"] == "2.0"
        assert not os.path.exists(os.path.join(libs, "demo-pkg"))
        assert not os.path.exists(os.path.join(libs, "demo-pkg.next", "demo_pkg-2.0.data"))
        assert all(u.startswith(("https://pypi.org/", loaders.FILES)) for u in s.asked)
        assert loaders.update(libs, session=Session())[0]["status"] == "fresh"
        # the next start takes it, first on sys.path
        assert loaders.activate(libs, said.append) == {"demo-pkg": "2.0"}
        import demo_pkg
        assert demo_pkg.VALUE == 2 and loaders.status(libs)["demo-pkg"]["updated"]
        sys.path.remove(os.path.join(libs, "demo-pkg"))
        loaders._forget_module("demo_pkg")
        # it has imported once: later starts use it without importing it
        # (yt-dlp is slow), and «О программе» still knows it is the update
        assert loaders.activate(libs, said.append) == {"demo-pkg": "2.0"}
        assert "demo_pkg" not in sys.modules and not said
        assert loaders.status(libs)["demo-pkg"]["updated"]
        assert "demo_pkg" not in sys.modules
        sys.path.remove(os.path.join(libs, "demo-pkg"))
        # under another Python it is tried again
        with open(os.path.join(libs, "demo-pkg", loaders.TRIED), "w") as f:
            f.write("another python")
        assert loaders.activate(libs, said.append) == {"demo-pkg": "2.0"}
        assert "demo_pkg" in sys.modules
        sys.path.remove(os.path.join(libs, "demo-pkg"))
        loaders._forget_module("demo_pkg")
        # a version that doesn't start: dropped, the built-in stays
        broken = wheel({"demo_pkg/__init__.py": "this is not python(\n",
                        "demo_pkg-3.0.dist-info/METADATA": "Name: demo-pkg\n"})
        loaders._stage(libs, "demo-pkg", "demo_pkg", broken, "3.0")
        assert loaders.activate(libs, said.append) == {}
        assert said and "demo-pkg" in said[0]
        assert "demo_pkg" not in sys.modules and not os.path.exists(os.path.join(libs, "demo-pkg"))
        assert all("demo-pkg" not in p for p in sys.path)
        # «Вернуть встроенные»: libs is emptied at the next start
        publish(good)
        loaders.update(libs, session=Session())
        loaders.activate(libs, said.append)
        sys.path.remove(os.path.join(libs, "demo-pkg"))
        loaders._forget_module("demo_pkg")
        assert loaders.reset(libs) and loaders.status(libs)["reset"]
        assert loaders.activate(libs) == {} and not os.path.exists(libs)
    finally:
        loaders.PROJECTS = real
        loaders._forget_module("demo_pkg")


@test
def a_gallery_dl_built_another_way_is_no_end_of_the_program():
    """It has the program's own things in it (gdl). In a newer one without
    what TikTok's lists stand on, it reads those itself; one without the rest
    isn't taken at all, and the built-in one goes on."""
    import gallery_dl
    shim = f"""
import os
__path__ = [{os.path.dirname(gallery_dl.__file__)!r}]
with open(os.path.join(__path__[0], "__init__.py"), encoding="utf-8") as f:
    exec(f.read())
from .extractor import tiktok, tumblr
"""
    start = """
import sys
from reliquary import loaders
used = loaders.activate(sys.argv[1], lambda text: None)
from gallery_dl import extractor
from reliquary import fetch, sites
sites.SITES["tiktok"].configure(None)
found = extractor.find("https://www.tiktok.com/@me/liked")
assert fetch.gdl.known(found) is None
print(len(used), type(found).__module__)
"""
    running = []
    for gone, told in (("", "1 reliquary.gdl.tiktok"),
                       ("tiktok.TiktokPaginationRequest", "1 gallery_dl.extractor.tiktok"),
                       ("tiktok.TiktokPaginationCursor", "1 gallery_dl.extractor.tiktok"),
                       ("tiktok.TiktokExtractor.rehydration_data_cache", "1 reliquary.gdl.tiktok"),
                       ("tumblr.TumblrLikesExtractor", "0 reliquary.gdl.tiktok")):
        libs = os.path.join(tmp, f"libs-{gone or 'whole'}")
        package = os.path.join(libs, "gallery-dl", "gallery_dl")
        os.makedirs(package)
        with open(os.path.join(package, "__init__.py"), "w", encoding="utf-8") as f:
            f.write(shim + (f"del {gone}\n" if gone else ""))
        open(os.path.join(libs, "gallery-dl", ".ok"), "w").close()
        running.append((gone, told, subprocess.Popen(
            [sys.executable, "-c", start, libs], cwd=ROOT, text=True, encoding="utf-8",
            stdout=subprocess.PIPE, stderr=subprocess.PIPE)))
    for gone, told, one in running:
        out, err = one.communicate(timeout=60)
        assert out.strip() == told, (gone, out, err[-400:])


class FakeGitHub:
    """A requests.Session that has only what a release has."""
    def __init__(self, files):
        self.files, self.asked = files, []

    def __enter__(self):
        return self

    def __exit__(self, *a):
        pass

    def get(self, url, **kw):
        self.asked.append(url)
        body = self.files.get(url)

        class Answer(NS):
            __enter__ = lambda s: s
            __exit__ = lambda s, *a: None

            def raise_for_status(s):
                if s.status_code != 200:
                    raise ValueError(f"{s.status_code}")
        return Answer(status_code=404 if body is None else 200, url=url,
                      json=lambda: json.loads(body),
                      iter_content=lambda n: (body[i:i + n] for i in range(0, len(body), n)))


def made_release(version, folder, key_path, keys, portable=b"", notes=""):
    """The files tools/release.py makes, signed by tools/sign.py -> FakeGitHub"""
    shutil.rmtree(folder, ignore_errors=True)
    os.makedirs(folder)
    files = {f"Reliquary-{version}-setup.exe": b"setup" * 9000,
             f"Reliquary-{version}-portable.zip": portable}
    for name, body in files.items():
        with open(os.path.join(folder, name), "wb") as f:
            f.write(body)
    with open(os.path.join(folder, update.SUMS), "w", newline="\n") as f:
        f.writelines(f"{hashlib.sha256(b).hexdigest()}  {n}\n" for n, b in files.items())
    sign.sign(folder, key_path, PW, keys)
    out = {update.LATEST: json.dumps({
        "tag_name": f"v{version}", "body": notes, "published_at": "2027-01-02T03:04:05Z",
        "assets": [{"name": n, "size": len(b)} for n, b in files.items()]}).encode()}
    for name in os.listdir(folder):
        with open(os.path.join(folder, name), "rb") as f:
            out[f"{update.FILES}v{version}/{name}"] = f.read()
    return FakeGitHub(out)


@test
def update_only_with_the_authors_signature():
    work = os.path.join(tmp, "upd")
    os.makedirs(work)
    # the key: made once, its public half goes into the program's code
    module, key = os.path.join(work, "update.py"), os.path.join(work, "key", "k.pem")
    with open(module, "w") as f:
        f.write("X = 1\nKEYS = ()\n")
    keys = (sign.new(key, PW, module),)
    assert f'KEYS = ("{keys[0]}",)' in open(module).read()
    assert b"ENCRYPTED" in open(key, "rb").read()
    raises(SystemExit, sign.new, key, PW, module)                  # never over the old one
    raises(SystemExit, sign.new, key + "2", PW, module)
    other = os.path.join(work, "other", "k.pem")
    with open(module, "w") as f:
        f.write("KEYS = ()\n")
    stranger = (sign.new(other, PW, module),)

    hub = made_release("1.10", os.path.join(work, "rel"), key, keys, notes="<b>new</b>")
    for now, newer in (("1.9", True), ("1.10", False), ("1.10.0", False), ("2.0", False)):
        got = update.check(hub, current=now)
        assert got["newer"] is newer and got["version"] == "1.10", (now, got)
    assert got["notes"] == "<b>new</b>" and got["page"].endswith("/releases/tag/v1.10")
    assert got["kind"] == "page"  # run by Python: never replaces anything
    assert update.check(FakeGitHub({}), current="1.0")["version"] == ""  # nothing released
    for tag in ("v1.0/../../x", "latest", "v1", None):
        raises(ValueError, update.check, FakeGitHub(
            {update.LATEST: json.dumps({"tag_name": tag}).encode()}))

    real, down = update.KEYS, os.path.join(work, "down")
    base = f"{update.FILES}v1.10/"
    try:
        update.KEYS = keys
        seen = []
        path = update.fetch(hub, "1.10", "setup", down, progress=seen.append)
        assert open(path, "rb").read() == b"setup" * 9000 and seen[-1] == 45000
        asked = len(hub.asked)
        assert update.fetch(hub, "1.10", "setup", down) == path    # already here
        assert len(hub.asked) == asked + 2 and all(u.startswith("https://github.com/Nari-x/")
                                                   for u in hub.asked[-2:])
        os.remove(path)
        raises(update.Stopped, update.fetch, hub, "1.10", "setup", down, stopped=lambda: True)

        def refused(**changed):
            files = dict(hub.files)
            for name, body in changed.items():
                files[base + {"sums": update.SUMS, "sig": update.SIGNATURE,
                              "exe": "Reliquary-1.10-setup.exe"}[name]] = body
            raises(ValueError, update.fetch, FakeGitHub(files), "1.10", "setup", down)
            assert not os.listdir(down), os.listdir(down)
        refused(exe=b"evil" * 9000)                                # not the signed file
        evil = f"{hashlib.sha256(b'evil').hexdigest()}  Reliquary-1.10-setup.exe\n".encode()
        refused(exe=b"evil", sums=evil)                            # its own sums
        refused(sig=b"")
        refused(sig=b"not base64 \xff")
        bad = made_release("1.10", os.path.join(work, "rel2"), other, stranger)
        refused(exe=b"setup" * 9000, sums=bad.files[base + update.SUMS],
                sig=bad.files[base + update.SIGNATURE])            # another's key
        refused(sums=None)                                         # nothing there
        # an old release under a new number: its signed names say 1.10
        old = {u.replace("v1.10/", "v9.0/"): b for u, b in hub.files.items()}
        raises(ValueError, update.fetch, FakeGitHub(old), "9.0", "setup", down)
        update.KEYS = ()
        raises(ValueError, update.fetch, hub, "1.10", "setup", down)
    finally:
        update.KEYS = real
    # a file changed after the sums were made is not signed
    with open(os.path.join(work, "rel", "Reliquary-1.10-setup.exe"), "ab") as f:
        f.write(b"!")
    raises(SystemExit, sign.sign, os.path.join(work, "rel"), key, PW, keys)


@test
def update_of_a_portable_copy():
    """The files are swapped whole or not at all; the vaults stay."""

    def tree(folder):
        return {os.path.relpath(os.path.join(r, f), folder).replace("\\", "/"):
                open(os.path.join(r, f), "rb").read()
                for r, _, fs in os.walk(folder) for f in fs}
    work = os.path.join(tmp, "swap")
    target = os.path.join(work, "Reliquary")
    for name, body in (("Reliquary.exe", "old"), ("_internal/a.pyd", "old"),
                       ("_internal/gone.pyd", "old"), ("portable", ""),
                       ("vault/vault.json", "mine"), ("my notes.txt", "mine")):
        os.makedirs(os.path.dirname(os.path.join(target, name)), exist_ok=True)
        with open(os.path.join(target, name), "w") as f:
            f.write(body)
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        for name in ("Reliquary.exe", "_internal/a.pyd", "_internal/b.pyd", "LICENSE.txt"):
            z.writestr("Reliquary/" + name, "new")
        z.writestr("Reliquary/portable", "")
    path = os.path.join(work, "p.zip")
    with open(path, "wb") as f:
        f.write(buf.getvalue())
    folder = os.path.join(target, update.FOLDER)
    new = update.unpack(path, folder)
    before = {k: v for k, v in tree(target).items() if not k.startswith("update/")}
    # a file in use: everything goes back
    if sys.platform == "win32":
        with open(os.path.join(target, "_internal", "a.pyd")):
            raises(OSError, update.swap, new, target, .2)
        after = {k: v for k, v in tree(target).items() if not k.startswith("update/")}
        assert after == before, after
    update.swap(new, target)
    update.clean(target).join(20)
    assert tree(target) == {
        "Reliquary.exe": b"new", "_internal/a.pyd": b"new", "_internal/b.pyd": b"new",
        "LICENSE.txt": b"new", "portable": b"", "vault/vault.json": b"mine",
        "my notes.txt": b"mine"}, tree(target)
    assert update.clean(target) is None
    for name in ("../evil.exe", "Reliquary/../../evil.exe", "Other/x"):
        with zipfile.ZipFile(path, "w") as z:
            z.writestr("Reliquary/Reliquary.exe", "new")
            z.writestr(name, "evil")
        raises(ValueError, update.unpack, path, folder)
    assert not any("evil" in f for _, _, fs in os.walk(work) for f in fs)


@test
def update_from_the_page():
    app = new_app("update")
    work = os.path.join(tmp, "from-the-page")
    os.makedirs(work)
    key, module = os.path.join(work, "k.pem"), os.path.join(work, "m.py")
    with open(module, "w") as f:
        f.write("KEYS = ()\n")
    keys = (sign.new(key, PW, module),)
    hub = made_release("9.1", os.path.join(work, "rel"), key, keys)
    real = (update.KEYS, update.kind, update.launch, requests.Session)
    done = []
    try:
        update.KEYS = keys
        requests.Session = lambda: hub
        got = app.api_update({"action": "check"})
        assert got["newer"] and got["kind"] == "page"
        raises(ApiError, app.api_update, {"action": "start"})      # only the page
        app.api_open({"url": got["page"]})
        raises(ApiError, app.api_open, {"url": "https://github.com/evil/x/releases"})
        update.kind = lambda: "setup"
        update.launch = lambda how, path, folder: done.append((how, os.path.basename(path)))
        app.updater.close = lambda: done.append("closed")
        assert app.api_update({"action": "check"})["size"] == 45000
        app.syncer.state.running = True                            # not in mid-download
        raises(ApiError, app.api_update, {"action": "start"})
        app.syncer.state.running = False
        app.api_update({"action": "start"})
        app.updater._thread.join(20)
        assert done == [("setup", "Reliquary-9.1-setup.exe"), "closed"], (done, app.updater.state)
        assert app.api_update({"action": "state"})["stage"] == "restart"
        # something began while it was coming: told, nothing closes
        app.updater.busy = lambda: "Подожди конца бэкапа"
        app.api_update({"action": "start"})
        app.updater._thread.join(20)
        st = app.api_update({"action": "state"})
        assert st["stage"] == "error" and "бэкапа" in st["error"] and len(done) == 2, st
        raises(ApiError, app.api_update, {"action": "nope"})
        hub.files.clear()
        assert app.api_update({"action": "check"})["version"] == ""
    finally:
        update.KEYS, update.kind, update.launch, requests.Session = real
        app.shutdown()
