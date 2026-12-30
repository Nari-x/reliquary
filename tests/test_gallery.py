"""What the gallery is given: filters, orders, search, previews."""
import io
import os
import random
import shutil
import sys
import time

from PIL import Image

from common import (
    MEDIA, PW, PW2, fake_items, flip_byte, http, new_app, raises, run_import, test, tmp)
from reliquary import crypto, media
from reliquary.api import previews
from reliquary.server import ApiError
from reliquary.vault import Locked


@test
def gallery_filters_by_author_account_and_time():
    app = new_app("filters")
    now = time.strftime("%Y-%m-%d")
    fake_items(app.vault, [
        ("tw:1:1", "twitter", "Alice", "a1", "likes", now + "T10:00:00"),
        ("tw:2:1", "twitter", "alice", "a2", "likes", "2023-05-01T10:00:00"),
        ("tw:3:1", "twitter", "bob", "a1", "own", "2024-02-01T10:00:00"),
        ("tw:4:1", "twitter", "carol", "a1", "author-carol", "2024-03-01T10:00:00"),
        ("bs:5:1", "bluesky", "alice", "b1", "likes", None),   # no date: the day it came
    ])
    keys = lambda **q: sorted(i["key"] for i in app.api_items(q)["items"])
    # the places of the column: as many as are counted beside them
    app.vault.add_item(dict(app.vault.items()[0], key="nt:1:1", site="note",
                            source="note", kind="text"))
    st = app.api_state(None)["stats"]
    assert [st["total"], st["likes"], st["authors"]] == [6, 3, 1]
    assert len(keys(coll="likes")) == 3 and keys(coll="authors") == ["tw:4:1"]
    app.vault.delete_items(["nt:1:1"])
    # one author: the site and the name (case doesn't matter), not the same
    # name on another site
    assert keys(author="twitter:ALICE") == ["tw:1:1", "tw:2:1"]
    # one login's likes and own posts; a whole author only borrowed it
    assert keys(account="a1") == ["tw:1:1", "tw:3:1"]
    assert keys(period="week") == ["bs:5:1", "tw:1:1"]
    assert keys(period="2024") == ["tw:3:1", "tw:4:1"]
    page = app.api_items({})
    assert page["years"][:1] == [int(now[:4])] and 2023 in page["years"]
    assert "my_tags" in page and "my_tags" not in app.api_items({"offset": "1"})
    # shuffled: the same seed gives the same order, page after page
    one = [i["key"] for i in app.api_items({"sort": "random", "seed": "7"})["items"]]
    two = [i["key"] for i in app.api_items({"sort": "random", "seed": "7", "limit": "2"})["items"]]
    two += [i["key"] for i in app.api_items({"sort": "random", "seed": "7", "limit": "2", "offset": "2"})["items"]]
    two += [i["key"] for i in app.api_items({"sort": "random", "seed": "7", "limit": "2", "offset": "4"})["items"]]
    assert one == two and sorted(one) == sorted(keys())
    raises(ApiError, app.api_items, {"sort": "random", "seed": "x"})


@test
def gallery_sorts_by_size_and_by_video_length():
    app = new_app("sizes")
    try:
        v = app.vault
        fake_items(v, [("tw:1:1", "twitter", "a", "x", "likes", "2026-01-01"),
                       ("tw:2:1", "twitter", "b", "x", "likes", "2026-01-02"),
                       ("tw:3:1", "twitter", "c", "x", "likes", "2026-01-03"),
                       ("tw:4:1", "twitter", "d", "x", "likes", "2026-01-04"),
                       ("tw:4:2", "twitter", "d", "x", "likes", "2026-01-04")])
        v.update_each({"tw:4:1": {"size": 30}, "tw:4:2": {"size": 30, "num": 2},
                       "tw:1:1": {"size": 50, "kind": "video", "ext": "mp4", "duration": 12.5},
                       "tw:2:1": {"size": 900},
                       "tw:3:1": {"size": 10, "kind": "video", "ext": "mp4", "duration": 300}})
        order = lambda s: [i["key"] for i in app.api_items({"sort": s})["items"]]
        # an album (post 4: 30 + 30) by what the whole post takes
        assert order("size") == ["tw:2:1", "tw:4:1", "tw:1:1", "tw:3:1"]
        assert order("length")[:2] == ["tw:3:1", "tw:1:1"]
        assert app.api_items({"sort": "length"})["lengths_left"] == 0
    finally:
        app.shutdown()


