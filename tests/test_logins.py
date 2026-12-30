"""Logging in on the site's own page, in a window."""
import base64
import contextlib
import hashlib
import json
import sys
import threading
from types import SimpleNamespace as NS
from unittest.mock import patch
from urllib.parse import parse_qs, urlparse

from common import PW2, log_in, new_app, raises, test, until
from reliquary import cookietxt, login_window, netlog
from reliquary.api import oauth
from reliquary.logins import LOGINS, PATIENCE, Cookie, Look, at_home
from reliquary.server import ApiError
from reliquary.sites import SITES
import run


class FakeView:
    """login_window.View's stand-in: its cookies, address and answer."""

    def __init__(self, url="", answer=None, **cookies):
        self.at, self.answer, self.asked = url, answer, 0
        self.titles, self.wiped = [], 0
        self.gets(**cookies)

    def gets(self, **cookies):
        self.jar = {n: Cookie(n, v) for n, v in cookies.items()}

    def url(self):
        return self.at

    def cookies(self, _):
        return self.jar

    def ask(self, _):
        self.asked += 1
        return self.answer

    def title(self, text):
        self.titles.append(text)

    def wipe(self):
        self.wiped += 1


class Event(list):
    """What a window of pywebview's tells: += adds somebody to be told."""

    def __iadd__(self, handler):
        self.append(handler)
        return self

    def __call__(self, *what):
        for handler in list(self):
            handler(*what)

    def is_set(self):
        return True


class FakeWindow:
    """A window of pywebview's, on no screen."""

    def __init__(self, title="", url=""):
        self.title, self.page, self.open, self.fronted = title, FakeView(url), True, 0
        self.events = NS(**{name: Event() for name in (
            "loaded", "closed", "request_sent", "response_received")})

    def answers(self, url, status=200, **headers):
        self.events.response_received(NS(url=url, status_code=status, headers=headers))

    def destroy(self):
        if self.open:
            self.open = False
            self.events.closed()

    def show(self):
        self.fronted += 1

    def restore(self):
        pass

    def evaluate_js(self, script):
        pass


@contextlib.contextmanager
def login_windows(app, opens=lambda: None):
    """-> (the app's LoginWindow, its own window, the login windows opened
    since): looked at a hundred times a second instead of once. opens() is
    called as one opens. At the end nothing of theirs is still on its way."""
    main, opened, aside = FakeWindow(), [], []

    def create_window(title, url, **place):
        opens()
        opened.append(FakeWindow(title, url))
        opened[-1].place = place
        return opened[-1]

    def on_the_side(fn, *args):
        aside.append(threading.Thread(target=fn, args=args, daemon=True))
        aside[-1].start()

    real = sys.modules.get("webview")
    sys.modules["webview"] = NS(windows=[main], create_window=create_window)
    try:
        with patch.multiple(login_window, View=lambda win: win.page, POLL=0.01,
                            LATE=0.01, _aside=on_the_side):
            yield login_window.LoginWindow(app, lambda: main), main, opened
            for thread in aside:
                thread.join(10)
    finally:
        del sys.modules["webview"]
        if real:
            sys.modules["webview"] = real
        app.shutdown()


@test
def login_windows_fit_the_sites():
    assert set(LOGINS) == {k for k, s in SITES.items() if s.login == "both"}
    assert {k for k, s in SITES.items() if s.login == "window"} == {"pixiv", "deviantart", "tumblr"}
    for sid, login in LOGINS.items():
        site = SITES[sid]
        keys = {k: secret for k, _, secret, _ in site.fields}
        assert keys[login.field], sid            # what is taken is the secret field
        assert login.nick == site.user_field, sid
        assert at_home(login.home, login.host) and login.page.startswith("https://"), sid
        assert site.title.split()[-1] in netlog.owner(login.host), sid
    # only the site's own pages are asked anything
    assert at_home("https://m.x.com/a", "x.com") and at_home("https://X.com", "x.com")
    for url in ("https://notx.com/", "http://x.com/", "https://x.com.evil.io/", "about:blank", "", None):
        assert not at_home(url, "x.com"), url


