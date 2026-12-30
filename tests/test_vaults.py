"""Vaults: the encrypted files, passwords, what a locked one tells."""
import ctypes
import json
import os
import shutil
import sys
import threading
import time

from common import PW, PW2, fake_items, needs, new_app, raises, test, tmp, until
from reliquary import crypto, netlog, places, winlock
from reliquary.server import ApiError
from reliquary.vault import Vault


def read_whole(master, path):
    with crypto.BlobReader(master, path) as r:
        return r.read_all()


@test
def blob_roundtrip_and_ranges():
    master = crypto.new_master()
    c = crypto.CHUNK
    for size in (0, 1, c - 1, c, c + 1, 3 * c + 5):
        data = os.urandom(size)
        path = os.path.join(tmp, f"blob{size}.lv")
        assert crypto.write_bytes(master, path, data) == size
        with crypto.BlobReader(master, path) as r:
            assert r.size == size and r.read_all() == data
            if size > 10:
                a, b = size // 3, size // 3 + min(size // 2, c + 7)
                assert b"".join(r.iter_range(a, b)) == data[a:b]
        # (a single byte would turn up in the ciphertext by chance)
        assert size < 16 or data[:64] not in open(path, "rb").read()


@test
def blob_tampering_is_detected():
    master = crypto.new_master()
    c, path = crypto.CHUNK, os.path.join(tmp, "tamper.lv")
    crypto.write_bytes(master, path, os.urandom(2 * c + 100))
    good = open(path, "rb").read()
    chunk = c + crypto.TAG
    cases = {"flipped byte": good[:500] + bytes([good[500] ^ 1]) + good[501:],
             "cut at a chunk boundary": good[:crypto.HEADER + 2 * chunk],
             "cut mid-chunk": good[:-50],
             "chunks swapped": good[:crypto.HEADER] + good[crypto.HEADER + chunk:
                                                         crypto.HEADER + 2 * chunk]
             + good[crypto.HEADER:crypto.HEADER + chunk] + good[crypto.HEADER + 2 * chunk:],
             "extended": good + good[-chunk:]}
    for name, bad in cases.items():
        open(path, "wb").write(bad)
        try:
            read_whole(master, path)
        except crypto.CorruptBlob:
            continue
        raise AssertionError(f"not detected: {name}")
    open(path, "wb").write(good)
    raises(crypto.CorruptBlob, read_whole, crypto.new_master(), path)


