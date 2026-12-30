"""What the tests share: a temporary folder, apps on vaults of their own, sites
and servers played by the test, pieces of the page run in Node.

Nothing here reaches the user's vault, the internet or the screen.
"""
import contextlib
import io
import json
import os
import shutil
import socket
import subprocess
import sys
import tempfile
import threading
import time
import urllib.error
import urllib.request
import warnings
import webbrowser
import zlib
from functools import partial
from http.client import HTTPMessage, responses
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from types import SimpleNamespace as NS
from unittest.mock import patch
from urllib.parse import parse_qsl

import requests
from gallery_dl import exception
from gallery_dl.extractor.twitter import TwitterAPI
from PIL import Image

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, ROOT)
sys.path.append(os.path.join(ROOT, "tools"))  # sign.py, i18n_check.py

import i18n_check  # noqa: E402
from reliquary import fetch, media, vault, ytdl  # noqa: E402
from reliquary.gdl import base  # noqa: E402
from reliquary.server import App  # noqa: E402
from reliquary.sites import SITES  # noqa: E402
from reliquary.sync.walk import login_refused  # noqa: E402

# nothing may pop up on the user's screen: the export opens its folder in
# Explorer, «Открыть на сайте» a browser tab
os.startfile = lambda *a, **k: None
webbrowser.open = lambda *a, **k: True
# and a new vault speaks Russian, whatever this Windows does
windows_speaks, vault.system_lang = vault.system_lang, lambda: "ru"

# the tests' own servers by name, no DNS server is asked: site.x.com is a
# site's own address, nas.example a stranger's name that leads to this computer
_lookup = socket.getaddrinfo
socket.getaddrinfo = lambda host, *a, **k: _lookup(
    "127.0.0.1" if str(host).endswith((".example", "site.x.com")) else host, *a, **k)

# tiny videos of every kind a site hands out (two seconds of a test picture
# with a tone): the trimmed ffmpeg of the build can't make them itself
MEDIA = os.path.join(HERE, "media")
PW, PW2 = "correct horse 1", "battery staple 2"
tmp = tempfile.mkdtemp(prefix="lv-test-")
TESTS = {}  # name -> function, as their files are read


def test(fn):
    assert fn.__name__ not in TESTS, f"two tests are called {fn.__name__}"
    TESTS[fn.__name__] = fn
    return fn


class Skip(Exception):
    """The test, or the rest of it, needs what this computer doesn't have."""


def needs(there, what):
    if not there:
        raise Skip(what)


def raises(kind, fn, *args, **kwargs):
    try:
        fn(*args, **kwargs)
    except kind as exc:
        return exc
    raise AssertionError(f"{kind.__name__} not raised")


def wait_for(job, seconds=60):
    job.wait(seconds)
    assert not job.state.running
    return job.state


def until(so, seconds=10):
    """Waits for what another thread is about to do: until(lambda: …)"""
    end = time.monotonic() + seconds
    while not so():
        assert time.monotonic() < end, "it never came"
        time.sleep(0.005)


def new_app(name):
    # a folder of its own: two tests may say the same name, and it depends on
    # -j whether they meet in one process
    app = App(os.path.join(tempfile.mkdtemp(prefix=name + "-", dir=tmp), "vault"))
    app.api_create({"password": PW})
    app.vault.update_settings({"min_free_gb": 0})
    return app


def make_folder(name):
    src = os.path.join(tmp, name, "Арт")
    os.makedirs(os.path.join(src, "Кошки"))
    Image.new("RGB", (64, 48), (200, 60, 60)).save(os.path.join(src, "red.png"))
    Image.new("RGB", (30, 30), (40, 120, 200)).save(os.path.join(src, "Кошки", "кот.jpg"))
    frames = [Image.new("RGB", (20, 20), c) for c in ((255, 0, 0), (0, 255, 0))]
    frames[0].save(os.path.join(src, "Кошки", "anim.gif"), save_all=True,
                   append_images=frames[1:], duration=100, loop=0)
    open(os.path.join(src, "notes.txt"), "w").write("not media")
    return src