@test
def a_login_is_taken_only_when_it_is_there():
    # nobody logged in yet: a guest's cookies are no login
    guests = {"twitter": {"guest_id": "v1"}, "instagram": {"csrftoken": "a"}, "tiktok": {"ttwid": "a"},
              "pinterest": {"_pinterest_sess": "guest", "_auth": "0"}, "fanbox": {"FANBOXSESSID": "abc"},
              "fantia": {"_session_id": "abc"}, "patreon": {"patreon_device_id": "a"}, "fansly": {},
              "youtube": {"YSC": "a", "VISITOR_INFO1_LIVE": "b"}}
    assert set(guests) == set(LOGINS)
    for sid, jar in guests.items():
        for answer in (None, {"yes": False}):
            look = Look(LOGINS[sid])
            view = FakeView(LOGINS[sid].home, answer, **jar)
            assert not any(look.step(view, t) for t in range(0, 90)), sid
            assert look.last is None, sid        # closing the window: no login
    # the cookie and the page's word: taken at once, the nick cleaned
    look = Look(LOGINS["twitter"])
    view = FakeView("https://x.com/home", {"yes": True, "nick": "@some_one"}, auth_token="t1", twid="u%3D42")
    got = look.step(view, 0)
    assert got == {"fields": {"auth_token": "t1", "username": "some_one"}, "sure": True,
                   "user": {"id": "42", "account": "some_one", "name": ""}}, got
    # the page can't tell who it is: after a while the id stands for the nick
    look, view.answer = Look(LOGINS["twitter"]), None
    assert look.step(view, 0) is None and look.step(view, PATIENCE) is None
    assert look.last["fields"]["username"] == "id:42"  # what closing the window saves
    got = look.step(view, PATIENCE + 1)
    assert got["fields"] == {"auth_token": "t1", "username": "id:42"} and not got["sure"]
    # away on Google's page: it is not asked, the site's cookie is not there yet
    view = FakeView("https://accounts.google.com/x", {"yes": True, "nick": "evil"})
    assert Look(LOGINS["twitter"]).step(view, 0) is None and not view.asked
    view = FakeView("https://accounts.google.com/x", {"yes": True, "nick": "evil"}, auth_token="t")
    assert Look(LOGINS["twitter"]).step(view, 0) is None and not view.asked
    # a cookie guests have too, before the code from an SMS: "a guest" is
    # asked again only every few seconds, and never saved after PATIENCE
    look = Look(LOGINS["patreon"])
    view = FakeView("https://www.patreon.com/login", {"yes": False}, session_id="half")
    assert not any(look.step(view, t) for t in range(0, 60)) and view.asked < 25
    assert look.last is None                     # closed halfway: no login
    view.answer = {"yes": True, "id": 7, "nick": None, "name": " A\u202eb\n "}
    got = look.step(view, 61)
    assert got["fields"] == {"cookie": "half"} and got["user"] == {"id": "7", "account": "", "name": "Ab"}, got
    # Pinterest and Fanbox know a guest by the value itself
    assert LOGINS["pinterest"].value(FakeView(_pinterest_sess="s", _auth="1").jar) == "s"
    look = Look(LOGINS["fanbox"])
    look.step(FakeView("https://www.fanbox.cc/", None, FANBOXSESSID="123_secret"), 0)
    assert look.last["user"]["id"] == "123"
    # Fansly: from the page's storage
    view = FakeView("https://fansly.com/", {"yes": True, "value": "tok", "id": "9", "nick": "me"})
    got = Look(LOGINS["fansly"]).step(view, 0)
    assert got["fields"] == {"token": "tok"} and got["sure"] and got["user"]["account"] == "me", got
    # a window that doesn't answer
    view.cookies = lambda _: None
    assert Look(LOGINS["fansly"]).step(view, 0) is None


@test
def youtube_cookies_come_as_a_file():
    yt = LOGINS["youtube"]
    jar = {n: Cookie(n, "v" + n, d, "/", e, True, h) for n, d, e, h in (
        ("LOGIN_INFO", ".youtube.com", 2_000_000_000, True), ("SAPISID", ".youtube.com", 2_000_000_000, False),
        ("YSC", "www.youtube.com", 0, True), ("SID", ".google.com", 0, True))}
    text = yt.value(jar)
    got = {c.name: c for c in cookietxt.unpack(text)}
    assert set(got) == {"LOGIN_INFO", "SAPISID", "YSC"}, set(got)  # Google's own stay behind
    assert got["LOGIN_INFO"].value == "vLOGIN_INFO" and got["LOGIN_INFO"].secure
    assert got["LOGIN_INFO"].has_nonstandard_attr("HttpOnly") and not got["SAPISID"].has_nonstandard_attr("HttpOnly")
    assert got["YSC"].expires is None and got["SAPISID"].expires == 2_000_000_000
    jar["bad"] = Cookie("bad", "a\tb\n.youtube.com", ".youtube.com")
    assert "bad" not in {c.name for c in cookietxt.unpack(yt.value(jar))}
    del jar["LOGIN_INFO"]
    assert yt.value(jar) is None


