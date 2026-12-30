"""What is done with a file a site hands out: put into the vault's own terms,
held until its post is whole, passed over when it is there already or over a
limit, and otherwise fetched (grab.py).
"""
import contextlib
import os
import re
import time
from urllib.parse import urlparse

from gallery_dl import exception

from .. import gdl, netlog, ytdl
from ..sites import OTHER, VIDEO_EXT, local_host
from ..vault import post_of
from .grab import MB, NO_FILE, NotAsked, Stop, TooBig, why_not
from .runlog import YtLog

STREAK = 40  # this many already-saved files in a row -> the rest is old
ODD_FILES = 20  # so many files nobody could read in a row: the site changed
# what fetching a file needs of all that gallery-dl tells about it
KEPT = ("extension", "width", "height", "frames", "_fallback",
        "_http_validate", "_ugoira_frame_data", "_ytdl_manifest", "_ytdl_extra")
# size guesses when the site gives none and the vault has too few samples
DEFAULT_SIZE = {("twitter", "image"): 0.6 * MB, ("twitter", "video"): 15 * MB,
                ("twitter", "gif"): 1.5 * MB, ("pixiv", "image"): 2.5 * MB,
                ("pixiv", "gif"): 4 * MB, ("artstation", "image"): 1.1 * MB,
                ("pinterest", "image"): 1.4 * MB,
                ("pinterest", "video"): 4 * MB}
KIND_SIZE = {"image": 2 * MB, "video": 20 * MB, "gif": 3 * MB,
             "short": 10 * MB}  # (YouTube's)

_CONTROLS = re.compile("[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]")


def text_of(value, limit):
    if value is None:
        return ""
    text = (value if isinstance(value, str) else str(value))[:limit]
    try:
        text.encode()
    except UnicodeEncodeError:
        # half an emoji (the site cut the text in its middle) has no bytes
        # and goes; two halves side by side make one again
        text = text.encode("utf-16-le", "surrogatepass") \
            .decode("utf-16-le", "ignore")
    return _CONTROLS.sub("", text)


def _number(value, default=None):
    """An int out of a site's value (None / default when it is not one)."""
    if isinstance(value, bool):
        return default
    try:
        return int(value)
    except (TypeError, ValueError, OverflowError):  # (1e999 is endless)
        return default


def _side(value):
    """A picture's width or height, or None."""
    n = _number(value, 0)
    return n if 0 < n < 1_000_000 else None


