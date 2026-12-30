"""Who gets to the program, and where the program goes."""
import base64
import contextlib
import socket
import sys
import threading

import requests

from common import PW, a_server, http, needs, new_app, picture, raises, test
from reliquary import netlog, web, webproxy, ytdl
from reliquary.sites import local_host
from reliquary.vault import Vault


@test
def server_access_rules():
    app = new_app("http")
    app.start()
    assert http(app, "/api/state", token=False)[0] == 403
    assert http(app, "/api/state")[0] == 200
    assert http(app, "/api/state", headers={"Host": "evil.example"})[0] == 403
    assert http(app, "/static/../vault.py")[0] == 404
    assert http(app, "/blob/" + "0" * 32)[0] == 404
    assert http(app, "/blob/..%2F..%2Fvault.json")[0] == 404
    # «Выбрать все» in a vault of 100 000 files
    many = [f"tw:{n:019d}:1" for n in range(100_000)]
    assert http(app, "/api/fav", {"keys": many, "on": True})[0] == 200
    # another page on this computer posting with our cookie: its Origin differs
    assert http(app, "/api/lock", {}, headers={"Origin": "http://127.0.0.1:9999"})[0] == 403
    assert app.vault.unlocked
    assert http(app, "/api/lock", {}, headers={
        "Origin": f"http://127.0.0.1:{app.port}"})[0] == 200
    assert not app.vault.unlocked
    assert http(app, "/api/items")[0] == 401
    assert http(app, "/api/netlog")[0] == 401
    app.shutdown()
    assert app.httpd.socket.fileno() == -1  # and the port is given back


@test
def no_other_program_on_our_ports():
    """Windows lets several programs onto one port if the first allows it,
    and Python's server does; then which of them is called is up to chance."""
    needs(sys.platform == "win32", "Windows")
    app = new_app("ports")
    app.start()
    web = webproxy.WebProxy(lambda: None)
    try:
        for port in (app.port, web.port):
            for sharing in (0, 1):
                with socket.socket() as other:
                    other.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, sharing)
                    raises(OSError, other.bind, ("127.0.0.1", port))
    finally:
        web.close()
        app.shutdown()


@test
def nobody_is_sent_away_while_the_program_is_busy():
    """The page's requests come many at once, and what waits to be let in
    must not be turned away."""
    with web.Server(("127.0.0.1", 0), None) as server, contextlib.ExitStack() as waiting:
        for _ in range(20):  # and it lets nobody in
            waiting.enter_context(
                socket.create_connection(server.server_address, timeout=.3))


@test
def nothing_leads_into_the_home_network():
    for host in ("localhost", "127.0.0.1", "127.1", "2130706433", "0x7f.0.0.1", "::1",
                 "[::ffff:127.0.0.1]", "192.168.1.1", "10.0.0.5", "169.254.169.254",
                 "①②⑦.⓪.⓪.①", "ｌocalhost", "127。0。0。1", "router", "nas.local", "", None):
        assert local_host(host), host
    for host in ("x.com", "i.imgur.com", "8.8.8.8", "4chan.org", "a.b1", "xn--p1ai.xn--p1ai"):
        assert not local_host(host), host
    # a site's video playlist can't send the program there either
    app = new_app("relay")
    app.start()
    text = "#EXTM3U\n#EXTINF:5,\n{}\n"
    _, stream = app.relay_open("https://cdn.example.com/v/index.m3u8")
    ok = app.relay_playlist(stream, text.format("seg.ts"), "https://cdn.example.com/v/index.m3u8")
    assert "/relay/" in ok and "cdn.example" not in ok
    for bad in ("http://192.168.1.1/reboot", "http://localhost:8080/x.ts",
                "file:///C:/Windows/win.ini"):
        raises(ValueError, app.relay_playlist, stream, text.format(bad),
               "https://cdn.example.com/v/index.m3u8")
    raises(ValueError, app.relay_playlist, stream, '#EXT-X-KEY:METHOD=AES-128,URI="http://10.0.0.1/k"',
           "https://cdn.example.com/v/index.m3u8")
    app.shutdown()


