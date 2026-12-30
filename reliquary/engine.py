"""The browser engine (WebView2) of the app's windows: what pywebview has no
settings for. It makes every window's engine itself (webview/platforms/
edgechromium.py), so fit() puts the program's own steps between its own ones,
once, before the first window opens.

- The app's window shows the app's page only: pywebview gives whatever page is
  loaded in it the bridge to Python (folders, files, logins).
- A new window a page asks for is one of the usual browser. Only a login
  window may get a small window of its own, for «Войти через Google».
- Nothing goes to Microsoft: no page addresses, no crash dumps.
- The engine gets the password of webproxy.py, its only way out.
- The app's own window doesn't show Python every request it makes.

Should another pywebview call things differently, the test
the_engine_is_fitted_where_pywebview_expects_it says so."""
import ctypes
import webbrowser
from urllib.parse import urlparse


def fit(window, origin, web, failed):
    """window: the app's own, its page is at origin; web: the WebProxy;
    failed(why): told of an engine that doesn't start. pywebview only writes
    it down somewhere, and the window stays there empty."""
    try:
        from webview.platforms import edgechromium as ec
    except Exception:  # not Windows, or no WebView2: nothing to fit
        return
    _no_crash_upload(ec, failed)
    _when_ready(ec.EdgeChrome, window, web, failed)
    _where_pages_lead(ec.EdgeChrome, window, origin, web)


def _no_crash_upload(ec, failed):
    """WebView2 keeps a crash handler, and a crash's memory dump may hold
    the decrypted pictures on the screen; by default Windows may send such
    dumps to Microsoft. The only switch for it (IsCustomCrashReportingEnabled)
    is an option of the browser environment, which pywebview makes itself
    without it: here every window's WebView2 makes its own environment with
    it, the same folder and arguments pywebview set. Private mode and the
    rest are the control's own and stay as they were (checked)."""
    from Microsoft.Web.WebView2.Core import (
        CoreWebView2Environment, CoreWebView2EnvironmentOptions)
    from System import Action
    from System.Threading.Tasks import Task, TaskScheduler
    base = ec.WebView2

    class QuietWebView2(base):
        __namespace__ = "Reliquary"

        def EnsureCoreWebView2Async(self, environment=None):
            if environment is not None:
                return base.EnsureCoreWebView2Async(self, environment)
            props = self.CreationProperties
            options = CoreWebView2EnvironmentOptions()
            options.AdditionalBrowserArguments = props.AdditionalBrowserArguments
            options.IsCustomCrashReportingEnabled = True
            made = CoreWebView2Environment.CreateAsync(
                props.BrowserExecutableFolder, props.UserDataFolder, options)
            control = self

            def ready(task):
                if task.IsFaulted:
                    failed(task.Exception.InnerException.Message)
                else:
                    base.EnsureCoreWebView2Async(control, task.Result)
            made.ContinueWith(Action[Task[CoreWebView2Environment]](ready),
                              TaskScheduler.FromCurrentSynchronizationContext())

    ec.WebView2 = QuietWebView2


def _when_ready(EdgeChrome, window, web, failed):
    """A window's engine has started, its first page is still to come."""
    ready, load = EdgeChrome.on_webview_ready, EdgeChrome.load_url

    def on_webview_ready(self, sender, args):
        if args.IsSuccess:
            _prepare(sender.CoreWebView2, web, self.pywebview_window is window)
        else:
            failed(args.InitializationException.Message)
        ready(self, sender, args)

    def load_url(self, url):
        # before the page is asked for: its request, caught in the hooks as
        # they go, was never answered, and the window stayed empty (two
        # starts of three with WebView2 131, 2026-12-29)
        if self.pywebview_window is window:
            _no_request_hooks(self, self.webview.CoreWebView2)
        load(self, url)

    EdgeChrome.on_webview_ready, EdgeChrome.load_url = on_webview_ready, load_url


def _prepare(core, web, ours=False):
    """Every window, the small ones of a login too. ours: the app's own."""
    core.BasicAuthenticationRequested += web.password_asked
    try:
        # SmartScreen gets the address of every page that is opened: the
        # login pages and their redirects too (webproxy.py blocks Microsoft's
        # hosts besides)
        core.Settings.IsReputationCheckingRequired = False
        # the page's header drags the window (frame.py)
        core.Settings.IsNonClientRegionSupportEnabled = ours
    except Exception:  # an old WebView2 runtime without the setting
        pass


