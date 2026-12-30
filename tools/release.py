"""The files of a release, out of dist/Reliquary (tools/build.py):

    python tools/release.py --iscc <ISCC.exe>      # -> dist/release/

  Reliquary-<version>-setup.exe      the installer (tools/reliquary.iss)
  Reliquary-<version>-portable.zip   unpack and run: the vaults stay inside
  Reliquary-<version>-sources.zip    this code, gallery-dl, ffmpeg's parts
                                     (build/ffmpeg-sources): what the GPL asks
  SHA256SUMS.txt

GitHub does all of it (.github/workflows/build.yml); ISCC.exe is the
compiler of Inno Setup 6.
"""
import argparse
import hashlib
import io
import json
import os
import re
import shutil
import subprocess
import sys
import urllib.request
import zipfile

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from build import BUILD, DIST, ROOT, app_version  # noqa: E402

PROGRAM = os.path.join(DIST, "Reliquary")
OUT = os.path.join(DIST, "release")
FFMPEG_SOURCES = os.path.join(BUILD, "ffmpeg-sources")


def portable(path):
    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED, compresslevel=9) as z:
        for folder, dirs, files in os.walk(PROGRAM):
            dirs.sort()
            for name in sorted(files):
                full = os.path.join(folder, name)
                z.write(full, os.path.join("Reliquary", os.path.relpath(full, PROGRAM)))
        z.writestr("Reliquary/portable", "")  # reliquary/places.py


def gallery_dl():
    """Its source archive from PyPI, the very version and sha256 of the lock."""
    with open(os.path.join(ROOT, "requirements.lock"), encoding="utf-8") as f:
        version, hashes = re.search(
            r"^gallery-dl==(\S+)((?:.*\\\n)+.*)", f.read(), re.M).groups()
    with urllib.request.urlopen(
            f"https://pypi.org/pypi/gallery-dl/{version}/json", timeout=60) as r:
        info = next(u for u in json.load(r)["urls"] if u["packagetype"] == "sdist")
    with urllib.request.urlopen(info["url"], timeout=120) as r:
        data = r.read()
    if hashlib.sha256(data).hexdigest() not in re.findall(r"sha256:(\w{64})", hashes):
        sys.exit(f"{info['filename']}: not the file of requirements.lock")
    return info["filename"], data


def sources(path, version):
    if not os.path.isdir(FFMPEG_SOURCES):
        sys.exit("build/ffmpeg-sources: gh run download -n ffmpeg-sources "
                 "-D build/ffmpeg-sources")
    code = subprocess.run(["git", "archive", "--format=zip", "HEAD"], cwd=ROOT,
                          check=True, capture_output=True).stdout
    # already squeezed archives: stored as they are
    with zipfile.ZipFile(path, "w") as z:
        with zipfile.ZipFile(io.BytesIO(code)) as mine:
            for info in mine.infolist():
                if not info.is_dir():
                    z.writestr(f"reliquary-{version}/{info.filename}",
                               mine.read(info), zipfile.ZIP_DEFLATED)
        z.writestr(*gallery_dl())
        for name in sorted(os.listdir(FFMPEG_SOURCES)):
            z.write(os.path.join(FFMPEG_SOURCES, name), "ffmpeg/" + name)


def pictures(folder):
    """The installer's two pictures: the program's icon, its black around it."""
    from PIL import Image
    os.makedirs(folder, exist_ok=True)
    art = Image.open(os.path.join(ROOT, "art", "reliquary.png")).convert("RGBA")
    for name, size, icon in (("side", (492, 942), 380), ("corner", (165, 165), 165)):
        im = Image.new("RGBA", size, art.getpixel((512, 12)))  # its own black
        small = art.resize((icon, icon), Image.LANCZOS)
        im.alpha_composite(small, ((size[0] - icon) // 2, (size[1] - icon) // 2))
        im.convert("RGB").save(os.path.join(folder, name + ".bmp"))


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--iscc", help="ISCC.exe of Inno Setup 6; without it there "
                                   "is no installer")
    args = ap.parse_args()
    if not os.path.isfile(os.path.join(PROGRAM, "_internal", "ffmpeg.exe")):
        sys.exit("dist/Reliquary with ffmpeg inside first: tools/build.py")
    if any(os.path.exists(os.path.join(PROGRAM, n))
           for n in ("portable", "vault", "vaults", "libs")):
        sys.exit(f"{PROGRAM} was used as a portable copy: build it anew")
    version = app_version()
    shutil.rmtree(OUT, ignore_errors=True)
    os.makedirs(OUT)
    name = os.path.join(OUT, f"Reliquary-{version}-")
    portable(name + "portable.zip")
    sources(name + "sources.zip", version)
    if args.iscc:
        art = os.path.join(BUILD, "installer")
        pictures(art)
        subprocess.run([args.iscc, "/Qp", f"/DVersion={version}",
                        f"/DSource={PROGRAM}", f"/DOut={OUT}", f"/DArt={art}",
                        os.path.join(ROOT, "tools", "reliquary.iss")], check=True)
    lines = []
    for file in sorted(os.listdir(OUT)):
        path = os.path.join(OUT, file)
        with open(path, "rb") as f:
            lines.append(f"{hashlib.file_digest(f, 'sha256').hexdigest()}  {file}")
        print(f"{lines[-1]}  {os.path.getsize(path) / 2 ** 20:.1f} MB")
    with open(os.path.join(OUT, "SHA256SUMS.txt"), "w", encoding="utf-8",
              newline="\n") as f:
        f.write("\n".join(lines) + "\n")


if __name__ == "__main__":
    main()
