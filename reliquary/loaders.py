"""«Обновить загрузчики»: fresh gallery-dl and yt-dlp from PyPI without
reinstalling the app. Sites change often, and a new gallery-dl / yt-dlp
is the usual cure.

They go to <data>\\libs\\<project>\\ — not the shared Python, not the
program folder (it may be read-only) — and at the next start that folder
goes first on sys.path (activate). An update is only staged as
<project>.next (complete once its ".ok" file, written last, is there):
the running app keeps importing site modules lazily from the version it
started with, so the files under it are never swapped while it runs.

Every wheel is checked against the sha256 PyPI lists for it, comes from
files.pythonhosted.org over https, must be pure Python ("py3-none-any"),
and every name inside it must stay inside its folder. A version that
fails to import at start is dropped and the built-in one is used. yt-dlp is
tried this way only once per version (TRIED): it takes ~0.35 s, and most
launches never need it.
"""
import hashlib
import importlib
import importlib.util
import io
import os
import re
import shutil
import sys
import zipfile
from importlib import metadata

from .places import patiently

PROJECTS = {"gallery-dl": "gallery_dl", "yt-dlp": "yt_dlp"}
INDEX = "https://pypi.org/pypi/{}/json"
FILES = "https://files.pythonhosted.org/"
MAX_WHEEL = 30 * 1024 * 1024      # yt-dlp is ~3 MB
MAX_UNPACKED = 200 * 1024 * 1024
TIMEOUT = 30
RESET = ".reset"  # «Вернуть встроенные»: libs is emptied at the next start
EAGER = {"gallery_dl"}  # imported at every start anyway
TRIED = ".tried"  # holds the Python it imported under: another one, a new try


def libs_dir(data_home):
    return os.path.join(data_home, "libs")


def _key(version):
    return tuple(int(x) for x in re.findall(r"\d+", version or "0"))


def _dist_version(folder):
    """The version of an unpacked wheel, by its .dist-info folder."""
    try:
        names = os.listdir(folder)
    except OSError:
        return None
    for name in names:
        m = re.fullmatch(r"[^-]+-(.+)\.dist-info", name)
        if m:
            return m.group(1)
    return None


def _complete(folder):
    return os.path.isfile(os.path.join(folder, ".ok"))


def _tried(folder):
    try:
        with open(os.path.join(folder, TRIED), encoding="utf-8") as f:
            return f.read() == sys.version
    except (OSError, ValueError):
        return False


def _set_tried(folder):
    try:
        with open(os.path.join(folder, TRIED), "w", encoding="utf-8") as f:
            f.write(sys.version)
    except OSError:
        pass  # tried again at the next start


def _origin(module):
    """The file a module is (or would be) imported from, without importing."""
    mod = sys.modules.get(module)
    if mod is not None:
        return getattr(mod, "__file__", "") or ""
    try:
        spec = importlib.util.find_spec(module)
    except (ImportError, ValueError):
        return ""
    return (spec and spec.origin) or ""


def _forget_module(module):
    for name in [n for n in sys.modules
                 if n == module or n.startswith(module + ".")]:
        del sys.modules[name]


def activate(libs, log=print):
    """At start, before gallery-dl / yt-dlp are imported. A staged update
    takes the old one's place; each updated loader goes first on
    sys.path, and one that fails to import is removed (the built-in one
    stays). Returns {project: version} of what is used from libs."""
    used = {}
    if not os.path.isdir(libs):
        return used
    if os.path.exists(os.path.join(libs, RESET)):
        shutil.rmtree(libs, ignore_errors=True)
        return used
    for project, module in PROJECTS.items():
        cur = os.path.join(libs, project)
        nxt, old = cur + ".next", cur + ".old"
        shutil.rmtree(old, ignore_errors=True)
        if _complete(nxt):
            try:
                if os.path.isdir(cur):
                    patiently(os.rename, cur, old)
                patiently(os.rename, nxt, cur)
            except OSError:
                pass
            shutil.rmtree(old, ignore_errors=True)
        shutil.rmtree(nxt, ignore_errors=True)  # half-written: dropped
        if not _complete(cur):
            continue
        sys.path.insert(0, cur)
        if module not in EAGER and _tried(cur):
            used[project] = _dist_version(cur)
            continue
        try:
            importlib.import_module(module)
            if module == "gallery_dl":  # what the app uses right away, and
                importlib.import_module("gallery_dl.extractor")
                importlib.import_module("gallery_dl.job")
                importlib.import_module(__package__ + ".gdl")  # puts in it
            _set_tried(cur)
            used[project] = _dist_version(cur)
        except Exception as exc:  # noqa: BLE001 (any breakage: the built-in)
            sys.path.remove(cur)
            _forget_module(module)
            if module == "gallery_dl":  # what was put into that one
                _forget_module(__package__ + ".gdl")
            shutil.rmtree(cur, ignore_errors=True)
            log(f"{project} из обновления не запустился ({exc}) — "
                "работает встроенный")
    return used


