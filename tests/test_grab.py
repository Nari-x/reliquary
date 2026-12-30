"""Downloading, how one file comes: whole or not at all, within the limits,
and what the log says on the way."""
import io
import logging
import subprocess
import sys
import threading
import time
import zipfile
from http.client import HTTPConnection
from types import SimpleNamespace as NS
from unittest.mock import patch

from gallery_dl import exception, extractor
from gallery_dl.extractor.common import Extractor

from common import (ROOT, a_server, a_site, a_wire, blob_files, log_in, new_app, picture, raises, run, test,
                    tmp, until, wait_for)
from reliquary import media, ytdl
from reliquary.sync import grab, runlog
from reliquary.sync.runlog import LogTap, SyncState, YtLog, seconds_until


@test
def a_file_without_a_size_stops_at_the_limits():
    """A site may not say how big a file is, or say too little."""
    app = new_app("nosize")
    sync = app.syncer
    closed = []

    def answer(total, said=None):
        def body(n):
            for _ in range(total):
                yield b"x" * MB
        return NS(headers={"Content-Length": said} if said else {},
                  iter_content=body, close=lambda: closed.append(1))
    MB = grab.MB
    meta = {"key": "ot:x-1:1", "site": "other", "url": "https://x.example/1"}
    room = []
    real = grab.MAX_PICTURE
    try:
        grab.MAX_PICTURE = 3 * MB
        sync.limits = {"video": 2 * MB, "free": 0, "post": {}}
        for kind, said in (("video", None), ("video", "10"), ("image", None)):
            sync._get = lambda *a, said=said: answer(20, said)
            raises(grab.TooBig, sync._plain, dict(meta, kind=kind), meta["url"],
                   {"extension": "mp4" if kind == "video" else "png"}, None)
        assert len(closed) == 3 and not blob_files(app.vault.root), blob_files(app.vault.root)
        # no limit on videos: the free space is still looked at on the way
        sync.limits["video"] = 0
        sync._thumb = lambda *a: None
        sync._check_room = lambda size: room.append(size)
        sync._get = lambda *a: answer(130)
        sync._plain(dict(meta, kind="video"), meta["url"], {"extension": "mp4"}, None)
        assert room == [0, 0], room  # at 64 and 128 MB
    finally:
        grab.MAX_PICTURE = real
        app.shutdown()


@test
def a_picture_is_called_what_it_is():
    """Whatever name the site has for it: outside the vault other programs
    go by the name, and a webp called .gif opens in few of them."""
    app, sent = new_app("names"), {
        "/a.gif": picture("WEBP"), "/b.jpg": picture("PNG"), "/c.png": picture("JPEG"),
        "/d.jpeg": picture("JPEG"), "/e.gif": picture("GIF"), "/f.png": b"no picture at all"}
    with a_server(lambda path, headers: (200, {"Content-Type": "image/x"}, sent[path])) as port:
        extr = extractor.find(f"http://site.x.com:{port}/a.gif")
        extr.initialize()
        got = {}
        for path in sent:
            meta = {"kind": "image", "url": path}
            app.syncer._plain(meta, f"http://site.x.com:{port}{path}", {"extension": path[3:]}, extr)
            got[path[1:]] = meta["ext"], meta["mime"]
    assert got == {"a.gif": ("webp", "image/webp"), "b.jpg": ("png", "image/png"),
                   "c.png": ("jpg", "image/jpeg"), "d.jpeg": ("jpeg", "image/jpeg"),
                   "e.gif": ("gif", "image/gif"), "f.png": ("png", "image/png")}, got
    app.shutdown()


@test
def refused_post_does_not_spoil_the_connection():
    """A POST turned away (unknown path, no token) still reads its body:
    it used to be read as the next request on the same connection
    («Unsupported method ('{"action":"update"}GET')»)."""
    app = new_app("keepalive")
    app.start()
    conn = HTTPConnection("127.0.0.1", app.port, timeout=10)
    key = {"Cookie": f"lv={app.token}"}
    for path, headers in (("/api/nope", key), ("/api/settings", {})):
        conn.request("POST", path, body=b'{"action": "update"}',
                     headers=dict(headers, **{"Content-Type": "application/json"}))
        resp = conn.getresponse()
        assert resp.status in (403, 404), resp.status
        resp.read()
        # the same connection goes on with the next request as it is
        conn.request("GET", "/api/state", headers=key)
        resp = conn.getresponse()
        assert resp.status == 200, resp.status
        resp.read()
    conn.close()
    app.shutdown()


