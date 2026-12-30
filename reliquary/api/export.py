"""Out of the vault: into a folder, one archive, or the clipboard."""
import contextlib
import csv
import io
import json
import os
import re
import time
import zipfile

from .. import clip, media
from ..places import patiently
from ..vault import post_of, utf8
from .asks import ApiError, keys_of

WIN_RESERVED = {"CON", "PRN", "AUX", "NUL", *(f"COM{i}" for i in range(1, 10)),
                *(f"LPT{i}" for i in range(1, 10))}


def safe_name(name):
    name = re.sub(r'[<>:"/\\|?*\x00-\x1f]', "_", name).strip(" .")[:120] or "_"
    # an author called "con" or "nul" can't be a folder on Windows
    if name.split(".")[0].upper() in WIN_RESERVED:
        name = "_" + name
    return name


def _write(path, pieces):
    """A file, whole or not at all: one that breaks off half way neither
    stays there nor takes the place of a good one."""
    try:
        with open(path + ".part", "wb") as f:
            for piece in pieces:
                f.write(piece)
        patiently(os.replace, path + ".part", path)
    except BaseException:
        with contextlib.suppress(OSError):
            os.remove(path + ".part")
        raise


# --- info.csv ----------------------------------------------------------------

def _cell(value):
    """A cell of info.csv. One that starts with = + - @ is a formula to a
    spreadsheet, and authors, tags and texts are not ours: with an
    apostrophe in front it is plain text."""
    if isinstance(value, list):
        value = ", ".join(value)
    if isinstance(value, str) and re.match(r"\s*[=+\-@＝＋－＠]", value):
        return "'" + value
    return value


def _list_separator():
    """What parts a table's columns in this Windows (";" in the Russian
    one). Excel cuts a .csv by it wherever it stands: with another one in
    the file a cell could begin in the middle of somebody's text."""
    try:
        import winreg
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER,
                            r"Control Panel\International") as key:
            mark = winreg.QueryValueEx(key, "sList")[0]
    except (ImportError, OSError):
        mark = ","
    return mark if mark in (",", ";", "\t", "|") else ","


def _table(rows):
    table = io.StringIO()
    w = csv.DictWriter(table, list(rows[0]) if rows else ["file"],
                       delimiter=_list_separator())
    w.writeheader()
    w.writerows({name: _cell(value) for name, value in row.items()}
                for row in rows)
    return utf8("\ufeff" + table.getvalue())  # the mark Excel knows UTF-8 by


