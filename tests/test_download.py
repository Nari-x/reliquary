"""Downloading, what a run takes: accounts and authors, how far a pass goes,
what is counted, skipped and marked."""
import logging
import os
import threading
import time
from types import SimpleNamespace as NS

import requests
from gallery_dl import exception
from gallery_dl.extractor.common import Extractor
from gallery_dl.extractor.message import Message

from common import (PW, ROOT, a_site, a_wire, danbooru_post, log_in, new_app, raises, run, test, until,
                    wait_for)
from reliquary import fetch
from reliquary.server import ApiError
from reliquary.sites import SITES
from reliquary.sync.plan import plan, settings_mark
from reliquary.sync.walk import login_refused


@test
def accounts_can_be_named():
    app = new_app("names")
    cookies = "# Netscape HTTP Cookie File\n.youtube.com\tTRUE\t/\tTRUE\t0\tSID\tabc\n"
    for _ in range(2):
        app.api_accounts({"action": "add", "site": "youtube", "fields": {"cookies": cookies}})
    accs = app.public_settings()["accounts"]
    assert [a["name"] for a in accs] == ["аккаунт YouTube", "аккаунт YouTube 2"]
    app.api_accounts({"action": "rename", "id": accs[1]["id"], "label": "  Музыка  "})
    accs = app.public_settings()["accounts"]
    assert [a["name"] for a in accs] == ["аккаунт YouTube", "Музыка"] and accs[1]["label"] == "Музыка"
    assert [a["nameless"] for a in accs] == [True, False]  # the first is said in the page's language
    todo, _ = plan(app.vault.settings, {"youtube"})
    assert any("(Музыка)" in t["label"] for t in todo), [t["label"] for t in todo]
    app.api_accounts({"action": "rename", "id": accs[1]["id"], "label": ""})
    assert app.public_settings()["accounts"][1]["name"] == "аккаунт YouTube 2"
    with open(os.path.join(ROOT, "reliquary/ui/static/i18n-en.js"), encoding="utf-8") as f:
        english = f.read()
    for site in SITES.values():  # with a number or without
        assert all(f'"{site.nameless}{n}": ' in english for n in ("", " {}")), site.nameless


def what_runs(app, *wanted):
    """{account id or author: {source: kinds}} — what a run would take."""
    out = {}
    for t in plan(app.vault.settings, set(wanted))[0]:
        who = t["acc"]["id"] if not t["source"].startswith("author-") else "author"
        out.setdefault(who, {})[t["source"]] = t["kinds"]
    return out