def _no_request_hooks(edge, core):
    """pywebview has Python look at every request of a window and at every
    answer, on the window's own thread: the page's requests waited for their
    turn there, long when a download was at work. Only the login windows need
    it (login_window.py); the app's own window goes without."""
    try:
        from Microsoft.Web.WebView2.Core import (
            CoreWebView2WebResourceContext as Context)
        core.RemoveWebResourceRequestedFilter("*", Context.All)
        core.WebResourceRequested -= edge.on_web_resource_request
        core.WebResourceResponseReceived -= edge.on_web_resource_response
    except Exception:  # another pywebview: slower, nothing else
        pass


def scale(form):
    """1.25 for a screen at 125 %. WinForms' own DeviceDpi always says 100 %:
    it asks a settings file beside python.exe, and there is none."""
    return ctypes.windll.user32.GetDpiForWindow(form.Handle.ToInt32()) / 96


def _outside(uri):
    """To the usual browser; nothing but web pages (no file:, no
    ms-settings: and the like)."""
    if uri.startswith(("https://", "http://")):
        webbrowser.open(uri)


def _where_pages_lead(EdgeChrome, window, origin, web):
    navigate = EdgeChrome.on_navigation_start

    def on_navigation_start(self, sender, args):
        uri = str(args.Uri)
        if self.pywebview_window is window and uri != "about:blank" and \
                uri != origin and not uri.startswith(origin + "/"):
            args.Cancel = True
            if uri.startswith("https://"):
                _outside(uri)
            return
        navigate(self, sender, args)

    def on_new_window_request(self, sender, args):
        uri = str(args.get_Uri())
        # a click asked for a window with a size of its own: a login through
        # another site; a plain «новая вкладка» link has no size
        if getattr(self.pywebview_window, "reliquary_login", False) and \
                uri.startswith(("https://", "about:blank")) and \
                args.IsUserInitiated and args.WindowFeatures.HasSize:
            _popup(self.form, sender, args, web)
        else:
            args.set_Handled(True)
            _outside(uri)

    EdgeChrome.on_navigation_start = on_navigation_start
    EdgeChrome.on_new_window_request = on_new_window_request


def _popup(owner, sender, args, web):
    """«Войти через Google / Apple / Facebook»: the site opens a small window
    and waits for its answer (window.opener), so it has to be a window of the
    same engine: in the usual browser the answer would never come back.
    owner: the login window's form; sender: its CoreWebView2."""
    import System.Windows.Forms as WinForms
    from Microsoft.Web.WebView2.WinForms import WebView2
    from System.Drawing import Point, Size

    def title(uri):  # «Вход в Fantia — accounts.google.com»
        host = urlparse(str(uri)).hostname
        base = owner.Text.partition(" — ")[0]
        return f"{base} — {host}" if host else base

    wait = args.GetDeferral()
    form = WinForms.Form()
    form.Text = title(args.Uri)
    form.ShowIcon = form.ShowInTaskbar = False
    form.ClientSize = Size(int(500 * scale(form)), int(640 * scale(form)))
    # over the login window, all of it on the screen
    area, at = WinForms.Screen.FromControl(owner).WorkingArea, owner.Bounds
    form.Height = min(form.Height, area.Height)
    form.StartPosition = WinForms.FormStartPosition.Manual
    form.Location = Point(
        max(area.X, min(at.X + (at.Width - form.Width) // 2,
                        area.Right - form.Width)),
        max(area.Y, min(at.Y + (at.Height - form.Height) // 2,
                        area.Bottom - form.Height)))
    view = WebView2()
    view.Dock = WinForms.DockStyle.Fill
    form.Controls.Add(view)

    def ready(_, result):
        try:
            if result.IsSuccess:
                core = view.CoreWebView2
                core.Settings.AreDevToolsEnabled = False
                core.Settings.AreDefaultContextMenusEnabled = False
                core.Settings.IsStatusBarEnabled = False
                _prepare(core, web)
                core.WindowCloseRequested += lambda *_: form.Close()
                core.SourceChanged += lambda *_: setattr(
                    form, "Text", title(core.Source))
                core.NewWindowRequested += lambda _, a: (
                    a.set_Handled(True), _outside(str(a.get_Uri())))
                core.DownloadStarting += lambda _, a: a.set_Cancel(True)
                args.NewWindow = core
            else:
                form.Close()
        finally:
            args.set_Handled(True)
            wait.Complete()

    view.CoreWebView2InitializationCompleted += ready
    form.Show(owner)  # closes together with the login window
    options = sender.Environment.CreateCoreWebView2ControllerOptions()
    options.ProfileName = sender.Profile.ProfileName
    options.IsInPrivateModeEnabled = sender.Profile.IsInPrivateModeEnabled
    view.EnsureCoreWebView2Async(sender.Environment, options)
