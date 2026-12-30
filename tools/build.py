"""Reliquary.exe: the app as a folder that needs no Python.

    python tools/build.py                  # -> dist/Reliquary/Reliquary.exe
    python tools/build.py --ffmpeg <exe>   # with another ffmpeg inside

The ffmpeg inside is build/ffmpeg/ffmpeg.exe, a small one of our own, made on
GitHub by tools/ffmpeg/build.sh (the workflow "ffmpeg"). To get the latest:

    gh run download -n ffmpeg -D build/ffmpeg

It is built in a Python of its own (build/venv), never in the one this runs
in: exactly the libraries of requirements.lock and requirements-build.lock,
checked by sha256. The first run downloads them from PyPI.

The build then checks itself (reliquary/selftest.py): a window opens for a
few seconds. Everything it touches is in build/selftest, the real vaults in
%LOCALAPPDATA% are not.
"""
import argparse
import json
import os
import re
import shutil
import subprocess
import sys
import venv

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
BUILD, DIST = os.path.join(ROOT, "build"), os.path.join(ROOT, "dist")
VENV = os.path.join(BUILD, "venv")
PYTHON = os.path.join(VENV, "Scripts", "python.exe")
FFMPEG = os.path.join(BUILD, "ffmpeg", "ffmpeg.exe")
MEDIA = os.path.join(ROOT, "tests", "media")  # videos of every kind
LOCKS = [os.path.join(ROOT, n)
         for n in ("requirements-build.lock", "requirements.lock")]

VERSION = """VSVersionInfo(
  ffi=FixedFileInfo(filevers=({nums}), prodvers=({nums}), mask=0x3f, flags=0,
                    OS=0x40004, fileType=1, subtype=0, date=(0, 0)),
  kids=[StringFileInfo([StringTable("040904B0", [
          StringStruct("FileDescription", "Reliquary"),
          StringStruct("FileVersion", "{v}"),
          StringStruct("InternalName", "Reliquary"),
          StringStruct("LegalCopyright", "GPL-2.0-or-later"),
          StringStruct("OriginalFilename", "Reliquary.exe"),
          StringStruct("ProductName", "Reliquary"),
          StringStruct("ProductVersion", "{v}")])]),
        VarFileInfo([VarStruct("Translation", [1033, 1200])])])
"""


def app_version():
    with open(os.path.join(ROOT, "reliquary", "__init__.py"), encoding="utf-8") as f:
        return re.search(r'__version__ = "([^"]+)"', f.read())[1]


def own_python():
    """build/venv with the locked libraries; made anew when a lock changes."""
    mark, want = os.path.join(VENV, "locks"), ""
    for path in LOCKS:
        with open(path, encoding="utf-8") as f:
            want += f.read()
    want += sys.version
    try:
        with open(mark, encoding="utf-8") as f:
            if f.read() == want:
                return
    except OSError:
        pass
    print("build/venv: the locked libraries…", flush=True)
    venv.create(VENV, clear=True, with_pip=True)
    for path in LOCKS:
        subprocess.run([PYTHON, "-m", "pip", "install", "--quiet",
                        "--disable-pip-version-check", "--require-hashes",
                        "--no-deps", "--only-binary", ":all:",
                        # PyPI has only its source: built with the locked
                        # setuptools, nothing fetched on the side
                        "--no-binary", "proxy-tools", "--no-build-isolation",
                        "-r", path],
                       check=True)
    with open(mark, "w", encoding="utf-8") as f:
        f.write(want)


UPDATED = "9999.1"


def fake_update(libs):
    """gallery-dl and yt-dlp as «Обновить загрузчики» leaves them for the
    next start, under a version no real one has."""
    packages = os.path.join(VENV, "Lib", "site-packages")
    for project, module in (("gallery-dl", "gallery_dl"), ("yt-dlp", "yt_dlp")):
        new = os.path.join(libs, project + ".next")
        shutil.copytree(os.path.join(packages, module), os.path.join(new, module),
                        ignore=shutil.ignore_patterns("__pycache__"))
        info = os.path.join(new, f"{module}-{UPDATED}.dist-info")
        os.makedirs(info)
        with open(os.path.join(info, "METADATA"), "w", encoding="utf-8") as f:
            f.write(f"Metadata-Version: 2.1\nName: {project}\nVersion: {UPDATED}\n")
        with open(os.path.join(new, ".ok"), "w", encoding="utf-8") as f:
            f.write(UPDATED)