@test
def one_choice_for_a_site_and_an_accounts_own():
    """«Скачать»: the tiles are for all accounts of the site; an account
    may have its own choice, and goes back to the common one."""
    app = new_app("shared")
    for n in range(3):
        app.api_accounts({"action": "add", "site": "twitter",
                          "fields": {"username": f"n{n}", "auth_token": "x"}})
    a, b, c = [x["id"] for x in app.vault.settings["accounts"]]
    acc = lambda i: next(x for x in app.public_settings()["accounts"] if x["id"] == i)
    every = ["image", "video", "gif"]
    runs = lambda: what_runs(app, "twitter", "authors")
    app.api_authors({"action": "add", "text": "https://x.com/someone"})
    assert runs() == {**{i: {"likes": every} for i in (a, b, c)}, "author": {"author-someone": every}}
    # the site's tiles: everybody follows (the authors: by the file types)
    app.api_settings({"sites": {"twitter": {"sources": {"bookmarks": True}, "kinds": {"gif": False}}}})
    assert app.public_settings()["sites"]["twitter"]["sources"] == {
        "likes": True, "bookmarks": True, "own": False}
    both = {"likes": ["image", "video"], "bookmarks": ["image", "video"]}
    assert runs() == {a: both, b: both, c: both, "author": {"author-someone": ["image", "video"]}}
    # an account's own: only what was touched stops following
    app.api_accounts({"action": "source", "id": b, "source": "likes", "on": False})
    assert acc(b)["own"] == ["sources"] and acc(a)["own"] == []
    app.api_settings({"sites": {"twitter": {"sources": {"own": True}, "kinds": {"video": False}}}})
    assert runs()[b] == {"bookmarks": ["image"]} and set(runs()[a]) == {"likes", "bookmarks", "own"}
    app.api_accounts({"action": "kind", "id": c, "kind": "gif", "on": True})
    assert runs()[c]["likes"] == ["image", "gif"] and acc(c)["own"] == ["kinds"]
    # the same as the others again: by hand, or with «Сбросить»
    app.api_accounts({"action": "kind", "id": c, "kind": "gif", "on": False})
    app.api_accounts({"action": "same", "id": b})
    assert not any(k in x for x in app.vault.settings["accounts"] for k in ("sources", "kinds"))
    assert runs()[a] == runs()[b] == runs()[c]
    # an estimate's list is good only while all of this stays
    mark = settings_mark(app.vault.settings)
    app.api_accounts({"action": "kind", "id": a, "kind": "video", "on": True})
    assert settings_mark(app.vault.settings) != mark
    for bad in ({"action": "source", "id": a, "source": "nope", "on": True},
                {"action": "kind", "id": a, "kind": "exe", "on": True},
                {"action": "kind", "id": a, "kind": "gif", "on": "yes"}):
        raises(ApiError, app.api_accounts, bad)
    for bad in ({"nope": True}, {"likes": 1}, ["likes"]):
        raises(ApiError, app.api_settings, {"sites": {"twitter": {"sources": bad}}})
    raises(ApiError, app.api_settings, {"sync_view": "nope"})
    app.api_settings({"sync_view": "list"})
    app.api_lock(None); app.api_unlock({"password": PW})
    s = app.public_settings()
    assert s["sync_view"] == "list" and [x["own"] for x in s["accounts"]] == [["kinds"], [], []]


@test
def a_site_goes_off_with_all_of_its_accounts():
    """«Скачать», the switch beside a site's name: on again, it brings back
    those accounts that were on."""
    app = new_app("siteoff")
    for n in range(3):
        app.api_accounts({"action": "add", "site": "twitter", "fields": {"username": f"n{n}", "auth_token": "x"}})
    app.api_accounts({"action": "add", "site": "artstation", "fields": {"username": "other"}})
    a, b, c, other = [x["id"] for x in app.vault.settings["accounts"]]
    app.api_authors({"action": "add", "text": "https://x.com/someone"})  # these have switches of their own
    one = lambda acc, on: app.api_accounts({"action": "toggle", "id": acc, "on": on})
    site = lambda on: app.api_accounts({"action": "site", "site": "twitter", "on": on})
    runs = lambda: set(what_runs(app, "twitter", "artstation", "authors")) - {other, "author"}
    one(b, False)
    site(False)
    assert runs() == set() and len(what_runs(app, "twitter", "artstation", "authors")) == 2
    site(False)  # a second click on its way
    app.api_lock(None); app.api_unlock({"password": PW})
    site(True)
    assert runs() == {a, c}
    site(True)
    assert runs() == {a, c}
    # one of them switched on by hand while the site was off
    site(False); one(b, True)
    assert runs() == {b}
    site(False); site(True)
    assert runs() == {b}
    # each switched off by hand: all come back, for want of anything better
    one(b, False); site(True)
    assert runs() == {a, b, c}
    site(False); one(a, True); one(a, False); site(True)
    assert runs() == {b, c}
    for bad in ({"on": "yes"}, {}, {"on": False, "site": "pixiv"}, {"on": False, "site": "nope"}):
        raises(ApiError, app.api_accounts, {"action": "site", "site": "twitter", **bad})
    assert runs() == {b, c}