@test
def the_search_tells_tags_and_authors():
    """/api/suggest: what a word begun in the search may be, and «#tag»."""
    app = new_app("suggest")
    v = app.vault

    def put(key, author, tags, text="", name="", site="pixiv", **more):
        v.add_item({"key": key, "site": site, "author": author, "author_name": name,
                    "account": "a1", "source": "likes", "date": "2026-01-01", "num": 1,
                    "count": 1, "kind": "image", "text": text, "tags": tags,
                    "order": 1, "blob": "0" * 32, "thumb": None, "added": 1.0, **more})
    put("px:1:1", "kuro", ["blue hair", "Fox"], name="黒猫 Neko")
    put("px:2:1", "kuro", ["blue hair", "cat ears"], name="黒猫 Neko")
    put("px:3:1", "mia", ["Blue_Hair", "hat", "foxglove"])
    put("tw:4:1", "Kuro", ["fox"], "start with #art, #Лис &#39;", site="twitter")
    put("tw:5:1", "artist", ["#", "_"], "my part: #ArtWork", site="twitter", kind="video")

    def told(typed, rest="", **q):
        return [(h.get("tag") or "@" + h["author"], h["n"], h["words"])
                for h in app.api_suggest(dict(q, typed=typed, rest=rest))["hints"]]
    found = lambda text, **q: sorted(i["key"] for i in app.api_items(dict(q, q=text))["items"])
    # the longest run of words first, then the very name, its beginning, a word of
    # it, a piece of it; one tag however it is written, as it is written most often
    assert told("blue ha") == [("blue hair", 3, 2), ("hat", 1, 1)]
    assert told("fox") == [("Fox", 2, 1), ("foxglove", 1, 1)]
    assert told("ai") == [("blue hair", 3, 1)] and told("BLUE_h") == [("blue hair", 3, 1)]
    assert told("л") == [("Лис", 1, 1)] and told("3") == []  # &#39; is no tag
    # authors, by the nick and by the name; the same nick on two sites is two
    assert told("ku") == [("@kuro", 2, 1), ("@Kuro", 1, 1)] and told("nek") == [("@kuro", 2, 1)]
    assert told("#ku") == [] and told("@ar") == [("@artist", 1, 1)] and told("ar") == [
        ("art", 1, 1), ("ArtWork", 1, 1), ("cat ears", 1, 1), ("@artist", 1, 1)]
    assert told("ku", author="pixiv:kuro") == []
    # «#» alone: the most used; nothing typed, or a word just finished: nothing
    assert told("#")[0] == ("blue hair", 3, 1) and told("") == told("fox ") == told(" ") == []
    # those of what is shown: the filters and the other words count, before and after
    assert told("fo", site="twitter") == [("Fox", 1, 1)]
    assert told("b", site="twitter") == [] and told("fo", kind="video") == []
    assert told("cat fo") == [] and told("#cat_ears b") == told("b", " #cat_ears") == [("blue hair", 1, 1)]
    assert told("#fox fo") == []  # it is there already
    # «#tag» in the search: that very tag once something follows, or its beginning
    assert found("#fox ") == found("#FOX kuro") == ["px:1:1", "tw:4:1"]
    assert found("#fox") == ["px:1:1", "px:3:1", "tw:4:1"] and found("#blue_hair ") == found("#Blue_hai")
    assert found("#art ") == ["tw:4:1"] and found("#art") == found("art") == ["tw:4:1", "tw:5:1"]
    assert found("#nothing ") == [] and found("#") == found("# ") == found("") and len(found("")) == 5
    # the user's own tags; the trash has its own
    app.api_note({"keys": ["px:3:1"], "tags": ["Моё любимое"]})
    assert told("люб") == [("Моё любимое", 1, 1)] and found("#моё_любимое ") == ["px:3:1"]
    app.api_delete({"keys": ["px:3:1"]})
    assert told("люб") == [] and told("люб", coll="trash") == [("Моё любимое", 1, 1)]
    assert found("#foxglove ", coll="trash") == ["px:3:1"] and told("fox")[0][1] == 2
    # whatever is told is there, and as many files as told
    rnd = random.Random(5)
    words = "Red fox blue_hair blue Hair hairy лис лиса Лисий хвост fox_girl 狐 狐耳 a ab".split()
    tag = lambda: rnd.choice([rnd.choice(words), " ".join(rnd.sample(words, 2)), "_".join(rnd.sample(words, 2))])
    for n in range(160):
        put(f"tw:{100 + n}:1", rnd.choice(["fox", "Ab", "лис", "red_ab"]), [tag() for _ in range(rnd.randrange(5))],
            " ".join(rnd.choice(["", "#"]) + rnd.choice(words) for _ in range(3)),
            name=rnd.choice(["", "Red Fox"]), site=rnd.choice(["twitter", "bluesky"]), kind=rnd.choice(["image", "gif"]))
    picked = 0
    for _ in range(120):
        before = [rnd.choice(["", "#"]) + rnd.choice(words).lower() for _ in range(rnd.randrange(3))]
        last = rnd.choice(["", "#", "@"]) + rnd.choice(words)[:rnd.randrange(1, 4)]
        look = rnd.choice([{}, {"site": "bluesky"}, {"kind": "gif"}])
        typed = " ".join([*before, last])
        for h in app.api_suggest(dict(look, typed=typed))["hints"]:
            left = typed.split()[:-h["words"]]
            q = dict(look, q=" ".join([*left, "#" + "_".join(h["tag"].split()), ""])) if "tag" in h \
                else dict(look, q=" ".join([*left, ""]), author=f"{h['site']}:{h['author']}")
            files, picked = app.api_items(q)["files"], picked + 1
            assert files == h["n"] > 0, (typed, h, files)
    assert picked > 200, picked
    # many of both: tags first, but not only tags
    assert len(app.api_suggest({"typed": "a"})["hints"]) <= app.HINTS
    # nothing worked out from a vault outlives its lock
    assert "tags" in app._cache and "suggest" in app._cache
    app.api_lock(None)
    assert app._cache == {}
    raises(Locked, app.api_suggest, {"typed": "fox"})


