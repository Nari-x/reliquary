"""Whose the login is. A site that doesn't take it often says nothing of the
kind: it shows what a stranger sees, leads to another page, answers in the
words of any other error; and gallery-dl takes that for all there is.
"""
import contextlib
import re

from gallery_dl import cache, exception
from gallery_dl.extractor import (bluesky, common, instagram, pinterest,
                                  tumblr, twitter)

from . import tiktok
from .base import NotLetIn, aside, instead, same_login

# where these say who is logged in; to nobody they answer 401
WHO = {"fanbox": "https://api.fanbox.cc/plan.listSupporting",
       "fantia": "https://fantia.jp/api/v1/me",
       "patreon": "https://www.patreon.com/api/current_user"
                  "?include=[]&json-api-version=1.0"}

X_LOCKED = ("X временно закрыл этот аккаунт: открой x.com и пройди проверку, "
            "которую он покажет")
X_BANNED = "X заблокировал этот аккаунт"
IG_CHECK = ("Instagram просит подтвердить вход: открой instagram.com и пройди "
            "проверку, которую он покажет")
IG_SLOWER = ("Instagram просит подождать несколько минут — остальное возьмётся "
             "в следующий раз")
IG_AWAY = ("Instagram прервал список и увёл на главную страницу — остальное "
           "возьмётся в следующий раз")
BS_CODE = ("Bluesky просит код из письма: вместо обычного пароля впиши пароль "
           "приложения (App Password)")


def known(extr):
    """Does the site know the login it was given? None: it doesn't tell, or
    there was none to give."""
    if not extr.config("cookies"):
        return None
    if extr.category == "tiktok":
        return tiktok.known(extr)
    login = same_login(extr)
    if "known" not in login and extr.category in WHO:
        login["known"] = None
        with contextlib.suppress(exception.ExtractionError), aside(extr):
            resp = common.Extractor.request(
                extr, WHO[extr.category], expected=range(400, 500),
                headers=getattr(extr, "headers", None), interval=False,
                retries=0)
            login["known"] = {200: True, 401: False}.get(resp.status_code)
    return login.get("known")


def forget():
    """What gallery-dl keeps of the logins it was given, for the next run:
    their tokens, whose they are, what the sites have shown to them."""
    common.CACHE_MEMORY.clear()
    cache.clear("ALL")
    getattr(tumblr.TumblrAPI, "BLOG_CACHE", {}).clear()
    tiktok.forget_profiles()


@instead(pinterest, "PinterestAPI._call")
def _pinterest(theirs):
    """It says with every answer whether it is for somebody logged in; to
    others it shows the open boards only."""
    def call(self, *args, **kwargs):
        data = theirs(self, *args, **kwargs)
        told = (data.get("client_context") or {}).get("is_authenticated")
        if told is not None:
            same_login(self.extractor)["known"] = bool(told)
        return data
    return call


@instead(twitter, "TwitterAPI._call")
def _x(theirs):
    def call(self, *args, **kwargs):
        try:
            return theirs(self, *args, **kwargs)
        except exception.ExtractionError as exc:
            for said, why in (("ould not authenticate you", None),
                              ("temporarily locked", X_LOCKED),
                              ("our account is suspended", X_BANNED)):
                if said in str(exc):
                    raise NotLetIn(why) from exc
            raise
    return call


@instead(instagram, "InstagramExtractor.request")
def _instagram(theirs):
    """It leads a login that is over to its front page; and, now and then, a
    good one as well, in the middle of a list."""
    def request(self, *args, **kwargs):
        login = same_login(self)
        try:
            resp = theirs(self, *args, **kwargs)
        except exception.HttpError as exc:
            said = getattr(exc.response, "text", "")
            if "checkpoint_required" in said or "challenge_required" in said:
                raise NotLetIn(IG_CHECK) from exc
            if "wait a few minutes" in said:  # with a 401, to a good login
                raise exception.AbortExtraction(IG_SLOWER) from exc
            raise
        except exception.AbortExtraction as exc:
            to = re.search(r"redirect to (\w+) page", str(exc))
            to = to and to[1]
            if to == "home" and login.get("answered"):
                raise exception.AbortExtraction(IG_AWAY) from exc
            if to in ("home", "login", "challenge"):
                raise NotLetIn(IG_CHECK if to == "challenge" else None) \
                    from exc
            raise
        login["answered"] = True
        return resp
    return request


@instead(tumblr, "TumblrAPI._call")
def _tumblr(theirs):
    def call(self, *args, **kwargs):
        try:
            return theirs(self, *args, **kwargs)
        except exception.AbortExtraction as exc:
            if self.extractor.answered == 401:
                raise NotLetIn() from exc
            raise
    return call


@instead(bluesky, "BlueskyAPI._authenticate_impl")
def _bluesky(theirs):
    """An account with a second step: a code comes by mail, and gallery-dl
    wants it typed into its console."""
    def log_in(self, *args, **kwargs):
        try:
            return theirs(self, *args, **kwargs)
        except exception.AbortExtraction as exc:
            if "input required" in str(exc):
                raise NotLetIn(BS_CODE) from exc
            raise
    return log_in