@test
def accounts_made_before_the_common_choice_keep_theirs():
    """Every account had its sources: after the first unlock the site has
    them, and a run takes exactly what it took."""
    app = new_app("shareold")
    old = lambda i, site, on=True, **src: {
        "id": i, "site": site, "on": on, "sources": src,
        "fields": {"username": i, "auth_token": "x", "sessionid": "x", "refresh_token": "x"}}
    accounts = [
        old("a1", "twitter", likes=True, bookmarks=False),
        old("a2", "twitter", likes=True, bookmarks=True),
        old("a3", "twitter", on=False, likes=False, bookmarks=True, own=True),
        old("a4", "twitter", likes=True, bookmarks=True),
        old("p1", "pixiv", public=False, private=True),   # alone: the site's
        old("i1", "instagram", on=False, own=True),       # a tie: the one in use
        old("i2", "instagram", saved=True)]
    app.vault.update_settings({"accounts": accounts})
    take = lambda: {i["id"]: {k for k, on in i["sources"].items() if on}
                    for i in app.public_settings()["accounts"]}
    before, runs = take(), what_runs(app, "twitter", "pixiv", "instagram")
    assert before["a3"] == {"bookmarks", "own"} and runs["a1"] and "a3" not in runs
    app.api_lock(None); app.api_unlock({"password": PW})
    assert take() == before and what_runs(app, "twitter", "pixiv", "instagram") == runs
    s = app.public_settings()
    own = {i["id"] for i in s["accounts"] if i["own"]}
    assert own == {"a1", "a3", "i1"}, own
    assert s["sites"]["twitter"]["sources"] == {"likes": True, "bookmarks": True, "own": False}
    assert s["sites"]["pixiv"]["sources"] == {"public": False, "private": True, "own": False}
    assert s["sites"]["instagram"]["sources"] == {"saved": True, "own": False}
    # once: an account's own choice made later is not taken for an old one
    app.api_accounts({"action": "source", "id": "p1", "source": "own", "on": True})
    app.api_lock(None); app.api_unlock({"password": PW})
    assert [i["own"] for i in app.public_settings()["accounts"] if i["id"] == "p1"] == [["sources"]]
    # a site nobody touched: its defaults, in a new vault too
    assert s["sites"]["bluesky"]["sources"] == {"likes": True, "bookmarks": False, "own": False}


@test
def counted_files_download_without_a_second_walk():
    """«Посчитать объём», then «Скачать посчитанное»: the files the estimate
    found, without going through the likes again — where the links last."""
    app = new_app("counted")
    app.vault.update_settings({"accounts": [
        {"id": "a1", "site": "twitter", "on": True, "sources": {"likes": True},
         "fields": {"username": "me", "auth_token": "x"}},
        {"id": "i1", "site": "instagram", "on": True, "sources": {"saved": True},
         "fields": {"username": "me", "sessionid": "x"}}]})
    tweets = [1, 2]
    walks, got = {"twitter": 0, "instagram": 0}, []

    def found(url):  # a site's list of likes
        if "x.com" in url:
            walks["twitter"] += 1
            return [(f"https://pbs.twimg.com/{n}.jpg",
                     {"tweet_id": n, "type": "photo", "extension": "jpg",
                      "author": {"name": "al"}}) for n in tweets]
        walks["instagram"] += 1
        return [("https://scontent.cdninstagram.com/9.jpg?oe=1",
                 {"post_id": 9, "extension": "jpg", "username": "bo"})]

    run = lambda body: (app.api_sync(body), app.syncer.wait(10))
    with a_site(app, found, got):
        run({"sites": ["twitter", "instagram"], "dry": True})
        assert got == [] and walks == {"twitter": 1, "instagram": 1}
        c = app.api_state(None)["sync"]["counted"]
        # Instagram's links are signed and short-lived: walked again
        assert c["n"] == 2 and c["walk"] == ["Instagram"] and c["left"] > 0, c
        # «Последний раз» counts downloads, not estimates
        assert app.api_state(None)["last_new"] is None
        run({"counted": True})
        assert app.api_state(None)["last_new"] == 3
        assert walks == {"twitter": 1, "instagram": 2}, walks
        assert sorted(got) == ["https://pbs.twimg.com/1.jpg", "https://pbs.twimg.com/2.jpg",
                               "https://scontent.cdninstagram.com/9.jpg?oe=1"], got
        assert app.vault.has("tw:1:1") and app.vault.has("ig:9:1")
        assert app.vault.is_synced("twitter:a1:likes:image")    # a whole pass
        assert app.api_state(None)["sync"]["counted"] is None   # used up
        raises(ApiError, app.api_sync, {"counted": True})
        # stale: other settings, too old, a lock — the list is gone
        tweets.append(3)
        for spoil in (lambda: app.vault.update_settings({"max_video_mb": 50}),
                      lambda: app.syncer.counted.update(at=time.time() - fetch.COUNTED_TTL - 1),
                      lambda: (app.api_lock(None), app.api_unlock({"password": PW}))):
            run({"sites": ["twitter"], "dry": True})
            assert app.api_state(None)["sync"]["counted"]["n"] == 1
            spoil()
            assert app.api_state(None)["sync"]["counted"] is None
            raises(ApiError, app.api_sync, {"counted": True})
        # a token the site renewed on the way doesn't spoil it
        run({"sites": ["twitter"], "dry": True})
        accs = app.vault.settings["accounts"]
        app.vault.update_settings({"accounts": [dict(a, fields=dict(a["fields"], auth_token="y"))
                                                for a in accs]})
        assert app.api_state(None)["sync"]["counted"]["n"] == 1
        # any other run makes it stale too
        run({"sites": ["instagram"]})
        assert app.api_state(None)["sync"]["counted"] is None


