"""Every network address the app itself contacts, for «Журнал соединений».

Python's own connections are caught where every library starts them: the
host name lookup (socket.getaddrinfo — requests, urllib3, yt-dlp, gallery-dl
all go through it) and, for an address given as a bare IP, socket.connect.
Through a SOCKS proxy the site's name goes to the proxy unresolved
(socks5h), so the SOCKS sockets' connect is watched too. Loopback (the app's
own local server, which ffmpeg also reads from) is left out. The browser
engine (the login windows) goes out through webproxy.py, which notes every
host it lets through or blocks.

The same places keep strangers' addresses out of the home network: fence().

Kept in memory only, until the app closes or another vault is opened;
nothing is written or sent anywhere.
"""
import contextlib
import ipaddress
import re
import socket
import sys
import threading
import time
import unicodedata
import weakref
from urllib.parse import urlparse
from urllib.request import getproxies

import requests
from requests.adapters import HTTPAdapter

# whose address it is: domain suffix -> label (a site's own CDN included)
OWNERS = {
    "x.com": "X", "twitter.com": "X", "twimg.com": "X (картинки и видео)",
    "pixiv.net": "Pixiv", "pximg.net": "Pixiv (картинки)",
    "bsky.app": "Bluesky", "bsky.social": "Bluesky", "bsky.network": "Bluesky",
    "plc.directory": "Bluesky (адреса аккаунтов)",
    "deviantart.com": "DeviantArt", "deviantart.net": "DeviantArt",
    "wixmp.com": "DeviantArt (картинки)",
    "tumblr.com": "Tumblr",
    "instagram.com": "Instagram", "cdninstagram.com": "Instagram (картинки и видео)",
    "fbcdn.net": "Instagram (картинки и видео)",
    "tiktok.com": "TikTok", "tiktokcdn.com": "TikTok (видео)",
    "tiktokcdn-us.com": "TikTok (видео)", "tiktokv.com": "TikTok (видео)",
    "ibyteimg.com": "TikTok (картинки)", "ttwstatic.com": "TikTok",
    "youtube.com": "YouTube", "youtu.be": "YouTube",
    "googlevideo.com": "YouTube (видео)", "ytimg.com": "YouTube (превью)",
    "ggpht.com": "YouTube (картинки)",
    "artstation.com": "ArtStation",
    "donmai.us": "Danbooru",
    "pinterest.com": "Pinterest", "pinimg.com": "Pinterest (картинки и видео)",
    "fanbox.cc": "Pixiv Fanbox",
    "fantia.jp": "Fantia",
    "patreon.com": "Patreon", "patreonusercontent.com": "Patreon (картинки)",
    "mux.com": "Patreon (видео)",
    "fansly.com": "Fansly",
    # only on «Обновить загрузчики» (О программе)
    "pypi.org": "PyPI (обновление загрузчиков)",
    "pythonhosted.org": "PyPI (обновление загрузчиков)",
    # only on «Проверить обновления» (О программе)
    "github.com": "GitHub (обновление Reliquary)",
    "githubusercontent.com": "GitHub (обновление Reliquary)",
    # what login pages load besides the site itself
    "google.com": "Google (капча на странице входа)",
    "gstatic.com": "Google (капча на странице входа)",
    "recaptcha.net": "Google (капча на странице входа)",
    "hcaptcha.com": "hCaptcha (капча на странице входа)",
    "arkoselabs.com": "Arkose (капча на странице входа X)",
    "funcaptcha.com": "Arkose (капча на странице входа X)",
    "cloudflare.com": "Cloudflare (проверка на странице входа)",
    # WebView2 would call these by itself: webproxy.py switches that off and
    # blocks them
    "skype.com": "Microsoft (движок окна)",
    "microsoft.com": "Microsoft (движок окна)",
    "msn.com": "Microsoft (движок окна)",
    "bing.com": "Microsoft (движок окна)",
    "msedge.net": "Microsoft (движок окна)",
}
_LOCAL = {"", "localhost", "127.0.0.1", "::1", "0.0.0.0"}

_lock = threading.Lock()
_hosts = {}      # host -> {"host", "count", "first", "last", "how"}
_resolved = set()  # IPs that came from a name lookup (their name is logged)
_installed = False
_since = time.time()  # when the log began
_late = weakref.WeakSet()  # threads ending a download of a vault now closed


_LINKED = {}  # domain -> label, for the other sites' pasted links
_page = None  # the site whose login window is open
_left = 0.0  # when the last one closed


