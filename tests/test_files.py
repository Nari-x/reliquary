"""What is done with the files: import, trash, collections, the player,
export."""
import csv
import io
import json
import os
import zipfile

from PIL import Image

from common import PW, blob_files, fake_items, flip_byte, make_folder, new_app, raises, run_import, test, tmp
from reliquary import clip
from reliquary.api.export import _list_separator
from reliquary.api.files import MAX_PLACES
from reliquary.server import ApiError


@test
def import_from_the_computer():
    app = new_app("import")
    src = make_folder("src1")
    st = run_import(app, [src])
    assert (st["new"], st["failed"], st["job"]) == (3, 0, "files"), st["log"]
    items = {i["filename"]: i for i in app.vault.items()}
    assert items["anim.gif"]["kind"] == "gif" and items["red.png"]["kind"] == "image"
    assert items["red.png"]["w"] == 64 and items["red.png"]["thumb"]
    colls = {c["name"]: len(c["keys"]) for c in app.vault.collections().values()}
    assert colls == {"Арт": 1, "Арт / Кошки": 2}, colls
    st = run_import(app, [src])                       # nothing twice...
    assert st["new"] == 0 and len(app.vault.items()) == 3
    # ...and it says so, by name in the log and in numbers for the toast
    assert st["result"] == {"job": "import", "new": 0, "had": 3, "back": 0}, st["result"]
    assert any(l["text"] == "Уже в сейфе: red.png" for l in st["log"]), st["log"]
    # a file waiting in the trash comes back, with its collections
    cat = next(i for i in app.vault.items() if i["filename"] == "кот.jpg")
    app.api_delete({"keys": [cat["key"]]})
    st = run_import(app, [src])
    assert st["result"] == {"job": "import", "new": 0, "had": 2, "back": 1}, st["result"]
    assert app.vault.has(cat["key"]) and not app.vault.trash_items()
    assert any(cat["key"] in c["keys"] for c in app.vault.collections().values())
    assert os.path.isfile(os.path.join(src, "red.png"))  # originals stay
    exc = raises(ApiError, app.api_import, {"paths": [app.vault.root]})
    assert "сейфа" in str(exc)
    with app.vault.open_blob(items["red.png"]["blob"]) as r:   # really decrypts
        assert r.read_all() == open(os.path.join(src, "red.png"), "rb").read()


@test
def originals_are_deleted_only_when_safe():
    app = new_app("delete")
    src = make_folder("src2")
    run_import(app, [src])
    # the vault lost one file's blob: its original must not be deleted, it
    # has to be imported again
    lost = next(i for i in app.vault.items() if i["filename"] == "red.png")
    os.remove(app.vault.blob_path(lost["blob"]))
    st = run_import(app, [src], delete=True)
    assert st["new"] == 1, st["log"]
    left = sorted(f for _, _, fs in os.walk(src) for f in fs)
    assert left == ["notes.txt"], left
    again = next(i for i in app.vault.items() if i["filename"] == "red.png")
    assert os.path.isfile(app.vault.blob_path(again["blob"]))


@test
def deleted_files_wait_in_the_trash():
    app = new_app("trash")
    src = make_folder("src-trash")
    run_import(app, [src])
    v = app.vault
    red = next(i for i in v.items() if i["filename"] == "red.png")
    cid = next(c for c, x in v.collections().items() if red["key"] in x["keys"])
    app.api_delete({"keys": [red["key"]]})
    assert len(v.items()) == 2 and v.known(red["key"]) and not v.has(red["key"])
    assert os.path.isfile(v.blob_path(red["blob"]))          # still on the disk
    assert red["key"] not in v.collections()[cid]["keys"]
    assert app.api_state(None)["trash"]["count"] == 1
    page = app.api_items({"coll": "trash"})
    assert page["total"] == 1 and page["items"][0]["trashed"]
    app.api_trash({"action": "restore", "keys": [red["key"]]})
    assert v.has(red["key"]) and red["key"] in v.collections()[cid]["keys"]
    # for good: the file goes, and a sync won't bring it back
    app.api_delete({"keys": [red["key"]]})
    app.api_trash({"action": "purge", "keys": [red["key"]]})
    assert not os.path.isfile(v.blob_path(red["blob"])) and v.known(red["key"])
    # an old trash empties itself at the next unlock; a fresh one stays
    cat, anim = sorted(v.items(), key=lambda i: i["filename"] == "anim.gif")
    app.api_delete({"keys": [cat["key"], anim["key"]]})
    v.index["trash"][cat["key"]]["at"] -= 31 * 86400
    v.save_index(force=True)
    app.api_lock(None)
    app.api_unlock({"password": PW})
    assert list(app.vault.index["trash"]) == [anim["key"]]
    assert not os.path.isfile(app.vault.blob_path(cat["blob"]))
    assert os.path.isfile(app.vault.blob_path(anim["blob"]))   # unlock's cleanup kept it
    # the same file imported again while its old copy is in the trash: the
    # old copy comes back, nothing is written twice
    st = run_import(app, [os.path.join(src, "Кошки", "anim.gif")])
    assert st["new"] == 0 and st["result"]["back"] == 1, st["result"]
    assert not app.vault.index["trash"] and len(app.vault.items()) == 1
    assert len(blob_files(app.vault.root)) == 2               # the file and its preview
    # a link brings a trashed post anew: add_item replaces the trashed copy
    app.api_delete({"keys": [anim["key"]]})
    fresh = dict(app.vault.index["trash"][anim["key"]]["item"], blob="0" * 32)
    app.vault.add_item(fresh)
    assert not app.vault.index["trash"] and app.vault.has(anim["key"])


