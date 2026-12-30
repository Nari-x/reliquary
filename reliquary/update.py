"""«Проверить обновления»: a newer Reliquary from its releases on GitHub.

Only on the button, through the proxy in settings. What comes is trusted for
its signature, not for where it lay: SHA256SUMS.txt of a release is signed
(Ed25519) with a key that is on the author's computer only (tools/sign.py),
never on GitHub, and KEYS has its public half. So neither someone else in the
GitHub account nor anyone on the way can hand out a program of their own. The
version is part of the signed file names: an old release can't pass for a new
one either.

How the files get replaced depends on how the program got here:
  setup     the installer, run quietly; it waits for this program to close
            and starts the new one (tools/reliquary.iss)
  portable  the new program, unpacked next to the old one, does it: waits for
            the old to close, swaps the files, starts itself from the old
            place (finish). The vaults in the same folder are not touched.
  page      run by Python, or no key yet: only the release's page
"""
import base64
import ctypes
import hashlib
import os
import re
import shutil
import subprocess
import sys
import threading
import time
import zipfile

from . import __version__, places

REPO = "Nari-x/reliquary"
LATEST = f"https://api.github.com/repos/{REPO}/releases/latest"
PAGE = f"https://github.com/{REPO}/releases"
FILES = f"https://github.com/{REPO}/releases/download/"
# public keys (hex) whose signature is accepted; `python tools/sign.py new`
# writes the first one
KEYS = ("7e62099c6a36f5c0c11f50dbcdfe034308b0cf366c4735e2302d5630d90f6365",)
SUMS, SIGNATURE = "SHA256SUMS.txt", "SHA256SUMS.txt.sig"
NAMES = {"setup": "Reliquary-{}-setup.exe", "portable": "Reliquary-{}-portable.zip"}
MAX_FILE = 500 * 1024 * 1024
MAX_UNPACKED = 2 * 1024 ** 3
TIMEOUT = 30
FOLDER = "update"  # in the data folder; emptied at the next start


class Stopped(Exception):
    pass


def key_of(version):
    """1.10 > 1.9, and 1.0 is 1.0.0."""
    parts = [int(x) for x in version.split(".")]
    while parts and not parts[-1]:
        parts.pop()
    return tuple(parts)


def kind():
    if not places.frozen() or not KEYS:
        return "page"
    folder = places.program_dir()
    if places.portable(folder):
        return "portable"
    # unpacked by hand, without the "portable" file: not the installer's
    return "setup" if os.path.isfile(os.path.join(folder, "unins000.exe")) else "page"


# --- what there is ---------------------------------------------------------

def check(session, proxies=None, current=__version__):
    """-> {"current", "version", "newer", "notes", "date", "page", "kind"};
    version "" when nothing has been released yet."""
    out = {"current": current, "version": "", "newer": False, "notes": "",
           "date": "", "page": PAGE, "kind": kind(), "size": 0}
    resp = session.get(LATEST, timeout=TIMEOUT, proxies=proxies, headers={
        "Accept": "application/vnd.github+json", "User-Agent": "Reliquary"})
    if resp.status_code == 404:
        return out
    resp.raise_for_status()
    data = resp.json()
    m = re.fullmatch(r"v?(\d{1,6}(?:\.\d{1,6}){1,3})", str(data.get("tag_name")))
    if not m:
        raise ValueError("странный номер версии")
    version = m[1]
    sizes = {a.get("name"): a.get("size") for a in data.get("assets") or []
             if isinstance(a, dict)}
    size = sizes.get(NAMES.get(out["kind"], "").format(version))
    out.update(version=version, newer=key_of(version) > key_of(current),
               notes=str(data.get("body") or "").replace("\r", "")[:6000],
               date=str(data.get("published_at") or "")[:10],
               page=f"{PAGE}/tag/{data['tag_name']}",
               size=size if isinstance(size, int) else 0)
    return out


# --- the download ------------------------------------------------------------

def _get(session, url, proxies, limit, write, stopped=lambda: False):
    resp = session.get(url, timeout=TIMEOUT, proxies=proxies, stream=True,
                       headers={"User-Agent": "Reliquary"})
    with resp:
        resp.raise_for_status()
        if not str(resp.url).startswith("https://"):
            raise ValueError("странный адрес или контрольная сумма")
        got = 0
        for chunk in resp.iter_content(256 * 1024):
            if stopped():
                raise Stopped()
            got += len(chunk)
            if got > limit:
                raise ValueError("файл подозрительно большой")
            write(chunk)


