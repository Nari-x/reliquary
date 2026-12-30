"""The app's window without a title bar: the page goes up to the window's top
edge, its header is the title bar, and in the header's corner Windows draws its
own – ▢ ✕, where the page leaves them room ([data-frame] in app.css).

They are the real buttons: Windows lights them up, shows its layouts over the
middle one, reads them aloud. It draws them underneath («glass»: it is seen
where the window itself is painted black), in the colour the page names
(paint). The page is kept out of that corner by a hole in its control. A cover
over it won't do: the mouse goes past a disabled one to the page (2026-12-29,
tried with a real mouse on GitHub's machine).

Windows 11 only: Windows 10 can't colour a title bar. There, and should any of
this fail, the window keeps its usual frame.
"""
import ctypes
import sys
from ctypes import wintypes

from .engine import scale

GWL_STYLE, GWL_EXSTYLE, GWL_WNDPROC = -16, -20, -4
WS_CAPTION, WS_EX_LAYERED = 0x00C00000, 0x00080000
SWP_NOSIZE, SWP_NOMOVE = 0x0001, 0x0002
FRAME_CHANGED = 0x0020 | 0x0010 | 0x0004 | SWP_NOMOVE | SWP_NOSIZE
WM_WINDOWPOSCHANGING, WM_WINDOWPOSCHANGED = 0x46, 0x47
WM_NCCALCSIZE, WM_NCHITTEST = 0x83, 0x84
WM_NCMOUSEMOVE, WM_NCLBUTTONDOWN, WM_NCLBUTTONUP = 0xA0, 0xA1, 0xA2
WM_NCLBUTTONDBLCLK, WM_NCMOUSELEAVE = 0xA3, 0x2A2
WM_GETTITLEBARINFOEX = 0x33F
HTCLIENT, HTCAPTION, HTTOP = 1, 2, 12
DWM_DARK, DWM_CAPTION = 20, 35
EDGE = 5  # px at 100 %: the top edge, to pull the window by
DRAGS = 123  # the first WebView2 whose page can drag the window


class _Margins(ctypes.Structure):
    _fields_ = [(side, ctypes.c_int) for side in ("left", "right", "top", "bottom")]


class _WindowPos(ctypes.Structure):
    _fields_ = [("hwnd", wintypes.HWND), ("after", wintypes.HWND)] + \
        [(n, ctypes.c_int) for n in ("x", "y", "cx", "cy")] + \
        [("flags", wintypes.UINT)]


class _TitleBar(ctypes.Structure):  # its parts: 2 is –, 3 is ▢, 5 is ✕
    _fields_ = [("size", wintypes.DWORD), ("whole", wintypes.RECT),
                ("states", wintypes.DWORD * 6), ("parts", wintypes.RECT * 6)]


def _apis():
    hwnd, word, number = wintypes.HWND, ctypes.c_ssize_t, ctypes.c_int
    u, dwm = ctypes.WinDLL("user32"), ctypes.WinDLL("dwmapi")
    message = (hwnd, wintypes.UINT, word, word)
    for fn, takes, gives in (
            (u.GetWindowLongPtrW, (hwnd, number), word),
            (u.SetWindowLongPtrW, (hwnd, number, word), word),
            (u.CallWindowProcW, (word, *message), word),
            (u.SendMessageW, message, word),
            (u.IsZoomed, (hwnd,), wintypes.BOOL),
            (u.IsIconic, (hwnd,), wintypes.BOOL),
            (u.IsWindowVisible, (hwnd,), wintypes.BOOL),
            (u.SetWindowPos, (hwnd, hwnd, *(number,) * 4, wintypes.UINT), wintypes.BOOL),
            (u.SetLayeredWindowAttributes,
             (hwnd, wintypes.DWORD, wintypes.BYTE, wintypes.DWORD), wintypes.BOOL),
            (dwm.DwmDefWindowProc, (*message, ctypes.c_void_p), wintypes.BOOL)):
        fn.argtypes, fn.restype = takes, gives
    return u, dwm


