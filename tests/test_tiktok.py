"""TikTok: whose the login is, and the lists that only their owner sees."""
import contextlib
import json
import logging
import time
from types import SimpleNamespace as NS
from unittest.mock import patch
from urllib.parse import parse_qs, urlparse

from gallery_dl.extractor import tiktok

from common import fake_items, new_app, test, wait_for
from reliquary import fetch
from reliquary.gdl import tiktok as lists
from reliquary.logins import LOGINS, Cookie
from reliquary.sites import SITES
from reliquary.sync.files import STREAK

TOP = 1_797_000_000_000  # ms: where the second page of a list begins
PHOTOS = "9"  # the post that is three pictures


def login(user="mine", **more):
    """The fields the login window brings home, TikTok having given it these."""
    jar = {name: Cookie(name, value, ".tiktok.com", "/", 4_000_000_000) for name, value in {
        "sessionid": user, "tt-target-idc": "eu-ttp2", "store-idc": "no1a", **more}.items() if value}
    return LOGINS["tiktok"].taken(jar, {"yes": True, "id": "1", "nick": "me"})["fields"]


@contextlib.contextmanager
def a_tiktok(*pages, closed=False, shown="", likes=0, mute=False, slips=0, gone=(), stub=()):
    """www.tiktok.com the way it was on 2026-12-29 -> the addresses it was
    asked for. The pages of @me's lists are lists of post ids; None: a page
    that never comes. A login is known by sessionid together with
    tt-target-idc, by one of them it is nobody's. A list of likes that isn't
    shown to who asks: "there is more" on empty pages, a hundred of them;
    shown="all": everybody sees it, "unsaid": and the profile doesn't say so.
    mute: a request without the signature of TikTok's own page gets no answer.
    slips: so many times the second page doesn't come. gone: posts that are
    listed, and their pages say there is no such post. stub: posts the list
    tells next to nothing of."""
    asked, given, slipped = [], {}, []

    def post(n, where):
        """On its page or in a list: the addresses of a video differ, and
        those in a list open for nobody."""
        if where == "list" and n in stub:
            return {"id": n, "author": {"uniqueId": "a"}}
        told = {"id": n, "desc": f"post {n}", "createTime": 1700000000, "author": {"uniqueId": "a", "nickname": "A"}}
        if n == PHOTOS:
            return {**told, "imagePost": {"images": [
                {"imageURL": {"urlList": [f"https://p.tiktok.com/{n}-{i}.jpeg"]}, "imageWidth": 30, "imageHeight": 40}
                for i in (1, 2, 3)]}}
        at = f"https://v.tiktok.com/{where}/{n}"
        return {**told, "video": {"format": "mp4", "width": 1080, "height": 1920, "playAddr": f"{at}/any", "bitrateInfo": [
            {"PlayAddr": {"Width": w, "Height": w * 2, "DataSize": str(w * 1000), "UrlList": [f"{at}/{w}"]}}
            for w in (576, 1080)]}}

    def a_list(url, mine):
        at = urlparse(url)
        name, begin = at.path, parse_qs(at.query)["cursor"][0]
        n = len(given.setdefault(name, []))
        # (own videos and reposts gallery-dl pages through by its own counting)
        assert not n or "creator" in name or "repost" in name or begin == given[name][-1], (begin, given)
        hidden = pages and not mine and not shown and "favorite" in name
        last, posts = (99, ()) if hidden else ((len(pages) or 1) - 1, (pages or [()])[n])
        if n == 1 and len(slipped) < slips:
            slipped.append(url)
            return ""
        if mute or posts is None:
            return ""
        given[name].append(str(TOP - n) if pages else "0")
        return json.dumps({"hasMore": n < last, "hasMorePrevious": n < last, "cursor": given[name][-1],
                           **({"itemList": [post(n, "list") for n in posts]} if posts else {})})

    def a_page(url, who):
        if "/video/" in url:
            n = url.rpartition("/")[2]
            return {"webapp.video-detail": {"statusCode": 10204, "statusMsg": "item doesn't exist"} if n in gone else
                    {"itemInfo": {"itemStruct": post(n, "page")}}}
        given.clear()
        return {"webapp.app-context": {"user": {"uid": who, "uniqueId": {"1": "me", "2": "other"}[who]}}
                if who else {"csrf": "x"},
                "webapp.user-detail": {"statusCode": 10222 if closed else 0, "userInfo": {
                    "user": {"id": "1", "secUid": "MS4wLjABAAAA" + "x" * 40, "openFavorite": shown == "all"},
                    "stats": {"videoCount": 0, "diggCount": likes if who == "1" or shown else 0}}}}

    def request(extr, url, **_):
        asked.append(url)
        has = {c.name: c.value for c in extr.cookies}
        who = {"mine": "1", "another": "2"}.get(has.get("sessionid")) if "tt-target-idc" in has else None
        text = a_list(url, who == "1") if "/api/" in url else (
            '<script id="__UNIVERSAL_DATA_FOR_REHYDRATION__" type="application/json">'
            + json.dumps({"__DEFAULT_SCOPE__": a_page(url, who)}) + "</script>")
        return NS(text=text, history=(), url=url)

    with patch.multiple(tiktok.TiktokExtractor, request=request, sleep=lambda *a, **k: None):
        yield asked


