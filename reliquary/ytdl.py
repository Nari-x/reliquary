"""YouTube (and gallery-dl's "ytdl:" links) through yt-dlp as a library.

yt-dlp only finds the stream urls; the bytes are read here and go straight
into an encrypted blob. A separate video + audio pair is merged by ffmpeg
into a fragmented mp4 on a pipe, so no plain copy is ever written to disk.
The login's cookies stay in memory as well (no cookie file).
"""
import contextlib
import math
import re

import requests

from . import media, netlog

FORMAT = "bv*[ext=mp4][vcodec!*=av01]+ba[ext=m4a]/b[ext=mp4]/bv*+ba/b"
CHUNK = 256 * 1024


class Refused(Exception):
    """The site doesn't give this video, and won't the next time either."""
    status = 410  # as good as "no such file" (sync/grab.NO_FILE)


class NotYet(Exception):
    """It isn't there yet: a premiere, a broadcast that goes on."""


class Enough(Exception):
    """YouTube gives no more for now, whichever video it is asked for."""


# what yt-dlp (that is, YouTube) says of a video or a list -> in our words
IN_WORDS = (
    (Enough, r"not a bot|captcha", "проверка «я не робот», программа её пройти "
     "не может — остальное возьмётся в следующий раз"),
    (Enough, r"rate-limited|HTTP Error 429", "просит сделать перерыв, обычно "
     "на час — остальное возьмётся в следующий раз"),
    (Refused, r"private video", "видео закрыто автором"),
    (Refused, r"members-only|channel's members|join this channel",
     "видео только для спонсоров канала"),
    (Refused, r"confirm your age|age-restricted|inappropriate for some users",
     "видео 18+, его YouTube отдаёт только своему проигрывателю"),
    (Refused, r"in your country", "видео закрыто для твоей страны"),
    (Refused, r"requires payment|premium members", "видео платное"),
    (Refused, r"DRM protected", "видео защищено от скачивания"),
    (Refused, r"video (is )?(unavailable|not available|no longer available)|"
     r"been (removed|terminated)|recording is not available",
     "видео удалено или закрыто"),
    (NotYet, r"^premieres in|will begin in|begin shortly",
     "видео ещё не вышло"),
    (RuntimeError, r"requested format is not available",
     "видео нет ни в одном из известных программе форматов"),
    (RuntimeError, r"incomplete data", "не отдал список до конца — остальное "
     "возьмётся в следующий раз"),
    (RuntimeError, r"playlist does not exist",
     "такого списка нет, или его видит только хозяин"),
    (RuntimeError, r"HTTP Error 404",
     "такой страницы на сайте нет — проверь ник или ссылку"))


def _in_words(exc):
    """yt-dlp's error as one of ours. What nobody foresaw keeps its words,
    but for the advice on yt-dlp's own command line."""
    text = re.sub(r"^(ERROR: )?(\[[\w:+]+\] ([^\s:]+: )?)?", "", str(exc))
    for kind, said, words in IN_WORDS:
        if re.search(said, text, re.I):
            return kind(words)
    return RuntimeError(re.split(
        r"[.;]? +(?:please report this|use --|see  ?https|you might want)",
        text, maxsplit=1, flags=re.I)[0].strip())


def _in_pieces(part):
    """Is it an HLS stream: a playlist of short pieces, not a file?"""
    return str(part.get("protocol") or "").startswith("m3u8")


def _tube_format(lines):
    """YouTube's streams: in pieces rather than as files, which it refuses now
    and then with a 403 (yt-dlp#18323). lines: no taller than that (0: the
    best there is), by the width too: a wide film's 1440p is 2560 x 1066.
    «Premium» is the same 1080p again, at twice the size."""
    few = f"[width<=?{math.ceil(lines * 16 / 9)}][format_note!*=?Premium]" \
        if lines else ""
    return (f"bv*[protocol^=m3u8][vcodec!*=av01]{few}+ba[protocol^=m3u8]/"
            f"bv*[vcodec!*=av01]{few}+ba[ext=m4a]/bv*{few}+ba/bv*+ba/b")


def _videos(info):
    """The entries of a list, or of the lists in it: a channel's front page
    is one of its tabs."""
    for entry in info.get("entries") or ():
        if entry and "entries" in entry:
            yield from _videos(entry)
        elif entry and entry.get("id"):
            yield entry


