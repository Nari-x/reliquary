"""What ffmpeg reads through the app: a file of the vault, or a stream of a
site, each at a random address of its own on the local server (web.py)."""
import contextlib
import itertools
import os
import re
import secrets
import threading
import time
from concurrent.futures import Future
from urllib.parse import urljoin, urlparse

import requests

from . import netlog
from .sites import local_host

CHUNK = 256 * 1024
MAX_PLAYLIST = 50 * 1024 * 1024  # a list of a video's pieces (text)
MAX_PIECE = 200 * 1024 * 1024    # (it is held in memory)
# pieces under way besides the one ffmpeg waits for. One after another they
# came at 2.8 MB/s over a line that gives 4.5
AHEAD = 2
PAUSES = (1, 3, 10)  # s, before a piece that broke off is asked for again
CUT = requests.exceptions.ChunkedEncodingError  # in the middle of a file
BROKE_OFF = requests.ConnectionError, requests.Timeout, CUT


def _why(exc):
    return "связь оборвалась" if isinstance(exc, CUT) else \
        "сайт долго не отвечал" if isinstance(exc, requests.Timeout) else \
        str(exc)


def _whole(chunks, most):
    data = bytearray()
    for chunk in chunks:
        data += chunk
        if len(data) > most:
            raise ValueError("видео по кусочкам: кусок или плейлист "
                             "подозрительно большой")
    return bytes(data)


def _aside(work, *args):
    """work(*args) in a thread the program doesn't wait for when it ends."""
    future = Future()

    def run():
        try:
            future.set_result(work(*args))
        except Exception as exc:
            future.set_exception(exc)
    threading.Thread(target=run, daemon=True).start()
    return future


class Stream:
    """A site's stream for ffmpeg: a file, or a playlist (HLS) and all the
    pieces it lists, over the same connections."""

    def __init__(self, headers, cookies, proxy, stopped):
        # identity: the bytes go on as they are, with their own length
        self.headers = dict(headers or {}, **{"Accept-Encoding": "identity"})
        self.cookies, self.proxy, self.stopped = cookies, proxy, stopped
        self.line, self.lock = requests.Session(), threading.Lock()
        # by the name each address has on the local server:
        self.urls = {}     # the site's own address
        self.after = {}    # pieces only: the names of the next ones
        self.coming = {}   # pieces under way: a Future
        self.lost = {}     # what didn't come: why
        self.over = False  # a piece was given up: no use to go on

    def ask(self, name, span):
        """The site's answer, its bytes still to come. A refusal is an error,
        and a site out of order as good as no answer."""
        with netlog.fence(self.proxy):
            resp = self.line.get(
                self.urls[name], stream=True, timeout=60, cookies=self.cookies,
                headers=dict(self.headers, Range=span) if span
                else self.headers,
                proxies={"http": self.proxy, "https": self.proxy}
                if self.proxy else None)
        if resp.status_code >= 400:
            resp.close()
            raise (requests.HTTPError if resp.status_code < 500 else
                   requests.ConnectionError)(
                f"{resp.status_code} {resp.reason}")
        return resp

    def file(self, name, span):
        """-> (the answer, its bytes as they come)"""
        resp = self.ask(name, span)
        self.lost.pop(name, None)

        def passing():
            with resp:
                try:
                    yield from resp.iter_content(CHUNK)
                except requests.RequestException as exc:
                    # ffmpeg may well take what it has got for the whole
                    self.lost[name] = _why(exc)
                    raise
        return resp, passing()

    def piece(self, name, span):
        """The same for a piece of the playlist, but whole: ffmpeg goes on
        without one that isn't, and the video would have a hole there. The
        next ones are set about meanwhile."""
        with self.lock:
            for one in (name, *self.after[name]):
                if one not in self.coming:
                    self.coming[one] = _aside(self._fetch, one, span)
            mine = self.coming[name]
        resp, body = mine.result()
        self.coming.pop(name, None)
        return resp, iter((body,))

    def _fetch(self, name, span):
        for pause in (0, *PAUSES):
            self._rest(pause)
            if self.over or self.stopped():
                break
            try:
                with self.ask(name, span) as resp:
                    body = _whole(resp.iter_content(CHUNK), MAX_PIECE)
                self.lost.pop(name, None)
                return resp, body
            except (requests.RequestException, ValueError) as exc:
                self.lost[name] = _why(exc)
                if not isinstance(exc, BROKE_OFF):
                    break  # another try would hear the same
        self.over = True
        raise OSError("not to be had")

    def _rest(self, seconds):
        until = time.monotonic() + seconds
        while (left := until - time.monotonic()) > 0 and not self.stopped():
            time.sleep(min(left, .2))


