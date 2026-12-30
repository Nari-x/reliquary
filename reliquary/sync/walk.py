"""A walk through a site's list with gallery-dl (YouTube's: youtube.py). Both
tell the same of it afterwards: its status, whether the site knew the login,
why it turned it down.
"""
from gallery_dl import exception, extractor, job

from .. import gdl

NOT_LET_IN = gdl.NotLetIn.default
FAILED = exception.ExtractionError.code
AUTH_FAILED = exception.AuthenticationError.code  # this bit of the status


def login_refused(exc):
    """Why, when the site turned the login down (a dead token / cookie): its
    answer in words (gdl/logins.py), gallery-dl's auth errors, or the source's
    page itself answered 401 / 403."""
    if isinstance(exc, gdl.NotLetIn):
        return exc.message
    if isinstance(exc, (exception.AuthenticationError,
                        exception.AuthorizationError)):
        return NOT_LET_IN
    if isinstance(exc, exception.HttpError) and \
            not isinstance(exc, exception.ChallengeError) and \
            getattr(exc, "status", 0) in (401, 403):
        return f"{NOT_LET_IN} (ответ {exc.status})"
    return None


class Collector(job.Job):
    """Walks a page the way gallery-dl does and hands every file it finds to
    on_file(url, what is known of it, the extractor). on_post(what is known of
    it) hears of every post, of those with no file for us as well."""

    def __init__(self, url, on_file, on_post=None, visited=None):
        job.Job.__init__(self, url)
        self.on_file, self.on_post = on_file, on_post
        self.visited = set() if visited is None else visited
        self.login_refused = None  # why, when the site turned the login down
        self.known = None  # does the site know it? None: it doesn't tell

    def run(self):
        job.Job.run(self)
        if self.known is False or self.status & AUTH_FAILED:
            self.login_refused = self.login_refused or NOT_LET_IN
        return self.status

    def dispatch(self, extr):
        try:
            came = job.Job.dispatch(self, extr)
        except exception.GalleryDLException as exc:
            self.login_refused = self.login_refused or login_refused(exc)
            raise
        finally:
            self._heard(gdl.known(extr))
        if came is None and self.known is False:  # not "there is nothing"
            raise gdl.NotLetIn()
        return came

    def _heard(self, known):
        if known is not None and self.known is not False:
            self.known = known

    def handle_directory(self, kwdict):
        if self.on_post:
            self.on_post(kwdict)

    def handle_url(self, url, kwdict):
        self.on_file(url, kwdict, self.extractor)

    def handle_queue(self, url, kwdict):
        """A profile page hands its parts (posts, reposts…) out as separate
        extractors; gallery-dl's base Job drops them, so run them here. Only
        the same site's: a link to elsewhere inside a post is not followed."""
        if url in self.visited:
            return
        self.visited.add(url)
        cls = kwdict.get("_extractor")
        extr = cls.from_url(url) if cls else extractor.find(url)
        if extr is None or extr.category != self.extractor.category:
            return
        part = Collector(extr, self.on_file, self.on_post, self.visited)
        self.status |= part.run()
        self._heard(part.known)
        self.login_refused = self.login_refused or part.login_refused
