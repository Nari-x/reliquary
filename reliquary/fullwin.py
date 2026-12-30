"""The app's window over the whole screen, for a video.

pywebview's own toggle_fullscreen goes in steps the eye catches (restore
animation, border, place, size) and forgets the size a maximized window
would go back to. Here it is one change both ways, as browsers do it: the
frame's style bits off and one SetWindowPos to the monitor's rectangle; then
the same bits and rectangle back. The window's state (normal / maximized)
never changes, so Windows itself keeps the size for «restore».

Windows only; elsewhere the page's own full screen is used.
"""
import ctypes
import sys
from ctypes import wintypes

GWL_STYLE = -16
FRAME = 0x00C00000 | 0x00040000  # WS_CAPTION | WS_THICKFRAME
SWP = 0x0004 | 0x0010 | 0x0020   # NOZORDER | NOACTIVATE | FRAMECHANGED
DWM_CORNERS, DWM_BORDER = 33, 34


class _Monitor(ctypes.Structure):
    _fields_ = [("size", wintypes.DWORD), ("whole", wintypes.RECT),
                ("work", wintypes.RECT), ("flags", wintypes.DWORD)]


def _api():
    u = ctypes.WinDLL("user32", use_last_error=True)
    u.GetWindowLongPtrW.argtypes = (wintypes.HWND, ctypes.c_int)
    u.GetWindowLongPtrW.restype = ctypes.c_ssize_t
    u.SetWindowLongPtrW.argtypes = (wintypes.HWND, ctypes.c_int,
                                    ctypes.c_ssize_t)
    u.SetWindowLongPtrW.restype = ctypes.c_ssize_t
    u.GetWindowRect.argtypes = (wintypes.HWND, ctypes.c_void_p)
    u.SetWindowPos.argtypes = (wintypes.HWND, wintypes.HWND) + \
        (ctypes.c_int,) * 4 + (wintypes.UINT,)
    u.MonitorFromWindow.argtypes = (wintypes.HWND, wintypes.DWORD)
    u.MonitorFromWindow.restype = wintypes.HANDLE
    u.MonitorFromRect.argtypes = (ctypes.c_void_p, wintypes.DWORD)
    u.MonitorFromRect.restype = wintypes.HANDLE
    u.GetMonitorInfoW.argtypes = (wintypes.HANDLE, ctypes.c_void_p)
    return u


def _dwm(hwnd, attr, value):
    try:
        v = wintypes.DWORD(value)
        ctypes.windll.dwmapi.DwmSetWindowAttribute(
            wintypes.HWND(hwnd), attr, ctypes.byref(v), ctypes.sizeof(v))
    except Exception:  # older Windows: no rounded corners to switch off
        pass


def _place(u, hwnd, r):
    u.SetWindowPos(hwnd, None, r.left, r.top, r.right - r.left,
                   r.bottom - r.top, SWP)


def enter(hwnd):
    """-> what leave() needs to put the window back, or None."""
    if sys.platform != "win32":
        return None
    u = _api()
    was, mon = wintypes.RECT(), _Monitor()
    mon.size = ctypes.sizeof(mon)
    if not u.GetWindowRect(hwnd, ctypes.byref(was)) or not u.GetMonitorInfoW(
            u.MonitorFromWindow(hwnd, 2), ctypes.byref(mon)):
        return None
    style = u.GetWindowLongPtrW(hwnd, GWL_STYLE)
    _dwm(hwnd, DWM_CORNERS, 1)           # square
    _dwm(hwnd, DWM_BORDER, 0xFFFFFFFE)   # none
    u.SetWindowLongPtrW(hwnd, GWL_STYLE, style & ~FRAME)
    _place(u, hwnd, mon.whole)
    return style & FRAME, was


def leave(hwnd, saved):
    frame, was = saved
    u = _api()
    _dwm(hwnd, DWM_CORNERS, 0)
    _dwm(hwnd, DWM_BORDER, 0xFFFFFFFF)
    # only the frame's bits: minimizing or so may have changed the others
    u.SetWindowLongPtrW(hwnd, GWL_STYLE,
                        u.GetWindowLongPtrW(hwnd, GWL_STYLE) | frame)
    if not u.MonitorFromRect(ctypes.byref(was), 0):  # that monitor is gone
        mon = _Monitor()
        mon.size = ctypes.sizeof(mon)
        u.GetMonitorInfoW(u.MonitorFromWindow(hwnd, 2), ctypes.byref(mon))
        w, h = was.right - was.left, was.bottom - was.top
        x, y = mon.work.left + 40, mon.work.top + 40
        was = wintypes.RECT(x, y, min(x + w, mon.work.right),
                            min(y + h, mon.work.bottom))
    _place(u, hwnd, was)
