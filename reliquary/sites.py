"""Every supported site in one table: what can be downloaded (likes,
bookmarks, a whole author), which login an account needs, how gallery-dl
gets that login, and how one downloaded file becomes a vault item.

The UI is drawn from public() as well, so a new site is one class here.
"""
import hashlib
import re
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime
from urllib.parse import unquote, urlparse

from gallery_dl import config as gdl_config, extractor as gdl_extractor
from gallery_dl.extractor import common as gdl_common

from . import cookietxt, gdl
from .netlog import local_host

VIDEO_EXT = {"mp4", "webm", "mov", "m4v", "mkv"}
YT_SOUND = 0.9 * 1024 * 1024  # bytes a minute, the same with any picture


def _iso(value):
    return value.isoformat() if isinstance(value, datetime) else None


def by_ext(kw):
    """image / video by the file extension (a .gif is shown as a picture)."""
    ext = (kw.get("extension") or "").lower()
    if ext in VIDEO_EXT:
        return "video"
    if ext in ("jpg", "jpeg", "png", "webp", "gif", "avif", "bmp"):
        return "image"
    return None  # text posts, html journals, audio


class Site:
    id = ""
    title = ""
    letter = ""
    prefix = ""          # item keys: "<prefix>:<post>:<num>"
    color = "#8b93a3"
    kinds = ("image",)
    # source id -> (label, url; {user} = the account's user field, default on)
    sources = {}
    # account fields: (key, label, secret, hint); "text" = multiline secret
    fields = ()
    user_field = "username"
    author_url = ""      # whole author, {id}
    author_hint = ""
    # what an address of the site begins with that is nobody's nick
    NOT_USERS = frozenset()
    author_login = False  # whole-author downloads need a logged-in account
    post_limits = ()     # choices for "skip posts with more files than N"
    # how tall videos may be, in lines (0: as tall as there are), and what a
    # minute of one takes then, in MB; quality: the choice to begin with
    qualities, quality = {}, 0
    pace = 0             # s from one file to the next (sync/youtube.py)
    # "fields": a form; "window": the site's own login page in an app window
    # (login_window.py); "both": that window takes the cookie the form asks
    # for (logins.py), and the form stays for doing it by hand
    login = "fields"
    nameless = "без имени"  # an account nobody could tell the name of
    lists = False        # its accounts have playlists (sync/playlists.py)
    note = ""            # hint under the account form
    first_num = 1        # number of a post's first file (Pixiv counts from 0)
    engine = "gdl"       # gallery-dl; "ytdl" = yt-dlp (YouTube)
    # file links that keep working for a while: an estimate's list of them
    # can be downloaded later without walking the likes again
    # (fetch.Syncer.counted); signed, short-lived ones can't
    lasting_links = True
    # gallery-dl tells how many files a post has ("count"); where it doesn't,
    # a post's files are held until it is whole (Syncer._offer), for the
    # «Большие посты» limit and for «2 из 5» in the viewer
    counts_files = True

    @property
    def domain(self):
        """x.com: where its pages are (its other hosts: netlog.OWNERS)."""
        return ".".join(self.author_url.split("/")[2].split(".")[-2:])

    def user(self, acc):
        return ((acc.get("fields") or {}).get(self.user_field) or "") \
            .strip().lstrip("@")

    def account_name(self, acc):
        nick, who = self.user(acc), acc.get("user") or {}
        if nick.startswith("id:"):  # the login window couldn't tell the
            nick = ""               # nick; gallery-dl takes the id as one
        return nick or who.get("name") or who.get("account") or (
            f"id {who['id']}" if who.get("id") else self.nameless)

    def shown_name(self, acc):
        """The user's own name for the account, if they gave one."""
        return (acc.get("label") or "").strip() or self.account_name(acc)

    def problem(self, acc, source=None):
        """Why this account can't download (None when it can)."""
        for key, label, _, _ in self.fields:
            if not (acc.get("fields") or {}).get(key):
                short = re.split(r" \(|,| —", label)[0]
                return f"не задано: {short[0].lower()}{short[1:]}"
        return None

    # "own": the account's own posts and its reposts, as far as the site has
    # them (own_url, {id} = own_id; default: the account as a whole author)
    own_url = ""

    def url(self, acc, source):
        if source == "own":
            return (self.own_url or self.author_url).format(id=self.own_id(acc))
        return self.sources[source][1].format(user=self.user(acc))

    def own_id(self, acc):
        """The account as an author id, for its own posts."""
        return self.user(acc)

    def configure(self, acc):
        """gallery-dl options for this account (acc None: no login)."""

    def prepare(self, source):
        """gallery-dl options for one source of a run, set after configure()
        and reset for the next source (reposts only for "own")."""

    def after_run(self, acc):
        """Login fields the run changed (a rotated token), or None."""
        return None

    def kind(self, kw):
        return by_ext(kw)

    def describe(self, kw):
        raise NotImplementedError

    def size(self, kw):
        """How many bytes the file will be, or be at least, when the site
        tells it (or how long it is) before the file is asked for; an error
        counts as 0."""
        return 0

    def likely(self, kw):
        """The same for the sum of an estimate, where that says too little."""
        return 0

    def headers(self, kw):
        """What a file is asked for with, besides the usual."""
        return kw.get("_http_headers")

    def author_id(self, text):
        """Whose profile a pasted link (or a bare nick) is, or None."""
        return None

    def _nick(self, text, *links):
        """The nick in a link to the site: links are the patterns its
        addresses begin with, after https:// and www."""
        address = re.sub(r"(?i)^(https?://)?(www\.|mobile\.|m\.)?", "",
                         unquote(text))
        for link in links:
            m = re.match(link, address, re.I)
            if m and m.group(1).lower() not in self.NOT_USERS:
                return m.group(1)
        return None

    def author_label(self, aid):
        return f"{self.title}: {aid}"

    def public(self):
        return {"id": self.id, "title": self.title, "letter": self.letter,
                "color": self.color, "kinds": list(self.kinds),
                "sources": [{"id": k, "label": v[0], "on": v[2]}
                            for k, v in self.sources.items()],
                "fields": [{"key": k, "label": l, "secret": bool(s),
                            "text": s == "text", "hint": h}
                           for k, l, s, h in self.fields],
                "user_field": self.user_field, "author": bool(self.author_url),
                "author_login": self.author_login,
                "author_hint": self.author_hint, "post_limits":
                list(self.post_limits), "qualities":
                list(self.qualities.items()), "lists": self.lists,
                "login": self.login, "note": self.note,
                "first_num": self.first_num}


