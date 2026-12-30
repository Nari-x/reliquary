"""A login that is over, or whose owner the site first wants something of: each
site says it in its own way. And what is no word against a login. The sites
are the tests' own, gallery-dl asks them itself (a_wire)."""
from unittest.mock import patch

import requests
from gallery_dl import cache, config
from gallery_dl.extractor import common
from gallery_dl.extractor.tumblr import TumblrAPI

from common import LOGIN, a_wire, log_in, new_app, run, test, x_user
from reliquary.sites import SITES

OVER = "сайт не принял вход"


def always(status, body, headers=None):
    return lambda url, query, request: (status, body, headers or {})


def leads_to(page):
    """Instagram: any question ends on another page."""
    page = "https://www.instagram.com" + page
    return lambda url, query, request: (200, "<html>") if url == page else (302, "", {"Location": page})


def x_says(status, words):
    return always(status, {"errors": [{"message": words, "code": 0}]})


def pins(url, query, request, known=False, more=None):
    """Pinterest to a stranger: the open boards' pins, as if that were all."""
    if "/resource/" in url:
        return 200, {"resource_response": {"data": [a_pin(1), a_pin(2)]}, "resource": {"options": {"bookmarks": more}},
                     "client_context": {"is_authenticated": known}}


def a_pin(n):
    return {"id": str(n), "title": f"pin {n}", "created_at": "Tue, 01 Dec 2026 10:00:00 +0000",
            "pinner": {"username": "painter", "full_name": "Painter"},
            "images": {"orig": {"url": f"https://i.pinimg.com/originals/aa/pic{n}.png", "width": 9, "height": 9}}}


def fantia(who):
    """The page of the fanclubs is the login page; who: is anybody logged in?"""
    return lambda url, query, request: (who, {}) if url.endswith("/api/v1/me") else (200, "<title>ログイン</title>")


def patreon(who):
    return lambda url, query, request: (who, {}) if "current_user" in url else (200, {"data": [], "links": {}})


def bluesky(url, query, request):
    """Turns the login down; and the list of likes, open to all, is empty."""
    if "Session" in url:
        return 401, {"error": "AuthenticationRequired", "message": "Invalid identifier or password"}
    return 200, {"did": "did:plc:a", "records": [], "service": [
        {"type": "AtprotoPersonalDataServer", "serviceEndpoint": "https://pds.example"}]}


REFUSALS = [
    ("fanbox", always(401, {"error": "general_error"}), OVER),
    ("fansly", always(401, {"success": False}), OVER),
    ("tumblr", always(401, {"meta": {"status": 401, "msg": "Unauthorized"}, "response": [],
                            "errors": [{"title": "Unauthorized", "code": 1016, "detail": "Unable to authorize"}]}), OVER),
    ("danbooru", always(401, {"success": False, "message": "Invalid API key"}), OVER),
    ("pixiv", always(400, {"has_error": True, "error": "invalid_grant"}), OVER),
    ("deviantart", always(400, {"error": "invalid_request", "error_description": "The refresh_token is invalid."}), OVER),
    ("bluesky", bluesky, OVER),
    ("bluesky", always(401, {"error": "AuthFactorTokenRequired", "message": "A code was sent"}), "Bluesky просит код"),
    ("twitter", x_says(401, "Could not authenticate you"), OVER),
    ("twitter", x_says(403, "To protect our users, this account is temporarily locked. Please log in to unlock it."),
     "X временно закрыл"),
    ("twitter", x_says(403, "Your account is suspended and is not permitted to access this feature."), "X заблокировал"),
    ("instagram", leads_to("/accounts/login/"), OVER),
    ("instagram", leads_to("/"), OVER),
    ("instagram", leads_to("/challenge/"), "Instagram просит подтвердить"),
    ("instagram", always(400, {"message": "checkpoint_required"}), "Instagram просит подтвердить"),
    # these show what a stranger sees, and no word of a login
    ("pinterest", pins, OVER), ("fantia", fantia(401), OVER), ("patreon", patreon(401), OVER)]


@test
def a_login_that_is_over_is_said_to_be_one():
    app = new_app("refused")
    for site, answer, why in REFUSALS:
        for how in ({"job": {"check": "a1"}}, {"dry": True}):
            log_in(app, site)
            with a_wire(answer) as asked:
                _, log = run(app, site, **how)
            mark = app.vault.login_state("a1")
            assert not mark["ok"] and mark["why"].startswith(why), (site, how, mark, log)
            # Bluesky sends the code by mail: one try is one letter
            assert sum("Session" in url for url in asked) < 2, (site, asked)
            # in words, whoever's: nothing of gallery-dl's own, no "empty"
            assert [w for w in log if why in w or why == OVER and "вход не принят" in w], (site, how, log)
            # "renew it" is no advice to somebody whose account is locked
            assert why == OVER or not any("обнови его" in w for w in log), (site, how, log)
            assert not any("здесь пусто" in w or "Could not" in w for w in log[-2:]), (site, how, log)
    app.shutdown()


