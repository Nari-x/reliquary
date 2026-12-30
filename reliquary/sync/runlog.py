"""How a run goes: its counters and its log, and what gallery-dl and yt-dlp
say on the way, put into plain words.
"""
import collections
import contextlib
import logging
import re
import threading
import time

from ..gdl import NotLetIn
from ..sites import SITES

PIXIV_WORK = "https://www.pixiv.net/artworks/"
PIXIV_HIDDEN = "Не найдена на Pixiv (скрыта автором или удалена): {}"
# why a work can't be had: gallery-dl's note about it -> ours
PIXIV_LOST = {
    "%s: Deleted": "Удалена с Pixiv: {}",
    "%s: 'My pixiv' locked": "Только для «My pixiv» автора: {}",
    "%s: Unknown 'limit' URL type: %s": PIXIV_HIDDEN,
    "%s: %s": PIXIV_HIDDEN,  # the site's own page has a placeholder, too
    "%s: Unable to extract Ugoira URL. Provide logged-in cookies to access "
    "it": PIXIV_HIDDEN,
    "%s": PIXIV_HIDDEN}  # the site's refusal: it doesn't say of what
# after these the site is asked for the work: a refusal comes next, or nothing
PIXIV_ASKS = ("%s: 'limit_sanity_level' warning",
              "%s: Retrieving Ugoira AJAX metadata")


class SyncState:
    def __init__(self):
        self.lock = threading.Lock()
        self.reset()

    def reset(self):
        self.running = False
        self.stop = False
        self.dry = False
        self.job = None  # "links", "files", "check", "preview"; None: the sites
        self.source = ""
        self.new = self.skipped = self.failed = self.limited = 0
        self.est = {}  # kind -> {"n": files, "bytes": estimated size}
        self.est_time = 0  # s, what the pauses between them add up to
        self.auto = False
        self.per_source = {}  # label -> new files, for the history
        self.bytes = 0
        self.started = self.finished = None
        self.wait = None  # {"site", "until"}: the pause going on now
        self.result = None  # what a job (an import) came to, for a toast
        self.log = collections.deque(maxlen=300)

    def say(self, text, level="info"):
        with self.lock:
            self.log.append({"t": time.strftime("%H:%M:%S"),
                             "level": level, "text": text})

    def pause(self, site, seconds):
        if seconds >= 3:  # shorter ones would only flicker on the page
            with self.lock:
                self.wait = {"site": site, "until": time.time() + seconds}

    def snapshot(self):
        with self.lock:
            return {"running": self.running, "dry": self.dry,
                    "job": self.job, "source": self.source, "new": self.new,
                    "skipped": self.skipped, "failed": self.failed,
                    "limited": self.limited, "bytes": self.bytes,
                    "est": {k: dict(v) for k, v in self.est.items()},
                    "est_time": self.est_time,
                    "started": self.started, "finished": self.finished,
                    "wait": dict(self.wait) if self.wait else None,
                    "result": dict(self.result) if self.result else None,
                    "log": list(self.log)}


@contextlib.contextmanager
def listening(state):
    """What gallery-dl logs meanwhile goes into the run's log."""
    tap, root = LogTap(state), logging.getLogger()
    # it tells about its pauses at DEBUG only, under the site's name
    sites = [logging.getLogger(s) for s in SITES]
    root.addHandler(tap)
    root.setLevel(logging.INFO)
    for lg in sites:
        lg.setLevel(logging.DEBUG)
    try:
        yield
    finally:
        root.removeHandler(tap)
        for lg in sites:
            lg.setLevel(logging.NOTSET)


def seconds_until(clock):
    """'HH:MM:SS' (local time, from gallery-dl's wait note) -> seconds left."""
    try:
        h, m, s = (int(x) for x in clock.split(":"))
    except ValueError:
        return 0
    now = time.localtime()
    left = (h - now.tm_hour) * 3600 + (m - now.tm_min) * 60 + s - now.tm_sec
    return left + 86400 if left < -60 else max(left, 0)


