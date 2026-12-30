"""How much memory the gallery takes as it is scrolled down, how smoothly:
python tools/bench_page.py [tiles=10000] [whole] [away]

A temporary vault with that many pictures (each has a preview blob of its
own), opened in the real window (WebView2). The page is scrolled to the end
again and again; the memory is that of this window's own browser processes.
Then the smallest tiles pass by at 6000 px a second: the longest frame, and how
much of the screen had no pictures yet.
whole: the look «Целиком» (rows of whole pictures) instead of the squares;
away: the window stands beside the screen, out of the way.
The real vaults are never touched; the folder is removed at the end.
"""
import ctypes
import io
import os
import random
import shutil
import sys
import tempfile
import threading
import time
from ctypes import wintypes

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from PIL import Image  # noqa: E402

from reliquary import media  # noqa: E402
from reliquary.server import App  # noqa: E402

WHOLE = "whole" in sys.argv
PLACE = {"x": -5000, "y": 40, "focus": False} if "away" in sys.argv else {}
N = next((int(a) for a in sys.argv[1:] if a.isdigit()), 10_000)
SHAPES = [(900, 900), (1200, 675), (675, 1200), (900, 1200), (1200, 900),
          (900, 1350), (1500, 750), (800, 1100)]
STEPS = sorted({500, N // 4, N // 2, N})


class Entry(ctypes.Structure):
    _fields_ = [("size", wintypes.DWORD), ("usage", wintypes.DWORD),
                ("pid", wintypes.DWORD), ("heap", ctypes.c_size_t),
                ("module", wintypes.DWORD), ("threads", wintypes.DWORD),
                ("parent", wintypes.DWORD), ("pri", ctypes.c_long),
                ("flags", wintypes.DWORD), ("exe", ctypes.c_wchar * 260)]


class Memory(ctypes.Structure):
    _fields_ = [("cb", wintypes.DWORD), ("faults", wintypes.DWORD)] + [
        (f"f{i}", ctypes.c_size_t) for i in range(8)] + [
        ("private", ctypes.c_size_t)]


k32 = ctypes.WinDLL("kernel32", use_last_error=True)
k32.CreateToolhelp32Snapshot.restype = wintypes.HANDLE
k32.OpenProcess.restype = wintypes.HANDLE
for fn in (k32.Process32FirstW, k32.Process32NextW):
    fn.argtypes = (wintypes.HANDLE, ctypes.c_void_p)
k32.CloseHandle.argtypes = (wintypes.HANDLE,)
k32.K32GetProcessMemoryInfo.argtypes = (wintypes.HANDLE, ctypes.c_void_p,
                                        wintypes.DWORD)


def private_mb(pid):
    h = k32.OpenProcess(0x1000, False, pid)
    if not h:
        return 0
    m = Memory(cb=ctypes.sizeof(Memory))
    k32.K32GetProcessMemoryInfo(h, ctypes.byref(m), m.cb)
    k32.CloseHandle(h)
    return m.private / 1e6


def browser_mb():
    """Every browser process under this one (only ours, by parent)."""
    snap = k32.CreateToolhelp32Snapshot(2, 0)
    e, rows = Entry(size=ctypes.sizeof(Entry)), []
    ok = k32.Process32FirstW(snap, ctypes.byref(e))
    while ok:
        rows.append((e.pid, e.parent, e.exe.lower()))
        ok = k32.Process32NextW(snap, ctypes.byref(e))
    k32.CloseHandle(snap)
    mine, grew = {os.getpid()}, True
    while grew:
        more = {p for p, par, exe in rows
                if par in mine and exe == "msedgewebview2.exe"} - mine
        mine |= more
        grew = bool(more)
    return sum(private_mb(p) for p in mine - {os.getpid()})


def fill(v):
    rnd = random.Random(1)
    pics = []
    for n in range(40):  # noisy enough to weigh what a real preview does
        im = Image.effect_noise((600, 600), 40).convert("RGB").resize(
            SHAPES[n % len(SHAPES)])
        im.paste((rnd.randrange(256), rnd.randrange(256), rnd.randrange(256)),
                 (100, 100, 600, 600))
        buf = io.BytesIO()
        im.save(buf, "JPEG", quality=85)
        pics.append(media.image_thumb(buf.getvalue())[0])
    big = v.put_bytes(b"x")
    for i in range(N):
        key = f"tw:{i}:1"
        v.index["items"][key] = {
            "key": key, "site": "twitter", "source": "likes", "account": "",
            "post_id": str(i), "num": 1, "count": 1, "author": f"a{i % 99}",
            "author_name": "", "tags": [], "text": "", "url": "",
            "kind": "image", "date": "2026-01-01", "added": time.time(),
            "run": 1, "ext": "jpg", "size": 1, "mime": "image/jpeg",
            "w": SHAPES[i % len(pics) % len(SHAPES)][0],
            "h": SHAPES[i % len(pics) % len(SHAPES)][1], "order": -i, "blob": big,
            "thumb": v.put_bytes(pics[i % len(pics)])}
    print(f"{N} tiles, a preview is ~{sum(map(len, pics)) // len(pics) // 1000} KB")


SMOOTH = """(async () => {
  const s = $("#scroller"), gaps = [], bare = [];
  s.scrollTop = 0; setLook(gal.look, 100);
  await new Promise(r => setTimeout(r, 1500));
  let last = performance.now();
  const end = last + 3000;
  await new Promise(done => requestAnimationFrame(function step() {
    const now = performance.now(), top = -gridTop();
    gaps.push(now - last); s.scrollTop += (now - last) * 6; last = now;
    let all = 0, full = 0;
    for (let r = firstRow(lay.rows, r => r.y + r.h > top); r < lay.rows.length && lay.rows[r].y < top + s.clientHeight; r++)
      for (let i = lay.rows[r].from; i < lay.rows[r].to; i++) {
        const d = near.get(gal.items[i]), im = d && d.querySelector("img");
        all++; if (im && im.complete && im.naturalWidth) full++;
      }
    bare.push(all ? 1 - full / all : 1);
    now < end ? requestAnimationFrame(step) : done();
  }));
  gaps.shift(); gaps.sort((a, b) => b - a);
  window.benched = [gaps.length, Math.round(gaps[0]), gaps.filter(g => g > 33).length,
                    Math.round(bare.reduce((a, b) => a + b) / bare.length * 100), Math.round(s.scrollTop)];
})(); 1"""


def main():
    import webview
    tmp = tempfile.mkdtemp(prefix="lv-page-")
    app = App(os.path.join(tmp, "vault"))
    try:
        app.api_create({"password": "bench password 1"})
        fill(app.vault)
        app.vault.update_settings({"tile_view": "whole" if WHOLE else "squares"})
        win = webview.create_window("Reliquary: замер памяти", app.start(),
                                    width=1300, height=850, **PLACE)

        def run():
            try:
                time.sleep(5)
                win.evaluate_js("resetGallery()")
                time.sleep(3)
                for goal in STEPS:
                    t = time.time()
                    while time.time() - t < 400:
                        n, left = win.evaluate_js(
                            "(() => { const s = document.querySelector('#scroller');"
                            "s.scrollTop += 2400; return [gal.items.length,"
                            "s.scrollHeight - s.scrollTop - s.clientHeight]; })()")
                        if n >= goal and left < 9000:
                            break
                        time.sleep(0.12)
                    took = time.time() - t
                    time.sleep(4)
                    # only the tiles near the screen are in the page
                    tiles, kept, held = win.evaluate_js(
                        "[document.querySelectorAll('#grid .tile').length,"
                        " pics.kept.size, Math.round(pics.size / 1e6)]")
                    assert tiles < 1000, tiles
                    step = win.evaluate_js(
                        "(() => { const t = performance.now(), n = gal.size;"
                        "resizeTiles(n + 40); $('#grid').offsetHeight; const a = performance.now() - t;"
                        "resizeTiles(n); return Math.round(a); })()")
                    print(f"{n:>7} tiles, {tiles} in the page: {browser_mb():6.0f} MB, "
                          f"previews kept: {kept} ({held} MB), one step of the "
                          f"size: {step} ms, scrolled in {took:.0f} s", flush=True)
                # back to the middle: are the pictures there again?
                back = win.evaluate_js(
                    "(() => { const s = document.querySelector('#scroller');"
                    "s.scrollTop = s.scrollHeight / 2; return 1; })()")
                time.sleep(1.5)
                back = win.evaluate_js(
                    "(() => { const s = document.querySelector('#scroller').getBoundingClientRect();"
                    "const seen = [...document.querySelectorAll('#grid .tile')].filter(d => {"
                    "const r = d.getBoundingClientRect(); return r.bottom > s.top && r.top < s.bottom; });"
                    "return [seen.length, seen.filter(d => { const i = d.querySelector('img');"
                    "return i && i.complete && i.naturalWidth; }).length]; })()")
                print(f"back in the middle: {back[1]} of {back[0]} tiles on the "
                      f"screen have their picture; {browser_mb():.0f} MB")
                win.evaluate_js(SMOOTH)
                got = None
                for _ in range(60):
                    time.sleep(.25)
                    got = win.evaluate_js("window.benched || null")
                    if got:
                        break
                print("the smallest tiles at 6000 px a second: {} frames in 3 s, the "
                      "longest {} ms, {} over 33 ms; {} % of the screen without "
                      "pictures ({} px passed)".format(*got))
            finally:
                win.destroy()

        threading.Thread(target=run, daemon=True).start()
        webview.start(private_mode=True)
    finally:
        app.shutdown()
        shutil.rmtree(tmp, ignore_errors=True)


if __name__ == "__main__":
    main()