def a_tap():
    """-> what the run's log is given, and log(): gallery-dl says something."""
    said, state = [], SyncState()
    state.say = lambda text, level: said.append((text, level))
    tap = LogTap(state)

    def log(name, level, msg, *args):
        tap.emit(logging.LogRecord(name, level, __file__, 1, msg, args, None))
    return said, log


@test
def gallery_dl_chatter_reads_plainly():
    """gallery-dl's own notes in the sync log: cookie advice for its
    command-line users is dropped, an empty source said in words."""
    said, log = a_tap()
    log("pixiv", logging.WARNING, "No 'PHPSESSID' cookie set. Can detect only "
        "non R-18 'limit_sanity_level' works.")
    log("fantia", logging.WARNING, "no '_session_id' cookie set")
    log("fansly", logging.WARNING, "No 'token' provided")
    # TikTok's lists, page by page; what they came to is said by gdl/tiktok.py
    me = "https://www.tiktok.com/@me"
    log("tiktok", logging.INFO, "%s: retrieving %s page %d (%d item%s)", me, "favorite/item_list", 97, 0, "s")
    log("tiktok", logging.WARNING, "%s: failed to retrieve %s page %d", me, "creator/item_list", 3)
    log("tiktok", logging.WARNING, "%s: could not extract any %s for this user", me, "liked posts")
    log("tiktok", logging.WARNING, "Could not decode response for this page, trying again")
    log("tiktok", logging.INFO, "Solving JavaScript challenge")
    assert said == [], said
    log("pixiv", logging.INFO, "No results for %s", "https://www.pixiv.net/users/1/artworks")
    assert said == [("Pixiv: здесь пусто — https://www.pixiv.net/users/1/artworks", "info")], said
    # a work that is gone, in one line with its address; a hidden one takes
    # gallery-dl two, and the second doesn't say which work it is about
    del said[:]
    log("pixiv", logging.WARNING, "%s: Deleted", 11)
    log("pixiv", logging.WARNING, "%s: 'My pixiv' locked", 12)
    log("pixiv", logging.WARNING, "%s: 'limit_sanity_level' warning", 13)
    log("pixiv", logging.ERROR, "%s", "'General Error'")
    log("pixiv", logging.ERROR, "%s", "'General Error'")  # of something else
    assert [text.rsplit("/", 1)[-1] for text, _ in said] == ["11", "12", "13", "'General Error'"], said
    assert "Не найдена" in said[2][0]
    # a hidden animation: five of gallery-dl's lines for one work
    del said[:]
    for level, msg, *args in ((logging.WARNING, "%s: 'limit_sanity_level' warning", 14),
                              (logging.ERROR, "%s", "'General Error'"),
                              (logging.INFO, "%s: Retrieving Ugoira AJAX metadata", 14),
                              (logging.ERROR, "%s", "'General Error'"),
                              (logging.WARNING, "%s: Unable to extract Ugoira URL. Provide logged-in cookies to "
                                                "access it", 14)):
        log("pixiv", level, msg, *args)
    assert len(said) == 1 and said[0][0].endswith("/artworks/14"), said


