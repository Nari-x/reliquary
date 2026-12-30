"""The long works on a vault: the check, a new key, backup and restore."""
import json
import os
import shutil
import time

from common import (
    PW, PW2, blob_files, flip_byte, make_folder, new_app, raises, run_import, test, tmp,
    wait_for)
from reliquary import crypto
from reliquary.server import ApiError, App
from reliquary.vault import Vault

backup_name = "Reliquary backup"  # what a new backup folder is called


@test
def backup_is_a_working_copy():
    app = new_app("backup")
    run_import(app, [make_folder("src3")])
    raises(ApiError, app.api_backup, {"dir": app.vault.root})
    os.makedirs(app.extra_dir, exist_ok=True)
    raises(ApiError, app.api_backup, {"dir": app.extra_dir})
    target = os.path.join(tmp, "usb")
    os.makedirs(target)
    app.api_backup({"dir": target})
    app.backup.wait(60)
    assert not app.backup.state.error, app.backup.state.error
    copy = Vault(os.path.join(target, backup_name))
    raises(crypto.BadPassword, copy.unlock, "wrong password")
    copy.unlock(PW)
    assert len(copy.items()) == 3
    with copy.open_blob(copy.items()[0]["blob"]) as r:
        assert r.read_all()
    # it is a mirror: what the vault has no more leaves the copy, and so does
    # what a copy cut short has left there
    half = os.path.join(copy.root, "blobs", "00", "half.lv.tmp")
    os.makedirs(os.path.dirname(half), exist_ok=True)
    open(half, "wb").close()
    key = app.vault.items()[0]["key"]
    app.api_delete({"keys": [key]})
    app.api_trash({"action": "purge", "keys": [key]})
    app.api_backup({"dir": target})
    assert wait_for(app.backup).removed == 3  # the file, its preview, the half
    here, there = ([os.path.basename(p) for p in blob_files(root)] for root in (app.vault.root, copy.root))
    assert here == there and len(there) == 4


@test
def backup_can_be_restored():
    app = new_app("restore-src")
    run_import(app, [make_folder("src-restore")])
    drive = os.path.join(tmp, "usb-restore")
    os.makedirs(drive)
    app.api_backup({"dir": drive})
    app.backup.wait(60)
    # a new computer: no vault yet
    fresh = App(os.path.join(tmp, "restore-new", "vault"))
    assert not fresh.api_state(None)["exists"]
    raises(ApiError, fresh.api_restore, {"dir": os.path.join(tmp, "nothing-here"), "password": PW})
    assert raises(ApiError, fresh.api_restore, {"dir": drive, "password": "not this one"}).status == 403
    fresh.api_restore({"dir": drive, "password": PW})        # the drive itself is enough
    fresh.restore.wait(60)
    assert fresh.restore.state.ok, fresh.restore.state.error
    fresh.api_unlock({"password": PW})
    assert fresh.vault.root == fresh.home and len(fresh.vault.items()) == 3
    with fresh.vault.open_blob(fresh.vault.items()[0]["blob"]) as r:
        assert r.read_all()
    fresh.api_lock(None)
    # the same vault twice would be two vaults under one password
    exc = raises(ApiError, fresh.api_restore, {"dir": drive, "password": PW})
    assert "уже есть" in str(exc)
    # next to another vault it becomes an extra one
    other = App(os.path.join(tmp, "restore-other", "vault"))
    other.api_create({"password": PW2})
    other.api_lock(None)
    other.api_restore({"dir": os.path.join(drive, backup_name), "password": PW})
    other.restore.wait(60)
    assert other.restore.state.ok, other.restore.state.error
    other.api_unlock({"password": PW})
    assert other.vault.root.startswith(other.extra_dir) and len(other.vault.items()) == 3
    leftovers = [n for n in os.listdir(os.path.dirname(other.home)) if n.startswith(".lv-restore")]
    assert not leftovers, leftovers


