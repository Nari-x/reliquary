"""Pictures and videos: what Pillow opens, what ffmpeg is asked for."""
import glob
import importlib.util
import io
import os
import shutil
import subprocess
import sys
import threading
from http.client import HTTPConnection
from types import SimpleNamespace as NS
from unittest.mock import patch

import requests
from PIL import EpsImagePlugin, Image

from common import MEDIA, ROOT, a_server, http, needs, new_app, raises, run_import, test, tmp, until
from reliquary import clip, media, relay, ytdl
from reliquary.sites import SITES

KINDS = ["h264.mp4", "hevc.mov", "vp8.webm", "vp9.webm", "av1.mp4", "mpeg4.mp4"]


@test
def only_known_picture_formats_are_opened():
    """Pillow starts Ghostscript on an EPS, whatever the file is called."""
    eps = (b"%!PS-Adobe-3.0 EPSF-3.0\n%%BoundingBox: 0 0 20 20\n%%EndComments\n"
           b"0 0 20 20 rectfill\nshowpage\n%%EOF\n")
    started = []
    real = (subprocess.check_call, subprocess.Popen, EpsImagePlugin.gs_binary)
    try:
        EpsImagePlugin.gs_binary = "gs"
        subprocess.check_call = lambda *a, **k: started.append(a)
        subprocess.Popen = lambda *a, **k: started.append(a)
        for read in (media.image_thumb, clip.encode):
            raises(Exception, read, eps)
        assert not media.is_animated(eps) and not started, started
    finally:
        subprocess.check_call, subprocess.Popen, EpsImagePlugin.gs_binary = real
    for fmt in ("JPEG", "PNG", "GIF", "WEBP", "AVIF", "BMP"):
        buf = io.BytesIO()
        Image.new("RGB", (30, 20), (9, 99, 199)).save(buf, fmt)
        assert media.image_thumb(buf.getvalue())[1:] == (30, 20), fmt
    raises(ValueError, media.ugoira_to_mp4, [eps], [100])
    # Python code calling Image.open by itself would go around the list (and
    # os.replace on its own is refused while the file is read: patiently())
    for path in glob.glob(os.path.join(ROOT, "reliquary", "**", "*.py"), recursive=True):
        with open(path, encoding="utf-8") as f:
            for line in f:
                assert "Image.open(" not in line or "formats=" in line, (path, line)
                assert "os.replace(" not in line, (path, line)