@test
def deleted_for_good_can_be_allowed_again():
    """«Разрешить скачать снова»: the marks of files deleted for good go,
    and the sites they came from get a whole walk next time."""
    app = new_app("unblock")
    try:
        v = app.vault
        fake_items(v, [("px:1:1", "pixiv", "a", "a1", "likes", "2026-01-01"),
                       ("tw:2:1", "twitter", "b", "a2", "likes", "2026-01-02"),
                       ("tw:3:1", "twitter", "c", "a2", "likes", "2026-01-03")])
        v.mark_synced(["pixiv:a1:likes:image", "twitter:a2:likes:image",
                       "bluesky:a3:likes:image"])
        app.api_delete({"keys": ["px:1:1", "tw:2:1"]})
        app.api_trash({"action": "empty"})
        assert app.api_state(None)["trash"]["blocked"] == {"Pixiv": 1, "X": 1}
        assert v.known("px:1:1") and not v.has("px:1:1")
        app.syncer.state.running = True
        raises(ApiError, app.api_trash, {"action": "unblock"})
        app.syncer.state.running = False
        assert app.api_trash({"action": "unblock"})["done"] == 2
        assert not v.known("px:1:1") and not v.known("tw:2:1")
        assert app.api_state(None)["trash"]["blocked"] == {}
        # those two sites walk their whole history again; the others don't
        assert not v.is_synced("pixiv:a1:likes:image")
        assert not v.is_synced("twitter:a2:likes:image")
        assert v.is_synced("bluesky:a3:likes:image")
        assert v.has("tw:3:1")  # files still in the vault are untouched
        assert app.api_trash({"action": "unblock"})["done"] == 0
    finally:
        app.syncer.state.running = False
        app.shutdown()


@test
def albums_split_on_every_site():
    app = new_app("album")
    for key in ("bs:3mzhhvhj-fw_k22:1", "bs:3mzhhvhj-fw_k22:2", "tw:55:1"):
        app.vault.add_item({"key": key, "site": "bluesky", "kind": "image", "num": 1,
                            "blob": "0" * 32, "order": 1})
    app.api_album({"post": "bs:3mzhhvhj-fw_k22", "split": True})
    assert "bs:3mzhhvhj-fw_k22" in app.vault.split_posts()
    app.api_album({"post": "bs:3mzhhvhj-fw_k22", "split": False})
    raises(ApiError, app.api_album, {"post": "bs:nothing-like-it", "split": True})
    raises(ApiError, app.api_album, {"post": "../etc", "split": True})


@test
def collections_merge_and_the_page_remembers_where_it_was():
    app = new_app("merge")
    fake_items(app.vault, [(f"tw:{n}:1", "twitter", "a", "a1", "likes", None)
                           for n in range(1, 4)])
    coll = lambda **b: app.api_collections(b)
    a = coll(action="create", name="A")["id"]
    b = coll(action="create", name="B")["id"]
    coll(action="add", id=a, keys=["tw:1:1", "tw:2:1"])
    coll(action="add", id=b, keys=["tw:2:1", "tw:3:1"])
    coll(action="merge", id=b, **{"from": a})
    colls = app.vault.collections()
    assert list(colls) == [b] and colls[b]["keys"] == ["tw:2:1", "tw:3:1", "tw:1:1"]
    raises(ApiError, coll, action="merge", id=b, **{"from": b})
    raises(ApiError, coll, action="merge", id=b, **{"from": "nope"})
    # the tab and the collection, kept in the (encrypted) settings
    app.api_settings({"last_view": {"view": "history", "coll": b, "sync": "authors"}, "hover_play": False})
    app.api_lock(None); app.api_unlock({"password": PW})
    s = app.public_settings()
    assert s["last_view"] == {"view": "history", "coll": b, "sync": "authors"} and s["hover_play"] is False
    for bad in ({"view": "nope", "coll": "all"}, {"view": "gallery", "coll": "<x>"}, "gallery",
                {"view": "gallery", "coll": "all", "sync": "<x>"}):
        raises(ApiError, app.api_settings, {"last_view": bad})