@test
def gallery_tiles_know_their_shape():
    """The look of the tiles is remembered; a video from the computer, whose
    size nobody said, is laid out by its preview."""
    app = new_app("shapes")
    s = app.public_settings()
    assert (s["tile_view"], s["tile_size"]) == ("squares", 180)
    s = app.api_settings({"tile_view": "whole", "tile_size": 260})["settings"]
    assert (s["tile_view"], s["tile_size"]) == ("whole", 260)
    for bad in ({"tile_view": "rows"}, {"tile_view": None}, {"tile_size": 99},
                {"tile_size": 441}, {"tile_size": "200"}, {"tile_size": True}):
        raises(ApiError, app.api_settings, bad)
    app.api_lock(None)
    app.api_unlock({"password": PW})
    assert app.public_settings()["tile_view"] == "whole"
    if media.ffmpeg():
        app.start()
        folder = os.path.join(tmp, "shapes", "in")
        os.makedirs(folder)
        for name in ("h264.mp4", "vp9.webm"):
            shutil.copy(os.path.join(MEDIA, name), folder)
        Image.new("RGB", (300, 200)).save(os.path.join(folder, "a.png"))
        run_import(app, [folder])
        got = {i["filename"]: i for i in app.api_items({})["items"]}
        for name in ("h264.mp4", "vp9.webm"):
            assert not got[name].get("w") and abs(got[name]["r"] - 4 / 3) < .02, got[name]
        assert "r" not in got["a.png"] and (got["a.png"]["w"], got["a.png"]["h"]) == (300, 200)
        # its preview is damaged: the tile is a square, the page still comes
        blob = next(i for i in app.vault.items() if i["filename"] == "h264.mp4")["thumb"]
        with open(app.vault.blob_path(blob), "r+b") as f:
            f.seek(40)
            f.write(b"damage")
        app.forget_views()
        got = {i["filename"]: i for i in app.api_items({})["items"]}
        assert "r" not in got["h264.mp4"] and got["vp9.webm"]["r"]
    app.shutdown()