@test
def a_sites_refusal_is_told_in_words():
    said, log = a_tap()
    for site, msg, words in (
            ("twitter", "NotFoundError: Requested user could not be found",
             "X: такой страницы на сайте нет — проверь ник или ссылку"),
            ("artstation", "HttpError: '404 Not Found' for 'https://www.artstation.com/users/x/quick.json'",
             "ArtStation: такой страницы на сайте нет — проверь ник или ссылку"),
            ("danbooru", "HttpError: '403 Forbidden' for 'https://danbooru.donmai.us/posts.json?api_key=SECRET'",
             "Danbooru: сайт отказал (ответ 403) — https://danbooru.donmai.us/posts.json"),
            ("deviantart", "HttpError: '429 Too Many Requests' for 'https://www.deviantart.com/api/v1/oauth2/x'",
             "DeviantArt: сайт просит сделать перерыв (ответ 429) — попробуй позже"),
            ("fansly", "HttpError: '502 Bad Gateway' for 'https://apiv3.fansly.com/'",
             "Fansly: у сайта неполадки (ошибка 502) — попробуй позже"),
            ("tumblr", "HttpError:  NameResolutionError: Failed to resolve 'api.tumblr.com' ([Errno 11001] …)",
             "Tumblr: сайт не ответил — проверь интернет или попробуй позже"),
            ("kemono", "HttpError: LocalAddress: ведёт на локальный адрес: nas.example",
             "kemono: ведёт на локальный адрес: nas.example"),
            ("fantia", "ChallengeError: Cloudflare challenge (403 Forbidden) for 'https://fantia.jp/'",
             "Fantia: сайт прислал проверку «я не робот», программа её пройти не может — попробуй позже"),
            ("pinterest", "An unexpected error occurred: KeyError - 'resource'. Please run gallery-dl again with the "
                          "--verbose flag, copy its output and report this issue on https://example.org .",
             "Pinterest: ответ сайта не разобрать, похоже, он изменился — нажми «Обновить загрузчики» в «Настройках» "
             "(KeyError - 'resource')"),
            ("pixiv", "Failed to parse JSON data:  JSONDecodeError: Expecting value: line 1 column 1 (char 0)",
             "Pixiv: ответ сайта не разобрать, похоже, он изменился — нажми «Обновить загрузчики» в «Настройках» "
             "(JSONDecodeError: Expecting value: line 1 column 1 (char 0))"),
            ("tumblr", "Aborting - Rate limit will reset at 21:54:09",
             "Tumblr: дневной лимит запросов кончился, он один на всех, кто качает через gallery-dl — обновится в 21:54"),
            ("patreon", "Not allowed to view post 1", "Patreon: часть постов закрыта подпиской — они пропускаются"),
            ("patreon", "Not allowed to view post 2", None)):  # (once a run)
        del said[:]
        log(site, logging.ERROR, msg)
        assert [text for text, _ in said] == ([words] if words else []), (msg, said)


@test
def stop_ends_a_pause_at_once():
    """gallery-dl sleeps for as long as a site asks it to, up to a quarter of
    an hour on X, and «Остановить» and the lock were waiting for it."""
    app, asleep, at = new_app("stopapause"), threading.Event(), []
    app.vault.update_settings({"accounts": [{"id": "a", "site": "twitter", "on": True, "sources": {"likes": True},
                                             "fields": {"username": "al", "auth_token": "x"}}]})
    x = NS(log=logging.getLogger("twitter"))

    def pause(where, how):
        if at[-1] != where:
            return
        asleep.set()
        try:
            how(x, 30, reason="429")
        except exception.StopExtraction:  # some extractors take it for a post's error
            x.log.error("Failed to extract post (StopExtraction)")
            raise

    def found(url):
        pause("the list", Extractor.sleep)
        return [("https://pbs.twimg.com/1.jpg", {"tweet_id": 1, "type": "photo", "extension": "jpg",
                                                 "author": {"name": "al"}})]
    with a_site(app, found), patch.object(app.syncer, "_plain", lambda *a: pause("a file", Extractor.wait)):
        for where in ("the list", "a file"):
            at.append(where), asleep.clear()
            app.api_sync({"sites": ["twitter"]})
            assert asleep.wait(10), where
            began = time.time()
            app.syncer.stop()
            st = wait_for(app.syncer)
            assert time.time() - began < 5 and not st.failed, (where, time.time() - began, list(st.log))
            assert st.log[-1]["text"] == "Остановлено", list(st.log)
            assert not [line for line in st.log if line["level"] == "error"], list(st.log)
        # who doesn't stop waits for as long as it takes
        at.append("the list"), asleep.clear()
        app.api_sync({"sites": ["twitter"]})
        assert asleep.wait(10)
        raises(AssertionError, until, lambda: not app.syncer.state.running, .5)
        app.syncer.stop()
        wait_for(app.syncer)


