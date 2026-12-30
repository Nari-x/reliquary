"""The encrypted store: keyfile, encrypted index/settings, encrypted blobs.

On disk only random blob names exist; authors, texts, tags and credentials
live inside index.lv / settings.lv, which are blobs themselves.
"""
import copy
import ctypes
import gzip
import json
import os
import re
import secrets
import sys
import threading
import time

from . import crypto
from .defaults import merge, settings_from
from .places import patiently
from .sites import OTHER, SITES

# trash: {key: {"item", "at", "colls"}} — deleted files wait there TRASH_DAYS
MIGRATIONS = ("own-quotes",)  # one-time changes of the index, by name
EMPTY_INDEX = {"items": {}, "deleted": [], "synced": {}, "run": 0,
               "collections": {}, "last_sync": 0, "last_new": None,
               "last_backup": 0,
               "runs": [], "split_posts": [], "trash": {},
               "passed": {},  # {key: [size, lines]}: see pass_over
               "apart": []}  # [[key, key…]…]: see keep_apart
MAX_RUNS = 1000
TRASH_DAYS = 30


def utf8(text):
    """Text on its way to the disk or the page. Half an emoji (a text cut in
    its middle, by the page or in a file's name) has no bytes in UTF-8: "?"
    stands in for it, or one such letter would leave the index unsaved."""
    return text.encode("utf-8", "replace")


def post_of(item):
    """'tw:123:2' -> 'tw:123': all files of one tweet / pixiv work."""
    return item["key"].rsplit(":", 1)[0]


class Locked(Exception):
    pass


def system_lang():
    """"ru" where Windows itself is in Russian, "en" everywhere else."""
    if sys.platform == "win32":
        # the low ten bits are the language, the rest its country
        return "ru" if ctypes.windll.kernel32.GetUserDefaultUILanguage() \
            & 0x3ff == 0x19 else "en"
    return "ru" if os.environ.get("LANG", "").startswith("ru") else "en"