def _field(acc, key):
    """What the account has in a login field, or ""."""
    return ((acc or {}).get("fields") or {}).get(key) or ""


def _cookie_file(host):
    """The login field for all of a site's cookies (see cookietxt.py)."""
    return ("cookies", f"Куки {host} (файл cookies.txt)", "text",
            "Поставь в браузер расширение «Get cookies.txt LOCALLY», "
            f"открой {host} (ты должен быть в аккаунте), нажми "
            "расширение → Export и вставь сюда весь текст файла.")


def _set(category, **options):
    for key, value in options.items():
        gdl_config.set(("extractor", category), key.replace("_", "-"), value)


class Twitter(Site):
    id, title, letter, prefix, color = "twitter", "X", "X", "tw", "var(--x)"
    kinds = ("image", "video", "gif")
    # "own": the account's posts and reposts (Site.url -> own_url), off by
    # default; a repost is saved as the original post (its author, its id)
    sources = {"likes": ("Лайки", "https://x.com/{user}/likes", True),
               "bookmarks": ("Закладки", "https://x.com/i/bookmarks", False),
               "own": ("Посты и репосты", None, False)}
    own_url = "https://x.com/{id}"  # the profile: see configure
    fields = (("username", "Ник (без @) — нужен для лайков", False, ""),
              ("auth_token", "Кука auth_token", True,
               "Открой x.com в браузере, где ты вошёл → F12 → «Application» "
               "(«Приложение») → Cookies → https://x.com → строка auth_token, "
               "скопируй Value."))
    author_url = "https://x.com/{id}/media"
    NOT_USERS = {"home", "i", "search", "explore", "notifications", "messages",
                 "settings", "compose", "hashtag", "intent", "share", "login",
                 "signup", "logout", "tos", "privacy", "about", "jobs"}
    author_hint = "@nick или x.com/nick"
    author_login = True
    post_limits = (0, 1, 2, 3)

    login = "both"
    nameless = "без ника"

    def account_name(self, acc):
        name = super().account_name(acc)
        return "@" + name if name == self.user(acc) else name

    def problem(self, acc, source=None):
        if not acc["fields"].get("auth_token"):
            return "не задан auth_token"
        if source == "likes" and not self.user(acc):
            return "для лайков нужен ник"
        if source == "own" and not self.user(acc):
            return "для своих постов нужен ник"
        return None

    def prepare(self, source):
        # own posts: a repost comes as the original post, under its author
        # and id. A quoted post (a post with someone else's inside, often
        # with no picture of its own) comes the same way from own posts,
        # likes and bookmarks; not from a whole author, where it would be
        # someone else's post among theirs
        own = source == "own"
        _set("twitter", retweets="original" if own else False,
             quoted=not source.startswith("author"))

    def configure(self, acc):
        token = _field(acc, "auth_token")
        _set("twitter", cookies={"auth_token": token}, cards=False,
             articles=False, twitpic=False, quoted=False, videos=True,
             text_tweets=False, ratelimit="wait", include=["posts", "reposts"])

    def kind(self, kw):
        return {"photo": "image", "video": "video",
                "animated_gif": "gif"}.get(kw.get("type"))

    def size(self, kw):
        return kw["bitrate"] * kw["duration"] / 8  # (videos and gifs only)

    def describe(self, kw):
        author = kw.get("author") or kw.get("user") or {}
        name, post = author.get("name", ""), str(kw["tweet_id"])
        return {"post_id": post, "num": kw.get("num", 1),
                "count": kw.get("count", 1), "author": name,
                "author_name": author.get("nick", ""),
                "text": kw.get("content", ""), "tags": kw.get("hashtags") or [],
                "date": _iso(kw.get("date")),
                "url": f"https://x.com/{name}/status/{post}"}

    def author_id(self, text):
        # fxtwitter.com, fixupx.com…: the same links, for Discord and the like
        nick = self._nick(
            text, r"(?:(?:[fv]x)?twitter|(?:fix(?:up|v))?x)\.com/@?(\w{1,15})")
        if nick:
            return nick
        m = re.fullmatch(r"@?(\w{1,15})", text)
        return m.group(1) if m and not text.isdigit() else None

    def author_label(self, aid):
        return f"X: @{aid}"


class Pixiv(Site):
    id, title, letter, prefix, color = "pixiv", "Pixiv", "P", "px", \
        "var(--pixiv)"
    kinds = ("image", "gif")
    sources = {"public": ("Закладки", "https://www.pixiv.net/bookmark.php",
                          True),
               "private": ("Приватные закладки",
                           "https://www.pixiv.net/bookmark.php?rest=hide",
                           True),
               "own": ("Мои работы", None, False)}
    fields = (("refresh_token", "refresh-token", True, ""),)
    author_url = "https://www.pixiv.net/users/{id}/artworks"
    author_hint = "pixiv.net/users/12345"
    author_login = True
    post_limits = (0, 1, 5, 10, 20, 50, 100, 200)
    login = "window"
    note = "Чтобы качались R-18 работы, они должны быть включены в " \
           "настройках самого Pixiv."
    first_num = 0

    def account_name(self, acc):
        user = acc.get("user") or {}
        return user.get("name") or user.get("account") or "аккаунт Pixiv"

    def problem(self, acc, source=None):
        if not acc["fields"].get("refresh_token"):
            return "не выполнен вход"
        if source == "own" and not self.own_id(acc):
            return "не известен id аккаунта — войди заново"
        return None

    def own_id(self, acc):
        return str((acc.get("user") or {}).get("id") or "")

    def configure(self, acc):
        token = _field(acc, "refresh_token") or None
        _set("pixiv", refresh_token=token, ugoira=True)

    def kind(self, kw):
        return "gif" if kw.get("type") == "ugoira" else "image"

    def describe(self, kw):
        user, post = kw.get("user") or {}, str(kw["id"])
        return {"post_id": post, "num": kw.get("num", 0),
                "count": kw.get("count", 1), "author": user.get("account", ""),
                "author_name": user.get("name", ""),
                "text": kw.get("title", ""), "tags": kw.get("tags") or [],
                "date": _iso(kw.get("date")),
                "url": f"https://www.pixiv.net/artworks/{post}"}

    def author_id(self, text):
        return self._nick(text, r"pixiv\.net/(?:en/)?users/(\d+)") or (
            text if text.isdigit() else None)

    def author_label(self, aid):
        return f"Pixiv: автор {aid}"