def forget(late=None):
    """Another vault is open, so the log begins anew: it would tell which
    sites the last one uses. late: the thread that may still be ending that
    vault's download; where it goes is not for this one's log."""
    global _since
    with _lock:
        _hosts.clear()
        _LINKED.clear()
        if late is not None:
            _late.add(late)
    _since = time.time()


def since():
    """When the log began: at the launch, or with the last forget()."""
    return _since


def domain_of(host):
    """"i.imgur.com" -> "imgur.com" ("x.co.uk" keeps three parts)."""
    parts = (host or "").lower().rstrip(".").split(".")
    if len(parts) >= 3 and parts[-2] in ("co", "com", "net", "org", "ac",
                                          "gov", "edu", "ne", "or"):
        return ".".join(parts[-3:])
    return ".".join(parts[-2:])


def link_owner(host, site):
    """A pasted link to one of the other sites: its hosts (the page's and
    the files') are named after that site in «Журнал соединений»."""
    domain = domain_of(host)
    if domain and not _is_ip(domain) and not _loopback(domain) \
            and threading.current_thread() not in _late:
        with _lock:
            _LINKED.setdefault(domain, f"{site} (по ссылке)")


def login_page(site):
    """A login window of this site is open (None: closed). What its page
    loads from elsewhere (counters, ads) is named after it."""
    global _page, _left
    if _page and not site:
        _left = time.time()
    _page = site


def _named(host, names):
    """The label of host's domain among names, or None."""
    return next((label for suffix, label in names.items()
                 if host == suffix or host.endswith("." + suffix)), None)


def owner(host, proxy_host=None):
    host = (host or "").lower().rstrip(".")
    if proxy_host and host == proxy_host.lower():
        return "прокси из настроек"
    with _lock:
        linked = dict(_LINKED)
    return _named(host, OWNERS) or _named(host, linked)


def _is_ip(text):
    try:
        ipaddress.ip_address(text)
        return True
    except ValueError:
        return False


def _loopback(host):
    if host in _LOCAL:
        return True
    try:
        return ipaddress.ip_address(host).is_loopback
    except ValueError:
        return False


def note(host, how="сеть"):
    """Count one contact with host (also used for login windows).
    how "заблокировано": it was refused, nothing went there."""
    if isinstance(host, bytes):
        host = host.decode(errors="replace")
    host = str(host or "").lower().rstrip(".")
    if _loopback(host) or threading.current_thread() in _late:
        return
    page, now = _page, time.time()
    if how == "заблокировано" and not page and now - _left < 10:
        return  # the last words of a login page that has just closed
    if page and how == "окно входа" and not _is_ip(host) \
            and owner(host) is None:
        with _lock:
            _LINKED.setdefault(domain_of(host), f"{page} (страница входа)")
    with _lock:
        entry = _hosts.setdefault(host, {"host": host, "count": 0,
                                         "first": now, "how": how})
        entry["count"] += 1
        entry["last"] = now
        if entry["how"] == "заблокировано":  # now something may have gone
            entry["how"] = how


# --- strangers' addresses stay out of the home network ---

# a VPN client with made-up addresses («fake-ip»: Clash, sing-box) answers
# every name out of these and takes the connection on itself
MADE_UP = ipaddress.ip_network("198.18.0.0/15")

_fence = threading.local()  # .doors: set while the thread is inside fence()


class LocalAddress(requests.RequestException):
    """A request would have gone to a local address: it wasn't made."""

    def __init__(self, host, **kwargs):
        super().__init__(f"ведёт на локальный адрес: {host}", **kwargs)


class _Strayed(Exception):
    """The same, found in the middle of a name lookup. Not an OSError: a
    library takes that for a bad connection and tries again and again."""


def local_host(host):
    """This computer or the home network: never a link or a file to fetch."""
    # to a library ①②⑦.⓪.⓪.① and ｌocalhost are plain digits and letters
    host = unicodedata.normalize("NFKC", host or "").replace("。", ".")
    host = host.lower().rstrip(".").strip("[]")
    if host in ("", "localhost") or host.endswith((".local", ".localhost",
                                                   ".lan", ".home.arpa")):
        return True
    try:
        ip = ipaddress.ip_address(host)
    except ValueError:
        # "router": a name without a dot is the home network's; 127.1,
        # 2130706433, 0x7f.0.0.1: Windows takes these for addresses too
        return "." not in host or \
            re.fullmatch(r"(0x[0-9a-f]*|\d+)", host.rpartition(".")[2]) is not None
    return not ip.is_global


def strays(host, ip):
    """host was looked up to ip: does a stranger's name lead to this
    computer or into the home network? The sites' own names may be answered
    with anything (a hosts file, a VPN client): no stranger rules them."""
    ip = ipaddress.ip_address(ip)
    return not ip.is_global and ip not in MADE_UP and \
        _named(str(host).lower().rstrip("."), OWNERS) is None