@test
def a_redirect_does_not_lead_home_either():
    """A site sends a download on to another address: to one of this
    computer, by whatever name, the program doesn't go."""
    came, told, ways, servers = [], [], {}, contextlib.ExitStack()

    def home(path, headers):
        came.append(path)
        return 200, {}, b"home"

    def site(path, headers):  # also as a proxy: then the path is a whole address
        told.append(path)
        way = ways.get("/" + path.rpartition("/")[2])
        return (302, {"Location": way}, b"") if way else \
            (200, {"Content-Type": "image/jpeg"}, picture("JPEG"))

    h, port = (servers.enter_context(a_server(way)) for way in (home, site))
    there = f"http://site.x.com:{port}"
    ways.update({
        "/number.jpg": f"http://127.0.0.1:{h}/a", "/name.jpg": f"http://localhost:{h}/b",
        "/stranger.jpg": f"http://nas.example:{h}/c", "/odd.jpg": f"http://2130706433:{h}/d",
        "/slash.jpg": f"http://127.0.0.1:{h}\\@site.x.com/e", "/twice.jpg": f"{there}/number.jpg",
        "/fine.jpg": f"{there}/other.jpg"})
    app = new_app("fence")
    app.start()

    def download(path):
        app.syncer.start([], job={"links": [there + path]})
        app.syncer.wait(60)
        return app.syncer.state
    try:
        for path in ("/plain.jpg", "/fine.jpg"):
            assert download(path).new == 1, (path, list(app.syncer.state.log))
        for path in ways:
            if path == "/fine.jpg":
                continue
            if path != "/slash.jpg":  # (a dead address, tried again and again)
                state = download(path)
                assert (state.new, state.failed) == (0, 1), (path, list(state.log))
                assert "ведёт на локальный адрес" in " ".join(
                    line["text"] for line in state.log), list(state.log)
            # ffmpeg's way out (/slash.jpg asks at port 80: there may be somebody)
            url, stream = app.relay_open(there + path)
            assert requests.get(url).status_code >= 400, path
            assert app.relay_close(stream) and not came, (path, came)
        with netlog.fence():
            for path in ("/number.jpg", "/stranger.jpg"):
                raises(Exception, ytdl.Client().resolve, there + path)
        # a stranger's name for this computer, in a login window
        raises(OSError, webproxy.dial, "nas.example", h, "")
        # through a proxy of this computer: the proxy itself is let through
        app.api_settings({"proxy": f"http://127.0.0.1:{port}"})
        told.clear()
        assert download("/new.jpg").new == 1 and told == [there + "/new.jpg"], told
        assert download("/number.jpg").failed == 1 and told[1:] == [there + "/number.jpg"], told
        assert not came, came
        # only what strangers say is fenced: this thread goes where it likes
        assert requests.get(f"http://127.0.0.1:{h}/me").text == "home" and came == ["/me"]
    finally:
        servers.close()
        app.shutdown()
    # VPN clients answer every name with an address out of 198.18.0.0/15; a
    # site's own name may lead anywhere (a hosts file)
    for host, ip, away in (("a.example", "192.168.1.1", True), ("a.example", "::1", True),
                           ("a.example", "::ffff:10.0.0.1", True), ("a.example", "0.0.0.0", True),
                           ("a.example", "198.18.0.7", False), ("a.example", "8.8.8.8", False),
                           ("pbs.twimg.com", "127.0.0.1", False),
                           ("twimg.com.a.example", "127.0.0.1", True)):
        assert netlog.strays(host, ip) is away, (host, ip)


