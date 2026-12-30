"""A throwaway Reliquary for trying the page in a browser.

    python tools/dev_server.py            # -> http://127.0.0.1:8765/?t=dev
    python tools/dev_server.py --lang en --empty --port 8770

Makes a vault in a temporary folder (password: testtest1), fills it with
generated pictures (folders = collections, an animated gif, pictures of
every shape: a panorama, a long strip, a phone's photo stored on its side; a
short video, twice, when ffmpeg is there), an X post of three pictures (an
album tile, at the top), copies and variants, accounts of four sites without real
logins (one switched off, one with a choice of its own, one that has to log
in again), two whole authors, notes, marks on a picture and in the video, a
record with a picture in it, a backup on a pretend flash drive and one file in
the trash. The real vault/ and vaults/ are never touched; the
folder is removed on exit.

The fixed token and port are for this scratch vault only (run.py always
uses random ones).
"""
import argparse
import io
import os
import shutil
import subprocess
import sys
import tempfile
import time
import webbrowser

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from PIL import Image, ImageDraw, ImageEnhance, ImageFont  # noqa: E402

from reliquary import dupes, media, vault  # noqa: E402
from reliquary.server import App  # noqa: E402

PASSWORD = "testtest1"


def picture(path, seed, size=(640, 480)):
    """A distinct picture: a gradient with a few shapes. path: a file for
    it, if it is to be one."""
    w, h = size
    im = Image.new("RGB", size)
    px = im.load()
    r, g, b = (seed * 53) % 256, (seed * 97) % 256, (seed * 151) % 256
    for y in range(h):
        for x in range(w):
            px[x, y] = ((r + x * 200 // w) % 256, (g + y * 200 // h) % 256,
                        (b + (x + y) * 100 // (w + h)) % 256)
    draw = ImageDraw.Draw(im)
    for i in range(4):
        x, y = (seed * (i + 3) * 37) % w, (seed * (i + 5) * 61) % h
        draw.ellipse([x - 60, y - 60, x + 60, y + 60],
                     fill=((b + i * 60) % 256, r, (g + i * 40) % 256))
    if path:
        im.save(path)
    return im


def detailed(path, seed, size, turned=False):
    """A big picture with fine lines and its size written on it: shows at
    once what is cropped, blurred or lies on its side. turned: stored like
    a phone does it, on its side with a note to turn it (EXIF)."""
    w, h = size
    small = picture(None, seed, (max(2, w // 12), max(2, h // 12)))
    im = small.resize(size, Image.BICUBIC)
    draw = ImageDraw.Draw(im)
    step = max(w, h) // 40
    for x in range(0, w, step):
        draw.line([x, 0, x, h], fill=(255, 255, 255), width=2)
    for y in range(0, h, step):
        draw.line([0, y, w, y], fill=(255, 255, 255), width=2)
    draw.rectangle([4, 4, w - 5, h - 5], outline=(255, 40, 40), width=max(6, step // 5))
    draw.text((w / 2, h / 2), f"{w} x {h}", fill=(0, 0, 0), anchor="mm",
              font=ImageFont.load_default(min(w, h) // 6),
              stroke_width=6, stroke_fill=(255, 255, 255))
    note = Image.Exif()
    if turned:
        im, note[0x0112] = im.transpose(Image.ROTATE_90), 6
    im.save(path, quality=88, exif=note)


# width x height, as they are shown
SHAPES = [(2400, 1350), (1200, 1700), (1500, 1500), (3600, 900), (700, 2800),
          (1920, 1080), (1080, 1920), (1600, 1200), (1000, 1500), (2000, 1000),
          (1300, 1800), (1800, 1200), (900, 900), (1400, 2000), (2200, 1300)]


def make_files(root):
    art, cats = os.path.join(root, "Арт"), os.path.join(root, "Арт", "Кошки")
    os.makedirs(cats)
    for n in range(1, 9):
        picture(os.path.join(art, f"art-{n}.png"), n)
    for n in range(1, 5):
        picture(os.path.join(cats, f"кот-{n}.jpg"), 20 + n, (480, 640))
    frames = [Image.new("RGB", (200, 200), c)
              for c in ((220, 60, 60), (60, 200, 90), (70, 110, 230))]
    frames[0].save(os.path.join(cats, "anim.gif"), save_all=True,
                   append_images=frames[1:], duration=300, loop=0)
    shapes = os.path.join(art, "Разные")
    os.makedirs(shapes)
    for n, size in enumerate(SHAPES):
        detailed(os.path.join(shapes, f"форма-{n + 1:02}.jpg"), 60 + n, size)
    detailed(os.path.join(shapes, "телефон.jpg"), 90, (1500, 2000), turned=True)
    for name, size in (("clip", "640x360"), ("clip-small", "320x180")):
        if media.ffmpeg():
            subprocess.run([media.ffmpeg(), "-hide_banner", "-loglevel",
                            "error", "-f", "lavfi", "-i",
                            f"testsrc=duration=4:size={size}:rate=24",
                            "-pix_fmt", "yuv420p",
                            os.path.join(art, f"{name}.mp4")], check=False)
    return art


# somebody's tags on the files from the computer: what the search suggests
TAGS = ["blue hair", "blue eyes", "Лис", "лисий хвост", "fox", "fox ears",
        "cat", "city lights", "Fate/Grand Order", "狐耳", "ночь", "sketch"]


def add_tags(v):
    for n, item in enumerate(sorted(v.items(), key=lambda i: i["key"])):
        v.note_items([item["key"]], tags=[t for k, t in enumerate(TAGS)
                                          if (n + 1) % (k + 2) == 0])


def add_picture(v, key, im, size=None, quality=90, **about):
    """As if a site had given it."""
    out, (_, post, num) = io.BytesIO(), key.split(":")
    im.resize(size or im.size, Image.LANCZOS).save(out, "JPEG", quality=quality)
    data = out.getvalue()
    thumb, w, h = media.image_thumb(data)
    v.add_item({
        "key": key, "source": "likes", "account": "acc1", "post_id": post,
        "num": int(num), "count": 1, "text": "", "tags": [], "url": "",
        "date": time.strftime("%Y-%m-%dT%H:%M:%S"),
        "filename": f"{post}-{num}.jpg", "kind": "image", "ext": "jpg",
        "mime": "image/jpeg", "size": len(data), "w": w, "h": h,
        "blob": v.put_bytes(data), "thumb": v.put_bytes(thumb),
        "phash": dupes.dhash(thumb), "run": 1, "added": time.time(), **about})


def add_album(v, n=3):
    """A pretend X post of n pictures (an album tile), liked by acc1."""
    for num in range(1, n + 1):
        add_picture(
            v, f"tw:9000000001:{num}", picture(None, 40 + num, (800, 600)),
            site="twitter", count=n, author="dev_artist",
            author_name="Dev Artist", text="Пробный пост из трёх картинок",
            tags=["dev", "blue_hair", "fox"], order=10 ** 12 + n - num,
            url="https://x.com/dev_artist/status/9000000001")


RECORD = """# Идеи для открытки
Взять палитру с **третьей** картинки, формат 10×15.

![{}]

- фон почти чёрный
- один тёплый свет

[x] собрать примеры
[ ] набросать три варианта
[ ] показать Sumi

Урок: https://example.com/ink"""


def add_notes(app):
    """The user's own words: notes, marks, a record with all it can have."""
    items = app.vault.items()
    post = sorted(i["key"] for i in items if i["key"].startswith("tw:9000000001"))
    app.api_note({"keys": post[:1], "note": "Свет сзади, тёплая кайма. Попробовать так же с лисой", "marks": [
        {"x": .32, "y": .3, "text": "Кайма от лампы"},
        {"x": .74, "y": .62, "text": "Почти чёрный, но не чёрный"}]})
    app.api_note({"keys": post[2:], "note": "Палитра для открытки"})
    app.api_note({"keys": [i["key"] for i in items if i["kind"] == "video"][:1],
                  "marks": [{"t": .4, "text": "Смена сцены"}, {"t": 1.2, "text": "Хороший кадр на фон"}]})
    app.api_record({"text": RECORD.format(post[2])})
    app.api_record({"text": "Чернила\nСпросить, какая бумага не расплывается"})


def add_repeats(v):
    """Pictures that came twice and more, from other sites and smaller, and
    some that are only alike: «Повторы»."""
    short = {"twitter": "tw", "pixiv": "px", "bluesky": "bs", "local": "pc"}
    number = iter(range(1, 100))

    def put(im, size, site, author, name, quality=90, **about):
        n = next(number)
        add_picture(v, f"{short[site]}:80{n}:1", im, size, quality, site=site,
                    author=author, author_name=name, order=10 ** 11 + n,
                    added=time.time() - 2 * 86400, **about)
    im = picture(None, 101, (512, 384))
    put(im, (2048, 1536), "pixiv", "sumi", "Sumi")
    put(im, (1200, 900), "twitter", "ink_master", "Ink Master", 80, fav=True)
    im = picture(None, 212, (384, 512))
    put(im, (1800, 2400), "pixiv", "sumi", "Sumi")
    put(im, (900, 1200), "twitter", "sumi_art", "Sumi", 82)
    put(im, (600, 800), "local", "Кошки", "", 75)
    im = picture(None, 33, (480, 480))
    put(im, (1600, 1600), "twitter", "night_ink", "Night Ink")
    put(im, (1000, 1000), "bluesky", "retro.bsky.social", "Retro", 80)
    im = picture(None, 58, (512, 384))
    put(im, (1600, 1200), "pixiv", "ink_master", "Ink Master")
    ImageDraw.Draw(im).text(
        (330, 340), "@ink_master", fill=(255, 255, 255),
        font=ImageFont.load_default(24), stroke_width=2, stroke_fill=(0, 0, 0))
    put(im, (1600, 1200), "twitter", "ink_master", "Ink Master", 85)
    im = picture(None, 149, (384, 512))
    for color in (1, .6, .25):
        put(ImageEnhance.Color(im).enhance(color), (1500, 2000), "twitter",
            "sumi_art", "Sumi", 88)


PLAYLISTS = ("Смотреть позже", "Музыка для рисования", "Рецепты", "Blender: туториалы для начинающих и не только",
             "Концерты", "Кошки", "Lo-fi", "Документалки", "Разное / на потом", "Speedpaint")


def sample_accounts():
    """Logins that are nobody's: several on one site, one of them with a
    choice of its own and one switched off, one whose login has died."""
    def acc(n, site, name, secret, **more):
        return {"id": f"acc{n}", "site": site, "on": True,
                "fields": {"username": name, secret: "x" * 40}, **more}
    return {
        "sites": {"twitter": {"sources": {"bookmarks": True}}},
        "accounts": [
            acc(1, "twitter", "dev_user", "auth_token"),
            acc(3, "twitter", "art_only", "auth_token",
                sources={"likes": True, "bookmarks": False, "own": False},
                kinds={"image": True, "video": False, "gif": False}),
            acc(4, "twitter", "night_ink", "auth_token", on=False),
            {"id": "acc2", "site": "pixiv", "on": True,
             "fields": {"refresh_token": "y" * 40},
             "user": {"id": 1, "name": "Dev Pixiv", "account": "dev"}},
            acc(6, "instagram", "my.insta", "sessionid"),
            acc(5, "instagram", "second_insta", "sessionid"),
            {"id": "acc7", "site": "youtube", "on": True, "lists": [
                {"id": f"PL{n}", "title": title, "on": n in (1, 4)}
                for n, title in enumerate(PLAYLISTS)], "fields": {
                "cookies": "\t".join((".youtube.com", "TRUE", "/", "TRUE",
                                      "2000000000", "SID", "x" * 40))}}],
        "authors": [{"site": "twitter", "id": "ink_master", "on": True},
                    {"site": "bluesky", "id": "retro.bsky.social",
                     "on": True}]}


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--port", type=int, default=8765)
    ap.add_argument("--token", default="dev")
    ap.add_argument("--lang", choices=("ru", "en"), default="ru")
    ap.add_argument("--theme", default="coal")
    ap.add_argument("--empty", action="store_true",
                    help="no vault at all: the first-run screen")
    ap.add_argument("--frame", action="store_true",
                    help="as in the window without a title bar")
    args = ap.parse_args()

    vault.system_lang = lambda: args.lang  # the first-run screen's
    # clicks here may come from a script: no windows on the screen
    os.startfile = lambda path, *a: print("would open", path, flush=True)
    webbrowser.open = lambda url, *a, **k: print("would open", url, flush=True)
    tmp = tempfile.mkdtemp(prefix="lv-dev-")
    app = App(os.path.join(tmp, "app", "vault"))
    app.token = args.token
    app.framed = args.frame
    try:
        if not args.empty:
            app.api_create({"password": PASSWORD})
            v = app.vault
            v.set_ui_theme(args.theme)
            v.set_ui_lang(args.lang)
            drive = os.path.join(tmp, "flash")
            os.makedirs(drive)
            v.update_settings({"min_free_gb": 0, "backup_dir": drive,
                               "export_dir": os.path.join(tmp, "export"),
                               **sample_accounts()})
            for acc in v.settings["accounts"]:  # one login has died
                v.set_login(acc["id"], acc["id"] != "acc5",
                            "сайт не принял вход (ответ 401)")
            v.set_author_run("twitter:ink_master", {
                "at": time.time() - 90000, "new": 6, "files": 41, "ok": True,
                "why": "", "name": "Ink Master"})
        url = app.start(args.port)
        if not args.empty:
            app.api_import({"paths": [make_files(os.path.join(tmp, "src"))]})
            app.syncer.wait(120)
            # as if some of it came earlier: the gallery's days
            days = {"Кошки": 1, "Разные": 3}
            v.update_each({i["key"]: {"added": i["added"] - 86400 * days[i["author"]]}
                           for i in v.items() if i["author"] in days})
            add_tags(v)
            app.api_backup({})
            app.backup.wait(120)
            last = sorted(app.vault.items(), key=lambda i: i["filename"])[-1]
            app.api_delete({"keys": [last["key"]]})
            add_album(app.vault)
            add_repeats(app.vault)
            add_notes(app)
        print(url, flush=True)
        print(f"password: {PASSWORD}   folder: {tmp}   Ctrl+C to stop",
              flush=True)
        while True:
            time.sleep(1)
    except KeyboardInterrupt:
        pass
    finally:
        app.shutdown()
        shutil.rmtree(tmp, ignore_errors=True)


if __name__ == "__main__":
    main()
