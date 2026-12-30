"""The app behind the page: the open vault and its lock, the long jobs over
it, and the state the page asks for every second or so. What the page can ask
for is in api/, the local web server it asks is in web.py.
"""
import contextlib
import os
import secrets
import shutil
import threading
import time

from . import (__version__, backup, care, clip, crypto, fetch, loaders,
               netlog, sites, update)
from .api.about import About
from .api.accounts import Accounts
from .api.asks import ApiError
from .api.backdrop import Backdrop
from .api.downloads import Downloads
from .api.dupes import Dupes
from .api.export import Export
from .api.files import Files
from .api.gallery import Gallery
from .api.oauth import OAuth
from .api.previews import Previews, Thumbs, Views
from .api.records import Records
from .api.search import Search
from .api.settings import Settings
from .api.upkeep import Upkeep
from .relay import Relay
from .sites import SITES
from .vault import Vault
from .web import Handler, Server

# for new / changed passwords; an existing shorter one still opens the vault
MIN_PASSWORD = 8


class App(Gallery, Search, Files, Records, Dupes, Export, Previews, Downloads,
          Accounts, OAuth, Settings, Backdrop, Upkeep, About, Relay):
    def __init__(self, vault_dir, libs=None):
        # the first vault lives in vault_dir, extra ones in vaults\<random>
        # next to it. Which one opens is decided by the password alone, so
        # the lock screen shows no names and no count.
        netlog.install()  # every connection from now on, for the log
        self.home = vault_dir
        self.extra_dir = os.path.join(os.path.dirname(vault_dir), "vaults")
        self.vault = Vault(vault_dir, ui_root=vault_dir)
        # gallery-dl / yt-dlp from «Обновить загрузчики» (see loaders.py)
        self.libs = libs or loaders.libs_dir(os.path.dirname(vault_dir))
        self.loaders_lock = threading.Lock()
        # «Проверить обновления»: the program itself (update.py)
        self.updater = update.Updater(os.path.dirname(vault_dir))
        self.updater.busy = self._busy
        self.token = secrets.token_urlsafe(32)
        self.port = None
        self.framed = False  # the page is the window's title bar too (frame.py)
        self.activity = time.time()
        self.lock_when_idle = False  # Windows got locked mid-download
        self._starting = threading.Lock()  # the long jobs, see _alone
        self._cache = {}  # name -> (Vault.rev, key, value): see _cached
        self.thumbs = Thumbs()
        self._lengths = None  # the thread finding old videos' lengths
        self._lengths_lock = threading.Lock()
        self.pixiv_verifier = None
        self._oauth = None  # DeviantArt / Tumblr login in progress
        # login window: {"site", "state": idle/waiting/ok/error/cancelled}
        self.login = {"state": "idle"}
        self.login_open = False  # that window is on the screen
        self.unlock_fails, self.unlock_blocked_until = 0, 0
        self.views = Views()
        self._shapes = {}  # preview -> its width / height, see _shape
        self._alike = {}   # two previews -> how alike, see api/dupes.py
        self._comparing = threading.Lock()
        # what ffmpeg reads through us right now, by its random address:
        self.lent = {}    # -> a file of the vault (lend)
        self.relays = {}  # -> a YouTube stream (relay_open)
        self.restore = backup.Restore()
        self._new_workers()
        self.httpd = None

    def _new_workers(self):
        """The long jobs over the open vault. Made anew for each one: the
        last run's log and counters, and a thread that is still finishing
        its file after a lock, stay with the vault they belong to."""
        self.syncer = fetch.Syncer(self.vault, self.lend, relayer=self)
        self.syncer.on_done = self.after_sync
        self.backup = backup.Backup(self.vault)
        self.checker = care.Checker(self.vault, self._rethumb)
        self.rekey = care.Rekey(self.vault)

    def vaults(self):
        """Every existing vault, the current one first (the likely match)."""
        out = [self.vault] if self.vault.exists() else []
        dirs = [self.home]
        if os.path.isdir(self.extra_dir):
            dirs += [os.path.join(self.extra_dir, name)
                     for name in sorted(os.listdir(self.extra_dir))]
        for path in dirs:
            if path != self.vault.root and \
                    os.path.isfile(os.path.join(path, "vault.json")):
                out.append(Vault(path, ui_root=self.home))
        return out

    def _use(self, vault):
        """Switch to another (unlocked) vault; called only while locked."""
        self.syncer.on_done = None  # no backup of this vault after that one's run
        netlog.forget(self.syncer.thread)
        self.vault = vault
        self.forget_views()
        self._new_workers()
        self.login = {"state": "idle"}

    # --- the long jobs: they walk or rewrite the vault's files, so only one
    # runs at a time -------------------------------------------------------

    def _running(self):
        """The job at work right now (as a message to wait), or None."""
        jobs = ((self.syncer.state, "Подожди конца скачивания"),
                (self.backup, "Подожди конца бэкапа"),
                (self.checker, "Подожди конца проверки сейфа"),
                (self.rekey, "Подожди конца перешифровки"))
        return next((why for job, why in jobs if job.running), None)

    def _busy(self):
        """Why no other job may begin now, or None. An unfinished
        re-encryption counts too, though it only waits for the user."""
        why = self._running()
        if not why and self.vault.unlocked and self.vault.rekeying:
            why = ("Перешифровка не закончена — продолжи её в Настройках "
                   "(«Смена пароля»)")
        return why

    def _idle(self):
        why = self._busy()
        if why:
            raise ApiError(why)

    def _may_write(self):
        """Before a new file of the user's own: a re-encryption, backup or
        check walks the vault's files, and one written meanwhile could miss
        the new key or vanish under them. (A download writes them itself.)"""
        if not self.syncer.state.running:
            self._idle()

    @contextlib.contextmanager
    def _alone(self):
        """Around the start of a job: two clicks at once start one."""
        with self._starting:
            self._idle()
            yield

    # --- passwords ---------------------------------------------------------

    def _taken(self, password, skip=None):
        return any(v.check_password(password) for v in self.vaults()
                   if v is not skip)

    def _throttle(self):
        # after a few wrong passwords each next try waits longer (up to a
        # minute), so the lock screen can't be brute-forced by hand or script
        wait = self.unlock_blocked_until - time.time()
        if wait > 0:
            raise ApiError(f"Слишком много попыток, подожди {int(wait) + 1} с",
                           429)

    def _failed_try(self):
        self.unlock_fails += 1
        if self.unlock_fails >= 3:
            self.unlock_blocked_until = time.time() + min(
                60, 2 ** (self.unlock_fails - 2))

    def _good_try(self):
        self.unlock_fails, self.unlock_blocked_until = 0, 0

    # --- from the start to the end -----------------------------------------

    def start(self, port=0):
        """port 0: any free one (a fixed port is for tools/dev_server.py)."""
        self.httpd = Server(("127.0.0.1", port), Handler)
        self.httpd.app = self
        self.port = self.httpd.server_address[1]
        threading.Thread(target=self.httpd.serve_forever, daemon=True).start()
        threading.Thread(target=self._ticker, daemon=True).start()
        return f"http://127.0.0.1:{self.port}/?t={self.token}"

    def browser_route(self):
        """Where the browser engine's connections go (webproxy.py): None —
        nowhere: only a login window needs the internet, and only while the
        vault is open; "" — directly; or the settings' proxy."""
        if not self.login_open or not self.vault.unlocked:
            return None
        return self.vault.settings.get("proxy") or ""

    def _proxies(self):
        """The settings' proxy, the way `requests` takes it."""
        proxy = self.vault.settings.get("proxy") or None
        return {"https": proxy, "http": proxy} if proxy else None

    def shutdown(self):
        self.updater.stop()
        self.syncer.stop()
        self.checker.stop()
        self.rekey.stop()
        self.syncer.wait(10)
        self.rekey.wait(60)
        self._close()
        if self.httpd:
            self.httpd.shutdown()
            self.httpd.server_close()

    def _close(self):
        """Locks the vault, and what was worked out from it goes too: the
        files an estimate found (they hold the sites' sessions), the logins
        gallery-dl was given, the names of damaged files, whose login came
        last, a copied picture."""
        self.lock_when_idle = False
        self.syncer.forget()
        self.checker.forget()
        self.vault.lock()
        self.forget_views()
        self.login = {"state": "idle"}
        clip.forget()

    def forget_views(self):
        """Nothing worked out from a vault outlives its lock."""
        self.views.forget()
        self._shapes = {}
        self._alike = {}
        self._cache = {}

    def away(self, why):
        """Windows was locked (Win+L) or goes to sleep (winlock.py): the
        vault locks too. A download or backup isn't cut short — the vault
        locks the moment it ends (the ticker)."""
        v = self.vault
        if not v.unlocked or not (v.settings or {}).get("lock_away", True):
            return
        if self._running():
            self.lock_when_idle = True
        else:
            self._close()

    def _ticker(self):
        while True:
            time.sleep(20)
            try:
                self._tick()
            except Exception:
                pass

    def _tick(self):
        """Auto-lock after idle time (or once the job Windows got locked
        during is over); auto-sync every N hours while open."""
        if not self.vault.unlocked or self._running():
            return
        minutes = (self.vault.settings or {}).get("autolock_min") or 0
        if self.lock_when_idle or (
                minutes and time.time() - self.activity > minutes * 60):
            self._close()
            return
        due = self.next_auto_sync()
        if due and time.time() >= due and not self._busy():
            with self._alone():
                self.syncer.start([*SITES, "authors"], auto=True,
                                  note="Автоскачивание по расписанию")

    def next_auto_sync(self):
        hours = (self.vault.settings or {}).get("auto_sync_hours") or 0
        if not hours or not self.vault.unlocked:
            return None
        return (self.vault.index.get("last_sync") or 0) + hours * 3600

    def after_sync(self):
        s = self.vault.settings
        if s.get("backup_auto") and s.get("backup_dir"):
            self.syncer.state.say("Запускаю бэкап после скачивания")
            self.backup.start(s["backup_dir"])

    # --- what the page asks for: the state, the way in and out; the rest is
    # in api/ --------------------------------------------------------------

    def api_state(self, _):
        v = self.vault
        sync = self.syncer.state.snapshot()
        if not v.unlocked:
            # the log names authors and sources, the pause names the site,
            # the last login an account: nothing of that while locked
            sync.update(log=[], source="", wait=None)
        else:
            sync["counted"] = self.syncer.counted_info()
        out = {"exists": bool(self.vaults()), "unlocked": v.unlocked,
               "sites": sites.public(),
               "theme": v.ui_theme(), "lang": v.ui_lang(),
               "login": self.login if v.unlocked else {"state": "idle"},
               "sync": sync, "version": __version__,
               # a restore runs from the lock screen; only its counters
               "restore": self.restore.state.snapshot(),
               "disk_free": shutil.disk_usage(
                   v.root if os.path.isdir(v.root) else ".").free}
        if v.unlocked:
            out["settings"] = self.public_settings()
            stats = self.stats()
            out["trash"] = stats.pop("trash")
            out["stats"] = stats
            out["collections"] = [
                {"id": cid, "name": c["name"], "count": len(c["keys"])}
                for cid, c in v.collections().items()]
            out["backup"] = self.backup.state.snapshot()
            out["check"] = self.checker.state.snapshot()
            out["rekey"] = dict(self.rekey.state.snapshot(),
                                pending=v.rekeying)
            out["last_backup"] = v.index.get("last_backup") or 0
            out["last_sync"] = v.index.get("last_sync") or 0
            out["last_new"] = v.index.get("last_new")
            out["next_sync"] = self.next_auto_sync()
        return out

    def _cached(self, name, key, make):
        """make() again only when the vault changed (Vault.rev) or key did:
        the page asks for the state every second or so, and the gallery for
        a page at a time; on a big vault each walk is ~0.1 s."""
        # which vault and how changed; read before the data: a change
        # meanwhile shows next time
        rev = (id(self.vault), self.vault.rev)
        cache = self._cache  # locked meanwhile: this one is thrown away
        hit = cache.get(name)
        if hit and hit[0] == rev and hit[1] == key:
            return hit[2]
        value = make()
        cache[name] = (rev, key, value)
        return value

    def api_create(self, body):
        """The first vault, or one more from the lock screen."""
        pw = body.get("password") or ""
        if len(pw) < MIN_PASSWORD:
            raise ApiError(f"Пароль минимум {MIN_PASSWORD} символов")
        if self.vault.unlocked:
            raise ApiError("Сначала заблокируй открытый сейф")
        if self.backup.state.running:
            raise ApiError("Подожди конца бэкапа")
        if self.restore.state.running:
            raise ApiError("Подожди конца восстановления")
        existing = self.vaults()
        if not existing:
            self.vault.create(pw)
            return {"ok": True}
        # a password that opens a vault already would make the choice
        # ambiguous. Saying so tells that the password is in use, so it
        # counts as a try, like on unlock
        self._throttle()
        if self._taken(pw):
            self._failed_try()
            raise ApiError("Этот пароль уже от другого сейфа, придумай другой")
        os.makedirs(self.extra_dir, exist_ok=True)
        vault = Vault(os.path.join(self.extra_dir, secrets.token_hex(8)),
                      ui_root=self.home)
        vault.create(pw)
        self._use(vault)
        return {"ok": True}

    def api_unlock(self, body):
        self._throttle()
        pw = body.get("password") or ""
        # an open vault only checks itself: no switching under a live UI
        candidates = [self.vault] if self.vault.unlocked else self.vaults()
        for vault in candidates:
            try:
                vault.unlock(pw)
            except crypto.BadPassword:
                continue
            if vault is not self.vault:
                if self.backup.state.running:
                    vault.lock()
                    raise ApiError("Подожди конца бэкапа")
                self._use(vault)
            self._good_try()
            self.lock_when_idle = False
            if vault.rekeying:  # a re-encryption was cut short: carry on
                self.rekey.start()
            return {"ok": True}
        self._failed_try()
        raise ApiError("Неверный пароль", 403)

    def api_lock(self, _):
        self.syncer.stop()
        self.checker.stop()
        self.rekey.stop()
        self.syncer.wait(15)
        self.checker.wait(15)
        self.rekey.wait(120)  # it finishes the file it is on
        self._close()
        return {"ok": True}

    def api_password(self, body):
        new = body.get("new") or ""
        if len(new) < MIN_PASSWORD:
            raise ApiError(f"Новый пароль минимум {MIN_PASSWORD} символов")
        with self._alone():
            self._throttle()  # the answer below tells a password is in use
            if self._taken(new, skip=self.vault):
                self._failed_try()
                raise ApiError("Этот пароль уже от другого сейфа, придумай "
                               "другой")
            try:
                self.vault.change_password(body.get("old") or "", new)
            except crypto.BadPassword:
                # counted like a wrong password on the lock screen: an open
                # app left unattended must not let it be guessed here
                self._failed_try()
                raise ApiError("Старый пароль неверный", 403)
            self._good_try()
            # rekey: a new master key as well, and every file rewritten under
            # it, so an old vault.json with the old password opens nothing
            if body.get("rekey"):
                self.vault.begin_rekey(new)
                self.rekey.start()
        return {"ok": True, "rekey": bool(body.get("rekey"))}


