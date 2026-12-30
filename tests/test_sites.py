"""The sites: how their posts become files of the vault."""
import time
import warnings
import webbrowser
from datetime import datetime
from types import SimpleNamespace as NS

from gallery_dl import config, exception, extractor
from gallery_dl.extractor import deviantart, fanbox, fantia, pinterest

from common import PW, a_server, a_site, http, new_app, picture, raises, test, wait_for
from reliquary import fetch, netlog
from reliquary.gdl import TUMBLR_MY_LIKES
from reliquary.server import ApiError
from reliquary.sites import OTHER, SITES, parse_author
from reliquary.sync.files import ODD_FILES
from reliquary.sync.plan import link_site, plan, plan_links


def re_open_ok(app, link):
    """api_open's address check without opening a browser."""
    opened, real = [], webbrowser.open
    webbrowser.open = opened.append
    try:
        app.api_open({"url": link})
    except ApiError:
        return False
    finally:
        webbrowser.open = real
    return opened == [link]


@test
def every_site_reads_its_posts():
    get = lambda site, key: config.get(("extractor", site), key)
    when = datetime(2026, 1, 2, 3, 4, 5)
    # one file of each site as gallery-dl (yt-dlp for YouTube) hands it over
    # -> the vault's record
    cases = {
        "twitter": ({"tweet_id": 11, "num": 2, "count": 3, "author": {"name": "nick", "nick": "Nick N"},
                     "content": "hi", "hashtags": ["art"], "date": when, "type": "video"},
                    "tw:11:2", "nick", "video"),
        "pixiv": ({"id": 22, "num": 0, "count": 2, "user": {"account": "pen", "name": "Pen"},
                   "title": "T", "tags": ["t"], "date": when, "type": "ugoira"}, "px:22:0", "pen", "gif"),
        "bluesky": ({"post_id": "3k", "num": 1, "count": 1, "date": when, "extension": "jpg", "text": "t",
                     "author": {"handle": "me.bsky.social", "displayName": "Me"}},
                    "bs:3k:1", "me.bsky.social", "image"),
        "deviantart": ({"index": 44, "author": {"username": "Dev"}, "title": "D", "date": when,
                        "tags": [{"tag_name": "art"}], "extension": "png",
                        "url": "https://www.deviantart.com/dev/art/d-44"}, "da:44:1", "Dev", "image"),
        "tumblr": ({"id": 55, "num": 3, "count": 4, "blog_name": "blog", "summary": "S", "date": when,
                    "post_url": "https://blog.tumblr.com/post/55", "extension": "jpg"},
                   "tb:55:3", "blog", "image"),
        "instagram": ({"post_id": "66", "num": 2, "count": 2, "username": "insta", "fullname": "I",
                       "post_url": "https://www.instagram.com/p/AbC/", "date": when, "extension": "mp4"},
                      "ig:66:2", "insta", "video"),
        "tiktok": ({"id": "77", "num": 1, "count": 1, "author": {"uniqueId": "tok", "nickname": "Tok"},
                    "desc": "d", "date": when, "extension": "mp4"}, "tt:77:1", "tok", "video"),
        "youtube": ({"id": "abc", "channel": "Chan", "title": "V", "extension": "mp4"},
                    "yt:abc:1", "Chan", "video"),
        "artstation": ({"hash_id": "aBc12", "id": 7, "num": 2, "count": 3, "title": "Ship",
                        "user": {"username": "painter", "full_name": "A Painter"},
                        "userinfo": {"username": "me"}, "tags": ["scifi"], "date": when,
                        "permalink": "https://www.artstation.com/artwork/aBc12",
                        "extension": "jpg"},
                       "as:aBc12:2", "painter", "image"),
        "danbooru": ({"id": 4242, "tags_artist": ["some_artist"], "tags": ["1girl", "solo"],
                      "date": when, "extension": "webm"}, "db:4242:1", "some_artist", "video"),
        "pinterest": ({"id": "998877", "num": 1, "count": 1, "grid_title": "Cozy room",
                       "pinner": {"username": "saver"}, "created_at":
                       "Fri, 01 Mar 2024 12:00:00 +0000", "extension": "mp4"},
                      "pn:998877:1", "saver", "video"),
        "fanbox": ({"id": "555", "creatorId": "artist-x", "user": {"name": "Artist X"},
                    "title": "WIP", "num": 3, "date": when, "extension": "png"},
                   "fb:555:3", "artist-x", "image"),
        "fantia": ({"post_id": 321, "num": 1, "post_title": "Set", "fanclub_user_name": "fc",
                    "fanclub_name": "Fan Club", "post_url": "https://fantia.jp/posts/321",
                    "date": when, "extension": "jpg"}, "ft:321:1", "fc", "image"),
        "patreon": ({"id": 9001, "num": 2, "title": "Pack", "creator": {"vanity": "maker",
                     "full_name": "The Maker"}, "url": "https://www.patreon.com/posts/9001",
                     "date": when, "extension": "zip"}, "pt:9001:2", "maker", None),
        "fansly": ({"id": "77", "num": 1, "count": 2, "account": {"username": "model",
                    "displayName": "M"}, "content": "hi", "date": when, "extension": "mpd",
                    "file": {"type": "video"}}, "fs:77:1", "model", "video"),
    }
    assert set(cases) == set(SITES)
    app = new_app("sites")
    for sid, (kw, key, author, kind) in cases.items():
        site = SITES[sid]
        meta = app.syncer._meta({"site": site, "source": "x", "acc": "a"}, site.describe(kw))
        assert meta["key"] == key and meta["author"] == author, (sid, meta)
        assert meta["url"].startswith(f"https://") and site.domain in meta["url"], (sid, meta)
        assert meta["date"] or sid == "youtube", sid  # (that one's comes with the video)
        assert site.kind(kw) == kind and (kind is None or kind in site.kinds), sid
        # what an account of this site lacks is said, and nothing once it is there
        account = {"fields": {name: "x" for name, *_ in site.fields}, "user": {"id": "1"}}
        if sid == "tiktok":  # (looked into: is there a login in them)
            account["fields"]["cookies"] = "\t".join((".tiktok.com", "TRUE", "/", "TRUE", "0", "sessionid", "x"))
        assert site.problem({"fields": {}}) and site.author_label("nick").startswith(site.title), sid
        assert not [s for s in site.sources if site.problem(account, s)], sid
    x = {"fields": {"auth_token": "x"}}  # X: the bookmarks don't need the nick
    assert [bool(SITES["twitter"].problem(x, s)) for s in ("likes", "bookmarks", "own")] == [True, False, True]
    assert SITES["pinterest"].describe(cases["pinterest"][0])["date"] == "2024-03-01T12:00:00"
    # Patreon's pictures: www.patreon.com/media-u/v3/123, no extension
    for ftype, want in (("image", "image"), ("content", "image"), ("postfile", None),
                        ("attachment", None)):
        assert SITES["patreon"].kind({"extension": "", "type": ftype}) == want, ftype
    # every address the app asks for is one gallery-dl knows, on the right site
    acc = {"fields": {"username": "nick"}, "user": {"id": "1234"}}
    for sid in set(cases) - {"youtube"}:
        site = SITES[sid]
        urls = [site.author_url.format(id="1234" if sid in ("fantia", "pixiv") else "nick")] + \
            [site.url(acc, s) for s in site.sources]
        for url in urls:
            found = extractor.find(url)
            assert found is not None and found.category == sid, (sid, url)
    # profile links -> (site, author)
    for text, want in (("https://x.com/nick/status/1", ("twitter", "nick")), ("@nick", ("twitter", "nick")),
                       ("https://www.pixiv.net/en/users/123/artworks", ("pixiv", "123")),
                       ("bsky.app/profile/me.example.com", ("bluesky", "me.example.com")),
                       ("me.bsky.social", ("bluesky", "me.bsky.social")),
                       ("https://www.deviantart.com/dev/gallery", ("deviantart", "dev")),
                       ("https://dev.deviantart.com/gallery", ("deviantart", "dev")),
                       ("https://my-blog.tumblr.com/archive", ("tumblr", "my-blog")),
                       ("https://www.tumblr.com/my-blog", ("tumblr", "my-blog")),
                       ("tumblr.com/my-blog/123/a-post", ("tumblr", "my-blog")),
                       ("https://www.tumblr.com/blog/view/my-blog", ("tumblr", "my-blog")),
                       ("https://www.instagram.com/insta.gram/", ("instagram", "insta.gram")),
                       ("https://www.tiktok.com/@tok", ("tiktok", "tok")),
                       ("https://www.youtube.com/@chan/videos", ("youtube", "@chan")),
                       ("https://www.youtube.com/@%D0%9C%D0%B8%D1%80", ("youtube", "@Мир")),
                       ("https://painter.artstation.com/projects/1", ("artstation", "painter")),
                       ("https://ru.pinterest.com/nick/board/", ("pinterest", "nick")),
                       ("https://www.artstation.com/painter", ("artstation", "painter")),
                       ("https://danbooru.donmai.us/posts?tags=some_artist",
                        ("danbooru", "some_artist")),
                       ("https://www.pinterest.com/saver/", ("pinterest", "saver")),
                       ("https://artist-x.fanbox.cc/", ("fanbox", "artist-x")),
                       ("https://fantia.jp/fanclubs/1234", ("fantia", "1234")),
                       ("https://www.patreon.com/c/maker", ("patreon", "maker")),
                       ("https://fansly.com/model/posts", ("fansly", "model"))):
        assert parse_author(text) == want, (text, parse_author(text))
    for text in ("https://x.com/home", "https://x.com/notifications", "https://www.instagram.com/p/AbC/",
                 "https://www.instagram.com/accounts/login/", "https://www.tumblr.com/",
                 "https://www.tumblr.com/dashboard", "https://www.deviantart.com/tag/cats",
                 "https://hentaifox.com/artist/nick/",  # it only ends like x.com
                 "https://danbooru.donmai.us/posts?tags=ordfav%3Anick",
                 "https://danbooru.donmai.us/posts?tags=a+b",
                 "https://www.pinterest.com/pin/123/", "https://www.patreon.com/home",
                 "https://fansly.com/home/subscribed", "https://www.artstation.com/artwork/x"):
        assert parse_author(text) is None, text
    # Tumblr's own likes: page by page, each from where the last one ended;
    # two likes of one second may be on two of them
    likes, liked = extractor.find(TUMBLR_MY_LIKES), [(6, 30), (5, 20), (4, 20), (3, 20), (2, 10), (1, 9)]
    for size in (1, 2, 4, 6, 50):
        asked = []

        def call(path, params):
            asked.append(params.get("before", 99))
            return {"liked_posts": [{"id": n, "liked_timestamp": at} for n, at in liked
                                    if at < asked[-1]][:size]}
        likes.api = NS(_call=call)
        got = [p["id"] for p in likes.posts()]
        assert got == ([6, 5, 4, 3, 2, 1] if size > 2 else [6, 5, 2, 1] if size == 1 else [6, 5, 4, 2, 1]) \
            and len(asked) < 12, (size, got, asked)
    # DeviantArt's token is good for one use: the next one is where gallery-dl
    # keeps it
    acc = {"fields": {"username": "nick", "refresh_token": "first"}}
    assert SITES["deviantart"].after_run(acc) is None
    extractor.find("https://www.deviantart.com/nick/gallery").cache_update(
        deviantart._refresh_token_cache, "first", "second")
    assert SITES["deviantart"].after_run(acc) == {"refresh_token": "second"}
    # login cookies go to their own site only, never with every request
    assert fanbox.FanboxExtractor.cookies_domain == ".fanbox.cc"
    assert fantia.FantiaExtractor.cookies_domain == ".fantia.jp"
    assert pinterest.PinterestExtractor.cookies_domain == ".pinterest.com"
    # Danbooru: the name goes along only with the key (else an empty key)
    SITES["danbooru"].configure({"fields": {"username": "nick"}})
    assert get("danbooru", "username") is None and get("danbooru", "password") is None
    SITES["danbooru"].configure({"fields": {"username": "nick", "api_key": "k"}})
    assert get("danbooru", "username") == "nick" and get("danbooru", "password") == "k"
    assert SITES["pinterest"].problem({"fields": {}}) and \
        SITES["pinterest"].problem({"fields": {"username": "n"}}) is None
    # "Открыть на сайте" takes the new sites' links
    for link in ("https://www.artstation.com/artwork/aBc12", "https://fantia.jp/posts/321",
                 "https://danbooru.donmai.us/posts/4242", "https://artist-x.fanbox.cc/posts/5"):
        assert re_open_ok(app, link), link
    assert not re_open_ok(app, "https://evil.example/fanbox.cc/")


