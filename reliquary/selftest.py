"""Reliquary.exe --selftest <empty folder> [files, links]: does this build work?

A build can start and still lack a piece that is only loaded later (a site
module, a codec, the window's engine). This goes through the pieces on a
made-up vault in the given folder, shows the window for a moment and writes
<folder>/selftest.json. Run by tools/build.py; the exit code is 0 when
everything passed.

No internet, unless links are given: those are downloaded as «По ссылкам»
does. A video file given must get a preview and a length; with a release's
file (Reliquary-…-setup.exe / -portable.zip) the program updates itself, as
«Проверить обновления» does after the download.
"""
import io
import json
import os
import re
import secrets
import time
import traceback

from . import loaders, media, netlog, places, update

REPORT = "selftest.json"


class SelfTest:
    def __init__(self, folder, links=()):
        self.releases = [p for p in links if os.path.isfile(p) and
                         p.endswith(("-setup.exe", "-portable.zip"))]
        self.links = [p for p in links if p not in self.releases]
        self.folder = os.path.abspath(folder)
        if os.path.exists(self.folder) and os.listdir(self.folder):
            raise SystemExit("--selftest: an empty folder, please")
        os.makedirs(self.folder, exist_ok=True)
        self.out = {"ok": False, "frozen": places.frozen(), "passed": [],
                    "failed": {}, "info": {}}

    def check(self, name, fn):
        started = time.time()
        try:
            got = fn()
            self.out["passed"].append(f"{name} ({time.time() - started:.1f} s)")
            if got is not None:
                self.out["info"][name] = got
        except Exception:  # noqa: BLE001 (any of them is the answer)
            self.out["failed"][name] = traceback.format_exc()[-2000:]

    def write(self):
        if "window" not in self.out["failed"] and \
                not any(p.startswith("window ") for p in self.out["passed"]):
            self.out["failed"]["window"] = "it did not open"
        for path in self.releases:  # it waits until this process is gone
            self.check("update", lambda path=path: self._update(path))
        self.out["ok"] = not self.out["failed"]
        with open(os.path.join(self.folder, REPORT), "w", encoding="utf-8") as f:
            json.dump(self.out, f, ensure_ascii=False, indent=1)
        return 0 if self.out["ok"] else 1

    # --- without the window ----------------------------------------------

    def run(self, app):
        """The app is started on <folder>/vault, no vault there yet."""
        self.app = app
        app.api_create({"password": secrets.token_urlsafe(16)})
        app.vault.update_settings({"min_free_gb": 0})
        for part in (self._versions, self._sites, self._youtube, self._https,
                     self._pictures, self._video, self._page):
            self.check(part.__name__.strip("_"), part)
        for link in self.links:
            if os.path.isfile(link):
                self.check(os.path.basename(link), lambda path=link: self._file(path))
                continue
            self.check(link, lambda link=link: self._link(link))

    def _versions(self):
        about = self.app.api_about(None)
        missing = [p["name"] for p in about["parts"] if not p["version"]]
        assert not missing and about["ffmpeg"], (missing, about["ffmpeg"])
        exe = media.ffmpeg()
        return {"ffmpeg": [about["ffmpeg"], exe],
                "loaders": loaders.status(self.app.libs),
                "parts": {p["name"]: p["version"] for p in about["parts"]}}

    def _sites(self):
        """Every site module of gallery-dl imports."""
        import importlib
        from gallery_dl import extractor
        bad = {}
        for name in extractor.modules:
            if isinstance(name, str):
                try:
                    importlib.import_module("gallery_dl.extractor." + name)
                except Exception as exc:  # noqa: BLE001
                    bad[name] = repr(exc)
        assert not bad, bad
        found = extractor.find("https://x.com/someone/likes")
        assert found is not None and found.category == "twitter"
        return len(extractor.modules)

    def _youtube(self):
        import yt_dlp
        with yt_dlp.YoutubeDL({"quiet": True, "cachedir": False}) as ydl:
            ie = ydl.get_info_extractor("Youtube")
            assert ie.suitable("https://www.youtube.com/watch?v=BaW_jenozKc")
        return len(yt_dlp.extractor.gen_extractor_classes())

    def _https(self):
        """The certificates came along, and the proxies' SOCKS support."""
        import ssl

        import certifi
        import socks  # noqa: F401
        got = ssl.create_default_context(cafile=certifi.where())
        assert got.cert_store_stats()["x509_ca"] > 50

    def _import(self, name, data):
        folder = os.path.join(self.folder, "files")
        os.makedirs(folder, exist_ok=True)
        path = os.path.join(folder, name)
        with open(path, "wb") as f:
            f.write(data)
        self.app.api_import({"paths": [path], "delete": False})
        self.app.syncer.wait(120)
        item = next((i for i in self.app.vault.items()
                     if i.get("filename") == name), None)
        assert item and item.get("thumb"), list(self.app.syncer.state.log)[-5:]
        return item

    def _pictures(self):
        from PIL import Image
        for n, ext in enumerate(("png", "jpg", "webp", "avif", "gif")):
            buf = io.BytesIO()
            Image.new("RGB", (320, 200 + n), (90, 40 * n, 160)).save(
                buf, "JPEG" if ext == "jpg" else ext.upper())
            item = self._import(f"picture.{ext}", buf.getvalue())
            with self.app.vault.open_blob(item["blob"]) as r:
                assert r.read_all() == buf.getvalue()

    def _video(self):
        """ffmpeg's every use: ugoira -> mp4, a preview, a length, a .gif."""
        from PIL import Image
        frames = []
        for n in range(12):
            buf = io.BytesIO()
            Image.new("RGB", (321, 201), (20 * n, 60, 120)).save(buf, "JPEG")
            frames.append(buf.getvalue())
        item = self._import("video.mp4", media.ugoira_to_mp4(frames, [100] * 12))
        assert 1 <= item["duration"] <= 1.5, item["duration"]
        with self.app.lend(item["blob"]) as url:
            gif = media.video_to_gif(url)
        assert gif[:4] == b"GIF8" and media.is_animated(gif)

    def _file(self, path):
        with open(path, "rb") as f:
            item = self._import(os.path.basename(path), f.read())
        assert item["duration"], item

    def _update(self, path):
        folder = os.path.join(places.data_home(places.program_dir()), update.FOLDER)
        os.makedirs(folder, exist_ok=True)
        how = "setup" if path.endswith(".exe") else "portable"
        update.launch(how, path, folder)

    def _link(self, link):
        before = {i["key"] for i in self.app.vault.items()}
        self.app.api_links({"text": link})
        self.app.syncer.wait(240)
        got = [i for i in self.app.vault.items() if i["key"] not in before]
        assert got and all(i.get("thumb") for i in got), \
            [line["text"] for line in self.app.syncer.state.log][-8:]
        return [[i["kind"], i["ext"], i["size"], i.get("duration")] for i in got]

    def _page(self):
        import requests
        s = requests.Session()
        s.trust_env = False
        base = f"http://127.0.0.1:{self.app.port}"
        r = s.get(f"{base}/?t={self.app.token}", timeout=10)
        parts = re.findall(r'"/static/([\w.-]+)"', r.text)
        assert r.status_code == 200 and "app.js" in parts, parts
        for name in (*parts, "logo-ink.png"):
            r = s.get(f"{base}/static/{name}", timeout=10)
            assert r.status_code == 200 and r.content, name

    # --- the window -------------------------------------------------------

    def window(self, window):
        """In a thread of its own, once the window is there: the page has
        really started in it and reaches Python both ways; then it closes."""
        def look():
            until = time.time() + 40
            while time.time() < until:
                time.sleep(.5)
                tiles, seen = window.evaluate_js(
                    "typeof gal === 'undefined' ? [0, 0] : [gal.items.length,"
                    " $$('#grid .tile img').filter(i => i.naturalWidth).length]"
                ) or (0, 0)
                if tiles and seen:
                    break
            assert tiles == len(self.app.vault.items()), tiles
            assert seen, "no previews in the gallery"
            assert window.evaluate_js("typeof pywebview.api.pick_folder") == "function"
            engine = window.evaluate_js("navigator.userAgent")
            assert "Edg/" in engine, engine  # WebView2, not an old engine
            return {"tiles": tiles, "previews": seen, "engine": engine}

        def quiet():
            """The engine goes nowhere by itself (webproxy.QUIET): it used
            to ask Microsoft for its settings within 2 s of the start. For
            longer than this: tools/quiet.py."""
            time.sleep(4)
            tried = [h["host"] for h in netlog.snapshot()
                     if h["how"] == "заблокировано"]
            assert not tried, tried
        try:
            self.check("window", look)
            self.check("quiet", quiet)
        finally:
            window.destroy()