@test
def a_token_the_site_replaced_is_kept():
    """DeviantArt's is good for one use. The new one goes into the account as
    it is by then: the user may have changed it while the run went on."""
    app = new_app("newtoken")
    log_in(app, "deviantart")
    acc, site = app.vault.settings["accounts"][0], SITES["deviantart"]  # as the run has it
    app.api_accounts({"action": "rename", "id": "a1", "label": "Mine"})
    for token in ("second", "third"):
        with patch.object(site, "after_run", lambda acc: {"refresh_token": token}):
            app.syncer._keep_login(site, acc)
        now = app.vault.settings["accounts"][0]
        assert now["label"] == "Mine" and now["user"]["name"] == "Me"
        assert now["fields"] == acc["fields"] == {"username": "me", "refresh_token": token}, now["fields"]
    app.shutdown()


@test
def a_window_login_finds_its_account():
    app = new_app("winlogin")
    accounts = lambda: app.vault.settings["accounts"]

    def finish(site, fields, uid="", nick="", acc=None, sure=True):
        app.login_finish(site, {"fields": fields, "sure": sure,
                                "user": {"id": uid, "account": nick, "name": ""}}, acc)
        assert app.login["state"] == "ok", app.login
        return app.login
    # a new one; the same user again: the same account, with the new cookie
    a = finish("twitter", {"auth_token": "t1", "username": "One"}, "1", "One")
    assert not a["other"] and not a["nick"] and a["name"] == "@One"
    b = finish("twitter", {"auth_token": "t2", "username": "one_renamed"}, "1", "one_renamed")
    assert b["acc"] == a["acc"] and [x["fields"] for x in accounts()] == [
        {"auth_token": "t2", "username": "one_renamed"}]
    assert app.public_settings()["accounts"][0]["login"]["ok"] is True  # the page said so
    # the nick unknown this time: the one it has stays
    finish("twitter", {"auth_token": "t3", "username": "id:1"}, "1", acc=a["acc"], sure=False)
    assert accounts()[0]["fields"] == {"auth_token": "t3", "username": "one_renamed"}
    assert app.public_settings()["accounts"][0]["login"] is None  # not checked
    # its row was asked for, but somebody else logged in: a new account
    c = finish("twitter", {"auth_token": "t4", "username": "two"}, "2", "two", acc=a["acc"])
    assert c["other"] and c["acc"] != a["acc"] and accounts()[0]["fields"]["auth_token"] == "t3"
    # typed in by hand, and the window can't tell the nick: its row it is
    r = app.api_accounts({"action": "add", "site": "twitter",
                          "fields": {"username": "three", "auth_token": "old"}})
    three = r["settings"]["accounts"][-1]["id"]
    d = finish("twitter", {"auth_token": "t5", "username": "id:3"}, "3", acc=three)
    assert d["acc"] == three and not d["other"] and d["name"] == "@three"
    # typed in by hand (only the nick is known): found by the nick
    r = app.api_accounts({"action": "add", "site": "instagram",
                          "fields": {"username": "Hand", "sessionid": "s1"}})
    hand = r["settings"]["accounts"][-1]["id"]
    assert finish("instagram", {"sessionid": "s2", "username": "hand"}, "5", "hand")["acc"] == hand
    # a site with no nicks: the row it was asked for; without a row, a new one
    p1 = finish("patreon", {"cookie": "c1"}, "10")
    assert p1["name"] == "id 10" and not p1["nick"]
    p2 = finish("patreon", {"cookie": "c2"}, "11", "vanity")
    assert p2["acc"] != p1["acc"] and p2["name"] == "vanity"
    app.api_accounts({"action": "update", "id": p1["acc"], "fields": {"cookie": "by hand"}})
    assert "user" not in next(x for x in accounts() if x["id"] == p1["acc"])  # whose, unknown now
    assert next(x for x in app.public_settings()["accounts"] if x["id"] == p1["acc"])["name"] == "аккаунт Patreon"
    p3 = finish("patreon", {"cookie": "c3"}, "12", acc=p1["acc"])
    assert p3["acc"] == p1["acc"] and not p3["other"]
    # the page has to ask for a nick nobody could tell
    assert finish("tiktok", {"sessionid": "s"}, sure=False)["nick"]
    # an account of another site is never touched
    assert finish("fantia", {"cookie": "f"}, "10", acc=p1["acc"])["acc"] != p1["acc"]
    # no secret on the page
    text = json.dumps(app.api_state(None), ensure_ascii=False)
    assert not any(f'"{x}"' in text for x in ("t3", "t4", "s2", "c2", "c3", "by hand"))
    # the code sites say whose account it became, too
    app._pixiv_exchange = lambda code: ("tok", {"id": 5, "name": "P", "account": "p"})
    app.login_finish("pixiv", {"code": "x"})
    first = app.login
    app.login_finish("pixiv", {"code": "x"}, first["acc"])
    assert app.login["acc"] == first["acc"] and not app.login["other"]
    # a Pixiv account pasted as a token has no name: its row gets the login
    app.vault.update_settings({"accounts": [dict(a, user=None) if a["id"] == first["acc"] else a
                                            for a in accounts()]})
    app.login_finish("pixiv", {"code": "x"}, first["acc"])
    assert app.login["acc"] == first["acc"] and accounts()[-1]["user"]["name"] == "P"
    # locked meanwhile: nothing is saved, nothing crashes
    app.api_lock(None)
    app.login_finish("patreon", {"fields": {"cookie": "z"}, "sure": True, "user": {}})
    assert app.login["state"] == "error"
    app.shutdown()


