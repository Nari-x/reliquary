"""Lists of the sites that break off, end early or never end: the rest is
asked for again, or it is said why it can't be had. And what is asked for
together with a file only. The sites are the tests' own (a_wire)."""
import json
import re

import requests

from common import a_wire, danbooru_post, log_in, new_app, run, test, x_user


def lost(what="the connection dropped"):
    raise requests.exceptions.ConnectionError(what)


def keys(app, gone=None):
    return sorted(i["key"] for i in app.vault.items() if gone is None or bool(i.get("gone")) is gone)


def favourites(pages, broken=None, how=None):
    """DeviantArt: so many pages of three; the broken one is lost, or how."""
    def answer(url, query, request):
        if "/oauth2/token" in url:
            return 200, {"access_token": "t", "refresh_token": "r", "status": "success"}
        if "/collections/all" in url:
            n = int(query.get("offset") or 0) // 3
            if n == broken:
                return how or lost()
            return 200, {"has_more": n + 1 < pages, "next_offset": n * 3 + 3, "results": [
                {"deviationid": f"D{i}", "url": f"https://www.deviantart.com/a/art/x-{i + 1000}", "title": f"x{i}",
                 "is_deleted": False, "is_mature": False, "is_downloadable": False, "published_time": "1700000000",
                 "author": {"username": "a"}, "content": {
                     "src": f"https://images-wixmp-x.wixmp.com/f/{i}.png?token=ey", "width": 9, "height": 9, "filesize": 99}}
                for i in range(n * 3, n * 3 + 3)]}
        if "deviantart.com" in url:
            return 200, {"user": {"username": "me", "userid": "U"}}
    return answer


@test
def a_lost_page_is_not_the_end_of_a_list():
    """DeviantArt: gallery-dl took an error in place of a page for the last
    one. What was behind it nobody would ask for again, and a whole pass that
    ended there called it «Нет на сайте»."""
    for how in (None, (500, {"error": "server_error"}), (401, {"error": "invalid_token", "status": "error"}),
                (200, "<html>")):
        app = new_app("lostpage")
        log_in(app, "deviantart")
        with a_wire(favourites(4, broken=2, how=how)):
            st, log = run(app, "deviantart")
        assert st.new == 6 and any("завершилось с ошибкой" in w for w in log), (how, log)
        assert not app.vault.is_synced("deviantart:a1:favourites:image") and app.vault.login_state("a1")["ok"], (how, log)
        with a_wire(favourites(4)):
            st, log = run(app, "deviantart")
        assert st.new == 6 and app.vault.is_synced("deviantart:a1:favourites:image"), (how, log)
        with a_wire(favourites(4, broken=3, how=how)):
            run(app, "deviantart", full=True)
        assert keys(app, gone=True) == [], how
        app.shutdown()


def x_likes(*pages):
    """X: the likes, page by page: numbers of posts, None: one that is deleted."""
    def entry(at, n):
        tid = str(2_000_000_000_000_000_000 - at)
        tweet = {"__typename": "Tweet", "rest_id": tid, "core": {"user_results": {"result": x_user("painter")}},
                 "legacy": {"id_str": tid, "user_id_str": "5", "full_text": f"post {n}", "lang": "en",
                            "entities": {"hashtags": [], "urls": [], "user_mentions": []}, "extended_entities": {"media": [{
                                "id_str": str(n), "type": "photo", "media_url_https": f"https://pbs.twimg.com/media/{n}.png",
                                "original_info": {"width": 9, "height": 9},
                                "ext_media_availability": {"status": "Available"}}]}}}
        return {"entryId": f"tweet-{tid}", "sortIndex": tid, "content": {
            "entryType": "TimelineTimelineItem", "itemContent": {
                "itemType": "TimelineTweet", "tweet_results": {} if n is None else {"result": tweet}}}}

    def answer(url, query, request):
        if "UserByScreenName" in url:
            return 200, {"data": {"user": {"result": x_user("me")}}}
        if url.endswith("/Likes"):
            n = int(json.loads(query["variables"]).get("cursor", 0))
            entries = [entry(n * 100 + k, one) for k, one in enumerate(pages[n] if n < len(pages) else ())]
            entries.append({"entryId": f"cursor-bottom-{n + 1}", "sortIndex": "1", "content": {
                "entryType": "TimelineTimelineCursor", "value": str(n + 1), "cursorType": "Bottom"}})
            return 200, {"data": {"user": {"result": {"__typename": "User", "timeline": {"timeline": {
                "instructions": [{"type": "TimelineAddEntries", "entries": entries}]}}}}}}
    return answer


