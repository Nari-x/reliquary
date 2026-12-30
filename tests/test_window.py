"""The app's window: its place on the screen, its engine, and the page in it."""
import ctypes
import importlib.util
import json
import os
import re
import sys
import threading
import webbrowser
from ctypes import wintypes
from types import ModuleType, SimpleNamespace as NS

from PIL import Image, ImageChops, ImageStat

from common import ROOT, http, in_node, needs, new_app, page_code, test, tmp, until
from reliquary import engine, frame, fullwin
import run


@test
def window_fits_the_screen():
    v = new_app("small-screen").vault

    def screen(x, w, h, taskbar=48):  # WinForms' logical pixels
        return NS(x=x, y=0, width=w, height=h,
                  frame=NS(X=x, Y=0, Width=w, Height=h - taskbar))
    # a usual laptop: 1920 x 1080 at 125 % and at 150 %
    for w, h in ((1536, 864), (1280, 720), (1366, 768)):
        got = run.window_place(v, [screen(0, w, h)])
        assert got["x"] >= 0 and got["x"] + got["width"] <= w, (w, h, got)
        assert got["y"] >= 0 and got["y"] + got["height"] <= h - 48, (w, h, got)
        assert got["height"] > (h - 48) * .9
    full = {"width": 1320, "height": 880, "x": 620, "y": 256}
    assert run.window_place(v, [screen(0, 2560, 1440)]) == full
    # the main screen, not the one beside it (Windows may list that first)
    assert run.window_place(v, [screen(-1280, 1280, 720), screen(0, 2560, 1440)]) == full
    # never less than the page needs
    assert run.window_place(v, [screen(0, 800, 500)]) == {
        "width": run.MIN_SIZE[0], "height": run.MIN_SIZE[1], "x": 0, "y": 0}
    # left on a big monitor, opened on the laptop alone
    v.set_ui_window({"x": 0, "y": 0, "w": 2200, "h": 1300, "max": True})
    got = run.window_place(v, [screen(0, 1536, 864)])
    assert got["y"] + got["height"] <= 816 and got["maximized"]
    # snapped to the edges it is a little larger than the screen: left alone
    v.set_ui_window({"x": -7, "y": 0, "w": 1550, "h": 871, "max": False})
    assert run.window_place(v, [screen(0, 1536, 864)])["width"] == 1550


@test
def window_comes_back_where_it_was():
    app = new_app("window")
    v = app.vault
    screens = [NS(x=0, y=0, width=1920, height=1080)]
    usual = {"width": 1320, "height": 880, "x": 300, "y": 100}
    assert run.window_place(v, screens) == usual
    v.set_ui_window({"x": 100, "y": 50, "w": 1000, "h": 700, "max": True})
    assert run.window_place(v, screens) == {"width": 1000, "height": 700,
                                            "maximized": True, "x": 100, "y": 50}
    # a monitor that is gone: the size stays, in the middle of what is left
    v.set_ui_window({"x": 2500, "y": 50, "w": 1000, "h": 700, "max": False})
    assert run.window_place(v, screens) == {"width": 1000, "height": 700, "x": 460,
                                            "y": 190, "maximized": False}
    # too small or nonsense in ui.json: the minimum, or nothing at all
    v.set_ui_window({"x": 10, "y": 10, "w": 100, "h": 100})
    assert run.window_place(v, screens)["width"] == run.MIN_SIZE[0]
    v.set_ui_window({"x": "10", "y": 10, "w": 900, "h": 600})
    assert run.window_place(v, screens) == usual


