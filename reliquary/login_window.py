"""Logins inside the app: a separate pywebview window shows the site's own
login page, so nothing has to be fished out of DevTools and pasted.

Pixiv, DeviantArt, Tumblr: after the password the site redirects to a
callback address carrying a code (Pixiv: .../auth/pixiv/callback and then
pixiv://...; DeviantArt: gallery-dl's oauth-redirect page; Tumblr:
localhost:6414). pywebview's request/response events see every redirect hop,
so the code is caught there and the window closes before the callback page
loads. app.login_catch() knows each site.

The other sites: the login cookie, see logins.py. A window looks at itself
once a second (Login._watch).

There is no address bar, so the title says whose page is open. What a site
opens as a small window of its own («Войти через Google») is one here too
(engine.py). Before a login and after it everything the pages stored is wiped:
the next account starts as a stranger, and nothing of the session outlives
its window.
"""
import ctypes
import json
import os
import sys
import threading
import time
from urllib.parse import urlparse

from . import netlog
from .logins import LOGINS, Cookie, Look
from .sites import SITES

# wider than the sites take a phone's for (600 dots inside, or 640): TikTok's
# «is it really you» is no higher than 480 there, and the ways to prove it that
# don't fit are cut off, with nothing to scroll them by
SIZE = 660, 800
POLL = 1.0  # s
# after its window has closed: the page's last answers bring cookies too
LATE = 1.0


class View:
    """What the browser engine of a window is asked directly. (pywebview's
    own get_cookies / run_js wait with no time limit, and a login window may
    close under them.) Every call -> None when there is no answer in time."""

    def __init__(self, win):
        self.win = win

    def _wait(self, start, read, timeout=8):
        """start(CoreWebView2) -> a task; read(its result) -> the value.
        Both run on the window's thread: its objects live only there."""
        from System import Action
        from System.Threading.Tasks import Task, TaskScheduler
        box, done = [], threading.Event()

        def go():
            try:
                task = start(self.win.native.browser.webview.CoreWebView2)

                def got(task):
                    try:
                        box.append(read(task.Result))
                    except Exception:  # the page went away meanwhile
                        pass
                    done.set()
                task.ContinueWith(
                    Action[Task](got),
                    TaskScheduler.FromCurrentSynchronizationContext())
            except Exception:
                done.set()
        try:
            self.win.native.BeginInvoke(Action(go))
        except Exception:  # the window is closed
            return None
        done.wait(timeout)
        return box[0] if box else None

    def url(self):
        try:
            return self.win.get_current_url() or ""
        except Exception:
            return ""

    def cookies(self, url):
        """{name: Cookie} the window would send to url."""
        def read(found):
            from System import DateTime
            start, out = DateTime(1970, 1, 1), {}
            for c in found:
                expires = 0 if c.IsSession else \
                    (c.Expires.ToUniversalTime() - start).TotalSeconds
                out[str(c.Name)] = Cookie(
                    str(c.Name), str(c.Value), str(c.Domain), str(c.Path),
                    max(0, int(expires)), bool(c.IsSecure),
                    bool(c.IsHttpOnly))
            return out
        return self._wait(lambda core: core.CookieManager.GetCookiesAsync(url),
                          read)

    def ask(self, script):
        """The value of a JS expression in the page (a promise's too)."""
        def read(text):
            got = json.loads(str(text))
            return None if "exceptionDetails" in got else \
                (got.get("result") or {}).get("value")
        params = json.dumps({"expression": script, "awaitPromise": True,
                             "returnByValue": True})
        return self._wait(lambda core: core.CallDevToolsProtocolMethodAsync(
            "Runtime.evaluate", params), read)

    def title(self, text):
        from System import Action
        try:
            self.win.native.BeginInvoke(Action(
                lambda: setattr(self.win.native, "Text", text)))
        except Exception:
            pass

    def wipe(self):
        """Everything pages stored in the app's (private) browser profile."""
        return self._wait(lambda core: core.Profile.ClearBrowsingDataAsync(),
                          lambda _: True)