@test
def a_page_of_deleted_posts_is_not_the_end_of_likes():
    """X: gallery-dl stopped at the first page with nothing on it to show."""
    app = new_app("deleted")
    log_in(app, "twitter")
    with a_wire(x_likes([1, 2], [None, None], [None], [3, None], [4])) as asked:
        st, log = run(app, "twitter")
    assert st.new == 4 and app.vault.is_synced("twitter:a1:likes:image"), log
    assert sum(url.endswith("/Likes") for url in asked) <= 11, "and an end there is"
    app.shutdown()


ME = "did:plc:" + "a" * 24


def bluesky(likes=(), by_page=None, thread=None):
    """Bluesky: the owner's likes; by_page(cursor): what the list of whole
    posts answers, thread(n): a post asked for by itself."""
    def post(n):
        did = "did:plc:" + "b" * 24
        return {"uri": f"at://{did}/app.bsky.feed.post/p{n}", "cid": f"c{n}",
                "author": {"did": did, "handle": "painter.bsky.social", "displayName": "Painter"},
                "record": {"$type": "app.bsky.feed.post", "createdAt": "2026-12-01T10:00:00.000Z", "text": f"post {n}",
                           "embed": {"$type": "app.bsky.embed.images", "images": [{
                               "alt": "", "aspectRatio": {"width": 9, "height": 9}, "image": {
                                   "$type": "blob", "ref": {"$link": f"pic{n}"}, "mimeType": "image/png", "size": 1000 + n}}]}},
                "embed": {}, "indexedAt": "2026-12-01T10:00:00.000Z", "labels": []}

    def answer(url, query, request):
        if "Session" in url:
            return 200, {"did": ME, "handle": "me.bsky.social", "accessJwt": "a", "refreshJwt": "r"}
        if "resolveHandle" in url:
            return 200, {"did": ME}
        if "plc.directory" in url:
            return 200, {"service": [{"type": "AtprotoPersonalDataServer", "serviceEndpoint": "https://pds.example"}]}
        if "getActorLikes" in url:
            got = by_page(query.get("cursor"))
            if isinstance(got, tuple):
                return got
            return 200, {"feed": [{"post": post(n)} for n in got["posts"]], "cursor": got.get("next")}
        if "listRecords" in url:
            return 200, {"records": [{"value": {"subject": {
                "uri": f"at://did:plc:{'b' * 24}/app.bsky.feed.post/p{n}"}}} for n in likes]}
        if "getPostThread" in url:
            n = int(query["uri"].rpartition("/p")[2])
            return thread and thread(n) or (200, {"thread": {"post": post(n)}})
    return answer


def failed(status, error="UpstreamFailure"):
    return status, {"error": error, "message": error}


@test
def own_bluesky_likes_come_by_the_hundred():
    """The owner is given whole posts: not a question for each of them."""
    flag = "bluesky:a1:likes:image"
    app = new_app("bylist")
    log_in(app, "bluesky")
    two = {None: {"posts": [1, 2, 3], "next": "n"}, "n": {"posts": [4]}}
    with a_wire(bluesky(by_page=two.get)) as asked:
        st, log = run(app, "bluesky", dry=True)
        assert st.est["image"] == {"n": 4, "bytes": 1001 + 1002 + 1003 + 1004}, (st.est, log)  # what the site tells
        assert not any("getPostThread" in url or "getBlob" in url for url in asked)
        # the list breaks off: not whole, and what is new is asked for again
        two["n"] = failed(502)
        st, log = run(app, "bluesky")
        assert st.new == 3 and not app.vault.is_synced(flag), log
        # not given this way at all: the way open to everybody
        two[None] = failed(400, "InvalidRequest")
    with a_wire(bluesky([1, 2, 3, 4, 5], two.get, lambda n: n == 5 and failed(400, "NotFound"))):
        st, log = run(app, "bluesky")
        assert st.new == 1 and app.vault.is_synced(flag), log  # (the fifth is deleted)
    app.shutdown()