class Bluesky(Site):
    id, title, letter, prefix, color = "bluesky", "Bluesky", "B", "bs", \
        "#3b8cf0"
    kinds = ("image", "video")
    sources = {"likes": ("Лайки", "https://bsky.app/profile/{user}/likes",
                         True),
               "bookmarks": ("Закладки", "https://bsky.app/saved", False),
               "own": ("Посты и репосты", None, False)}
    own_url = "https://bsky.app/profile/{id}/posts"
    fields = (("username", "Ник, например name.bsky.social", False, ""),
              ("password", "Пароль приложения", True,
               "Bluesky → Настройки → Конфиденциальность и безопасность → "
               "Пароли приложений → Добавить. Обычный пароль сюда не нужен."))
    author_url = "https://bsky.app/profile/{id}/media"
    author_hint = "bsky.app/profile/name.bsky.social"
    post_limits = (0, 1, 2, 3)

    def configure(self, acc):
        _set("bluesky", username=_field(acc, "username") or None,
             password=_field(acc, "password") or None, videos=True, quoted=False)

    def prepare(self, source):
        _set("bluesky", reposts=source == "own",
             quoted=not source.startswith("author"))

    def size(self, kw):
        return kw["size"]

    def describe(self, kw):
        author = kw.get("author") or {}
        handle, post = author.get("handle", ""), str(kw["post_id"])
        return {"post_id": post, "num": kw.get("num", 1),
                "count": kw.get("count", 1), "author": handle,
                "author_name": author.get("displayName", ""),
                "text": kw.get("text", ""), "tags": kw.get("hashtags") or [],
                "date": _iso(kw.get("date")),
                "url": f"https://bsky.app/profile/{handle}/post/{post}"}

    def author_id(self, text):
        return self._nick(text, r"bsky\.app/profile/([^/?#\s]+)",
                          r"@?([\w-]+\.bsky\.social)$")


class DeviantArt(Site):
    id, title, letter, prefix, color = "deviantart", "DeviantArt", "D", \
        "da", "#05cc47"
    lasting_links = False  # signed links that live for hours
    kinds = ("image", "video")
    sources = {"favourites": ("Избранное",
                              "https://www.deviantart.com/{user}/favourites/all",
                              True),
               "own": ("Моя галерея", None, False)}
    fields = (("username", "Ник", False, ""),
              ("refresh_token", "вход", True, ""))
    author_url = "https://www.deviantart.com/{id}/gallery"
    NOT_USERS = {"watch", "tag", "search", "topic", "notifications", "popular",
                 "settings", "messages", "chat", "join", "users", "groups",
                 "shop", "about", "submit", "daily-deviations", "deviation"}
    author_hint = "deviantart.com/nick"
    login = "window"
    note = "Если в окне откроется регистрация (Join DeviantArt), нажми " \
           "внизу «Log In». Качается твоё «Избранное», и закрытые " \
           "коллекции тоже; 18+ — если оно включено в настройках самого " \
           "DeviantArt."

    def problem(self, acc, source=None):
        return None if acc["fields"].get("refresh_token") else \
            "не выполнен вход"

    def configure(self, acc):
        token = _field(acc, "refresh_token") or None
        # public=False: everything through the account, so private
        # collections and mature works show up
        _set("deviantart", journals="none", mature=True, refresh_token=token,
             public=not token)

    def after_run(self, acc):
        """DeviantArt hands out a new refresh token on every use and the old
        one stops working: keep the new one, or the next run fails."""
        old = _field(acc, "refresh_token")
        if not old:
            return None
        # the key gallery-dl's cache_update() uses for it
        key = f"gallery_dl.extractor.deviantart._refresh_token_cache-{old}"
        new = (gdl_common.CACHE_MEMORY.get(key) or (None,))[0]
        return {"refresh_token": new} if new and new != old else None

    def describe(self, kw):
        author = kw.get("author") or {}
        return {"post_id": str(kw["index"]), "num": 1, "count": 1,
                "author": author.get("username") or kw.get("username", ""),
                "author_name": "", "text": kw.get("title", ""),
                "tags": [t.get("tag_name", "") for t in kw.get("tags") or []
                         if isinstance(t, dict)],
                "date": _iso(kw.get("date")), "url": kw.get("url", "")}

    def author_id(self, text):
        return self._nick(text, r"deviantart\.com/([\w-]+)",
                          r"([\w-]+)\.deviantart\.com")


class Tumblr(Site):
    id, title, letter, prefix, color = "tumblr", "Tumblr", "T", "tb", \
        "#7b8fb3"
    kinds = ("image", "video")
    sources = {"likes": ("Лайки", gdl.TUMBLR_MY_LIKES, True),
               "own": ("Мой блог", None, False)}
    fields = (("username", "Блог", False, ""),
              ("access_token", "вход", True, ""),
              ("access_token_secret", "вход", True, ""))
    author_url = "https://{id}.tumblr.com"
    NOT_USERS = {"dashboard", "explore", "likes", "following", "search",
                 "tagged", "settings", "inbox", "activity", "login", "register",
                 "new", "blog", "about", "policy", "communities", "help"}
    author_hint = "name.tumblr.com"
    post_limits = (0, 1, 2, 3, 5, 10)
    login = "window"
    note = "Качаются твои лайки, даже если они скрыты от других."

    def problem(self, acc, source=None):
        return None if acc["fields"].get("access_token") else \
            "не выполнен вход"

    def configure(self, acc):
        _set("tumblr", external=False, avatar=False, inline=True,
             access_token=_field(acc, "access_token") or None,
             access_token_secret=_field(acc, "access_token_secret") or None)

    def describe(self, kw):
        post = str(kw["id"])
        return {"post_id": post, "num": kw.get("num", 1),
                "count": kw.get("count", 1), "author": kw.get("blog_name", ""),
                "author_name": "", "text": kw.get("summary") or kw.get(
                    "title", ""), "tags": kw.get("tags") or [],
                "date": _iso(kw.get("date")), "url": kw.get("post_url", "")}

    def headers(self, kw):
        """gallery-dl asks for a .gif like a browser and is given a webp made
        of it; asked plainly, Tumblr gives the .gif itself."""
        return None

    def author_id(self, text):
        return self._nick(text, r"tumblr\.com/(?:blog/(?:view/)?)?([\w-]+)",
                          r"([\w-]+)\.tumblr\.com")


