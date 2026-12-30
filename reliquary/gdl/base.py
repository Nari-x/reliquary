"""How gallery-dl asks a site: whom a login cookie goes to, a walk that can be
stopped, what came in answer; and the way its parts are put right.
"""
import contextlib
import functools
import threading
import time

from gallery_dl import exception
from gallery_dl.extractor import common, fanbox, fantia, pinterest

# these sites' login cookie is put in the jar without a domain, and such a
# cookie goes along with every request of the run, to any host
fanbox.FanboxExtractor.cookies_domain = ".fanbox.cc"
fantia.FantiaExtractor.cookies_domain = ".fantia.jp"
pinterest.PinterestExtractor.cookies_domain = ".pinterest.com"

# page:https://… — a file whose address is only on that page (files.on_page)
BY_PAGE = "page:"

# Of these gallery-dl reads a refusal itself. When no answer came at all, or
# the site was down, it read an empty one: a list ended there, a login was
# called bad. (Elsewhere it asks so for what it can do without.)
READS_REFUSALS = {"bluesky", "deviantart", "pinterest", "pixiv", "tumblr",
                  "twitter"}

_run = threading.local()


class NotLetIn(exception.AbortExtraction):
    """The site turned the login down: why, in the user's words."""
    code = exception.AuthenticationError.code
    default = "сайт не принял вход"


def instead(module, path):
    """What the function under it makes of gallery-dl's own takes its place.
    Where a newer gallery-dl («Загрузчики») has nothing by that name, nothing
    does: there it goes its own way."""
    name, method = path.split(".")
    where = getattr(module, name, None)
    theirs = getattr(where, method, None)

    def put(made):
        if theirs is not None:
            setattr(where, method, functools.wraps(theirs)(made(theirs)))
        return made
    return put


@contextlib.contextmanager
def stoppable(stopped):
    """A run. Inside, this thread's next question or pause is not begun, and a
    pause under way is over, as soon as stopped() is true: gallery-dl sleeps
    for as long as a site asks it to, up to a quarter of an hour on X, and
    neither «Остановить» nor the lock could wake it."""
    _run.stopped, _run.logins = stopped, {}
    try:
        yield
    finally:
        _run.stopped = _run.logins = None


def _over():
    stopped = getattr(_run, "stopped", None)
    return bool(stopped and stopped())


def same_login(extr):
    """What this run has learnt of the login the extractor was given: a
    dictionary, one for all that is walked with it."""
    logins = getattr(_run, "logins", None)
    return {} if logins is None else logins.setdefault(
        (extr.category, repr(extr.config("cookies"))), {})


@contextlib.contextmanager
def aside(extr):
    """What goes wrong in here says nothing of the list: its status stays."""
    was = extr.status
    try:
        yield
    finally:
        extr.status = was


def rest(seconds):
    """A pause of a run (see stoppable)."""
    until = time.monotonic() + seconds
    while (left := until - time.monotonic()) > 0:
        if _over():
            raise exception.StopExtraction()
        time.sleep(min(left, .2))


class _Time:
    """What gallery-dl takes for the module time."""
    sleep = staticmethod(rest)

    def __getattr__(self, name):
        return getattr(time, name)


common.time = _Time()
common.Extractor.answered = None  # the last answer's status; 0: none came


@instead(common, "Extractor.request")
def _asked(theirs):
    def request(self, *args, **kwargs):
        if _over():
            raise exception.StopExtraction()
        fatal = kwargs.get("fatal", True)  # False: any refusal but a 429,
        if not fatal and self.category in READS_REFUSALS:  # None: that too
            kwargs.update(fatal=True, expected=[
                n for n in range(400, 500) if n != 429 or fatal is None])
        try:
            resp = theirs(self, *args, **kwargs)
        except exception.HttpError as exc:
            self.answered = exc.status
            raise
        # (its stand-in for an answer that never came says 900)
        self.answered = resp.status_code if resp.status_code < 900 else 0
        return resp
    return request