def lost(url, query, request):
    raise requests.exceptions.ConnectionError("no internet")


@test
def trouble_on_the_way_is_no_word_against_a_login():
    """No internet, a site that is down: the account's mark stays as it was,
    and the log says what happened in words."""
    app = new_app("trouble")
    for site in LOGIN:
        for answer in (lost, always(503, "<html>Service Unavailable")):
            log_in(app, site)
            before = dict(app.vault.login_state("a1"))
            for how in ({"job": {"check": "a1"}}, {}):
                with a_wire(answer):
                    _, log = run(app, site, **how)
                assert app.vault.login_state("a1") == before, (site, log)
                told = " ".join(log)
                assert "не ответил" in told or "неполадки" in told or "не отдал список" in told, (site, log)
                assert not any(w in told for w in ("вход не принят", "вход устарел", "Error", "error", "здесь пусто")), (
                    site, how, log)
            assert not any(app.vault.is_synced(f"{site}:a1:{s}:image") for s in SITES[site].sources), site
    app.shutdown()


def a_photo(n):
    """An Instagram post, in the shape its saved list has."""
    return {"media": {"pk": str(1000 + n), "id": f"{1000 + n}_7", "code": f"C{n}", "taken_at": 1_790_000_000 - n,
                      "media_type": 1, "original_width": 9, "original_height": 9, "caption": {"text": f"post {n}"},
                      "user": {"pk": "7", "id": "7", "username": "painter", "full_name": "Painter"},
                      "image_versions2": {"candidates": [{"url": f"https://scontent.cdninstagram.com/{n}.jpg",
                                                          "width": 9, "height": 9}]}}}


def saved(more):
    """Instagram's list: one post, and then more(address)."""
    def answer(url, query, request):
        if "/feed/saved/" in url and not query.get("max_id"):
            return 200, {"items": [a_photo(1)], "more_available": True, "next_max_id": "2", "status": "ok"}
        if "www.instagram.com" in url:
            return more(url, query, request)
    return answer


def x_without_a_list(name, **more):
    """X tells whose page it is, and gives no list with it."""
    user = {**x_user(name), **more}
    return lambda url, query, request: (200, {"data": {"user": {"result": user if "ByScreenName" in url else {}}}})


@test
def a_site_that_wants_something_else_is_not_the_login():
    app = new_app("notthelogin")
    for site, nick, answer, said in (
            ("instagram", "me", always(401, {"message": "Please wait a few minutes before you try again."}),
             "Instagram просит подождать"),
            ("instagram", "me", saved(leads_to("/")), "Instagram прервал список"),
            # somebody else's list on X (whose it is, gallery-dl remembers by the nick)
            ("twitter", "shy", x_without_a_list("shy", privacy={"protected": True}),
             "X: @shy показывает свои посты только тем, кого одобрил"),
            ("twitter", "angry", x_without_a_list("angry", relationship_perspectives={"blocked_by": True}),
             "X: @angry закрыл этому аккаунту доступ к своим постам"),
            ("twitter", "other", x_without_a_list("other"),
             "X: список не открылся. Лайки X показывает только их владельцу")):
        log_in(app, site, username=nick)
        with a_wire(answer):
            _, log = run(app, site)
        assert any(w.startswith(said) for w in log), (said, log)
        assert app.vault.login_state("a1")["ok"] and not any("вход не принят" in w for w in log), (said, log)
        assert not any(w in " ".join(log) for w in ("Error", "здесь пусто")), log
    # what had come before Instagram led away is there, and the rest is asked for the next time
    assert [i["key"] for i in app.vault.items()] == ["ig:1001:1"], [i["key"] for i in app.vault.items()]
    assert not app.vault.is_synced("instagram:a1:saved:image")
    app.shutdown()


@test
def nothing_of_a_login_outlives_the_lock():
    """gallery-dl keeps its tokens for the next run, and what it was told of
    the accounts."""
    def pixiv(url, query, request):
        return (200, {"response": {"user": {"id": "1"}, "access_token": "SECRET-1"}}) if "/auth/token" in url else (
            200, {"illusts": [], "next_url": None})

    def kept():
        return str((config._config, common.CACHE_MEMORY, [*cache.get("ALL")], TumblrAPI.BLOG_CACHE))
    app = new_app("outlives")
    log_in(app, "pixiv", refresh_token="SECRET-2")
    with a_wire(pixiv):
        run(app, "pixiv")
        assert "SECRET-1" in kept() and "SECRET-2" in kept(), kept()
        app.api_lock(None)
        assert "SECRET" not in kept(), kept()
    app.shutdown()


