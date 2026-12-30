"""Reliquary launcher: starts the local server and opens the app window
(pywebview; falls back to the default browser if it is not installed)."""
import argparse
import json
import os
import sys
import threading
import webbrowser

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from reliquary import instance, loaders, places, update  # noqa: E402


def arguments():
    ap = argparse.ArgumentParser()
    ap.add_argument("--vault", default=None,
                    help="папка зашифрованного хранилища (по умолчанию "
                         "%%LOCALAPPDATA%%\\Reliquary\\vault)")
    ap.add_argument("--browser", action="store_true",
                    help="открыть в обычном браузере вместо окна")
    ap.add_argument("--selftest", metavar="FOLDER",
                    help="проверить сборку на выдуманном сейфе в пустой папке")
    ap.add_argument("--finish-update", nargs=2, metavar=("FOLDER", "PROCESS"),
                    help=argparse.SUPPRESS)  # reliquary/update.py
    ap.add_argument("links", nargs="*",
                    help="с --selftest: ещё и скачать эти ссылки")
    args = ap.parse_args()
    if args.selftest:
        args.vault = os.path.join(os.path.abspath(args.selftest), "vault")
        args.browser = False
    # where this start's vaults are: vault/ and vaults/ side by side
    args.home = os.path.dirname(os.path.abspath(args.vault)) if args.vault \
        else places.data_home(places.program_dir())
    return args


def english(args):
    """The language the app was last used in, before there is an App."""
    from reliquary.vault import Vault
    return Vault(args.vault or os.path.join(args.home, "vault")).ui_lang() == "en"


def finish_update(args):
    """This is the new version, unpacked by the old portable one."""
    target, process = args.finish_update
    args.home = target

    def failed(why):
        instance.say(f"The update didn't work, the old version stays.\n\n{why}"
                     if english(args) else
                     f"Обновить не вышло, осталась старая версия.\n\n{why}")
    update.finish(target, int(process), failed)


def be_the_only_one(args):
    """Another Reliquary on the same vaults: its window comes up and this
    start ends here, before anything of theirs is touched."""
    state = instance.only_one(args.home)
    if state == "busy":
        instance.say(
            "Reliquary is already running with these vaults (perhaps in the "
            "browser, or it is just closing). Try again in a moment."
            if english(args) else
            "Reliquary с этими сейфами уже запущен (может быть, в браузере, или "
            "как раз закрывается). Попробуй ещё раз чуть позже.")
    if state != "first":
        sys.exit(0)
    if places.frozen() and not places.portable():
        instance.hold(instance.INSTALLED)


LIBS = loaders.libs_dir(places.data_home(places.program_dir()))
if __name__ == "__main__":
    ARGS = arguments()
    if ARGS.finish_update:
        finish_update(ARGS)
        sys.exit(0)
    be_the_only_one(ARGS)
    update.clean(places.data_home(places.program_dir()))
    # gallery-dl / yt-dlp from «Обновить загрузчики» go first — before
    # anything below imports them
    loaders.activate(LIBS)

from reliquary import engine, frame, fullwin, webproxy, winlock  # noqa: E402
from reliquary.login_window import LoginWindow  # noqa: E402
from reliquary.server import App  # noqa: E402
from reliquary.sites import SITES  # noqa: E402


PICTURES = "*.jpg;*.jpeg;*.png;*.webp;*.avif;*.bmp;*.gif"


