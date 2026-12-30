"""THIRD-PARTY.txt: what the build is made of and under which licenses, with
their full texts. tools/build.py puts it next to Reliquary.exe.

Run by the build's own Python (build/venv), so the list is what really went
in. A library without a license text stops the build: add the text to
tools/licenses/<name>.txt.
"""
import importlib.metadata as metadata
import os
import re
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
TEXTS = os.path.join(ROOT, "tools", "licenses")

# not Python packages: name, license, where from, the text's file
PARTS = [
    ("FFmpeg with x264 (ffmpeg.exe)", "GPL-2.0-or-later",
     "https://ffmpeg.org, https://www.videolan.org/developers/x264.html",
     os.path.join(ROOT, "LICENSE")),
    ("dav1d (in ffmpeg.exe)", "BSD-2-Clause",
     "https://code.videolan.org/videolan/dav1d", "dav1d.txt"),
    ("zlib (in ffmpeg.exe)", "Zlib", "https://zlib.net", "zlib.txt"),
    ("Microsoft Edge WebView2 SDK", "BSD-3-Clause",
     "https://www.nuget.org/packages/Microsoft.Web.WebView2", "webview2.txt"),
    ("Nunito (font)", "OFL-1.1", "https://github.com/googlefonts/nunito",
     os.path.join(ROOT, "reliquary", "ui", "static", "nunito-OFL.txt")),
]


def read(path):
    with open(os.path.join(TEXTS, path), encoding="utf-8-sig",
              errors="replace") as f:
        return f.read().strip()


def locked(lock):
    with open(os.path.join(ROOT, lock), encoding="utf-8") as f:
        return re.findall(r"^([A-Za-z0-9_.-]+)==", f.read(), re.M)


def package(name):
    """-> (title, license, home page, [texts])"""
    dist = metadata.distribution(name)
    meta = dist.metadata
    texts = [f.read_text(encoding="utf-8", errors="replace").strip()
             for f in map(dist.locate_file, sorted(dist.files, key=str))
             if re.search(r"dist-info/(licenses/)?(LICEN[CS]E|COPYING|NOTICE)[^/]*$",
                          f.as_posix(), re.I)]
    own = os.path.join(TEXTS, name.lower() + ".txt")
    if os.path.isfile(own):
        texts.append(read(own))
    if not texts:
        sys.exit(f"{name}: no license text, see tools/licenses.py")
    short = meta.get("License-Expression") or next(
        (c.rpartition(":: ")[2] for c in meta.get_all("Classifier") or []
         if c.startswith("License ::")), "") or \
        (meta.get("License") or "").split("\n")[0].strip() or "see below"
    home = meta.get("Home-page") or next(
        (u.partition(", ")[2] for u in meta.get_all("Project-URL") or []
         if re.match("(home|source|repo)", u, re.I)), "") or \
        f"https://pypi.org/project/{name}/"
    return f"{meta['Name']} {dist.version}", short, home, texts


def build(ffmpeg):
    """The whole text."""
    parts = [package(n) for n in locked("requirements.lock")]
    # of the build tools only PyInstaller's starter ends up in the .exe
    parts.append(package("pyinstaller"))
    parts.append((f"Python {sys.version.split()[0]} and the libraries it comes with",
                  "PSF-2.0", "https://www.python.org",
                  [read(os.path.join(sys.base_prefix, "LICENSE.txt"))]))
    parts += [(name, short, home, [read(text)]) for name, short, home, text in PARTS
              if ffmpeg or "ffmpeg.exe" not in name]
    parts.sort(key=lambda p: p[0].lower())
    out = ["Reliquary is made with these works of others. Their licenses, in full, "
           "are below the list.\nReliquary itself: GPL-2.0-or-later, see LICENSE.txt."
           "\n\nThe sources of the GPL parts (FFmpeg, x264, gallery-dl) come with "
           "every release\nas Reliquary-<version>-sources.zip.\n"]
    out += [f"  {title}\n      {short}, {home}" for title, short, home, _ in parts]
    seen = {}
    for title, _, _, texts in parts:
        out.append("\n\n" + "=" * 78 + f"\n{title}\n" + "=" * 78)
        for text in texts:
            if text in seen:
                out.append(f"\n(the same text as for {seen[text]})")
            else:
                seen[text] = title
                out.append("\n" + text)
    return "\n".join(out) + "\n"


if __name__ == "__main__":
    with open(sys.argv[1], "w", encoding="utf-8-sig", newline="\r\n") as f:
        f.write(build(ffmpeg="--ffmpeg" in sys.argv))