def _filter(hwnd, before, codes, answer):
    """A window procedure: messages with these codes go to answer(), the others
    straight to the procedure before it. Compiled for .NET, as one written in
    Python would hold up every message of the window while a download keeps
    Python busy. -> (its address, what must live as long as the window)"""
    import clr
    import System.Windows.Forms as WinForms
    from System import Array, Delegate, Func, Int32, IntPtr, Type
    from System.Linq.Expressions import Expression, ParameterExpression
    from System.Reflection import BindingFlags
    from System.Runtime.InteropServices import Marshal
    forms = clr.GetClrType(WinForms.Form).Assembly
    kind = forms.GetType("System.Windows.Forms.NativeMethods+WndProc")
    call = forms.GetType("System.Windows.Forms.UnsafeNativeMethods").GetMethod(
        "CallWindowProc",
        BindingFlags.Static | BindingFlags.Public | BindingFlags.NonPublic)
    message = Array[ParameterExpression]([
        Expression.Parameter(clr.GetClrType(t), n) for t, n in
        ((IntPtr, "hwnd"), (Int32, "code"), (IntPtr, "w"), (IntPtr, "l"))])
    ours = Func[IntPtr, Int32, IntPtr, IntPtr, IntPtr](
        lambda h, code, w, l: IntPtr(answer(code, w.ToInt64(), l.ToInt64())))
    one_of = None
    for code in codes:
        same = Expression.Equal(message[1], Expression.Constant(Int32(code)))
        one_of = same if one_of is None else Expression.OrElse(one_of, same)
    body = Expression.Condition(
        one_of,
        Expression.Invoke(Expression.Constant(ours), Array[Expression](list(message))),
        Expression.Call(call, Array[Expression](
            [Expression.Constant(IntPtr(before)), *message])))
    proc = Expression.Lambda.Overloads[Type, Expression, Array[ParameterExpression]](
        kind, body, message).Compile()
    address = Marshal.GetFunctionPointerForDelegate.Overloads[Delegate](proc)
    return address.ToInt64(), (proc, ours)


