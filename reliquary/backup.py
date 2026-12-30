"""Mirror the vault folder into <target>\\Reliquary backup.

The vault is already encrypted, so the copy is safe on a flash drive or in a
synced cloud folder. Only new/changed blobs are copied; blobs deleted from
the vault are removed from the copy, so it stays an exact mirror.

Restore brings such a copy back as a vault of this app (a new computer, a
dead disk): from the lock screen, with the copy's password.
"""
import json
import os
import shutil
import time

from . import crypto
from .jobs import Job, State, room_for
from .places import patiently
from .vault import Locked

NAME = "Reliquary backup"
SKIP = (".part", ".tmp", ".new")  # unfinished files of the app itself
# kept in the copy: which master key its blobs were copied under. After a
# re-encryption every blob is a new file of the same name and size, and
# the copy has to take them all again.
MARK = "copy.json"


def _copy_key(dest):
    try:
        with open(os.path.join(dest, MARK), encoding="utf-8") as f:
            return json.load(f).get("key")
    except (OSError, ValueError, AttributeError):
        return None


def folder_for(vault):
    """The first vault gets the plain folder name; each extra one gets its
    own, else two vaults backed up to one place would delete each other's
    blobs (the copy is a mirror)."""
    suffix = "" if vault.root == vault.ui_root else f" {os.path.basename(vault.root)}"
    return NAME + suffix


def _files_of(folder, skip=SKIP):
    """{path inside it: whole path}"""
    out = {}
    for root, _, names in os.walk(folder):
        for name in names:
            if not name.endswith(skip):
                path = os.path.join(root, name)
                out[os.path.relpath(path, folder)] = path
    return out


class Backup(Job):
    def __init__(self, vault):
        self.vault = vault
        Job.__init__(self)

    def fresh(self, target=None):
        return State(copied=0, removed=0, bytes=0, dest=None)

    def work(self, st, target):
        st.dest = dest = os.path.join(target, folder_for(self.vault))
        try:
            self.vault.save_index(force=True)
        except Locked:  # str(Locked()) is empty: say what happened
            raise RuntimeError("Сейф заблокирован — открой его и запусти "
                               "бэкап снова") from None
        key = crypto.key_id(self.vault.master)
        wanted = _files_of(self.vault.root)
        todo = self._todo(wanted, dest, key)
        os.makedirs(dest, exist_ok=True)
        room_for(sum(size for *_, size in todo), dest)
        st.total = len(todo)
        for path, other, size in todo:
            os.makedirs(os.path.dirname(other), exist_ok=True)
            shutil.copy2(path, other + ".tmp")
            patiently(os.replace, other + ".tmp", other)
            st.copied += 1
            st.done += 1
            st.bytes += size
        # what the vault has no more leaves the copy too, and so does what
        # a copy cut short has left behind
        for rel, path in _files_of(os.path.join(dest, "blobs"), ()).items():
            if os.path.join("blobs", rel) not in wanted:
                os.remove(path)
                st.removed += 1
        with open(os.path.join(dest, MARK + ".tmp"), "w",
                  encoding="utf-8") as f:
            json.dump({"key": key}, f)
        patiently(os.replace, os.path.join(dest, MARK + ".tmp"),
                  os.path.join(dest, MARK))
        try:
            self.vault.set_meta(last_backup=time.time())
        except Locked:
            pass  # locked meanwhile: the copy itself is complete

    def _todo(self, wanted, dest, key):
        """[(file, where it goes, size)] the copy doesn't have yet: blobs
        first, the index last, so a cut-off copy still opens fine."""
        known = _copy_key(dest)
        # copies made before the mark existed: fine unless the vault has
        # been re-encrypted since
        same_key = known == key or (
            known is None and not self.vault.index.get("rekeyed"))
        todo = []
        for rel, path in wanted.items():
            other = os.path.join(dest, rel)
            size = os.path.getsize(path)
            # blobs never change in place, except all at once by a
            # re-encryption: then only a blob with the very same header (a
            # copy cut short and started again) is already there
            if rel.startswith("blobs") and os.path.isfile(other) \
                    and os.path.getsize(other) == size \
                    and (same_key or crypto.same_blob(path, other)):
                continue
            todo.append((path, other, size))
        todo.sort(key=lambda t: not t[0].endswith(".lv")
                  or os.path.basename(t[0]) in ("index.lv", "settings.lv"))
        return todo


def find_copies(folder):
    """Backups in the picked folder: the folder itself, or the
    "Reliquary backup…" folders inside it (the drive was picked)."""
    def is_vault(path):
        return os.path.isfile(os.path.join(path, "vault.json"))

    if is_vault(folder):
        return [folder]
    try:
        names = sorted(os.listdir(folder))
    except OSError:
        return []
    return [os.path.join(folder, n) for n in names
            if n.startswith(NAME)
            and is_vault(os.path.join(folder, n))]


class Restore(Job):
    def fresh(self, source=None, dest=None):
        return State(bytes=0, ok=False)

    def work(self, st, source, dest):
        # copied next to the vault folders first and moved in whole at the
        # end, vault.json last: a half-copied folder is never taken for a vault
        tmp = os.path.join(os.path.dirname(dest),
                           f".lv-restore-{os.getpid()}-{int(time.time())}")
        try:
            files = sorted(_files_of(source).items(),
                           key=lambda f: f[0] == "vault.json")
            st.total = len(files)
            os.makedirs(tmp)
            room_for(sum(os.path.getsize(p) for _, p in files), tmp)
            for rel, path in files:
                target = os.path.join(tmp, rel)
                os.makedirs(os.path.dirname(target), exist_ok=True)
                shutil.copy2(path, target)
                st.done += 1
                st.bytes += os.path.getsize(path)
            self._move_in(tmp, dest)
            st.ok = True
        finally:
            shutil.rmtree(tmp, ignore_errors=True)

    @staticmethod
    def _move_in(tmp, dest):
        if not os.path.isdir(dest):
            os.makedirs(os.path.dirname(dest), exist_ok=True)
            patiently(os.rename, tmp, dest, 10)  # it was copied for long
            return
        # the first vault's folder is there already (ui.json)
        for name in sorted(os.listdir(tmp), key=lambda n: n == "vault.json"):
            if name == "ui.json" and os.path.exists(os.path.join(dest, name)):
                continue  # this computer's theme and language stay
            shutil.move(os.path.join(tmp, name), os.path.join(dest, name))