def in_use(within=30):
    """One of the app's windows is in front, and the mouse or the keyboard
    was touched less than `within` seconds ago."""
    if sys.platform != "win32":
        return False
    from ctypes import wintypes
    user32 = ctypes.WinDLL("user32")
    user32.GetForegroundWindow.restype = wintypes.HWND
    user32.GetWindowThreadProcessId.argtypes = (
        wintypes.HWND, ctypes.POINTER(wintypes.DWORD))

    class LASTINPUTINFO(ctypes.Structure):
        _fields_ = [("cbSize", wintypes.UINT), ("dwTime", wintypes.DWORD)]
    pid, last = wintypes.DWORD(), LASTINPUTINFO()
    last.cbSize = ctypes.sizeof(last)
    user32.GetWindowThreadProcessId(user32.GetForegroundWindow(),
                                    ctypes.byref(pid))
    if pid.value != os.getpid() or \
            not user32.GetLastInputInfo(ctypes.byref(last)):
        return False
    now = ctypes.WinDLL("kernel32").GetTickCount() & 0xFFFFFFFF
    return ((now - last.dwTime) & 0xFFFFFFFF) < within * 1000


def _aside(fn, *args):
    threading.Thread(target=fn, args=args, daemon=True).start()


class LoginWindow:
    """The app's login windows: one at a time."""

    def __init__(self, app, main_window, place=None):
        self.app = app
        self.main_window = main_window  # callable -> the app's own window
        # (width, height) -> create_window's size and place on the screen
        self.place = place or (lambda w, h: {"width": w, "height": h})
        self.win = None
        self.turn = 0  # which login this is, counted from the start
        self._opening = threading.Lock()  # a double click: one window

    def open(self, site, acc=None):
        """acc: the account this login is for (its old one stopped working)."""
        with self._opening:
            if self.win is None:
                Login(self, site, acc).open()
                return
            try:  # it is open already: to the front
                self.win.restore()
                self.win.show()
            except Exception:
                pass

    def give_access(self):
        """In private mode every new WebView2 window wipes all cookies on
        start, including the main window's access cookie; /?t= sets it again."""
        main = self.main_window()
        if main is not None:
            try:
                main.evaluate_js(f"fetch('/?t={self.app.token}')")
            except Exception:
                pass

    def keep_access(self, until):
        """Puts that cookie back within a moment of the wipe: the gallery's
        pictures would not load all the time the site's page takes."""
        main, end = self.main_window(), time.time() + 20
        while main is not None and time.time() < end and not until():
            jar = View(main).cookies(f"http://127.0.0.1:{self.app.port}/")
            if jar is not None and "lv" not in jar:
                self.give_access()
            time.sleep(.1)

    def wipe(self, turn, after=0):
        """The windows share one private profile: the main one clears it.
        turn: the login it is for; not when the next one is open already."""
        time.sleep(after)
        main = self.main_window()
        if main is not None and turn == self.turn:
            View(main).wipe()
            self.give_access()


