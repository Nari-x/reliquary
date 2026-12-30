"""Lists that gallery-dl takes for whole when they aren't: a page that didn't
come, one with nothing in it that can be shown, a post the site keeps shut.
Nobody would ask for the rest again. And one of its own: Tumblr's likes.
"""
import contextlib
import re

from gallery_dl import exception, extractor
from gallery_dl.extractor import (artstation, bluesky, danbooru, deviantart,
                                  fanbox, tumblr, twitter)
from requests.cookies import RequestsCookieJar

from .base import NotLetIn, instead, same_login

TUMBLR_MY_LIKES = "reliquary:tumblr-likes"
FAILED = exception.ExtractionError.code
DA_BROKEN_OFF = ("DeviantArt не отдал список до конца — остальное возьмётся в "
                 "следующий раз")
BLANKS = 5  # so many pages in a row with nothing to show, and no more of them
SHUT = 3    # Fanbox: so many posts in a row it refused to open
# of those that stay shut: to programs, to who hasn't paid, to everybody
FANBOX_SHUT = ("Fanbox не открывает программам платные посты, даже с твоим "
               "входом: от них пришли только обложки")
FANBOX_PAID = ("Fanbox открывает платные посты только подписчикам: от них "
               "пришли только обложки")
FANBOX_NONE = ("Fanbox перестал открывать программам посты: от них пришли "
               "только обложки")


@extractor.add
class _TumblrMyLikes(tumblr.TumblrLikesExtractor):
    """The logged-in user's own likes (/v2/user/likes). gallery-dl only has
    a blog's likes, and those are there only when the blog shares them."""
    # the three empty groups stand in for the blog name groups of the base
    pattern = re.escape(TUMBLR_MY_LIKES) + r"()()()$"
    example = TUMBLR_MY_LIKES

    def posts(self):
        params, given = {"limit": "50"}, set()
        while posts := self.api._call("/v2/user/likes", params)["liked_posts"]:
            fresh = [p for p in posts if p["id"] not in given]
            yield from fresh
            given = {p["id"] for p in posts}
            # the second of the page's last like over again: others may be
            # of the same one; when there are none, what is before it
            last = posts[-1]["liked_timestamp"]
            if not fresh and params["before"] == last:
                return
            params["before"] = last + 1 if fresh else last


@instead(twitter, "TwitterAPI._pagination_tweets")
def _x(theirs):
    """A page of nothing but deleted posts ended the list, except in the
    bookmarks."""
    def pages(self, *args, **kwargs):
        if len(args) < 4:  # (else it is told among them)
            kwargs["stop_tweets"] = max(kwargs.get("stop_tweets", 0), BLANKS)
        try:
            yield from theirs(self, *args, **kwargs)
        except exception.AuthorizationError as exc:
            # it is about the author: no word against our login
            told = re.match(r"(\S+?)(?:'s Tweets are (protected)"
                            r"| blocked your account)", str(exc))
            if not told:
                raise
            raise exception.AbortExtraction(
                f"X: @{told[1]} показывает свои посты только тем, кого одобрил"
                if told[2] else
                f"X: @{told[1]} закрыл этому аккаунту доступ к своим постам") \
                from exc
    return pages


@instead(deviantart, "DeviantartOAuthAPI._call")
def _deviantart(theirs):
    """An error in place of a page was given on as if it were one, and the
    list ended there."""
    def call(self, *args, **kwargs):
        data = theirs(self, *args, **kwargs)
        if kwargs.get("fatal", True) and kwargs.get("log", True) and (
                not data or "error" in data):
            raise exception.AbortExtraction(DA_BROKEN_OFF)
        return data
    return call


@instead(artstation, "ArtstationExtractor.request_json")
def _artstation(theirs):
    """It counts more likes than it lists (some are of deleted projects), and
    gallery-dl went on asking for one empty page after another, for ever."""
    def request_json(self, *args, **kwargs):
        data = theirs(self, *args, **kwargs)
        if isinstance(data, dict) and data.get("data") == []:
            data["total_count"] = 0
        return data
    return request_json


@instead(artstation, "ArtstationExtractor.get_project_assets")
def _project(theirs):
    """One that is deleted, and listed still, isn't an error of the list."""
    def assets(self, *args, **kwargs):
        was = self.status
        yield from theirs(self, *args, **kwargs)
        if self.answered in (404, 410):
            self.status = was
    return assets