@test
def a_pause_is_told_once_and_counted_down():
    """A site that wants to be asked slower: the page counts the pause down,
    and the log says so when it begins and then once a minute at most."""
    state = SyncState()
    tap = LogTap(state)

    def log(name, level, msg, *args):
        tap.emit(logging.LogRecord(name, level, __file__, 1, msg, args, None))
        return [line["text"] for line in state.log]

    def left():
        return state.wait["until"] - time.time()

    # gallery-dl's own note of it, among a hundred others at that level
    log("twitter", logging.DEBUG, "Sleeping %.2f seconds (%s)", 1.5, "request")
    assert state.wait is None  # it would only flicker
    assert not log("twitter", logging.DEBUG, "Sleeping %.2f seconds (%s)", 60.0, "429")
    assert state.wait["site"] == "X" and 58 < left() <= 60
    # until a time of the day, which may be tomorrow's
    at = time.strftime("%H:%M:%S", time.localtime(time.time() + 90))
    lines = log("twitter", logging.INFO, "Waiting for %s until %s (%s)", "90s", at, "rate limit")
    assert lines == [f"X: сайт просит подождать — продолжу в {at}, это не зависание"] and 85 < left() <= 91
    night = time.struct_time((2026, 1, 1, 23, 59, 50, 3, 1, 0))
    with patch.object(runlog.time, "localtime", return_value=night):
        assert [seconds_until(t) for t in ("00:00:20", "23:59:55", "23:59:40", "soon")] == [30, 5, 0, 0]
    # a 429 with every request: DeviantArt's growing delay, any other site's
    slow = "%s. Using %ds delay."
    assert "просит не спешить (429)" in log("deviantart", logging.WARNING, slow, "API responded with 429", 2)[-1]
    assert len(log("deviantart", logging.WARNING, slow, "API responded with 429", 4)) == 2
    tap.slow_said["DeviantArt"] -= 61
    assert log("deviantart", logging.WARNING, slow, "API responded with 429", 8)[2:] == [
        "DeviantArt: всё ещё просит не спешить, пауза 8 с"]
    assert "X: сайт просит не спешить" in log(
        "twitter", logging.WARNING, "'%s' for '%s'", "429 Too Many Requests", "https://x.com/i/api")[-1]
    # Tumblr's day is over: said once, when it is worth trying again
    before = len(state.log)
    log("tumblr", logging.INFO, "Daily API rate limit exceeded")
    said = log("tumblr", logging.ERROR, "Aborting - Rate limit will reset at 21:54:39")[before:]
    assert len(said) == 1 and said[0].startswith("Tumblr: дневной лимит") and said[0].endswith("обновится в 21:54"), said
    # yt-dlp: a failed video is told of once, by who asked for it
    yt = YtLog(state)
    yt.error("Private video")
    yt.warning("[youtube] Retrying (1/3)...")
    yt.warning("No supported JavaScript runtime could be found")  # it wasn't to look for one
    yt.warning("Something new")
    assert [line["text"] for line in state.log][5:] == ["YouTube: Something new"]


@test
def yt_dlp_waits_for_the_first_video():
    """yt-dlp is slow to load: starting the app doesn't load it, the first
    video does, and from then on the privacy log watches its proxy socket."""
    code = (
        "import os, sys\n"
        "from reliquary.server import App\n"
        "app = App(os.path.join(sys.argv[1], 'lazy', 'vault'))\n"
        "assert 'yt_dlp' not in sys.modules, 'loaded at the start'\n"
        "from reliquary import ytdl\n"
        "ytdl.Client()\n"
        "from yt_dlp import socks\n"
        "assert socks.sockssocket.connect._netlog, 'not watched'\n")
    res = subprocess.run(
        [sys.executable, "-c", code, tmp], capture_output=True, text=True,
        cwd=ROOT)
    assert res.returncode == 0, res.stderr[-400:]