def walk(fields, source="liked", never=None):
    """One source of @me's -> (its posts, the exit status, the login turned
    down, the warnings and errors). never: what isn't to be said at all"""
    site, got, said = SITES["tiktok"], [], []
    acc = {"id": "a", "site": "tiktok", "fields": fields} if fields else None
    site.configure(acc)
    site.prepare(source)
    log, ear = logging.getLogger("tiktok"), logging.Handler()

    def heard(record):
        text = record.getMessage()
        assert not never or never not in text, text
        if record.levelno >= logging.WARNING:
            said.append(text)
    ear.emit = heard
    log.addHandler(ear)
    log.propagate = False
    log.setLevel(logging.INFO)
    try:
        job = fetch.Collector(site.url(acc or {"fields": {"username": "me"}}, source),
                              lambda url, kw, extr: got.append(kw["id"]))
        status = job.run()
    finally:
        log.removeHandler(ear)
        log.propagate = True
        log.setLevel(logging.NOTSET)
        site.configure(None)
    return got, status, job.login_refused, "\n".join(said)


@test
def tiktok_shows_the_owner_what_strangers_dont_see():
    """2026-12-29: only sessionid was kept of the login; by it alone TikTok
    knows nobody, and the owner's likes were a hundred empty pages and then
    «здесь пусто»."""
    with a_tiktok(["1", "2"], [], ["3"], likes=3) as asked:
        got, status, refused, said = walk(login())
        assert got == ["1", "2", "3"] and not status and not refused and not said, (got, status, said)
        # the profile, and the list page by page; not one post by its own page
        assert ["/api/" in url for url in asked] == [False, True, True, True], asked
    # closed, and nothing of its own posted: still its owner's
    with a_tiktok(["1"], closed=True, likes=1):
        got, status, _, said = walk(login())
        assert got == ["1"] and not status, said
    # «Избранное» is a list like that one
    with a_tiktok(["7"]) as asked:
        assert walk(login(), "saved")[0] == ["7"] and "user/collect/item_list" in asked[1]


