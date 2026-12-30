"""Does dist/release work on a computer that never saw Reliquary?

Installs, updates and removes the program for real, for the current user: so
only on GitHub's throw-away machines (.github/workflows/build.yml).

    python tools/try_release.py <folder for what it saw>
"""
import ctypes
import glob
import json
import os
import shutil
import subprocess
import sys
import time
import zipfile

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from reliquary import instance  # noqa: E402

RELEASE = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                       "dist", "release")
LOCAL = os.environ.get("LOCALAPPDATA", "")
APP = os.path.join(LOCAL, "Programs", "Reliquary")
DATA = os.path.join(LOCAL, "Reliquary")
MENU = os.path.join(os.environ.get("APPDATA", ""), "Microsoft", "Windows",
                    "Start Menu", "Programs", "Reliquary.lnk")
QUIET = ["/VERYSILENT", "/SUPPRESSMSGBOXES", "/NORESTART"]


def one(pattern):
    found = glob.glob(os.path.join(RELEASE, pattern))
    assert len(found) == 1, (pattern, found)
    return found[0]


def selftest(exe, folder, *release):
    code = subprocess.run([exe, "--selftest", folder, *release], timeout=600).returncode
    with open(os.path.join(folder, "selftest.json"), encoding="utf-8") as f:
        got = json.load(f)
    assert code == 0 and got["ok"], got["failed"]


def screenshot(path):
    from PIL import ImageGrab
    try:
        ImageGrab.grab().save(path)
    except OSError as exc:
        print("  no screenshot:", exc)


def appears(home, proc=None, seconds=60):
    until = time.time() + seconds
    while not (window := instance.find(home)):
        assert time.time() < until and (proc is None or proc.poll() is None), "no window"
        time.sleep(.3)
    return window


def updates_itself(exe, home, work, release):
    """The program starts what replaces it, closes, and the new one opens."""
    old = os.path.join(os.path.dirname(exe), "_internal", "of-an-older-version.pyd")
    open(old, "wb").close()
    selftest(exe, work, release)
    window = appears(home, seconds=180)
    assert os.path.isfile(exe) and not os.path.exists(old)
    time.sleep(6)
    assert not os.path.exists(os.path.join(home, "update")), "leftovers"
    ctypes.windll.user32.PostMessageW(ctypes.c_void_p(window), 0x10, 0, 0)
    until = time.time() + 60
    while not instance.hold(instance.name_of(home)):  # until it has ended
        assert time.time() < until
        time.sleep(.3)
    instance.release()


def start(exe, home, picture):
    """As a double click does. -> (process, its window)"""
    proc = subprocess.Popen([exe])
    window = appears(home, proc)
    time.sleep(6)  # the page draws itself
    screenshot(picture)
    from ctypes import wintypes
    user32, at, free = ctypes.windll.user32, wintypes.RECT(), wintypes.RECT()
    user32.GetWindowRect(ctypes.c_void_p(window), ctypes.byref(at))
    user32.SystemParametersInfoW(0x30, 0, ctypes.byref(free), 0)  # SPI_GETWORKAREA
    assert at.left >= free.left and at.top >= free.top and \
        at.right <= free.right and at.bottom <= free.bottom, "off the screen"
    return proc, window


def close(proc, window):
    ctypes.windll.user32.PostMessageW(ctypes.c_void_p(window), 0x10, 0, 0)
    assert proc.wait(60) == 0


def main(out):
    if os.environ.get("GITHUB_ACTIONS") != "true":
        sys.exit("only on GitHub: it installs and removes Reliquary here")
    assert not os.path.exists(DATA) and not os.path.exists(APP)
    os.makedirs(out, exist_ok=True)
    work = os.path.join(os.environ["RUNNER_TEMP"], "try")
    setup = one("*-setup.exe")
    exe = os.path.join(APP, "Reliquary.exe")

    print("the installer's window")
    proc = subprocess.Popen([setup, "/LANG=ru"])
    time.sleep(8)
    screenshot(os.path.join(out, "setup.png"))
    subprocess.run(["taskkill", "/F", "/T", "/PID", str(proc.pid)],
                   capture_output=True)
    proc.wait(30)

    print("installs without administrator rights, and works")
    subprocess.run([setup, *QUIET], check=True, timeout=300)
    assert os.path.isfile(exe) and os.path.isfile(MENU)
    for name in ("LICENSE.txt", "THIRD-PARTY.txt"):
        assert os.path.isfile(os.path.join(APP, name)), name
    selftest(exe, os.path.join(work, "installed"))
    proc, window = start(exe, DATA, os.path.join(out, "installed.png"))
    assert not os.path.exists(os.path.join(APP, "vault"))

    print("a second start shows the first, an update waits for it to close")
    assert subprocess.run([exe], timeout=30).returncode == 0
    assert proc.poll() is None
    assert subprocess.run([setup, *QUIET], timeout=300).returncode != 0
    assert proc.poll() is None
    close(proc, window)

    print("an update replaces the program and leaves the vaults alone")
    vault = os.path.join(DATA, "vault", "vault.json")
    os.makedirs(os.path.dirname(vault), exist_ok=True)
    with open(vault, "w", encoding="utf-8") as f:
        f.write("pretend")
    old = os.path.join(APP, "_internal", "of-an-older-version.pyd")
    open(old, "wb").close()
    subprocess.run([setup, *QUIET], check=True, timeout=300)
    assert os.path.isfile(exe) and not os.path.exists(old)

    print("«Обновить» does the same from inside, and opens the new one")
    updates_itself(exe, DATA, os.path.join(work, "update-installed"), setup)

    print("so does the removal")
    subprocess.run([os.path.join(APP, "unins000.exe"), *QUIET], check=True, timeout=300)
    until = time.time() + 60  # it finishes from a copy of itself
    while os.path.exists(APP) and time.time() < until:
        time.sleep(.5)
    assert not os.path.exists(APP), os.listdir(APP)
    assert not os.path.exists(MENU)
    with open(vault, encoding="utf-8") as f:
        assert f.read() == "pretend"
    shutil.rmtree(DATA)

    print("the portable one keeps everything in its own folder")
    with zipfile.ZipFile(one("*-portable.zip")) as z:
        z.extractall(work)
    home = os.path.join(work, "Reliquary")
    selftest(os.path.join(home, "Reliquary.exe"), os.path.join(work, "portable"))
    close(*start(os.path.join(home, "Reliquary.exe"), home,
                 os.path.join(out, "portable.png")))
    with open(os.path.join(home, "mine.txt"), "w") as f:
        f.write("stays")
    updates_itself(os.path.join(home, "Reliquary.exe"), home,
                   os.path.join(work, "update-portable"), one("*-portable.zip"))
    assert os.path.isfile(os.path.join(home, "mine.txt"))
    assert os.path.isfile(os.path.join(home, "portable"))
    assert not os.path.exists(DATA)  # (its window was found by its own folder)
    print("all of it works")


if __name__ == "__main__":
    main(sys.argv[1])