@test
def login_api_checks_what_it_is_asked():
    app = new_app("jslogin")
    r = app.api_accounts({"action": "add", "site": "patreon", "fields": {"cookie": "a"}})
    acc, opened = r["settings"]["accounts"][0]["id"], []
    api = run.JsApi(app)
    api._login.open = lambda site, acc=None: opened.append((site, acc))
    for site, which in (("bluesky", None), ("nope", None), ("patreon", "zzz"), ("fantia", acc)):
        raises(ValueError, api.login, site, which)
    api.login("patreon", acc)
    api.login("pixiv")
    assert opened == [("patreon", acc), ("pixiv", None)]
    # by hand works for the cookie sites, not for those with a code
    raises(ApiError, app.api_accounts, {"action": "add", "site": "tumblr", "fields": {}})


@test
def a_login_window_brings_one_login():
    """Opened, logged in, closed by the app: the account is there once, and
    nothing of the session outlives the window."""
    app = new_app("loginwindow")
    accounts = lambda: [a["fields"] for a in app.vault.settings["accounts"]]
    over = lambda: app.login["state"] != "waiting"
    with login_windows(app) as (windows, main, opened):
        windows.open("patreon")
        win, page = opened[0], opened[0].page
        assert app.login["state"] == "waiting" and win.title == "Вход в Patreon — www.patreon.com"
        assert main.page.wiped == 1  # the last one's session is no business of this one
        # there is no address bar: the title says whose page is open now
        page.at = "https://accounts.google.com/signin"
        until(lambda: page.titles)
        assert page.titles == ["Вход в Patreon — accounts.google.com"]
        windows.open("patreon")  # the button once more: the same window, in front
        assert len(opened) == 1 and win.fronted == 1
        page.at, page.answer = "https://www.patreon.com/home", {"yes": True, "id": 7, "nick": "me"}
        page.gets(session_id="s1")
        until(over)
        assert app.login["state"] == "ok" and app.login["name"] == "me", app.login
        assert not win.open and windows.win is None and accounts() == [{"cookie": "s1"}]
        # closed by hand: no login…
        windows.open("patreon")
        opened[1].destroy()
        assert app.login["state"] == "cancelled" and len(accounts()) == 1
        # …unless it is there already, and only the page can't tell whose
        windows.open("twitter")
        page = opened[2].page
        page.at = "https://x.com/home"
        page.gets(auth_token="t", twid="u%3D42")
        until(lambda: page.asked > 1)
        opened[2].destroy()
        until(over)
        assert app.login["state"] == "ok" and accounts()[1] == {"auth_token": "t", "username": "id:42"}
        # the site's own page is down: said in words, not left in the window
        windows.open("patreon")
        opened[3].answers("https://www.patreon.com/api/badges", 503)  # a trifle on it
        assert app.login["state"] == "waiting"
        opened[3].answers("https://www.patreon.com/login?ru=1", 503)
        assert app.login["state"] == "error" and "недоступен (ошибка 503)" in app.login["msg"]
        until(lambda: not opened[3].open)
        assert app.login["state"] == "error"
        # the vault is locked under an open window: it goes, with whatever it brings
        windows.open("patreon")
        app.api_lock(None)
        opened[4].page.at, opened[4].page.answer = "https://www.patreon.com/home", {"yes": True}
        opened[4].page.gets(session_id="late")
        until(lambda: not opened[4].open)
    assert main.page.wiped > 5  # before each of the five, and after the last
    assert app.login["state"] == "idle"