@test
def a_login_tiktok_doesnt_know_is_said_to_be_one():
    half = login(**{"tt-target-idc": ""})
    with a_tiktok(["1"], likes=1) as asked:
        got, status, refused, said = walk(half)
        assert not got and status and refused and "не узнал вход" in said, (status, refused, said)
        assert len(asked) == 4, asked  # the profile and three pages: that is enough of them
    # what is shown to all is taken, but it may be not all there is
    with a_tiktok(["1"], ["2"], shown="all", likes=2):
        got, status, refused, _ = walk(half)
        assert got == ["1", "2"] and refused, (got, refused)
    # a list open to all is walked to its end, whether the profile says it is
    # open or only its posts do
    with a_tiktok([], [], [], [], ["5"], shown="all", likes=1):
        assert walk(None)[0] == ["5"]
    with a_tiktok(["1"], [], [], [], ["5"], shown="unsaid"):
        assert walk(None)[0] == ["1", "5"]
    # nobody logged in at all: there is no login to turn down
    with a_tiktok(["1"], likes=1):
        got, status, refused, said = walk(None)
        assert not got and status and not refused and "только его владельцу" in said, said
    # through the program: the account is marked, its list is not called read
    app = new_app("tiktoklogin")
    read = lambda acc: [app.vault.is_synced(f"tiktok:{acc}:liked:{kind}") for kind in SITES["tiktok"].kinds]

    def marked(fields):
        """-> (the account's mark, is its list taken for read, the log)"""
        acc = app.api_accounts({"action": "add", "site": "tiktok", "fields": fields})["settings"]["accounts"][-1]["id"]
        app.api_login_check({"id": acc})
        said = [line["text"] for line in wait_for(app.syncer).log]
        mark = app.public_settings()["accounts"][-1]["login"]["ok"]
        app.api_sync({"sites": ["tiktok"], "full": True})
        said += [line["text"] for line in wait_for(app.syncer).log]
        app.api_accounts({"action": "remove", "id": acc})
        return mark, all(read(acc)), said

    try:
        with a_tiktok(["1"], likes=1), patch.object(app.syncer, "_file", lambda *a: None):
            mark, taken, said = marked(half)
            assert mark is False and not taken, said
            assert any("вход не принят" in line for line in said), said
            assert not any("здесь пусто" in line for line in said), said
            mark, taken, said = marked(login())
            assert mark is True and taken and not any("не принят" in line for line in said), said
            # a whole profile by a link: its parts are who hears of the login
            app.vault.update_settings({"accounts": [{"id": "c", "site": "tiktok", "on": True, "fields": half}]})
            app.vault.set_login("c", True)
            app.syncer.start([], job={"links": ["https://www.tiktok.com/@me"]})
            said = [line["text"] for line in wait_for(app.syncer).log]
            assert not app.vault.login_state("c")["ok"], said
        # shown to all, and a quick run ends early at what is there already:
        # the source still isn't read, the rest may be for the owner's eyes
        app.vault.update_settings({"accounts": [{"id": "b", "site": "tiktok", "on": True, "fields": half}]})
        app.vault.mark_synced([f"tiktok:b:liked:{kind}" for kind in SITES["tiktok"].kinds])
        assert all(read("b"))

        def known(ctx, *_):
            ctx["stopped_early"] = True
            raise fetch.exception.StopExtraction()
        with a_tiktok(["1"], shown="all", likes=1), patch.object(app.syncer, "_file", known):
            app.api_sync({"sites": ["tiktok"]})
            said = [line["text"] for line in wait_for(app.syncer).log]
            assert any("новое" in line for line in said) and not any(read("b")), said
    finally:
        app.shutdown()


