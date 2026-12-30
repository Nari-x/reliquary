"""One Reliquary per vaults folder. Two on the same vaults would overwrite
each other's index: a download made in one is lost when the other saves.
The second start shows the first one's window instead.

A named mutex (Windows drops it with the process, however that ends) and a
mark on the window, both named after the folder: the .exe, `python run.py`
and a portable copy meet only when their vaults are the same.

Windows only; elsewhere every start is the only one.
"""
import ctypes
import hashlib
import os
import sys
import time

# held by every running Reliquary.exe that is not a portable copy: the
# installer (tools/reliquary.iss, AppMutex) waits until it is closed
INSTALLED = "Reliquary.exe is running"
_held = []  # until the process ends


def _windows():
    from ctypes import wintypes
    user32 = ctypes.WinDLL("user32", use_last_error=True)
    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel32.CreateMutexW.restype = wintypes.HANDLE
    kernel32.CreateMutexW.argtypes = (wintypes.LPVOID, wintypes.BOOL,
                                      wintypes.LPCWSTR)
    kernel32.CloseHandle.argtypes = (wintypes.HANDLE,)
    for fn in (user32.IsIconic, user32.SetForegroundWindow):
        fn.argtypes = (wintypes.HWND,)
    user32.ShowWindow.argtypes = (wintypes.HWND, ctypes.c_int)
    user32.GetPropW.argtypes = (wintypes.HWND, wintypes.LPCWSTR)
    user32.GetPropW.restype = wintypes.HANDLE
    user32.SetPropW.argtypes = (wintypes.HWND, wintypes.LPCWSTR,
                                wintypes.HANDLE)
    return user32, kernel32


def name_of(home):
    """The same for every spelling of the folder."""
    path = os.path.normcase(os.path.realpath(home))
    return "Reliquary-" + hashlib.sha256(path.encode()).hexdigest()[:32]


def hold(name):
    """Take the name for this process; False if another process has it."""
    if sys.platform != "win32":
        return True
    _, kernel32 = _windows()
    ctypes.set_last_error(0)
    handle = kernel32.CreateMutexW(None, False, name)
    if handle and ctypes.get_last_error() == 183:  # ERROR_ALREADY_EXISTS
        kernel32.CloseHandle(handle)
        return False
    _held.append(handle)
    return True


def release():
    """Give every held name back (tools/try_release.py)."""
    while _held:
        _windows()[1].CloseHandle(_held.pop())


def mark(hwnd, home):
    """The window the second start should show."""
    if sys.platform == "win32":
        _windows()[0].SetPropW(hwnd, name_of(home), 1)


def find(home):
    if sys.platform != "win32":
        return None
    from ctypes import wintypes
    user32, _ = _windows()
    name, found = name_of(home), []

    @ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
    def look(hwnd, _):
        if user32.GetPropW(hwnd, name):
            found.append(hwnd)
            return False
        return True
    user32.EnumWindows(look, 0)
    return found[0] if found else None


def show(hwnd):
    user32, _ = _windows()
    if user32.IsIconic(hwnd):
        user32.ShowWindow(hwnd, 9)  # SW_RESTORE
    user32.SetForegroundWindow(hwnd)


def only_one(home, wait=10, show=show):
    """"first": this one may start. "shown": another one has these vaults,
    its window is in front now. "busy": another one has them but no window
    (it is closing, or runs in the browser) even after the wait."""
    until = time.time() + wait
    while True:
        if hold(name_of(home)):
            return "first"
        window = find(home)
        if window:
            show(window)
            return "shown"
        if time.time() >= until:
            return "busy"
        time.sleep(.2)


def say(text, question=False):
    """A plain Windows message, for when there is no page to say it on.
    -> True: «Да» was pressed."""
    if sys.platform != "win32":
        print(text)
        return False
    flags = 0x4 | 0x20 if question else 0x40  # MB_YESNO | ICONQUESTION, ICONINFO
    return ctypes.windll.user32.MessageBoxW(
        None, text, "Reliquary", flags | 0x10000) == 6  # SETFOREGROUND, IDYES