def run_import(app, paths, delete=False):
    app.api_import({"paths": paths, "delete": delete})
    app.syncer.wait(60)
    return app.syncer.state.snapshot()


def fake_items(v, rows):
    """Items straight into the index (no files): (key, site, author, account,
    source, date)."""
    for n, (key, site, author, acc, source, date) in enumerate(rows):
        v.add_item({"key": key, "site": site, "author": author, "author_name": "",
                    "account": acc, "source": source, "date": date, "num": 1,
                    "count": 1, "kind": "image", "text": "", "tags": [],
                    "order": 1000 - n, "blob": "0" * 32, "thumb": None,
                    "added": time.time()})


def blob_files(root):
    return sorted(os.path.join(r, f) for r, _, fs in os.walk(os.path.join(root, "blobs"))
                  for f in fs)


def flip_byte(path, at=200):
    data = bytearray(open(path, "rb").read())
    data[min(at, len(data) - 1)] ^= 1
    open(path, "wb").write(bytes(data))


def picture(fmt="PNG", size=(80, 60), color=(200, 30, 30)):
    buf = io.BytesIO()
    Image.new("RGB", size, color).save(buf, fmt)
    return buf.getvalue()


@contextlib.contextmanager
def a_site(app, found, got=None):
    """The app downloads without the internet, and is closed at the end. A
    page is not walked by gallery-dl: found(its address) gives the files on
    it, [(address, what gallery-dl tells of the file)], or them and an exit
    status; it may raise what gallery-dl raises. A file's bytes are its
    address, which goes to the list got."""
    class Walk:
        def __init__(self, url, on_file, on_post=None):
            self.url, self.on_file = url, on_file
            self.status, self.login_refused, self.known = 0, None, None

        def run(self):
            try:
                files = found(self.url)
                files, self.status = files if isinstance(files, tuple) else (files, 0)
                for url, kw in files:
                    self.on_file(url, kw, self)
            except exception.StopExtraction:
                self.status = 0
            except exception.GalleryDLException as exc:
                self.login_refused = login_refused(exc)
                self.status = exc.code
            return self.status

    def plain(meta, url, kw, extr):
        if got is not None:
            got.append(url)
        data, ext = url.encode(), kw["extension"]
        meta.update(blob=app.vault.put_bytes(data), ext=ext, size=len(data),
                    mime=media.MIME[ext], thumb=None)

    real, fetch.Collector, app.syncer._plain = fetch.Collector, Walk, plain
    try:
        yield
    finally:
        fetch.Collector = real
        app.shutdown()


# what the account's form keeps of a login, by site
LOGIN = {
    "twitter": {"username": "me", "auth_token": "t"},
    "pixiv": {"refresh_token": "r"},
    "bluesky": {"username": "me.bsky.social", "password": "x"},
    "deviantart": {"username": "me", "refresh_token": "r"},
    "tumblr": {"username": "me", "access_token": "a", "access_token_secret": "s"},
    "instagram": {"username": "me", "sessionid": "s"},
    "artstation": {"username": "me"},
    "danbooru": {"username": "me", "api_key": "k"},
    "pinterest": {"username": "me", "session": "s"},
    "fanbox": {"cookie": "c"}, "fantia": {"cookie": "c"},
    "patreon": {"cookie": "c"}, "fansly": {"token": "t"}}


def log_in(app, site, **fields):
    """The only account: the site's, a1, with a login that has worked."""
    app.vault.update_settings({"accounts": [{
        "id": "a1", "site": site, "on": True, "fields": {**LOGIN.get(site, {}), **fields},
        "user": {"id": "1234567", "account": "me", "name": "Me"}}]})
    app.vault.set_login("a1", True)


def run(app, *sites, **how):
    """A run of the sites, or of a job={…} -> (its state, the log's lines)"""
    assert app.syncer.start(sites, **how)
    st = wait_for(app.syncer)
    return st, [line["text"] for line in st.log]


LL = "https://www.youtube.com/playlist?list=LL"
SITES["youtube"].pace = 0  # (two tests have one)