def signed(sums, signature, keys=None):
    """Is it signed with one of our keys?"""
    from cryptography.exceptions import InvalidSignature
    from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey
    try:
        raw = base64.b64decode(signature.strip(), validate=True)
    except ValueError:
        return False
    for key in KEYS if keys is None else keys:
        try:
            Ed25519PublicKey.from_public_bytes(bytes.fromhex(key)).verify(raw, sums)
            return True
        except InvalidSignature:
            continue
    return False


def sum_of(sums, name):
    for line in sums.decode("utf-8", "replace").splitlines():
        m = re.fullmatch(r"([0-9a-f]{64})  (\S+)", line)
        if m and m[2] == name:
            return m[1]
    raise ValueError("в выпуске нет нужного файла")


def digest(path):
    with open(path, "rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest()


def fetch(session, version, how, folder, proxies=None, progress=lambda n: None,
          stopped=lambda: False):
    """The release's file for this kind of program, checked -> its path."""
    base, name = f"{FILES}v{version}/", NAMES[how].format(version)
    sums, signature = bytearray(), bytearray()
    _get(session, base + SUMS, proxies, 100_000, sums.extend, stopped)
    _get(session, base + SIGNATURE, proxies, 10_000, signature.extend, stopped)
    if not signed(bytes(sums), bytes(signature)):
        raise ValueError("подпись не сошлась — файл не от автора Reliquary, "
                         "ничего не тронуто")
    want = sum_of(bytes(sums), name)
    os.makedirs(folder, exist_ok=True)
    path = os.path.join(folder, name)
    if os.path.isfile(path) and digest(path) == want:
        return path
    done = 0
    try:
        with open(path + ".part", "wb") as f:
            def write(chunk):
                nonlocal done
                f.write(chunk)
                done += len(chunk)
                progress(done)
            _get(session, base + name, proxies, MAX_FILE, write, stopped)
        if digest(path + ".part") != want:
            raise ValueError("контрольная сумма не сошлась — файл испорчен "
                             "или подменён")
        places.patiently(os.replace, path + ".part", path)
    finally:
        if os.path.exists(path + ".part"):
            os.remove(path + ".part")
    return path


def unpack(path, folder):
    """The portable .zip -> folder/new/Reliquary."""
    new = os.path.join(folder, "new")
    shutil.rmtree(new, ignore_errors=True)
    root = os.path.realpath(new)
    with zipfile.ZipFile(path) as z:
        infos = z.infolist()
        if sum(i.file_size for i in infos) > MAX_UNPACKED:
            raise ValueError("архив подозрительно большой")
        for info in infos:
            if not os.path.realpath(os.path.join(new, info.filename)).startswith(
                    os.path.join(root, "Reliquary") + os.sep):
                raise ValueError("странный путь внутри архива")
        z.extractall(new)
    out = os.path.join(new, "Reliquary")
    if not os.path.isfile(os.path.join(out, "Reliquary.exe")):
        raise ValueError("в выпуске нет нужного файла")
    return out


# --- the replacement -------------------------------------------------------

def start(args, cwd):
    """A program that outlives this one. PyInstaller leaves marks for its own
    child processes (environment, DLL folder): the new program is not one."""
    env = {k: v for k, v in os.environ.items()
           if not k.startswith(("_PYI", "_MEI", "WEBVIEW2_"))}
    env["PYINSTALLER_RESET_ENVIRONMENT"] = "1"
    if sys.platform == "win32":
        ctypes.windll.kernel32.SetDllDirectoryW(None)
    return subprocess.Popen(args, cwd=cwd, env=env, close_fds=True)


def launch(how, path, folder):
    """Start what replaces the program; it waits for this one to close."""
    if how == "setup":
        return start([path, "/SILENT", "/SP-", "/SUPPRESSMSGBOXES", "/NORESTART",
                      "/UPDATE=1"], folder)
    new = unpack(path, folder)
    return start([os.path.join(new, "Reliquary.exe"), "--finish-update",
                  places.program_dir(), str(os.getpid())], folder)


def _wait_for(pid, seconds):
    """Until that process ends. -> False: it is still there."""
    if sys.platform != "win32":
        return True
    kernel32 = ctypes.WinDLL("kernel32")
    kernel32.OpenProcess.restype = ctypes.c_void_p
    kernel32.WaitForSingleObject.argtypes = (ctypes.c_void_p, ctypes.c_uint32)
    kernel32.CloseHandle.argtypes = (ctypes.c_void_p,)
    handle = kernel32.OpenProcess(0x100000, False, pid)  # SYNCHRONIZE
    if not handle:
        return True
    try:
        return kernel32.WaitForSingleObject(handle, int(seconds * 1000)) == 0
    finally:
        kernel32.CloseHandle(handle)


def swap(source, target, wait=10):
    """The new program's files (source) take the place of the old one's in
    target. First they are all copied next to them, so a full disk changes
    nothing; then only renames, undone if one of them fails."""
    names = [n for n in sorted(os.listdir(source)) if n != "portable"]
    old = os.path.join(target, FOLDER, "old")
    shutil.rmtree(old, ignore_errors=True)
    os.makedirs(old)
    new = [os.path.join(target, n + ".new") for n in names]
    try:
        for name, path in zip(names, new):
            src = os.path.join(source, name)
            if os.path.isdir(path):
                shutil.rmtree(path)
            (shutil.copytree if os.path.isdir(src) else shutil.copy2)(src, path)
        undo = []
        try:
            for name, path in zip(names, new):
                place, kept = os.path.join(target, name), os.path.join(old, name)
                if os.path.exists(place):
                    places.patiently(os.rename, place, kept, wait)
                    undo.append((kept, place))
                places.patiently(os.rename, path, place, wait)
                undo.append((place, path))
        except OSError:
            for now, before in reversed(undo):
                places.patiently(os.rename, now, before, wait)
            raise
    finally:
        for path in new:
            if os.path.isdir(path):
                shutil.rmtree(path, ignore_errors=True)
            elif os.path.exists(path):
                os.remove(path)


def finish(target, pid, say):
    """`Reliquary.exe --finish-update <old program's folder> <its process>`,
    run from the unpacked new version."""
    target = os.path.abspath(target)
    exe = os.path.join(target, "Reliquary.exe")
    if not places.portable(target) or not os.path.isfile(exe):
        raise SystemExit("--finish-update: not a portable Reliquary")
    try:
        if not _wait_for(pid, 120):
            raise OSError("Reliquary is still running")
        swap(places.program_dir(), target)
    except OSError as exc:
        say(exc)  # the old version is whole: it starts below
    start([exe], target)


def clean(home):
    """At a normal start: what an update left behind. The program that did
    it may still be closing: tried for a while, on a thread."""
    folder = os.path.join(home, FOLDER)
    if not os.path.isdir(folder):
        return None

    def work():
        for _ in range(20):
            shutil.rmtree(folder, ignore_errors=True)
            if not os.path.exists(folder):
                return
            time.sleep(1)
    thread = threading.Thread(target=work, daemon=True, name="update-clean")
    thread.start()
    return thread


class Updater:
    """The download on a thread, then the program closes (close(), given by
    run.py) and what was downloaded takes its place."""

    def __init__(self, home):
        self.folder = os.path.join(home, FOLDER)
        self.found = None      # the last check()
        self.close = None
        self.busy = lambda: None  # a reason not to close now, or None
        self._thread = None
        self._stop = threading.Event()
        self.state = {"stage": "idle", "done": 0, "total": 0, "error": ""}

    @property
    def running(self):
        return self._thread is not None and self._thread.is_alive()

    def start(self, session, proxies):
        self._stop.clear()
        self.state = {"stage": "download", "done": 0,
                      "total": self.found["size"], "error": ""}
        self._thread = threading.Thread(
            target=self._run, args=(session, proxies, dict(self.found)),
            daemon=True, name="update")
        self._thread.start()

    def stop(self):
        self._stop.set()

    def _run(self, session, proxies, found):
        st = self.state
        try:
            path = fetch(session, found["version"], found["kind"], self.folder,
                         proxies, lambda n: st.update(done=n), self._stop.is_set)
            why = self.busy()
            if why:  # something began meanwhile; the file stays for next time
                raise ValueError(why)
            st["stage"] = "restart"
            launch(found["kind"], path, self.folder)
            self.close()
        except Stopped:
            st["stage"] = "idle"
        except Exception as exc:  # noqa: BLE001 (shown on the page)
            st.update(stage="error", error=str(exc)[:300])