@test
def the_engine_is_fitted_where_pywebview_expects_it():
    """reliquary/engine.py puts its own steps between pywebview's, frame.py
    takes the title bar off its window. Should another version of it call
    things differently, some of them would fail in silence (the page's bridge
    to Python open to a stranger's page), so the names are looked up here."""
    spec = importlib.util.find_spec("webview")
    needs(spec, "pywebview")

    def code_of(name):
        with open(os.path.join(os.path.dirname(spec.origin), "platforms", name),
                  encoding="utf-8") as f:
            return f.read()

    code = code_of("winforms.py")
    for name in ("self.browser = Chromium.EdgeChrome(self, window, cache_dir)",
                 "def update_title_bar_theme(self)", "self.update_title_bar_theme()"):
        assert name in code, name
    dressed = code.index("window.events.before_show.set()")
    assert dressed < code.index("browser.Show()", dressed)
    code = code_of("edgechromium.py")
    for name in ("class EdgeChrome:", "self.pywebview_window = window",
                 "self.webview = WebView2()", "self.webview.EnsureCoreWebView2Async(None)",
                 "self.webview.CreationProperties = props",
                 "CoreWebView2InitializationCompleted += self.on_webview_ready",
                 "def on_webview_ready(self, sender, args)",
                 "def load_url(self, url", "self.load_url(self.pywebview_window.real_url)",
                 "NavigationStarting += self.on_navigation_start",
                 "def on_navigation_start(self, sender, args)",
                 "NewWindowRequested += self.on_new_window_request",
                 "def on_new_window_request(self, sender, args)",
                 *(hooks := (
                     "AddWebResourceRequestedFilter('*', CoreWebView2WebResourceContext.All)",
                     "WebResourceRequested += self.on_web_resource_request",
                     "WebResourceResponseReceived += self.on_web_resource_response"))):
        assert name in code, name
    # they are taken off as the page is asked for: all of them are on by then
    page = code.index("self.load_url(self.pywebview_window.real_url)")
    assert all(code.index(hook) < page for hook in hooks)


@test
def the_window_shows_the_app_and_nothing_else():
    """The app's own window stays on the app's page and keeps its requests to
    itself; a login window goes where its site leads. New windows are the
    usual browser's, but a login's small one («Войти через Google»)."""

    class Hooks(list):
        def __iadd__(self, hook):
            self.append(hook)
            return self

        def __isub__(self, hook):
            self.remove(hook)
            return self

    class EdgeChrome:  # as pywebview has it
        on_web_resource_request, on_web_resource_response = "asked", "answered"

        def __init__(self, window):
            self.pywebview_window, self.form, self.went = window, "form", []

        def on_webview_ready(self, sender, args):
            core = sender.CoreWebView2
            core.WebResourceRequested += "asked"
            core.WebResourceResponseReceived += "answered"
            core.filters.append("*")
            self.webview = sender
            self.load_url(here)

        def load_url(self, url):
            core = self.webview.CoreWebView2
            self.hooks = [len(core.WebResourceRequested), len(core.filters),
                          len(core.WebResourceResponseReceived)]

        def on_navigation_start(self, sender, args):
            self.went.append(args.Uri)

        def on_new_window_request(self, sender, args):
            raise AssertionError("pywebview's own way for new windows")

    ours, login = NS(), NS(reliquary_login=True)
    here = "http://127.0.0.1:5555"
    web = NS(password_asked="password")
    engine._when_ready(EdgeChrome, ours, web, None)
    engine._where_pages_lead(EdgeChrome, ours, here, web)
    core_name = "Microsoft.Web.WebView2.Core"
    fakes = {core_name.rsplit(".", n)[0]: ModuleType("x") for n in (1, 2, 3)}
    fakes[core_name] = NS(CoreWebView2WebResourceContext=NS(All="all"))
    kept = {name: sys.modules.get(name) for name in fakes}
    opened, small = [], []
    real = webbrowser.open, engine._popup
    webbrowser.open = opened.append
    engine._popup = lambda form, sender, args, web: small.append(args.Uri)
    try:
        sys.modules.update(fakes)
        for window, hooks in ((ours, 0), (login, 1)):
            core = NS(WebResourceRequested=Hooks(), WebResourceResponseReceived=Hooks(),
                      filters=[], Settings=NS(), BasicAuthenticationRequested=Hooks())
            core.RemoveWebResourceRequestedFilter = lambda what, kind: core.filters.remove(what)
            edge = EdgeChrome(window)
            edge.on_webview_ready(NS(CoreWebView2=core), NS(IsSuccess=True))
            # by the time the page is asked for: caught in them as they go,
            # its request would never be answered
            assert edge.hooks == [hooks] * 3, window
            assert core.BasicAuthenticationRequested == ["password"]
            assert core.Settings.IsReputationCheckingRequired is False
            # a site must not drag its window about, nor cover its title bar
            assert core.Settings.IsNonClientRegionSupportEnabled is (window is ours)
            for uri, stays in ((here, True), (here + "/?t=1", True), ("about:blank", True),
                               ("https://evil.example/", False), (here + "1/", False),
                               ("http://127.0.0.1:5556/", False), ("file:///C:/x", False)):
                args = NS(Uri=uri, Cancel=False)
                edge.on_navigation_start(None, args)
                lets = stays or window is login
                assert args.Cancel is not lets and (uri in edge.went) is lets, (uri, window)
            # the engine's Edge would open anything a page asks for
            for uri, click, size in (("https://accounts.google.com/x", True, True),
                                     ("https://site.example/blank", True, False),
                                     ("https://site.example/ad", False, True),
                                     ("file:///C:/x", True, True), ("ms-settings:", True, False)):
                args = NS(Uri=uri, get_Uri=lambda uri=uri: uri, IsUserInitiated=click,
                          WindowFeatures=NS(HasSize=size), handled=[])
                args.set_Handled = args.handled.append
                edge.on_new_window_request(None, args)
                assert bool(args.handled) is (uri not in small), uri
        assert small == ["https://accounts.google.com/x"]  # of the login window
        assert opened == [
            "https://evil.example/", "https://accounts.google.com/x", "https://site.example/blank",
            "https://site.example/ad", "https://site.example/blank", "https://site.example/ad"], opened
    finally:
        webbrowser.open, engine._popup = real
        for name, module in kept.items():
            if module is None:
                del sys.modules[name]
            else:
                sys.modules[name] = module