# said by gallery-dl, of no use to this program's user:
CHATTER = re.compile(
    # paging (TikTok's lists), advice for its own command-line users, a limit;
    # what a login was turned down with. All of it is said next in our words
    # (gdl/tiktok.py, _plain, gdl/logins.py and Syncer._close)
    r"retriev(ing|e) \S+/item_list page \d|^Could not decode response for this "
    r"page|could not extract any [\w ]+ for this user|^Could not extract any "
    r"posts from|^Solving JavaScript challenge$|"
    r"Register your own OAuth application|^Use '-o cursor=|"
    r"^Skipping post \d+ \(|^[\w-]+ challenge$|"
    # how it goes about a login
    r"^Refreshing (private )?access token|^Requesting guest token$|"
    r"^Initializing client transaction keys$|^Logging in as |"
    r"^(Daily|Hourly) API rate limit exceeded$|"
    r"ould not authenticate you|account is temporarily locked|"
    rf"^{NotLetIn.default}$|"
    # an animation of Pixiv's: asked for again, with the file (gdl/files.py)
    r"^\d+: Unable to retrieve Ugoira |"
    # links and whole authors without an account (Fantia, Patreon, Fanbox,
    # Fansly): normal; an account's missing login is said before. Pixiv's
    # "No 'PHPSESSID' cookie set. Can detect only non R-18 'limit_sanity_level'
    # works." too: that cookie was tried and dropped, such works are hidden
    # or deleted (said per work, see _pixiv)
    r"^no '\w+' cookie set(\.|$)|^no 'token' provided$", re.IGNORECASE)

# what it says -> the same in our words (the site, what the pattern caught)
IN_WORDS = (
    # a source with nothing in it (no own works, no likes yet)
    (r"^No results for (.+)", "{}: здесь пусто — {}", "info"),
    # Tumblr: gallery-dl's key has so many requests a day
    (r"^Aborting - Rate limit will reset at (\d+:\d+)",
     "{}: дневной лимит запросов кончился, он один на всех, кто качает через "
     "gallery-dl — обновится в {}", "warning"),
    (r"^NotFoundError: Requested |^HttpError: '404 ",
     "{}: такой страницы на сайте нет — проверь ник или ссылку", "error"),
    (r"^HttpError: '(5\d\d) ",
     "{}: у сайта неполадки (ошибка {}) — попробуй позже", "error"),
    (r"^HttpError: '429 ",
     "{}: сайт просит сделать перерыв (ответ 429) — попробуй позже", "error"),
    # (without what follows the address's "?": there may be a key in it)
    (r"^HttpError: '(4\d\d) .* for '([^'?]+)",
     "{}: сайт отказал (ответ {}) — {}", "error"),
    (r"^HttpError: LocalAddress: (.+)", "{}: {}", "error"),  # netlog.fence
    (r"^HttpError: +(?!')",
     "{}: сайт не ответил — проверь интернет или попробуй позже", "error"),
    (r"^ChallengeError: ",
     "{}: сайт прислал проверку «я не робот», программа её пройти не может — "
     "попробуй позже", "error"),
    # it is built another way than gallery-dl knows
    (r"^An unexpected error occurred: (.+?)\. Please run gallery-dl again|"
     r"^Failed to parse JSON data: +(.+)",
     "{}: ответ сайта не разобрать, похоже, он изменился — нажми «Обновить "
     "загрузчики» в «Настройках» ({})", "error"),
    (r"^Unable to retrieve Tweets from this timeline$",
     "{}: список не открылся. Лайки X показывает только их владельцу — "
     "проверь ник в аккаунте", "error"))
# and what it says of every post or file: once a run is enough
ONCE = (
    (r"^Requesting public access token$",  # DeviantArt, whole authors
     "{}: без входа в аккаунт — через публичный доступ"),
    (r"^Not allowed to view post |^Unable to download '\w+' files from |"
     r": No format available$",  # Patreon, Fantia, Fansly
     "{}: часть постов закрыта подпиской — они пропускаются"))


