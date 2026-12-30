"""Previews for the gallery: many at once, and sharper ones for big tiles."""
import collections
import contextlib
import os
import sys
import threading
import time
from concurrent.futures import ThreadPoolExecutor

from .. import crypto, media


class Views:
    """Sharper previews for big tiles (/view): the stored ones are 420 px
    wide. Made from the file itself when a tile asks, the latest kept in
    memory only, and gone when the vault locks."""
    PX = {"1": 450_000, "2": 1_300_000}
    KEEP = 64 * 1024 * 1024

    def __init__(self):
        self.lock = threading.Lock()
        self.kept, self.bytes, self.round = collections.OrderedDict(), 0, 0
        # a screenful asks at once: half the processor, and two ffmpegs
        self.turns = {"image": threading.Semaphore(
                          max(2, (os.cpu_count() or 4) // 2)),
                      "video": threading.Semaphore(2)}

    def get(self, key, kind, make):
        with self.lock:
            if key in self.kept:
                self.kept.move_to_end(key)
                return self.kept[key]
            round_ = self.round
        with self.turns[kind]:
            data = make()
        if data:
            with self.lock:
                # locked meanwhile: nothing of that vault is kept
                if round_ == self.round and key not in self.kept:
                    self.kept[key] = data
                    self.bytes += len(data)
                    while self.bytes > self.KEEP:
                        self.bytes -= len(self.kept.popitem(last=False)[1])
        return data

    def forget(self):
        with self.lock:
            self.kept.clear()
            self.bytes = 0
            self.round += 1


class Thumbs:
    """Many previews in one answer (/thumbs): at the smallest size a screen
    holds a hundred of them, and a quick turn of the wheel passes 1500 in a
    second."""
    MOST = 64  # previews in one request
    SLOW = .003  # seconds: a file that waits for the antivirus
    turns, reading, usual = threading.Lock(), 0, sys.getswitchinterval()

    def __init__(self):
        self.pool = ThreadPoolExecutor(12, thread_name_prefix="thumbs")

    def read(self, vault, ids):
        """-> for each: 4 bytes of length (0: no such preview), the jpeg."""
        def one(blob_id):
            try:
                return vault.read_small(blob_id)
            except (OSError, crypto.CorruptBlob):
                return b""
        out = []
        with self._hurry():
            for n, blob_id in enumerate(ids, 1):
                t = time.perf_counter()
                out.append(one(blob_id))
                # a file not opened for long is first looked through by the
                # antivirus, ~10 ms each: that waiting goes on side by side
                if time.perf_counter() - t > self.SLOW:
                    out += self.pool.map(one, ids[n:])
                    break
        return b"".join(part for data in out
                        for part in (len(data).to_bytes(4, "big"), data))

    @classmethod
    @contextlib.contextmanager
    def _hurry(cls):
        """Python's threads take turns, and one that is at work (a download,
        the comparison in «Повторы») gives way only when it is asked to,
        after 5 ms, on Windows 15. A preview needs a few turns: that made 90
        of them a second instead of 10 000. Less than a millisecond means at
        once. Only while previews are read: two threads at work would do
        nothing else than take turns."""
        with cls.turns:
            cls.reading += 1
            sys.setswitchinterval(.0005)
        try:
            yield
        finally:
            with cls.turns:
                cls.reading -= 1
                if not cls.reading:
                    sys.setswitchinterval(cls.usual)


class Previews:
    """Pictures smaller than their files."""

    def mime_for(self, blob_id):
        mimes = self._cached("mimes", None, lambda: {
            i["blob"]: i.get("mime")
            for i in [*self.vault.items(), *self.vault.trash_items()]})
        return mimes.get(blob_id) or "application/octet-stream"

    def view(self, blob_id, size):
        """A sharper preview of a file for a big tile, or None (/view)."""
        px, kind = Views.PX.get(size), self._kind_of(blob_id)
        if px is None or kind not in self.views.turns:
            return None
        return self.views.get((blob_id, size), kind,
                              lambda: self.still(blob_id, px))

    def _kind_of(self, blob_id):
        return self.mime_for(blob_id).partition("/")[0]

    def still(self, blob_id, px):
        """A file as a jpeg of at most px pixels, a frame of a video; None
        when it is neither a picture nor a video, or is damaged."""
        kind = self._kind_of(blob_id)
        try:
            if kind == "video":
                with self.lend(blob_id) as url:
                    return media.video_thumb(url, px)
            if kind == "image":
                with self.vault.open_blob(blob_id) as r:
                    return media.image_thumb(r.read_all(), px)[0]
        except (crypto.CorruptBlob, *media.BROKEN):
            pass
        return None

    def _shape(self, item):
        """Width / height of a file's preview, when the file's own size isn't
        known (videos from the computer): «Целиком» in the gallery lays its
        tile out by it."""
        thumb = item.get("thumb")
        if not thumb or (item.get("w") and item.get("h")):
            return None
        shapes = self._shapes  # a new one after the vault locks
        if thumb not in shapes:
            try:
                w, h = media.open_image(self.vault.read_small(thumb)).size
                shapes[thumb] = round(w / h, 4)
            except (OSError, ValueError, crypto.CorruptBlob):
                shapes[thumb] = None
        return shapes[thumb]