def status(libs):
    """{project: {"version": in use now, "updated": from libs, "next":
    staged for the next start}, "reset": «Вернуть встроенные» pending}."""
    out = {}
    for project, module in PROJECTS.items():
        try:
            version = metadata.version(project)
        except metadata.PackageNotFoundError:
            version = ""
        origin = _origin(module)
        updated = bool(origin) and os.path.abspath(origin).startswith(
            os.path.abspath(os.path.join(libs, project)) + os.sep)
        nxt = os.path.join(libs, project + ".next")
        out[project] = {"version": version, "updated": updated,
                        "next": _dist_version(nxt) if _complete(nxt) else None}
    out["reset"] = os.path.exists(os.path.join(libs, RESET))
    return out


def update(libs, proxy=None, session=None):
    """Check PyPI and stage what is newer. One row per project:
    {"name", "was", "latest", "status": fresh | staged | error, "error"}."""
    if session is None:
        import requests
        session = requests.Session()
    proxies = {"http": proxy, "https": proxy} if proxy else None
    try:
        os.remove(os.path.join(libs, RESET))  # updating again: keep them
    except OSError:
        pass
    now = status(libs)
    rows = []
    for project, module in PROJECTS.items():
        was = now[project]["next"] or now[project]["version"]
        row = {"name": project, "was": was, "latest": "", "status": "error",
               "error": ""}
        rows.append(row)
        try:
            resp = session.get(INDEX.format(project), timeout=TIMEOUT,
                               proxies=proxies)
            resp.raise_for_status()
            data = resp.json()
            latest = str(data["info"]["version"])
            row["latest"] = latest
            if _key(latest) <= _key(was):
                row["status"] = "fresh"
                continue
            wheel = next((u for u in data.get("urls") or []
                          if u.get("packagetype") == "bdist_wheel"
                          and str(u.get("filename", "")).endswith(
                              "-py3-none-any.whl")
                          and not u.get("yanked")), None)
            if wheel is None:
                raise ValueError("на PyPI нет готового пакета для этой версии")
            url, digest = str(wheel.get("url", "")), \
                str((wheel.get("digests") or {}).get("sha256", "")).lower()
            if not url.startswith(FILES) or not re.fullmatch(r"[0-9a-f]{64}",
                                                             digest):
                raise ValueError("странный адрес или контрольная сумма")
            body = _download(session, url, proxies)
            if hashlib.sha256(body).hexdigest() != digest:
                raise ValueError("контрольная сумма не сошлась — файл "
                                 "испорчен или подменён")
            _stage(libs, project, module, body, latest)
            row["status"] = "staged"
        except Exception as exc:  # noqa: BLE001 (shown on the page)
            row["error"] = str(exc)[:300]
    return rows


def _download(session, url, proxies):
    resp = session.get(url, timeout=TIMEOUT, proxies=proxies, stream=True)
    resp.raise_for_status()
    body = bytearray()
    for chunk in resp.iter_content(256 * 1024):
        body += chunk
        if len(body) > MAX_WHEEL:
            resp.close()
            raise ValueError("файл подозрительно большой")
    return bytes(body)


def _stage(libs, project, module, body, version):
    nxt = os.path.join(libs, project + ".next")
    shutil.rmtree(nxt, ignore_errors=True)
    os.makedirs(nxt)
    root = os.path.realpath(nxt)
    try:
        with zipfile.ZipFile(io.BytesIO(body)) as zf:
            infos = zf.infolist()
            if sum(i.file_size for i in infos) > MAX_UNPACKED:
                raise ValueError("архив подозрительно большой")
            if not any(i.filename.startswith(module + "/") for i in infos):
                raise ValueError(f"в архиве нет {module}")
            for info in infos:
                # a real wheel never points outside itself: reject it whole
                dest = os.path.realpath(os.path.join(nxt, info.filename))
                if not dest.startswith(root + os.sep):
                    raise ValueError("странный путь внутри архива")
            for info in infos:
                top = info.filename.split("/")[0]
                # the package and its metadata; scripts and .data: not needed
                if top != module and not top.endswith(".dist-info"):
                    continue
                dest = os.path.realpath(os.path.join(nxt, info.filename))
                if info.is_dir():
                    os.makedirs(dest, exist_ok=True)
                    continue
                os.makedirs(os.path.dirname(dest), exist_ok=True)
                with zf.open(info) as src, open(dest, "wb") as out:
                    shutil.copyfileobj(src, out)
        if _key(_dist_version(nxt)) != _key(version):
            raise ValueError("в архиве не та версия")
        with open(os.path.join(nxt, ".ok"), "w", encoding="utf-8") as f:
            f.write(version)
    except BaseException:
        shutil.rmtree(nxt, ignore_errors=True)
        raise


def reset(libs):
    """«Вернуть встроенные»: the files in use can't go while the app runs,
    so libs is emptied at the next start."""
    if not os.path.isdir(libs):
        return False
    for project in PROJECTS:
        shutil.rmtree(os.path.join(libs, project + ".next"), ignore_errors=True)
    with open(os.path.join(libs, RESET), "w", encoding="utf-8"):
        pass
    return True