class Instagram(Site):
    id, title, letter, prefix, color = "instagram", "Instagram", "I", "ig", \
        "#d6487e"
    lasting_links = False  # signed links that live for hours
    kinds = ("image", "video")
    sources = {"saved": ("Сохранённое",
                         "https://www.instagram.com/{user}/saved/", True),
               "own": ("Посты и репосты", None, False)}
    own_url = "https://www.instagram.com/{id}/"  # the profile: posts + reposts
    fields = (("username", "Ник", False, ""),
              ("sessionid", "Кука sessionid", True,
               "instagram.com в браузере, где ты вошёл → F12 → «Application» "
               "→ Cookies → https://www.instagram.com → sessionid, скопируй "
               "Value."))
    login = "both"
    author_url = "https://www.instagram.com/{id}/posts/"
    NOT_USERS = {"p", "tv", "reel", "reels", "explore", "stories", "accounts",
                 "direct", "about", "share"}
    author_hint = "instagram.com/nick"
    author_login = True
    post_limits = (0, 1, 2, 3, 5, 10)
    note = "Instagram не любит скачивание: при большом объёме может " \
           "попросить подтвердить вход или временно ограничить аккаунт."

    def configure(self, acc):
        sid = _field(acc, "sessionid")
        _set("instagram", cookies={"sessionid": sid}, videos="merged",
             audio=False)

    def prepare(self, source):
        _set("instagram", include=["posts", "reposts"] if source == "own"
             else None)

    def describe(self, kw):
        post = str(kw.get("post_id") or kw.get("post_shortcode"))
        return {"post_id": post, "num": kw.get("num", 1),
                "count": kw.get("count", 1),
                "author": kw.get("username", ""),
                "author_name": kw.get("fullname", ""),
                "text": kw.get("description", ""), "tags": kw.get("tags") or [],
                "date": _iso(kw.get("date")),
                "url": kw.get("post_url") or ""}

    def author_id(self, text):
        return self._nick(text, r"instagram\.com/([\w.]+)")


class TikTok(Site):
    id, title, letter, prefix, color = "tiktok", "TikTok", "♪", "tt", \
        "#25d1da"
    kinds = ("video", "image")
    sources = {"liked": ("Лайки", "https://www.tiktok.com/@{user}/liked",
                         True),
               "saved": ("Избранное", "https://www.tiktok.com/@{user}/saved",
                         False),
               "own": ("Видео и репосты", None, False)}
    own_url = "https://www.tiktok.com/@{id}"  # the profile: posts + reposts
    fields = (("username", "Ник (без @)", False, ""),
              _cookie_file("tiktok.com"))
    login = "both"
    author_url = "https://www.tiktok.com/@{id}/posts"
    author_hint = "tiktok.com/@nick"
    post_limits = (0, 1, 5, 10, 20)

    def _cookies(self, acc):
        return cookietxt.living(_field(acc, "cookies"), self.domain)

    def problem(self, acc, source=None):
        return super().problem(acc) or (
            None if self._cookies(acc).get("sessionid") else
            "в куках нет действующего входа")

    def configure(self, acc):
        _set("tiktok", cookies=self._cookies(acc) or None,
             videos=True, photos=True, audio=False, covers=False)
        gdl.forget_profiles()

    def prepare(self, source):
        _set("tiktok", include=["posts", "reposts"] if source == "own"
             else None)

    def size(self, kw):
        """Of the quality gallery-dl takes: the one with the most pixels."""
        if self.kind(kw) != "video":
            return 0
        best = max((q["PlayAddr"] for q in kw["video"]["bitrateInfo"]),
                   key=lambda at: at["Width"] * at["Height"])
        return int(best["DataSize"])

    def describe(self, kw):
        author = kw.get("author") or {}
        name, post = author.get("uniqueId", ""), str(kw["id"])
        pictures = (kw.get("imagePost") or {}).get("images") or ()
        return {"post_id": post, "num": kw.get("num", 1),
                "count": len(pictures), "author": name,
                "author_name": author.get("nickname", ""),
                "text": kw.get("desc", ""), "tags": [],
                "date": _iso(kw.get("date")),
                "url": f"https://www.tiktok.com/@{name}/video/{post}"}

    def author_id(self, text):
        return self._nick(text, r"tiktok\.com/@([\w.-]+)")

    def author_label(self, aid):
        return f"TikTok: @{aid}"


class YouTube(Site):
    """Not gallery-dl: yt-dlp lists the playlist and the video is streamed
    (and merged by ffmpeg) straight into the encrypted blob."""
    id, title, letter, prefix, color = "youtube", "YouTube", "▶", "yt", \
        "#e8a23a"
    kinds = ("video", "short")
    sources = {"likes": ("Понравившиеся",
                         "https://www.youtube.com/playlist?list=LL", True)}
    # (the mean of 19 videos, 2026-12-29: 5-149 MB at the best)
    qualities, quality = {0: 65, 1440: 26, 1080: 13, 720: 7.5, 480: 3.5}, 1080
    # somebody without a login may have some 300 videos an hour, and then has
    # none for an hour (yt-dlp's wiki, «Extractors»)
    pace = 12
    fields = (_cookie_file("youtube.com"),)
    user_field = ""
    login = "both"
    nameless = "аккаунт YouTube"
    lists = True
    author_url = "https://www.youtube.com/{id}"  # its tabs: sync/youtube.py
    author_hint = "youtube.com/@channel"
    note = "Качество видео, шортсы и плейлисты — во вкладке «Скачать»."
    engine = "ytdl"

    def url(self, acc, source):
        if source.startswith("list-"):
            return "https://www.youtube.com/playlist?list=" + source[5:]
        return super().url(acc, source)

    def kind(self, info):
        return "video"

    def size(self, info):
        return info["duration"] / 60 * YT_SOUND

    def likely(self, info):
        # (few Shorts are taller)
        lines = info["lines"] or (1440 if info["kind"] == "short" else 0)
        return info["duration"] / 60 * self.qualities[lines] * 1024 * 1024

    def describe(self, info):
        vid = info["id"]
        return {"post_id": vid, "num": 1, "count": 1,
                "author": info.get("channel") or info.get("uploader") or "",
                "author_name": "", "text": info.get("title", ""),
                "tags": info.get("tags") or [], "date": None,
                "url": f"https://www.youtube.com/watch?v={vid}"}

    def author_id(self, text):
        return self._nick(text, r"youtube\.com/(@[\w.-]+|channel/[\w-]+)")