def selftest(exe, folder, links=()):
    """Twice: as it is, then with updated loaders waiting for it."""
    shutil.rmtree(folder, ignore_errors=True)
    os.makedirs(folder)
    if not run_selftest(exe, folder, "run", links):
        return False
    fake_update(os.path.join(folder, "appdata", "Reliquary", "libs"))
    got = run_selftest(exe, folder, "run-updated", links)
    used = got and got["info"]["versions"]["loaders"]
    ok = bool(got) and all(used[p]["updated"] and used[p]["version"] == UPDATED
                           for p in ("gallery-dl", "yt-dlp"))
    print("  ok   updated loaders are used" if ok else f"  FAIL updated loaders: {used}")
    return ok


def samples():
    """The videos; the folders beside them are streams for the tests."""
    paths = [os.path.join(MEDIA, n) for n in sorted(os.listdir(MEDIA))
             if not n.startswith("sound.")]
    return [p for p in paths if os.path.isfile(p)]


def run_selftest(exe, folder, name, links):
    env = dict(os.environ, LOCALAPPDATA=os.path.join(folder, "appdata"))
    # no Python and no ffmpeg of this computer within its reach
    windows = os.environ.get("SystemRoot", r"C:\Windows")
    env["PATH"] = os.pathsep.join([os.path.join(windows, "System32"), windows])
    for var in [v for v in env if v.startswith("PYTHON")]:
        del env[var]
    work = os.path.join(folder, name)
    code = subprocess.run([exe, "--selftest", work, *samples(), *links], env=env,
                          cwd=folder, timeout=600).returncode
    with open(os.path.join(work, "selftest.json"), encoding="utf-8") as f:
        got = json.load(f)
    for line in got["passed"]:
        print("  ok  ", line)
    for what, why in got["failed"].items():
        print("  FAIL", what, "\n" + why)
    if code and got["ok"]:
        print(f"  FAIL it ended with {code:#x}")
    return got if code == 0 and got["ok"] and got["frozen"] else None


def size(folder):
    return sum(os.path.getsize(os.path.join(r, f))
               for r, _, fs in os.walk(folder) for f in fs)


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--ffmpeg", help="an ffmpeg.exe to put into the build "
                    "(otherwise build/ffmpeg/ffmpeg.exe)",
                    default=FFMPEG if os.path.isfile(FFMPEG) else None)
    ap.add_argument("--links", nargs="+", default=[], metavar="URL",
                    help="also download these posts / videos, to check the "
                         "build against the real internet")
    args = ap.parse_args()
    if args.ffmpeg and os.path.basename(args.ffmpeg).lower() != "ffmpeg.exe":
        ap.error("--ffmpeg: a file named ffmpeg.exe")
    out = os.path.join(DIST, "Reliquary")
    # a portable copy keeps its vaults in here: never build over them
    if any(os.path.exists(os.path.join(out, n))
           for n in ("portable", "vault", "vaults")):
        sys.exit(f"{out} holds a portable copy's files: move it away first")
    os.makedirs(BUILD, exist_ok=True)
    own_python()
    version = app_version()
    nums = ", ".join((re.findall(r"\d+", version) + ["0"] * 4)[:4])
    info = os.path.join(BUILD, "version.txt")
    with open(info, "w", encoding="utf-8") as f:
        f.write(VERSION.format(nums=nums, v=version))
    env = dict(os.environ, RELIQUARY_VERSION_FILE=info)
    env.pop("RELIQUARY_FFMPEG", None)
    env.pop("PYTHONPATH", None)
    if args.ffmpeg:
        env["RELIQUARY_FFMPEG"] = os.path.realpath(args.ffmpeg)
    if os.path.isdir(out):
        shutil.rmtree(out)
    subprocess.run([PYTHON, "-m", "PyInstaller", "--noconfirm", "--log-level",
                    "WARN", "--distpath", DIST, "--workpath",
                    os.path.join(BUILD, "work"),
                    os.path.join(ROOT, "tools", "reliquary.spec")],
                   check=True, env=env, cwd=ROOT)
    shutil.copy(os.path.join(ROOT, "LICENSE"), os.path.join(out, "LICENSE.txt"))
    subprocess.run([PYTHON, "-I", os.path.join(ROOT, "tools", "licenses.py"),
                    os.path.join(out, "THIRD-PARTY.txt"),
                    *(["--ffmpeg"] if args.ffmpeg else [])], check=True)
    exe = os.path.join(out, "Reliquary.exe")
    print(f"{exe}: {version}, {size(out) / 2 ** 20:.0f} MB", flush=True)
    if not args.ffmpeg:
        print("no ffmpeg inside (tools/build.py says how to get it): not checked")
    elif not selftest(exe, os.path.join(BUILD, "selftest"), args.links):
        sys.exit("the build does not work")


if __name__ == "__main__":
    main()
