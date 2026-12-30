"""The local web server: JSON API + decrypted media streaming for the UI.

Bound to 127.0.0.1, on a port nobody else can sit down on, with a random
per-launch token (cookie), a Host check against DNS rebinding, and
Cache-Control: no-store so the webview never writes decrypted media into its
disk cache. ffmpeg, whose command line every program of the user can read,
gets no token: an address of one file, good while it reads it (relay.py).
"""
import hmac
import json
import os
import re
import socket
import sys
import time
from html import escape
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlparse

from . import crypto
from .api.asks import ApiError
from .api.previews import Thumbs
from .vault import Locked, utf8

UI_DIR = os.path.join(os.path.dirname(__file__), "ui")
STATIC_DIR = os.path.join(UI_DIR, "static")
STATIC_TYPES = {"webp": "image/webp", "png": "image/png", "svg": "image/svg+xml",
                "woff2": "font/woff2", "js": "text/javascript; charset=utf-8",
                "css": "text/css; charset=utf-8"}
MAX_BODY = 8_000_000  # «Выбрать все»: the keys of a quarter of a million files


def _routes(names):
    """{"/api/sync/stop": "api_sync_stop"…}: App's method that answers"""
    return {f"/api/{n}": "api_" + n.replace("/", "_") for n in names.split()}


ROUTES_GET = _routes("state items suggest space history dupes netlog about")
ROUTES_POST = {"/api/ping": None, **_routes("""
    create unlock lock password restore settings accounts authors
    sync sync/stop login_check link_info preview links import
    fav collections album note record video_pos delete trash dupes/drop
    dupes/keep export copy
    backdrop backup check rekey loaders update open
    pixiv/start pixiv/code""")}
OPEN_WHEN_LOCKED = {"/api/state", "/api/create", "/api/unlock", "/api/ping",
                    "/api/restore"}
PASSIVE = {"/api/state"}  # polling must not postpone the auto-lock


class Server(ThreadingHTTPServer):
    daemon_threads = True
    # Python's default, and on Windows it means that any other program may
    # sit down on the same port next to us
    allow_reuse_address = sys.platform != "win32"
    # how many may wait at the door. The page comes for six things at once, and
    # Python's default is five: on a slow computer Windows turned the sixth
    # away, and a part of the page was missing (one start in thirteen)
    request_queue_size = 64

    def server_bind(self):
        if sys.platform == "win32":
            self.socket.setsockopt(socket.SOL_SOCKET,
                                   socket.SO_EXCLUSIVEADDRUSE, 1)
        super().server_bind()

    def handle_error(self, request, client_address):
        """The page drops a preview it no longer needs (scrolled past) or a
        video it left: the cut connection is no error to print."""
        if not isinstance(sys.exc_info()[1], ConnectionError):
            super().handle_error(request, client_address)


class Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"
    server_version = "Reliquary"

    def log_message(self, *args):
        pass

    @property
    def app(self):
        return self.server.app

    def _by_our_name(self):
        """Not by a site's name that was made to lead here (DNS rebinding)."""
        return self.headers.get("Host") == f"127.0.0.1:{self.app.port}"

    def _authorized(self, url):
        if not self._by_our_name():
            return False
        # an address has the key in it once, when the window opens the page
        token = parse_qs(url.query).get("t", [""])[0] if url.path == "/" else ""
        if not token:
            m = re.search(r"(?:^|;\s*)lv=([\w-]+)",
                          self.headers.get("Cookie", ""))
            token = m.group(1) if m else ""
        return hmac.compare_digest(token.encode(), self.app.token.encode())

    def _head(self, status, ctype, length, headers=None):
        self.send_response(status)
        for name, value in {"Content-Type": ctype, "Content-Length": length,
                            "Cache-Control": "no-store",
                            "X-Content-Type-Options": "nosniff",
                            **(headers or {})}.items():
            if value is not None:
                self.send_header(name, str(value))
        self.end_headers()

    def _send(self, status, body=b"", ctype="application/json",
              headers=None):
        self._head(status, ctype, len(body), headers)
        if self.command != "HEAD":
            self.wfile.write(body)

    def _pour(self, pieces):
        """The body, a piece at a time; whoever reads it may leave."""
        if self.command == "HEAD":
            return
        try:
            for piece in pieces:
                self.wfile.write(piece)
        except OSError:
            self.close_connection = True

    def _json(self, data, status=200):
        self._send(status, utf8(json.dumps(data, ensure_ascii=False)))

    def do_HEAD(self):
        self.do_GET()

    def do_GET(self):
        url = urlparse(self.path)
        path, query = url.path, parse_qs(url.query)
        if path.startswith(("/lent/", "/relay/")):
            return self._to_ffmpeg(path)
        if not self._authorized(url):
            return self._send(403, b"forbidden", "text/plain")
        if path == "/":
            if "t" in query:  # first open: move the token into a cookie
                return self._send(302, headers={
                    "Location": "/",
                    "Set-Cookie": f"lv={self.app.token}; HttpOnly; "
                                  "SameSite=Strict; Path=/"})
            return self._page()
        if path.startswith("/static/"):
            return self._static(path[len("/static/"):])
        if path.startswith("/blob/") or path.startswith("/thumb/"):
            return self._blob(path.rsplit("/", 1)[1])
        if path == "/thumbs":  # /thumbs?ids=<blob>,<blob>...
            return self._thumbs(query.get("ids", [""])[0])
        if path.startswith("/view/"):  # /view/<blob>?p=1|2
            return self._view(path[len("/view/"):], query.get("p", [""])[0])
        if path in ROUTES_GET:
            flat = {k: v[0] for k, v in query.items()}
            return self._call(path, ROUTES_GET[path], flat)
        return self._send(404, b"not found", "text/plain")

    def do_POST(self):
        url = urlparse(self.path)
        if not self._authorized(url):
            return self._refuse(403, b"forbidden")
        # the access cookie belongs to 127.0.0.1 on any port, so in a normal
        # browser (--browser) a page of another local program could post
        # here with it. A browser names the page a request comes from: only
        # our own page may change anything.
        origin = self.headers.get("Origin")
        if origin and origin != f"http://127.0.0.1:{self.app.port}":
            return self._refuse(403, b"forbidden")
        if url.path not in ROUTES_POST:
            return self._refuse(404, b"not found")
        try:
            length = int(self.headers.get("Content-Length") or 0)
        except ValueError:
            length = -1
        if length < 0:
            return self._refuse(400, b"bad length")
        if length > MAX_BODY:
            return self._refuse(413, b"too large")
        try:
            body = json.loads(self.rfile.read(length) or b"{}")
        except ValueError:
            return self._json({"error": "bad json"}, 400)
        if not isinstance(body, dict):  # every endpoint takes an object
            return self._json({"error": "bad json"}, 400)
        self._call(url.path, ROUTES_POST[url.path], body)

    def _refuse(self, code, text):
        """A POST turned away before its body was read. The body is read
        and dropped, or it would be taken for the next request on this
        connection; if it can't be (no sane length), the connection is
        closed."""
        try:
            length = int(self.headers.get("Content-Length") or 0)
        except ValueError:
            length = -1
        if 0 <= length <= MAX_BODY:
            self.rfile.read(length)
            return self._send(code, text, "text/plain")
        self.close_connection = True
        return self._send(code, text, "text/plain", {"Connection": "close"})

    def _call(self, path, name, arg):
        app = self.app
        if path not in PASSIVE:
            app.activity = time.time()
        if path not in OPEN_WHEN_LOCKED and not app.vault.unlocked:
            return self._json({"error": "locked", "locked": True}, 401)
        if name is None:
            return self._json({"ok": True})
        try:
            return self._json(getattr(app, name)(arg))
        except Locked:
            return self._json({"error": "locked", "locked": True}, 401)
        except ApiError as exc:
            return self._json({"error": str(exc)}, exc.status)
        except Exception as exc:
            return self._json({"error": f"{exc.__class__.__name__}: {exc}"},
                              500)

    def _static(self, name):
        """The page's scripts, styles, theme art and fonts."""
        m = re.fullmatch(r"[\w-]+\.(\w+)", name)
        file = os.path.join(STATIC_DIR, name)
        if not m or m.group(1) not in STATIC_TYPES or not os.path.isfile(file):
            return self._send(404, b"not found", "text/plain")
        with open(file, "rb") as f:
            data = f.read()
        # theme art and fonts are not private, so letting the webview cache
        # them is fine; the page's scripts and styles change with the app
        self._send(200, data, STATIC_TYPES[m.group(1)], {
            "Cache-Control": "no-cache" if m.group(1) in ("js", "css")
            else "max-age=86400"})

    def _page(self):
        with open(os.path.join(UI_DIR, "index.html"), "rb") as f:
            data = f.read()
        # in its colours from the first moment on, as the window is (run.py)
        looks = f'data-theme="{escape(str(self.app.vault.ui_theme()))}"'
        if self.app.framed:
            looks += " data-frame"
        data = data.replace(b'data-theme="coal"', utf8(looks), 1)
        # scripts only from our own files (static/*.js): text that got into
        # the page by mistake can never run as code. Styles keep
        # 'unsafe-inline' for style="" attributes, which run nothing.
        self._send(200, data, "text/html; charset=utf-8", {
            "Content-Security-Policy":
                "default-src 'self'; img-src 'self' data: blob:; "
                "media-src 'self' blob:; style-src 'self' 'unsafe-inline'; "
                "script-src 'self'; connect-src 'self'; object-src 'none'; "
                "base-uri 'none'; form-action 'self'; frame-ancestors 'none'"})

    def _to_ffmpeg(self, path):
        """/lent/<id>, /relay/<id>[.ext]: the address itself is the key, to
        this one file and only while ffmpeg reads it (App.lend, relay_open)."""
        _, what, rid = path.split("/", 2)
        rid = rid.partition(".")[0]
        lent = getattr(self.app, "lent" if what == "lent" else "relays").get(rid)
        if lent is None or not self._by_our_name():
            return self._send(403, b"forbidden", "text/plain")
        return self._blob(lent) if what == "lent" else self._relay(rid)

    def _relay(self, rid):
        """A site's stream, fetched by the app (relay.py)."""
        try:
            status, headers, pieces = self.app.relay_read(
                rid, self.headers.get("Range"))
        except OSError:  # ffmpeg is told no more; the log gets the reason
            return self._send(502, b"upstream failed", "text/plain")
        length = headers.pop("Content-Length")
        self._head(status, headers.pop("Content-Type"), length, dict(
            headers, Connection=None if length else "close"))
        if not length:
            self.close_connection = True
        self._pour(pieces)

    def _view(self, blob_id, size):
        try:
            data = self.app.view(blob_id, size)
        except Locked:
            return self._send(401, b"locked", "text/plain")
        if not data:
            return self._send(404, b"not found", "text/plain")
        self._send(200, data, "image/jpeg")

    def _thumbs(self, ids):
        ids = ids.split(",")
        if len(ids) > Thumbs.MOST:
            return self._send(400, b"too many", "text/plain")
        try:
            data = self.app.thumbs.read(self.app.vault, ids)
        except Locked:
            return self._send(401, b"locked", "text/plain")
        self._send(200, data, "application/octet-stream")

    def _blob(self, blob_id):
        app = self.app
        try:
            reader = app.vault.open_blob(blob_id)
        except Locked:
            return self._send(401, b"locked", "text/plain")
        except (FileNotFoundError, crypto.CorruptBlob):
            return self._send(404, b"not found", "text/plain")
        with reader:
            ctype = ("image/jpeg" if self.path.startswith("/thumb/")
                     else app.mime_for(blob_id))
            size = reader.size
            part = self._range(size)
            start, end = part or (0, size)
            if start >= end and size:
                return self._send(416, headers={
                    "Content-Range": f"bytes */{size}"})
            self._head(206 if part else 200, ctype, end - start, {
                "Accept-Ranges": "bytes",
                "Content-Range": f"bytes {start}-{end - 1}/{size}"
                if part else None})
            self._pour(reader.iter_range(start, end))

    def _range(self, size):
        """The bytes asked for: (first, after the last); None: all of them."""
        asked = re.match(r"bytes=(\d*)-(\d*)", self.headers.get("Range", ""))
        first, last = asked.groups() if asked and size else ("", "")
        if first:
            return int(first), min(int(last) + 1 if last else size, size)
        return (max(0, size - int(last)), size) if last else None