@test
def a_bluesky_post_that_didnt_come_is_not_a_deleted_one():
    app = new_app("notdeleted")
    log_in(app, "bluesky")
    for thread, want, whole in ((lambda n: n == 2 and failed(502), 2, False), (None, 1, True)):
        with a_wire(bluesky([1, 2, 3], lambda cursor: failed(501), thread)):
            st, log = run(app, "bluesky")
        assert st.new == want and app.vault.is_synced("bluesky:a1:likes:image") is whole, (want, log)
    app.shutdown()


@test
def danbooru_favourites_that_dont_show_say_why():
    """To it an unknown nick and hidden favourites are a search that found
    nothing, and the login was said to work."""
    app = new_app("danbooru")

    def danbooru(posts, users):
        return lambda url, query, request: (200, posts if "posts.json" in url and query.get("page", "1") == "1" else
                                            users if "users.json" in url else []) if ".json" in url else None
    for key, posts, users, said in (
            ("", [], [], "Danbooru не знает ника me — проверь его в аккаунте"),
            ("", [], [{"id": 1}], "Danbooru: избранное пустое или скрыто; скрытое видно только с API-ключом"),
            ("k", [], [{"id": 1}], None), ("k", [danbooru_post(7)], [], None)):
        log_in(app, "danbooru", api_key=key)
        with a_wire(danbooru(posts, users)) as asked:
            st, log = run(app, "danbooru", dry=True)
        assert (said in log) if said else not any("Danbooru не знает" in w or "скрыто" in w for w in log), log
        assert any("завершилось с ошибкой" in w for w in log) is bool(said and "не знает" in said), log
        assert any("users.json" in url for url in asked) is not posts, asked
    assert st.est["image"] == {"n": 1, "bytes": 4321}, st.est  # the site's own number
    app.shutdown()


@test
def artstation_likes_come_to_an_end():
    """It counts deleted works among the likes: the pages after the last went
    on for ever; and one that is deleted, but listed, was an error every time."""
    def answer(url, query, request):
        if "likes.json" in url:
            return 200, {"data": [{"hash_id": f"h{n}"} for n in (1, 2, 3)] if query["page"] == "1" else [], "total_count": 9}
        if "/projects/" in url:
            n = int(re.search(r"/h(\d+)", url)[1])
            return (404, {"error": "Not Found"}) if n == 2 else (200, {
                "id": n, "hash_id": f"h{n}", "title": f"work {n}", "description": "", "tags": [],
                "created_at": "2026-12-01T10:00:00.000-06:00", "user": {"username": "painter", "full_name": "Painter"},
                "permalink": f"https://www.artstation.com/artwork/h{n}", "assets": [{
                    "id": n, "asset_type": "image", "has_image": True, "has_embedded_player": False, "width": 9, "height": 9,
                    "title": "", "image_url": f"https://cdna.artstation.com/p/assets/images/images/0/large/{n}.png?1"}]})
        if "www.artstation.com" in url:
            return 200, {"id": 1, "username": "me", "full_name": "Me"}
    app = new_app("artstation")
    log_in(app, "artstation")
    with a_wire(answer) as asked:
        st, log = run(app, "artstation")
    assert st.new == 2 and app.vault.is_synced("artstation:a1:likes:image"), log
    assert sum("likes.json" in url for url in asked) == 2, asked
    app.shutdown()