@test
def player_keeps_its_sound():
    """The viewer's player opens with the volume and speed it was left at,
    a long video where it was left."""
    app = new_app("volume")
    s = app.api_settings({"video_volume": 0.35, "video_muted": True})["settings"]
    assert s["video_volume"] == 0.35 and s["video_muted"] is True
    app.api_lock(None)
    app.api_unlock({"password": PW})
    s = app.public_settings()
    assert s["video_volume"] == 0.35 and s["video_muted"] is True
    for bad in ({"video_volume": 1.5}, {"video_volume": -0.1}, {"video_volume": True},
                {"video_volume": "0.5"}, {"video_muted": 1}, {"video_rate": 3},
                {"video_rate": 0.1}, {"video_rate": "2"}):
        raises(ApiError, app.api_settings, bad)
    assert app.api_settings({"video_rate": 1.5})["settings"]["video_rate"] == 1.5
    # a long video's place: kept per file, forgotten at 0, only real files,
    # only the newest few hundred
    fake_items(app.vault, [(f"yt:{n}:1", "youtube", "a", "a1", "likes", None)
                           for n in range(MAX_PLACES + 5)])
    app.api_video_pos({"key": "yt:0:1", "pos": 754.6})
    assert app.public_settings()["video_pos"] == {"yt:0:1": 754}
    app.api_video_pos({"key": "yt:0:1", "pos": 0})
    assert app.public_settings()["video_pos"] == {}
    for bad in ({"key": "yt:nope:1", "pos": 10}, {"key": "yt:1:1", "pos": -1},
                {"key": "yt:1:1", "pos": True}, {"key": ["yt:1:1"], "pos": 10}):
        raises(ApiError, app.api_video_pos, bad)
    for n in range(MAX_PLACES + 5):
        app.api_video_pos({"key": f"yt:{n}:1", "pos": 100 + n})
    places = app.public_settings()["video_pos"]
    assert len(places) == MAX_PLACES and "yt:0:1" not in places \
        and places[f"yt:{MAX_PLACES + 4}:1"] == MAX_PLACES + 104


@test
def pictures_copy_without_touching_the_disk():
    # the bitmap and the PNG come from memory; an animation gives its first frame
    png = io.BytesIO()
    Image.new("RGBA", (40, 30), (200, 10, 10, 128)).save(png, "PNG")
    dib, out, animated = clip.encode(png.getvalue())
    assert not animated and int.from_bytes(dib[4:8], "little") == 40
    assert Image.open(io.BytesIO(out)).getpixel((0, 0)) == (200, 10, 10, 128)
    gif = io.BytesIO()
    frames = [Image.new("RGB", (8, 8), c) for c in ((255, 0, 0), (0, 0, 255))]
    frames[0].save(gif, "GIF", save_all=True, append_images=frames[1:])
    assert clip.encode(gif.getvalue())[2] is True
    assert "прочитать" in str(raises(clip.ClipError, clip.encode, b"not a picture"))
    # the API copies what the vault holds; videos and missing keys are refused
    app = new_app("copy")
    run_import(app, [make_folder("src-copy")])
    red = next(i for i in app.vault.items() if i["filename"] == "red.png")
    got = []
    real, clip.copy_picture = clip.copy_picture, lambda data: got.append(data) or False
    try:
        assert app.api_copy({"key": red["key"]}) == {"ok": True, "frame": False}
        app.vault.update_items([red["key"]], kind="video")
        assert "Видео" in str(raises(ApiError, app.api_copy, {"key": red["key"]}))
        raises(ApiError, app.api_copy, {"key": "lc:nope:1"})
        raises(ApiError, app.api_copy, {"key": ["list"]})
    finally:
        clip.copy_picture = real
    src = os.path.join(tmp, "src-copy", "Арт", "red.png")
    assert got == [open(src, "rb").read()]