@test
def an_empty_list_on_tiktok_says_why():
    # there is nothing in it: gallery-dl's own business, «здесь пусто»
    with a_tiktok() as asked:
        got, status, refused, said = walk(login())
        assert (got, status, refused, said) == ([], 0, None, "") and len(asked) == 2, (status, said, asked)
    # somebody else's login
    with a_tiktok(["1"], likes=1):
        got, status, refused, said = walk(login("another"))
        assert status and not refused and said == \
            "Этот список TikTok показывает только его владельцу, а вход — @other", said
    # the owner's, and TikTok keeps it to itself all the same
    with a_tiktok([], [], [], [], [], likes=345) as asked:
        _, status, refused, said = walk(login())
        assert status and not refused and "лайков в нём: 345" in said and len(asked) == 6, (said, asked)
    with a_tiktok(["1"], likes=1, mute=True) as asked:
        _, status, _, said = walk(login())
        assert status and "не ответил на запрос" in said and len(asked) == 5, (said, asked)
    # no such user any more
    with patch.object(tiktok.TiktokExtractor, "_extract_rehydration_data", lambda *a, **k: {
            "webapp.app-context": {}, "webapp.user-detail": {"statusCode": 10221}}):
        got, status, _, said = walk(login())
        assert status and "@me" in said and "10221" in said, said


@test
def a_tiktok_list_that_breaks_off_is_not_the_whole():
    """gallery-dl goes on with what has come, as if that were all: nobody
    would ask for the rest again."""
    for source, twice in (("liked", 1), ("own", 2)):  # (posts and reposts)
        with a_tiktok(["1", "2"], None, ["3"], likes=3):
            got, status, _, said = walk(login(), source)
            assert got == ["1", "2"] * twice and status and "не отдал список до конца" in said, (source, got, said)
    with a_tiktok(None):  # not a page of it: that is not «здесь пусто»
        got, status, _, said = walk(login(), "own", "No results")
        assert not got and status and said.count("не ответил на запрос") == 2, said
    # …and one that comes after a while is no reason to break off
    with a_tiktok(["1"], ["2"], likes=2, slips=5):
        got, status, _, said = walk(login())
        assert got == ["1", "2"] and not status and "до конца" not in said, (got, said)
    # TikTok saying "go on from there" of the same place again and again
    with patch.object(tiktok.TiktokFavoriteItemListRequest, "_request_data", lambda *a: (
            {"itemList": [{"id": "1", "author": {"uniqueId": "a"}}], "hasMore": True, "cursor": "5"}, {})), a_tiktok():
        got, status, _, said = walk(login())
        assert got == ["1"] and status and "до конца" in said, (got, said)


@test
def a_tiktok_post_is_known_from_its_list():
    """2026-12-29, «довольно долго идет подсчет в тт»: the page of every post
    was opened, 0.4 MB and half a second each, to count it and to see that it
    is in the vault already. A video needs its page to be fetched, only then."""
    app, got = new_app("tiktoklist"), []

    def plain(meta, url, kw, extr):
        got.append((meta["key"], url, *kw.get("_fallback", ())))
        meta.update(blob=app.vault.put_bytes(url.encode()), ext=kw["extension"], size=1, mime="x/y", thumb=None)

    def run(**how):
        """-> (what the run came to, the posts whose pages it opened)"""
        asked.clear(), got.clear()
        app.api_sync({"sites": ["tiktok"], **how})
        st = wait_for(app.syncer)
        return st, [url.rpartition("/")[2] for url in asked if "/video/" in url]

    page = lambda n: (f"tt:{n}:0", *(f"https://v.tiktok.com/page/{n}/{q}" for q in ("1080", "576", "any")))
    app.vault.update_settings({"accounts": [{"id": "a", "site": "tiktok", "on": True, "fields": login()}]})
    try:
        with a_tiktok(["1", "2", PHOTOS], ["3"], likes=4) as asked, patch.object(app.syncer, "_plain", plain):
            st, opened = run(dry=True)
            assert not opened and len(asked) == 3, asked
            assert st.est["video"] == {"n": 3, "bytes": 3 * 1_080_000} and st.est["image"]["n"] == 3, st.est
            # «Скачать посчитанное» takes them without the list
            assert app.api_state(None)["sync"]["counted"]["walk"] == []
            st, opened = run(counted=True)
            assert opened == ["1", "2", "3"] and len(asked) == 3 and st.new == 6 and not st.failed, (asked, list(st.log))
            # a video by the addresses of its page, the best first; pictures by the list's
            assert got == [page("1"), page("2"), *((f"tt:{PHOTOS}:{i}", f"https://p.tiktok.com/{PHOTOS}-{i}.jpeg")
                                                   for i in (1, 2, 3)), page("3")], got
            # the viewer's «2 из 3», and «Большие посты» goes by it
            assert {i["key"]: i["count"] for i in app.vault.items() if i["kind"] == "image"} == \
                {f"tt:{PHOTOS}:{i}": 3 for i in (1, 2, 3)}
            one, = (i for i in app.vault.items() if i["key"] == "tt:1:0")
            assert (one["text"], one["author"], one["author_name"], one["date"], one["ext"], one["url"]) == (
                "post 1", "a", "A", "2023-11-14T22:13:20", "mp4", "https://www.tiktok.com/@a/video/1"), one
            # and once more, they are all there: the list says so
            st, opened = run(full=True)
            assert not opened and not got and st.skipped == 6, (asked, st.skipped)
        # without counting first; a post that is listed and gone; one the list
        # says nothing of
        with a_tiktok(["4", "5", "6"], likes=3, gone=("4",), stub=("5",)) as asked, \
                patch.object(app.syncer, "_plain", plain):
            st, opened = run()
            assert opened == ["4", "5", "6"] and got == [page("5"), page("6")], (opened, got)
            assert st.new == 2 and st.failed == 1, list(st.log)
            assert any("/video/4: TikTok не показывает этот пост (код 10204)" in line["text"] for line in st.log), list(st.log)
    finally:
        app.shutdown()
    # a link to one post is its page
    with a_tiktok() as asked:
        SITES["tiktok"].configure(None)
        found = []
        fetch.Collector("https://www.tiktok.com/@a/video/1", lambda url, kw, extr: found.append(url)).run()
        assert found == ["https://v.tiktok.com/page/1/1080"] and len(asked) == 1, (found, asked)


