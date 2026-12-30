"""Files from the computer (Скачать → «С компьютера»): a run like any other,
only that the files come from the disk.
"""
import hashlib
import os
from datetime import datetime

from .. import media
from ..sites import LOCAL
from .grab import Stop

# what the app can show (a .gif may be animated)
IMAGES = {"jpg", "jpeg", "png", "webp", "avif", "bmp", "gif"}
VIDEOS = {"mp4", "m4v", "mov", "webm"}
SHOWN_DUPES = 10  # names of files that were there already, in the log
CHUNK = 1 << 20
LABEL = LOCAL["title"]


def import_list(paths, skip=()):
    """Picked files / folders -> [(file, collection name)]. A folder's
    files (subfolders too) go to a collection named by the folder's path
    from the picked one: "Арт", "Арт / Кошки". Folders in skip (the app's
    own vaults) are never walked."""
    skip = {os.path.normcase(os.path.abspath(d)) for d in skip}
    out = []
    for path in map(os.path.abspath, paths):
        if os.path.isfile(path):
            out.append((path, os.path.basename(os.path.dirname(path))))
            continue
        base = os.path.dirname(path.rstrip("\\/")) or path
        for root, dirs, names in os.walk(path):  # (nothing, if it is gone)
            dirs[:] = sorted(d for d in dirs if not d.startswith(".")
                             and os.path.normcase(os.path.join(root, d))
                             not in skip)
            coll = os.path.relpath(root, base).replace(os.sep, " / ")
            out += [(os.path.join(root, n), "Импорт" if coll == "." else coll)
                    for n in sorted(names)]
    return out


def _chunks(path):
    with open(path, "rb") as f:
        yield from iter(lambda: f.read(CHUNK), b"")


def _key(path):
    """The same file always gets the same key, so it never goes in twice."""
    digest = hashlib.sha256()
    for chunk in _chunks(path):
        digest.update(chunk)
    return f"lc:{digest.hexdigest()[:24]}:1"


class Importer:
    def _import(self, paths, delete, skip):
        """Picked files / folders into the vault. A folder becomes a
        collection of its name. With delete, the originals that are safely in
        the vault (saved index) are removed afterwards, not to the bin."""
        files, say = import_list(paths, skip or ()), self.state.say
        self.state.source = LABEL
        say(f"{LABEL}: файлов в выбранном — {len(files)}")
        safe, other, before = [], 0, self.state.new
        had, back = [], []  # already in the vault / waiting in the trash
        by_coll = {}  # collection name -> keys; written once, at the end:
        #               every change of a collection saves the whole index
        try:
            for path, coll in files:
                if self.state.stop:
                    break
                ext = os.path.splitext(path)[1][1:].lower()
                if ext not in IMAGES | VIDEOS:
                    other += 1
                    continue
                try:
                    key, how = self._import_one(path, ext)
                except Stop:
                    break
                except Exception as exc:
                    self.state.failed += 1
                    say(f"Не импортировался {path}: {exc}", "error")
                    continue
                if how == "had":
                    had.append(path)
                elif how == "trash":
                    back.append(key)
                if coll:
                    by_coll.setdefault(coll, []).append(key)
                safe.append(path)
        finally:
            if back:  # before the collections: a trashed key can't join one
                self.vault.restore_items(back)
            self._to_collections(by_coll)
        if other:
            say(f"{LABEL}: пропущено файлов — {other} (не картинки и не видео "
                "или формат, который приложение не показывает)", "warning")
        self._import_report(had, back, self.state.new - before)
        self.state.per_source[LABEL] = self.state.new - before
        if delete and safe:
            self.vault.save_index(force=True)
            self._remove_originals(safe)

    def _to_collections(self, by_coll):
        """{a collection's name: what goes into it} -> {name: its id}. There
        may be none called so yet."""
        ids = {c["name"]: cid for cid, c in self.vault.collections().items()}
        for name, keys in by_coll.items():
            if name not in ids:
                ids[name] = self.vault.edit_collection("create", name=name)
            self.vault.edit_collection("add", ids[name], keys=keys)
        return ids

    def _remove_originals(self, paths):
        removed = 0
        for path in paths:
            try:
                os.remove(path)
                removed += 1
            except OSError as exc:
                self.state.say(f"Не удалился оригинал {path}: {exc}", "warning")
        self.state.say(f"{LABEL}: удалено оригиналов — {removed}")

    def _import_report(self, had, back, new):
        """What the import did with each file, so the same file dropped
        again doesn't look like it was lost: the log and the page's toast
        (state.result)."""
        for path in had[:SHOWN_DUPES]:
            self.state.say(f"Уже в сейфе: {os.path.basename(path)}")
        if len(had) > SHOWN_DUPES:
            self.state.say(f"…и ещё уже в сейфе: {len(had) - SHOWN_DUPES}")
        parts = [f"добавлено {new}"]
        if had:
            parts.append(f"уже были в сейфе {len(had)} — второй раз не добавлены")
        if back:
            parts.append(f"вернул из корзины {len(back)}")
        self.state.say(f"{LABEL}: " + " · ".join(parts),
                       "warning" if had and not new and not back else "info")
        self.state.result = {"job": "import", "new": new, "had": len(had),
                             "back": len(back)}

    def _import_one(self, path, ext):
        """One file into the vault -> (its key, "new" | "had" | "trash"):
        "trash" — it waits in the trash, the caller brings it back."""
        key = _key(path)
        # "already there" only when its file really is: the caller may delete
        # the original on the strength of this answer
        if self.vault.blob_exists(key):
            self.state.skipped += 1
            return key, "had"
        if self.vault.trashed_blob_exists(key):
            return key, "trash"
        self._check_room(os.path.getsize(path))
        kind, head = "video", None
        if ext in IMAGES:
            with open(path, "rb") as f:
                head = f.read()
            kind = "gif" if ext == "gif" and media.is_animated(head) else "image"
        mtime = datetime.fromtimestamp(os.path.getmtime(path))
        meta = {"key": key, "site": LOCAL["id"], "source": "import",
                "account": "", "post_id": key.split(":")[1], "num": 1,
                "count": 1, "author": os.path.basename(os.path.dirname(path)),
                "author_name": "", "text": "", "tags": [],
                "date": mtime.isoformat(timespec="seconds"), "url": "",
                "filename": os.path.basename(path), "kind": kind, "ext": ext,
                "mime": media.MIME.get(ext, "application/octet-stream"),
                "w": None, "h": None, **self._place()}
        with self._incoming(meta) as write:
            for chunk in _chunks(path):
                write(chunk)
        self._thumb(meta, head)
        self.vault.add_item(meta)
        self.state.new += 1
        return key, "new"