class Login:
    """One login, from the opening of its window to its end. That comes once,
    whoever brings it: the login is caught (_got), there is nothing more to
    wait for (_end), or the window was closed by hand (_closed)."""

    def __init__(self, windows, site, acc):
        self.windows, self.app = windows, windows.app
        self.site, self.acc = site, acc
        self.vault = self.app.vault  # for this one, not for the next
        steps = LOGINS.get(site)
        self.look = Look(steps) if steps else None
        # an ApiError goes back to the page
        self.url = steps.page if steps else self.app.login_url(site)
        self.host = urlparse(self.url).netloc  # whose page is shown
        self.done, self._ending = threading.Event(), threading.Lock()

    def open(self):
        import webview
        self._tell("waiting")
        # the site's own page in a browser window: not Python's connection,
        # but «Журнал соединений» should show it too
        netlog.note(urlparse(self.url).hostname, "окно входа")
        netlog.login_page(SITES[self.site].title)
        self.windows.turn = self.turn = self.windows.turn + 1
        self.windows.wipe(self.turn)
        self.app.login_open = True  # the engine may go out (browser_route)
        try:
            self.win = webview.create_window(
                self._title(), self.url, background_color="#ffffff",
                **self.windows.place(*SIZE))
        except Exception:
            self.app.login_open = False
            raise
        self.win.reliquary_login = True  # it may open a site's small windows
        self.windows.win = self.win
        events = self.win.events
        _aside(self.windows.keep_access,
               lambda: self.done.is_set() or events.loaded.is_set())
        events.loaded += self.windows.give_access
        if not self.look:
            events.request_sent += self._asked
        events.response_received += self._answered
        events.closed += self._closed
        _aside(self._watch)

    def _tell(self, state, **more):
        """For the page, which asks how the login is doing."""
        self.app.login = {"site": self.site, "acc": self.acc, "state": state,
                          **more}

    def _title(self):
        name = SITES[self.site].title
        text = f"Log in to {name}" if self.vault.ui_lang() == "en" \
            else f"Вход в {name}"
        return f"{text} — {self.host}"

    # --- a code: it comes in an address -------------------------------

    def _asked(self, request):
        self._catch(request.url)

    def _answered(self, response):
        location = {k.lower(): v for k, v in response.headers.items()}.get(
            "location", "")
        if self._catch(response.url) or self._catch(location):
            return
        here, page = urlparse(response.url), urlparse(self.url)
        if response.status_code >= 500 and \
                (here.netloc, here.path) == (page.netloc, page.path):
            # the site's own page is down (503 from Cloudflare happens): say
            # so instead of leaving a bare error page in the window
            self._end("error", msg=f"{SITES[self.site].title} сейчас "
                      f"недоступен (ошибка {response.status_code}), попробуй "
                      f"позже")

    def _catch(self, address):
        caught = self.app.login_catch(self.site, address)
        if caught:
            self._got(caught)
        return caught

    # --- a cookie: looked for once a second ---------------------------

    def _watch(self):
        import webview
        view = View(self.win)
        while not self.done.wait(POLL):
            if self.app.vault is not self.vault or not self.vault.unlocked or \
                    self.windows.main_window() not in webview.windows:
                self._end()  # nowhere to put a login any more
                return
            if in_use():  # not to be locked halfway through a password
                self.app.activity = time.time()
            try:
                host = urlparse(view.url()).hostname or self.host
                if host != self.host:
                    self.host = host
                    view.title(self._title())
                taken = self.look and self.look.step(view, time.time())
            except Exception:
                continue
            if taken:
                self._got(taken)

    # --- the end ------------------------------------------------------

    def _over(self):
        """-> True for the first to say so."""
        first = self._ending.acquire(blocking=False)
        self.done.set()
        return first

    def _got(self, caught):
        if self._over():
            # close the window at once: the code is in hand, and the callback
            # page it was heading to (for DeviantArt, a page on another site)
            # has no need to load. The code is traded for the login meanwhile.
            _aside(self.win.destroy)
            _aside(self._finish, caught)

    def _finish(self, caught):
        if self.app.vault is self.vault:  # still the one it was opened in
            self.app.login_finish(self.site, caught, self.acc)

    def _end(self, state=None, **more):
        if self._over():
            if state:
                self._tell(state, **more)
            _aside(self.win.destroy)

    def _closed(self):
        self.app.login_open = False
        netlog.login_page(None)
        self.windows.win = None  # last: the next window may open now
        _aside(self.windows.wipe, self.turn, LATE)
        if self._over():
            if self.look and self.look.last:  # logged in, then closed it
                _aside(self._finish, self.look.last)
            else:
                self._tell("cancelled")