def _mail_date(value):
    """'Fri, 01 Mar 2024 12:00:00 +0000' (Pinterest) -> ISO, UTC."""
    try:
        when = parsedate_to_datetime(value)
    except (TypeError, ValueError, IndexError):
        return None
    if when.tzinfo:
        when = when.astimezone(timezone.utc).replace(tzinfo=None)
    return when.isoformat()


class ArtStation(Site):
    id, title, letter, prefix, color = "artstation", "ArtStation", "A", \
        "as", "#13aff0"
    kinds = ("image", "video")
    sources = {"likes": ("Лайки", "https://www.artstation.com/{user}/likes",
                         True),
               "own": ("Мои работы", None, False)}
    fields = (("username", "Ник (из адреса artstation.com/ник)", False,
               "Лайки на ArtStation открыты всем, пароль и куки не нужны."),)
    author_url = "https://www.artstation.com/{id}"
    author_hint = "artstation.com/nick"
    post_limits = (0, 1, 2, 3, 5, 10)
    NOT_USERS = {"artwork", "search", "channels", "marketplace", "learning",
                 "jobs", "challenges", "blogs", "prints", "contests", "users",
                 "projects", "studios", "about"}

    def configure(self, acc):
        # 3D viewers and videos from elsewhere (YouTube…) are not pictures
        _set("artstation", videos=True, external=False, mviews=False,
             previews=False)

    def describe(self, kw):
        user, post = kw.get("user") or {}, str(kw.get("hash_id") or kw["id"])
        return {"post_id": post, "num": kw.get("num", 1),
                "count": kw.get("count", 1),
                "author": user.get("username", ""),
                "author_name": user.get("full_name", ""),
                "text": kw.get("title", ""), "tags": kw.get("tags") or [],
                "date": _iso(kw.get("date")),
                "url": kw.get("permalink") or
                f"https://www.artstation.com/artwork/{post}"}

    def author_id(self, text):
        return self._nick(text, r"artstation\.com/([\w-]+)",
                          r"([\w-]+)\.artstation\.com")


class Danbooru(Site):
    id, title, letter, prefix, color = "danbooru", "Danbooru", "Db", "db", \
        "#b08a5a"
    kinds = ("image", "video")
    sources = {"favorites": (
        "Избранное", "https://danbooru.donmai.us/posts?tags=ordfav%3A{user}",
        True)}
    fields = (("username", "Ник на Danbooru", False, ""),
              ("api_key", "API-ключ (нужен, только если избранное скрыто)",
               True, "danbooru.donmai.us → My Account → API Key → Add. "
               "Без ключа качается открытое избранное."))
    author_url = "https://danbooru.donmai.us/posts?tags={id}"
    author_hint = "danbooru.donmai.us/posts?tags=тег_художника"
    note = "Анимация с Danbooru сохраняется видео (webm)."

    def problem(self, acc, source=None):
        return None if self.user(acc) else "не задан ник"

    def configure(self, acc):
        key = _field(acc, "api_key")
        # the name goes with the key only: a name alone makes gallery-dl
        # log in with an empty key
        _set("danbooru", username=self.user(acc or {}) if key else None,
             password=key or None, ugoira=False, external=False)

    def size(self, kw):
        # (an animation's: of the archive with its frames, not of the video)
        return 0 if kw["file_ext"] == "zip" else kw["file_size"]

    def describe(self, kw):
        post, artists = str(kw["id"]), kw.get("tags_artist") or ()
        return {"post_id": post, "num": 1, "count": 1,
                "author": artists[0] if artists else "", "author_name": "",
                "text": "",
                "tags": list(kw.get("tags") or ()),
                "date": _iso(kw.get("date")),
                "url": f"https://danbooru.donmai.us/posts/{post}"}

    def author_id(self, text):
        m = re.search(r"donmai\.us/posts\?(?:[^#\s]*&)?tags=([^&#\s]+)", text)
        if not m:
            return None
        tag = unquote(m.group(1).replace("+", " ")).strip()
        # one tag only, and not someone's favorites
        return tag if tag and " " not in tag and ":" not in tag else None

    def author_label(self, aid):
        return f"Danbooru: {aid}"


class Pinterest(Site):
    id, title, letter, prefix, color = "pinterest", "Pinterest", "Pi", "pn", \
        "#e60023"
    kinds = ("image", "video")
    sources = {"pins": ("Сохранённые пины",
                        "https://www.pinterest.com/{user}/pins/", True),
               "own": ("Мои пины", None, False)}
    own_url = "https://www.pinterest.com/{id}/_created/"
    fields = (("username", "Ник (из адреса pinterest.com/ник)", False, ""),
              ("session", "Кука _pinterest_sess (для секретных досок)", True,
               "pinterest.com в браузере, где ты вошёл → F12 → «Application» "
               "(«Приложение») → Cookies → https://www.pinterest.com → "
               "строка _pinterest_sess, скопируй Value. Без неё качаются "
               "только открытые пины."))
    login = "both"
    author_url = "https://www.pinterest.com/{id}/_created/"
    author_hint = "pinterest.com/nick"
    post_limits = (0, 1, 2, 3, 5, 10)
    note = "Видео с Pinterest сохраняются в 720p."
    NOT_USERS = {"pin", "search", "ideas", "today", "explore", "business",
                 "settings", "_", "categories", "videos", "shopping"}

    def problem(self, acc, source=None):
        return None if self.user(acc) else "не задан ник"

    def configure(self, acc):
        sess = _field(acc, "session")
        _set("pinterest", cookies={"_pinterest_sess": sess, "_auth": "1"}
             if sess else None, videos=True, stories=True, sections=True)

    def describe(self, kw):
        who = kw.get("native_creator") or kw.get("pinner") or {}
        post = str(kw["id"])
        return {"post_id": post, "num": kw.get("num", 1),
                "count": kw.get("count", 1),
                "author": who.get("username", ""),
                "author_name": who.get("full_name", ""),
                "text": kw.get("title") or kw.get("grid_title") or
                kw.get("description") or "", "tags": [],
                "date": _iso(kw.get("date")) or _mail_date(kw.get("created_at")),
                "url": f"https://www.pinterest.com/pin/{post}/"}

    def author_id(self, text):
        # ru.pinterest.com, pinterest.co.uk
        return self._nick(text, r"(?:\w+\.)?pinterest\.[\w.]+/([\w.-]+)")