@test
def check_finds_damage_and_repairs_it():
    app = new_app("check")
    run_import(app, [make_folder("src-check")])
    v = app.vault
    target = os.path.join(tmp, "usb-check")
    os.makedirs(target)
    app.vault.update_settings({"backup_dir": target})
    app.api_backup({})
    app.backup.wait(60)
    app.api_check({"action": "vault"})
    st = wait_for(app.checker)
    assert st.total == 6 and not st.broken and not st.error, st.snapshot()
    app.api_check({"action": "backup"})
    st = wait_for(app.checker)
    assert st.total == 6 and not st.broken and st.behind == 0 and not st.error, st.error
    items = {i["filename"]: i for i in v.items()}
    flip_byte(v.blob_path(items["red.png"]["blob"]))            # a damaged file
    os.remove(v.blob_path(items["кот.jpg"]["thumb"]))            # a lost preview
    app.api_check({"action": "vault"})
    st = wait_for(app.checker)
    found = {(b["name"], b["part"], b["why"]) for b in st.broken}
    assert found == {("red.png", "file", "corrupt"), ("кот.jpg", "thumb", "missing")}, found
    app.api_check({"action": "repair"})
    st = wait_for(app.checker)
    assert st.fixed == 2 and not st.broken, st.snapshot()
    with v.open_blob(items["red.png"]["blob"]) as r:
        assert r.read_all()
    # the copy itself got damaged: the check sees it, and "repair" has the
    # backup take that file again
    copy_dir = os.path.join(target, backup_name)
    flip_byte(os.path.join(copy_dir, os.path.relpath(v.blob_path(items["red.png"]["blob"]), v.root)))
    app.api_check({"action": "backup"})
    st = wait_for(app.checker)
    assert [(b["name"], b["why"]) for b in st.broken] == [("red.png", "corrupt")], st.snapshot()
    assert app.api_check({"action": "repair"}).get("backup")
    app.backup.wait(60)
    assert app.backup.state.copied >= 1 and not app.backup.state.error
    app.api_check({"action": "backup"})
    st = wait_for(app.checker)
    assert not st.broken and not st.error, st.snapshot()
    # no backup at hand: a preview is made again, a file can only be dropped,
    # and then it is neither kept nor remembered as deleted
    shutil.rmtree(target)
    flip_byte(v.blob_path(items["red.png"]["blob"]))
    flip_byte(v.blob_path(items["кот.jpg"]["thumb"]), 40)
    app.api_check({"action": "vault"})
    wait_for(app.checker)
    app.api_check({"action": "repair"})
    st = wait_for(app.checker)
    assert st.fixed == 1 and [b["name"] for b in st.broken] == ["red.png"], st.snapshot()
    assert app.api_check({"action": "forget"})["done"] == 1
    key = items["red.png"]["key"]
    assert not v.known(key) and len(v.items()) == 2
    app.api_check({"action": "vault"})
    st = wait_for(app.checker)
    assert not st.broken and st.orphans == 0, st.snapshot()


@test
def password_change_can_reencrypt_everything():
    app = new_app("rekey")
    run_import(app, [make_folder("src-rekey")])
    v = app.vault
    old_master, old_keyfile = v.master, json.load(open(v.keyfile))
    target = os.path.join(tmp, "usb-rekey")
    os.makedirs(target)
    app.api_backup({"dir": target})
    app.backup.wait(60)
    app.api_password({"old": PW, "new": PW2, "rekey": True})
    st = wait_for(app.rekey)
    assert st.ok and st.done == st.total == 6 and not st.error, st.snapshot()
    assert v.master != old_master and not v.rekeying
    assert "next" not in json.load(open(v.keyfile))
    files = blob_files(v.root)
    for path in files:   # the new key reads every file, the old key none
        crypto.check_file(v.master, path)
        raises(crypto.CorruptBlob, crypto.check_file, old_master, path)
    assert crypto.unwrap_master(old_keyfile, PW) == old_master   # ...and that is all it gives
    app.api_lock(None)
    raises(ApiError, app.api_unlock, {"password": PW})
    app.api_unlock({"password": PW2})
    assert len(app.vault.items()) == 3
    # the backup notices files rewritten in place (same size, new time)
    app.api_backup({"dir": target})
    app.backup.wait(60)
    assert app.backup.state.copied >= 6, app.backup.state.snapshot()
    copy = Vault(os.path.join(target, backup_name))
    copy.unlock(PW2)
    for item in copy.items():
        with copy.open_blob(item["blob"]) as r:
            assert r.read_all()


