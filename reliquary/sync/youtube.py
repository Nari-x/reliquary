"""YouTube's part of a run. Its lists are read with the account's login; its
videos are asked for without one, not too often; its Shorts are told from the
ordinary videos.
"""
import contextlib
import logging
import time

from gallery_dl import exception

from .. import cookietxt, gdl, ytdl
from .grab import NotAsked, Stop, TooBig
from .runlog import YtLog
from .walk import AUTH_FAILED, FAILED, NOT_LET_IN

IN_A_ROW = 10  # so many videos that didn't come: it isn't about the videos
LONGEST = 180  # s: no Short is longer
USUAL = 48     # s: a Short whose length the list doesn't tell
LATE = 10      # so many new ones may have come to a list while it is read
MIXED = "mixed"  # a list with both kinds in it, to be told apart
WITHOUT_SHORTS = "&bp=wgYCEAE%3D"  # its page with «Videos» chosen on top
TABS = {"video": "videos", "short": "shorts"}  # a channel's
CHANGED = ("видео не приходят одно за другим, похоже, сайт изменился — нажми "
           "«Обновить загрузчики» в «Настройках» или попробуй позже")


class Shorts:
    """Which of a list are Shorts? The list doesn't say, and the length
    doesn't: 168 of 393 videos were as short and ordinary. But YouTube gives
    the same list without them, too (others), in the same order: what should
    have been there by now, and isn't, is one."""

    def __init__(self, others):
        self.others, self.ids, self.at = others, set(), 0
        self.blind = False  # it broke off

    def kind(self, entry):
        """"video" or "short" of the list's next one; None: can't tell"""
        self.at += 1
        if (entry.get("duration") or 0) > LONGEST:
            return "video"
        try:
            while entry["id"] not in self.ids and not self.blind and \
                    len(self.ids) < self.at + LATE:
                self.ids.add(next(self.others)["id"])
        except StopIteration:
            pass
        except Exception:
            self.blind = True
        if entry["id"] in self.ids:
            return "video"
        # (nothing in it at all: maybe there is no such list any more)
        return None if self.blind or not self.ids else "short"


class Playlist:
    """A walk through YouTube's lists, each newest first; Collector's place
    (walk.py) is taken by it. lists: (address, the kind of all in it, or
    MIXED, or None: it doesn't matter). on_video(what the list tells of a
    video, its kind or None: not known)."""

    def __init__(self, connect, lists, on_video):
        self.connect, self.lists, self.on_video = connect, lists, on_video
        self.status, self.login_refused, self.known = 0, None, None
        self.client = None

    def run(self):
        why = None
        try:
            client = self.client = self.connect()
            for url, kind in self.lists:
                with contextlib.suppress(exception.StopExtraction):
                    self._walk(client, url, kind)
        except Exception as exc:
            why = str(exc) or exc.__class__.__name__
        known = self.client and self.client.known()
        if known is False:  # to a stranger one's own list "does not exist"
            self.known, self.login_refused = False, NOT_LET_IN
            self.status = AUTH_FAILED
        elif why:
            self.status = FAILED
            logging.getLogger("youtube").error(f"YouTube: {why}")
        else:
            self.known = known
        return self.status

    def _walk(self, client, url, kind):
        shorts = Shorts(client.entries(url + WITHOUT_SHORTS)) \
            if kind == MIXED else None
        for entry in client.entries(url):
            self.on_video(entry, shorts.kind(entry) if shorts else kind)