def fanbox_site(fee, asked, unpaid=(), lets=(), refuses=None):
    """Fanbox, posts by their price. A post opens to nobody who has a cookie,
    and a stranger is given one with the first answer. unpaid: what the login
    hasn't subscribed to; lets: what opens to it after all; refuses: how, when
    no post opens to anybody."""
    def post(n, shown, whole):
        cover = f"https://pixiv.pximg.net/c/1200x630_90_a2_g5/fanbox/public/images/post/{n}/cover/x.png"
        about = {"id": n, "title": f"post {n}", "feeRequired": fee[n], "isRestricted": not shown, "creatorId": "a",
                 "publishedDatetime": "2025-12-15T20:31:50+09:00", "tags": [], "user": {"userId": "5", "name": "A"}}
        if not whole:
            return {**about, "cover": {"type": "cover_image", "url": cover}}
        return {**about, "type": "image", "coverImageUrl": cover, "body": {
            "text": "", "images": [{"id": f"i{n}{k}", "extension": "png", "width": 9, "height": 9,
                                    "originalUrl": f"https://downloads.fanbox.cc/{n}{k}.png"} for k in "ab"]
        } if shown else None}

    def answer(url, query, request):
        cookie = request.headers.get("Cookie") or ""
        who = "a login" if "FANBOXSESSID=c" in cookie else "a guest" if "FANBOXSESSID" in cookie else "nobody"
        if "post.info" in url:
            n = query["postId"]
            asked.append((n, who))
            assert request.headers["Origin"] == "https://www.fanbox.cc"
            ours = who == "a login" and n in lets
            return refuses or ((403, "<html>") if who != "nobody" and not ours else (
                200, {"body": {"post": post(n, ours or not fee[n], True)}}))
        if "post.list" in url:
            some = ("2", "3") if "Home" in url else fee  # (home: with nothing free in it)
            items = [post(n, not fee[n] or who == "a login" and n not in unpaid, False) for n in some]
            return 200, {"body": {"items": items, "posts": items, "nextUrl": None}}, {
                "Set-Cookie": "FANBOXSESSID=guest; Domain=.fanbox.cc; Path=/"} if who == "nobody" else {}
        if "paginateCreator" in url:
            return 200, {"body": {"pageUrls": ["https://api.fanbox.cc/post.listCreator?creatorId=a"]}}
        if "api.fanbox.cc" in url:
            return 200, {"body": {"creatorId": "a", "user": {"userId": "5", "name": "A"}}}
    return answer


def files_of(app, fee):
    return {n: sum(i["key"].startswith(f"fb:{n}:") for i in app.vault.items()) for n in fee}


@test
def fanbox_gives_programs_what_is_free():
    """It lets no program with a login open a post. Free ones are asked for
    without it; of a paid one only the cover comes, and that is said once."""
    fee, asked = {"1": 0, "2": 500, "3": 500, "4": 0, "5": 500, "6": 0, "7": 900}, []
    app = new_app("fanbox")
    log_in(app, "fanbox")
    app.api_settings({"sites": {"fanbox": {"sources": {"home": True}}}})
    with a_wire(fanbox_site(fee, asked, unpaid=("7",))):
        _, log = run(app, "fanbox")
        # both pictures of a free one and its cover, or the cover alone
        assert files_of(app, fee) == {n: 1 if fee[n] else 3 for n in fee}, (keys(app), log)
        assert sum("не открывает программам платные посты" in w for w in log) == 1, log
        assert sum("только подписчикам" in w for w in log) == 1, log  # the last one: not our subscription
        assert not any("не открыл пост" in w for w in log), log
        assert asked == [("1", "a login"), ("1", "nobody"), ("2", "a login"), ("3", "a login"),  # after three it is plain
                         ("4", "nobody"), ("6", "nobody")], asked
        # not whole: when Fanbox lets programs in again, the rest is asked for
        assert not any(app.vault.is_synced(f"fanbox:a1:{source}:image") for source in ("supporting", "home")), log
        assert app.vault.login_state("a1")["ok"], log
        # a link says nothing of the price: the post itself does
        _, log = run(app, job={"links": ["https://a.fanbox.cc/posts/2"]})
        assert any("даже с твоим входом" in w for w in log) and not any("только подписчикам" in w for w in log), log
    # it lets a program in now and then: three refusals in a row are counted
    del asked[:]
    with a_wire(fanbox_site(fee, asked, lets=("3",))):
        run(app, job={"links": ["https://a.fanbox.cc/"]})
    assert [n for n, who in asked if who == "a login"] == ["1", "2", "3", "4", "5", "6"], asked
    assert files_of(app, fee) == {n: 1 if fee[n] and n != "3" else 3 for n in fee}, keys(app)
    app.shutdown()