class Fanbox(Site):
    id, title, letter, prefix, color = "fanbox", "Pixiv Fanbox", "Fb", "fb", \
        "#f0b03c"
    counts_files = False
    first_num = 0
    kinds = ("image", "video")
    sources = {"supporting": ("Мои подписки",
                              "https://www.fanbox.cc/home/supporting", True),
               "home": ("Лента (и бесплатные подписки)",
                        "https://www.fanbox.cc/", False)}
    fields = (("cookie", "Кука FANBOXSESSID", True,
               "fanbox.cc в браузере, где ты вошёл → F12 → «Application» "
               "(«Приложение») → Cookies → https://www.fanbox.cc → строка "
               "FANBOXSESSID, скопируй Value."),)
    user_field = ""
    login = "both"
    nameless = "аккаунт Fanbox"
    author_url = "https://{id}.fanbox.cc/"
    author_hint = "nick.fanbox.cc"
    post_limits = (0, 1, 5, 10, 20, 50)
    note = "Платные посты Fanbox сейчас не отдаёт программам, даже с твоим " \
           "входом: от них приходит только обложка. Бесплатные качаются " \
           "целиком. Архивы и PSD не сохраняются."

    def configure(self, acc):
        cookie = _field(acc, "cookie")
        _set("fanbox", cookies={"FANBOXSESSID": cookie} if cookie else None,
             embeds=False, metadata=["user"], comments=False)

    def describe(self, kw):
        user, post = kw.get("user") or {}, str(kw["id"])
        creator = str(kw.get("creatorId") or user.get("creatorId") or "")
        return {"post_id": post, "num": kw.get("num", 1), "count": 1,
                "author": creator, "author_name": user.get("name", ""),
                "text": kw.get("title", ""), "tags": kw.get("tags") or [],
                "date": _iso(kw.get("date")),
                "url": f"https://{creator}.fanbox.cc/posts/{post}"
                if creator else ""}

    def author_id(self, text):
        return self._nick(text, r"fanbox\.cc/@([\w-]+)",
                          r"([\w-]+)\.fanbox\.cc")


class Fantia(Site):
    id, title, letter, prefix, color = "fantia", "Fantia", "Fa", "ft", \
        "#ea4c89"
    counts_files = False
    lasting_links = False  # signed links that live for hours
    kinds = ("image", "video")
    sources = {"supporting": ("Мои фанклубы",
                              "https://fantia.jp/mypage/users/plans", True)}
    fields = (("cookie", "Кука _session_id", True,
               "fantia.jp в браузере, где ты вошёл → F12 → «Application» "
               "(«Приложение») → Cookies → https://fantia.jp → строка "
               "_session_id, скопируй Value."),)
    user_field = ""
    login = "both"
    nameless = "аккаунт Fantia"
    author_url = "https://fantia.jp/fanclubs/{id}"
    author_hint = "fantia.jp/fanclubs/12345"
    post_limits = (0, 1, 5, 10, 20, 50)
    note = "Качаются посты твоих фанклубов, открытые твоим планом. " \
           "Архивы и другие файлы, кроме картинок и видео, не сохраняются."

    def configure(self, acc):
        cookie = _field(acc, "cookie")
        _set("fantia", cookies={"_session_id": cookie} if cookie else None,
             text=False)

    def describe(self, kw):
        post = str(kw["post_id"])
        return {"post_id": post, "num": kw.get("num", 1), "count": 1,
                "author": kw.get("fanclub_user_name", ""),
                "author_name": kw.get("fanclub_name", ""),
                "text": kw.get("post_title", ""), "tags": kw.get("tags") or [],
                "date": _iso(kw.get("date")),
                "url": kw.get("post_url") or f"https://fantia.jp/posts/{post}"}

    def author_id(self, text):
        return self._nick(text, r"fantia\.jp/fanclubs/(\d+)")

    def author_label(self, aid):
        return f"Fantia: фанклуб {aid}"


class Patreon(Site):
    id, title, letter, prefix, color = "patreon", "Patreon", "Pa", "pt", \
        "#f96854"
    counts_files = False
    lasting_links = False  # signed links that live for hours
    kinds = ("image", "video")
    sources = {"home": ("Мои подписки", "https://www.patreon.com/home", True)}
    fields = (("cookie", "Кука session_id", True,
               "patreon.com в браузере, где ты вошёл → F12 → «Application» "
               "(«Приложение») → Cookies → https://www.patreon.com → строка "
               "session_id, скопируй Value."),)
    user_field = ""
    login = "both"
    nameless = "аккаунт Patreon"
    author_url = "https://www.patreon.com/c/{id}/posts"
    author_hint = "patreon.com/c/nick"
    post_limits = (0, 1, 5, 10, 20, 50)
    note = "Качаются посты авторов, на которых ты подписан(а), открытые " \
           "твоим уровнем. Архивы и другие файлы, кроме картинок и видео, " \
           "не сохраняются."
    NOT_USERS = {"home", "posts", "login", "signup", "messages", "settings",
                 "search", "explore", "notifications", "collection", "c",
                 "cw", "user", "profile", "about", "pricing", "file"}

    def kind(self, kw):
        # pictures come from www.patreon.com/media-u/… with no extension
        found = by_ext(kw)
        if found is None and not kw.get("extension") and \
                kw.get("type") in ("image", "image_large", "content"):
            return "image"
        return found

    def configure(self, acc):
        cookie = _field(acc, "cookie")
        _set("patreon", cookies={"session_id": cookie} if cookie else None)

    def describe(self, kw):
        who, post = kw.get("creator") or {}, str(kw["id"])
        return {"post_id": post, "num": kw.get("num", 1), "count": 1,
                "author": who.get("vanity") or who.get("full_name") or "",
                "author_name": who.get("full_name", ""),
                "text": kw.get("title") or "", "tags": kw.get("tags") or [],
                "date": _iso(kw.get("date")),
                "url": kw.get("url") or f"https://www.patreon.com/posts/{post}"}

    def author_id(self, text):
        return self._nick(text, r"patreon\.com/(?:cw?/)?([\w-]+)")