class Guest:
    """How a run asks for videos: as somebody without a login. With one,
    YouTube tells the streams only to its own player (a program would need a
    JavaScript engine), and an account that takes many may be closed."""

    def __init__(self, connect, state, pace):
        self.connect, self.state, self.client = connect, state, None
        self.pace = pace  # s from one video to the next
        self.next, self.failed, self.told = 0, 0, False
        self.over = ""  # why YouTube gives no more in this run

    @contextlib.contextmanager
    def turn(self):
        """A video's turn: `as` the client to ask with."""
        if self.over:
            raise ytdl.Enough(self.over)
        self._wait()
        self.client = self.client or self.connect()
        try:
            yield self.client
        except (Stop, TooBig, NotAsked, ytdl.Refused, ytdl.NotYet):
            self.failed = 0  # an answer, even so
            raise
        except ytdl.Enough as exc:
            self.over = str(exc)
            raise
        except Exception:
            self.failed += 1
            if self.failed < IN_A_ROW:
                raise
            self.over = CHANGED
            raise ytdl.Enough(CHANGED) from None
        self.failed = 0

    def _wait(self):
        left = self.next - time.monotonic()
        if left > 0:
            if not self.told:
                self.told = True
                self.state.say(f"YouTube: не больше одного видео в {self.pace} "
                               "секунд — кто берёт чаще, тому он закрывает "
                               "доступ на час")
            self.state.pause("YouTube", left)
            gdl.rest(left)
        self.next = time.monotonic() + self.pace


class YouTube:
    def _tube(self, src, ctx):
        """What will go through a source of YouTube's."""
        site, st, kinds = ctx["site"], self.state, src["kinds"]
        if src["source"].startswith("list-") or \
                ctx["explicit"] and "/playlist?" in src["url"]:
            ctx["listed"] = []  # (see _into_collection)

        def lists():
            if not src["source"].startswith("author-"):
                # (an estimate shows how many there are of each)
                yield src["url"], MIXED \
                    if st.dry or len(kinds) == 1 else None
                return
            for kind in kinds:
                if not st.stop:
                    self.streak = 0  # its own list, newest first again
                    yield f"{src['url']}/{TABS[kind]}", kind

        def video(entry, kind):
            if st.stop:
                raise exception.StopExtraction()
            if kind and kind not in kinds:
                return
            unsure, kind = not kind and len(kinds) == 1, kind or kinds[0]
            if kind == "short":
                entry["duration"] = entry.get("duration") or USUAL
            size = self._estimate(site, kind, dict(
                entry, kind=kind, lines=self.limits["lines"]))
            meta = self._meta(ctx, site.describe(entry))
            if ctx["listed"] is not None:
                ctx["listed"].append(meta["key"])
                ctx["title"] = walk.client.title
            self._take(ctx, meta, kind, size,
                       lambda: self._tube_video(ctx, meta, unsure))
        walk = Playlist(lambda: self._youtube(src["acc"]), lists(), video)
        return walk

    def _youtube(self, acc):
        """The account, for its lists."""
        cookies = ((acc or {}).get("fields") or {}).get("cookies", "")
        return ytdl.Client(cookietxt.unpack(cookies), self.proxy,
                           YtLog(self.state))

    def _stranger(self):
        return ytdl.Client((), self.proxy, YtLog(self.state),
                           lines=self.limits["lines"])

    def _tube_video(self, ctx, meta, unsure):
        """One video into the vault. unsure: the list couldn't tell whether it
        is a Short, and only one kind is wanted."""
        meta["kind"] = "video"  # once it is here, a Short is one too
        try:
            with self.guest.turn() as client:
                info = client.resolve(meta["url"])
                if unsure and (info.get("media_type") == "short") != \
                        ("short" in ctx["kinds"]):
                    raise NotAsked()
                if info.get("live_status") in (
                        "is_live", "is_upcoming", "post_live"):
                    # ffmpeg would record it for as long as it goes on
                    raise ytdl.NotYet("идёт прямой эфир, запись возьмётся "
                                      "после него")
                if not meta["text"]:  # a link: nothing was known of it yet
                    meta.update(self._meta(ctx, ctx["site"].describe(info)))
                self._ytdl_video(meta, client, info)
        except (TooBig, ytdl.Refused) as exc:
            # opening it again would take a turn and tell the same
            self.vault.pass_over(
                meta["key"], exc.args[0] if isinstance(exc, TooBig) else 0,
                self.limits["lines"])
            raise