@test
def browser_engine_goes_out_only_through_the_proxy():
    """webproxy.py: the login windows' connections go through the settings'
    proxy, are logged, Microsoft's own services and local addresses are
    refused, and nothing goes out while no login window is open or the vault
    is locked. Another program that has found the port gets nowhere."""

    seen = []
    upstream = socket.socket()
    upstream.bind(("127.0.0.1", 0))
    upstream.listen(8)

    def serve():
        while True:
            try:
                c, _ = upstream.accept()
            except OSError:
                return
            head = b""
            while b"\r\n\r\n" not in head:
                head += c.recv(1024)
            seen.append(head.split(b"\r\n", 1)[0].decode())
            c.sendall(b"HTTP/1.1 200 OK\r\n\r\n")
            c.sendall(c.recv(1024))  # echo, as if it were the site
            c.close()

    threading.Thread(target=serve, daemon=True).start()
    app = new_app("webproxy")
    app.login_open = True  # as LoginWindow does
    netlog._left = 0  # no login page has just closed
    web = webproxy.WebProxy(app.browser_route).start()

    def ask(line, payload=b"", password=web.password):
        c = socket.create_connection(("127.0.0.1", web.port), timeout=10)
        if password is not None:
            word = base64.b64encode(f"reliquary:{password}".encode()).decode()
            line += f"\r\nHost: x\r\nProxy-Authorization: Basic {word}"
        c.sendall(line.encode() + b"\r\n\r\n")
        answer = b""
        while b"\r\n\r\n" not in answer:
            piece = c.recv(1024)
            if not piece:
                break
            answer += piece
        status = int(answer.split(b" ", 2)[1]) if answer else 0
        echo = b""
        if status == 200 and payload:
            c.sendall(payload)
            echo = c.recv(1024)
        c.close()
        return status, echo

    def how(host):
        return {h["host"]: h["how"] for h in netlog.snapshot()}.get(host)

    try:
        args = web.browser_args(5123)
        assert "--proxy-server=http://127.0.0.1:" in args
        # what the engine would try by itself is switched off (each of these
        # was seen to work in the real window)
        for off in ("--disable-background-networking", "--disable-component-update",
                    "--disable-features=DnsOverHttpsUpgrade,SkiaGraphite"):
            assert " " + off in args, off
        # it looks no name up, and on this computer it reaches the app's page
        # and this proxy, no other program
        assert args.endswith(
            ' --host-resolver-rules="MAP 127.0.0.1:5123 127.0.0.1:5123 , '
            f'MAP 127.0.0.1:{web.port} 127.0.0.1:{web.port} , MAP * ~NOTFOUND"'), args
        # one list of features: of two the engine would keep the last
        assert args.count("--disable-features") == 1 and "--enable-features" not in args
        app.api_settings({"proxy": f"http://127.0.0.1:{upstream.getsockname()[1]}"})
        assert ask("CONNECT example.org:443 HTTP/1.1", b"ping") == (200, b"ping")
        assert seen == ["CONNECT example.org:443 HTTP/1.1"], seen
        hosts = {h["host"]: h for h in netlog.snapshot()}
        assert hosts["example.org"]["how"] == "окно входа"
        # WebView2's own calls to Microsoft, other ports, plain http, local net
        for line in ("CONNECT config.edge.skype.com:443 HTTP/1.1",
                     "CONNECT nav.smartscreen.microsoft.com:443 HTTP/1.1",
                     "CONNECT example.org:22 HTTP/1.1",
                     "GET http://example.org/ HTTP/1.1",
                     "CONNECT 192.168.1.1:443 HTTP/1.1",
                     "CONNECT 127.0.0.1:443 HTTP/1.1",
                     "CONNECT [::1]:443 HTTP/1.1"):
            assert ask(line)[0] == 403, line
        assert len(seen) == 1, seen
        assert how("config.edge.skype.com") == "заблокировано"
        # a program that has read the port on the engine's command line
        for word in (None, "", "guess", web.password[:-1]):
            assert ask("CONNECT other.example:443 HTTP/1.1", b"ping", word) == (407, b""), word
        assert len(seen) == 1 and how("other.example") is None, seen

        # the windows are asked for the password and know who asks: a site
        # that wants one gets nothing
        class Question:
            def __init__(self, uri):
                self.Uri, self.Response = uri, self
                self.UserName = self.Password = None
        own = Question(f"http://127.0.0.1:{web.port}/")
        web.password_asked(None, own)
        assert own.UserName and own.Password == web.password
        for uri in ("https://example.org/", f"https://127.0.0.1:{web.port}/",
                    f"http://127.0.0.1:{web.port}.example.org/", "http://127.0.0.1:1/",
                    f"http://127.0.0.1:{web.port}@example.org/",
                    f"https://example.org/?http://127.0.0.1:{web.port}/"):
            site = Question(uri)
            web.password_asked(None, site)
            assert site.UserName is site.Password is None, uri
        # no login window: the app's own page needs nothing from the internet,
        # so whatever the engine tries stays here, and the log tells of it
        app.login_open = False
        assert ask("CONNECT new.example.net:443 HTTP/1.1")[0] == 403
        assert len(seen) == 1 and how("new.example.net") == "заблокировано", seen
        # but a login page that has just closed: its last words are refused,
        # and not a line about them
        netlog.login_page("Patreon")
        netlog.login_page(None)
        assert ask("CONNECT counter.example.net:443 HTTP/1.1")[0] == 403
        assert len(seen) == 1 and how("counter.example.net") is None, seen
        app.login_open = True
        assert ask("CONNECT new.example.net:443 HTTP/1.1", b"ping") == (200, b"ping")
        assert how("new.example.net") == "окно входа"  # it did go there now
        app.login_open = False
        assert ask("CONNECT new.example.net:443 HTTP/1.1")[0] == 403
        assert how("new.example.net") == "окно входа"  # and that stays said
        app.login_open = True
        assert len(seen) == 2, seen
        # without a proxy: straight out, but never into the local network
        app.api_settings({"proxy": ""})
        assert ask("CONNECT localhost:443 HTTP/1.1")[0] == 403
        app.vault.lock()
        assert ask("CONNECT example.org:443 HTTP/1.1")[0] == 403
        assert len(seen) == 2, seen
    finally:
        web.close()
        upstream.close()
        app.shutdown()