@test
def big_posts_limit_takes_any_number():
    """«Скачать», a site's part, «Большие посты»: the limit is a number of one's own,
    not one from a list."""
    app = new_app("maxpost")
    s = app.api_settings({"sites": {"twitter": {"max_post_files": 37}}})["settings"]
    assert s["sites"]["twitter"]["max_post_files"] == 37
    assert app.api_settings({"sites": {"twitter": {"max_post_files": 0}}})["settings"]["sites"]["twitter"]["max_post_files"] == 0
    for bad in (-1, 100_001, 2.5, "5", True):
        raises(ApiError, app.api_settings, {"sites": {"twitter": {"max_post_files": bad}}})


@test
def a_guess_is_no_reason_to_skip_a_video():
    """2026-12-29: TikTok's videos of 2 MB were skipped as «20 МБ (больше
    лимита)». That was the program's own guess, made for want of a size; only
    what the site tells of this very video counts."""
    app, got = new_app("guess"), []

    def post(n, *qualities):
        return (f"https://v.tiktok.com/{n}.mp4", {
            "id": str(n), "num": 0, "extension": "mp4", "type": "video", "author": {"uniqueId": "a"},
            "video": {"size": 1, "bitrateInfo": [{"PlayAddr": {"DataSize": size, "Width": w, "Height": w * 2}}
                                                 for size, w in qualities]}})

    with a_site(app, lambda url: [
            post(1, ("1900000", 576), ("5000000", 1080)), post(2, ("1900000", 576), ("50000000", 1080)),
            post(3), post(4, ("?", 576))], got):
        app.api_settings({"max_video_mb": 6})
        link = {"links": ["https://www.tiktok.com/@a"]}
        app.syncer.start([], dry=True, job=link)
        st = wait_for(app.syncer)
        # an estimate goes by the best quality, that's the one that is taken
        # and nothing takes more than the limit, whatever is guessed of it
        assert st.est["video"] == {"n": 3, "bytes": 5_000_000 + 2 * 6 * 1024 * 1024}, st.est
        assert st.limited == 1 and not got
        app.syncer.start([], job=link)
        st = wait_for(app.syncer)
        assert [url[-5] for url in got] == ["1", "3", "4"], (got, list(st.log))
        assert [line["text"][:33] for line in st.log if "лимита" in line["text"]] == \
            ["Пропущено видео 48 МБ (больше лим"], list(st.log)