class Fansly(Site):
    id, title, letter, prefix, color = "fansly", "Fansly", "Fs", "fs", \
        "#2c9cf2"
    lasting_links = False  # signed links that live for hours
    kinds = ("image", "video")
    sources = {"subscribed": ("Мои подписки",
                              "https://fansly.com/home/subscribed", True)}
    fields = (("token", "Токен входа", True,
               "fansly.com в браузере, где ты вошёл → F12 → «Application» "
               "(«Приложение») → Local Storage → https://fansly.com → "
               "строка session_active_session → из её значения скопируй "
               "то, что стоит после \"token\":, без кавычек."),)
    user_field = ""
    login = "both"
    nameless = "аккаунт Fansly"
    author_url = "https://fansly.com/{id}/posts"
    author_hint = "fansly.com/nick"
    author_login = True
    post_limits = (0, 1, 5, 10, 20, 50)
    note = "Качаются посты авторов, на которых ты подписан(а), открытые " \
           "твоей подпиской."
    NOT_USERS = {"home", "post", "lists", "explore", "settings", "messages",
                 "notifications", "search", "collection", "application"}

    def configure(self, acc):
        # previews: a creator's teaser instead of what is locked for us
        _set("fansly", token=_field(acc, "token") or None, previews=False)

    def kind(self, kw):
        kind = (kw.get("file") or {}).get("type")
        return kind if kind in ("image", "video") else by_ext(kw)

    def describe(self, kw):
        who, post = kw.get("account") or {}, str(kw["id"])
        return {"post_id": post, "num": kw.get("num", 1),
                "count": kw.get("count", 1),
                "author": who.get("username", ""),
                "author_name": who.get("displayName", ""),
                "text": kw.get("content") or "", "tags": [],
                "date": _iso(kw.get("date")),
                "url": f"https://fansly.com/post/{post}"}

    def author_id(self, text):
        return self._nick(text, r"fansly\.com/([\w.-]+)")


SITES = {s.id: s for s in (Twitter(), Pixiv(), Bluesky(), DeviantArt(),
                           Tumblr(), Instagram(), TikTok(), YouTube(),
                           ArtStation(), Danbooru(), Pinterest(), Fanbox(),
                           Fantia(), Patreon(), Fansly())}


def parse_author(text):
    """A profile link (or @nick / pixiv id) -> (site, id) or None. Links are
    tried first: a bare word would match X's @nick too."""
    text = text.strip()
    order = [s for s in SITES.values() if s.id != "twitter"] + \
        [SITES["twitter"]]
    for site in order:
        if site.author_url:
            aid = site.author_id(text)
            if aid:
                return site.id, aid
    return None


def _who(value):
    """An author as gallery-dl hands it out: a name, or a dict of a user."""
    if isinstance(value, dict):
        for key in ("name", "username", "nick", "nickname", "login",
                    "display_name", "id"):
            if value.get(key) not in (None, ""):
                return str(value[key])
        return ""
    return str(value) if isinstance(value, (str, int)) else ""


# a file page's revisions (Wikimedia) share "pageid": the newest one is
# kept; with no id at all a content hash still keeps one copy of a file
_ID_KEYS = ("post_id", "id", "pageid", "gallery_id", "album_id", "media_id",
            "pid", "tweet_id", "status_id", "hash", "sha1", "md5")
_AUTHOR_KEYS = ("author", "artist", "user", "uploader", "username", "owner",
                "creator", "account", "channel", "blog")
_TEXT_KEYS = ("content", "description", "caption", "text", "title", "body")


class Other(Site):
    """A pasted link to any of the hundreds of sites gallery-dl knows
    besides ours (Скачать → «По ссылкам»). No accounts and no likes: just
    that post. The fields are found by their usual gallery-dl names; the
    site's own name (gallery-dl's category: imgur, kemonoparty…) goes into
    the item as "origin"."""
    id, title, letter, prefix, color = "other", "Другие сайты", "…", "ot", \
        "#8b93a3"
    counts_files = False
    kinds = ("image", "video")
    lasting_links = False  # unknown: assume they expire
    post_limits = (0, 1, 5, 10, 20, 50)

    def describe(self, kw):
        category = re.sub(r"[^\w.-]", "", str(kw.get("category") or "site"))[:40]
        pid = next((str(kw[k]) for k in _ID_KEYS
                    if isinstance(kw.get(k), (str, int))
                    and str(kw[k]).strip()), "")
        if not pid:
            # no id (a direct file link): the name plus a print of the
            # address, or two "image.jpg" from two places would be one file
            mark = hashlib.sha1(str(kw.get("_url") or kw).encode(
                "utf-8", "replace")).hexdigest()[:12]
            name = str(kw.get("filename") or "")[:80]
            pid = f"{name}-{mark}" if name else mark
        pid = re.sub(r"[\s:]+", "_", f"{category}-{pid}")[:200]
        author = next((a for a in (_who(kw.get(k)) for k in _AUTHOR_KEYS)
                       if a), "")
        text = next((str(kw[k]) for k in _TEXT_KEYS
                     if isinstance(kw.get(k), str) and kw[k].strip()), "")
        tags = kw.get("tags") or ()
        if isinstance(tags, str):
            tags = tags.split()
        elif isinstance(tags, dict):  # tags by group (artist, character…)
            tags = [t for group in tags.values() if isinstance(group, list)
                    for t in group]
        post_url = next((kw[k] for k in ("post_url", "page_url", "permalink",
                                         "descriptionurl")
                         if isinstance(kw.get(k), str)
                         and kw[k].startswith("https://")), "")
        date = kw.get("date")
        return {"post_id": pid, "num": kw.get("num") or 1,
                "count": kw.get("count") or 1, "author": author,
                "author_name": "", "text": text,
                "tags": [t for t in tags if isinstance(t, (str, int))],
                "date": _iso(date) if isinstance(date, datetime) else None,
                "url": post_url, "origin": category}


