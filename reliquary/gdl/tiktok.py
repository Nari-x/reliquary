"""TikTok, the way gallery-dl reads it and this program needs it: whose the
login is, the lists that only their owner sees, none of them taken for whole
when it breaks off, and posts without a page opened for each.
"""
import collections
import time

from gallery_dl import extractor
from gallery_dl.extractor import tiktok

from .base import BY_PAGE

# a list it doesn't show us: so many empty pages, and no more of them
STRANGERS_PAGES = 3
# Pages of its lists: so many at full speed in a quarter of an hour, each of
# the next after a pause, no faster than when every post was opened as well.
# 2026-12-29: after 220 in a minute this computer got nothing more of that
# list, by any login
AT_ONCE, WITHIN, PAUSE = 150, 15 * 60, 6

BROKEN_OFF = ("TikTok не отдал список до конца — за остальным лучше зайти "
              "через час-другой")
# asked too often it keeps silent for a while; and a few lists it gives to its
# own pages only, there is a signature on their requests
SILENT = ("TikTok не ответил на запрос этого списка — попробуй через "
          "час-другой; если и тогда молчит, программам он его не отдаёт")


def known(extr):
    """Does TikTok know the login it was given? It never says, a stranger is
    just shown less; whom a profile page was made for stands in it. None: no
    such page was opened."""
    page = getattr(extr, "rehydration_data_app_context_cache", None)
    return bool(page.get("user")) if page else None


def forget_profiles():
    """gallery-dl keeps the TikTok profiles it has seen, the way they were
    shown to the login of that time: to another one they look different."""
    getattr(tiktok.TiktokExtractor, "rehydration_data_cache", {}).clear()


def _pages(extr, request, query, cursor):
    """A list page by page -> (the new posts of it, all that TikTok says with
    them; None: not a word in answer to the very first question). It ends
    where TikTok says so. A page that doesn't come, or no way on from one, is
    an error: nobody would ask for the rest again."""
    been, given, last = set(), set(), {}
    while cursor.current_page() not in been:
        last, data, asked = _answer(extr, request, query, cursor, last,
                                    (5, 60, 60, 60, 60) if been else (5,))
        if data is None:
            if been:
                break
            yield {}, None
            return
        been.add(cursor.current_page())
        # (a post pinned to the top is there once more in its own place)
        yield {n: last[n] for n in last if n not in given}, data
        given.update(last)
        if cursor.next_page(data, asked):
            return
    raise extr.exc.AbortExtraction(BROKEN_OFF)


_lately = collections.deque(maxlen=AT_ONCE)  # when pages were asked for


def _answer(extr, request, query, cursor, last, pauses):
    """-> (the posts of a page, all that is said with them, what was asked).
    Nothing at all in answer may be a slip, and to some device ids (they are
    made up) TikTok gives the last page over and over: it is asked again after
    each of the pauses."""
    for pause in (*pauses, None):
        if len(_lately) == AT_ONCE and time.time() - _lately[0] < WITHIN:
            extr.sleep(PAUSE, "request")
        _lately.append(time.time())
        try:
            data, asked = request._request_data(extr, cursor, query)
            posts = request.extract_items(data)
            if not posts or posts.keys() != last.keys():
                return posts, data, asked
            request._regenerate_device_id()
        except ValueError:
            pass
        if pause:
            extr.sleep(pause, "retry")
    return {}, None, None


def _page_by_page(urls):
    """Somebody's videos and reposts. gallery-dl asks for every page of such a
    list before its first post, on every run, and when one doesn't come goes
    on with those before it, as if that were all. Here the first page comes
    at once, each of the others when its posts are wanted."""
    def execute(self, extr, _, query):
        self.extr = extr
        self.pages = _pages(extr, self, query, self.cursor_type(query)())
        self.items, said = next(self.pages)
        if said is None:
            raise extr.exc.AbortExtraction(SILENT)
        return True

    def generate_urls(self, *how):
        yield from _each(self.extr, urls(self, *how))
        for self.items, _ in self.pages:
            yield from _each(self.extr, urls(self, *how))
    return execute, generate_urls


def _each(extr, posts):
    """Post after post, each with what the list tells of it at hand."""
    for url, extr.told in posts.items():
        yield url


def _whole(post):
    """Does the list tell of it all that its page does?"""
    if not post or "desc" not in post or "createTime" not in post:
        return False
    qualities = (post.get("video") or {}).get("bitrateInfo")
    return "imagePost" in post or \
        bool(qualities) and isinstance(qualities, list)


def _as_told(page):
    """gallery-dl opens the page of every post of a list, 0.4 MB and half a
    second each: to count them, too, and for those that are in the vault. The
    list has told it all but for one thing, its addresses of a video open for
    nobody. So a video is given out by its page (BY_PAGE), and that page is
    asked for when the video is to be fetched."""
    def asked(self, url, *keys, **needed):
        post, self.told = self.told, None
        if not _whole(post):
            return page(self, url, *keys, **needed)
        if "imagePost" not in post:
            for quality in post["video"]["bitrateInfo"]:
                quality["PlayAddr"]["UrlList"] = [BY_PAGE + url]
        return {"webapp.video-detail": {"itemInfo": {"itemStruct": post}}}
    return asked


