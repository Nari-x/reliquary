"""Where the vaults live, and how one file takes the place of another.

The program's own folder may be read-only (Program Files), so the vaults
live in %LOCALAPPDATA%\\Reliquary. A portable copy (a file named
"portable" next to the program) keeps them beside the program instead.

Vaults made back when they lived beside the program are moved over once,
on start (move_old), with a rename: on the same disk nothing is copied and
nothing can be half-done. If the rename can't be done (another disk, a
file in use) everything that moved is put back and the old place stays.
"""
import os
import sys
import time

APP = "Reliquary"
MOVABLE = ("vault", "vaults")  # the first vault (with ui.json) and the others


def frozen():
    """Built into Reliquary.exe (tools/build.py), not run by Python."""
    return bool(getattr(sys, "frozen", False))


def program_dir():
    """Where the program is: the folder of run.py, or of Reliquary.exe (its
    own files are one level deeper then, see bundled())."""
    if frozen():
        return os.path.dirname(os.path.abspath(sys.executable))
    return os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def patiently(move, old, new, seconds=3):
    """os.replace or os.rename. Windows refuses while somebody has the file
    open: a backup that copies it, an antivirus that looks at a fresh one.
    Mostly they are done with it in a moment."""
    until = time.monotonic() + seconds
    while True:
        try:
            return move(old, new)
        except PermissionError:
            if time.monotonic() >= until:
                raise
            time.sleep(.02)


def bundled(name):
    """A file that comes with the program (the icon; ffmpeg in the build)."""
    return os.path.join(getattr(sys, "_MEIPASS", None) or program_dir()
                        if frozen() else program_dir(), name)


def portable(folder=None):
    """The vaults stay beside the program."""
    return os.path.exists(os.path.join(folder or program_dir(), "portable"))


def data_home(program_dir, env=None):
    env = os.environ if env is None else env
    if portable(program_dir):
        return program_dir
    base = env.get("LOCALAPPDATA") or os.path.join(
        os.path.expanduser("~"), "AppData", "Local")
    return os.path.join(base, APP)


def _has_vaults(folder):
    return os.path.isfile(os.path.join(folder, "vault", "vault.json")) or \
        os.path.isdir(os.path.join(folder, "vaults"))


def move_old(program_dir, home):
    """The program folder's vaults -> home. Returns "moved", "kept" (could
    not move: keep using the old place), or None (nothing to do: no old
    vaults, the same folder, or home has vaults already — never mixed)."""
    same = os.path.normcase(os.path.abspath(program_dir)) == \
        os.path.normcase(os.path.abspath(home))
    if same or not _has_vaults(program_dir):
        return None
    if any(os.path.exists(os.path.join(home, n)) for n in MOVABLE):
        return None
    try:
        os.makedirs(home, exist_ok=True)
    except OSError:
        return "kept"
    done = []
    try:
        for name in MOVABLE:
            src = os.path.join(program_dir, name)
            if os.path.exists(src):
                os.rename(src, os.path.join(home, name))
                done.append(name)
    except OSError:
        for name in reversed(done):
            try:
                os.rename(os.path.join(home, name),
                          os.path.join(program_dir, name))
            except OSError:
                pass
        return "kept"
    return "moved"


def vault_dir(program_dir, env=None):
    """The first vault's folder for this start (moving old vaults first)."""
    home = data_home(program_dir, env)
    if move_old(program_dir, home) == "kept":
        home = program_dir
    return os.path.join(home, "vault")