@test
def a_login_window_is_no_phone():
    """2026-12-29: in a window 546 dots wide inside, TikTok's «is it really
    you» was a phone's, and the last ways to prove it were cut off with
    nothing to scroll. Its phones end at 600 dots, other sites' at 640."""
    with login_windows(new_app("loginwide")) as (windows, _, opened):
        windows.open("tiktok")
        opened[0].destroy()
    frame = 16  # of the window's width, on a screen at 100 %
    assert opened[0].place["width"] - frame >= 640, opened[0].place


@test
def a_code_is_caught_on_its_way():
    """Pixiv, DeviantArt, Tumblr: the code stands in the address the site
    sends the window to, and is seen there up to three times."""
    app, codes = new_app("logincode"), []
    app._pixiv_exchange = lambda code: codes.append(code) or ("token", {"id": 5, "name": "P", "account": "p"})
    with login_windows(app) as (windows, _, opened):
        windows.open("pixiv")
        win, back = opened[0], "https://app-api.pixiv.net/web/v1/users/auth/pixiv/callback?state=s&code=a-1"
        win.answers("https://accounts.pixiv.net/login?code=no")  # not the callback
        assert not codes and app.login["state"] == "waiting"
        win.answers("https://accounts.pixiv.net/post-redirect", 302, Location=back)
        win.events.request_sent(NS(url=back))
        win.events.request_sent(NS(url="pixiv://account/login?code=a-1&via=login"))
        until(lambda: app.login["state"] != "waiting")
        until(lambda: not win.open)
        assert app.login["state"] == "ok" and codes == ["a-1"], (app.login, codes)
        # another vault is open by now: the login isn't meant for it
        login_window.POLL = 60  # the window itself has not noticed yet
        windows.open("pixiv")
        app.api_lock(None)
        app.api_create({"password": PW2})
        opened[1].events.request_sent(NS(url="pixiv://account/login?code=a-2"))
        opened[1].destroy()
    assert codes == ["a-1"]