def phone_photo(note, size=(1200, 800)):
    """A picture stored with a red band on top and an EXIF note to turn it."""
    im = Image.new("RGB", size, (30, 90, 60))
    im.paste((255, 0, 0), (0, 0, size[0], size[1] // 4))
    exif, buf = Image.Exif(), io.BytesIO()
    exif[0x0112] = note
    im.save(buf, "JPEG", quality=95, exif=exif)
    return buf.getvalue()


def red_side(jpeg):
    im = Image.open(io.BytesIO(jpeg), formats=("JPEG",))
    w, h = im.size
    return im.size, [side for side, at in (
        ("top", (w // 2, 5)), ("bottom", (w // 2, h - 6)), ("left", (5, h // 2)),
        ("right", (w - 6, h // 2))) if im.getpixel(at)[0] > 200]


@test
def phone_photos_stand_upright():
    """Stored on its side with a note how to turn it: the preview, its size
    and the sharper one are all of the picture as the viewer shows it."""
    side = {1: "top", 2: "top", 3: "bottom", 4: "bottom", 5: "left", 6: "right",
            7: "right", 8: "left", 99: "top"}  # 99: a damaged note
    for note, where in side.items():
        data = phone_photo(note)
        turned = note in (5, 6, 7, 8)
        for px, size in ((None, (420, 630) if turned else (420, 280)),
                         (450_000, (548, 822) if turned else (822, 548))):
            thumb, w, h = media.image_thumb(data, px)
            assert (w, h) == ((800, 1200) if turned else (1200, 800)), (note, w, h)
            assert red_side(thumb) == (size, [where]), (note, px, red_side(thumb))
    # as an import: the file itself stays as it was
    app = new_app("phone")
    folder = os.path.join(tmp, "phone", "Фото")
    os.makedirs(folder)
    with open(os.path.join(folder, "IMG_1.jpg"), "wb") as f:
        f.write(phone_photo(6))
    st = run_import(app, [folder])
    item = app.vault.items()[0]
    assert (item["w"], item["h"]) == (800, 1200), st["log"]
    with app.vault.open_blob(item["blob"]) as r:
        assert r.read_all() == phone_photo(6)
    # one imported before that: made again, the size with it
    app.vault.update_items([item["key"]], w=1200, h=800)
    assert app._rethumb(item["key"])
    item = app.vault.items()[0]
    assert (item["w"], item["h"]) == (800, 1200)
    with app.vault.open_blob(item["thumb"]) as r:
        assert red_side(r.read_all()) == ((420, 630), ["right"])
    app.shutdown()


@test
def video_gets_a_preview_and_ffmpeg_is_fenced_in():
    needs(media.ffmpeg(), "ffmpeg")
    app = new_app("video")
    app.start()
    folder = os.path.join(tmp, "vid", "Видео")
    os.makedirs(folder)
    shutil.copy(os.path.join(MEDIA, "silent.mp4"), os.path.join(folder, "clip.mp4"))
    # a playlist dressed up as a video: stored, but ffmpeg must not follow it
    open(os.path.join(folder, "trap.mp4"), "w").write(
        "#EXTM3U\n#EXT-X-TARGETDURATION:5\n#EXTINF:5,\nhttp://127.0.0.1:9/seg.ts\n#EXT-X-ENDLIST\n")
    st = run_import(app, [folder])
    items = {i["filename"]: i for i in app.vault.items()}
    assert items["clip.mp4"]["thumb"], st["log"]
    assert not items["trap.mp4"].get("thumb")
    # its length is kept with it (ffmpeg's word, through the same fence)
    assert abs(items["clip.mp4"]["duration"] - 2) < 0.2, items["clip.mp4"]
    assert items["trap.mp4"]["duration"] == 0
    # a video saved before lengths were kept: found once sorting by length
    with app.vault.lock_:
        app.vault.index["items"][items["clip.mp4"]["key"]].pop("duration")
        app.vault._dirty = True
    assert app.api_items({"sort": "length"})["lengths_left"] == 1
    app._lengths.join(30)
    assert app.api_items({"sort": "length"})["lengths_left"] == 0
    first = app.api_items({"sort": "length"})["items"][0]
    assert first["filename"] == "clip.mp4" and first["duration"] > 1.8
    app.shutdown()


@test
def ffmpeg_gets_one_file_not_the_key():
    """Every program of the user can read a command line. On ffmpeg's is the
    address of the one file it reads, good only meanwhile: with the access
    key there, the whole open vault could be read."""
    app = new_app("lent")
    app.start()
    ask = lambda path, **more: http(app, path, token=False, **more)
    one, two = (app.vault.put_bytes(text) for text in (b"one file", b"another"))
    with app.lend(one) as url:
        path = url.partition(f"127.0.0.1:{app.port}")[2]
        rid = path.rsplit("/", 1)[1]
        assert ask(path) == (200, b"one file") and app.token not in url
        for other in (f"/lent/{two}", f"/lent/{rid}x", "/lent/", f"/relay/{rid}",
                      f"/blob/{one}?t={rid}", f"/blob/{one}", f"/api/state?t={rid}"):
            assert ask(other)[0] == 403, other
        assert ask(path, headers={"Host": f"evil.example:{app.port}"})[0] == 403
        assert ask(path, body={})[0] == 403  # reading only
    assert ask(path)[0] == 403
    # the key itself is in an address once: when the window opens the page
    assert ask(f"/api/state?t={app.token}")[0] == 403
    conn = HTTPConnection("127.0.0.1", app.port, timeout=10)
    conn.request("GET", f"/?t={app.token}")
    answer = conn.getresponse()
    assert answer.status == 302 and app.token in answer.headers["Set-Cookie"]
    conn.close()
    if media.ffmpeg():
        lines, real = [], subprocess.Popen

        class Seen(real):
            def __init__(self, args, *a, **k):
                lines.append([str(part) for part in args])
                super().__init__(args, *a, **k)
        subprocess.Popen = Seen
        try:
            st = run_import(app, [os.path.join(MEDIA, "h264.mp4")])
        finally:
            subprocess.Popen = real
        given = [part for line in lines for part in line if "127.0.0.1" in part]
        # a preview and the length
        assert len(given) >= 2 and all("/lent/" in part for part in given), (lines, st["log"])
        assert not [line for line in lines if app.token in " ".join(line)]
        assert {ask(part.partition(str(app.port))[2])[0] for part in given} == {403}
    assert not app.lent
    app.shutdown()


@test
def ffmpeg_is_not_taken_from_the_current_folder():
    folder = os.path.join(tmp, "planted")
    os.makedirs(folder, exist_ok=True)
    name = "ffmpeg.exe" if sys.platform == "win32" else "ffmpeg"
    with open(os.path.join(folder, name), "wb") as f:
        f.write(b"MZ")
    if sys.platform != "win32":
        os.chmod(os.path.join(folder, name), 0o755)
    was_dir, was_path = os.getcwd(), os.environ.get("PATH", "")
    try:
        os.chdir(folder)
        os.environ["PATH"] = os.pathsep.join([".", "", "sub"])
        assert media.ffmpeg() is None
        os.environ["PATH"] = folder
        assert media.ffmpeg() == os.path.join(folder, name)
    finally:
        os.chdir(was_dir)
        os.environ["PATH"] = was_path


@test
def a_talkative_ffmpeg_does_not_hang_the_download():
    """A damaged video makes ffmpeg say something for every frame: with
    nobody listening its pipe got full, and both waited for ever."""
    real, code = media._command, 0
    media._command = lambda _: [sys.executable, "-c", f"""
import sys
for n in range(4000): print("no picture", n, "x" * 60, file=sys.stderr)
sys.stdout.buffer.write(b"video" * 100_000); sys.stdout.flush()
print("the last word", file=sys.stderr); sys.exit({code})"""]
    try:
        for code in (0, 3):
            got, box = bytearray(), []

            def pour():
                try:
                    box.append(media.pour([], got.extend, lambda: False))
                except media.FfmpegError as exc:
                    box.append(str(exc))
            worker = threading.Thread(target=pour, daemon=True)
            worker.start()
            worker.join(30)
            assert box and bytes(got) == b"video" * 100_000, (code, len(got))
            assert box[0] is None if code == 0 else box[0].strip().endswith("the last word"), box
        raises(InterruptedError, media.pour, [], got.extend, lambda: True)
    finally:
        media._command = real


@test
def every_kind_of_video():
    """What the sites hand out (and a phone's .mov): a preview, a length, a
    .gif of it; YouTube's separate picture and sound become one file, also
    out of pieces (tube: mp4 and bare AAC, both called .ts)."""
    needs(media.ffmpeg(), "ffmpeg")
    app = new_app("formats")
    app.start()
    folder = os.path.join(tmp, "formats", "in")
    os.makedirs(folder)
    names = list(KINDS)
    for name in names:
        shutil.copy(os.path.join(MEDIA, name), folder)
    client = ytdl.Client()
    with a_server(MEDIA) as port:
        for *parts, name in (("silent.mp4", "sound.m4a", "h264"), ("vp9.webm", "sound.webm", "vp9"),
                             ("av1.mp4", "sound.m4a", "av1"), ("tube/picture.m3u8", "tube/sound.m3u8", "pieces")):
            out = bytearray()
            assert client.stream({"requested_formats": [
                {"url": f"http://site.x.com:{port}/{n}", "protocol": n.split(".")[-1]} for n in parts]}, out.extend,
                lambda: False, relay=app) == "mp4"
            assert b"mp4a" in out or b"Opus" in out, name
            names.append(f"joined-{name}.mp4")
            with open(os.path.join(folder, names[-1]), "wb") as f:
                f.write(out)
    try:
        st = run_import(app, [folder])
        items = {i["filename"]: i for i in app.vault.items()}
        assert sorted(items) == sorted(names), st["log"]
        for name in names:
            item = items[name]
            assert item.get("thumb"), (name, st["log"])
            assert abs(item["duration"] - 2) < 0.3, (name, item["duration"])
            with app.vault.open_blob(item["thumb"]) as r:
                im = Image.open(io.BytesIO(r.read_all())).convert("RGB")
            # the test picture's colours, not a grey or green nothing
            assert im.width == 420 and all(hi - lo > 150 for lo, hi in im.getextrema()), \
                (name, im.size, im.getextrema())
            with app.lend(item["blob"]) as url:
                gif = media.video_to_gif(url)
            assert gif[:4] == b"GIF8" and media.is_animated(gif), name
    finally:
        app.shutdown()


@test
def the_build_tries_itself_on_videos():
    """tools/build.py hands these to the finished .exe, and it takes a path
    that is no file for a link: a new folder here would fail the release."""
    spec = importlib.util.spec_from_file_location("build_py", os.path.join(ROOT, "tools", "build.py"))
    build = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(build)
    got = build.samples()
    assert all(os.path.isfile(p) for p in got), got
    assert {os.path.basename(p) for p in got} == {*KINDS, "silent.mp4"}, got


@test
def site_videos_in_pieces():
    app = new_app("hls")
    # Pinterest / Fansly: a playlist with a plain file next to it -> the file
    seen, extr = [], NS(status=0)
    app.syncer._take = lambda ctx, meta, kind, size, fetch: fetch()
    app.syncer._plain = lambda meta, url, kw, extr: seen.append(
        (url, kw["extension"], list(kw.get("_fallback") or ())))
    ctx = {"site": SITES["fansly"], "source": "subscribed", "acc": "a",
           "kinds": ("image", "video")}
    kw = {"id": "1", "num": 1, "account": {"username": "m"}, "file": {"type": "video"},
          "extension": "mpd", "_ytdl_manifest": "dash",
          "_fallback": ("https://cdn3.fansly.com/1/orig.mp4?x=1", "https://b/2.mov")}
    app.syncer._file(ctx, "ytdl:https://cdn3.fansly.com/1/manifest.mpd", kw, extr)
    assert seen == [("https://cdn3.fansly.com/1/orig.mp4?x=1", "mp4",
                     ["https://b/2.mov"])], seen
    # the same file handed out twice in one post is taken once
    ctx["site"] = SITES["patreon"]
    pic = {"id": 5, "creator": {"vanity": "m"}, "type": "image", "extension": ""}
    for num in (1, 2, 3):
        app.syncer._file(ctx, "https://www.patreon.com/media-u/v3/1", dict(pic, num=num), extr)
    app.syncer._file(ctx, "https://www.patreon.com/media-u/v3/2", dict(pic, num=4), extr)
    app.syncer._release(ctx)  # Patreon's files wait for the post's end
    assert [s[0] for s in seen[1:]] == ["https://www.patreon.com/media-u/v3/1",
                                        "https://www.patreon.com/media-u/v3/2"], seen
    needs(media.ffmpeg(), "ffmpeg")
    # one HLS stream (no plain file): ffmpeg puts the pieces together
    # through the app's relay, and the vault gets a video, not the playlist
    folder = os.path.join(MEDIA, "hls")

    app.start()
    with a_server(folder) as port:
        client = ytdl.Client()
        info = client.resolve(f"http://site.x.com:{port}/index.m3u8")
        assert str(info.get("protocol")).startswith("m3u8"), info.get("protocol")
        out = bytearray()
        assert client.stream(info, out.extend, lambda: False, relay=app) == "mp4"
        assert out[4:8] == b"ftyp" and b"moof" in out and len(out) > 10_000, out[:16]
        assert b"avcC" in out and b"esds" in out  # picture and sound, described
        assert not app.relays  # every relay address is dropped afterwards
    app.shutdown()


@test
def a_video_in_pieces_has_no_holes():
    """ffmpeg leaves out a piece that doesn't come, and says all is well."""
    needs(media.ffmpeg(), "ffmpeg")
    app, asked, stop = new_app("holes"), [], []
    app.start()

    def site(path, headers):
        name = path.strip("/")
        asked.append(name)
        with open(os.path.join(MEDIA, "hls", name), "rb") as f:
            data = f.read()
        if name == "index1.ts" and how != "whole":
            again = asked.count(name) > 1
            if how == "refused":
                return 403, {}, b""
            if how == "out of order" and not again:
                return 503, {}, b""
            if how in ("broken off", "stopped") or how == "broken off once" and not again:
                stop.extend([1] * (how == "stopped"))
                return 200, {"Content-Length": str(len(data)), "Connection": "close"}, data[:len(data) // 2]
        return 200, {}, data

    def video(port):
        asked.clear()
        out = bytearray()
        try:
            ytdl.Client().stream({"url": f"http://site.x.com:{port}/index.m3u8", "protocol": "m3u8_native"},
                                 out.extend, lambda: bool(stop), relay=app)
        finally:
            assert not app.relays
        return bytes(out)

    with a_server(site) as port, patch.object(relay, "PAUSES", (.05, .05)):
        how = "whole"
        whole = video(port)
        assert len(whole) > 10_000 and sorted(asked) == ["index.m3u8", "index0.ts", "index1.ts"], asked
        for how in ("broken off once", "out of order"):
            assert video(port) == whole and asked.count("index1.ts") == 2, (how, asked)
        for how, said, tries in (("refused", "403", 1), ("broken off", "связь оборвалась", 3)):
            assert said in str(raises(RuntimeError, video, port)) and asked.count("index1.ts") == tries, (how, asked)
        how = "stopped"
        raises(InterruptedError, video, port)
        assert asked.count("index1.ts") == 1  # nobody waits for another try
    app.shutdown()


@test
def pieces_are_fetched_ahead():
    """One after another they come slowly: a request, its answer, the next."""
    app, asked, gone = new_app("ahead"), [], ""
    app.start()
    playlist = "#EXTM3U\n" + "".join(f"#EXTINF:5,\n{n}.ts\n" for n in range(6)) + "#EXT-X-ENDLIST\n"

    def site(path, headers):
        asked.append(path)
        return 403 if path == gone else 200, {}, playlist.encode() if path == "/list" else path.encode() * 9

    def seen(n):
        until(lambda: len(asked) >= n)
        return sorted(asked) == ["/0.ts", "/1.ts", "/2.ts", "/3.ts", "/4.ts", "/5.ts"][:n]
    def opened():
        url, stream = app.relay_open(f"http://site.x.com:{port}/list")
        pieces = [line for line in requests.get(url).text.splitlines() if line.startswith("http")]
        asked.clear()
        return pieces, stream
    with a_server(site) as port:
        pieces, stream = opened()
        for n, piece in enumerate(pieces):
            assert requests.get(piece).content == f"/{n}.ts".encode() * 9
            assert seen(min(6, n + 3)), (n, asked)
        assert app.relay_close(stream) is None and not stream.coming and not app.relays
        # one can't be had: no use to go on with the others (ffmpeg would)
        gone = "/1.ts"
        pieces, stream = opened()
        assert [requests.get(piece).status_code for piece in pieces[:2]] == [200, 502] and stream.over
        assert "403" in app.relay_close(stream)
        gone = ""
        # ffmpeg asks for parts of one file itself: only it knows which
        playlist = playlist.replace("#EXTINF:5,", "#EXTINF:5,\n#EXT-X-BYTERANGE:9@0")
        url, stream = app.relay_open(f"http://site.x.com:{port}/list")
        assert "#EXT-X-BYTERANGE:9@0" in requests.get(url).text and not any(stream.after.values())
        app.relay_close(stream)
    app.shutdown()


@test
def ugoira_of_small_plain_frames():
    """Frames too small for ffmpeg to guess their format from a pipe."""
    needs(media.ffmpeg(), "ffmpeg")
    for fmt in ("JPEG", "PNG"):
        frames = []
        for n in range(3):
            buf = io.BytesIO()
            Image.new("RGB", (321, 201), (40 * n, 60, 120)).save(buf, fmt)
            frames.append(buf.getvalue())
        assert media.ugoira_to_mp4(frames, [100, 50, 200])[4:8] == b"ftyp", fmt