@instead(bluesky, "BlueskyLikesExtractor.posts")
def _own_likes(theirs):
    """The owner is given likes a hundred at a time, whole posts. gallery-dl
    takes the list of their addresses, open to all, and asks for each post."""
    def posts(self):
        if not self.api.username:
            yield from theirs(self)
            return
        params, blank, begun = {"limit": "100"}, 0, False
        while blank < BLANKS:
            try:
                params["actor"] = self.api._did_from_actor(self.groups[0])
                page = self.api._call("app.bsky.feed.getActorLikes", params)
            except (exception.AbortExtraction, exception.HttpError) as exc:
                if begun or isinstance(exc, NotLetIn):
                    raise
                self.status = 0  # it gives none this way: the long one
                yield from theirs(self)
                return
            begun = True
            yield from page["feed"]
            blank = 0 if page["feed"] else blank + 1
            if not page.get("cursor") or page["cursor"] == params.get("cursor"):
                return
            params["cursor"] = page["cursor"]
    return posts


@instead(danbooru, "DanbooruTagExtractor.posts")
def _danbooru(theirs):
    """A nick it doesn't know, favourites that are hidden: to it both are a
    search that found nothing."""
    def posts(self):
        post = None
        for post in theirs(self):
            yield post
        nick = re.fullmatch(r"ordfav:(\S+)", self.tags)
        if post is not None or not nick:
            return
        if not self.request_json(f"{self.root}/users.json",
                                 params={"search[name]": nick[1]}):
            raise exception.AbortExtraction(
                f"Danbooru не знает ника {nick[1]} — проверь его в аккаунте")
        if not self.config("password"):
            self.log.warning("Danbooru: избранное пустое или скрыто; скрытое "
                             "видно только с API-ключом")
    return posts


@contextlib.contextmanager
def _as_a_stranger(extr):
    """With no cookies, and none kept: to a stranger Fanbox gives one by the
    name of the login's."""
    ours, extr.session.cookies = extr.session.cookies, RequestsCookieJar()
    try:
        yield
    finally:
        extr.session.cookies = ours


@instead(fanbox, "FanboxExtractor._request_post")
def _fanbox(theirs):
    """Since 2026 it opens posts to browsers only when there is a login, and
    gallery-dl goes on with what the list said of a post as if that were the
    whole of it. Free ones it shows to everybody: those are asked for without
    the login. Whether a post is for this viewer at all, the list says."""
    def asked(self, item, nobody):
        """-> (the post, or None; what the site answered). Who was refused so
        many times in a row asks no more."""
        refused = same_login(self).setdefault("refused", {})
        if refused.get(nobody, 0) >= SHUT:
            return None, 403
        with _as_a_stranger(self) if nobody else contextlib.nullcontext():
            post = theirs(self, item)
        if post is not item:
            refused[nobody] = 0
            return post, 200
        if self.answered == 403:
            refused[nobody] = refused.get(nobody, 0) + 1
        return None, self.answered or "не пришёл"

    def told(self, post, words):
        said = same_login(self).setdefault("said", set())
        if words not in said:
            said.add(words)
            (self.log.info if words is FANBOX_PAID else self.log.warning)(words)
        return post

    def opened(self, item):
        cover = item.get("cover") or {}  # the post itself calls it otherwise
        if cover.get("type") == "cover_image":
            item.setdefault("coverImageUrl", cover.get("url"))
        if item.get("isRestricted"):
            return told(self, item, FANBOX_PAID)
        ours, paid = self.config("cookies"), item.get("feeRequired")
        post, answer = asked(self, item, False) if ours else (None, 403)
        if post:
            return post
        if not paid:
            post, answer = asked(self, item, True)
            if post and not post.get("isRestricted"):
                return post
            if post and not ours:  # a link: only the post itself told
                return told(self, post, FANBOX_PAID)
        self.status |= FAILED  # the rest is asked for on the next run
        if post or answer == 403:
            return told(self, post or item,
                        FANBOX_SHUT if post or paid else FANBOX_NONE)
        self.log.warning("Fanbox не открыл пост %s (ответ %s)", item["id"],
                         answer)
        return item
    return opened