@test
def fanbox_shows_a_stranger_what_is_free():
    """An author without any account here: the cookie the site gives by itself
    shuts every post, free ones too."""
    fee, asked = {"1": 0, "2": 500, "3": 0, "4": 0, "5": 0, "6": 0}, []
    app = new_app("fanboxguest")
    app.vault.update_settings({"authors": [{"site": "fanbox", "id": "a", "on": True}]})
    with a_wire(fanbox_site(fee, asked)):
        _, log = run(app, "authors")
        assert files_of(app, fee) == {n: 1 if fee[n] else 3 for n in fee}, (keys(app), log)
        assert asked == [(n, "nobody") for n in fee if not fee[n]], asked
        assert sum("только подписчикам" in w for w in log) == 1 and not any("не откр" in w for w in log), log
        assert app.vault.author_run("fanbox:a")["ok"], log  # all that there is for a stranger
    app.shutdown()
    app = new_app("fanboxlink")
    with a_wire(fanbox_site(fee, asked)):
        _, log = run(app, job={"links": ["https://a.fanbox.cc/posts/2", "https://a.fanbox.cc/posts/1"]})
        assert files_of(app, fee) == {**dict.fromkeys(fee, 0), "1": 3, "2": 1}, (keys(app), log)
        assert any("только подписчикам" in w for w in log), log
    # no post opens to anybody any more: a few are asked for, not all
    app.vault.update_settings({"authors": [{"site": "fanbox", "id": "a", "on": True}]})
    for refuses, times, words in (((403, "<html>"), 3, "перестал открывать программам посты"),
                                  ((503, "busy"), None, "не открыл пост 6 (ответ 503)")):
        del asked[:]
        with a_wire(fanbox_site(fee, asked, refuses=refuses)):
            _, log = run(app, "authors")
        assert sum(words in w for w in log) == 1 and not app.vault.author_run("fanbox:a")["ok"], log
        assert times is None or len(asked) == times, asked
    app.shutdown()


def patreon(posts, open_):
    def post(n):
        return {"id": str(n), "type": "post", "attributes": {
                    "title": f"post {n}", "content": "", "current_user_can_view": open_, "image": None, "post_file": None,
                    "published_at": "2025-12-01T10:00:00.000+00:00", "url": f"https://www.patreon.com/posts/{n}"},
                "relationships": {"campaign": {"data": {"id": "5"}}, "images": {"data": [{"type": "media", "id": f"m{n}"}]},
                                  "user": {"data": {"id": "6"}, "links": {"related": "https://www.patreon.com/api/user/6"}}}}

    def answer(url, query, request):
        if "/api/stream" in url:
            return 200, {"data": [post(n) for n in posts], "links": {}, "included": [
                {"type": "campaign", "id": "5", "attributes": {}}, {"type": "user", "id": "6", "attributes": {"full_name": "A"}},
                *({"type": "media", "id": f"m{n}", "attributes": {
                    "download_url": f"https://c10.patreonusercontent.com/{n}.png", "file_name": f"{n}.png"}} for n in posts)]}
        if "www.patreon.com" in url:
            return 200, {"data": {"id": "6", "attributes": {"full_name": "A", "vanity": "a", "created": "2020-01-01T00:00:00.000+00:00"}}}
    return answer