class LogTap(logging.Handler):
    def __init__(self, state):
        logging.Handler.__init__(self, logging.DEBUG)
        self.state = state
        self.hidden = None  # Pixiv work the app API hid, the site is asked next
        self.lost = None    # and the last one that was told of
        self.once = set()   # notes said once per run
        self.slow_said = {}  # site -> when "slow down" was last said

    def emit(self, record):
        # (once stopped, all it complains of is that)
        if record.name in ("cache", "urllib3") or self.state.stop:
            return
        with contextlib.suppress(Exception):
            text, level = self._plain(record)
            if text:
                self.state.say(text, level)

    def _plain(self, record):
        """-> (the note in plain words, or None: not worth saying; level)"""
        level, msg = record.levelname.lower(), record.msg
        args = record.args if isinstance(record.args, tuple) else ()
        site = SITES.get(record.name)
        title = site.title if site else record.name
        if record.levelno < logging.INFO:
            # a pause the site asked for (rate limit, the delay after a 429):
            # the page counts it down, so a long one doesn't look like a hang
            if msg == "Sleeping %.2f seconds (%s)" and args:
                self.state.pause(title, float(args[0]))
            return None, level
        if record.name == "pixiv" and args:
            told = self._pixiv(record, args[0])
            if told:
                return told
        text = record.getMessage()
        if CHATTER.search(text):
            return None, level
        for said, words, how in IN_WORDS:
            found = re.search(said, text)
            if found:
                return words.format(title, *filter(None, found.groups())), how
        for said, words in ONCE:
            if re.search(said, text):
                return self._once(words.format(title)), "info"
        if msg == "Waiting for %s until %s (%s)" and len(args) == 3:
            # a long wait (a minute after a 429, a rate limit's reset time)
            self.state.pause(title, seconds_until(args[1]))
            return (f"{title}: сайт просит подождать — продолжу в {args[1]}, "
                    "это не зависание", "warning")
        if msg == "%s. Using %ds delay." and len(args) == 2:
            return self._slow(title, args[1])  # DeviantArt's growing delay
        if "429 Too Many Requests" in text:
            return self._slow(title, None)
        return text, level

    def _once(self, text):
        fresh = text not in self.once
        self.once.add(text)
        return text if fresh else None

    def _pixiv(self, record, work):
        """A work that can't be had, in one line: gallery-dl takes up to five.
        None: some other note."""
        hidden, self.hidden = self.hidden, None
        if record.msg in PIXIV_ASKS:
            self.hidden = work
            return None, "warning"
        work = str(hidden if record.msg == "%s" else work)
        if record.msg not in PIXIV_LOST or not work.isdigit():
            return None
        if work == self.lost:
            return None, "warning"
        self.lost = work
        return PIXIV_LOST[record.msg].format(PIXIV_WORK + work), "warning"

    def _slow(self, title, delay):
        """A 429: said when it starts, then at most once a minute while the
        site keeps asking (the page shows every pause as a countdown)."""
        now = time.monotonic()
        last = self.slow_said.get(title)
        if last is not None and now - last < 60:
            return None, "warning"
        self.slow_said[title] = now
        if last is None:
            return (f"{title}: сайт просит не спешить (429) — делаю паузы "
                    "между запросами и продолжаю, это не зависание", "warning")
        pause = f", пауза {delay} с" if delay else ""
        return f"{title}: всё ещё просит не спешить{pause}", "warning"


class YtLog:
    """yt-dlp logger: only warnings reach the sync log (errors come back
    as exceptions and are logged once, with the video's link)."""
    def __init__(self, state):
        self.state = state

    def debug(self, msg):
        pass

    info = debug
    error = debug

    def warning(self, msg):
        if "Retrying (" in msg or "Giving up after" in msg:
            return  # a failed video is logged once anyway, with its link
        if "cookies are no longer valid" in msg or \
                "unable to extract yt initial data" in msg:
            return  # the login is over: said once, with the source's name
        if "JavaScript runtime" in msg:
            return  # (it isn't to look for one: ytdl.Client)
        self.state.say(f"YouTube: {msg}", "warning")