@test
def own_posts_take_reposts_and_quotes():
    get = lambda site, key: config.get(("extractor", site), key)
    tw, bs = SITES["twitter"], SITES["bluesky"]
    # reposts only for own posts; quotes for everything but a whole author
    # (there they would be someone else's posts among the author's)
    for source, own, quoted in (("own", True, True), ("likes", False, True),
                                ("author-nick", False, False), ("own", True, True),
                                ("bookmarks", False, True), ("link", False, True)):
        tw.configure({"fields": {"auth_token": "x"}}); tw.prepare(source)
        assert get("twitter", "quoted") is quoted, source
        assert get("twitter", "retweets") == ("original" if own else False), source
        assert get("twitter", "include") == ["posts", "reposts"], source  # of the profile
        bs.configure({"fields": {}}); bs.prepare(source)
        assert get("bluesky", "quoted") is quoted and get("bluesky", "reposts") is own, source
    # old vaults: own posts of X and Bluesky go through the history once more,
    # to pick up the quotes skipped before; nothing else forgets it was synced
    app = new_app("quotes")
    v = app.vault
    keys = ["twitter:a1:own:image", "twitter:a1:likes:image", "bluesky:b2:own:video",
            "pixiv:p3:own:image", "twitter:author-nick:image"]
    v.mark_synced(keys)
    v.index["migrations"].remove("own-quotes")
    v.save_index(force=True)
    app.api_lock(None)
    app.api_unlock({"password": PW})
    left = [k for k in keys if app.vault.is_synced(k)]
    assert left == ["twitter:a1:likes:image", "pixiv:p3:own:image",
                    "twitter:author-nick:image"], left
    app.vault.mark_synced(["twitter:a1:own:image"])   # and only once
    app.api_lock(None)
    app.api_unlock({"password": PW})
    assert app.vault.is_synced("twitter:a1:own:image")