@test
def an_animation_comes_whole_or_not_at_all():
    """Pixiv's: a zip of frames that becomes a video."""
    app, closed, made = new_app("frames"), [], []
    sync = app.syncer

    def frames(**files):
        buf = io.BytesIO()
        with zipfile.ZipFile(buf, "w") as zf:
            for name, data in files.items():
                zf.writestr(name + ".png", data)
        return buf.getvalue()

    def grabbed(data, stop=False, **limits):
        def pieces(size):
            for at in range(0, len(data), 100):
                yield data[at:at + 100]
                sync.state.stop = stop
        sync._get = lambda extr, url, kw: NS(iter_content=pieces, close=lambda: closed.append(1))
        meta = {"key": "px:1:0", "kind": "gif"}
        with patch.multiple(grab, **{"MB": grab.MB, **limits}), patch.object(
                media, "ugoira_to_mp4", lambda *a: made.append(a) or b"a video"):
            sync._ugoira(meta, "https://i.pximg.net/1.zip", {"frames": told}, None)
        return meta

    one, two = picture(size=(80, 60)), picture(size=(80, 60), color=(0, 0, 255))
    told = [{"file": "b.png", "delay": 40}, {"file": "a.png", "delay": 200}]  # in this order
    whole = frames(a=two, b=one)
    meta = grabbed(whole)
    assert made == [([one, two], [40, 200])] and (meta["w"], meta["h"], meta["ext"]) == (80, 60, "mp4")
    with app.vault.open_blob(meta["blob"]) as r:
        assert r.read_all() == b"a video" and meta["size"] == 7 and meta["phash"]
    before = blob_files(app.vault.root)
    raises(grab.Stop, grabbed, whole, stop=True)
    sync.state.stop = False
    raises(grab.TooBig, grabbed, whole, MAX_PICTURE=150)
    raises(ValueError, grabbed, whole, MAX_UGOIRA=150)  # small in the zip, and huge out of it
    raises(zipfile.BadZipFile, grabbed, whole[:-30])
    assert blob_files(app.vault.root) == before and len(made) == 1 and len(closed) == 5


@test
def a_pixiv_animation_is_asked_for_again():
    """Its list of frames didn't come: it was passed over, for good."""
    zipped, lists = io.BytesIO(), []
    with zipfile.ZipFile(zipped, "w") as zf:
        zf.writestr("000000.png", picture())

    def pixiv(url, query, request):
        if "/auth/token" in url:
            return 200, {"response": {"user": {"id": "1", "name": "me", "account": "me"}, "access_token": "t"}}
        if "/v1/ugoira/metadata" in url:
            lists.append(url)
            return (500, {"error": {"message": "Internal error"}}) if len(lists) < wait else (200, {"ugoira_metadata": {
                "zip_urls": {"medium": "https://i.pximg.net/img-zip-ugoira/img/2025/12/01/00/00/00/2_ugoira600x600.zip"},
                "frames": [{"file": "000000.png", "delay": 80}]}})
        if "/v1/user/bookmarks/illust" in url:
            return 200, {"next_url": None, "illusts": [{
                "id": 2, "title": "", "type": "ugoira", "image_urls": {}, "caption": "", "restrict": 0, "tags": [],
                "user": {"id": 5, "name": "A", "account": "a"}, "create_date": "2025-12-01T10:00:00+09:00", "page_count": 1,
                "width": 9, "height": 9, "sanity_level": 2, "x_restrict": 0, "meta_pages": [], "is_bookmarked": True,
                "meta_single_page": {"original_image_url":
                                     "https://i.pximg.net/img-original/img/2025/12/01/00/00/00/2_ugoira0.png"}}]}
        if url.endswith(".zip"):
            return 200, zipped.getvalue()
    app = new_app("framesagain")
    log_in(app, "pixiv")
    with a_wire(pixiv), patch.object(media, "ugoira_to_mp4", lambda frames, delays: b"%d %d" % (len(frames), *delays)):
        # it comes with the file (each question is asked five times); or in the next run
        for wait, new in ((99, 0), (6, 1)):
            del lists[:]
            st, log = run(app, "pixiv")
            assert st.new == new and app.vault.is_synced("pixiv:a1:public:gif") is bool(new), (wait, log)
    got, = app.vault.items()
    with app.vault.open_blob(got["blob"]) as r:
        assert r.read_all() == b"1 80" and (got["key"], got["kind"]) == ("px:2:0", "gif"), got
    app.shutdown()