class Frame:
    """On the window's own thread, all but paint()."""

    def __init__(self, form, page):
        self._form, self._page = form, page
        self._u, self._dwm = _apis()
        self._hwnd = form.Handle.ToInt64()
        self._inset = 0      # how far a maximized window reaches past the screen
        self._away = False   # minimized or maximized
        self._coming_back = False
        self._before = self._u.GetWindowLongPtrW(self._hwnd, GWL_WNDPROC)
        proc, self._alive = _filter(self._hwnd, self._before, (
            WM_WINDOWPOSCHANGING, WM_WINDOWPOSCHANGED, WM_NCCALCSIZE, WM_NCHITTEST,
            WM_NCMOUSEMOVE, WM_NCLBUTTONDOWN, WM_NCLBUTTONUP, WM_NCMOUSELEAVE),
            self._answer)
        self._scale = scale(form)
        self._parts()
        # pywebview's: the signs dark or light as Windows' theme is
        form.update_title_bar_theme = lambda: None
        form.Resize += self.arrange
        form.Shown += self.arrange  # the buttons have no place before
        state = form.WindowState
        self._u.SetWindowLongPtrW(self._hwnd, GWL_WNDPROC, proc)
        margins = _Margins(0, 0, round(40 * self._scale), 0)
        self._dwm.DwmExtendFrameIntoClientArea(
            wintypes.HWND(self._hwnd), ctypes.byref(margins))
        self._u.SetWindowPos(self._hwnd, None, 0, 0, 0, 0, FRAME_CHANGED)
        # a window that is to come up maximized isn't yet: WinForms has just
        # taken that for its state
        form.WindowState = state
        self.arrange()

    def _parts(self):
        """Under the page a black strip, the glass. Over it an edge nobody sees
        (1/255), to pull the window by: that one the title bar took along."""
        import System.Windows.Forms as WinForms
        from System.Drawing import Color
        for name, height in (("_glass", 40), ("_edge", EDGE)):
            part = WinForms.Panel()
            part.BackColor = Color.Black
            part.Height = round(height * self._scale)
            self._form.Controls.Add(part)
            setattr(self, name, part)
        self._glass.Enabled = False  # the mouse is the window's there
        self._glass.SendToBack()
        self._edge.BringToFront()
        self._edge.Cursor = WinForms.Cursors.SizeNS
        self._edge.MouseDown += self._pull
        hwnd = self._edge.Handle.ToInt64()
        self._u.SetWindowLongPtrW(hwnd, GWL_EXSTYLE, self._u.GetWindowLongPtrW(
            hwnd, GWL_EXSTYLE) | WS_EX_LAYERED)
        self._u.SetLayeredWindowAttributes(hwnd, 0, 1, 2)

    def _pull(self, sender, event):
        if str(event.Button) != "Left":
            return
        at = wintypes.POINT()
        self._u.GetCursorPos(ctypes.byref(at))
        self._u.ReleaseCapture()
        self._u.SendMessageW(
            self._hwnd, WM_NCLBUTTONDBLCLK if event.Clicks == 2 else WM_NCLBUTTONDOWN,
            HTTOP, (at.y & 0xFFFF) << 16 | at.x & 0xFFFF)

    def arrange(self, *_):
        """After every change of the window's size or state."""
        if self._u.IsIconic(self._hwnd):
            return
        from System.Drawing import Rectangle, Region
        from System.Windows.Forms import Padding
        # without a frame: a video over the whole screen (fullwin.py)
        full = not self._u.GetWindowLongPtrW(self._hwnd, GWL_STYLE) & WS_CAPTION
        large = bool(self._u.IsZoomed(self._hwnd))
        past = self._inset if large else 0
        self._form.Padding = Padding(0, past, 0, 0)
        # by hand: an Anchor would take it down with the page
        self._glass.Width = self._form.ClientSize.Width
        self._edge.Visible = not (full or large)
        if full:
            self._page.Region = None
            return
        width, height = self._corner()
        left, below = self._form.ClientSize.Width - width, height - past
        self._edge.Width = left
        around = Region(Rectangle(0, below, 1 << 15, 1 << 15))
        around.Union(Rectangle(0, 0, max(left, 0), below))
        self._page.Region = around

    def _corner(self):
        """The buttons' (width, height) from the window's top right corner.
        (DWM tells it too, but in another measure than ours once the screen's
        scale has changed or the window is on a screen with another one.)"""
        if not self._u.IsWindowVisible(self._hwnd):  # they have no place yet
            return round(140 * self._scale), round(31 * self._scale)
        bar = _TitleBar(ctypes.sizeof(_TitleBar))
        self._usual(WM_GETTITLEBARINFOEX, 0, ctypes.addressof(bar))
        page = self._form.RectangleToScreen(self._form.ClientRectangle)
        return page.Right - bar.parts[2].left, bar.parts[2].bottom - page.Top

    def paint(self, r, g, b):
        """The colour under the buttons; their signs are light or dark on it."""
        dark = r * 299 + g * 587 + b * 114 < 128000
        for what, value in ((DWM_DARK, dark), (DWM_CAPTION, r | g << 8 | b << 16)):
            value = wintypes.DWORD(value)
            self._dwm.DwmSetWindowAttribute(
                wintypes.HWND(self._hwnd), what, ctypes.byref(value),
                ctypes.sizeof(value))

    def _answer(self, code, w, l):
        if code == WM_NCCALCSIZE and w:  # the title bar's place is the page's
            r = wintypes.RECT.from_address(l)
            top, left = r.top, r.left
            answer = self._usual(code, w, l)
            self._inset, r.top = r.left - left, top
            return answer
        if code == WM_WINDOWPOSCHANGING and self._coming_back:
            _WindowPos.from_address(l).flags |= SWP_NOSIZE | SWP_NOMOVE
        if code == WM_WINDOWPOSCHANGED:
            return self._changed(code, w, l)
        answer = ctypes.c_ssize_t()
        if code >= WM_NCHITTEST and self._dwm.DwmDefWindowProc(
                self._hwnd, code, w, l, ctypes.byref(answer)):
            return answer.value
        answer = self._usual(code, w, l)
        # of the window's inside only the corner is not the page
        return HTCAPTION if code == WM_NCHITTEST and answer == HTCLIENT else answer

    def _changed(self, code, w, l):
        """WinForms puts a window that comes back to the size it had, reckoned
        with a title bar: each time it would be that much higher. Windows has
        given it the right size by then, so that second change is dropped."""
        away = bool(self._u.IsZoomed(self._hwnd) or self._u.IsIconic(self._hwnd))
        self._coming_back, self._away = self._away and not away, away
        try:
            return self._usual(code, w, l)
        finally:
            self._coming_back = False

    def _usual(self, code, w, l):
        return self._u.CallWindowProcW(self._before, self._hwnd, code, w, l)


def dress(form, colour):
    """form: pywebview's window with its page in it, not shown yet; colour:
    "#rrggbb", until the page names its own.
    -> the Frame, or None: the window keeps the title bar it has."""
    try:
        from Microsoft.Web.WebView2.Core import CoreWebView2Environment as Engine
        from System.Windows.Forms import SystemInformation
        if sys.getwindowsversion().build < 22000 or SystemInformation.HighContrast \
                or int(Engine.GetAvailableBrowserVersionString().split(".")[0]) < DRAGS:
            return None
        frame = Frame(form, form.browser.webview)
        frame.paint(*bytes.fromhex(colour[1:]))
        return frame
    except Exception:
        return None
