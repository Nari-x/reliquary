"""Windows tells the app when the session is locked (Win+L, the screen
going off with a sign-in required) and when the computer goes to sleep:
an invisible message-only window gets WM_WTSSESSION_CHANGE and
WM_POWERBROADCAST. App.away() locks the vault then.

Windows only; elsewhere watch() does nothing.
"""
import ctypes
import sys
import threading

WM_WTSSESSION_CHANGE = 0x02B1
WTS_SESSION_LOCK = 0x7
WM_POWERBROADCAST = 0x0218
PBT_APMSUSPEND = 0x4
NOTIFY_FOR_THIS_SESSION = 0
DEVICE_NOTIFY_WINDOW_HANDLE = 0
HWND_MESSAGE = -3


def watch(on_away):
    """Start the watcher thread; on_away("lock" | "sleep") is called from
    it. Returns the thread, or None where there is nothing to watch."""
    if sys.platform != "win32":
        return None
    thread = threading.Thread(target=_loop, args=(on_away,), daemon=True,
                              name="winlock")
    thread.start()
    return thread


def _loop(on_away):
    from ctypes import wintypes
    user32 = ctypes.WinDLL("user32", use_last_error=True)
    wtsapi = ctypes.WinDLL("wtsapi32", use_last_error=True)
    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    LRESULT = ctypes.c_ssize_t
    WNDPROC = ctypes.WINFUNCTYPE(LRESULT, wintypes.HWND, wintypes.UINT,
                                 wintypes.WPARAM, wintypes.LPARAM)

    class WNDCLASSW(ctypes.Structure):
        _fields_ = [("style", wintypes.UINT), ("lpfnWndProc", WNDPROC),
                    ("cbClsExtra", ctypes.c_int), ("cbWndExtra", ctypes.c_int),
                    ("hInstance", wintypes.HINSTANCE),
                    ("hIcon", wintypes.HANDLE), ("hCursor", wintypes.HANDLE),
                    ("hbrBackground", wintypes.HANDLE),
                    ("lpszMenuName", wintypes.LPCWSTR),
                    ("lpszClassName", wintypes.LPCWSTR)]

    user32.DefWindowProcW.argtypes = (wintypes.HWND, wintypes.UINT,
                                      wintypes.WPARAM, wintypes.LPARAM)
    user32.DefWindowProcW.restype = LRESULT
    user32.CreateWindowExW.argtypes = (
        wintypes.DWORD, wintypes.LPCWSTR, wintypes.LPCWSTR, wintypes.DWORD,
        ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int,
        wintypes.HWND, wintypes.HMENU, wintypes.HINSTANCE, wintypes.LPVOID)
    user32.CreateWindowExW.restype = wintypes.HWND
    user32.GetMessageW.argtypes = (ctypes.POINTER(wintypes.MSG), wintypes.HWND,
                                   wintypes.UINT, wintypes.UINT)
    user32.RegisterSuspendResumeNotification.argtypes = (wintypes.HANDLE,
                                                         wintypes.DWORD)
    user32.RegisterSuspendResumeNotification.restype = wintypes.HANDLE
    wtsapi.WTSRegisterSessionNotification.argtypes = (wintypes.HWND,
                                                      wintypes.DWORD)
    kernel32.GetModuleHandleW.restype = wintypes.HMODULE

    def proc(hwnd, msg, wparam, lparam):
        try:
            if msg == WM_WTSSESSION_CHANGE and wparam == WTS_SESSION_LOCK:
                on_away("lock")
            elif msg == WM_POWERBROADCAST and wparam == PBT_APMSUSPEND:
                on_away("sleep")
        except Exception:  # noqa: BLE001 (never let it out into Windows)
            pass
        return user32.DefWindowProcW(hwnd, msg, wparam, lparam)

    callback = WNDPROC(proc)  # kept alive by this frame for the loop's life
    instance = kernel32.GetModuleHandleW(None)
    cls = WNDCLASSW(lpfnWndProc=callback, hInstance=instance,
                    lpszClassName="ReliquaryAway")
    if not user32.RegisterClassW(ctypes.byref(cls)):
        return
    hwnd = user32.CreateWindowExW(0, cls.lpszClassName, "Reliquary", 0,
                                  0, 0, 0, 0, HWND_MESSAGE, None, instance,
                                  None)
    if not hwnd:
        return
    wtsapi.WTSRegisterSessionNotification(hwnd, NOTIFY_FOR_THIS_SESSION)
    # modern standby sends the suspend notice only to those who asked
    user32.RegisterSuspendResumeNotification(hwnd, DEVICE_NOTIFY_WINDOW_HANDLE)
    msg = wintypes.MSG()
    while user32.GetMessageW(ctypes.byref(msg), None, 0, 0) > 0:
        user32.TranslateMessage(ctypes.byref(msg))
        user32.DispatchMessageW(ctypes.byref(msg))