@test
def every_file_of_a_post_keeps_its_own_kind():
    """gallery-dl fills one dictionary anew for each file of a post, and some
    files are fetched later than they are found: where a post waits to be
    whole (Patreon), and after an estimate. All got the last one's extension."""
    app, got = new_app("mixed"), []
    names = ["1.png", "2.mp4", "3.jpg"]

    def found(url):
        post = {"id": 7, "creator": {"vanity": "maker"}, "did": "x"}
        for n, name in enumerate(names, 1):
            ext = name.split(".")[1]
            post.update(num=n, extension=ext, type="image")  # Patreon
            if "bsky" in url:
                post.update(post_id="7", author={"handle": "a.b"}, filename=name)
            yield f"https://files.example/{name}", post

    with a_site(app, found, got):
        app.api_accounts({"action": "add", "site": "patreon", "fields": {"cookie": "c"}})
        app.api_accounts({"action": "add", "site": "bluesky",
                          "fields": {"username": "a.b", "password": "p"}})
        app.api_settings({"sites": {"patreon": {"max_post_files": 0},
                                    "bluesky": {"max_post_files": 0}}})
        app.api_sync({"sites": ["patreon"]})
        wait_for(app.syncer)
        app.api_sync({"sites": ["bluesky"], "dry": True})
        wait_for(app.syncer)
        assert len(got) == 3, list(app.syncer.state.log)
        app.api_sync({"counted": True})
        wait_for(app.syncer)
        for site in ("patreon", "bluesky"):
            files = {i["num"]: i["ext"] for i in app.vault.items() if i["site"] == site}
            assert files == {1: "png", 2: "mp4", 3: "jpg"}, (site, files, list(app.syncer.state.log))


