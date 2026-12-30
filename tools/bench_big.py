"""How a big vault feels: python tools/bench_big.py [N=100000]

Builds a temporary vault with N fake items (index only: one tiny shared
blob, no real files), then times what the page does all the time: open the
vault, the state poll, the first gallery page, a search, a favourite, the
history and «Место». The temporary folder is removed at the end; the real
vaults are never touched.
"""
import os
import random
import shutil
import sys
import tempfile
import time

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from reliquary.server import App  # noqa: E402
from reliquary.sites import SITES  # noqa: E402

N = int(sys.argv[1]) if len(sys.argv) > 1 else 100_000
PW = "bench password 1"


def timed(label, fn, repeat=1):
    t0 = time.perf_counter()
    for _ in range(repeat):
        out = fn()
    ms = (time.perf_counter() - t0) / repeat * 1000
    print(f"{label:<42} {ms:9.1f} ms")
    return out


def main():
    tmp = tempfile.mkdtemp(prefix="lv-bench-")
    try:
        app = App(os.path.join(tmp, "vault"))
        app.api_create({"password": PW})
        v = app.vault
        blob = v.put_bytes(b"x" * 64)
        sites = [s for s in SITES]
        rnd = random.Random(1)
        now = time.time()
        words = ["cat", "dog", "fox", "sky", "sea", "art", "ink", "moon"]
        for i in range(N):
            site = rnd.choice(sites)
            author = f"author{rnd.randrange(3000)}"
            key = f"{SITES[site].prefix}:{i}:1"
            v.index["items"][key] = {
                "key": key, "site": site, "source": "likes", "account": "a1",
                "post_id": str(i), "num": 1, "count": 1, "author": author,
                "author_name": author.title(), "tags": rnd.sample(words, 3),
                "text": " ".join(rnd.choice(words) for _ in range(12)),
                "url": f"https://example.com/{i}", "kind": rnd.choice(
                    ["image"] * 8 + ["video", "gif"]),
                "date": time.strftime("%Y-%m-%dT%H:%M:%S",
                                      time.localtime(now - i * 600)),
                "added": now - i * 60, "run": 1 + i // 500, "ext": "jpg",
                "size": rnd.randrange(50_000, 5_000_000), "mime": "image/jpeg",
                "thumb": None, "w": 800, "h": 600, "order": -i, "blob": blob}
        timed("save index (all of it)", lambda: v.save_index(force=True))
        size = os.path.getsize(os.path.join(v.root, "index.lv"))
        print(f"{'index.lv on disk':<42} {size / 1e6:9.1f} MB")
        v.lock()
        timed("unlock", lambda: app.api_unlock({"password": PW}))
        timed("state poll (every 1-10 s)", lambda: app.api_state(None), 5)
        timed("gallery: first page", lambda: app.api_items({}), 3)
        timed("gallery: next page (scrolling)", lambda: app.api_items(
            {"offset": "240"}), 3)
        timed("gallery: search «fox moon» (first time)", lambda: app.api_items(
            {"q": "fox moon"}))
        timed("gallery: next letter «fox moo»", lambda: app.api_items(
            {"q": "fox moo"}), 3)
        timed("search: what «f» may be (first letter)", lambda: app.api_suggest(
            {"typed": "f"}))
        timed("search: what «fo» may be", lambda: app.api_suggest(
            {"typed": "fo"}), 3)
        timed("gallery: one author", lambda: app.api_items(
            {"author": f"{sites[0]}:author7"}), 3)
        timed("gallery: random order", lambda: app.api_items(
            {"sort": "random", "seed": "5"}), 3)
        key = next(iter(v.index["items"]))
        timed("favourite one file (saves the index)", lambda: app.api_fav(
            {"keys": [key], "on": True}), 3)
        timed("state poll after a change", lambda: app.api_state(None))
        timed("gallery: first page after a change", lambda: app.api_items({}))
        timed("history", lambda: app.api_history(None))
        timed("«Место»", lambda: app.api_space(None))
        app.shutdown()
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


if __name__ == "__main__":
    main()
