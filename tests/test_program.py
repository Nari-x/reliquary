"""The program itself: its first start, its second one, what stands beside it."""
import ctypes
import os
import subprocess
import sys

from common import PW, PW2, ROOT, needs, new_app, raises, test, tmp, windows_speaks
from reliquary import instance, media, places, vault
from reliquary.api import about
from reliquary.server import ApiError, App


@test
def first_start_speaks_the_language_of_windows():
    real = vault.system_lang
    assert windows_speaks() in ("ru", "en")
    try:
        vault.system_lang = lambda: "en"
        app = App(os.path.join(tmp, "lang", "vault"))
        assert app.vault.ui_lang() == "en"  # the very first screen
        app.api_create({"password": PW})
        vault.system_lang = lambda: "ru"   # kept, not asked again
        assert app.vault.ui_lang() == "en"
        app.api_settings({"lang": "ru"})
        vault.system_lang = lambda: "en"   # the choice wins
        assert app.vault.ui_lang() == "ru"
        # a vault from before that: it has always been in Russian
        os.remove(os.path.join(app.vault.root, "ui.json"))
        assert app.vault.ui_lang() == "ru"
        app.api_lock(None)
        app.api_create({"password": PW2})   # one more vault changes nothing
        assert app.vault.ui_lang() == "ru"
    finally:
        vault.system_lang = real


@test
def second_start_shows_the_first_window():
    """Two programs on one vaults folder would overwrite each other's index."""
    needs(sys.platform == "win32", "Windows")
    home = os.path.join(tmp, "one", "Reliquary")
    os.makedirs(home)
    other = subprocess.Popen(
        [sys.executable, "-c", "import sys; from reliquary import instance; "
         "print(instance.hold(instance.name_of(sys.argv[1])), flush=True); input()",
         home], cwd=ROOT,
        stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True)
    shown = []
    try:
        assert other.stdout.readline().strip() == "True"
        # it has no window (yet): waited for, then told
        assert instance.only_one(home, wait=0, show=shown.append) == "busy"
        # the same folder spelled otherwise is the same one, another is not
        assert instance.name_of(home.upper() + "\\") == instance.name_of(home)
        assert instance.only_one(home + "2", wait=0, show=shown.append) == "first"
        user32, _ = instance._windows()
        user32.CreateWindowExW.restype = ctypes.c_void_p
        user32.DestroyWindow.argtypes = (ctypes.c_void_p,)
        window = user32.CreateWindowExW(0, "STATIC", "x", 0, 0, 0, 1, 1,
                                        None, None, None, None)  # never visible
        assert window and instance.find(home) is None
        instance.mark(window, home)
        assert instance.only_one(home, wait=0, show=shown.append) == "shown"
        assert shown == [window], (shown, window)
        user32.DestroyWindow(window)
    finally:
        other.kill()
        other.wait()
    assert instance.only_one(home, wait=5) == "first"  # gone with its process


@test
def program_and_its_files_when_built():
    """Run by Python: the folder of run.py. Built: the .exe's folder is the
    program's (a portable copy's vaults go there), what came along is
    inside, and the build's own ffmpeg goes before PATH."""
    assert os.path.isfile(os.path.join(places.program_dir(), "run.py"))
    assert os.path.isfile(places.bundled("reliquary.ico"))
    folder = os.path.join(tmp, "built")
    inside = os.path.join(folder, "_internal")
    os.makedirs(inside)
    outside, real = media.ffmpeg(), sys.executable
    try:
        sys.frozen, sys._MEIPASS = True, inside
        sys.executable = os.path.join(folder, "Reliquary.exe")
        assert places.program_dir() == os.path.abspath(folder)
        assert media.ffmpeg() == outside  # none inside: the one in PATH
        own = os.path.join(inside, "ffmpeg.exe" if sys.platform == "win32" else "ffmpeg")
        open(own, "wb").close()
        assert media.ffmpeg() == own
    finally:
        del sys.frozen, sys._MEIPASS
        sys.executable = real


@test
def support_links_only_when_set():
    """«Поддержать»: hidden while the addresses are empty; once set, the
    page may open exactly those, and nothing else new."""
    app = new_app("support")
    real = about.SUPPORT
    try:
        assert app.api_about(None)["support"] == []
        page = "https://support.example/someone"
        raises(ApiError, app.api_open, {"url": page})
        about.SUPPORT = [("One", page), ("Another", "")]
        assert app.api_about(None)["support"] == [{"name": "One", "url": page}]
        assert app.api_open({"url": page})["ok"]
        raises(ApiError, app.api_open, {"url": page + "-else"})
        raises(ApiError, app.api_open, {"url": ""})
    finally:
        about.SUPPORT = real
        app.shutdown()