@contextlib.contextmanager
def a_tube(lists, videos=None, whose=None, named=None):
    """YouTube, as ytdl.Client hands it over. lists: {address: its videos,
    [(id, seconds)], or an error}; videos: {id: what is known of it once it is
    opened, or an error}; whose: called for the owner of the login; named:
    the playlists there are, {id: title}. Gives what was asked for: addresses,
    ids."""
    asked = []

    class Client(ytdl.Client):
        def __init__(self, cookies=(), proxy=None, log=None, headers=None, lines=None):
            # who reads the lists has the login, who asks for videos hasn't
            assert ([c.name for c in cookies] == ["SID"]) is (lines is None)
            self.lines = lines

        def known(self):
            return True

        def whose(self):
            return whose()

        def playlists(self):
            asked.append("playlists")
            return dict(named)

        def entries(self, url):
            assert self.lines is None
            asked.append(url)
            self.title = (named or {}).get(url.split("list=")[-1])
            if "watch?v=" in url:  # a link: nothing is known of it but this
                yield {"id": url.split("v=")[1][:11]}
            got = lists.get(url, [])
            if isinstance(got, Exception):
                raise got
            for vid, seconds in got:
                if isinstance(seconds, Exception):
                    raise seconds
                yield {"id": vid, "title": f"{vid} in the list", "duration": seconds}

        def resolve(self, url):
            assert self.lines is not None
            vid = url.split("v=")[1]
            asked.append(vid)
            got = (videos or {}).get(vid) or {}
            if isinstance(got, Exception):
                raise got
            return {"id": vid, "media_type": "short" if vid[0] == "s" else "video", **got}

        def size(self, info):
            return info.get("filesize") or 0

        def stream(self, info, write, stopped, relay):
            write(b"video ")
            if info.get("while"):
                info["while"]()
            if stopped():
                raise InterruptedError()
            write(b"bytes")
            return info.get("ext", "mp4")

    with patch.object(ytdl, "Client", Client):
        yield asked


def cookie(name, value):
    return "\t".join((".youtube.com", "TRUE", "/", "TRUE", "2000000000", name, value))


def a_fan(name, **settings):
    """An app with an account of YouTube's"""
    app = new_app(name)
    app.syncer._thumb = lambda meta, head=None: None
    log_in(app, "youtube", cookies=cookie("SID", "x"))
    app.api_settings(settings)
    return app


def take(app, **kinds):
    app.api_settings({"sites": {"youtube": {"kinds": kinds}}})


def opened(asked):
    return [one for one in asked if "/" not in one]


class Wire(requests.adapters.BaseAdapter):
    """What a_wire puts in place of the network."""
    def __init__(self, answer):
        super().__init__()
        self.answer, self.asked = answer, []

    def send(self, request, **_):
        url, _, query = request.url.partition("?")
        self.asked.append(url)
        got = self.answer(url, dict(parse_qsl(query)), request)
        status, body, headers = (*(got or (200, a_picture_of(url))), {})[:3]
        if not isinstance(body, (bytes, str)):
            body = json.dumps(body)
        resp = requests.Response()
        resp.status_code, resp.reason = status, responses[status]
        resp.url, resp.request, resp.encoding = request.url, request, "utf-8"
        resp._content = body if isinstance(body, bytes) else body.encode()
        resp._content_consumed = True
        resp.headers.update({"Content-Length": str(len(resp._content)), **headers})
        if "Set-Cookie" in headers:  # requests takes it from here
            given = HTTPMessage()
            given["Set-Cookie"] = headers["Set-Cookie"]
            resp.raw = NS(_original_response=NS(msg=given))
        return resp

    def close(self):
        pass