@test
def previews_come_in_bundles():
    """/thumbs: each preview after its length, in the order asked for; what
    isn't there or is damaged has none, and never spoils the others."""
    app = new_app("thumbs")
    app.start()
    v, usual = app.vault, sys.getswitchinterval()
    datas = [os.urandom(n) for n in (30_000, 1, 300_000, crypto.CHUNK + 9, 40_000)]
    ids = [v.put_bytes(d) for d in datas]
    damaged = v.put_bytes(b"d" * 500)
    flip_byte(v.blob_path(damaged))

    def ask(names):
        code, body = http(app, "/thumbs?ids=" + ",".join(names))
        out, at = [], 0
        while code == 200 and at < len(body):
            n = int.from_bytes(body[at:at + 4], "big")
            out.append(body[at + 4:at + 4 + n])
            at += 4 + n
        return out if code == 200 else code
    names = [ids[4], "0" * 32, ids[0], damaged, ids[2], "..%2F..%2Fvault.json", ids[3], "",
             ids[1], ids[0]]
    want = [datas[4], b"", datas[0], b"", datas[2], b"", datas[3], b"", datas[1], datas[0]]
    slow, most = previews.Thumbs.SLOW, previews.Thumbs.MOST
    try:
        for previews.Thumbs.SLOW in (100, 0):  # one after another; side by side
            assert ask(names) == want, previews.Thumbs.SLOW
            assert sys.getswitchinterval() == usual
        assert ask([ids[1]] * most) == [datas[1]] * most
        assert ask([ids[1]] * (most + 1)) == 400
        assert ask([]) == [b""]
        assert http(app, "/thumbs?ids=" + ids[1], token=False)[0] == 403
        # in a hurry as long as anybody reads, then as before
        with app.thumbs._hurry():
            with app.thumbs._hurry():
                assert sys.getswitchinterval() < .001
            assert sys.getswitchinterval() < .001
        assert sys.getswitchinterval() == usual
        # half of the files are under the new key already
        v.next_master = crypto.new_master()
        crypto.write_bytes(v.next_master, v.blob_path(ids[0]), datas[0])
        assert ask(names) == want
        v.next_master = None
        for previews.Thumbs.SLOW in (100, 0):
            app.api_lock(None)
            assert ask(names) == 401
            assert sys.getswitchinterval() == usual
            app.api_unlock({"password": PW})
    finally:
        previews.Thumbs.SLOW = slow
    app.shutdown()


@test
def sharper_previews_for_big_tiles():
    """/view: made from the file, never larger than it, kept in memory only
    while the vault is open."""
    app = new_app("views")
    app.start()
    folder = os.path.join(tmp, "views", "in")
    os.makedirs(folder)
    Image.effect_noise((2400, 1350), 60).convert("RGB").save(
        os.path.join(folder, "big.jpg"))
    Image.new("RGB", (300, 200), (1, 99, 199)).save(os.path.join(folder, "small.png"))
    with open(os.path.join(folder, "damaged.png"), "wb") as f:
        f.write(b"\x89PNG not really")
    if media.ffmpeg():
        shutil.copy(os.path.join(MEDIA, "h264.mp4"), folder)
    run_import(app, [folder])
    items = {i["filename"]: i for i in app.vault.items()}

    def view(name, p, blob=None):
        code, body = http(app, f"/view/{blob or items[name]['blob']}?p={p}")
        return code, Image.open(io.BytesIO(body), formats=("JPEG",)).size \
            if code == 200 else None
    for p, px in previews.Views.PX.items():
        code, (w, h) = view("big.jpg", p)
        assert code == 200 and px * .97 < w * h < px * 1.01, (p, w, h)
        assert abs(w / h - 2400 / 1350) < .01
        assert view("small.png", p) == (200, (300, 200))  # there is no more in it
        assert view("damaged.png", p)[0] == 404
        assert view("", p, "0" * 32)[0] == 404 and view("", p, "../vault.json")[0] == 404
    assert view("big.jpg", "3")[0] == 404 and view("big.jpg", "")[0] == 404
    if media.ffmpeg():
        assert view("h264.mp4", "1") == (200, (160, 120))
    # made once, then from memory; the oldest go when there are too many
    views, made = app.views, []
    assert views.kept and views.bytes == sum(map(len, views.kept.values()))
    get = lambda n: views.get(n, "image", lambda: made.append(n) or b"x" * 1000)
    get("a"), get("a")
    assert made == ["a"]
    real = previews.Views.KEEP
    try:
        previews.Views.KEEP = 2500
        get("b"), get("a"), get("c")
        assert list(views.kept) == ["a", "c"] and views.bytes == 2000, views.kept.keys()
    finally:
        previews.Views.KEEP = real
    # locked: nothing is kept, not even one that was being made meanwhile
    views.get("late", "image", lambda: app.api_lock(None) and b"secret")
    assert not views.kept and not views.bytes and not app._shapes
    assert view("big.jpg", "1")[0] == 401
    app.shutdown()