class Vault:
    def __init__(self, root, ui_root=None):
        self.root = root
        # the theme file is shared by all vaults (the lock screen is one)
        self.ui_root = ui_root or root
        self.keyfile = os.path.join(root, "vault.json")
        self.master = None
        # the key the files are being moved to while a re-encryption is
        # under way (vault.json has it as "next"); reads try both keys
        self.next_master = None
        self.index = None
        self.settings = None
        self.lock_ = threading.RLock()
        # one index write at a time, in order; taken inside lock_, and the
        # writing itself happens after lock_ is let go (see save_index)
        self._save_lock = threading.Lock()
        self._soon = None  # the timer of save_soon()
        # goes up with every change of the index: what the server worked out
        # from it (counts, a gallery's sorted list) is good while it stays
        self.rev = 0
        self._dirty = False
        self._saved_at = 0.0
        self._deleted_cache = None
        # {site: how many times its «already synced» marks were thrown away}:
        # a run that was going on meanwhile must not put them back
        self.resets = {}

    # --- lifecycle -------------------------------------------------------

    def exists(self):
        return os.path.isfile(self.keyfile)

    @property
    def unlocked(self):
        return self.master is not None

    def create(self, password):
        if self.exists():
            raise FileExistsError(self.keyfile)
        os.makedirs(self.root, exist_ok=True)
        self.set_ui_lang(self.ui_lang())  # while it is still the first start
        master = crypto.new_master()
        self._write_json(self.keyfile, crypto.wrap_master(master, password))
        with self.lock_:
            self.master = master
            self.index = copy.deepcopy(EMPTY_INDEX)
            self.rev += 1
            # a new vault has nothing to migrate (not in EMPTY_INDEX: that
            # one fills old indexes, which still need their migrations)
            self.index["migrations"] = list(MIGRATIONS)
            self.settings = settings_from(None)
            self.save_index(force=True)
            self.save_settings()

    def unlock(self, password):
        with open(self.keyfile, encoding="utf-8") as f:
            keyfile = json.load(f)
        master = crypto.unwrap_master(keyfile, password)
        pending = keyfile.get("next")
        with self.lock_:
            if self.master is not None:
                # already open (second click, another tab): reloading would
                # drop downloads not yet flushed to index.lv
                return
            self.master = master
            if pending:  # a re-encryption was cut short: App carries it on
                self.next_master = crypto.unwrap_master(pending, password)
            index = self._load_json_blob("index.lv")
            self.index = index or {}
            self.rev += 1
            for key, value in EMPTY_INDEX.items():
                self.index.setdefault(key, copy.deepcopy(value))
            self.settings = settings_from(self._load_json_blob("settings.lv"))
            # the post limit was one setting for both sites at first, and
            # its selector sat in the Pixiv card: it becomes Pixiv's own
            old = self.settings.pop("max_post_files", 0)
            px = self.settings.get("pixiv")
            if old and isinstance(px, dict) and not px.get("max_post_files"):
                px["max_post_files"] = old
            if self._migrate_accounts():
                self.save_settings()
                self.save_index(force=True)
            if self._share_sources() | self._remote_dns():
                self.save_settings()
            if index is not None and self._migrate_quotes():
                self.save_index(force=True)
            # without index.lv every blob would look orphaned: never clean then
            if index is not None:
                self._cleanup()
                self.purge_trash(before=time.time() - TRASH_DAYS * 86400)

    def _remote_dns(self):
        """socks5:// / socks4:// proxies (saved before 2026-11-26) become
        socks5h:// / socks4a://, so the names are looked up by the proxy."""
        proxy = self.settings.get("proxy")
        if isinstance(proxy, str) and remote_dns(proxy) != proxy:
            self.settings["proxy"] = remote_dns(proxy)
            return True
        return False

    def _share_sources(self):
        """Up to 2026-12 every account had its own choice of sources. Now
        the site has one for all its accounts, and an account keeps its own
        only where that differs: the commonest one becomes the site's. What
        gets downloaded stays exactly the same."""
        changed = False
        for site in SITES.values():
            prefs = self.settings["sites"][site.id]
            mine = [a for a in self.settings["accounts"]
                    if a["site"] == site.id and "sources" in a]
            if "sources" in prefs or not mine:
                continue
            mine.sort(key=lambda a: not a.get("on", True))
            picks = [{k: bool((a["sources"] or {}).get(k))
                      for k in site.sources} for a in mine]
            prefs["sources"] = max(picks, key=picks.count)
            for acc, pick in zip(mine, picks):
                if pick == prefs["sources"]:
                    acc.pop("sources")
                else:
                    acc["sources"] = pick
            changed = True
        return changed

    def _migrate_accounts(self):
        """Up to 2026-11 there was one X and one Pixiv login, kept in
        settings["twitter"] / ["pixiv"] next to what to download. They become
        accounts; their "already synced" marks get the account id, so the
        next run stays a quick one."""
        s, changed = self.settings, False
        for site, secret in (("twitter", "auth_token"),
                             ("pixiv", "refresh_token")):
            old = s.pop(site, None)
            if not isinstance(old, dict):
                continue
            changed = True
            prefs = s["sites"][site]
            prefs["kinds"].update(old.get("kinds") or {})
            prefs["max_post_files"] = old.get("max_post_files") or 0
            fields = {secret: old.get(secret) or ""}
            if site == "twitter":
                fields["username"] = old.get("username") or ""
            if not any(fields.values()):
                continue  # never logged in: nothing to keep
            acc = {"id": secrets.token_hex(4), "site": site, "on": True,
                   "sources": dict(old.get("sources") or {}),
                   "fields": fields}
            if site == "pixiv":
                acc["user"] = old.get("user")
            s["accounts"].append(acc)
            synced = self.index["synced"]
            for key in list(synced):
                parts = key.split(":")
                if parts[0] == site and len(parts) == 3 \
                        and not parts[1].startswith("author-"):
                    synced[f"{site}:{acc['id']}:{parts[1]}:{parts[2]}"] = \
                        synced.pop(key)
        return changed

    QUOTE_SITES = ("twitter", "bluesky")

    def _migrate_quotes(self):
        """Up to 2026-11-11 own posts skipped quoted posts (a post with
        someone else's inside). The quick pass stops at files it has seen,
        so the old quotes would never come: once, "own" of X and Bluesky
        forgets it was synced and goes through the whole history again
        (files already in the vault are not downloaded twice)."""
        done = self.index.setdefault("migrations", [])
        if "own-quotes" in done:
            return False
        synced = self.index["synced"]
        for key in list(synced):
            parts = key.split(":")
            if len(parts) == 4 and parts[0] in self.QUOTE_SITES \
                    and parts[2] == "own":
                synced.pop(key)
        done.append("own-quotes")
        return True

    def lock(self):
        with self.lock_:
            if self._soon is not None:
                self._soon.cancel()
                self._soon = None
            if self.master is not None and self._dirty:
                self.save_index(force=True)
            with self._save_lock:  # a write still under way finishes first
                pass
            self.master = self.index = self.settings = None
            self.rev += 1
            self.next_master = None
            self._deleted_cache = None

    # The theme and the language are the only things kept unencrypted
    # (ui.json), so the lock screen is drawn in them before the password.
    # The page asks for them every second, so writing waits for the readers.
    _ui_file = threading.RLock()  # one file for all vaults

    def _ui_prefs(self):
        try:
            with self._ui_file, open(os.path.join(self.ui_root, "ui.json"),
                                     encoding="utf-8") as f:
                prefs = json.load(f)
            return prefs if isinstance(prefs, dict) else {}
        except (OSError, ValueError):
            return {}

    def _set_ui_pref(self, key, value):
        if os.path.isdir(self.ui_root):
            with self._ui_file:
                prefs = self._ui_prefs()
                prefs[key] = value
                self._write_json(os.path.join(self.ui_root, "ui.json"), prefs)

    def ui_theme(self):
        return self._ui_prefs().get("theme") or "coal"

    def set_ui_theme(self, name):
        self._set_ui_pref("theme", name)

    def ui_lang(self):
        """The chosen one. Before that: Windows' own on the very first start
        (create() keeps it), Russian for the vaults made before that."""
        lang = self._ui_prefs().get("lang")
        if lang in ("ru", "en"):
            return lang
        made = os.path.isfile(os.path.join(self.ui_root, "vault.json"))
        return "ru" if made else system_lang()

    def set_ui_lang(self, lang):
        self._set_ui_pref("lang", lang)

    # the window's size and place (run.py): nothing private, shared by all
    # vaults like the theme
    def ui_window(self):
        place = self._ui_prefs().get("window")
        if not isinstance(place, dict):
            return {}
        out = {k: place[k] for k in ("x", "y", "w", "h")
               if isinstance(place.get(k), int)
               and not isinstance(place.get(k), bool)
               and -20_000 < place[k] < 20_000}
        if len(out) != 4:
            return {}
        out["max"] = place.get("max") is True
        return out

    def set_ui_window(self, place):
        self._set_ui_pref("window", place)

    def check_password(self, password):
        """Does this password open the vault? Nothing gets loaded."""
        with open(self.keyfile, encoding="utf-8") as f:
            keyfile = json.load(f)
        try:
            crypto.unwrap_master(keyfile, password)
            return True
        except crypto.BadPassword:
            return False

    def change_password(self, old, new):
        with open(self.keyfile, encoding="utf-8") as f:
            keyfile = json.load(f)
        master = crypto.unwrap_master(keyfile, old)
        if "next" in keyfile:  # two keys are wrapped with the old password
            raise RuntimeError("re-encryption is not finished")
        self._write_json(self.keyfile, crypto.wrap_master(master, new))

    # --- re-encryption (care.Rekey drives it) -----------------------------
    # A new master key: vault.json keeps it as "next" (wrapped with the same
    # password) until every blob is rewritten under it. Any moment in
    # between is safe to stop at: reads try both keys, and the next unlock
    # carries on.

    @property
    def rekeying(self):
        return self.next_master is not None

    def begin_rekey(self, password):
        with self.lock_:
            self._require()
            with open(self.keyfile, encoding="utf-8") as f:
                keyfile = json.load(f)
            crypto.unwrap_master(keyfile, password)  # BadPassword if wrong
            if "next" not in keyfile:
                new = crypto.new_master()
                keyfile["next"] = crypto.wrap_master(new, password)
                self._write_json(self.keyfile, keyfile)
                self.next_master = new

    def blob_files(self):
        """Every encrypted file on disk (items, previews, trash)."""
        base = os.path.join(self.root, "blobs")
        out = []
        if os.path.isdir(base):
            for sub in sorted(os.listdir(base)):
                folder = os.path.join(base, sub)
                if os.path.isdir(folder):
                    out += [os.path.join(folder, n)
                            for n in sorted(os.listdir(folder))
                            if n.endswith(".lv")]
        return out

    def rekey_file(self, path):
        """-> True when rewritten, False when it already was."""
        return crypto.rekey_file(self.master, self.next_master, path)

    def finish_rekey(self):
        """Every blob is under the new key: the index and the settings
        follow, then vault.json drops the old key."""
        with self.lock_:
            self._require()
            old, self.master = self.master, self.next_master
            try:
                self.index["rekeyed"] = time.time()
                self.save_index(force=True)
                self.save_settings()
                with open(self.keyfile, encoding="utf-8") as f:
                    keyfile = json.load(f)
                self._write_json(self.keyfile, keyfile["next"])
            except BaseException:
                self.master = old
                raise
            self.next_master = None

    def _require(self):
        if self.master is None:
            raise Locked()

    # --- blobs -----------------------------------------------------------

    def blob_path(self, blob_id):
        return os.path.join(self.root, "blobs", blob_id[:2], blob_id + ".lv")

    def new_blob(self):
        self._require()
        blob_id = secrets.token_hex(16)
        return blob_id, crypto.BlobWriter(self.master, self.blob_path(blob_id))

    def put_bytes(self, data):
        blob_id, w = self.new_blob()
        w.write(data)
        w.close()
        return blob_id

    def _blob_file(self, blob_id):
        self._require()
        if not (len(blob_id) == 32 and all(c in "0123456789abcdef"
                                           for c in blob_id)):
            raise FileNotFoundError(blob_id)
        return self.blob_path(blob_id)

    def open_blob(self, blob_id):
        return self._reader(self._blob_file(blob_id))

    def read_small(self, blob_id):
        """A preview, whole and quickly."""
        path = self._blob_file(blob_id)
        # in this order: a re-encryption that ends right now has put the new
        # key into master before next_master is None
        coming, master = self.next_master, self.master
        if master is None:
            raise Locked()  # just now
        if coming is None:
            return crypto.read_small(master, path)
        with self._reader(path) as r:
            return r.read_all()

    def _reader(self, path):
        if self.next_master is not None:
            # mid re-encryption: this file may be under either key, and
            # only decrypting tells (the first chunk is enough)
            reader = crypto.BlobReader(self.next_master, path)
            try:
                reader.chunk_at(0)
                return reader
            except crypto.CorruptBlob:
                reader.close()
        return crypto.BlobReader(self.master, path)

    def remove_blob(self, blob_id):
        try:
            os.remove(self.blob_path(blob_id))
        except OSError:
            pass

    def _cleanup(self):
        """Drop .part leftovers and blobs no index entry points to (a crash
        between writing a blob and saving the index)."""
        referenced = self.referenced()
        parts, orphans = self._strays(referenced)
        # a crash leaves a handful of orphans; lots of them means the index
        # is older than the blobs (e.g. index.lv restored from a backup), and
        # deleting would lose real files, so keep them then
        if len(orphans) > max(50, len(referenced) // 10):
            orphans = []
        for path in parts + orphans:
            try:
                os.remove(path)
            except OSError:
                pass

    def referenced(self):
        """Blob ids in use: files, previews, the trash, the background."""
        with self.lock_:
            self._require()
            out = set(filter(None, [self.settings["backdrop"]]))
            for item in [*self.index["items"].values(),
                         *(t["item"] for t in self.index["trash"].values())]:
                out.add(item["blob"])
                if item.get("thumb"):
                    out.add(item["thumb"])
            return out

    def _strays(self, referenced):
        """-> (unfinished files, blobs nothing points to), as paths."""
        base = os.path.join(self.root, "blobs")
        parts, orphans = [], []
        if not os.path.isdir(base):
            return parts, orphans
        for sub in os.listdir(base):
            folder = os.path.join(base, sub)
            if not os.path.isdir(folder):
                continue
            for name in os.listdir(folder):
                if name.endswith((".part", ".new")):
                    parts.append(os.path.join(folder, name))
                elif name.split(".")[0] not in referenced:
                    orphans.append(os.path.join(folder, name))
        return parts, orphans

    def orphans(self):
        return self._strays(self.referenced())[1]

    # --- index / settings ------------------------------------------------

    def _load_json_blob(self, name):
        path = os.path.join(self.root, name)
        if not os.path.isfile(path):
            return None
        with self._reader(path) as r:
            return json.loads(gzip.decompress(r.read_all()))

    @classmethod
    def peek(cls, root, master):
        """Another copy of a vault (a backup) opened read-only with a key
        already in hand: nothing is cleaned, migrated or saved."""
        copy_ = cls(root)
        copy_.master = master
        index = copy_._load_json_blob("index.lv") or {}
        for key, value in EMPTY_INDEX.items():
            index.setdefault(key, copy.deepcopy(value))
        copy_.index = index
        copy_.settings = settings_from(copy_._load_json_blob("settings.lv"))
        return copy_

    def _save_json_blob(self, name, data):
        raw = gzip.compress(utf8(json.dumps(data, ensure_ascii=False)), 6)
        crypto.write_bytes(self.master, os.path.join(self.root, name), raw)

    @property
    def _dirty(self):
        return self._dirty_flag

    @_dirty.setter
    def _dirty(self, value):
        if value:
            self.rev += 1
        self._dirty_flag = value

    def save_index(self, force=False):
        """The whole index, encrypted. On a big vault (100 000 files) that
        is ~0.5 s: only the JSON snapshot is taken under lock_, squeezing
        and writing go on without it (unless the caller holds lock_), so
        the page's reads don't wait for the disk."""
        with self.lock_:
            self._require()
            if not (force or (self._dirty
                              and time.time() - self._saved_at > 10)):
                return
            self._save_lock.acquire()
            try:
                data = utf8(json.dumps(self.index, ensure_ascii=False))
            except BaseException:
                self._save_lock.release()
                raise
            master = self.master
            self.rev += 1  # a change that went straight to the disk
            self._dirty = False
            self._saved_at = time.time()
        try:
            # level 1: five times quicker than 6, the file ~1.8x bigger
            crypto.write_bytes(master, os.path.join(self.root, "index.lv"),
                               gzip.compress(data, 1))
        except BaseException:
            self._dirty = True  # not on disk: the next save tries again
            raise
        finally:
            self._save_lock.release()

    SOON = 1.5  # seconds

    def save_soon(self):
        """Small edits (a favourite, a tag, a note): saved a moment later on
        a thread, so the click doesn't wait for the whole index. Edits
        meanwhile go into the same write; lock() saves what's left."""
        with self.lock_:
            self._require()
            self._dirty = True
            if self._soon is None:
                self._soon = threading.Timer(self.SOON, self._save_later)
                self._soon.daemon = True
                self._soon.start()

    def _save_later(self):
        with self.lock_:
            self._soon = None
            if self.master is None or not self._dirty:
                return
        try:
            self.save_index(force=True)
        except Exception:  # locked meanwhile: lock() has saved it
            pass

    def save_settings(self):
        with self.lock_:
            self._require()
            self._save_json_blob("settings.lv", self.settings)

    def update_settings(self, patch):
        with self.lock_:
            self._require()
            self.settings = merge(self.settings, patch)
            self.save_settings()

    def replace_setting(self, key, value):
        """One setting as given, not merged into the old one (a dict that
        loses entries: update_settings would keep them)."""
        with self.lock_:
            self._require()
            self.settings = dict(self.settings, **{key: value})
            self.save_settings()

    def set_backdrop(self, picture, at, video=""):
        """The background: a picture (bytes), or None for the theme's own; at:
        which part of it to show; video: the file it is a frame of. The last
        one's file goes."""
        blob = self.put_bytes(picture) if picture else ""
        with self.lock_:
            old = self.settings["backdrop"]
            self.update_settings({"backdrop": blob, "backdrop_seen": 0,
                                  "backdrop_at": at, "backdrop_video": video})
        if old:
            self.remove_blob(old)

    @staticmethod
    def _write_json(path, data):
        tmp = path + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(data, f, indent=1)
        patiently(os.replace, tmp, path)

    # --- items -----------------------------------------------------------

    def known(self, key):
        with self.lock_:
            self._require()
            return key in self.index["items"] or key in self.index["trash"] \
                or key in self._deleted()

    def has(self, key):
        """In the vault now (known() also counts deleted files, which a sync
        must not fetch again; an explicit import or link may)."""
        with self.lock_:
            self._require()
            return key in self.index["items"]

    def blob_exists(self, key):
        """The item is in the index and its encrypted file is on disk."""
        with self.lock_:
            self._require()
            item = self.index["items"].get(key)
            return bool(item) and os.path.isfile(self.blob_path(item["blob"]))

    def trashed_blob_exists(self, key):
        """The item waits in the trash and its encrypted file is on disk."""
        with self.lock_:
            self._require()
            entry = self.index["trash"].get(key)
            return bool(entry) and os.path.isfile(
                self.blob_path(entry["item"]["blob"]))

    def _deleted(self):
        if self._deleted_cache is None:
            self._deleted_cache = set(self.index["deleted"])
        return self._deleted_cache

    def add_item(self, item):
        with self.lock_:
            self._require()
            # asked for again (a link, an import) while its old copy waits
            # in the trash: the new one replaces it
            old = self.index["trash"].pop(item["key"], None)
            if old:
                self._drop_blobs(old["item"], keep=item)
            self.index["items"][item["key"]] = item
            self.index["passed"].pop(item["key"], None)
            self._dirty = True
        self.save_index()

    def pass_over(self, key, size, lines):
        """A video that was opened and left out: over the limit (its size, up
        to so many lines) or refused (0). Opening it takes its turn
        (sync/youtube.py), and would on every run."""
        with self.lock_:
            self._require()
            self.index["passed"][key] = [size, lines]
            self._dirty = True

    def passed(self, key):
        """-> [size, lines]; None: it wasn't"""
        with self.lock_:
            return self.index["passed"].get(key)

    def _drop_blobs(self, item, keep=None):
        mine = {(keep or {}).get("blob"), (keep or {}).get("thumb")}
        for blob_id in (item["blob"], item.get("thumb")):
            if blob_id and blob_id not in mine:
                self.remove_blob(blob_id)

    def _unlist(self, keys):
        """Take items out of the list and of every collection ->
        [(item, ids of the collections it was in)]."""
        keys = [k for k in dict.fromkeys(keys) if k in self.index["items"]]
        gone = set(keys)
        member = {}
        for cid, coll in self.index["collections"].items():
            hit = [k for k in coll["keys"] if k in gone]
            if hit:
                coll["keys"] = [k for k in coll["keys"] if k not in gone]
                for k in hit:
                    member.setdefault(k, []).append(cid)
        return [(self.index["items"].pop(k), member.get(k, [])) for k in keys]

    def delete_items(self, keys):
        """Into the trash: nothing leaves the disk for TRASH_DAYS."""
        with self.lock_:
            self._require()
            now = time.time()
            for item, colls in self._unlist(keys):
                self.index["trash"][item["key"]] = {
                    "item": item, "at": now, "colls": colls}
            self.save_index(force=True)

    def merge_items(self, groups):
        """«Повторы»: [[the one that stays, its copies…]…]. The copies go to
        the trash, and what the user has put on them goes over to the other
        one: the star, tags, the note, places in collections. Nothing goes
        whose other one isn't really there. -> how many went"""
        with self.lock_:
            self._require()
            items, into = self.index["items"], {}

            def end(key):  # the one that stays may be a copy of another one
                while key in into:
                    key = into[key]
                return key
            for stays, *copies in groups:
                stays = end(stays)
                if self.blob_exists(stays):
                    into.update((k, stays) for k in copies
                                if k in items and k not in into and k != stays)
            if not into:
                return 0
            for key in into:
                self._pass_on(items[key], items[end(key)])
            for coll in self.index["collections"].values():
                coll["keys"] = list(dict.fromkeys(
                    k for key in coll["keys"] for k in (key, end(key))))
            self.index["apart"] = [list(dict.fromkeys(map(end, group)))
                                   for group in self.index["apart"]]
            self.delete_items(into)
            return len(into)

    def _pass_on(self, old, to):
        note, more = to.get("note", ""), old.get("note", "")
        if more not in note:
            note = f"{note}\n{more}"
        marks = to.get("marks", [])
        marks = marks + [m for m in old.get("marks", []) if m not in marks]
        self.note_items([to["key"]], note=note, marks=marks,
                        add=old.get("my_tags") or ())
        if old.get("fav"):
            to["fav"] = True
        if old.get("tags"):  # the site's: the picture is still found by them
            to["tags"] = list(dict.fromkeys([*(to.get("tags") or ()),
                                             *old["tags"]]))

    def trash_items(self):
        with self.lock_:
            self._require()
            return [dict(t["item"], trashed=t["at"])
                    for t in self.index["trash"].values()]

    def restore_items(self, keys):
        with self.lock_:
            self._require()
            done = 0
            for key in keys:
                entry = self.index["trash"].pop(key, None)
                if entry is None:
                    continue
                self.index["items"][key] = entry["item"]
                for cid in entry.get("colls") or ():
                    coll = self.index["collections"].get(cid)
                    if coll is not None and key not in coll["keys"]:
                        coll["keys"].append(key)
                done += 1
            self.save_index(force=True)
            return done

    def purge_trash(self, keys=None, before=None):
        """For good: the files are erased and never downloaded again.
        keys: these; before: everything deleted earlier than that time;
        neither: the whole trash."""
        with self.lock_:
            self._require()
            trash = self.index["trash"]
            if keys is None:
                keys = [k for k, t in trash.items()
                        if before is None or t["at"] < before]
            done = 0
            for key in keys:
                entry = trash.pop(key, None)
                if entry is None:
                    continue
                self._drop_blobs(entry["item"])
                if key not in self._deleted():
                    self.index["deleted"].append(key)
                    self._deleted().add(key)
                done += 1
            if done:
                self.save_index(force=True)
            return done

    def deleted_keys(self):
        """Files deleted for good: a sync doesn't fetch them again."""
        with self.lock_:
            self._require()
            return list(self.index["deleted"])

    def forget_deleted(self):
        """«Разрешить скачать снова»: the deleted-for-good marks go, so a
        sync may fetch those files again. -> (how many, their key prefixes:
        which sites' history has to be walked anew to reach them)."""
        with self.lock_:
            self._require()
            keys = self.index["deleted"]
            if not keys:
                return 0, set()
            prefixes = {k.split(":", 1)[0] for k in keys}
            self.index["deleted"] = []
            self._deleted_cache = None
            self.save_index(force=True)
            return len(keys), prefixes

    def forget_items(self, keys):
        """Drop damaged files so that they can be fetched again: unlike a
        deletion nothing is remembered, and their sites' sources are walked
        whole on the next run."""
        with self.lock_:
            self._require()
            gone = self._unlist(keys)
            for item, _ in gone:
                self._drop_blobs(item)
            sites = {item["site"] for item, _ in gone}
            self.index["synced"] = {
                k: v for k, v in self.index["synced"].items()
                if k.split(":")[0] not in sites}
            self.save_index(force=True)
            return len(gone)

    def next_run(self):
        with self.lock_:
            self.index["run"] = self.index.get("run", 0) + 1
            return self.index["run"]

    def mark_synced(self, keys, on=True):
        with self.lock_:
            self._require()
            for key in keys:
                if on:
                    self.index["synced"][key] = True
                else:
                    self.index["synced"].pop(key, None)
            self._dirty = True
            self.save_index(force=True)

    def reset_synced(self, site=None):
        """Next run walks the whole history: of one site's sources, or all."""
        with self.lock_:
            self._require()
            self.index["synced"] = {
                k: v for k, v in self.index["synced"].items()
                if site and not k.startswith(site + ":")}
            for s in [site] if site else [*SITES, OTHER.id]:
                self.resets[s] = self.resets.get(s, 0) + 1
            self._dirty = True
            self.save_index(force=True)

    def is_synced(self, key):
        with self.lock_:
            return bool(self.index["synced"].get(key))

    def items(self):
        with self.lock_:
            self._require()
            return list(self.index["items"].values())

    def item(self, key):
        """One file's record (a copy) or None; the trash doesn't count."""
        with self.lock_:
            self._require()
            found = self.index["items"].get(key)
            return dict(found) if found else None

    def update_items(self, keys, soon=False, **fields):
        """soon=True: a small edit of the user's (see save_soon)."""
        with self.lock_:
            self._require()
            for key in keys:
                if key in self.index["items"]:
                    self.index["items"][key].update(fields)
            self._dirty = True
            if soon:
                self.save_soon()
            else:
                self.save_index(force=True)

    def mark_gone(self, missing, back, at):
        """«Нет на сайте»: missing files get the time it was first noticed
        (an older mark stays), files listed again lose it. One save."""
        with self.lock_:
            self._require()
            items, changed = self.index["items"], False
            for key in missing:
                item = items.get(key)
                if item is not None and not item.get("gone"):
                    item["gone"] = at
                    changed = True
            for key in back:
                item = items.get(key)
                if item is not None and item.pop("gone", None) is not None:
                    changed = True
            if changed:
                self._dirty = True
                self.save_index(force=True)

    def update_each(self, changes):
        """{key: {field: value}} for many items, one index write."""
        with self.lock_:
            self._require()
            for key, fields in changes.items():
                if key in self.index["items"]:
                    self.index["items"][key].update(fields)
            if changes:
                self._dirty = True
                self.save_index(force=True)

    def note_items(self, keys, note=None, marks=None, tags=None, add=(), drop=()):
        """The user's own words on files: note, marks and tags (None: as
        they are), plus tags added / dropped on every one of keys. -> how
        many files changed. One save for all."""
        lower = {t.lower() for t in drop}
        done = 0
        with self.lock_:
            self._require()
            for key in keys:
                item = self.index["items"].get(key)
                if item is None:
                    continue
                was = {"note": item.get("note", ""), "marks": item.get("marks", []),
                       "my_tags": item.get("my_tags") or []}
                mine = [t for t in (was["my_tags"] if tags is None else tags)
                        if t.lower() not in lower]
                have = {t.lower() for t in mine}
                now = {"note": was["note"] if note is None else note.strip(),
                       "marks": was["marks"] if marks is None else marks,
                       "my_tags": mine + [t for t in add if t.lower() not in have]}
                if now == was:
                    continue
                if now["note"] != was["note"] or now["marks"] != was["marks"]:
                    # when, for the order in «Заметки»
                    now["noted"] = bool(now["note"] or now["marks"]) and time.time()
                for field, value in now.items():
                    if value:
                        item[field] = value
                    else:
                        item.pop(field, None)
                done += 1
            if done:
                self.save_soon()
        return done

    def add_run(self, record):
        with self.lock_:
            self._require()
            runs = self.index["runs"]
            runs.append(record)
            del runs[:-MAX_RUNS]
            self._dirty = True

    def runs(self):
        with self.lock_:
            self._require()
            return [dict(r) for r in self.index["runs"]]

    def split_posts(self):
        """Posts ("tw:123" / "px:456") the user wants as separate files
        instead of one album tile."""
        with self.lock_:
            self._require()
            return set(self.index["split_posts"])

    def set_split(self, post, on):
        with self.lock_:
            self._require()
            posts = self.index["split_posts"]
            if on and post not in posts:
                posts.append(post)
            elif not on and post in posts:
                posts.remove(post)
            self._dirty = True
            self.save_index(force=True)

    def kept_apart(self):
        """Groups of keys, see keep_apart()."""
        with self.lock_:
            self._require()
            return [list(group) for group in self.index["apart"]]

    def keep_apart(self, keys):
        """«Оставить обе» in «Повторы»: these files are not one, however
        alike they are. No keys: all that was told so is forgotten."""
        with self.lock_:
            self._require()
            there = {*self.index["items"], *self.index["trash"]}
            groups = [*self.index["apart"], list(keys)] if keys else []
            self.index["apart"] = [g for g in groups
                                   if len(there.intersection(g)) > 1]
            self.save_soon()

    def author_run(self, key):
        """How «<site>:<author id>» did last time: {"at", "new", "files",
        "ok", "why", "name" (the name its posts give)}, or None."""
        return ((self.index or {}).get("author_runs") or {}).get(key)

    def set_author_run(self, key, record):
        with self.lock_:
            self._require()
            self.index.setdefault("author_runs", {})[key] = record
            self._dirty = True  # saved with the run's index

    def login_state(self, acc_id):
        """{"ok", "at", "why"}: how the account's login last went (a run or
        «Проверить вход»), or None."""
        return ((self.index or {}).get("logins") or {}).get(acc_id)

    def set_login(self, acc_id, ok, why=""):
        with self.lock_:
            self._require()
            logins = self.index.setdefault("logins", {})
            was = logins.get(acc_id)
            logins[acc_id] = {"ok": bool(ok), "at": time.time(),
                              "why": str(why)[:300]}
            self._dirty = True
            if not was or was.get("ok") != bool(ok):
                self.save_index(force=True)

    def forget_login(self, acc_id):
        """A new login for the account: the old verdict no longer holds."""
        with self.lock_:
            self._require()
            if (self.index.get("logins") or {}).pop(acc_id, None):
                self.save_index(force=True)

    def set_meta(self, **fields):
        """Top-level index fields like last_sync / last_backup."""
        with self.lock_:
            self._require()
            self.index.update(fields)
            self.save_index(force=True)

    # --- collections -----------------------------------------------------

    def collections(self):
        with self.lock_:
            self._require()
            return {cid: {"name": c["name"], "keys": list(c["keys"])}
                    for cid, c in self.index["collections"].items()}

    def edit_collection(self, action, cid=None, name=None, keys=()):
        with self.lock_:
            self._require()
            colls = self.index["collections"]
            if action == "create":
                cid = secrets.token_hex(4)
                colls[cid] = {"name": name or "Подборка", "keys": []}
            elif cid not in colls:
                raise KeyError(cid)
            elif action == "rename":
                was = colls[cid]["name"]
                # what the page shows inside it (collTree in shelf.js: «Арт /
                # Кошки» in the first «Арт») goes along
                if name and next(i for i in colls if colls[i]["name"] == was) == cid:
                    inside = re.compile(re.escape(was) + r"\s*/\s*(?=\S)")
                    for c in colls.values():
                        if m := inside.match(c["name"]):
                            c["name"] = f"{name} / {c['name'][m.end():]}"
                colls[cid]["name"] = name or was
            elif action == "delete":
                del colls[cid]
            elif action == "add":
                have = set(colls[cid]["keys"])
                colls[cid]["keys"].extend(
                    k for k in keys
                    if k not in have and k in self.index["items"])
            elif action == "remove":
                drop = set(keys)
                colls[cid]["keys"] = [k for k in colls[cid]["keys"]
                                      if k not in drop]
            elif action == "merge":  # name = the collection that goes into cid
                if name not in colls or name == cid:
                    raise KeyError(name)
                have = set(colls[cid]["keys"])
                colls[cid]["keys"].extend(k for k in colls[name]["keys"]
                                          if k not in have)
                del colls[name]
            self._dirty = True
            self.save_index(force=True)
            return cid


def remote_dns(proxy):
    """With socks5:// (and socks4://) requests, urllib3, yt-dlp look the
    site's name up on this computer: the DNS server — usually the internet
    provider's — sees every site, proxy or not. socks5h:// / socks4a://
    hand the name to the proxy instead."""
    m = re.match(r"(?i)(socks5|socks4)://", proxy or "")
    if not m:
        return proxy
    return {"socks5": "socks5h", "socks4": "socks4a"}[m.group(1).lower()] \
        + proxy[len(m.group(1)):]