class NeverShown:
    """A window as pywebview makes it, for frame.py to work on."""

    def __init__(self):
        needs(sys.platform == "win32" and sys.getwindowsversion().build >= 22000, "Windows 11")
        needs(importlib.util.find_spec("webview"), "pywebview")
        from webview.platforms import edgechromium  # noqa: F401 (.NET's parts)
        from System.Drawing import Size
        from System.Windows.Forms import DockStyle, Form, Panel

        class Window(Form):
            """A class of Python's own, as pywebview's is."""

        self.form, self.page = Window(), Panel()
        self.form.Size, self.page.Dock = Size(900, 600), DockStyle.Fill
        self.form.Controls.Add(self.page)
        self.form.browser = NS(webview=self.page)
        self.hwnd, self.u = self.form.Handle.ToInt64(), frame._apis()[0]
        self.side = self.place()[0]  # the frame's thickness

    def place(self):
        """Where the page begins in the window, and how large the window is."""
        r, at = wintypes.RECT(), wintypes.POINT()
        self.u.GetWindowRect(self.hwnd, ctypes.byref(r))
        self.u.ClientToScreen(self.page.Handle.ToInt64(), ctypes.byref(at))
        return at.x - r.left, at.y - r.top, r.right - r.left, r.bottom - r.top

    def hole(self, right, y):
        """The window's own buttons are seen there, not the page."""
        from System.Drawing import Point
        by = frame.scale(self.form)
        return not self.page.Region.IsVisible(
            Point(self.form.ClientSize.Width - round(right * by), round(y * by)))

    def large(self, on):
        """Maximized, or back. It has no picture: only the bits are changed."""
        if on:
            self.was = wintypes.RECT()
            self.u.GetWindowRect(self.hwnd, ctypes.byref(self.was))
        bits = self.u.GetWindowLongPtrW(self.hwnd, frame.GWL_STYLE) & ~0x01000000
        self.u.SetWindowLongPtrW(self.hwnd, frame.GWL_STYLE, bits | on * 0x01000000)
        self.u.SetWindowPos(  # large: or as much of it as the screen lets it
            self.hwnd, None, *((-self.side, -self.side, 1900, 1000) if on else
                               (self.was.left, self.was.top, 900, 600)), 0x0020 | 0x0010 | 0x0004)


@test
def the_page_goes_up_to_the_top_of_the_window():
    w = NeverShown()
    from System.Windows.Forms import FormWindowState as State

    # an older Windows, an older WebView2, another pywebview: the usual window
    usual, real = w.place(), (frame.sys, frame.DRAGS)
    assert usual[1] > 20 and usual[2:] == (900, 600), usual
    try:
        for frame.sys, frame.DRAGS in ((NS(getwindowsversion=lambda: NS(build=19045)), 1),
                                       (sys, 10_000)):
            assert frame.dress(w.form, "#1b1b1b") is None
    finally:
        frame.sys, frame.DRAGS = real
    assert frame.dress(NS(Handle=w.form.Handle), "#1b1b1b") is None
    assert w.place() == usual

    w.form.WindowState = State.Maximized  # what it is to come up as
    assert frame.dress(w.form, "#1b1b1b") and w.form.WindowState == State.Maximized
    w.form.WindowState = State.Normal
    ours = w.side, 0, 900, 600
    assert w.place() == ours, w.place()
    assert w.hole(9, 5) and not w.hole(9, 45) and not w.hole(300, 5)

    w.large(True)
    assert w.form.WindowState == State.Maximized and w.place()[:2] == (w.side,) * 2, w.place()
    assert w.hole(9, 5) and not w.hole(300, 5)
    *_, glass = w.form.Controls  # black, where it isn't glass
    assert (glass.Top, glass.Width) == (0, w.form.ClientSize.Width), glass.Bounds
    w.large(False)
    assert w.form.WindowState == State.Normal and w.place() == ours, w.place()

    # a video over the whole screen: no buttons there
    for large in (False, True):
        w.large(large)
        there, before = w.place(), fullwin.enter(w.hwnd)
        assert w.place()[:2] == (0, 0) and w.page.Region is None, (w.place(), large)
        fullwin.leave(w.hwnd, before)
        assert w.place() == there and w.hole(9, 5), (w.place(), there)
    w.form.Dispose()