@test
def big_posts_skip_whole_where_the_site_doesnt_count():
    """Fanbox, Fantia, Patreon don't say how many files a post has: its
    files wait until the post is whole, so a post over «Большие посты» is
    skipped whole, never its first files taken; the rest know «N из M»."""
    app, got = new_app("hold"), []
    with a_site(app, lambda url: [
            (f"https://x.fanbox.cc/{post}/{num}.jpg", {
                "id": post, "num": num, "extension": "jpg",
                "creatorId": "artist", "user": {"name": "A"}})
            for post, n in (("100", 5), ("200", 2), ("300", 4))
            for num in range(1, n + 1)], got):
        app.api_accounts({"action": "add", "site": "fanbox",
                          "fields": {"cookie": "abc"}})
        app.api_settings({"sites": {"fanbox": {"max_post_files": 3}}})
        app.api_sync({"sites": ["fanbox"]})
        wait_for(app.syncer)
        posts = sorted({k.split(":")[1] for k in (i["key"] for i in app.vault.items())})
        assert posts == ["200"], (posts, list(app.syncer.state.log)[-4:])
        assert len(got) == 2  # nothing of the 5- and 4-file posts was fetched
        assert app.syncer.state.limited == 2
        assert {i["count"] for i in app.vault.items()} == {2}
        # no limit: everything, each file knowing how many its post has
        app.api_settings({"sites": {"fanbox": {"max_post_files": 0}}})
        app.api_sync({"sites": ["fanbox"], "full": True})
        wait_for(app.syncer)
        counts = {i["key"]: i["count"] for i in app.vault.items()}
        assert len(counts) == 11 and counts["fb:100:5"] == 5 and counts["fb:300:1"] == 4, counts


@test
def a_raised_limit_brings_back_what_it_skipped():
    """The next run walks the whole history again once a limit is raised:
    against the limit files were skipped for, not one that stood there while
    the number was being typed, and also when it is raised during a run."""
    app = new_app("raised")
    v = app.vault
    marks = [f"{s}:a1:likes:video" for s in ("twitter", "pixiv")] + [
        "other:author-x:video"]

    def limit(mb):
        got = app.api_settings({"max_video_mb": mb})["full_next"]
        assert v.settings["max_video_mb"] == mb
        assert got is not v.is_synced(marks[0]) and got is not v.is_synced(marks[2])
        assert v.is_synced(marks[1])  # no videos there
        v.mark_synced(marks)
        return got

    v.mark_synced(marks)
    # «500» typed slowly over «no limit», then over «50»
    assert [limit(n) for n in (5, 50, 500)] == [False] * 3
    app.api_settings({"max_video_mb": 50})
    app.syncer.video_ran = 50  # as after a run
    assert [limit(n) for n in (6, 60, 600, 0)] == [False, True, True, True]
    app.syncer.video_ran = None  # the vault opened anew, with a limit
    app.vault.update_settings({"max_video_mb": 50})
    assert [limit(n) for n in (5, 50, 500)] == [False, False, True]

    raise_it = [False, True, False]  # in the middle of which run
    passes = []

    def found(url):
        passes.append(1)
        if raise_it[len(passes) - 1]:
            app.api_settings({"sites": {"fanbox": {"max_post_files": 7}}})
        return []

    with a_site(app, found):
        app.api_accounts({"action": "add", "site": "fanbox",
                          "fields": {"cookie": "abc"}})
        app.api_settings({"sites": {"fanbox": {"max_post_files": 3}}})
        synced = []
        for _ in raise_it:
            app.api_sync({"sites": ["fanbox"]})
            wait_for(app.syncer)
            synced.append(any(k.startswith("fanbox:") for k in v.index["synced"]))
        assert synced == [True, False, True] and len(passes) == 3, (synced, passes)


