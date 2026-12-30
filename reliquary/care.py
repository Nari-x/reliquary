"""Looking after the vault: a check that every stored file still decrypts
(with repair from the backup), and re-encryption under a new master key.

Both walk the whole vault, so they run in a thread with a state the page
polls, like a download or a backup.
"""
import os
import shutil
import time

from . import crypto
from .jobs import Job, State
from .places import patiently
from .vault import Vault

MAX_SHOWN = 100  # damaged files listed on the page; the count is always whole


def _why(exc):
    if isinstance(exc, FileNotFoundError):
        return "missing"
    return "corrupt" if isinstance(exc, crypto.CorruptBlob) else "unreadable"


class CheckState(State):
    def __init__(self, what=None):
        State.__init__(
            self, what=what,  # "vault" | "backup" | "repair"; None: never run
            bytes=0,
            broken=[],        # {"key", "part", "why", "blob", ...}
            fixed=0,          # repair: taken from the backup or rebuilt
            behind=0,         # backup: files of the vault it doesn't have
            orphans=0, orphan_bytes=0)

    def snapshot(self):
        out = State.snapshot(self)
        out["broken_files"] = sum(b["part"] == "file" for b in self.broken)
        out["broken_thumbs"] = len(self.broken) - out["broken_files"]
        out["broken"] = [{k: b[k] for k in ("key", "part", "why", "site",
                                            "name", "url", "trashed")}
                         for b in self.broken[:MAX_SHOWN]]
        return out


class Checker(Job):
    """vault: every file and preview (the trash too) is read to the end.
    backup: the same for the mirror copy, plus what it is missing.
    repair: damaged files of the last vault check are taken from the
    backup when its copy is good, damaged previews are made again."""

    def __init__(self, vault, rethumb=None):
        self.vault = vault
        self.rethumb = rethumb  # item -> bool: make its preview again
        Job.__init__(self)

    def fresh(self, what=None, copy_dir=None):
        state = CheckState(what)
        if what == "repair":
            state.broken = self.state.broken
        return state

    def forget(self):
        """The check's result no longer describes the vault (another vault
        was opened, or files changed)."""
        if not self.running:
            self.state = self.fresh()

    def work(self, st, what, copy_dir=None):
        if what == "repair":
            self._repair(st, copy_dir)
        else:
            self._check(st, copy_dir)

    @staticmethod
    def _entries(vault):
        """[(item, "file" | "thumb", blob id)], the trash included."""
        out = []
        for item in [*vault.items(), *vault.trash_items()]:
            out.append((item, "file", item["blob"]))
            if item.get("thumb"):
                out.append((item, "thumb", item["thumb"]))
        return out

    def _check(self, st, copy_dir):
        vault = self.vault
        if copy_dir:
            if not os.path.isfile(os.path.join(copy_dir, "index.lv")):
                raise RuntimeError("В этой папке нет бэкапа этого сейфа — "
                                   "сначала сделай бэкап")
            try:
                target = Vault.peek(copy_dir, vault.master)
            except (crypto.CorruptBlob, ValueError, OSError):
                raise RuntimeError(
                    "Список файлов бэкапа не открывается ключом этого сейфа: "
                    "бэкап от другого сейфа, сделан до перешифровки или "
                    "повреждён. Сделай бэкап заново") from None
        else:
            target = vault
        entries = self._entries(target)
        st.total = len(entries)
        for item, part, blob_id in entries:
            if st.stop:
                return
            try:
                st.bytes += crypto.check_file(vault.master,
                                              target.blob_path(blob_id))
            except (OSError, crypto.CorruptBlob) as exc:
                st.broken.append({
                    "key": item["key"], "part": part, "why": _why(exc),
                    "blob": blob_id, "site": item.get("site", ""),
                    "name": item.get("filename") or item.get("author_name")
                    or item.get("author") or "", "url": item.get("url") or "",
                    "trashed": "trashed" in item, "kind": item.get("kind")})
            st.done += 1
        if copy_dir:
            have = target.referenced()
            st.behind = sum(1 for b in vault.referenced() if b not in have
                            or not os.path.isfile(target.blob_path(b)))
        else:
            orphans = vault.orphans()
            st.orphans = len(orphans)
            st.orphan_bytes = sum(os.path.getsize(p) for p in orphans
                                  if os.path.isfile(p))

    def _repair(self, st, copy_dir):
        st.total = len(st.broken)
        left = []
        # files before previews: a preview is only made again from a file
        # that is healthy (or has just been brought back)
        for entry in sorted(st.broken, key=lambda b: b["part"] != "file"):
            if st.stop:
                left.append(entry)
                continue
            if self._from_backup(entry["blob"], copy_dir) \
                    or self._rebuild(entry, left):
                st.fixed += 1
            else:
                left.append(entry)
            st.done += 1
        st.broken = left

    def _from_backup(self, blob_id, copy_dir):
        if not copy_dir:
            return False
        vault = self.vault
        source = os.path.join(copy_dir, "blobs", blob_id[:2], blob_id + ".lv")
        path = vault.blob_path(blob_id)
        try:
            crypto.check_file(vault.master, source)  # a good copy only
            os.makedirs(os.path.dirname(path), exist_ok=True)
            shutil.copy2(source, path + ".new")
            patiently(os.replace, path + ".new", path)
            return True
        except (OSError, crypto.CorruptBlob):
            return False

    def _rebuild(self, entry, left):
        """A damaged preview of a healthy file is simply made again."""
        if entry["part"] != "thumb" or entry["trashed"] or not self.rethumb \
                or any(b["key"] == entry["key"] and b["part"] == "file"
                       for b in left):
            return False
        try:
            return bool(self.rethumb(entry["key"]))
        except Exception:
            return False


class Rekey(Job):
    """Rewrites every blob under the new master key (Vault.begin_rekey made
    it), then lets the vault drop the old one. Can be stopped at any file:
    it carries on from there after the next unlock."""

    def __init__(self, vault):
        self.vault = vault
        Job.__init__(self)

    def fresh(self):
        return State(skipped=0, ok=False)  # skipped: damaged, left as is

    def start(self):
        return bool(self.vault.rekeying) and Job.start(self)

    def work(self, st):
        files = self.vault.blob_files()
        st.total = len(files)
        busy = self._pass(st, files)
        for _ in range(5):  # a file open in the viewer: try it again
            if not busy or st.stop:
                break
            time.sleep(2)
            busy = self._pass(st, busy, count=False)
        if st.stop:
            return
        if busy:
            raise RuntimeError(
                f"Не удалось перезаписать файлов: {len(busy)} (заняты "
                "или нет доступа). Перешифровка продолжится после "
                "следующего входа")
        self.vault.finish_rekey()
        st.ok = True

    def _pass(self, st, files, count=True):
        busy = []
        for path in files:
            if st.stop:
                break
            try:
                size = os.path.getsize(path)
                free = shutil.disk_usage(os.path.dirname(path)).free
                if free < size + (64 << 20):
                    raise RuntimeError(
                        "Не хватает места на диске: для перешифровки нужно "
                        "свободное место под самый большой файл")
                self.vault.rekey_file(path)
            except FileNotFoundError:
                pass
            except crypto.CorruptBlob:
                st.skipped += 1
            except OSError:
                busy.append(path)
                continue
            if count:
                st.done += 1
        return busy