class Export:
    """Files out of the vault."""

    def api_export(self, body):
        """The picked files (keys), or a whole collection (coll): that one
        always as an archive, the others when asked to (zip)."""
        coll = body.get("coll")
        if coll is not None:
            colls = self.vault.collections()
            if coll not in colls:
                raise ApiError("Подборка не найдена", 404)
            keys, title = set(colls[coll]["keys"]), colls[coll]["name"]
        else:
            keys, title = set(keys_of(body)), body.get("title") or "Reliquary"
        target = self.vault.settings.get("export_dir") or ""
        if not target:
            raise ApiError("Не задана папка экспорта (Настройки)")
        items = [self._readable(i) if i["site"] == "note" else i
                 for i in self.vault.items() if i["key"] in keys]
        if coll is not None or body.get("zip"):
            out = self._export_zip(items, target, str(title))
        else:
            out = self._export_files(items, target)
        if out["done"]:
            with contextlib.suppress(Exception):
                os.startfile(target)
        return {"ok": True, "dir": target, **out}

    def _export_name(self, item):
        """-> (folder: <site>/<author>, or notes for the user's records;
        name; extension; is it a gif to be made of a silent video?)"""
        site = safe_name(item.get("origin") or item["site"]) \
            if item["site"] == "other" else item["site"]
        folder = "notes" if item["site"] == "note" else \
            f"{site}/{safe_name(item.get('author') or 'unknown')}"
        # an imported file goes out under its own name again
        stem = safe_name(os.path.splitext(item["filename"])[0]
                         if item.get("filename") else
                         f"{item.get('post_id') or post_of(item)}_{item.get('num', 1)}")
        ext = re.sub(r"\W", "", item.get("ext") or "")[:8] or "bin"
        gif = item["kind"] == "gif" and ext != "gif" and bool(
            self.vault.settings.get("export_gif") and media.ffmpeg())
        return folder, stem, "gif" if gif else ext, gif

    def _pieces(self, item, gif, sound=False):
        """The file as it goes out, a piece at a time. sound: a damaged one
        fails before its first piece."""
        if gif:
            with self.lend(item["blob"]) as url:
                yield media.video_to_gif(url)
        elif item["site"] == "note":
            yield utf8(item["text"])
        else:
            with self.vault.open_blob(item["blob"]) as r:
                if sound:
                    r.check()
                yield from r.iter_range(0, r.size)

    def _export_files(self, items, target):
        done, failed = 0, []
        for item in items:
            folder, stem, ext, gif = self._export_name(item)
            folder = os.path.join(target, *folder.split("/"))
            path = os.path.join(folder, f"{stem}.{ext}")
            # two different imported files can share a folder and a name
            # (from different places on the disk): don't let one replace
            # the other in the export
            if item.get("filename") and os.path.isfile(path) \
                    and os.path.getsize(path) != item.get("size"):
                path = os.path.join(
                    folder, f"{stem}_{safe_name(item['post_id'])[:6]}.{ext}")
            try:
                os.makedirs(folder, exist_ok=True)
                _write(path, self._pieces(item, gif))
                done += 1
            except Exception as exc:
                failed.append(f"{item.get('url') or stem}: {exc}")
        return {"done": done, "failed": failed}

    def _export_zip(self, items, target, title):
        """One .zip: the files (stored, not squeezed: pictures and videos
        don't get smaller) plus info.json and info.csv — who, where from,
        tags, the note, the post's text. Written under a temporary name and
        renamed at the end, so a broken-off export leaves no half archive."""
        if not items:
            raise ApiError("Нечего экспортировать")
        os.makedirs(target, exist_ok=True)
        name = f"{safe_name(title)[:60]} {time.strftime('%Y-%m-%d %H-%M')}"
        path, n = os.path.join(target, name + ".zip"), 1
        while os.path.exists(path):
            n += 1
            path = os.path.join(target, f"{name} ({n}).zip")
        failed, info, used = [], [], set()
        try:
            with zipfile.ZipFile(path + ".part", "w", zipfile.ZIP_STORED) as zf:
                for item in items:
                    folder, stem, ext, gif = self._export_name(item)
                    arc, k = f"{folder}/{stem}.{ext}", 1
                    while arc.lower() in used:
                        k += 1
                        arc = f"{folder}/{stem}_{k}.{ext}"
                    try:
                        # nothing can be taken out of an archive again
                        pieces = self._pieces(item, gif, sound=True)
                        first = next(pieces, b"")
                        used.add(arc.lower())
                        with zf.open(arc, "w", force_zip64=True) as out:
                            out.write(first)
                            for piece in pieces:
                                out.write(piece)
                    except Exception as exc:
                        failed.append(f"{item.get('url') or arc}: {exc}")
                        continue
                    info.append(self._info(item, arc))
                zf.writestr("info.json", utf8(json.dumps(
                    info, ensure_ascii=False, indent=1)))
                zf.writestr("info.csv", _table(info))
            patiently(os.replace, path + ".part", path)
        except BaseException:
            with contextlib.suppress(OSError):
                os.remove(path + ".part")
            raise
        return {"done": len(info), "failed": failed,
                "file": os.path.basename(path)}

    @staticmethod
    def _info(item, arc):
        marks = [f"{int(m['t']) // 60}:{int(m['t']) % 60:02} {m['text']}"
                 if "t" in m else f"{m['text']} ({m['x']:.0%}, {m['y']:.0%})"
                 for m in item.get("marks") or ()]
        return {"file": arc, "site": item.get("origin") or item["site"],
                "author": item.get("author") or "",
                "author_name": item.get("author_name") or "",
                "url": item.get("url") or "",
                "post_id": str(item.get("post_id") or ""),
                "date": item.get("date") or "",
                "tags": item.get("tags") or [],
                "my_tags": item.get("my_tags") or [],
                "note": item.get("note") or "", "marks": marks,
                "fav": bool(item.get("fav")),
                "text": item.get("text") or ""}

    COPY_MAX = 200 * 1024 * 1024  # bigger "pictures" go out by the export

    def api_copy(self, body):
        """One picture onto the clipboard (see clip.py: kept out of the
        clipboard history, cleared when the vault locks)."""
        key = body.get("key")
        item = self.vault.item(key) if isinstance(key, str) else None
        if not item:
            raise ApiError("Файл не найден")
        if media.is_video_file(item):
            raise ApiError("Видео в буфер обмена не копируется — для него есть «Экспорт»")
        if (item.get("size") or 0) > self.COPY_MAX:
            raise ApiError("Файл слишком большой для буфера обмена — сохрани его «Экспортом»")
        with self.vault.open_blob(item["blob"]) as r:
            data = r.read_all()
        try:
            frame = clip.copy_picture(data)
        except clip.ClipError as exc:
            raise ApiError(str(exc)) from None
        return {"ok": True, "frame": frame}