@test
def interrupted_reencryption_carries_on():
    app = new_app("rekey2")
    run_import(app, [make_folder("src-rekey2")])
    v = app.vault
    v.begin_rekey(PW)
    files = v.blob_files()
    for path in files[:3]:                  # stopped halfway
        assert v.rekey_file(path)
    assert app.api_items({})["total"] == 3
    for item in v.items():                  # both halves stay readable
        with v.open_blob(item["blob"]) as r:
            assert r.read_all()
    assert "Перешифровка" in str(raises(ApiError, app.api_sync, {"sites": ["twitter"]}))
    assert raises(ApiError, app.api_password, {"old": PW, "new": PW2})
    app.api_fav({"keys": [v.items()[0]["key"]], "on": True})   # an index save in between
    app.api_lock(None)
    app.api_unlock({"password": PW})        # carries on by itself
    st = wait_for(app.rekey)
    assert st.ok and not app.vault.rekeying, st.snapshot()
    for path in files:
        crypto.check_file(app.vault.master, path)
    app.api_lock(None)
    app.api_unlock({"password": PW})
    assert sum(bool(i.get("fav")) for i in app.vault.items()) == 1


@test
def files_nobody_knows_are_cleared_away():
    app = new_app("orphans")
    run_import(app, [make_folder("src-orphans")])
    v = app.vault
    assert "Сначала проверь" in str(raises(ApiError, app.api_check, {"action": "orphans"}))
    lost = [v.blob_path(v.put_bytes(b"x" * 1000)) for _ in range(2)]  # written, and there the program died
    app.api_check({"action": "vault"})
    st = wait_for(app.checker)
    assert st.orphans == 2 and st.orphan_bytes == sum(map(os.path.getsize, lost)) and not st.broken
    assert app.api_check({"action": "orphans"})["done"] == 2 and app.checker.state.orphans == 0
    assert not any(map(os.path.exists, lost)) and len(blob_files(v.root)) == 6
    # what a check found has names in it: a lock takes them along
    flip_byte(v.blob_path(v.items()[0]["blob"]))
    app.api_check({"action": "vault"})
    assert len(wait_for(app.checker).broken) == 1
    app.api_lock(None)
    assert not app.checker.state.broken


@test
def a_paused_reencryption_keeps_the_vault_no_longer_open():
    app = new_app("rekey3")
    run_import(app, [make_folder("src-rekey3")])
    v, real = app.vault, app.vault.rekey_file
    assert "не начата" in str(raises(ApiError, app.api_rekey, {}))

    def and_pause(path):  # «Остановить» while the first file is rewritten
        app.api_rekey({"action": "stop"})
        return real(path)

    v.rekey_file = and_pause
    app.api_password({"old": PW, "new": PW2, "rekey": True})
    st = wait_for(app.rekey)
    assert v.rekeying and st.done == 1 and not st.ok and not st.error, st.snapshot()
    v.rekey_file = real
    assert "не закончена" in str(raises(ApiError, app.api_check, {"action": "vault"}))
    # nobody at the computer: the vault locks as it always does
    v.update_settings({"autolock_min": 5})
    app.activity = time.time() - 4 * 60
    app._tick()
    assert v.unlocked
    app.activity = 0
    app.syncer.state.running = True  # not in the middle of a job
    app._tick()
    assert v.unlocked
    app.syncer.state.running = False
    app._tick()
    assert not v.unlocked
    app.api_unlock({"password": PW2})  # …and it carries on by itself
    assert wait_for(app.rekey).ok and not v.rekeying
    # by hand: not next to another job
    v.begin_rekey(PW2)
    app.syncer.state.running = True
    assert "конца скачивания" in str(raises(ApiError, app.api_rekey, {}))
    app.syncer.state.running = False
    app.api_rekey({})
    assert wait_for(app.rekey).ok and not v.rekeying and len(v.items()) == 3