@test
def files_are_asked_for_like_gallery_dl_does():
    """Not through the extractor's own way of asking for the site's pages:
    DeviantArt's takes an error for an answer (an error page was saved as a
    picture), Instagram's waits 6-12 seconds before every file."""
    asked = {}

    def site(path, headers):
        asked[path] = headers.get("Accept")
        if path == "/gone.png":
            return 404, {"Content-Type": "text/html"}, b"<html>not here</html>"
        if path == "/login.png":
            return 200, {"Content-Type": "text/html; charset=utf-8"}, b"<html>log in</html>"
        if path == "/removed.png":
            return 200, {"Content-Type": "image/png"}, picture(size=(1, 1))
        return 200, {"Content-Type": "image/png"}, picture()

    app = new_app("asking")
    sync = app.syncer
    with a_server(site) as port:
        there = f"http://site.x.com:{port}"
        for address in ("https://www.deviantart.com/nick/gallery",
                        "https://www.instagram.com/nick/posts/"):
            fetch.configure({})
            extr = extractor.find(address)
            with warnings.catch_warnings(action="ignore"):
                extr.initialize()  # (its own old-fashioned ssl settings)
            began = time.monotonic()
            raises(exception.HttpError, sync._get, extr, there + "/gone.png", {})
            assert "страницу" in str(raises(RuntimeError, sync._get, extr, there + "/login.png", {}))
            for bad in ("/gone.png", "/login.png"):  # the site's other address for it
                assert sync._get(extr, there + bad, {
                    "_fallback": (there + "/fine.png",)}).content == picture()
            # what the extractor says of this one file: headers, a check
            sync._get(extr, there + "/accept.png", {"_http_headers": {"Accept": "image/*"}})
            assert asked["/accept.png"] == "image/*"
            raises(RuntimeError, sync._get, extr, there + "/removed.png", {
                "_http_validate": lambda resp: resp.headers["Content-Length"] != str(
                    len(picture(size=(1, 1))))})
            assert time.monotonic() - began < 5, address
    app.shutdown()