class Files:
    """ctx: what the files of the source being walked need to know (made by
    Syncer._open)."""

    def _file(self, ctx, url, kw, extr):
        """gallery-dl has found a file: its address and what is known of it."""
        if self.state.stop:
            raise exception.StopExtraction()
        if ctx.get("part") is not extr:
            # a profile's next part (posts, then reposts) is its own list,
            # newest first again: "N known files in a row" starts over
            ctx["part"], self.streak = extr, 0
        try:
            read = self._read(ctx, url, kw)
        except Exception as exc:
            # one odd post is no reason to lose the rest of the list; a row
            # of them is: the site has changed
            ctx["odd"] = ctx.get("odd", 0) + 1
            if ctx["odd"] > ODD_FILES:
                raise
            ctx["seen"] = None  # which post it was is unknown (see _gone)
            self.state.failed += 1
            self.state.say(f"{ctx['site'].title}: файл поста не разобрать, "
                           f"пропущен ({exc.__class__.__name__}: {exc})",
                           "error")
            return
        ctx["odd"] = 0
        if read is None:
            return
        kind, meta, size = read
        # the same file twice in one post (Patreon hands a picture out as
        # the post's image, its large image and its inline picture)
        post = post_of(meta)
        if ctx.get("seen") is not None:
            ctx["seen"].add(post)
        if self.post_urls[0] != post:
            self.post_urls = (post, set())
        if url in self.post_urls[1]:
            return
        self.post_urls[1].add(url)
        # a copy: gallery-dl fills the same dictionary anew for the post's
        # next file, and this one may be fetched after that (_offer, the list
        # of an estimate)
        kept = {name: kw[name] for name in KEPT if name in kw}
        kept["_http_headers"] = ctx["site"].headers(kw)

        def fetch():
            with gdl.aside(extr):  # (a file that didn't come is counted)
                self._fetch(meta, url, kept, extr)
        self._offer(ctx, meta, kind, size, fetch)

    def _post(self, ctx, kw):
        """The site's list has come to a post. It is there, though nothing of
        it may be for us: closed to this login, of a kind not asked for."""
        if ctx.get("seen") is not None:
            with contextlib.suppress(Exception):  # (not every one is a post)
                ctx["seen"].add(post_of(
                    self._meta(ctx, ctx["site"].describe(kw))))

    def _read(self, ctx, url, kw):
        """-> (kind, vault item, its size: see _estimate), or None: a file
        that isn't asked for."""
        site = ctx["site"]
        kind = site.kind(kw)
        if kind is None or kind not in ctx["kinds"]:
            return None
        if site is OTHER:
            # an unknown site may point anywhere: not into the home network
            host = urlparse(url[5:] if url.startswith("ytdl:") else url).hostname
            if local_host(host):
                self.state.say(f"Пропущен файл с локального адреса: {host}",
                               "warning")
                return None
            netlog.link_owner(host, ctx.get("origin") or "")
            kw = dict(kw, _url=url)
        meta = self._meta(ctx, site.describe(kw))
        return kind, meta, self._estimate(site, kind, kw)

    def _meta(self, ctx, d):
        """What a site says about a file, as a vault item. The values are
        the site's, so they are forced into the types the app and the page
        count on: text is text, a number is a number."""
        site = ctx["site"]
        d["post_id"] = text_of(d.get("post_id"), 200)
        d["num"] = _number(d.get("num"), site.first_num)
        d["count"] = min(max(1, _number(d.get("count"), 1)), 1_000_000)
        d["author"] = text_of(d.get("author"), 300)
        d["author_name"] = text_of(d.get("author_name"), 300)
        d["text"] = text_of(d.get("text"), 20_000)
        d["url"] = text_of(d.get("url"), 2000)
        d["tags"] = [text_of(t, 200) for t in d.get("tags") or []
                     if isinstance(t, (str, int))][:500]
        d["date"] = text_of(d["date"], 40) \
            if isinstance(d.get("date"), str) else None
        if not d["url"] and ctx.get("link", "").startswith("https://"):
            d["url"] = ctx["link"]  # the pasted link is the post's page
        if "origin" in d:
            d["origin"] = text_of(d.get("origin"), 40)
        if ctx["source"].startswith("author-") and not ctx.get("name"):
            ctx["name"] = d["author_name"] or d["author"]
        d.update(key=f"{site.prefix}:{d['post_id']}:{d['num']}",
                 site=site.id, source=ctx["source"], account=ctx["acc"])
        return d

    # --- how big will it be? ---------------------------------------------------

    def _averages(self):
        """{(site, kind): bytes} of the files saved so far"""
        sums = {}
        for it in self.vault.items():
            s = sums.setdefault((it["site"], it["kind"]), [0, 0])
            s[0] += it.get("size") or 0
            s[1] += 1
        return {k: s / n for k, (s, n) in sums.items() if n >= 5}

    def _estimate(self, site, kind, kw):
        """-> (bytes most likely, bytes at least). A guess is good for a sum,
        but no reason to skip the file."""
        least = likely = 0
        with contextlib.suppress(Exception):  # the site's data, any shape
            least = max(0, int(site.size(kw)))
            likely = int(site.likely(kw))
        return likely or least or int(
            self.avg.get((site.id, kind)) or DEFAULT_SIZE.get(
                (site.id, kind)) or KIND_SIZE[kind]), least

    # --- is it taken? -------------------------------------------------------------

    def _offer(self, ctx, meta, kind, size, fetch):
        """A site that doesn't say how many files a post has (Fanbox,
        Fantia, Patreon, the other sites): its files wait until the post is
        whole (gallery-dl hands one post's files out in a row), then go on
        knowing their number: a post over the limit is skipped whole rather
        than its first files taken, and the viewer can say «2 из 5»."""
        if ctx["site"].counts_files:
            return self._take(ctx, meta, kind, size, fetch)
        held = ctx.get("held")
        if held and post_of(held[0][0]) != post_of(meta):
            self._release(ctx)
        ctx.setdefault("held", []).append((meta, kind, size, fetch))

    def _release(self, ctx):
        """The held post goes on (see _offer)."""
        held = ctx.pop("held", [])
        for meta, *_ in held:
            meta["count"] = len(held)
        for file in held:
            self._take(ctx, *file)

    def _old(self, ctx, key):
        """Is it here already, or was it opened before and left out (YouTube's
        only: see Vault.pass_over), and would be again?"""
        explicit = ctx.get("explicit")
        # a link asked for by hand also brings back a file deleted earlier
        if (self.vault.has if explicit else self.vault.known)(key):
            self.state.skipped += 1
            return True
        size, lines = (not explicit and self.vault.passed(key)) or (None, 0)
        if size == 0:  # the site refused it
            return not ctx["thorough"]
        if not size or lines != self.limits["lines"] or \
                not self._too_big("video", size):
            return False
        self.state.limited += 1
        return True

    def _take(self, ctx, meta, kind, size, fetch):
        """The common part for one file: already saved? over a limit? dry
        run? Then fetch() it into the vault."""
        st = self.state
        if self._old(ctx, meta["key"]):
            self.streak += 1
            if not ctx["full"] and self.streak >= STREAK:
                ctx["stopped_early"] = True
                st.say("Дальше уже скачано — стоп")
                raise exception.StopExtraction()
            return
        self.streak = 0
        if not ctx.get("explicit") and self._too_many(meta):
            return
        # limits before the estimate too, so "Посчитать объём" shows what
        # will really be downloaded
        likely, least = size
        if self._too_big(kind, least):
            return self._limited(meta, least)
        if st.dry:
            if meta["key"] in self.met:
                return  # it is in two of the lists: it comes once
            self.met.add(meta["key"])
            est = st.est.setdefault(kind, {"n": 0, "bytes": 0})
            est["n"] += 1
            est["bytes"] += self.limits["video"] \
                if self._too_big(kind, likely) else likely
            st.est_time += ctx["site"].pace
            if self.counting is not None:
                self.counting.append((meta, kind, size, fetch))
            return
        meta.update(self._place(), kind=kind)
        try:
            self._check_room(least)
            fetch()
        except (Stop, exception.StopExtraction):
            raise exception.StopExtraction() from None
        except NotAsked:
            return
        except TooBig as exc:
            return self._limited(meta, exc.args[0])
        except ytdl.Enough:
            raise  # not this file's fault, and the next would hear the same
        except Exception as exc:
            st.failed += 1
            ctx["no_file"] += getattr(exc, "status", 0) in NO_FILE
            where = meta["url"] or ctx.get("link") or meta["key"]
            st.say(f"Не скачалось {where}: {why_not(exc)}", "error")
            return
        # what fetch() learnt on the way is the site's word as well
        meta["w"], meta["h"] = _side(meta.get("w")), _side(meta.get("h"))
        meta["text"] = text_of(meta.get("text"), 20_000)
        meta["author"] = text_of(meta.get("author"), 300)
        self.vault.add_item(meta)
        st.new += 1

    def _place(self):
        """The next file's place in the gallery: newest runs first, and in a
        run the order the site has them in."""
        self.position += 1
        return {"order": self.run_no * 10_000_000 - self.position,
                "run": self.run_no, "added": time.time()}

    def _too_many(self, meta):
        """Posts with more files than the site's limit (Pixiv manga of
        100-200 pages, or anything but single pictures) are skipped whole,
        counted once per post."""
        limit, count = self.limits["post"].get(meta["site"], 0), meta["count"]
        if not limit or count <= limit:
            return False
        if post_of(meta) not in self.big_posts:
            self.big_posts.add(post_of(meta))
            self.state.limited += 1
            self.state.say(f"Пропущен пост из {count} файлов (лимит "
                           f"{limit}): {meta['url']}", "warning")
        return True

    def _limited(self, meta, size):
        self.state.limited += 1
        if meta.get("kind") == "image":
            self.state.say(f"Пропущена картинка больше {size // MB} МБ: "
                           f"{meta['url']}", "warning")
            return
        self.state.say(f"Пропущено видео {size / MB:.0f} МБ (больше лимита): "
                       f"{meta['url']}", "warning")

    def _fetch(self, meta, url, kw, extr):
        """The way this file comes into the vault."""
        if url.startswith(gdl.BY_PAGE):
            url = gdl.on_page(extr, url, kw)
        if url.startswith("ytdl:"):
            if kw.get("_ytdl_manifest") and kw.get("_fallback"):
                # a site's video as a playlist of pieces (Pinterest, Fansly)
                # with a plain file next to it: the file, no yt-dlp or ffmpeg
                # needed (Fansly's pieces also want CloudFront cookies)
                url, *rest = kw["_fallback"]
                ext = os.path.splitext(urlparse(url).path)[1][1:]
                self._plain(meta, url, {
                    **kw, "_fallback": rest,
                    "extension": ext if ext.lower() in VIDEO_EXT else "mp4"},
                    extr)
                return
            # Patreon's videos want its referer on every piece, and the login
            extra = kw.get("_ytdl_extra") or {}
            client = ytdl.Client(
                (c for c in extr.session.cookies if c.domain), self.proxy,
                YtLog(self.state), extra.get("http_headers"))
            self._ytdl_video(meta, client, client.resolve(url[5:]))
        elif meta["site"] == "pixiv" and meta["kind"] == "gif":
            self._ugoira(meta, url, kw, extr)
        else:
            self._plain(meta, url, kw, extr)