@test
def login_windows_go_through_a_socks_proxy_by_name():
    """The proxy gets the site's name, not its address: looked up here, the
    provider's DNS would know which sites are visited."""
    asked, proxy = [], socket.socket()
    proxy.bind(("127.0.0.1", 0))
    proxy.listen(4)

    def serve():
        with contextlib.suppress(OSError):
            while True:
                c, _ = proxy.accept()
                f = c.makefile("rb")
                f.read(f.read(2)[1])  # the ways to log in it is offered: by password, please
                c.sendall(b"\5\2")
                f.read(1)
                who = [f.read(f.read(1)[0]).decode() for _ in range(2)]
                c.sendall(b"\1\0")
                kind = f.read(4)[3]
                name = f.read(f.read(1)[0]).decode() if kind == 3 else f.read(4)
                asked.append((*who, name, int.from_bytes(f.read(2), "big")))
                c.sendall(b"\5\0\0\1" + b"\0" * 6)  # connected
                c.sendall(f.read(4)[::-1])
                c.close()

    threading.Thread(target=serve, daemon=True).start()
    c = webproxy.dial("www.site.example", 443,
                      f"socks5h://us%40er:p%3Aw@127.0.0.1:{proxy.getsockname()[1]}")
    c.sendall(b"ping")
    assert c.recv(4) == b"gnip" and asked == [("us@er", "p:w", "www.site.example", 443)], asked
    c.close()
    proxy.close()
    raises(OSError, webproxy.dial, "www.site.example", 443, "ftp://127.0.0.1:1")


@test
def login_page_addresses_are_named():
    try:
        netlog.login_page("Patreon")
        netlog.note("cdn.some-counter-xyz.net", "окно входа")
        netlog.note("x.com", "окно входа")
        netlog.note("other-abc.net", "сеть")
        netlog.login_page(None)
        netlog.note("late-def.net", "окно входа")
        assert netlog.owner("some-counter-xyz.net") == "Patreon (страница входа)"
        assert netlog.owner("x.com") == "X"
        assert netlog.owner("other-abc.net") is None and netlog.owner("late-def.net") is None
    finally:
        netlog.login_page(None)
        netlog._LINKED.pop("some-counter-xyz.net", None)


@test
def socks_proxy_names_go_to_the_proxy():
    """socks5:// would look the sites' names up on this computer (the DNS
    provider sees them): it is stored as socks5h://, old settings too."""
    app = new_app("socks")
    try:
        r = app.api_settings({"proxy": "socks5://user:pw@127.0.0.1:9050"})
        assert app.vault.settings["proxy"] == "socks5h://user:pw@127.0.0.1:9050"
        app.api_settings({"proxy": "SOCKS4://127.0.0.1:1080"})
        assert app.vault.settings["proxy"] == "socks4a://127.0.0.1:1080"
        app.api_settings({"proxy": "http://127.0.0.1:8080"})
        assert app.vault.settings["proxy"] == "http://127.0.0.1:8080"
        assert r["ok"]
        # saved before the change: fixed at the next unlock
        app.vault.update_settings({"proxy": "socks5://127.0.0.1:9050"})
        app.vault.lock()
        v = Vault(app.vault.root)
        v.unlock(PW)
        assert v.settings["proxy"] == "socks5h://127.0.0.1:9050"
        v.lock()
        # the privacy log sees the site's name even when only the proxy
        # resolves it
        import socks
        assert getattr(socks.socksocket.connect, "_netlog", False)
    finally:
        app.shutdown()