@test
def tumblr_gives_the_gif_itself():
    """gallery-dl asks for one the way a browser does, and Tumblr makes a
    webp of it for a browser."""
    app, asked = new_app("tb-gif"), []
    extr = extractor.find("https://a-blog.tumblr.com/post/1")
    extr.initialize()

    file = extr._prepare_image("https://64.media.tumblr.com/a/tumblr_b_1280.gif",
                               {"id": 1, "blog_name": "a-blog"})[1:]
    assert "webp" in file[1]["_http_headers"]["Accept"]
    with a_site(app, lambda link: [file]):
        save = app.syncer._plain
        app.syncer._plain = lambda meta, url, kw, extr: (
            asked.append(kw["_http_headers"]), save(meta, url, kw, extr))
        app.api_links({"text": "https://a-blog.tumblr.com/post/1"})
        wait_for(app.syncer)
    assert asked == [None], (asked, list(app.syncer.state.log))
    # any other site is asked as gallery-dl says
    assert SITES["instagram"].headers(file[1]) == file[1]["_http_headers"]


@test
def hostile_site_data_is_made_harmless():
    app = new_app("meta")
    ctx = {"site": SITES["twitter"], "source": "likes", "acc": "a1"}
    meta = app.syncer._meta(ctx, {
        "post_id": 123, "num": "<img src=x onerror=alert(1)>", "count": ["x"],
        "author": {"a": 1}, "author_name": None, "text": 5, "tags": ["ok", {"x": 1}, 7],
        "date": 12345, "url": None})
    assert meta["key"] == "tw:123:1" and meta["num"] == 1 and meta["count"] == 1
    assert isinstance(meta["author"], str) and meta["author_name"] == ""
    assert meta["text"] == "5" and meta["tags"] == ["ok", "7"] and meta["date"] is None