@test
def own_tiktok_lists_come_page_by_page():
    """Own videos, reposts, whole authors: gallery-dl asked for every page of
    such a list before its first post, on every run (1600 reposts: 110 pages,
    47 s), and then for the page of each post."""
    asks = lambda asked: [urlparse(url).path.split("/")[2 if "/api/" in url else 1] for url in asked]
    with a_tiktok(["1", PHOTOS], ["3"]) as asked:
        got, status, *_ = walk(login(), "own")
        assert got == ["1", *[PHOTOS] * 3, "3"] * 2 and not status, (got, status)
        assert asks(asked) == ["@me", "creator", "creator", "repost", "repost"], asks(asked)
    # a post pinned to the top is there once more in its own place, maybe
    # with nothing else on that page
    with a_tiktok(["3", "1"], ["2", "3"], ["3"]):
        got, status, _, said = walk(login(), "own")
        assert got == ["3", "1", "2"] * 2 and not status, (got, said)
    # some of the device ids gallery-dl makes up get the last page over and over
    real, stuck = tiktok.TiktokRepostItemListRequest._request_data, []

    def again(self, extr, cursor, query):
        if cursor.current_page() and len(stuck) < 2:
            stuck.append(self.device_id)
            return {"itemList": [{"id": n, "author": {"uniqueId": "a"}} for n in ("1", "2")], "hasMore": True}, {}
        return real(self, extr, cursor, query)
    with a_tiktok(["1", "2"], ["3"]), patch.object(tiktok.TiktokRepostItemListRequest, "_request_data", again):
        got, status, _, said = walk(login(), "own")
        assert got == ["1", "2", "3"] * 2 and not status and len({*stuck}) == 2, (got, said, stuck)
    # a run that needs no more of a list asks for no more of it
    app = new_app("tiktokown")
    app.vault.update_settings({"accounts": [{"id": "a", "site": "tiktok", "on": True, "fields": login(),
                                             "sources": {"liked": False, "own": True}}]})
    many = [[str(n) for n in range(page * 15 + 10, page * 15 + 25)] for page in range(8)]
    fake_items(app.vault, [(f"tt:{n}:0", "tiktok", "a", "a", "own", None) for page in many for n in page])
    app.vault.mark_synced([f"tiktok:a:own:{kind}" for kind in SITES["tiktok"].kinds])
    try:
        with a_tiktok(*many) as asked:
            app.api_sync({"sites": ["tiktok"]})
            st = wait_for(app.syncer)
            assert st.skipped == 2 * STREAK and not st.failed, (st.skipped, list(st.log))
            assert asks(asked) == ["@me", *["creator"] * 3, *["repost"] * 3], asks(asked)
    finally:
        app.shutdown()