@test
def small_files_are_read_at_once():
    """crypto.read_small (previews): the same as BlobReader for every size,
    and a file that was cut anywhere is a damaged one, not a surprise."""
    master, path = crypto.new_master(), os.path.join(tmp, "small.lv")
    limit, around = crypto.SMALL, crypto.HEADER + crypto.TAG
    for size in (0, 1, 1000, limit - around - 1, limit - around, limit - around + 1,
                 limit, crypto.CHUNK, crypto.CHUNK + 1, 2 * crypto.CHUNK + 5):
        data = os.urandom(size)
        crypto.write_bytes(master, path, data)
        assert crypto.read_small(master, path) == read_whole(master, path) == data, size
    for size in (0, 700, crypto.CHUNK + 700):
        crypto.write_bytes(master, path, os.urandom(size))
        good = open(path, "rb").read()
        raises(crypto.CorruptBlob, crypto.read_small, crypto.new_master(), path)
        for bad in [good[:n] for n in (0, 3, crypto.HEADER - 1, crypto.HEADER, around - 1,
                                       around + size // 2, len(good) - 1) if n < len(good)] + [
                good + b"x", b"LVB2" + good[4:],
                good[:-1] + bytes([good[-1] ^ 1]), good[:6] + bytes([good[6] ^ 1]) + good[7:]]:
            open(path, "wb").write(bad)
            raises(crypto.CorruptBlob, crypto.read_small, master, path)
    raises(FileNotFoundError, crypto.read_small, master, path + ".none")


@test
def wrong_password_and_password_change():
    v = Vault(os.path.join(tmp, "pw", "vault"))
    v.create(PW)
    v.lock()
    raises(crypto.BadPassword, v.unlock, "wrong password")
    v.change_password(PW, PW2)
    raises(crypto.BadPassword, v.unlock, PW)
    v.unlock(PW2)
    assert v.unlocked
    keyfile = json.load(open(v.keyfile))
    assert keyfile["n"] >= 1 << 17 and PW2 not in json.dumps(keyfile)


@test
def hidden_vaults_are_picked_by_password():
    app = new_app("multi")
    first = app.vault.root
    app.api_lock(None)
    exc = raises(ApiError, app.api_create, {"password": PW})
    assert "другого сейфа" in str(exc)
    app.api_create({"password": PW2})
    second = app.vault.root
    assert second != first and second.startswith(app.extra_dir)
    app.api_lock(None)
    app.api_unlock({"password": PW})
    assert app.vault.root == first
    app.api_lock(None)
    app.api_unlock({"password": PW2})
    assert app.vault.root == second
    exc = raises(ApiError, app.api_password, {"old": PW2, "new": PW})
    assert "другого сейфа" in str(exc)


@test
def password_guessing_is_slowed_down():
    app = new_app("throttle")
    for _ in range(3):
        assert raises(ApiError, app.api_password,
                      {"old": "not the password", "new": "whatever 123"}).status == 403
    assert raises(ApiError, app.api_password,
                  {"old": PW, "new": "whatever 123"}).status == 429
    app.unlock_blocked_until = 0
    app.api_lock(None)
    app.unlock_fails = 0
    for _ in range(3):
        raises(ApiError, app.api_unlock, {"password": "nope nope"})
    assert raises(ApiError, app.api_unlock, {"password": PW}).status == 429


@test
def the_next_vault_knows_nothing_of_the_last_one():
    # the page of a second vault showed the first one's log and counters, and
    # a download still finishing after the lock wrote its run into the second
    app = new_app("next")
    old = app.syncer
    # the connections too («Журнал соединений»): they name the sites in use
    go, before = threading.Event(), time.time()

    def finishing():
        go.wait(20)
        netlog.note("late.fanbox.cc")
        netlog.link_owner("late.imgur.com", "imgur")

    old.thread = threading.Thread(target=finishing, daemon=True)
    old.thread.start()
    old.wait = lambda timeout=None: None  # as if the 15 s have passed
    netlog.note("api.fanbox.cc")
    netlog.link_owner("i.kemono.su", "kemono")

    def seen():
        return {h["host"] for h in app.api_netlog(None)["hosts"]}
    assert "api.fanbox.cc" in seen()
    assert netlog.owner("i.kemono.su") and netlog.since() <= before
    old.state.say("X: лайки (@someone): новое")
    old.state.new, old.state.finished, old.state.job = 31, 1.0, "links"
    app.backup.state.dest, app.backup.state.copied = "E:/Reliquary backup", 5
    app.checker.state.what, app.checker.state.total = "vault", 7
    first = app.vault
    app.api_lock(None)
    app.api_create({"password": PW2})
    state = app.api_state(None)
    text = json.dumps(state, ensure_ascii=False)
    assert "@someone" not in text and "Reliquary backup" not in text
    assert not state["sync"]["log"] and not state["sync"]["new"]
    assert state["sync"]["finished"] is None and state["sync"]["job"] is None
    assert not state["backup"]["copied"] and state["check"]["what"] is None
    assert old.vault is first and old.on_done is None
    assert app.syncer.vault is app.backup.vault is app.vault
    assert app.checker.vault is app.rekey.vault is app.vault
    assert app.syncer.on_done == app.after_sync
    go.set()
    old.thread.join(10)
    assert not {h for h in seen() if "fanbox" in h}, seen()
    assert not netlog.owner("i.kemono.su") and not netlog.owner("late.imgur.com")
    assert app.api_netlog(None)["since"] >= before
    # the same vault opened again keeps its own
    app.syncer.state.say("X: лайки (@me): новое")
    netlog.note("pbs.twimg.com")
    app.api_lock(None)
    app.api_unlock({"password": PW2})
    assert "@me" in json.dumps(app.api_state(None), ensure_ascii=False)
    assert "pbs.twimg.com" in seen()
    app.api_lock(None)
    app.api_unlock({"password": PW})
    assert app.vault.root == first.root and "pbs.twimg.com" not in seen()


@test
def locked_state_tells_nothing():
    app = new_app("leak")
    app.syncer.state.say("X: лайки (@someone): новое")
    app.syncer.state.pause("DeviantArt", 60)
    app.syncer.state.source = "X: лайки"
    app.login = {"site": "pixiv", "state": "ok", "name": "Somebody"}
    app.api_lock(None)
    app.login = {"site": "pixiv", "state": "ok", "name": "Somebody"}  # set late
    state = app.api_state(None)
    text = json.dumps(state, ensure_ascii=False)
    assert not state["unlocked"] and "settings" not in state
    assert state["sync"]["log"] == [] and state["sync"]["wait"] is None
    assert state["sync"]["source"] == "" and state["login"] == {"state": "idle"}
    # (the site list itself is the same for everyone and stays)
    assert "Somebody" not in text and "someone" not in text


@test
def vault_locks_with_windows():
    """Win+L / sleep (winlock.py) lock the vault; a running job is let
    finish and the vault locks right after it."""
    app = new_app("away")
    try:
        app.away("lock")
        assert not app.vault.unlocked
        app.api_unlock({"password": PW})
        app.vault.update_settings({"lock_away": False})
        app.away("sleep")
        assert app.vault.unlocked  # switched off
        app.vault.update_settings({"lock_away": True})
        app.syncer.state.running = True  # a download is under way
        app.away("lock")
        assert app.vault.unlocked and app.lock_when_idle
        app._tick()
        assert app.vault.unlocked
        app.syncer.state.running = False
        app._tick()
        assert not app.vault.unlocked and not app.lock_when_idle
        app.api_unlock({"password": PW})
        assert app.public_settings()["lock_away"] is True
    finally:
        app.syncer.state.running = False
        app.shutdown()
    needs(sys.platform == "win32", "Windows")
    # the watcher's window gets what Windows sends it
    seen = []
    winlock.watch(seen.append)
    user32 = ctypes.windll.user32
    user32.FindWindowExW.restype = ctypes.c_void_p
    user32.FindWindowExW.argtypes = (ctypes.c_void_p, ctypes.c_void_p,
                                     ctypes.c_wchar_p, ctypes.c_wchar_p)
    user32.SendMessageW.argtypes = (ctypes.c_void_p, ctypes.c_uint,
                                    ctypes.c_size_t, ctypes.c_ssize_t)
    user32.GetWindowThreadProcessId.argtypes = (ctypes.c_void_p,
                                                ctypes.c_void_p)

    def own_window():
        """This process's window only: the real app, if it is open, has one
        of the same class, and the messages below would lock its vault."""
        found, pid = None, ctypes.c_ulong()
        while True:
            found = user32.FindWindowExW(ctypes.c_void_p(-3), found,
                                         "ReliquaryAway", None)
            if not found:
                return None
            user32.GetWindowThreadProcessId(found, ctypes.byref(pid))
            if pid.value == os.getpid():
                return found

    until(own_window)
    hwnd = own_window()
    user32.SendMessageW(hwnd, winlock.WM_WTSSESSION_CHANGE,
                        winlock.WTS_SESSION_LOCK, 0)
    user32.SendMessageW(hwnd, winlock.WM_WTSSESSION_CHANGE, 0x8, 0)  # unlock
    user32.SendMessageW(hwnd, winlock.WM_POWERBROADCAST,
                        winlock.PBT_APMSUSPEND, 0)
    assert seen == ["lock", "sleep"], seen


@test
def settings_are_validated():
    app = new_app("settings")
    for bad in ({"proxy": "not a proxy"}, {"autolock_min": -1}, {"theme": "nope"},
                {"lang": "de"}, {"export_gif": "yes"},
                {"sites": {"twitter": {"kinds": {"exe": True}}}}):
        raises(ApiError, app.api_settings, bad)
    app.api_settings({"proxy": "socks5://127.0.0.1:1080", "lang": "en"})
    assert app.vault.settings["proxy"].startswith("socks5") and app.vault.ui_lang() == "en"
    app.api_settings({"proxy": ""})
    secret = "TOP-SECRET-TOKEN"
    app.vault.update_settings({"accounts": [{
        "id": "a1", "site": "twitter", "on": True, "sources": {"likes": True},
        "fields": {"username": "me", "auth_token": secret}}]})
    assert secret not in json.dumps(app.api_state(None))


@test
def small_edits_save_a_moment_later():
    """A favourite on a big vault doesn't wait for the whole index: it is
    written on a thread a moment later, and lock() writes what's left."""
    app = new_app("soon")
    try:
        v = app.vault
        fake_items(v, [("px:9:1", "pixiv", "a", "a1", "likes", "2026-01-01")])
        v.SOON = 0.2
        app.api_fav({"keys": ["px:9:1"], "on": True})
        until(lambda: not v._dirty)
        fresh = Vault(v.root)
        fresh.unlock(PW)
        assert fresh.item("px:9:1")["fav"] is True
        fresh.lock()
        v.SOON = 30  # not by the timer this time: lock() must write it
        app.api_fav({"keys": ["px:9:1"], "on": False})
        app.api_lock({})
        fresh = Vault(v.root)
        fresh.unlock(PW)
        assert fresh.item("px:9:1")["fav"] is False
        fresh.lock()
    finally:
        app.shutdown()


@test
def vaults_live_in_local_appdata():
    """Program Files can't be written to: the vaults live in
    %LOCALAPPDATA%\\Reliquary; old ones beside the program move there once."""
    root = os.path.join(tmp, "places")
    prog, local = os.path.join(root, "prog"), os.path.join(root, "local")
    env = {"LOCALAPPDATA": local}
    home = os.path.join(local, "Reliquary")
    os.makedirs(prog)
    # a new install: nothing to move, the vault will be made in AppData
    assert places.vault_dir(prog, env) == os.path.join(home, "vault")
    assert not os.path.exists(home)
    # vaults from before: moved whole, with ui.json and the extra vaults
    for name in ("vault", os.path.join("vaults", "ab12")):
        os.makedirs(os.path.join(prog, name))
        with open(os.path.join(prog, name, "vault.json"), "w") as f:
            f.write("{}")
    with open(os.path.join(prog, "vault", "ui.json"), "w") as f:
        f.write('{"theme": "coal"}')
    assert places.vault_dir(prog, env) == os.path.join(home, "vault")
    assert os.path.isfile(os.path.join(home, "vault", "ui.json"))
    assert os.path.isfile(os.path.join(home, "vaults", "ab12", "vault.json"))
    assert not os.path.exists(os.path.join(prog, "vault"))
    assert not os.path.exists(os.path.join(prog, "vaults"))
    # vaults in both places: never mixed, AppData wins, the old ones stay
    os.makedirs(os.path.join(prog, "vault"))
    with open(os.path.join(prog, "vault", "vault.json"), "w") as f:
        f.write("{}")
    assert places.move_old(prog, home) is None
    assert os.path.isfile(os.path.join(prog, "vault", "vault.json"))
    # a move that fails halfway puts back what had moved; the old place stays
    shutil.rmtree(home)
    os.makedirs(os.path.join(prog, "vaults", "cd34"))
    real = os.rename
    calls = []

    def flaky(src, dst):
        calls.append(src)
        if len(calls) == 2:
            raise OSError("in use")
        real(src, dst)
    os.rename = flaky
    try:
        assert places.vault_dir(prog, env) == os.path.join(prog, "vault")
    finally:
        os.rename = real
    assert os.path.isfile(os.path.join(prog, "vault", "vault.json"))
    assert os.path.isdir(os.path.join(prog, "vaults", "cd34"))
    assert not os.path.exists(os.path.join(home, "vault"))
    # a portable copy keeps them beside the program
    open(os.path.join(prog, "portable"), "w").close()
    assert places.vault_dir(prog, env) == os.path.join(prog, "vault")


@test
def a_file_being_read_is_swapped_a_moment_later():
    """Windows refuses to replace a file that is open: for the page, which asks
    for the theme every second, for a backup, for an antivirus."""
    v = Vault(os.path.join(tmp, "swapped", "vault"))
    v.create(PW)
    v.set_ui_lang("en")
    v.set_ui_theme("jade")
    done, odd = threading.Event(), set()

    def page():
        while not done.is_set():
            odd.add((v.ui_theme(), v.ui_lang()))
    pages = [threading.Thread(target=page) for _ in range(3)]
    for p in pages:
        p.start()
    try:
        for n in range(150):
            v.set_ui_theme(("mono", "jade")[n % 2])
    finally:
        done.set()
        for p in pages:
            p.join()
    assert odd <= {("mono", "en"), ("jade", "en")}, odd
    # somebody else's hold on it
    for name, change in (("ui.json", lambda: v.set_ui_theme("dusk")),
                         ("index.lv", lambda: v.save_index(force=True)),
                         ("settings.lv", lambda: v.update_settings({"tile": 200}))):
        held = open(os.path.join(v.root, name), "rb")
        threading.Timer(.2, held.close).start()
        change()
        assert held.closed, name
    assert v.ui_theme() == "dusk"
    # for good: said, not waited for without end
    fresh = os.path.join(tmp, "swapped", "fresh")
    open(fresh, "w").close()
    with open(v.keyfile, "rb"):
        raises(PermissionError, places.patiently, os.replace, fresh, v.keyfile, .1)