@test
def a_file_that_is_gone_holds_nothing_back():
    """One dead file of a source made it "ended with an error": each run after
    it went through the whole list again, and nothing was «Нет на сайте»."""
    def danbooru(posts, refused, how):
        def answer(url, query, request):
            if "posts.json" in url:
                return 200, [danbooru_post(n) for n in posts] if query.get("page", "1") == "1" else []
            if ".donmai.us/original/" in url and int(url.rpartition("/")[2][:-4]) in refused:
                if not how:
                    raise requests.exceptions.ConnectionError("dropped")
                return how, ""
        return answer
    flag, ten = "danbooru:a1:favorites:image", range(10, 0, -1)
    for refused, how, words, done in (
            ([3], 404, "такого файла на сайте уже нет", True),
            ([3], 403, "сайт не отдал файл (ответ 403)", False), ([3], 0, "сайт не ответил", False),
            (range(1, 8), 404, "такого файла на сайте уже нет", False)):  # so many: the site may be out of order
        app = new_app("deadfile")
        log_in(app, "danbooru")
        with a_wire(danbooru(ten, refused, how)):
            st, log = run(app, "danbooru")
        assert st.new == 10 - len(refused) and st.failed == len(refused), (how, log)
        assert f"Не скачалось https://danbooru.donmai.us/posts/3: {words}" in log, log
        assert app.vault.is_synced(flag) is done and not any("завершилось с ошибкой" in w for w in log), (how, log)
        # a full pass: the list is whole, whatever came of its files
        with a_wire(danbooru([n for n in ten if n != 9], refused, how)):
            run(app, "danbooru", full=True)
        assert bool(app.vault.item("db:9:1").get("gone")), how
        with a_wire(danbooru(ten, [], 0)):
            st, log = run(app, "danbooru")
        assert st.new == len(refused) and app.vault.is_synced(flag), (how, log)
        app.shutdown()


@test
def gone_from_the_site_after_a_full_pass():
    """«Нет на сайте»: a clean full pass marks the source's files whose post
    it no longer lists, and unmarks them when they are back; a quick pass,
    a pass with errors or one listing far less than the vault holds marks
    nothing."""
    app, many = new_app("gone"), fetch.GONE_MANY
    walk = {"posts": ("100", "200", "300"), "status": 0}

    def found(url):
        return [(f"https://x.fanbox.cc/{post}/1.jpg", {
            "id": post, "num": 1, "extension": "jpg", "creatorId": "artist",
            "user": {"name": "A"}}) for post in walk["posts"]], walk["status"]

    def run(full=True, **change):
        walk.update(change)
        app.api_sync({"sites": ["fanbox"], "full": full})
        wait_for(app.syncer)
        return {i["key"].split(":")[1] for i in app.vault.items() if i.get("gone")}

    with a_site(app, found):
        app.api_accounts({"action": "add", "site": "fanbox",
                          "fields": {"cookie": "abc"}})
        assert run() == set() and len(app.vault.items()) == 3
        # post 200 deleted on the site
        assert run(posts=("100", "300")) == {"200"}
        assert app.api_state(None)["stats"]["gone"] == 1
        shown = app.api_items({"gone": "1"})["items"]
        assert [i["key"] for i in shown] == ["fb:200:1"] and shown[0]["gone"] > 0
        assert any("больше нет на сайте" in l["text"] for l in app.syncer.state.log)
        # the mark keeps the time it was first noticed
        at = shown[0]["gone"]
        assert run() == {"200"}
        assert app.api_items({"gone": "1"})["items"][0]["gone"] == at
        # nothing is marked by a quick pass, an error, an empty list
        assert run(full=False, posts=("100",)) == {"200"}
        assert run(posts=("100",), status=4) == {"200"}
        assert run(posts=(), status=0) == {"200"}
        assert any("сайт показал меньше" in l["text"] for l in app.syncer.state.log)
        # nor by a list missing much more than usual
        fetch.GONE_MANY = 1
        try:
            assert run(posts=("300",)) == {"200"}
        finally:
            fetch.GONE_MANY = many
        # back on the site: the mark goes
        assert run(posts=("100", "200", "300")) == set()
        assert app.api_state(None)["stats"]["gone"] == 0