@test
def a_long_tiktok_list_is_not_asked_for_in_one_breath():
    """2026-12-29: 220 pages in a minute, and then TikTok gave nobody at this
    address another one. A slower pace after so many, on all lists together."""
    slept, many = [], [[str(n)] for n in range(1000, 1000 + lists.AT_ONCE + 4)]
    with a_tiktok(*many) as asked, \
            patch.object(tiktok.TiktokExtractor, "sleep", lambda self, seconds, why: slept.append(seconds)):
        lists._lately.clear()
        assert len(walk(login())[0]) == len(many) == len(asked) - 1
        assert slept == [lists.PAUSE] * 4, slept
        walk(login(), "saved")
        assert len(slept) == 4 + len(many), len(slept)
        # what was asked for long ago doesn't count
        slept.clear(), lists._lately.extend([time.time() - lists.WITHIN - 1] * lists.AT_ONCE)
        walk(login())
        assert slept == [lists.PAUSE] * 4, slept
    lists._lately.clear()


@test
def a_new_login_sees_tiktok_with_its_own_eyes():
    """gallery-dl keeps the profiles it has seen until the program ends."""
    with a_tiktok(["1"], closed=True) as asked:
        assert walk(login(**{"tt-target-idc": ""}), "own")[2]
        first = len(asked)
        walk(login(), "own")
        assert asked[first].endswith("/@me"), asked[first:]
    # the whole of TikTok's cookies and nobody else's, and only living ones
    fields = login(msToken="t")
    fields["cookies"] += "\n".join("\t".join(line) for line in (
        (".tiktok.com", "TRUE", "/", "TRUE", "1000000000", "dead", "x"),
        (".nottiktok.com", "TRUE", "/", "TRUE", "4000000000", "alien", "x"),
        ("www.tiktok.com", "FALSE", "/", "TRUE", "0", "session", "x")))
    site = SITES["tiktok"]
    assert set(site._cookies({"fields": fields})) == {"sessionid", "tt-target-idc", "store-idc", "msToken", "session"}
    # a file with no login in it, or one that is over
    assert site.problem({"fields": fields}) is None
    for text in ("x", fields["cookies"].replace("4000000000\tsessionid", "1000000000\tsessionid")):
        assert "нет действующего входа" in site.problem({"fields": dict(fields, cookies=text)})
    # an account of before 2026-12-29 is asked to log in again, and nothing of
    # its old login stays behind
    app = new_app("tiktokold")
    app.vault.update_settings({"accounts": [{"id": "old", "site": "tiktok", "on": True, "user": {"id": "1"},
                                             "fields": {"username": "me", "sessionid": "s"}}]})
    assert "куки tiktok.com" in app.public_settings()["accounts"][0]["problem"]
    app.login_finish("tiktok", {"fields": login(), "sure": True, "user": {"id": "1", "account": "me", "name": ""}})
    acc, = app.vault.settings["accounts"]
    assert acc["id"] == "old" and set(acc["fields"]) == {"username", "cookies"}, acc["fields"].keys()
    shown, = app.public_settings()["accounts"]
    assert not shown["problem"] and shown["has"] == {"cookies": True, "cookies_count": 3}, shown
