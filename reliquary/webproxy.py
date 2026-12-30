"""The browser engine's only way out (WebView2: the app's window and the
login windows).

WebView2 is a browser of its own: on its own it ignores the proxy in the
app's settings (it takes Windows' one), the log of connections never sees it,
and it goes online by itself: to Microsoft, and to see which DNS servers
answer. So at start all of that is switched off (QUIET), and it is told to
use this tiny proxy on 127.0.0.1 for everything (--proxy-server; the app's
own page on 127.0.0.1 never goes through a proxy). Here each connection is:

- refused while no login window is open: the app's own page needs nothing
  from the internet, so whatever a newer WebView2 thinks of trying stays
  here (App.browser_route);
- refused without the password that only the app's own windows know: the
  proxy's port is on the engine's command line, for every program to see;
- refused for Microsoft's own services (BLOCKED) and for ports other than
  80 / 443, and for addresses inside the local network;
- otherwise noted in the log («окно входа») and passed on through the proxy
  from the settings, the same way the downloads go, or directly without one.

What the engine tried after all is in the log as well («заблокировано»).

Only CONNECT tunnels (https, wss): the login pages are https; a plain http
request is refused. Names are resolved by the proxy (socks5h / socks4a,
CONNECT host:port), never on this computer, when one is set.
"""
import base64
import hmac
import re
import secrets
import socket
import ssl
import sys
import threading
from urllib.parse import unquote, urlparse

from . import netlog

BLOCKED = ("skype.com", "microsoft.com", "msn.com", "bing.com", "msedge.net",
           "microsoftonline.com", "live.com", "office.net", "azure.com")
PORTS = {80, 443}
# parts of WebView2 that are switched off. One list: of two it keeps the last
OFF = ",".join((
    # with 1.1.1.1, 8.8.8.8 and the like as Windows' DNS: does DNS over HTTPS
    # answer at Cloudflare, Google...? Asked directly, past the proxy and the
    # log. (WebView2 adds this to pywebview's own --disable-features.)
    "DnsOverHttpsUpgrade",
    # not the network: its newer way of drawing stops for 40-50 ms whenever
    # something is drawn in a way not met before, and a private window forgets
    # them all: the first turns of the wheel stumbled after every start. The
    # way before it is as quick and doesn't
    "SkiaGraphite"))
# what WebView2 is told not to even try (seen in its own net log and in
# Windows' list of connections, version 159)
QUIET = " ".join((
    # Microsoft's settings and experiments, at every start
    # (config.edge.skype.com)
    "--disable-background-networking",
    # newer parts of itself, a minute later (edge.microsoft.com)
    "--disable-component-update",
    f"--disable-features={OFF}"))
HEAD_MAX = 16 * 1024
TIMEOUT = 20
_HOST = re.compile(r"[A-Za-z0-9.-]{1,253}|\[[0-9A-Fa-f:.]{2,45}\]")


def blocked(host):
    host = host.lower().rstrip(".")
    return any(host == s or host.endswith("." + s) for s in BLOCKED)


def parse_target(target):
    """"host:port" of a CONNECT -> (host, port) or None."""
    host, sep, port = target.rpartition(":")
    if not sep or not port.isdigit() or not _HOST.fullmatch(host):
        return None
    return host.strip("[]"), int(port)


def _recv_head(sock):
    data = b""
    while b"\r\n\r\n" not in data:
        piece = sock.recv(4096)
        if not piece:
            raise ConnectionError("closed")
        data += piece
        if len(data) > HEAD_MAX:
            raise ConnectionError("head too long")
    head, _, rest = data.partition(b"\r\n\r\n")
    return head.decode("latin-1"), rest


def dial(host, port, proxy):
    """A connection to host:port — through proxy (the settings' URL) or,
    with proxy "", directly, but not into the home network."""
    if not proxy:
        return _directly(host, port)
    url = urlparse(proxy)
    scheme = (url.scheme or "").lower()
    if scheme.startswith("socks"):
        return _through_socks(url, scheme, host, port)
    if scheme in ("http", "https"):
        return _through_http(url, scheme, host, port)
    raise OSError("proxy: unknown scheme")


def _directly(host, port):
    last = OSError(f"{host}: no address")
    for family, kind, proto, _, addr in socket.getaddrinfo(
            host, port, type=socket.SOCK_STREAM):
        if netlog.strays(host, addr[0]):
            last = OSError(f"{host}: a local network address")
            continue
        sock = socket.socket(family, kind, proto)
        sock.settimeout(TIMEOUT)
        try:
            sock.connect(addr)
            return sock
        except OSError as exc:
            sock.close()
            last = exc
    raise last


def _login(url):
    """The proxy's user and password, None where it has none."""
    return [unquote(part) if part else None
            for part in (url.username, url.password)]


def _through_socks(url, scheme, host, port):
    import socks
    user, password = _login(url)
    return socks.create_connection(
        (host, port), timeout=TIMEOUT,
        proxy_type=socks.SOCKS5 if scheme.startswith("socks5") else socks.SOCKS4,
        proxy_addr=url.hostname, proxy_port=url.port or 1080,
        proxy_rdns=True, proxy_username=user, proxy_password=password)