@contextlib.contextmanager
def fence(proxy=None):
    """Inside, this thread goes where strangers point: a post's files, a
    site's redirects, a pasted link. Nothing of that may lead to this
    computer or into the home network (the router's page, a NAS), whatever
    name it hides behind. Only the way out is open: proxy (the settings')
    or the one set in Windows."""
    doors = set()
    for url in filter(None, (proxy, *getproxies().values())):
        try:
            url = urlparse(url if "://" in url else "http://" + url)
            doors.add((url.hostname, url.port))
        except ValueError:
            pass
    before, _fence.doors = getattr(_fence, "doors", None), doors
    try:
        yield
    finally:
        _fence.doors = before


def _kept_out(host, port, found):
    """What a name was looked up to, less the local addresses."""
    doors = getattr(_fence, "doors", None)
    if doors is None or (host, port) in doors or (host, None) in doors:
        return found
    kept = [r for r in found if not strays(host, r[4][0])]
    if found and not kept:
        raise _Strayed(host)
    return kept


def install():
    """Wrap the places every connection passes. Idempotent."""
    global _installed
    if _installed:
        return
    _installed = True
    real_send = HTTPAdapter.send

    def send(self, request, *args, **kwargs):
        # every request of gallery-dl, yt-dlp and the relay, and every
        # redirect of theirs. A proxy would take a local address too, so
        # the address itself is looked at here, a name in getaddrinfo
        if getattr(_fence, "doors", None) is not None:
            host = urlparse(request.url).hostname
            if local_host(host):
                raise LocalAddress(host, request=request)
        try:
            return real_send(self, request, *args, **kwargs)
        except _Strayed as exc:
            raise LocalAddress(exc, request=request) from None

    HTTPAdapter.send = send
    real_lookup = socket.getaddrinfo
    real_connect = socket.socket.connect
    real_connect_ex = socket.socket.connect_ex

    def getaddrinfo(host, port, *args, **kwargs):
        named = host is not None and not _is_ip(str(host))
        if named:
            note(host)  # an attempt counts too: the lookup itself went out
        result = real_lookup(host, port, *args, **kwargs)
        if named:
            with _lock:
                _resolved.update(r[4][0] for r in result)
        return _kept_out(host, port, result)

    def _direct(address):
        # a bare IP nobody looked up: still shown, as the IP itself
        if isinstance(address, tuple) and address and isinstance(address[0], str):
            ip = address[0]
            if _is_ip(ip) and not _loopback(ip):
                with _lock:
                    known = ip in _resolved
                if not known:
                    note(ip, "прямой IP")

    def connect(self, address):
        _direct(address)
        return real_connect(self, address)

    def connect_ex(self, address):
        _direct(address)
        return real_connect_ex(self, address)

    socket.getaddrinfo = getaddrinfo
    socket.socket.connect = connect
    socket.socket.connect_ex = connect_ex
    watch_socks()


def watch_socks():
    """PySocks (requests, gallery-dl) and yt-dlp's own SOCKS socket: their
    connect gets the site's (host, port) and sends the name to the proxy.
    yt-dlp is slow to import (~0.35 s), so the start doesn't: ytdl.Client
    calls this again once it has loaded it."""
    if not _installed:
        return
    classes = []
    try:
        import socks
        classes.append(socks.socksocket)
    except ImportError:
        pass
    if "yt_dlp" in sys.modules:
        try:
            from yt_dlp import socks as yt_socks
            classes.append(yt_socks.sockssocket)
        except ImportError:
            pass
    for cls in classes:
        for name in ("connect", "connect_ex"):
            real = cls.__dict__.get(name)
            if real is None or getattr(real, "_netlog", False):
                continue

            def watched(self, address, _real=real):
                if isinstance(address, tuple) and address and \
                        isinstance(address[0], str) and \
                        not _is_ip(address[0]):
                    note(address[0])
                return _real(self, address)

            watched._netlog = True
            setattr(cls, name, watched)


def snapshot(proxy=None):
    """The hosts, latest first, each with its owner (or None: shown as
    "не узнан" on the page)."""
    proxy_host = None
    if proxy:
        proxy_host = urlparse(proxy if "://" in proxy else "x://" + proxy).hostname
    with _lock:
        rows = [dict(e) for e in _hosts.values()]
    for row in rows:
        row["owner"] = owner(row["host"], proxy_host)
    return sorted(rows, key=lambda r: r["last"], reverse=True)
