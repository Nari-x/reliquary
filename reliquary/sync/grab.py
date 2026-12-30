"""One file's way into the vault: downloaded, looked at as it comes, whatever
size was promised, encrypted piece by piece, with a preview made of it.
"""
import contextlib
import io
import itertools
import shutil
import zipfile

from gallery_dl import exception
from gallery_dl.extractor.common import Extractor

from .. import dupes, media, netlog
from ..sites import VIDEO_EXT

MB = 1024 * 1024
GB = 1024 * MB
CHUNK = 256 * 1024
MAX_PICTURE = 500 * MB  # a picture is held in memory for its preview
MAX_UGOIRA = 2048 * MB  # an animation's frames, unpacked
ROOM_EVERY = 64 * MB    # how often a download looks at the free space
NO_FILE = (400, 404, 410)  # "I have no such file" (Bluesky's is a 400)


class Stop(Exception):
    """«Остановить» was pressed, or there is no room left."""


class TooBig(Exception):
    """Over a limit (the size)."""


class NotAsked(Exception):
    """Of a kind nobody wants: that wasn't known before it was opened."""


def why_not(exc):
    """What kept a file from coming, in words."""
    if not isinstance(exc, exception.HttpError):
        return str(exc)
    if exc.status in NO_FILE:
        return "такого файла на сайте уже нет"
    if exc.status:
        return f"сайт не отдал файл (ответ {exc.status})"
    # (gallery-dl writes the error's name before its words)
    return str(exc).partition(f"{netlog.LocalAddress.__name__}: ")[2] or \
        "сайт не ответил"


def _is_page(resp):
    kind = resp.headers.get("Content-Type") or ""
    return kind.lower().startswith("text/html")


def _extension(kw, resp, kind):
    """One of the extensions the app shows. An address with none (Patreon's
    pictures): the answer says what it is; only a picture or video type,
    never html."""
    ext = (kw.get("extension") or "").lower()
    if ext in media.MIME:
        return ext
    told = (resp.headers.get("Content-Type") or "").split(";")[0].strip().lower()
    return next((e for e, mime in media.MIME.items() if mime == told),
                ext if ext in VIDEO_EXT else
                "mp4" if kind == "video" else "jpg")