@test
def windows_are_as_large_as_the_screens_scale_wants():
    """On a screen at 200 % everything of a window is twice as large."""
    w, real = NeverShown(), frame.scale
    try:
        frame.scale = lambda form: 2
        assert frame.dress(w.form, "#1b1b1b")
        edge, *_, glass = w.form.Controls
        assert w.hole(100, 25) and edge.Height == 2 * frame.EDGE
        # nothing but the glass is seen in the hole
        assert not w.hole(100, glass.Height // 2), glass.Height
    finally:
        frame.scale = real
        w.form.Dispose()
    # what WinForms calls a window's scale is 100 % on every screen
    for name in ("engine", "frame"):
        with open(os.path.join(ROOT, "reliquary", name + ".py"), encoding="utf-8") as f:
            assert ".DeviceDpi" not in f.read(), name


@test
def an_engine_that_does_not_start_is_no_secret():
    """pywebview only writes it down in its log, and the window stays empty."""
    needs(sys.platform == "win32" and importlib.util.find_spec("webview"),
          "Windows and pywebview")
    from webview.platforms import edgechromium as ec
    from System.Windows.Forms import Application
    told, real = [], ec.WebView2
    try:
        engine._no_crash_upload(ec, told.append)
        view, props = ec.WebView2(), ec.CoreWebView2CreationProperties()
        props.BrowserExecutableFolder = props.UserDataFolder = tmp  # no engine in it
        view.CreationProperties = props
        view.EnsureCoreWebView2Async()
        until(lambda: Application.DoEvents() or told)
        assert "webview2" in told[0].lower(), told

        class EdgeChrome:
            def on_webview_ready(self, sender, args):
                pass

            load_url = on_webview_ready
        engine._when_ready(EdgeChrome, None, None, told.append)
        EdgeChrome().on_webview_ready(None, NS(
            IsSuccess=False, InitializationException=NS(Message="busy")))
        assert told[1:] == ["busy"]
    finally:
        ec.WebView2 = real

    # said in words; and the window goes, if it is the one without a page:
    # not on its own thread, where it would wait for itself to be shown
    app, said, gone = new_app("noengine"), [], []

    def fails(lang, page=False, selftest=""):
        app.vault.set_ui_lang(lang)
        run.engine_failed(
            NS(vault=app.vault.root, home="", selftest=selftest),
            NS(events=NS(loaded=NS(is_set=lambda: page)),
               destroy=lambda: gone.append((lang, threading.current_thread()))),
            "busy", ask=lambda text, question: said.append(text))
    fails("en", page=True)
    fails("ru")
    until(lambda: gone)
    fails("en", selftest="x")
    until(lambda: len(gone) == 2)
    assert [lang for lang, _ in gone] == ["ru", "en"] and len(said) == 2, (gone, said)
    assert threading.current_thread() not in [thread for _, thread in gone]
    assert all("busy" in text and "WebView2" in text for text in said)
    assert "didn't start" in said[0] and "не запустился" in said[1]


@test
def windows_without_the_engine_are_told():
    from webview.platforms import winforms  # loads .NET
    args = NS(vault=os.path.join(tmp, "engine", "vault"), home="")
    asked, opened, real = [], [], (winforms.is_chromium, webbrowser.open)
    try:
        webbrowser.open = opened.append
        winforms.is_chromium = True
        assert not run.no_engine(args, ask=None)
        winforms.is_chromium = False
        assert run.no_engine(args, ask=lambda text, question: asked.append(text))
        assert "WebView2" in asked[0] and not opened  # «Нет»
        assert run.no_engine(args, ask=lambda text, question: True)
        assert opened == [run.WEBVIEW2]
    finally:
        winforms.is_chromium, webbrowser.open = real


def static(name):
    return os.path.join(ROOT, "reliquary", "ui", "static", name)


CORNER_JS = r"""
const page = { css: "", painted: [], watched: [], paint: async () => {} };
const { paintCorner, rgbOf, watch } = new Function("page", `
  const getComputedStyle = el => ({ backgroundColor: el === "#corner" ? page.css : "another" }), $ = id => id;
  const window = { pywebview: { api: { corner: (...rgb) => page.paint(rgb.join()) } } }, document = { documentElement: "html" };
  class MutationObserver { constructor(told) { page.told = told; } observe(el, what) { page.watched.push(el); page.what = what.attributeFilter; } }
  ${cut('let corner = "", painted', "/* ---------- files dropped")}
  return { paintCorner, rgbOf, watch() { ${cut("const watch = new MutationObserver", "\n});")} } };`)(page);
ok("a colour", rgbOf("rgb(27, 28, 29)").join() === "27,28,29", rgbOf("rgb(27, 28, 29)"));
ok("a mix", rgbOf("color(srgb 0.0541176 0.5 1)").join() === "14,128,255" && rgbOf("color(srgb 1e-7 0 0.1)").join() === "0,0,26");
// the first answer takes its time, the second is an error: still in turn, and the last one stays
let first; page.paint = rgb => { page.painted.push(rgb); return page.painted.length === 1 ? new Promise(r => { first = r; }) : page.painted.length === 2 ? Promise.reject() : Promise.resolve(); };
page.css = "rgb(1, 1, 1)"; watch();
ok("whatever changes it is watched", page.told === paintCorner && page.what.join() === "data-theme,class,open", page.what);
for (const n of [1, 2, 2, 3, 4]) { page.css = `rgb(${n}, ${n}, ${n})`; page.told(); }
await new Promise(r => setTimeout(r, 5));
ok("one at a time", page.painted.join(" ") === "1,1,1", page.painted);
first(); await new Promise(r => setTimeout(r, 5));
ok("the last one stays", page.painted.join(" ") === "1,1,1 2,2,2 3,3,3 4,4,4", page.painted);
"""


@test
def the_page_is_the_title_bar_of_its_window():
    """What frame.py needs of the page: to know of it, and to name the colour
    that the window's own buttons stand on."""
    app = new_app("framed")
    app.start()

    def page():
        return http(app, "/")[1].decode()
    assert '<html lang="ru" data-theme="coal">' in page()
    app.framed = True
    app.vault.set_ui_theme("jade")  # from the first moment, not when a script is there
    assert '<html lang="ru" data-theme="jade" data-frame>' in page()
    app.vault.set_ui_theme('"><img src=x>')  # ui.json lies there for everybody
    assert "<img src=x>" not in page()

    with open(static("app.css"), encoding="utf-8") as f:
        css = f.read()
    # what its colour depends on stands before it in the page, and is watched
    named = set(re.findall(r"#\w+", " ".join(re.findall(r"^(.+) ~ #corner \{", css, re.M))))
    beside, there, _ = page().partition('id="corner"')
    assert there and named >= {"#app", "#ask"} and named <= {
        "#" + n for n in re.findall(r'^<\w+ id="(\w+)"', beside, re.M)}, named
    watched = re.search(r"\.\.\.\[(.+?)\]\.map\(\$\)\]\)\s+watch\.observe", page_code()).group(1)
    assert set(json.loads(f"[{watched}]")) == named, watched
    in_node(CORNER_JS)

    # on the lock screen it is the picture's: plain in its top right quarter
    themes = re.findall(r':root\[data-theme="(\w+)"\] \{(.*?)\n\}', css, re.S)
    assert len(themes) == 4
    for theme, block in themes:
        paper = re.search(r"--paper: (#\w{6})", block).group(1)
        veil = re.search(r"--veil: rgba\((\d+), (\d+), (\d+), ([\d.]+)\)", block)
        with Image.open(static(f"bg-{theme}.webp")) as art:
            art = art.convert("RGB").crop((art.width * 3 // 4, 0, art.width, art.height // 4))
        if veil:
            art = Image.blend(art, Image.new("RGB", art.size, tuple(map(int, veil.groups()[:3]))),
                              float(veil[4]))
        off = ImageStat.Stat(ImageChops.difference(art, Image.new("RGB", art.size, paper)))
        assert max(off.mean) < 1.5 and max(off.stddev) < 1.5, (theme, off.mean, off.stddev)