OTHER = Other()


def other_author(text):
    """A profile link of any other site gallery-dl knows (Скачать →
    «Авторы целиком») -> {"site": "other", "id", "url", "origin"}, or None.
    id is the address without the scheme: what the list shows, and the key
    of its "already downloaded" marks."""
    text = text.strip()
    if not text or any(c.isspace() for c in text):
        return None
    url = text if re.match(r"(?i)https?://", text) else "https://" + text
    parts = urlparse(url)
    if parts.scheme.lower() not in ("http", "https") or \
            local_host(parts.hostname):
        return None
    try:
        extr = gdl_extractor.find(url)
    except Exception:
        return None
    # a single file is no author; our own sites go through parse_author
    if extr is None or extr.category in SITES or \
            extr.category in ("directlink", "generic", "noop"):
        return None
    aid = re.sub(r"(?i)^https?://", "", url).rstrip("/")[:300]
    aid = re.sub(r"[\s:]+", "_", aid)
    return {"site": OTHER.id, "id": aid, "url": url, "origin": extr.category}


# what gallery-dl's extractors are called (the class name's last word and
# the subcategory): one post, or a list of an author's (a tag's) posts.
# Neither: the page says only «подходит»
_POST_WORDS = {"post", "tweet", "status", "work", "image", "file", "deviation",
               "pin", "video", "submission", "album", "illust", "artwork",
               "photo", "single", "note", "story"}
_LIST_WORDS = {"user", "users", "creator", "creators", "artist", "profile",
               "account", "channel", "blog", "model", "member", "uploader",
               "tag", "search", "category", "favorite", "favorites", "likes",
               "subreddit", "board", "art", "posts", "works", "followed",
               "media", "collection", "pool", "series"}


def is_youtube(host):
    return host in ("youtu.be", "youtube.com") or \
        host.endswith(".youtube.com")


def link_kind(url):
    """What a pasted link is, without going online: {"kind": "author" |
    "post" | "list" (YouTube's playlist) | "any" | "file" | "unknown",
    "site": a name, "id"?: an author of our own sites}."""
    raw = url = url.strip()
    if not re.match(r"(?i)https?://", url):
        url = "https://" + url
    host = (urlparse(url).hostname or "").lower()
    if local_host(host) and not raw.startswith("@"):
        return {"kind": "unknown", "site": ""}
    try:
        extr = gdl_extractor.find(url)
    except Exception:
        extr = None
    if extr is None:
        # a bare nick, a short profile address, a channel of YouTube's
        parsed = parse_author(raw)
        if parsed:
            return {"kind": "author", "site": SITES[parsed[0]].title,
                    "id": parsed[1]}
        if is_youtube(host):
            return {"site": "YouTube", "kind":
                    "list" if urlparse(url).path == "/playlist" else "post"}
        return {"kind": "unknown", "site": ""}
    if extr.category == "directlink":
        return {"kind": "file", "site": host}
    site = SITES.get(extr.category)
    name = site.title if site else extr.category
    words = {w.lower() for w in re.findall(
        r"[A-Z][a-z]+", type(extr).__name__.replace("Extractor", ""))[-1:]}
    words.add(str(getattr(extr, "subcategory", "") or "").lower())
    if words & _POST_WORDS:
        out = {"kind": "post", "site": name}
        # «Авторы целиком» takes some of our sites' post links as their
        # author (an X status: its @nick)
        parsed = parse_author(url) if site else None
        if parsed:
            out["id"] = parsed[1]
        return out
    if words & _LIST_WORDS:
        out = {"kind": "author", "site": name}
        parsed = parse_author(url) if site else None
        if parsed:
            out["id"] = parsed[1]
        return out
    return {"kind": "any", "site": name}


def site_of(site_id):
    """A site by its id: one of SITES, or OTHER for pasted links to the
    rest of what gallery-dl knows."""
    return SITES.get(site_id) or (OTHER if site_id == OTHER.id else None)


def shared(settings, site):
    """What is taken from a site: {"sources": {id: bool}, "kinds": {kind:
    bool}} — one choice for all of its accounts (the kinds: for its whole
    authors too)."""
    prefs = (settings.get("sites") or {}).get(site.id) or {}
    sources, kinds = prefs.get("sources") or {}, prefs.get("kinds") or {}
    return {"sources": {k: bool(sources.get(k, v[2]))
                        for k, v in site.sources.items()},
            "kinds": {k: bool(kinds.get(k, True)) for k in site.kinds}}


def chosen(settings, acc):
    """The same for one account: the site's choice, or the account's own
    "sources" / "kinds" where it has them."""
    out = shared(settings, SITES[acc["site"]])
    for part, common in out.items():
        own = acc.get(part)
        if isinstance(own, dict):
            out[part] = {k: bool(own.get(k)) for k in common}
    return out


# Files added from the computer (Скачать → «С компьютера»): not a site to
# download from, but the gallery shows them like one (filter, tile letter)
LOCAL = {"id": "local", "title": "С компьютера", "letter": "⌂",
         "color": "#b49a74", "kinds": ["image", "video", "gif"],
         "sources": [], "fields": [], "user_field": "", "author": False,
         "author_login": False, "author_hint": "", "post_limits": [],
         "qualities": [], "lists": False,
         "login": "fields", "note": "", "first_num": 1, "local": True}

# The user's own text records (Галерея → «Запись»): tiles among the files,
# in collections, found by the search; the text is an encrypted .txt blob
NOTE = dict(LOCAL, id="note", title="Записи", letter="✎", color="#c9b38a",
            kinds=["text"])


def public():
    # «local»: a site of the gallery only, with no accounts or site card
    return [s.public() for s in SITES.values()] + [dict(LOCAL), dict(NOTE)] \
        + [dict(OTHER.public(), local=True)]