def a_picture_of(url):
    n = zlib.crc32(url.encode())
    return picture(size=(40 + n % 7, 40), color=(n % 251, n // 251 % 251, 90))


def x_user(name):
    """Somebody on X, in the shape its pages have."""
    return {"__typename": "User", "rest_id": "5", "core": {
                "screen_name": name, "name": name.title(), "created_at": "Thu Dec 19 10:00:00 +0000 2019"},
            "legacy": {"description": "", "entities": {"description": {"urls": []}}},
            "location": {"location": ""}, "verification": {"verified": False},
            "privacy": {"protected": False}, "avatar": {"image_url": ""}}


def danbooru_post(n):
    src = f"https://cdn.donmai.us/original/{n}.png"
    return {"id": n, "file_ext": "png", "file_size": 4321, "image_width": 9, "image_height": 9, "rating": "g",
            "file_url": src, "large_file_url": src, "created_at": "2026-12-01T10:00:00.000-05:00", "source": "",
            "md5": "0" * 32, **{f"tag_string{part}": "" for part in (
                "", "_artist", "_character", "_copyright", "_general", "_meta")}}


@contextlib.contextmanager
def a_wire(answer):
    """Sites of the test's own, and gallery-dl at work whole: only the network
    isn't there. answer(address, its query, the request) -> status, body (a
    text, a file's bytes, or JSON) and maybe headers; None: a picture. It may
    raise what requests does. Gives the list of the addresses asked for."""
    wire = Wire(answer)
    fetch.forget_logins()  # the test before had the same ones
    with patch.object(requests.Session, "get_adapter", lambda self, url: wire), \
            patch.object(base._Time, "sleep", lambda self, seconds: None), \
            patch.object(TwitterAPI, "client_transaction", NS(
                generate_transaction_id=lambda *a, **k: "id"), create=True), \
            warnings.catch_warnings():  # (gallery-dl's Fanbox, about TLS)
        warnings.filterwarnings("ignore", "ssl.OP_NO_", DeprecationWarning)
        yield wire.asked


@contextlib.contextmanager
def a_server(answer):
    """A little server of the test's own (gives its port): the files of a
    folder, or answer(path, headers) -> (status, headers, body)"""
    class Quiet(SimpleHTTPRequestHandler):
        def log_message(self, *a):
            pass

    class Answers(Quiet):
        def do_GET(self):
            status, headers, body = answer(self.path, self.headers)
            self.send_response(status)
            for name, value in {"Content-Length": str(len(body)), **headers}.items():
                self.send_header(name, value)
            self.end_headers()
            self.wfile.write(body)

    server = ThreadingHTTPServer(("127.0.0.1", 0), partial(Quiet, directory=answer)
                                 if isinstance(answer, str) else Answers)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    try:
        yield server.server_port
    finally:
        server.shutdown()
        server.server_close()


def http(app, path, body=None, token=True, headers=None):
    req = urllib.request.Request(
        f"http://127.0.0.1:{app.port}{path}",
        data=json.dumps(body).encode() if body is not None else None,
        headers=dict({"Cookie": f"lv={app.token}"} if token else {},
                     **(headers or {})))
    try:
        with urllib.request.urlopen(req, timeout=10) as r:
            return r.status, r.read()
    except urllib.error.HTTPError as exc:
        return exc.code, exc.read()


def page_code():
    """All of the page's own scripts, one after another as it loads them."""
    return "\n".join(i18n_check.scripts().values())


NODE = r"""
const app = require("fs").readFileSync(0, "utf8");
const cut = (from, to) => {
  const i = app.indexOf(from), j = app.indexOf(to, i);
  if (i < 0 || j < 0) throw new Error("not in the page: " + (i < 0 ? from : to));
  return app.slice(i, j);
};
const bad = [], ok = (what, yes, ...more) => { if (!yes && bad.length < 20) bad.push([what, ...more]); };
(async () => {
%s
})().then(() => process.stdout.write(JSON.stringify(bad)));
"""


def in_node(code):
    """Pieces of the page at work without it. In the JavaScript given:
    cut(from, to), a piece of the page's scripts; ok(what is checked, whether
    it is so, what to show if not). Told by the output, so checks that were
    never come to fail as well."""
    needs(shutil.which("node"), "Node.js")
    res = subprocess.run(["node", "-e", NODE.replace("%s", code)], input=page_code(),
                         capture_output=True, text=True, encoding="utf-8", timeout=60)
    assert res.returncode == 0, res.stderr
    assert res.stdout == "[]", res.stdout or "the checks came to no end"