@test
def an_address_that_gives_nothing_has_others():
    """The original isn't given to everybody: there is a smaller copy."""
    def tumblr(url, query, request):
        if "api.tumblr.com" in url:
            some = [] if "before" in query else [(n, f"https://64.media.tumblr.com/{n}/s2048x3072/x.png") for n in (1, 2)]
            return 200, {"meta": {"status": 200}, "response": {"liked_posts": [{
                "type": "photo", "id": n, "blog_name": "a", "blog": {"name": "a"}, "timestamp": 1700000000, "tags": [],
                "liked_timestamp": 1700000000, "summary": "", "post_url": f"https://a.tumblr.com/post/{n}",
                "photos": [{"original_size": {"url": src, "width": 2048, "height": 9}, "alt_sizes": []}]} for n, src in some]}}
        if "/s99999x99999/" in url and "/1/" in url:  # a web page with the address; of the second there is none
            return 200, '<img alt="" src="https://64.media.tumblr.com/1/original/x.png"/>'
        if "/s99999x99999/" in url:
            return 404, "<html>"

    def pinterest(url, query, request):
        if "UserPinsResource" in url:
            return 200, {"resource_response": {"data": [{
                "id": "1", "type": "pin", "title": "", "created_at": "Mon, 01 Dec 2025 10:00:00 +0000",
                "pinner": {"username": "a", "full_name": "A"}, "images": {"orig": {
                    "url": "https://i.pinimg.com/originals/aa/bb/x.png", "width": 9, "height": 9}}}]},
                "client_context": {"is_authenticated": True}, "resource": {"options": {"bookmarks": ["-end-"]}}}
        if "/originals/" in url or "/1200x/" in url:
            return 403, "<html>"
    for site, answer, asked_to_count, came_from in (
            ("tumblr", tumblr, [], ["1/s99999x99999/x.png", "1/original/x.png", "2/s99999x99999/x.png", "2/s2048x3072/x.png"]),
            ("pinterest", pinterest, [], ["originals/aa/bb/x.png", "1200x/aa/bb/x.jpg", "736x/aa/bb/x.jpg"])):
        app = new_app("others" + site)
        log_in(app, site)
        with a_wire(answer) as asked:
            def files():
                return [url.split("/", 3)[3] for url in asked if ".media.tumblr.com" in url or "i.pinimg.com" in url]
            st, log = run(app, site, dry=True)
            assert files() == asked_to_count and st.est["image"]["n"], (files(), log)
            st, log = run(app, site)
        assert files() == came_from and not st.failed and app.vault.items(), (files(), log)
        app.shutdown()


@test
def a_patreon_video_is_asked_for_with_the_login():
    """Its address is only good for who may see the post."""
    def patreon(url, query, request):
        if "/api/stream" in url:
            return 200, {"links": {}, "data": [{"id": "1", "type": "post", "attributes": {
                "title": "", "content": "", "current_user_can_view": True, "image": None,
                "published_at": "2025-12-01T10:00:00.000+00:00", "url": "https://www.patreon.com/posts/1",
                "post_file": {"name": "video", "url": "https://stream.mux.com/x.m3u8?token=1"}},
                "relationships": {"campaign": {"data": {"id": "5"}}, "user": {
                    "data": {"id": "6"}, "links": {"related": "https://www.patreon.com/api/user/6"}}}}],
                "included": [{"type": "campaign", "id": "5", "attributes": {}}, {"type": "user", "id": "6", "attributes": {}}]}
        if "www.patreon.com" in url:
            return 200, {"data": {"id": "6", "attributes": {"full_name": "A", "created": "2020-01-01T00:00:00.000+00:00"}}}
    app, clients = new_app("patreonvideo"), []
    log_in(app, "patreon")

    def resolve(client, url):
        clients.append((url, {c.name: (c.value, c.domain) for c in client.ydl.cookiejar}, client.ydl.params["http_headers"]))
        return {"title": "found"}

    def video(self, meta, client, info):
        assert info == {"title": "found"}
        meta.update(blob=self.vault.put_bytes(b"video"), size=5, ext="mp4", mime="video/mp4")
    with a_wire(patreon), patch.object(ytdl.Client, "resolve", resolve), \
            patch.object(type(app.syncer), "_ytdl_video", video):
        assert run(app, "patreon")[0].new == 1
    (url, cookies, headers), = clients
    assert url == "https://stream.mux.com/x.m3u8?token=1" and headers["referer"] == "https://www.patreon.com/", (url, headers)
    assert cookies["session_id"] == ("c", ".patreon.com"), cookies  # for Patreon only: whoever keeps the video isn't told
    app.shutdown()