@test
def odd_posts_and_letters_break_nothing():
    """Half an emoji (a text cut in its middle) has no bytes: one such post
    left the gallery closed and the index unsaved. An endless number, a post
    without its id: the rest of the list still comes."""
    app = new_app("odd")
    app.start()
    sync = app.syncer
    sync._get = lambda *a: NS(headers={}, iter_content=lambda n: [picture()],
                              close=lambda: None)
    ctx = {"site": SITES["twitter"], "source": "likes", "acc": "a1", "kinds": {"image"},
           "full": True, "seen": set(), "no_file": 0}
    extr = NS(status=0)

    def post(n, **more):
        sync._file(ctx, f"https://pbs.twimg.com/{n}.png", {
            "tweet_id": n, "type": "photo", "extension": "png", "width": 80, "height": 60,
            "author": {"name": "ann"}, "content": "", **more}, extr)
    try:
        post(1, content="cut \ud83d", hashtags=["\ude00tag"], author={"name": "\ud83d\ude00x", "nick": "a\x00b"})
        post(2, width=float("inf"), height=-5, count=float("inf"), num="9" * 5000)
        post(3, width=10 ** 400, count=10 ** 400)
        items = {i["post_id"]: i for i in app.vault.items()}
        assert items["1"]["text"] == "cut " and items["1"]["tags"] == ["tag"], items["1"]
        assert items["1"]["author"] == "😀x" and items["1"]["author_name"] == "ab"
        for n in ("2", "3"):
            assert (items[n]["w"], items[n]["h"]) in ((None, None), (80, 60), (None, 60)), items[n]
        # a post nobody can read is skipped, said so, and the next one comes
        assert ctx["seen"] is not None
        post(None, author="not a dictionary")
        post(4)
        assert len(app.vault.items()) == 4 and sync.state.failed == 1
        assert "не разобрать" in sync.state.log[-1]["text"], list(sync.state.log)
        assert ctx["seen"] is None  # and nothing is marked «Нет на сайте» by such a pass
        # a long row of them is a site that has changed: the source stops
        for n in range(ODD_FILES):
            post(n, author="?")
        raises(Exception, post, 5, author="?")
        # the user's own words, cut by the page; a file's name from the disk
        app.api_record({"text": "mine \ud83d"})
        app.vault.update_items([items["1"]["key"]], filename="half \ud83d.png")
        app.api_note({"keys": [items["1"]["key"]], "note": "\ude00"})
        assert http(app, "/api/items")[0] == 200
        app.api_lock(None)
        app.api_unlock({"password": PW})
        assert len(app.vault.items()) == 5
        assert {i["text"] for i in app.vault.items()} >= {"cut ", "mine ?"}
    finally:
        app.shutdown()