class JsApi:
    # pywebview exposes every public attribute to JS (and walks into it),
    # so everything that is not a callable method stays underscored
    def __init__(self, app):
        self._window = None
        self._app = app
        self._frame = None   # frame.Frame, where the title bar is the page's
        self._full = False   # a video is shown full screen
        self._was_max = False
        self._saved = None   # what to put the window back to
        self._full_lock = threading.Lock()
        self._login = LoginWindow(app, lambda: self._window, self._beside)

    def _beside(self, w, h):
        """Where a login window goes: the middle of the screen the app is
        on, all of it above the taskbar."""
        import webview
        try:
            screens = webview.screens
            x = self._window.x + self._window.width // 2
            y = self._window.y + self._window.height // 2
            here = [s for s in screens if s.x <= x < s.x + s.width
                    and s.y <= y < s.y + s.height]
            return centred(w, h, here or screens, (w * 3 // 4, h // 2))
        except Exception:
            return {"width": w, "height": h}

    def login(self, site, acc=None):
        """The site's own login page in a window; acc: whose login it is
        going to replace."""
        if site not in SITES or SITES[site].login == "fields":
            raise ValueError("Вход через окно для этого сайта не нужен")
        if acc is not None and not any(
                a["id"] == acc and a["site"] == site
                for a in self._app.vault.settings["accounts"]):
            raise ValueError("Нет такого аккаунта")
        self._login.open(site, acc)

    @staticmethod
    def _dialog(kind):
        """pywebview 6 moved the dialog kinds into FileDialog (the old
        names warn); pywebview 5 has only the old ones."""
        import webview
        new = getattr(webview, "FileDialog", None)
        return getattr(new, kind) if new else getattr(webview, kind + "_DIALOG")

    def pick_folder(self):
        picked = self._window.create_file_dialog(self._dialog("FOLDER"))
        return picked[0] if picked else None

    def _pick(self, what, several):
        """-> the files chosen among those of a kind: (Russian, English, *.…)"""
        en = self._app.vault.ui_lang() == "en"
        picked = self._window.create_file_dialog(
            self._dialog("OPEN"), allow_multiple=several, file_types=(
                f"{what[en]} ({what[2]})",
                f"{'All files' if en else 'Все файлы'} (*.*)"))
        return list(picked) if picked else []

    def pick_files(self):
        """Pictures / videos to import (several at once)."""
        return self._pick(("Картинки и видео", "Pictures and videos",
                           f"{PICTURES};*.mp4;*.m4v;*.mov;*.webm"), True)

    def pick_picture(self):
        """One of them, for the background."""
        return self._pick(("Картинки", "Pictures", PICTURES), False)

    def minimize(self):
        self._window.minimize()

    def corner(self, r, g, b):
        """The page's colour where the window's own buttons stand."""
        if self._frame:
            self._frame.paint(r, g, b)

    def fullscreen(self, on):
        """A video over the whole screen and back (reliquary/fullwin.py).
        -> False: not possible here, the page uses its own full screen."""
        with self._full_lock:
            if bool(on) == self._full:
                return True
            form = self._window.native
            hwnd = form.Handle.ToInt64()
            if on:
                self._was_max = window_state(self._window) == "Maximized"
                self._full = True  # before: this size isn't the window's own
                self._saved = fullwin.enter(hwnd)
                if self._saved is None:
                    self._full = False
                    return False
            else:
                fullwin.leave(hwnd, self._saved)
                self._full = False
            return True


def import_dropped(window):
    """Files and folders dropped on the window go to the import. Only the
    app window learns their full paths; the page gets them by lvDropped()
    (ui/static/app.js) and starts the import like its own buttons do."""
    def on_drop(event):
        files = (event.get("dataTransfer") or {}).get("files") or []
        paths = [f["pywebviewFullPath"] for f in files
                 if f.get("pywebviewFullPath")]
        if paths:
            window.evaluate_js(
                f"window.lvDropped && window.lvDropped({json.dumps(paths)})")

    def bind():  # the listener lives in the page: again after every load
        from webview.dom import DOMEventHandler
        window.dom.document.events.drop += DOMEventHandler(on_drop, True, False)

    window.events.loaded += bind


def close_windows():
    """The same as closing them by hand: the place is remembered, the vault
    locks, the program ends."""
    import webview
    for window in list(webview.windows):
        window.destroy()


WINDOW = {"w": 1320, "h": 880}
MIN_SIZE = (820, 560)
# the window's colour before the page paints: the theme's --bg (app.css)
WINDOW_BG = {"coal": "#151515", "dark": "#0f1115", "dusk": "#0e1520",
             "jade": "#d2dcdf", "mono": "#d5dae1"}


def centred(w, h, screens, least=MIN_SIZE):
    """This size, or less: the whole window in the middle of the main
    screen, above the taskbar. (Left to itself Windows opens it lower and
    to the right, with the bottom cut off on a laptop.)"""
    main = next((s for s in screens if s.x <= 0 < s.x + s.width
                 and s.y <= 0 < s.y + s.height), screens[0] if screens else None)
    if main is None:
        return {"width": w, "height": h}
    free = getattr(main, "frame", None)  # WinForms' WorkingArea
    x, y, fw, fh = (free.X, free.Y, free.Width, free.Height) if free else \
        (main.x, main.y, main.width, main.height)
    w = max(min(w, int(fw * .96)), least[0])
    h = max(min(h, int(fh * .96)), least[1])
    return {"width": w, "height": h, "x": x + max(0, (fw - w) // 2),
            "y": y + max(0, (fh - h) // 2)}


def window_place(vault, screens):
    """create_window() arguments: the size and place the window had last
    time, if they still make sense (a monitor may be gone since)."""
    place = vault.ui_window()
    if not place:
        return centred(WINDOW["w"], WINDOW["h"], screens)
    w, h = max(place["w"], MIN_SIZE[0]), max(place["h"], MIN_SIZE[1])

    def shows(s):  # at least 120 x 80 of the title bar area on this screen
        return (min(place["x"] + w, s.x + s.width) - max(place["x"], s.x) >= 120
                and min(place["y"] + 80, s.y + s.height) - max(place["y"], s.y) >= 40)

    # not bigger than all the screens together (it may have been on a bigger
    # one); 20: snapped to the edges it is a little larger than it looks
    fits = screens and \
        w <= max(s.x + s.width for s in screens) - min(s.x for s in screens) + 20 and \
        h <= max(s.y + s.height for s in screens) - min(s.y for s in screens) + 20
    if fits and any(shows(s) for s in screens):
        return {"width": w, "height": h, "maximized": place["max"],
                "x": place["x"], "y": place["y"]}
    return {**centred(w, h, screens), "maximized": place["max"]}


def window_state(window):
    try:
        return str(window.native.WindowState)  # WinForms: Normal / Maximized / Minimized
    except Exception:
        return "Normal"


def remember_place(window, vault_of, api=None):
    """Keep the window's last normal size and place; written to ui.json
    when it closes. Maximized / minimized / full-screen sizes are not its
    own."""
    place = dict(vault_of().ui_window() or {})
    place.update(w=window.initial_width, h=window.initial_height)

    def state():
        if api is not None and api._full:
            return "Maximized" if api._was_max else "Full"
        return window_state(window)

    def resized(width, height):
        if state() == "Normal":
            place.update(w=width, h=height)

    def moved(x, y):
        if state() == "Normal":
            place.update(x=x, y=y)

    def closing():
        if {"x", "y", "w", "h"} <= set(place):
            try:
                vault_of().set_ui_window({**place, "max": state() == "Maximized"})
            except Exception:
                pass

    window.events.resized += resized
    window.events.moved += moved
    window.events.closing += closing


WEBVIEW2 = "https://developer.microsoft.com/microsoft-edge/webview2/"


def no_engine(args, ask=instance.say):
    """Without WebView2 (some Windows 10 have none) pywebview would open the
    page in the old Internet Explorer engine, where it can't work: say what
    is missing instead. -> True: there is no engine."""
    if sys.platform != "win32":
        return False
    from webview.platforms import winforms
    if winforms.is_chromium:
        return False
    get_engine(args, "and this Windows doesn't have it.",
               "а в этой Windows его нет.", ask)
    return True


def get_engine(args, en, ru, ask):
    """What is wrong with WebView2, and where to have it from."""
    if ask(f"The window needs Microsoft Edge WebView2, {en} It is free and "
           "comes from Microsoft.\n\nOpen its download page?"
           if english(args) else
           f"Для окна нужен Microsoft Edge WebView2, {ru} Он бесплатный, от "
           "Microsoft.\n\nОткрыть страницу, где его скачать?", question=True):
        webbrowser.open(WEBVIEW2)


def engine_failed(args, window, why, ask=instance.say):
    """WebView2 is there but doesn't start: the window would stay empty."""
    if not args.selftest:  # nobody is there to answer
        get_engine(args, f"but it didn't start:\n{why}\n\nStart the program "
                   "once more; if that doesn't help, install WebView2 again.",
                   f"но он не запустился:\n{why}\n\nЗапусти программу ещё раз, "
                   "а если не поможет, установи WebView2 заново.", ask)
    if not window.events.loaded.is_set():  # else it was a login's window
        # in a thread of its own: it waits until the window has been shown,
        # and this here is the window's thread
        threading.Thread(target=window.destroy, daemon=True).start()


def in_window(webview, app, url, args, test):
    """-> when the window has been closed."""
    if sys.platform == "win32":
        # own taskbar group, so Windows shows our icon, not Python's
        import ctypes
        ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID(
            "Reliquary.App")
    # the browser engine goes out only through webproxy.py: the settings'
    # proxy, the «Приватность» log, no Microsoft services
    web = webproxy.WebProxy(app.browser_route).start()
    os.environ["WEBVIEW2_ADDITIONAL_BROWSER_ARGUMENTS"] = \
        web.browser_args(app.port)
    try:
        screens = webview.screens
    except Exception:
        screens = []
    api = JsApi(app)
    colour = WINDOW_BG.get(app.vault.ui_theme(), "#151515")
    window = api._window = webview.create_window(
        "Reliquary", url, js_api=api, min_size=MIN_SIZE,
        background_color=colour, **window_place(app.vault, screens))
    engine.fit(window, f"http://127.0.0.1:{app.port}", web,
               lambda why: engine_failed(args, window, why))

    def dress():
        api._frame = frame.dress(window.native, colour)
        app.framed = api._frame is not None  # the page learns it from here

    window.events.before_show += dress
    import_dropped(window)
    window.events.shown += lambda: instance.mark(
        window.native.Handle.ToInt64(), args.home)
    remember_place(window, lambda: app.vault, api)
    app.updater.close = close_windows
    webview.start(test and test.window, window, private_mode=True,
                  icon=places.bundled("reliquary.ico"))


def in_browser(app, url):
    """-> on Ctrl+C, or when an update has to take the program's place."""
    webbrowser.open(url)
    print("Reliquary открыт в браузере. Ctrl+C — выход.")
    closing = threading.Event()
    app.updater.close = closing.set
    while not closing.wait(1):
        pass


def main(args):
    webview = test = None
    if args.selftest:
        from reliquary.selftest import SelfTest
        test = SelfTest(args.selftest, args.links)

    # %LOCALAPPDATA%\Reliquary (old vaults beside the program move there
    # once), or beside the program for a portable copy
    app = App(os.path.abspath(
        args.vault or places.vault_dir(places.program_dir())), libs=LIBS)
    url = app.start()
    winlock.watch(app.away)  # Win+L / sleep lock the vault too
    if test:
        test.run(app)

    if not args.browser:
        try:
            import webview
        except ImportError:
            pass
    if webview and not test and no_engine(args):
        app.shutdown()
        sys.exit(1)
    try:
        if webview:
            in_window(webview, app, url, args, test)
        elif not test:
            in_browser(app, url)
    except KeyboardInterrupt:
        pass
    finally:
        app.shutdown()
    if test:
        sys.exit(test.write())


if __name__ == "__main__":
    main(ARGS)