@test
def a_code_becomes_an_account():
    app, sent, says = new_app("codes"), [], {}
    accounts = lambda: app.vault.settings["accounts"]

    def asked(url, **kw):
        sent.append((url, kw))
        return says[urlparse(url).path.rsplit("/", 1)[-1]]

    def answer(data, status=200):
        return NS(json=lambda: data, status_code=status)

    raises(ApiError, app.login_url, "bluesky")  # a form there, no window
    with patch.multiple(oauth.requests, get=asked, post=asked):
        says["token"] = answer({"refresh_token": "r1", "access_token": "a1"})
        says["whoami"] = answer({"username": "Painter"})
        page = parse_qs(urlparse(app.login_url("deviantart")).query)
        back = {"code": "c1", "state": page["state"][0]}
        assert app.login_catch("deviantart", f"{oauth.DA_REDIRECT}?code=c1&state={back['state']}") == back
        for other in ("https://www.deviantart.com/?code=c1", oauth.DA_REDIRECT,
                      "https://evil.example/?next=" + oauth.DA_REDIRECT + "?code=c1"):
            assert app.login_catch("deviantart", other) is None, other
        # an answer to somebody else's question, a refusal: nothing is asked for
        for wrong in ({"code": "c1", "state": "x"}, {"error": "access_denied", "state": back["state"]}):
            app.login_finish("deviantart", wrong)
            assert app.login["state"] == "error" and not sent, wrong
        app.login_finish("deviantart", back)
        assert app.login["state"] == "ok" and app.login["name"] == "Painter", app.login
        # the proof that it was us who asked; and no token in an address,
        # which an error text would show
        proof = hashlib.sha256(sent[0][1]["data"]["code_verifier"].encode()).digest()
        assert page["code_challenge"] == [base64.urlsafe_b64encode(proof).rstrip(b"=").decode()]
        assert sent[0][1]["data"]["code"] == "c1" and not any("a1" in url or "r1" in url for url, _ in sent)
        # the same one again, however the name is written: no second account
        first, says["token"] = app.login["acc"], answer({"refresh_token": "r2", "access_token": "a2"})
        says["whoami"] = answer({"username": "painter"})
        app.login_finish("deviantart", back)
        assert app.login["acc"] == first and [a["fields"]["refresh_token"] for a in accounts()] == ["r2"]
        says["token"] = answer({"error_description": "The code expired"}, 400)
        app.login_finish("deviantart", back)
        assert app.login["state"] == "error" and "The code expired" in app.login["msg"]

        # Tumblr: signed questions (OAuth 1), the page's address is asked for
        class Session:
            def __init__(self, key, secret, token=None, token_secret=None):
                self.auth, self.token = NS(token_secret=token_secret), token

            def get(self, url, **kw):
                return asked(url, by=(self.token, self.auth.token_secret), **kw)

        with patch.object(oauth.gdl_oauth, "OAuth1Session", Session):
            says["request_token"] = NS(text="oops")
            assert "Tumblr не отвечает" in str(raises(ApiError, app.login_url, "tumblr"))
            says["request_token"] = NS(text="oauth_token=t0&oauth_token_secret=s0")
            says["access_token"] = NS(text="oauth_token=t1&oauth_token_secret=s1")
            says["info"] = answer({"response": {"user": {"name": "blog"}}})
            assert app.login_url("tumblr").endswith("/oauth/authorize?oauth_token=t0")
            back = app.login_catch("tumblr", oauth.TB_REDIRECT + "?oauth_token=t0&oauth_verifier=v")
            assert back == {"oauth_token": "t0", "oauth_verifier": "v"}
            app.login_finish("deviantart", {"code": "c"})  # that login is no longer under way
            assert app.login["state"] == "error"
            app.login_finish("tumblr", back)
        assert app.login["name"] == "blog" and accounts()[-1]["fields"] == {
            "access_token": "t1", "access_token_secret": "s1", "username": "blog"}, app.login
        assert [kw["by"] for _, kw in sent[-2:]] == [(None, "s0"), ("t1", "s1")]

        # Pixiv: by the window, or a code / a token pasted by hand
        assert oauth.pixiv_code("pixiv://account/login?code=a_b-1&via=login") == "a_b-1"
        for other in ("https://www.pixiv.net/?code=x", "pixiv://account/login"):
            assert oauth.pixiv_code(other) is None, other
        assert "Сначала нажми" in str(raises(ApiError, app.api_pixiv_code, {"code": "abc"}))
        app.api_pixiv_start(None)
        says["token"] = answer({"error": "invalid_grant"}, 400)
        assert "30 секунд" in str(raises(ApiError, app.api_pixiv_code, {"code": "old"}))
        says["token"] = answer({"refresh_token": "p1", "user": {"id": "9", "name": "Pen", "account": "pen"}})
        app.api_pixiv_code({"code": "https://app-api.pixiv.net/web/v1/users/auth/pixiv/callback?state=1&code=Ab-1"})
        assert sent[-1][1]["data"]["code"] == "Ab-1"
        assert accounts()[-1]["fields"]["refresh_token"] == "p1" and accounts()[-1]["user"]["name"] == "Pen"
        app.api_pixiv_code({"code": " token: p2 "})
        assert accounts()[-1]["fields"]["refresh_token"] == "p2"
    app.shutdown()


@test
def the_engine_goes_online_only_while_a_login_window_is_open():
    app = new_app("login-open")

    def opens():  # before the page asks for anything
        assert app.browser_route() == ""

    with login_windows(app, opens) as (windows, _, opened):
        assert app.browser_route() is None
        for site in ("patreon", "pixiv", "patreon"):  # one after another
            windows.open(site)
            assert app.browser_route() == "" and windows.win is opened[-1], site
            opened[-1].destroy()
            assert app.browser_route() is None and windows.win is None, site
        windows.open("patreon")
        app.vault.lock()
        assert app.browser_route() is None  # and never over a locked vault