@test
def other_sites_by_link():
    """«По ссылкам» takes any site gallery-dl knows: saved as «Другие
    сайты» with the site's own name, never from the home network."""
    assert link_site("https://imgur.com/gallery/abc123")[0] is OTHER
    assert link_site("https://x.com/a/status/1")[0].id == "twitter"
    assert link_site("http://192.168.1.5/a.jpg") == (None, None)
    assert link_site("https://localhost/a.jpg") == (None, None)
    assert link_site("file:///C:/a.jpg") == (None, None)
    d = OTHER.describe({"category": "imgur", "id": "abc:1", "num": 2,
                        "count": 3, "user": {"username": "bob"},
                        "title": "Hi", "tags": "cat dog",
                        "date": datetime(2026, 1, 2), "extension": "jpg"})
    assert d["post_id"] == "imgur-abc_1" and d["author"] == "bob"
    assert d["text"] == "Hi" and d["tags"] == ["cat", "dog"]
    assert d["origin"] == "imgur" and d["date"].startswith("2026-01-02")
    # direct file links: same name, two places, two files
    a = OTHER.describe({"category": "directlink", "filename": "image",
                        "_url": "https://a.example/image.jpg"})
    b = OTHER.describe({"category": "directlink", "filename": "image",
                        "_url": "https://b.example/image.jpg"})
    assert a["post_id"] != b["post_id"] and a["post_id"].startswith(
        "directlink-image-")
    todo, problems = plan_links(
        {"accounts": []}, ["https://imgur.com/gallery/abc123",
                           "https://nobody-knows.example/x"])
    assert [t["origin"] for t in todo] == ["imgur"], todo
    assert len(problems) == 1 and "nobody-knows" in problems[0]

    app = new_app("other")
    got = []
    kw = {"category": "imgur", "id": "abc123", "num": 1,
          "extension": "jpg", "author": "bob", "title": "Cat"}
    with a_site(app, lambda url: [
            ("https://i.imgur.com/abc123.jpg", kw),
            ("http://10.0.0.7/steal.jpg", dict(kw, num=2))], got):
        link = "https://imgur.com/gallery/abc123"
        app.api_links({"text": link})
        wait_for(app.syncer)
        assert got == ["https://i.imgur.com/abc123.jpg"], got  # no 10.0.0.7
        assert app.api_state(None)["sync"]["job"] == "links"
        items = [i for i in app.vault.items() if i["site"] == "other"]
        assert len(items) == 1, app.syncer.state.log[-5:]
        it = items[0]
        assert it["origin"] == "imgur" and it["author"] == "bob"
        assert it["url"] == link and it["key"] == "ot:imgur-abc123:1"
        assert netlog.owner("i.imgur.com") == "imgur (по ссылке)"
        assert any("10.0.0.7" in line["text"] for line in app.syncer.state.log)
        # «Открыть на сайте»: that post's page, but not any address at all
        opened = []
        real_open, webbrowser.open = webbrowser.open, opened.append
        try:
            app.api_open({"url": link})
            app.api_delete({"keys": [it["key"]]})
            app.api_open({"url": link})  # looked at in the trash
            app.api_trash({"action": "restore", "keys": [it["key"]]})
            raises(ApiError, app.api_open, {"url": "https://evil.example/"})
            raises(ApiError, app.api_open, {"url": ["x"]})
            app.vault.update_items([it["key"]], url="http://old.example/1")  # not over https
            raises(ApiError, app.api_open, {"url": "http://old.example/1"})
        finally:
            webbrowser.open = real_open
        assert opened == [link] * 2
        sites = {s["id"]: s for s in app.api_state(None)["sites"]}
        assert sites["other"].get("local")  # in the gallery, not in Accounts


@test
def other_sites_whole_authors():
    """«Авторы целиком» takes a profile on any site gallery-dl knows: a
    quick pass after the first, file types and big posts of its own card."""
    app, walked = new_app("otherauthors"), []

    def found(url):
        walked.append(url)
        return [(f"https://n1.kemono.cr/data/{n}.{ext}", {
            "category": "kemono", "id": str(100 + n), "num": 1, "extension": ext,
            "user": "artist7", "content": f"post {n}"})
            for n, ext in enumerate(("jpg", "jpg", "jpg", "mp4"))]

    with a_site(app, found):
        r = app.api_authors({"action": "add",
                             "text": "kemono.cr/patreon/user/12345"})
        a = r["settings"]["authors"][0]
        assert a["site"] == "other" and a["origin"] == "kemono", a
        assert a["url"] == "https://kemono.cr/patreon/user/12345"
        raises(ApiError, app.api_authors,
               {"action": "add", "text": "https://kemono.cr/patreon/user/12345"})
        raises(ApiError, app.api_authors,
               {"action": "add", "text": "https://example.com/a.jpg"})
        raises(ApiError, app.api_authors,
               {"action": "add", "text": "http://192.168.1.1/user/x"})
        # its own site card: file types like any site
        app.api_settings({"sites": {"other": {"kinds": {"video": False}}}})
        assert "other" in app.public_settings()["sites"]
        todo, _ = plan(app.vault.settings, {"authors"})
        assert len(todo) == 1 and todo[0]["kinds"] == ["image"], todo
        assert todo[0]["origin"] == "kemono"
        flag = "other:author-kemono.cr/patreon/user/12345"
        assert todo[0]["flag"] == flag
        app.api_sync({"sites": ["authors"]})
        wait_for(app.syncer)
        items = [i for i in app.vault.items() if i["site"] == "other"]
        assert len(items) == 3, app.syncer.state.log[-5:]  # no video
        assert {i["author"] for i in items} == {"artist7"}
        assert all(i["origin"] == "kemono" for i in items)
        assert app.vault.is_synced(flag + ":image")  # next time: only new
        assert walked == ["https://kemono.cr/patreon/user/12345"]