class Grab:
    # --- limits --------------------------------------------------------------

    def _check_room(self, size):
        """Stop the whole run before the disk drops under the reserve."""
        reserve = self.limits["free"]
        if not reserve:
            return
        free = shutil.disk_usage(self.vault.root).free
        if free - size < reserve:
            self.state.stop = True
            self.state.say(f"Стоп: на диске осталось {free / GB:.1f} ГБ, "
                           f"а в лимитах стоит запас {reserve / GB:.0f} ГБ",
                           "error")
            raise Stop()

    def _too_big(self, kind, size):
        limit = self.limits["video"]
        return kind in ("video", "short") and limit and size > limit

    def _still_fits(self, kind, written, piece):
        """Looked at while a file comes in, whatever size was promised."""
        if self._too_big(kind, written) or \
                (kind == "image" and written > MAX_PICTURE):
            raise TooBig(written)
        if written // ROOM_EVERY != (written - piece) // ROOM_EVERY:
            self._check_room(0)

    @contextlib.contextmanager
    def _incoming(self, meta, limits=None):
        """A new encrypted file, filled through write(piece). Broken off, it
        leaves nothing; whole, meta knows it. limits: those of "video" or
        "image" files (None: of neither, a file from the computer)."""
        blob, writer = self.vault.new_blob()
        written = 0

        def write(piece):
            nonlocal written
            if self.state.stop:
                raise Stop()
            written += len(piece)
            self._still_fits(limits, written, len(piece))
            writer.write(piece)
            self.state.bytes += len(piece)
        try:
            yield write
            size = writer.close()
        except BaseException:
            writer.abort()
            raise
        meta.update(blob=blob, size=size, thumb=None)

    # --- the ways a file comes ------------------------------------------------

    def _get(self, extr, url, kw):
        """The answer with the file, asked for the way gallery-dl's own
        downloader does it: with the headers and the check its extractor has
        for this file, but without what the extractor does for the site's
        pages: its pauses (Instagram: up to 12 s before each), and errors
        taken for answers (DeviantArt)."""
        last = None
        # (some of the others take a question each to find: ArtStation)
        for address in itertools.chain((url,), kw.get("_fallback") or ()):
            try:
                resp = Extractor.request(extr, address, stream=True,
                                         interval=False,
                                         headers=kw.get("_http_headers"))
            except exception.HttpError as exc:
                last = exc
                continue
            fits = kw.get("_http_validate")
            if not _is_page(resp) and (not fits or fits(resp)):
                return resp
            resp.close()
            last = RuntimeError("сайт отдал страницу вместо файла")
        raise last

    def _plain(self, meta, url, kw, extr):
        """A file with an address of its own."""
        kind, head = meta["kind"], bytearray()
        resp = self._get(extr, url, kw)
        try:
            ext = _extension(kw, resp, kind)
            length = int(resp.headers.get("Content-Length") or 0)
            if length:
                if self._too_big(kind, length):
                    raise TooBig(length)
                self._check_room(length)
            with self._incoming(meta, kind) as write:
                for piece in resp.iter_content(CHUNK):
                    write(piece)
                    if kind == "image":
                        head += piece
        finally:
            resp.close()
        head = bytes(head)
        if kind == "image":
            ext = media.picture_ext(head, ext)
        meta.update(ext=ext, mime=media.MIME.get(ext, "application/octet-stream"),
                    w=kw.get("width"), h=kw.get("height"))
        self._thumb(meta, head)

    def _ugoira(self, meta, url, kw, extr):
        """Pixiv's animation: a zip of its frames, made into a video."""
        data, resp = bytearray(), self._get(extr, url, kw)
        try:
            for piece in resp.iter_content(CHUNK):
                if self.state.stop:
                    raise Stop()
                data += piece
                if len(data) > MAX_PICTURE:
                    raise TooBig(len(data))
                self.state.bytes += len(piece)
        finally:
            resp.close()
        told = kw.get("frames") or kw.get("_ugoira_frame_data") or []
        with zipfile.ZipFile(io.BytesIO(data)) as zf:
            if sum(i.file_size for i in zf.infolist()) > MAX_UGOIRA:
                raise ValueError("архив подозрительно большой")
            names = [f["file"] for f in told] or sorted(zf.namelist())
            frames = [zf.read(name) for name in names]
        delays = [f["delay"] for f in told] or [100] * len(names)
        video = media.ugoira_to_mp4(frames, delays)
        thumb, w, h = media.image_thumb(frames[0])
        meta.update(blob=self.vault.put_bytes(video), ext="mp4",
                    size=len(video), mime="video/mp4", w=w, h=h,
                    thumb=self.vault.put_bytes(thumb),
                    phash=dupes.dhash(thumb))

    def _ytdl_video(self, meta, client, info):
        """A video yt-dlp has found the streams of (info)."""
        size = client.size(info)
        if size:
            if self._too_big("video", size):
                raise TooBig(size)
            self._check_room(size)
        day = info.get("upload_date") or ""
        if len(day) == 8:
            meta["date"] = f"{day[:4]}-{day[4:6]}-{day[6:]}T00:00:00"
        # what the site said comes first: yt-dlp's "title" of a bare
        # playlist link (a Pinterest video) is just its file name
        meta["text"] = meta["text"] or info.get("title") or ""
        meta["author"] = meta["author"] or info.get("channel") or \
            info.get("uploader") or ""
        try:
            with self._incoming(meta, "video") as write:
                ext = client.stream(info, write, lambda: self.state.stop,
                                    relay=self.relayer)
        except InterruptedError:
            raise Stop() from None
        ext = ext.lower() if str(ext).lower() in VIDEO_EXT else "mp4"
        meta.update(ext=ext, mime=media.MIME.get(ext, "video/mp4"),
                    w=info.get("width"), h=info.get("height"))
        self._thumb(meta)

    def _thumb(self, meta, head=None):
        try:
            # an imported .gif stays a picture file, even an animated one
            if meta["kind"] == "image" or (head and meta.get("ext") == "gif"):
                thumb, w, h = media.image_thumb(head)
                meta.update(w=w, h=h)
            else:
                with self.lend(meta["blob"]) as url:
                    thumb = media.video_thumb(url)
                    if media.is_video_file(meta):
                        meta["duration"] = media.video_length(url) or 0
            if thumb:
                meta["thumb"] = self.vault.put_bytes(thumb)
                meta["phash"] = dupes.dhash(thumb)
        except Exception as exc:
            self.state.say(f"Без превью {meta['url'] or meta.get('filename')}: "
                           f"{exc}", "warning")
