"""Logins by cookie: what the app takes out of a site's login window.

Pixiv, DeviantArt and Tumblr hand out a code of their own for programs
(server.py). The other sites don't: there a download needs the cookie the
site gave the browser, and it used to be copied out of F12 by hand. Here the
user logs in on the site's own page, in a window of the app
(login_window.py), and the app takes that same one value. YouTube and TikTok
know a login by several of their cookies: from them it is all of the site's,
as a browser's cookies.txt has them.

About once a second the window's cookies *for that one site* are looked at.
Once the login cookie is there, the page itself is asked who is logged in
(the request the site's own page makes, from the same browser), for the
account's name and as the proof that it worked. Then the window closes and
its data is wiped. The password is never looked at: it goes from the site's
form to the site.

Nothing here knows about windows: the "view" is login_window.View, or the
tests' stand-in, with url(), cookies(url) and ask(script).
"""
import re
from collections import namedtuple
from urllib.parse import unquote, urlparse

from . import cookietxt

Cookie = namedtuple("Cookie",
                    "name value domain path expires secure http_only",
                    defaults=("", "/", 0, True, False))
PATIENCE = 12  # s: the login is there, but the page can't say whose it is
NICK = re.compile(r"[\w.\-]{1,60}")


def _text(value, limit=100):
    """Something the page said -> a short line of text."""
    if isinstance(value, bool) or not isinstance(value, (str, int)):
        return ""
    return re.sub(r"[\x00-\x1f\x7f\u200e\u200f\u202a-\u202e]", "",
                  str(value)).strip()[:limit]


class Login:
    page = ""      # what the window opens
    home = ""      # the address whose cookies are read
    host = ""      # where the page can be asked: this domain only
    cookie = ""    # the login cookie
    field = ""     # the account's field it goes to
    nick = ""      # the account's field for the nick ("" = the site needs none)
    # guests have a cookie with the same name (Fantia, Fanbox): it means a
    # login only when the page says so
    guests = False
    again = 0      # s between questions while the page says "a guest"
    # JS, run in the page: -> {yes, id, nick, name}, or null: can't tell yet
    question = ""

    def value(self, jar):
        """The login's value among the cookies ({name: Cookie}), or None."""
        got = jar.get(self.cookie)
        return got.value if got and got.value else None

    def sure(self, value):
        """Only somebody logged in has such a value."""
        return not self.guests

    def user_id(self, jar):
        return ""

    def taken(self, jar, answer):
        """-> {"fields": …, "user": {"id", "account", "name"}, "sure": the
        page itself said it is logged in} or None."""
        value = self.value(jar)
        if not value:
            return None
        nick = _text(answer.get("nick")).lstrip("@")
        nick = nick if NICK.fullmatch(nick) else ""
        uid = _text(answer.get("id")) or self.user_id(jar)
        fields = {self.field: value}
        if self.nick and (nick or self.unnamed(uid)):
            fields[self.nick] = nick or self.unnamed(uid)
        return {"fields": fields, "sure": bool(answer.get("yes")), "user": {
            "id": uid, "account": nick, "name": _text(answer.get("name"))}}

    def unnamed(self, uid):
        """What works in place of a nick nobody could tell."""
        return ""


class XLogin(Login):
    page = "https://x.com/i/flow/login"
    home = "https://x.com/"
    host = "x.com"
    cookie = field = "auth_token"
    nick = "username"
    # the profile link in the menu, or the one user in the page's own data
    question = """(() => {
      const a = document.querySelector('a[data-testid="AppTabBar_Profile_Link"]');
      if (a) return {yes: true, nick: a.getAttribute("href").split("/").pop()};
      const s = [...document.scripts].map(x => x.textContent).find(x => x.includes("__INITIAL_STATE__")) || "";
      const all = new Set([...s.matchAll(/"screen_name":"(\\w{1,15})"/g)].map(m => m[1]));
      return all.size === 1 ? {yes: true, nick: [...all][0]} : null;
    })()"""

    def user_id(self, jar):  # twid = u%3D<id>
        m = re.fullmatch(r'"?u=(\d+)"?', unquote(
            jar["twid"].value)) if "twid" in jar else None
        return m.group(1) if m else ""

    def unnamed(self, uid):
        return f"id:{uid}" if uid else ""  # gallery-dl takes it as a nick