@test
def authors_and_links_comforts():
    """What a pasted link is (no network), several authors at once, a name
    from their posts or the user's own, one author alone, its last run,
    «Следить за автором», «Проверить» a link without downloading."""
    app = new_app("comforts")
    kinds = {l["url"]: l["kind"] for l in app.api_link_info({"text": (
        "https://x.com/nick https://x.com/nick/status/1 "
        "kemono.cr/patreon/user/1 https://example.com/a.jpg "
        "https://nope.example/x https://www.youtube.com/@chan "
        "https://m.youtube.com/playlist?list=PL1 https://youtu.be/abcdefghijk "
        "https://www.youtube.com/watch?v=abcdefghijk&list=PL1 "
        "https://notyoutube.com/playlist?list=PL1")})["links"]}
    assert kinds == {"https://x.com/nick": "author",
                     "https://x.com/nick/status/1": "post",
                     "kemono.cr/patreon/user/1": "author",
                     "https://example.com/a.jpg": "file",
                     "https://nope.example/x": "unknown",
                     "https://www.youtube.com/@chan": "author",
                     "https://m.youtube.com/playlist?list=PL1": "list",
                     "https://youtu.be/abcdefghijk": "post",
                     "https://www.youtube.com/watch?v=abcdefghijk&list=PL1": "post",
                     "https://notyoutube.com/playlist?list=PL1": "unknown"}, kinds
    with a_site(app, lambda url: [
            (f"https://n1.kemono.cr/{url[-1]}{n}.jpg", {
                "category": "kemono", "id": f"{url[-1]}{n}", "num": 1,
                "extension": "jpg", "user": "Artist Seven"}) for n in range(2)]):
        r = app.api_authors({"action": "add", "text":
                             "kemono.cr/patreon/user/1\nkemono.cr/patreon/user/2 "
                             "nonsense-word"})
        assert r["added"] == 2 and r["skipped"] == ["nonsense-word"], r
        authors = r["settings"]["authors"]
        assert [a["run"] for a in authors] == [None, None]
        app.api_authors({"action": "sync", "index": 1})  # the second alone
        wait_for(app.syncer)
        authors = app.public_settings()["authors"]
        assert authors[0]["run"] is None, authors[0]
        run = authors[1]["run"]
        assert run["ok"] and run["new"] == 2 and run["files"] == 2, run
        assert run["name"] == "Artist Seven"
        assert len(app.vault.items()) == 2
        app.api_authors({"action": "rename", "index": 1, "label": "  Seven  "})
        assert app.public_settings()["authors"][1]["label"] == "Seven"
        app.api_authors({"action": "rename", "index": 1, "label": ""})
        assert "label" not in app.public_settings()["authors"][1]
        # «Проверить»: the first file's fields in the log, nothing saved
        app.api_preview({"url": "kemono.cr/patreon/user/3"})
        wait_for(app.syncer)
        log = [line["text"] for line in app.syncer.state.log]
        assert any(t.startswith("Нашлось: kemono") and "Artist Seven" in t
                   for t in log), log[-4:]
        assert len(app.vault.items()) == 2
        # «Следить за автором» from the gallery: our sites only
        r = app.api_authors({"action": "follow", "site": "twitter",
                             "id": "somebody"})
        assert r["settings"]["authors"][-1] == {"site": "twitter",
                                                 "id": "somebody", "on": True,
                                                 "run": None}
        raises(ApiError, app.api_authors, {"action": "follow",
                                           "site": "twitter", "id": "somebody"})
        raises(ApiError, app.api_authors, {"action": "follow",
                                           "site": "pixiv", "id": "not a number"})
        raises(ApiError, app.api_authors, {"action": "follow",
                                           "site": "other", "id": "x"})
