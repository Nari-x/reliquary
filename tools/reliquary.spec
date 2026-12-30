# PyInstaller recipe of Reliquary.exe: run by tools/build.py, not by hand.
# A folder, not one file: nothing unpacks itself into %TEMP% at every start
# (slower, and antiviruses like it less).
import os
import sys

from PyInstaller.utils.hooks import collect_submodules, copy_metadata

ROOT = os.path.dirname(SPECPATH)
FFMPEG = os.environ.get("RELIQUARY_FFMPEG")
# what is in it and from which sources, as build.sh wrote it down
ABOUT = FFMPEG and os.path.join(os.path.dirname(FFMPEG), "ffmpeg.txt")

# «Обновить загрузчики» brings newer gallery-dl / yt-dlp, which may use
# standard modules today's ones don't: the whole standard library goes in,
# without its tests and its own tools
NOT_NEEDED = {"tkinter", "_tkinter", "turtle", "turtledemo", "idlelib", "test",
              "ensurepip", "venv", "lib2to3", "pydoc_data", "antigravity", "this"}
stdlib = []
for name in sorted(sys.stdlib_module_names - NOT_NEEDED):
    try:
        spec = __import__("importlib.util").util.find_spec(name)
    except (ImportError, ValueError):
        continue
    if spec is None:  # another system's module
        continue
    stdlib.append(name)
    if spec.submodule_search_locations:
        stdlib += collect_submodules(
            name, filter=lambda n: ".test" not in n and "__main__" not in n,
            on_error="ignore")

a = Analysis(
    [os.path.join(ROOT, "run.py")],
    pathex=[ROOT],
    datas=[(os.path.join(ROOT, "reliquary", "ui"), "reliquary/ui"),
           (os.path.join(ROOT, "reliquary.ico"), ".")]
    + ([(ABOUT, ".")] if ABOUT and os.path.isfile(ABOUT) else [])
    # «О программе» and the loaders' update read the versions from these
    + [d for n in ("gallery-dl", "yt-dlp", "cryptography", "Pillow", "pywebview")
       for d in copy_metadata(n)],
    binaries=[(FFMPEG, ".")] if FFMPEG else [],
    # gallery-dl and yt-dlp find their site modules by name, at run time
    hiddenimports=stdlib + collect_submodules("gallery_dl")
    + collect_submodules("yt_dlp", filter=lambda n: "__pyinstaller" not in n),
    excludes=sorted(NOT_NEEDED | {"setuptools", "pkg_resources", "pip"}),
)
exe = EXE(
    PYZ(a.pure), a.scripts, exclude_binaries=True, name="Reliquary",
    icon=os.path.join(ROOT, "reliquary.ico"), console=False, upx=False,
    version=os.environ["RELIQUARY_VERSION_FILE"],
)
COLLECT(exe, a.binaries, a.datas, name="Reliquary", upx=False)