def on_page(extr, url, _):
    """The addresses of the video of that page, the best first."""
    page = extr._extract_rehydration_data(url)
    detail = page.get("webapp.video-detail") or {}
    post = (detail.get("itemInfo") or {}).get("itemStruct") or {}
    found = [*filter(None, extr._extract_video_urls(post.get("video") or {}))]
    if not found:
        raise extr.exc.ExtractionError("TikTok не показывает этот пост "
                                       f"(код {detail.get('statusCode', '?')})")
    return found


class _From(getattr(tiktok, "TiktokPaginationCursor", object)):
    """Where a page of a list begins; TikTok tells it with the page before."""
    at = 0

    def current_page(self):
        return self.at

    def next_page(self, data, _):
        self.at = int(data.get("cursor") or 0)
        return not data.get("hasMore")


class _TikTokList(tiktok.TiktokExtractor):
    """Somebody's liked or saved posts, instead of gallery-dl's own way. That
    one asks for every page of the list before the first post, on every run;
    goes through a hundred empty ones when the list is not for us, and then
    calls it empty; and takes the owner of a closed account with no videos
    for a stranger."""
    subcategory = "likes"
    pattern = (r"(?:https?://)?(?:www\.)?tiktok\.com/@([\w.-]+)"
               r"/(?:like[sd]|(saved))")
    example = "https://www.tiktok.com/@USER/liked"
    more = False    # "there is more", TikTok has said
    silent = False  # not a word in answer

    def posts(self):
        nick, saved = self.groups
        profile = f"{self.root}/@{nick}"
        page = self._extract_rehydration_data(
            profile, has_keys=["webapp.user-detail", "webapp.app-context"])
        self.rehydration_data_app_context_cache = page["webapp.app-context"]
        info = page["webapp.user-detail"].get("userInfo") or {}
        user, stats = info.get("user") or {}, info.get("stats") or {}
        if not user.get("secUid"):
            raise self.exc.AbortExtraction(
                f"TikTok не показал страницу @{nick} — может, ник сменился "
                f"(код {page['webapp.user-detail'].get('statusCode')})")
        me = page["webapp.app-context"].get("user") or {}
        ours = bool(me.get("uid")) and str(me["uid"]) == str(user.get("id"))
        likes = 0
        if not saved:
            ours = ours or bool(user.get("openFavorite"))  # shown to all
            likes = int(stats.get("diggCount") or 0)
        request = (tiktok.TiktokSavedPostItemListRequest if saved else
                   tiktok.TiktokFavoriteItemListRequest)(None)
        query = {"secUid": user["secUid"], "post_item_list_request_type": "0",
                 "needPinnedItemIds": "false", "count": "15"}
        came = 0
        for n, (request.items, said) in enumerate(
                _pages(self, request, query, _From()), 1):
            came += len(request.items)
            yield from _each(self, request.generate_urls(
                profile, self.video, self.photo, self.audio))
            self.silent = said is None
            self.more = self.more or bool(said and said.get("hasMore"))
            if n == STRANGERS_PAGES and not ours and not came:
                break
        why = None if came else self._why_empty(ours, me, likes)
        if why:
            raise self.exc.AbortExtraction(why)

    def _why_empty(self, ours, me, likes):
        """In words, or None: there is nothing in the list."""
        if self.config("cookies") and not known(self):
            return ("TikTok не узнал вход, а посторонним этот список "
                    "не показывает")
        if not (self.more or self.silent or likes):
            return None
        who = me.get("uniqueId")
        if not ours and who:
            return ("Этот список TikTok показывает только его владельцу, "
                    f"а вход — @{who}")
        if not ours:
            return "Этот список TikTok показывает только его владельцу"
        if self.silent:
            return SILENT
        if likes:
            return f"TikTok не отдал список, хотя лайков в нём: {likes}"
        return "TikTok не отдал список, хотя он не пустой"


def _built_as_known():
    """gallery-dl's TikTok is inside what it was when this was written. In a
    newer one it may be another, and then it reads the lists its own way."""
    request = getattr(tiktok, "TiktokPaginationRequest", None)
    return all(hasattr(where, name) for where, name in (
        (request, "_request_data"), (request, "cursor_type"),
        (request, "_regenerate_device_id"),
        (request, "extract_items"), (request, "generate_urls"),
        (tiktok, "TiktokPaginationCursor"),
        (tiktok, "TiktokFavoriteItemListRequest"),
        (tiktok, "TiktokSavedPostItemListRequest"),
        (tiktok, "TiktokCreatorItemListRequest"),
        (tiktok, "TiktokRepostItemListRequest"),
        (tiktok.TiktokExtractor, "_extract_video_urls"),
        (tiktok.TiktokExtractor, "_extract_rehydration_data")))


if _built_as_known():
    extractor.add(_TikTokList)
    tiktok.TiktokExtractor.told = None
    tiktok.TiktokExtractor._extract_rehydration_data = _as_told(
        tiktok.TiktokExtractor._extract_rehydration_data)
    for theirs in (tiktok.TiktokCreatorItemListRequest,
                   tiktok.TiktokRepostItemListRequest):
        theirs.execute, theirs.generate_urls = _page_by_page(
            theirs.generate_urls)