class InstagramLogin(Login):
    page = "https://www.instagram.com/accounts/login/"
    home = "https://www.instagram.com/"
    host = "instagram.com"
    cookie = field = "sessionid"
    nick = "username"
    question = """(async () => {
      const id = (document.cookie.match(/(?:^|; )ds_user_id=(\\d+)/) || [])[1];
      if (!id) return null;
      const r = await fetch("/api/v1/users/" + id + "/info/", {headers: {
        "X-IG-App-ID": "936619743392459", "X-Requested-With": "XMLHttpRequest"}});
      const u = r.ok ? (await r.json()).user : null;
      return u && u.username ? {yes: true, id, nick: u.username, name: u.full_name} : null;
    })()"""

    def user_id(self, jar):
        uid = jar["ds_user_id"].value if "ds_user_id" in jar else ""
        return uid if uid.isdigit() else ""

    def unnamed(self, uid):
        return f"id:{uid}" if uid else ""


class TikTokLogin(Login):
    """The cookies as a whole: by sessionid alone, without the one that says
    which of its data centers keeps the account (tt-target-idc), TikTok knows
    nobody, and doesn't say so (see gdl/logins.py)."""
    page = "https://www.tiktok.com/login"
    home = "https://www.tiktok.com/"
    host = "tiktok.com"
    cookie, field = "sessionid", "cookies"
    nick = "username"
    question = """(async () => {
      const r = await fetch("https://www.tiktok.com/passport/web/account/info/?aid=1459", {credentials: "include"});
      const d = (await r.json()).data || {};
      if (d.username) return {yes: true, id: d.user_id_str || d.user_id, nick: d.username, name: d.screen_name};
      return d.error_code ? {yes: false} : null;
    })()"""

    def value(self, jar):
        return cookietxt.pack(jar.values(), self.host) \
            if super().value(jar) else None


class PinterestLogin(Login):
    page = "https://www.pinterest.com/login/"
    home = "https://www.pinterest.com/"
    host = "pinterest.com"
    cookie, field = "_pinterest_sess", "session"
    nick = "username"
    question = """(async () => {
      const r = await fetch("/resource/UserSettingsResource/get/?source_url=%2Fsettings%2F&data=" +
        encodeURIComponent('{"options":{},"context":{}}'), {headers: {
        "X-Requested-With": "XMLHttpRequest", "X-Pinterest-AppState": "active",
        "X-Pinterest-PWS-Handler": "www/settings.js"}});
      const j = await r.json(), c = j.client_context || {}, d = (j.resource_response || {}).data || {};
      const u = c.user && c.user.username ? c.user : d;
      if (u.username) return {yes: true, id: u.id, nick: u.username, name: u.full_name};
      return c.is_authenticated === false ? {yes: false} : null;
    })()"""

    def value(self, jar):  # a guest has the same cookie, with _auth=0
        auth = jar.get("_auth")
        return super().value(jar) if auth and auth.value == "1" else None


class FanboxLogin(Login):
    page = "https://www.fanbox.cc/login"
    home = "https://www.fanbox.cc/"
    host = "fanbox.cc"
    cookie, field = "FANBOXSESSID", "cookie"
    guests = True
    question = """(() => {
      const m = document.querySelector("#metadata");
      if (!m) return null;
      const u = (JSON.parse(m.content).context || {}).user || {};
      return u.userId ? {yes: true, id: u.userId, nick: u.creatorId, name: u.name} : {yes: false};
    })()"""

    def sure(self, value):  # like Pixiv's: <user id>_<secret>, a guest's has no id
        return bool(re.match(r"\d+_", value))

    def user_id(self, jar):
        m = re.match(r"(\d+)_", self.value(jar) or "")
        return m.group(1) if m else ""


class FantiaLogin(Login):
    page = "https://fantia.jp/sessions/signin"
    home = "https://fantia.jp/"
    host = "fantia.jp"
    cookie, field = "_session_id", "cookie"
    guests = True
    again = 5
    question = """(async () => {
      const r = await fetch("/api/v1/me", {headers: {"X-Requested-With": "XMLHttpRequest"}});
      if (r.status === 401) return {yes: false};
      const j = r.ok ? await r.json() : null, u = j && (j.current_user || j.user || j);
      return u && u.id ? {yes: true, id: u.id, name: u.name} : null;
    })()"""


