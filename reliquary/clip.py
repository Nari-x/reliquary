"""A picture from the vault onto the Windows clipboard, and off it again.

The page could copy by itself (navigator.clipboard), but then the picture
would also land in Windows' clipboard history (Win+V) and, when it is on,
in the cloud clipboard synced to other devices: copies of a private file
outside the vault that outlive it. Put here by the app, the clipboard data
carries the formats Windows reads as "keep this out of the history, don't
upload it, clipboard monitors look away", and the app clears the clipboard
when the vault locks if the picture is still the last thing copied.

Nothing goes to the disk: the picture is decoded in memory and handed to
the clipboard as a bitmap (CF_DIB, read by every program) plus PNG (keeps
transparency; browsers and chat apps prefer it).
"""
import ctypes
import io
import sys
import threading
import time

from PIL import Image

from . import media

MAX_PIXELS = 50_000_000  # ~200 MB as a bitmap: past that the export is the way

CF_DIB = 8
GMEM_MOVEABLE = 0x0002
# the formats Windows' clipboard history and cloud clipboard look for:
# https://learn.microsoft.com/windows/win32/dataxchg/clipboard-formats
PRIVATE = {"ExcludeClipboardContentFromMonitorProcessing": b"\0\0\0\0",
           "CanIncludeInClipboardHistory": b"\0\0\0\0",
           "CanUploadToCloudClipboard": b"\0\0\0\0"}

_lock = threading.Lock()
_ours = None  # the clipboard's sequence number right after our copy


class ClipError(Exception):
    pass


def available():
    return sys.platform == "win32"


def _api():
    from ctypes import wintypes as w
    user32 = ctypes.WinDLL("user32", use_last_error=True)
    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    sig = {
        (user32, "OpenClipboard"): ([w.HWND], w.BOOL),
        (user32, "CloseClipboard"): ([], w.BOOL),
        (user32, "EmptyClipboard"): ([], w.BOOL),
        (user32, "SetClipboardData"): ([w.UINT, w.HANDLE], w.HANDLE),
        (user32, "RegisterClipboardFormatW"): ([w.LPCWSTR], w.UINT),
        (user32, "GetClipboardSequenceNumber"): ([], w.DWORD),
        (user32, "CreateWindowExW"): ([w.DWORD, w.LPCWSTR, w.LPCWSTR, w.DWORD,
                                       ctypes.c_int, ctypes.c_int, ctypes.c_int,
                                       ctypes.c_int, w.HWND, w.HMENU,
                                       w.HINSTANCE, w.LPVOID], w.HWND),
        (user32, "DestroyWindow"): ([w.HWND], w.BOOL),
        (kernel32, "GlobalAlloc"): ([w.UINT, ctypes.c_size_t], w.HGLOBAL),
        (kernel32, "GlobalLock"): ([w.HGLOBAL], w.LPVOID),
        (kernel32, "GlobalUnlock"): ([w.HGLOBAL], w.BOOL),
        (kernel32, "GlobalFree"): ([w.HGLOBAL], w.HGLOBAL),
    }
    for (dll, name), (args, res) in sig.items():
        fn = getattr(dll, name)
        fn.argtypes, fn.restype = args, res
    return user32, kernel32


class _Open:
    """The clipboard, opened for a hidden window of our own: with no owner
    window, Windows refuses SetClipboardData after EmptyClipboard. Another
    program may hold it for a moment, so it is tried for a while."""

    def __init__(self):
        self.user32, self.kernel32 = _api()

    def __enter__(self):
        u = self.user32
        self.hwnd = u.CreateWindowExW(0, "STATIC", None, 0, 0, 0, 0, 0,
                                      None, None, None, None)
        for _ in range(50):
            if u.OpenClipboard(self.hwnd):
                return self
            time.sleep(0.02)
        if self.hwnd:
            u.DestroyWindow(self.hwnd)
        raise ClipError("Буфер обмена занят другой программой — попробуй ещё раз")

    def put(self, fmt, data):
        k = self.kernel32
        mem = k.GlobalAlloc(GMEM_MOVEABLE, len(data))
        if not mem:
            raise ClipError("Не хватило памяти для буфера обмена")
        ptr = k.GlobalLock(mem)
        ctypes.memmove(ptr, data, len(data))
        k.GlobalUnlock(mem)
        if not self.user32.SetClipboardData(fmt, mem):
            k.GlobalFree(mem)  # not taken: still ours to free
            raise ClipError("Windows не принял картинку в буфер обмена")

    def __exit__(self, *exc):
        self.user32.CloseClipboard()
        if self.hwnd:
            self.user32.DestroyWindow(self.hwnd)


def encode(data):
    """Picture bytes -> (DIB, PNG, was it an animation)."""
    try:
        im = media.open_image(data)
        if im.width * im.height > MAX_PIXELS:
            raise ClipError("Картинка слишком большая для буфера обмена — "
                            "сохрани её «Экспортом»")
        frames = getattr(im, "n_frames", 1)
        im.seek(0)
        im.load()
    except ClipError:
        raise
    except Exception:
        raise ClipError("Эту картинку не получилось прочитать") from None
    rgba = im.convert("RGBA")
    png = io.BytesIO()
    rgba.save(png, "PNG", compress_level=1)
    # the bitmap has no transparency: flatten it onto white
    flat = Image.new("RGB", rgba.size, (255, 255, 255))
    flat.paste(rgba, mask=rgba.getchannel("A"))
    bmp = io.BytesIO()
    flat.save(bmp, "BMP")
    return bmp.getvalue()[14:], png.getvalue(), frames > 1  # DIB = BMP minus its file header


def copy_picture(data):
    """Put a picture on the clipboard -> True if only its first frame went."""
    global _ours
    if not available():
        raise ClipError("Копирование картинки работает только в Windows")
    dib, png, animated = encode(data)
    with _lock:
        with _Open() as clip:
            clip.user32.EmptyClipboard()
            reg = clip.user32.RegisterClipboardFormatW
            for name, value in PRIVATE.items():  # before the picture itself
                clip.put(reg(name), value)
            clip.put(CF_DIB, dib)
            clip.put(reg("PNG"), png)
        _ours = clip.user32.GetClipboardSequenceNumber()
    return animated


def forget():
    """The vault locks: clear the clipboard if our picture is still the
    last thing copied there (anything copied since is left alone)."""
    global _ours
    if _ours is None or not available():
        return
    try:
        with _lock:
            user32, _ = _api()
            if user32.GetClipboardSequenceNumber() == _ours:
                with _Open() as clip:
                    clip.user32.EmptyClipboard()
    except Exception:
        pass
    finally:
        _ours = None
