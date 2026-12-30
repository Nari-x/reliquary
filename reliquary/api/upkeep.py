"""Looking after the vault: its backup, the check and the repair, the
re-encryption, a vault back out of a backup. The work is in backup.py and
care.py.
"""
import contextlib
import os
import secrets

from .. import backup, dupes, media
from ..vault import Vault
from .asks import ApiError, inside


class Upkeep:
    """Long jobs that keep the files safe."""

    def _backup_dir(self):
        return (self.vault.settings.get("backup_dir") or "").strip()

    def _backup_copy(self):
        """Where this vault's backup lies (None: no folder set / not there)."""
        target = self._backup_dir()
        dest = os.path.join(target, backup.folder_for(self.vault))
        return dest if target and os.path.isdir(dest) else None

    def api_backup(self, body):
        target = (body.get("dir") or "").strip() or self._backup_dir()
        if not target:
            raise ApiError("Не задана папка для бэкапа")
        # not into a vault, and not next to the extra vaults either: a copy
        # there has a vault.json and would count as one more vault that the
        # same password opens
        target = os.path.abspath(target)
        if any(inside(target, os.path.abspath(d))
               for d in (self.vault.root, self.home, self.extra_dir)):
            raise ApiError("Бэкап нельзя класть внутрь самого хранилища")
        if not os.path.isdir(target):
            raise ApiError("Папка не найдена (флешка подключена?)")
        with self._alone():
            self.backup.start(target)
        return {"ok": True}

    # --- Настройки → «Проверка сейфа» ------------------------------------------

    def api_check(self, body):
        """vault / backup / repair / forget / orphans / stop"""
        action, st = body.get("action"), self.checker.state
        if action == "stop":
            self.checker.stop()
            return {"ok": True}
        with self._alone():
            if action == "vault":
                self.checker.start("vault")
            elif action == "backup":
                if not self._backup_dir():
                    raise ApiError("Не задана папка для бэкапа")
                copy_dir = self._backup_copy()
                if not copy_dir:
                    raise ApiError("Бэкап не найден (флешка подключена?)")
                self.checker.start("backup", copy_dir)
            elif action == "repair" and st.what == "backup":
                return self._repair_copy(st)
            elif action == "repair":
                if st.what not in ("vault", "repair") or not st.broken:
                    raise ApiError("Сначала проверь сейф")
                self.checker.start("repair", self._backup_copy())
            elif action == "forget":
                return self._forget_damaged(st)
            elif action == "orphans":
                return self._remove_orphans(st)
            else:
                raise ApiError("Неизвестное действие")
        return {"ok": True}

    def _repair_copy(self, st):
        """Damaged files of the copy: dropped from it, and a backup run
        copies them again (it only takes what the copy lacks)."""
        copy_dir = self._backup_copy()
        if not copy_dir or not st.broken:
            raise ApiError("Сначала проверь бэкап")
        for entry in st.broken:
            with contextlib.suppress(OSError):
                os.remove(os.path.join(copy_dir, "blobs", entry["blob"][:2],
                                       entry["blob"] + ".lv"))
        self.checker.forget()
        self.backup.start(self._backup_dir())
        return {"ok": True, "backup": True}

    def _forget_damaged(self, st):
        if st.what not in ("vault", "repair"):
            raise ApiError("Сначала проверь сейф")
        files = [b for b in st.broken if b["part"] == "file"]
        done = self.vault.forget_items(
            [b["key"] for b in files if not b["trashed"]])
        done += self.vault.purge_trash([b["key"] for b in files if b["trashed"]])
        gone = {b["key"] for b in files}
        st.broken = [b for b in st.broken if b["key"] not in gone]
        return {"ok": True, "done": done}

    def _remove_orphans(self, st):
        if st.what != "vault":
            raise ApiError("Сначала проверь сейф")
        done = 0
        for path in self.vault.orphans():
            with contextlib.suppress(OSError):
                os.remove(path)
                done += 1
        st.orphans = st.orphan_bytes = 0
        return {"ok": True, "done": done}

    def _rethumb(self, key):
        """Make a file's preview again (the check found it damaged)."""
        item = self.vault.item(key)
        if item is None:
            return False
        size = {}
        if media.is_video_file(item):
            with self.lend(item["blob"]) as url:
                thumb = media.video_thumb(url)
        else:
            with self.vault.open_blob(item["blob"]) as r:
                thumb, size["w"], size["h"] = media.image_thumb(r.read_all())
        if not thumb:
            return False
        old = item.get("thumb")
        self.vault.update_items([key], thumb=self.vault.put_bytes(thumb),
                                phash=dupes.dhash(thumb), **size)
        if old:
            self.vault.remove_blob(old)
        return True

    # --- re-encryption, restore ------------------------------------------------

    def api_rekey(self, body):
        """Carry on / pause a re-encryption (it starts with a password
        change, see api_password)."""
        if body.get("action") == "stop":
            self.rekey.stop()
            return {"ok": True}
        if not self.vault.rekeying:
            raise ApiError("Перешифровка не начата")
        with self._starting:
            why = None if self.rekey.running else self._running()
            if why:
                raise ApiError(why)
            self.rekey.start()
        return {"ok": True}

    def api_restore(self, body):
        """Lock screen → «Восстановить из бэкапа»: a backup folder becomes
        a vault here; its own password proves it is the user's."""
        if self.vault.unlocked:
            raise ApiError("Сначала заблокируй открытый сейф")
        folder, pw = body.get("dir"), body.get("password") or ""
        if not isinstance(folder, str) or not folder.strip():
            raise ApiError("Укажи папку с бэкапом")
        folder = os.path.abspath(folder.strip().strip('"'))
        if any(inside(folder, os.path.abspath(d))
               for d in (self.home, self.extra_dir)):
            raise ApiError("Это папка самого хранилища, а не бэкап")
        copies = backup.find_copies(folder)
        if not copies:
            raise ApiError("В этой папке нет бэкапа Reliquary (нужна папка "
                           "«Reliquary backup» или та, где она лежит)")
        self._throttle()
        source = next((c for c in copies if Vault(c).check_password(pw)), None)
        if source is None:
            self._failed_try()
            raise ApiError("Пароль не подходит к этому бэкапу", 403)
        self._good_try()
        if self._taken(pw):
            raise ApiError("Сейф с этим паролем здесь уже есть — просто "
                           "открой его. Повреждённые файлы чинятся в "
                           "Настройках: «Проверка сейфа»")
        if not self.restore.start(source, self._free_place()):
            raise ApiError("Восстановление уже идёт")
        return {"ok": True}

    def _free_place(self):
        """The folder for one more vault: the first one's, while it is empty."""
        if os.path.isfile(os.path.join(self.home, "vault.json")):
            return os.path.join(self.extra_dir, secrets.token_hex(8))
        if any(os.path.exists(os.path.join(self.home, name))
               for name in ("blobs", "index.lv", "settings.lv")):
            raise ApiError("В папке сейфа лежат файлы без ключа — убери их "
                           f"оттуда и повтори: {self.home}")
        return self.home