class PatreonLogin(Login):
    page = "https://www.patreon.com/login"
    home = "https://www.patreon.com/"
    host = "patreon.com"
    cookie, field = "session_id", "cookie"
    again = 3
    question = """(async () => {
      const r = await fetch("/api/current_user?include=[]&json-api-version=1.0");
      if (r.status === 401) return {yes: false};
      const d = r.ok ? (await r.json()).data : null, a = (d && d.attributes) || {};
      return d && d.id ? {yes: true, id: d.id, nick: a.vanity, name: a.full_name} : null;
    })()"""


class FanslyLogin(Login):
    """The login is not a cookie here: the page keeps it in its storage."""
    page = "https://fansly.com/"
    home = "https://fansly.com/"
    host = "fansly.com"
    field = "token"
    guests = True
    question = """(async () => {
      let s = null;
      try { s = JSON.parse(localStorage.getItem("session_active_session")); } catch (e) {}
      if (!s || !s.token) return {yes: false};
      let u = {};
      try {
        const r = await fetch("https://apiv3.fansly.com/api/v1/account/me?ngsw-bypass=true",
          {headers: {authorization: s.token}});
        u = ((await r.json()).response || {}).account || {};
      } catch (e) {}
      return {yes: true, value: s.token, id: u.id || s.accountId, nick: u.username, name: u.displayName};
    })()"""

    def value(self, jar):
        return jar["token"].value if "token" in jar else ""

    def taken(self, jar, answer):
        token = _text(answer.get("value"), 500)
        return super().taken({"token": Cookie("token", token)}, answer) \
            if token else None


class YouTubeLogin(Login):
    """Google's login page; YouTube's cookies as a whole. The window's
    session is never used by a browser again, which is what yt-dlp advises
    (YouTube changes the cookies of a session that stays open in one)."""
    page = ("https://accounts.google.com/ServiceLogin?service=youtube"
            "&continue=https%3A%2F%2Fwww.youtube.com%2F")
    home = "https://www.youtube.com/"
    host = "youtube.com"
    field = "cookies"
    question = """(() => window.ytcfg && ytcfg.get ? {yes: !!ytcfg.get("LOGGED_IN")} : null)()"""

    def value(self, jar):
        if "LOGIN_INFO" not in jar or not (
                "SAPISID" in jar or "__Secure-3PAPISID" in jar):
            return None
        return cookietxt.pack(jar.values(), self.host)


LOGINS = {"twitter": XLogin(), "instagram": InstagramLogin(),
          "tiktok": TikTokLogin(), "pinterest": PinterestLogin(),
          "fanbox": FanboxLogin(), "fantia": FantiaLogin(),
          "patreon": PatreonLogin(), "fansly": FanslyLogin(),
          "youtube": YouTubeLogin()}


def at_home(url, host):
    """The window shows a page of the site itself."""
    at = urlparse(url or "")
    name = (at.hostname or "").lower()
    return at.scheme == "https" and (name == host or name.endswith("." + host))


class Look:
    """One login window, looked at every second: step() -> what to save, or
    None while nobody has logged in yet."""

    def __init__(self, login):
        self.login = login
        self.last = None    # a login that is there, but the page didn't name
                            # it: closing the window now is a login too
        self.since = None   # … since when
        self.guest = None   # (value, address) the page called a guest's
        self.asked = 0

    def step(self, view, now):
        login = self.login
        jar = view.cookies(login.home)
        if jar is None:     # the window is busy or gone
            return None
        value, url = login.value(jar), view.url()
        if value is None:
            self.last = self.since = None
            return None
        if at_home(url, login.host) and not (
                self.guest == (value, url) and now - self.asked < login.again):
            self.asked, self.guest = now, None
            answer = view.ask(login.question)
            if isinstance(answer, dict) and answer.get("yes"):
                # the login itself may have changed the cookies after they
                # were read above
                return login.taken(view.cookies(login.home) or jar, answer)
            if isinstance(answer, dict):  # «a guest»: the second step of a
                self.guest = (value, url)  # login (a code from an SMS) is on
        if self.guest == (value, url) or not login.sure(value):
            self.last = self.since = None
            return None
        self.last = login.taken(jar, {})
        self.since = now if self.since is None else self.since
        return self.last if now - self.since > PATIENCE else None