class Relay:
    """Addresses for ffmpeg, each good for one stream."""

    @contextlib.contextmanager
    def lend(self, blob_id):
        """The address where ffmpeg reads one file, good until the `with`
        ends. Any program of the user can see the command line it is on: with
        the access key there it could read the whole open vault."""
        rid = secrets.token_urlsafe(24)
        self.lent[rid] = blob_id
        try:
            yield f"http://127.0.0.1:{self.port}/lent/{rid}"
        finally:
            del self.lent[rid]

    # ffmpeg joins YouTube's picture and sound, but it can't use a socks
    # proxy (nor the Windows one) and its connections bypass «Журнал
    # соединений». So it reads both from here, and the app fetches them
    # itself, through the proxy that was set when the download started.
    def relay_open(self, url, headers=None, cookies=None, proxy=None,
                   stopped=lambda: False):
        """-> (the address for ffmpeg, the Stream: for relay_close)"""
        stream = Stream(headers, cookies, proxy, stopped)
        return self._address(stream, url)[1], stream

    def relay_close(self, stream):
        """The end of its addresses. -> why something of it didn't come (for
        the log), or None: ffmpeg has had all of it."""
        stream.over = True
        for name in stream.urls:
            self.relays.pop(name, None)
        stream.line.close()
        return next(iter(stream.lost.values()), None)

    def _address(self, stream, url):
        """-> (its name, the whole of it)"""
        name = secrets.token_urlsafe(24)  # no other key comes with it (lend)
        self.relays[name], stream.urls[name] = stream, url
        # keep the original's file extension (seg.ts, index.m3u8): ffmpeg
        # refuses playlist pieces whose address has none it knows
        parsed = urlparse(url)
        ext = os.path.splitext(parsed.path)[1]
        if not re.fullmatch(r"\.\w{1,5}", ext):  # YouTube: ...?file=seg.ts
            m = re.search(r"\.(\w{1,5})(?:&|$)", parsed.query)
            ext = "." + m.group(1) if m else ""
        return name, f"http://127.0.0.1:{self.port}/relay/{name}{ext}"

    def relay_read(self, name, span=None):
        """What stands at such an address: (status, headers, the bytes in
        chunks); an OSError when it can't be had."""
        stream = self.relays[name]
        try:
            resp, chunks = (stream.piece if name in stream.after
                            else stream.file)(name, span)
            first = next(chunks, b"")
            chunks = itertools.chain((first,), chunks)
            # a playlist is told by its first bytes, not by the address (a
            # piece's address can look like a playlist's)
            if first.lstrip().startswith(b"#EXTM3U"):
                text = _whole(chunks, MAX_PLAYLIST).decode(errors="replace")
                body = self.relay_playlist(stream, text, resp.url).encode()
                return 200, {"Content-Type": "application/vnd.apple.mpegurl",
                             "Content-Length": len(body)}, (body,)
        except (requests.RequestException, ValueError) as exc:
            stream.lost[name] = _why(exc)
            raise OSError("not to be had") from exc
        return resp.status_code, {title: resp.headers.get(title) for title in (
            "Content-Type", "Content-Length", "Content-Range",
            "Accept-Ranges")}, chunks

    def relay_playlist(self, stream, text, base):
        """An HLS playlist (YouTube's videos come that way): every piece it
        lists becomes a relay address too, so ffmpeg never fetches a piece
        from the internet by itself."""
        def local(link):
            link = urljoin(base, link.strip())
            there = urlparse(link)
            # a site's playlist has no business in the home network
            if there.scheme not in ("http", "https") or \
                    local_host(there.hostname):
                raise ValueError("плейлист ведёт на локальный адрес")
            name, address = self._address(stream, link)
            stream.after[name] = ()
            return name, address

        out, row = [], []
        for line in text.splitlines():
            if line.startswith("#"):
                line = re.sub(r'URI="([^"]+)"',
                              lambda m: f'URI="{local(m.group(1))[1]}"', line)
            elif line.strip():
                name, line = local(line)
                row.append(name)
            out.append(line)
        # parts of one file are asked for by ffmpeg alone: it knows which
        if not re.search("#EXT-X-(BYTERANGE|STREAM-INF)", text):
            for i, name in enumerate(row, 1):
                stream.after[name] = row[i:i + AHEAD]
        return "\n".join(out) + "\n"