@test
def a_good_login_with_nothing_there_is_fine():
    """No subscriptions yet: the site knows who it is, and says so; one that
    says neither is no reason for a mark, nor for calling the list broken."""
    app = new_app("nothingthere")
    for site, answer, ok in (("patreon", patreon(200), True), ("fantia", fantia(200), True),
                             ("patreon", patreon(404), None), ("patreon", patreon(503), None)):
        log_in(app, site)
        app.vault.forget_login("a1")
        with a_wire(answer):
            _, log = run(app, job={"check": "a1"})
        assert (app.vault.login_state("a1") or {}).get("ok") is ok, (site, log)
        assert ("вход работает, но здесь пусто" if ok else "сайт ответил без ошибки, но ничего") in log[-1], log
    app.shutdown()


@test
def a_login_that_works_again_is_marked_so():
    """By the site's own word: whatever became of the list, and by a link."""
    app = new_app("again")

    def cut(url, query, request):
        return lost(url, query, request) if "bookmarks" in query.get("data", "") else pins(
            url, query, request, known=True, more=["next"])
    for how in ((["pinterest"], {}), ([], {"job": {"links": ["https://www.pinterest.com/pin/1/"]}})):
        log_in(app, "pinterest")
        app.vault.set_login("a1", False, OVER)
        with a_wire(cut):
            _, log = run(app, *how[0], **how[1])
        assert app.vault.login_state("a1")["ok"], (how, log)
    app.shutdown()


@test
def every_account_has_a_login_of_its_own():
    """Two of one site in the same run, one of them is over."""
    app = new_app("twoofthem")
    logins = {"a1": "old", "a2": "good", "a3": "older"}
    app.vault.update_settings({"accounts": [
        {"id": acc, "site": "patreon", "on": True, "fields": {"cookie": cookie}} for acc, cookie in logins.items()]})
    with a_wire(lambda url, query, request: patreon(
            200 if "session_id=good" in request.headers["Cookie"] else 401)(url, query, request)):
        _, log = run(app, "patreon")
    assert {acc: app.vault.login_state(acc)["ok"] for acc in logins} == {"a1": False, "a2": True, "a3": False}, log
    app.shutdown()


@test
def youtube_takes_a_cookie_back():
    """The one sign of a login that is over: to a stranger one's own list
    just "does not exist". And a list that breaks off is not the whole."""
    from yt_dlp import YoutubeDL  # (slow: no other test here needs it)
    from yt_dlp.utils import DownloadError
    flag, asked = "youtube:a1:likes:video", []

    def answers(how):
        def extract_info(self, url, download=True, **_):
            asked.append(self.params)
            if how == "dead":
                self.cookiejar.clear(".youtube.com", "/", "LOGIN_INFO")
            if how in ("dead", "no such list"):
                raise DownloadError("ERROR: [youtube:tab] LL: YouTube said: The playlist does not exist.")

            def entries():
                yield {"id": "v1", "title": "one", "duration": 60}
                if how == "cut":
                    raise DownloadError("ERROR: [youtube:tab] LL: Incomplete data received")
            return {"id": "LL", "entries": entries()}
        return patch.object(YoutubeDL, "extract_info", extract_info)

    def video(self, meta, client, info):
        meta.update(blob=self.vault.put_bytes(b"video"), size=5, ext="mp4", mime="video/mp4")
    app = new_app("ytlogin")
    with patch.object(type(app.syncer), "_ytdl_video", video):
        for how, cookies, ok, words, done in (
                ("fine", ("SID", "LOGIN_INFO"), True, None, True),
                ("cut", ("SID", "LOGIN_INFO"), True, "YouTube: не отдал список до конца", False),
                ("dead", ("SID", "LOGIN_INFO"), False, "вход не принят", False),
                # a file of cookies without it: nothing is known of the login
                ("no such list", ("SID",), True, "такого списка нет, или его видит только хозяин", False)):
            log_in(app, "youtube", cookies="\n".join("\t".join(
                (".youtube.com", "TRUE", "/", "TRUE", "2000000000", name, "x")) for name in cookies))
            with answers(how):
                _, log = run(app, "youtube")
                told = " ".join(log)
                assert app.vault.login_state("a1")["ok"] is ok and app.vault.is_synced(flag) is done, (how, log)
                assert words in told if words else "ошибк" not in told, (how, log)
                assert how != "dead" or "такого списка нет" not in told, log
                _, log = run(app, job={"check": "a1"})
                assert app.vault.login_state("a1")["ok"] is ok, (how, log)
                assert any("вход работает" in w for w in log) is (how in ("fine", "cut")), (how, log)
    # what the program asks of yt-dlp for that
    assert asked[0]["extractor_args"]["youtube"]["raise_incomplete_data"] and "no-youtube-unavailable-videos" in asked[0][
        "compat_opts"], asked[0]
    app.shutdown()