@test
def space_and_archive_export():
    """История → «Место»; a collection or a choice as one .zip with
    info.json / info.csv."""
    app = new_app("space")
    try:
        v = app.vault
        rows = [("px:1:1", "pixiv", "alice", "a1", "likes", "2026-01-01"),
                ("px:2:1", "pixiv", "alice", "a1", "likes", "2026-01-02"),
                ("tw:3:1", "twitter", "bob", "a2", "likes", "2026-01-03")]
        fake_items(v, rows)
        for n, (key, *_rest) in enumerate(rows):
            v.update_items([key], blob=v.put_bytes(b"picture %d" % n),
                           size=100 * (n + 1) ** 2, ext="jpg",
                           url=f"https://example.com/{n}")
        v.update_items(["tw:3:1"], text="=HYPERLINK(\"x\")", my_tags=["mine"],
                       author_name="\t@SUM(1)", tags=["+1", "b"], note="a;=1+1", date="-1+1")
        sp = app.api_space({})
        assert sp["sites"]["pixiv"] == {"n": 2, "bytes": 500}
        assert sp["authors"][0]["id"] == "bob" and sp["author_count"] == 2
        assert sp["kinds"]["image"]["n"] == 3
        export = os.path.join(tmp, "space-export")
        v.update_settings({"export_dir": export})
        cid = app.api_collections({"action": "create", "name": "Best"})["id"]
        v.edit_collection("add", cid, keys=["px:1:1", "tw:3:1"])
        r = app.api_export({"coll": cid})
        assert r["done"] == 2 and not r["failed"], r
        path = os.path.join(export, r["file"])
        assert r["file"].startswith("Best ") and r["file"].endswith(".zip")
        assert not [f for f in os.listdir(export) if f.endswith(".part")]
        with zipfile.ZipFile(path) as zf:
            names = set(zf.namelist())
            assert {"info.json", "info.csv"} <= names, names
            info = json.loads(zf.read("info.json"))
            files = {row["file"]: row for row in info}
            assert len(files) == 2 and all(f in names for f in files)
            bob = next(row for row in info if row["author"] == "bob")
            assert zf.read(bob["file"]) == b"picture 2"
            assert bob["my_tags"] == ["mine"] and bob["url"]
            # no cell is a formula to a spreadsheet, and the columns part
            # where this Windows parts them: Excel looks for nothing else
            mark = _list_separator()
            assert mark in ",;\t|"
            table = list(csv.DictReader(io.StringIO(
                zf.read("info.csv").decode("utf-8-sig"), newline=""), delimiter=mark))
            row = next(t for t in table if t["author"] == "bob")
            assert row["text"].startswith("'=") and row["author_name"].startswith("'\t@"), row
            assert row["tags"] == "'+1, b" and row["date"] == "'-1+1" and row["note"] == "a;=1+1"
        # a choice, same name: a second archive beside the first
        r2 = app.api_export({"keys": ["px:2:1"], "zip": True, "title": "Best"})
        assert r2["done"] == 1 and r2["file"] != r["file"]
    finally:
        app.shutdown()


@test
def a_damaged_file_goes_out_neither_whole_nor_half():
    app = new_app("halves")
    v, out = app.vault, os.path.join(tmp, "halves-out")
    v.update_settings({"export_dir": out})
    keys, data = ["px:1:1", "px:2:1"], os.urandom(5 << 19)  # two and a half of the pieces it is kept in
    fake_items(v, [(key, "pixiv", "alice", "a1", "likes", "2026-01-01") for key in keys])
    for key in keys:
        v.update_items([key], blob=v.put_bytes(data), size=len(data), ext="jpg", post_id=key[3])
    assert app.api_export({"keys": keys})["done"] == 2
    flip_byte(v.blob_path(v.item(keys[0])["blob"]), at=1 << 30)  # its last byte
    r = app.api_export({"keys": keys})
    folder = os.path.join(out, "pixiv", "alice")
    assert r["done"] == 1 and len(r["failed"]) == 1, r
    assert sorted(os.listdir(folder)) == ["1_1.jpg", "2_1.jpg"]  # the good one from before stays
    assert open(os.path.join(folder, "1_1.jpg"), "rb").read() == data
    r = app.api_export({"keys": keys, "zip": True})
    assert r["done"] == 1 and len(r["failed"]) == 1, r
    with zipfile.ZipFile(os.path.join(out, r["file"])) as zf:
        assert sorted(zf.namelist()) == ["info.csv", "info.json", "pixiv/alice/2_1.jpg"]
        assert zf.read("pixiv/alice/2_1.jpg") == data
    # an archive that breaks off leaves nothing
    before = os.listdir(out)
    app._info = lambda *a: 1 / 0
    raises(ZeroDivisionError, app.api_export, {"keys": keys, "zip": True})
    assert os.listdir(out) == before