@test
def a_dead_login_is_marked_and_can_be_checked():
    assert login_refused(exception.AuthenticationError()) == "сайт не принял вход"
    assert login_refused(exception.NotFoundError()) is None
    app, refuse = new_app("logincheck"), []

    def found(url):
        if refuse:
            raise exception.HttpError("", NS(status_code=403, reason="", url=url))
        return [("https://x.fanbox.cc/a.jpg", {"extension": "jpg", "id": 1})]

    with a_site(app, found):
        r = app.api_accounts({"action": "add", "site": "fanbox",
                              "fields": {"cookie": "abc"}})
        acc = r["settings"]["accounts"][0]
        assert acc["login"] is None
        app.api_login_check({"id": acc["id"]})
        wait_for(app.syncer)
        acc = app.public_settings()["accounts"][0]
        assert acc["login"]["ok"] is True, app.syncer.state.log[-3:]
        # the page says what is running, and that it brings no files
        assert app.api_state(None)["sync"]["job"] == "check"
        refuse.append(True)
        app.api_login_check({"id": acc["id"]})
        wait_for(app.syncer)
        acc = app.public_settings()["accounts"][0]
        assert acc["login"]["ok"] is False and "403" in acc["login"]["why"]
        assert not app.syncer.state.new  # nothing was downloaded
        # a new cookie: the old verdict is gone
        app.api_accounts({"action": "update", "id": acc["id"],
                          "fields": {"cookie": "def"}})
        assert app.public_settings()["accounts"][0]["login"] is None
        raises(ApiError, app.api_login_check, {"id": "nope"})


@test
def a_profiles_parts_are_walked_and_links_away_are_not():
    """gallery-dl hands a profile out as several pages (posts, reposts…),
    each an extractor of its own, and links in posts the same way."""
    class Profile(Extractor):
        category, subcategory, pattern = "reliquary-test", "user", r"reliquary-test:user$"

        def items(self):
            yield Message.Queue, "reliquary-test:posts", {"_extractor": Posts}
            yield Message.Queue, "reliquary-test:posts", {"_extractor": Posts}
            yield Message.Queue, "elsewhere:x", {"_extractor": Elsewhere}
            yield Message.Queue, "https://nobody.example/x", {}
            yield Message.Directory, "", {}
            yield Message.Url, "https://a/0.jpg", {"n": 0}

    class Posts(Profile):
        subcategory, pattern = "posts", r"reliquary-test:posts$"

        def items(self):
            yield Message.Directory, "", {}
            yield Message.Url, "https://a/1.jpg", {"n": 1}
            raise exception.AuthorizationError("log in")

    class Elsewhere(Profile):
        category, pattern = "elsewhere", r"elsewhere:x$"

    got = []
    walk = fetch.Collector(Profile.from_url("reliquary-test:user"), lambda url, kw, extr: got.append(
        (url, kw["n"], extr.subcategory)))
    logging.getLogger("reliquary-test").disabled = True  # (it is said on the screen otherwise)
    status = walk.run()
    assert got == [("https://a/1.jpg", 1, "posts"), ("https://a/0.jpg", 0, "user")], got
    assert status and walk.login_refused  # a part that wasn't let in is told of by the whole


@test
def two_clicks_start_one_download():
    app, begun, said = new_app("clicks"), [], []

    def start(*what, **how):  # so slow that the second click comes meanwhile
        begun.append(what)
        until(lambda: len(clicks) == 2 and clicks[1].is_alive())
        time.sleep(0.05)
        app.syncer.state.running = True
        return True

    def click():
        try:
            app.api_sync({"sites": ["twitter"]})
        except ApiError as exc:
            said.append(str(exc))

    app.syncer.start = start
    clicks = [threading.Thread(target=click)]
    clicks[0].start()
    clicks.append(threading.Thread(target=click))
    clicks[1].start()
    for thread in clicks:
        thread.join(10)
    assert len(begun) == 1 and said == ["Подожди конца скачивания"], (begun, said)