def _through_http(url, scheme, host, port):
    sock = socket.create_connection(
        (url.hostname, url.port or (443 if scheme == "https" else 8080)),
        timeout=TIMEOUT)
    try:
        if scheme == "https":
            sock = ssl.create_default_context().wrap_socket(
                sock, server_hostname=url.hostname)
        target = f"[{host}]:{port}" if ":" in host else f"{host}:{port}"
        head = f"CONNECT {target} HTTP/1.1\r\nHost: {target}\r\n"
        user, password = _login(url)
        if user:
            token = base64.b64encode(
                f"{user}:{password or ''}".encode()).decode()
            head += f"Proxy-Authorization: Basic {token}\r\n"
        sock.sendall((head + "\r\n").encode("latin-1"))
        answer, rest = _recv_head(sock)
        if not re.match(r"HTTP/1\.[01] 200\b", answer):
            raise OSError("proxy refused: " + answer.split("\r\n", 1)[0][:80])
        if rest:  # a proxy never talks first inside a fresh tunnel
            raise OSError("proxy sent data first")
        return sock
    except BaseException:
        sock.close()
        raise


def _pipe(src, dst):
    try:
        while True:
            data = src.recv(65536)
            if not data:
                break
            dst.sendall(data)
        dst.shutdown(socket.SHUT_WR)
    except OSError:
        for s in (src, dst):
            try:
                s.shutdown(socket.SHUT_RDWR)
            except OSError:
                pass


class WebProxy:
    def __init__(self, route):
        """route() -> None: nothing may go out (no login window is open);
        "": directly; or the proxy URL from the settings."""
        self.route = route
        self.password = secrets.token_urlsafe(24)
        self.server = socket.socket()
        if sys.platform == "win32":  # nobody else on the same port
            self.server.setsockopt(socket.SOL_SOCKET,
                                   socket.SO_EXCLUSIVEADDRUSE, 1)
        self.server.bind(("127.0.0.1", 0))
        self.server.listen(64)
        self.port = self.server.getsockname()[1]
        self.closed = False

    def start(self):
        threading.Thread(target=self._serve, daemon=True,
                         name="webproxy").start()
        return self

    def browser_args(self, page):
        """page: the port of the app's own server."""
        # the engine never looks a name up (whoever connects for it does),
        # and on this computer it reaches the app and this proxy only: a page
        # in a login window could knock at every other program here
        ours = "".join(f"MAP 127.0.0.1:{p} 127.0.0.1:{p} , "
                       for p in (page, self.port))
        # WebRTC: no UDP around the proxy (it would show the real address)
        return (f"--proxy-server=http://127.0.0.1:{self.port} "
                "--force-webrtc-ip-handling-policy=disable_non_proxied_udp "
                f'{QUIET} --host-resolver-rules="{ours}MAP * ~NOTFOUND"')

    def password_asked(self, _, args):
        """WebView2's BasicAuthenticationRequested, for every window. The
        address in it is the asker's own: a site that wants a password gets
        none from here."""
        if str(args.Uri) == f"http://127.0.0.1:{self.port}/":
            args.Response.UserName = "reliquary"
            args.Response.Password = self.password

    def close(self):
        self.closed = True
        try:
            self.server.close()
        except OSError:
            pass

    def _serve(self):
        while not self.closed:
            try:
                client, _ = self.server.accept()
            except OSError:
                return
            threading.Thread(target=self._handle, args=(client,),
                             daemon=True).start()

    @staticmethod
    def _answer(client, status, more=""):
        try:
            client.sendall(f"HTTP/1.1 {status}\r\n{more}Content-Length: 0\r\n"
                           "Connection: close\r\n\r\n".encode())
        except OSError:
            pass
        client.close()

    def _ours(self, head):
        """The password came with the request."""
        right = base64.b64encode(f"reliquary:{self.password}".encode())
        m = re.search(r"(?im)^proxy-authorization: *basic +(\S+)", head)
        return bool(m) and hmac.compare_digest(m[1].encode("latin-1"), right)

    def _handle(self, client):
        try:
            client.settimeout(TIMEOUT)
            head, rest = _recv_head(client)
        except (OSError, ConnectionError):
            client.close()
            return
        parts = head.split("\r\n", 1)[0].split(" ")
        if len(parts) != 3 or parts[0] != "CONNECT":
            return self._answer(client, "403 Forbidden")
        target = parse_target(parts[1])
        if target is None or target[1] not in PORTS:
            return self._answer(client, "403 Forbidden")
        host, port = target
        # by its name; dial() looks at the address too
        if netlog.local_host(host):
            return self._answer(client, "403 Forbidden")
        route = None if blocked(host) else self.route()
        if route is None:
            netlog.note(host, "заблокировано")
            return self._answer(client, "403 Forbidden")
        if not self._ours(head):
            return self._answer(client, "407 Proxy Authentication Required",
                                'Proxy-Authenticate: Basic realm="Reliquary"\r\n')
        netlog.note(host, "окно входа")
        try:
            remote = dial(host, port, route)
        except Exception:  # noqa: BLE001 (any failure: the page shows an error)
            return self._answer(client, "502 Bad Gateway")
        with client, remote:
            try:
                client.sendall(b"HTTP/1.1 200 Connection established\r\n\r\n")
                if rest:
                    remote.sendall(rest)
                client.settimeout(None)
                remote.settimeout(None)
            except OSError:
                return
            back = threading.Thread(target=_pipe, args=(remote, client),
                                    daemon=True)
            back.start()
            _pipe(client, remote)
            back.join()