def _bytes(part, formats):
    """How big a stream is, or 0. Nobody says it of pieces (yt-dlp's guess is
    twice too much), but most have a twin: a file of the same picture in the
    same coding, or of the sound."""
    if not _in_pieces(part):
        return part.get("filesize") or part.get("filesize_approx") or 0

    def picture(f):
        return ((f.get("vcodec") or "none")[:2], f.get("width"),
                f.get("height"), f.get("dynamic_range"))
    if "Premium" in str(part.get("format_note")):
        return 0  # (the only one with none)
    return max((f["filesize"] for f in formats if f.get("filesize")
                and f.get("ext") in ("mp4", "webm", "m4a")
                and picture(f) == picture(part)
                and not str(f.get("vcodec")).startswith("av01")
                and (part.get("vcodec") != "none" or f["ext"] == "m4a")),
               default=0)


def _user(name, handle, uid=""):
    """As an account keeps it (sites.Site.account_name), or None."""
    return {"id": uid or "", "account": (handle or "").lstrip("@"),
            "name": name} if name else None


class Client:
    """lines: YouTube's own videos, up to so many lines (_tube_format); None:
    a link to a video on another site."""

    def __init__(self, cookies=(), proxy=None, log=None, headers=None,
                 lines=None):
        import yt_dlp  # here, not at the top: slow, and only videos need it
        netlog.watch_socks()  # before its first connection
        self.errors = yt_dlp.utils.YoutubeDLError
        params = {"quiet": True, "no_warnings": True, "noprogress": True,
                  "skip_download": True, "format": FORMAT, "color": "never",
                  "cachedir": False,  # nothing in the user's profile folder
                  # it would look for one of these programs (deno) in PATH
                  # and in the current folder, and start it
                  "js_runtimes": {},
                  "extract_flat": "in_playlist", "lazy_playlist": True,
                  # deleted and private videos stay out, as on the site: they
                  # would be counted, and tried, on every run
                  "compat_opts": {"no-youtube-unavailable-videos"},
                  # a page of a list that doesn't come is an error, not its end
                  "extractor_args": {"youtube": {
                      "raise_incomplete_data": ["yes"]}},
                  "logger": log}
        if headers:  # added to yt-dlp's own (a site's referer)
            params["http_headers"] = {str(k): str(v)
                                      for k, v in dict(headers).items()}
        if proxy:
            params["proxy"] = proxy
        if lines is not None:
            params["format"] = _tube_format(lines)
        if lines:  # what is above comes last, if there is nothing below
            params["format_sort"] = [f"res:{lines}"]
        self.ydl = yt_dlp.YoutubeDL(params)
        for cookie in cookies:
            self.ydl.cookiejar.set_cookie(cookie)
        self.login, self.proxy = self._login(), proxy
        # of the list that was read last: whose it is, what it is called
        self.owner = self.title = None

    def _login(self):
        return any(c.name == "LOGIN_INFO" for c in self.ydl.cookiejar)

    def known(self):
        """Does YouTube know the login it was given? It takes this cookie of
        it back when it doesn't. None: there was no login."""
        return self._login() if self.login else None

    def whose(self):
        """Whose login it is, once its own list was read. The list says so on
        top; if it doesn't, the menu under YouTube's avatar does. None: nobody
        could tell, and a name isn't worth an error."""
        if self.owner or not self.login:
            return self.owner
        with contextlib.suppress(Exception):
            tube = self.ydl.get_info_extractor("YoutubeTab")
            menu = tube._call_api("account/account_menu", {}, "account")
            me = menu["actions"][0]["openPopupAction"]["popup"][
                "multiPageMenuRenderer"]["header"]["activeAccountHeaderRenderer"]
            return _user(tube._get_text(me, "accountName"),
                         tube._get_text(me, "channelHandle"))
        return None

    @contextlib.contextmanager
    def _asking(self):
        try:
            yield
        except self.errors as exc:
            raise _in_words(exc) from None

    def entries(self, url):
        """Videos of a playlist / channel tab, newest first (flat infos). A
        link to one video gives just that one, of which nothing but the id is
        known yet: also when it was playing in a list (…&list=…)."""
        one = self.ydl.get_info_extractor("Youtube").get_temp_id(url)
        if one:
            yield {"id": one}
            return
        with self._asking():
            try:
                info = self.ydl.extract_info(url, download=False,
                                             process=False)
            except self.errors as exc:
                if re.search(r"does not have an? \w+ tab", str(exc)):
                    return  # a channel without Shorts, say
                raise
            self.owner = _user(info.get("channel"), info.get("uploader_id"),
                               info.get("channel_id"))
            self.title = info.get("title")
            yield from _videos(info)

    def playlists(self):
        """The login's own playlists and those it has saved: {id: title}"""
        with self._asking():
            info = self.ydl.extract_info(
                "https://www.youtube.com/feed/playlists", download=False,
                process=False)
            found = {}
            for one in filter(None, info.get("entries") or ()):
                lid = re.search(r"/playlist\?list=([\w-]+)", one.get("url") or "")
                if lid:
                    found[lid[1]] = one.get("title")
            return found

    def resolve(self, url):
        """Full info of one video with the chosen formats."""
        with self._asking():
            return self.ydl.extract_info(url, download=False)

    def size(self, info):
        """In bytes, or 0: nobody knows."""
        sizes = [_bytes(part, info.get("formats") or ())
                 for part in info.get("requested_formats") or [info]]
        return sum(sizes) if all(sizes) else 0

    def stream(self, info, write, stopped, relay):
        """Feed the video's bytes to write(chunk); -> extension. relay: the
        App. ffmpeg doesn't go online itself, it reads picture and sound from
        the app's local server, which fetches them through the app's own
        connection and proxy."""
        parts = info.get("requested_formats")
        # one HLS stream (a site's video as a playlist of pieces): reading
        # info["url"] as a file would save the playlist text, not the video
        if not parts and not _in_pieces(info):
            self._plain(info, write, stopped)
            return info.get("ext") or "mp4"
        if not media.ffmpeg():
            raise RuntimeError("ffmpeg не найден в PATH: без него видео "
                               "YouTube не склеить со звуком" if parts else
                               "ffmpeg не найден в PATH: без него видео из "
                               "кусочков (HLS) не собрать")
        # HLS pieces (.ts) carry AAC sound in ADTS frames, which mp4 can't
        # hold as they are
        maps = ["-map", "0:v:0", "-map", "1:a:0" if parts else "0:a:0?"]
        if _in_pieces((parts or [info])[-1]):
            maps += ["-bsf:a", "aac_adtstoasc"]
        inputs, streams, failed = [], [], ""
        try:
            for p in parts or [info]:
                local, one = relay.relay_open(
                    p["url"], p.get("http_headers"), self.ydl.cookiejar,
                    self.proxy, stopped)
                streams.append(one)
                inputs += [*media.RELAY_INPUT, "-i", local]
            media.pour([*inputs, *maps, "-c", "copy", "-movflags",
                        "frag_keyframe+empty_moov+default_base_moof",
                        "-f", "mp4", "pipe:1"], write,
                       lambda: stopped() or any(s.over for s in streams))
        except media.FfmpegError as exc:
            failed = str(exc)
        except InterruptedError:
            pass  # whose doing it was, see below
        finally:
            lost = [relay.relay_close(one) for one in streams]
        if stopped():
            raise InterruptedError()
        # what didn't come says more than ffmpeg's "5XX"; and ffmpeg may not
        # mind: it leaves a missing piece out
        why = next(filter(None, lost), None)
        if why:
            raise RuntimeError(f"не удалось скачать видео: {why}"[:400])
        if failed:  # (never with the local address)
            raise RuntimeError(re.sub(r"http://127\.0\.0\.1:\d+/\S*",
                                      "<локальный сервер>", failed)[-300:])
        return "mp4"

    def _plain(self, info, write, stopped):
        proxies = {"http": self.proxy, "https": self.proxy} \
            if self.proxy else None
        with requests.get(info["url"], headers=info.get("http_headers"),
                          cookies=self.ydl.cookiejar, proxies=proxies,
                          stream=True, timeout=60) as resp:
            resp.raise_for_status()
            for chunk in resp.iter_content(CHUNK):
                if stopped():
                    raise InterruptedError()
                write(chunk)