@test
def remembered_answers_follow_every_change():
    """Counts and a gallery's sorted list are worked out once per change of
    the vault (App._cached, Vault.rev): every kind of change shows at once,
    and nothing of one vault shows in another."""
    app = new_app("cache")
    try:
        v = app.vault
        fake_items(v, [("px:1:1", "pixiv", "alice", "a1", "likes", "2026-01-01"),
                       ("px:1:2", "pixiv", "alice", "a1", "likes", "2026-01-01"),
                       ("tw:2:1", "twitter", "bob", "a2", "likes", "2026-01-02")])
        keys = lambda **q: [e["key"] for e in app.api_items(q)["items"]]  # noqa: E731
        assert app.api_items({})["total"] == 2  # the Pixiv post is one album
        # «Выбрать все»: each file of it, however far the page has come
        assert sorted(app.api_items({"keys": "1", "limit": "1"})["keys"]) == ["px:1:1", "px:1:2", "tw:2:1"]
        assert app.api_items({"keys": "1", "account": "a2"}) == {"keys": ["tw:2:1"]}
        assert app.api_state(None)["stats"]["total"] == 3
        fake_items(v, [("tw:3:1", "twitter", "carol", "a2", "likes", "2026-01-03")])
        assert app.api_items({})["total"] == 3
        assert app.api_state(None)["stats"]["total"] == 4
        app.api_fav({"keys": ["tw:2:1"], "on": True})
        assert keys(coll="fav") == ["tw:2:1"]
        assert app.api_state(None)["stats"]["fav"] == 1
        cid = app.api_collections({"action": "create", "name": "C"})["id"]
        app.api_collections({"action": "add", "id": cid, "keys": ["tw:3:1"]})
        assert keys(coll=cid) == ["tw:3:1"]
        app.api_album({"post": "px:1", "split": True})
        assert app.api_items({})["total"] == 4
        app.api_note({"keys": ["tw:3:1"], "tags": ["blue"]})
        assert keys(q="blue") == ["tw:3:1"]
        assert "blue" in app.api_items({})["my_tags"]
        app.api_delete({"keys": ["tw:3:1"]})
        assert keys(q="blue") == [] and keys(coll="trash") == ["tw:3:1"]
        assert app.api_state(None)["trash"]["count"] == 1
        app.api_trash({"action": "restore", "keys": ["tw:3:1"]})
        assert keys(q="blue") == ["tw:3:1"]
        assert app.api_state(None)["trash"]["count"] == 0
        # the next pages of one look come from what was worked out
        assert [e["key"] for e in app.api_items({"limit": "2"})["items"]] + \
            [e["key"] for e in app.api_items({"limit": "2", "offset": "2"})["items"]] \
            == keys()
        # a vault opened after another: its own numbers only
        app.api_lock({})
        app.api_create({"password": PW2})
        assert app.api_items({})["total"] == 0
        assert app.api_state(None)["stats"]["total"] == 0
    finally:
        app.shutdown()