@test
def a_name_that_didnt_come_costs_no_post():
    """What gallery-dl asks for aside, and does without when it isn't given."""
    whole, app = patreon([1], True), new_app("noname")
    log_in(app, "patreon")
    with a_wire(lambda url, *how: (503, "") if "/api/user/" in url else whole(url, *how)):
        st, log = run(app, "patreon")
    assert st.new == 1 and app.vault.is_synced("patreon:a1:home:image"), log
    app.shutdown()


@test
def a_site_that_asks_to_slow_down_is_asked_again():
    """A 429 among the answers gallery-dl reads by itself (gdl/base.py)."""
    def pins(url, query, request):
        if "/resource/" in url and not told:
            told.append(url)
            return 429, "", {"Retry-After": "1"}
        if "/resource/" in url:
            return 200, {"resource_response": {"data": []}, "resource": {"options": {}},
                         "client_context": {"is_authenticated": True}}
    told, app = [], new_app("slowdown")
    log_in(app, "pinterest")
    with a_wire(pins):
        _, log = run(app, "pinterest")
    assert told and app.vault.is_synced("pinterest:a1:pins:image"), log
    app.shutdown()


def fantia(posts, open_):
    def answer(url, query, request):
        if "/users/plans" in url:
            return 200, '<a class="user-avatar" href="/fanclubs/7">' if query["type"] == "not_free" and query["page"] == "1" else ""
        if url.endswith("/fanclubs/7/posts"):
            return 200, "".join(f'<a class="link-block" href="/posts/{n}">' for n in posts) if query["page"] == "1" else ""
        if "/api/v1/posts/" in url:
            n = int(url.rpartition("/")[2])
            return 200, {"post": {
                "id": n, "title": f"post {n}", "comment": "", "rating": "general", "tags": [], "thumb": None,
                "posted_at": "Tue, 02 Dec 2025 10:00:00 +0900", "fanclub": {"id": 7, "name": "Club", "user": {"id": 8, "name": "A"}},
                "post_contents": [{"id": n, "title": "t", "category": "photo_gallery", "plan": None,
                                   "visible_status": "visible" if open_ else "members_only",
                                   "post_content_photos": [{"id": n, "url": {"original": f"https://cc.fantia.jp/{n}.png"}}] if open_ else []}]}}
        if "fantia.jp" in url and not url.endswith(".png"):
            return 200, {}
    return answer


def fansly(posts, open_):
    def answer(url, query, request):
        if "/timeline/home" in url:
            some = posts if query["before"] == "0" else ()
            return 200, {"success": True, "response": {
                "accounts": [{"id": "5", "username": "a", "displayName": "A"}], "accountMediaBundles": [],
                "posts": [{"id": str(n), "accountId": "5", "content": f"post {n}", "createdAt": 1764500000,
                           "attachments": [{"contentId": f"c{n}"}]} for n in some],
                "accountMedia": [{"id": f"c{n}", "media": {
                    "id": f"x{n}", "type": 1, "mimetype": "image/png", "width": 9, "height": 9, "createdAt": 1764500000,
                    "updatedAt": 1764500000, "variants": [],
                    "locations": [{"location": f"https://cdn3.fansly.com/{n}.png"}] if open_ else []}} for n in some]}}
    return answer


@test
def posts_that_got_closed_are_not_gone():
    """A subscription is over: the site lists the posts still, but gives no
    files with them. They were called «Нет на сайте»."""
    for site, answers in (("patreon", patreon), ("fantia", fantia), ("fansly", fansly)):
        app = new_app("closed" + site)
        log_in(app, site)
        with a_wire(answers([3, 2, 1], True)):
            st, log = run(app, site)
        assert st.new == 3 and not any("закрыта подпиской" in w for w in log), (site, log)
        with a_wire(answers([3, 2], False)):
            st, log = run(app, site, full=True)
        assert [k.split(":")[1] for k in keys(app, gone=True)] == ["1"], (site, keys(app, gone=True), log)
        assert sum("часть постов закрыта подпиской" in w for w in log) == 1, (site, log)  # and not once for each
        app.shutdown()
