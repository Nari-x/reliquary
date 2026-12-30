"""Logins through the app's window (login_window.py): the page it opens, and
what comes back turned into an account. Pixiv, DeviantArt and Tumblr give a
code in the address, which is exchanged for a token here; the other sites a
cookie (logins.py).
"""
import base64
import contextlib
import hashlib
import re
import secrets
import webbrowser
from urllib.parse import parse_qs, urlencode, urlparse

import requests
from gallery_dl import oauth as gdl_oauth
from gallery_dl.extractor.deviantart import DeviantartOAuthAPI
from gallery_dl.extractor.tumblr import TumblrAPI

from ..logins import LOGINS
from ..sites import SITES
from .asks import ApiError

PIXIV_CLIENT_ID = "MOBrBDS8blbauoSck0ZfDbtuzpyT"
PIXIV_CLIENT_SECRET = "lsACyCD94FhDUtGTXi3QzcFE2uU1hqtDaKeqrdwj"
PIXIV_LOGIN_URL = "https://app-api.pixiv.net/web/v1/login"
# gallery-dl's own app ids and the callback addresses they are registered with
DA_CLIENT_ID = DeviantartOAuthAPI.CLIENT_ID
DA_CLIENT_SECRET = DeviantartOAuthAPI.CLIENT_SECRET
DA_REDIRECT = "https://mikf.github.io/gallery-dl/oauth-redirect.html"
TB_REDIRECT = "http://localhost:6414/"


def pixiv_code(url):
    """OAuth code from the login callback or the final pixiv:// redirect."""
    if not (url.startswith("pixiv://") or "/auth/pixiv/callback" in url):
        return None
    m = re.search(r"[?&]code=([\w-]+)", url)
    return m.group(1) if m else None


def _challenge(verifier):
    """OAuth PKCE S256 code challenge."""
    return base64.urlsafe_b64encode(
        hashlib.sha256(verifier.encode()).digest()).rstrip(b"=").decode()


class OAuth:
    """The login window's page, and what it brought."""

    def login_url(self, site):
        """The page the login window opens; remembers what the code
        exchange will need."""
        if site == "pixiv":
            return self.pixiv_login_url()
        if site == "deviantart":
            verifier, state = secrets.token_urlsafe(32), secrets.token_hex(8)
            self._oauth = {"site": site, "verifier": verifier, "state": state}
            return "https://www.deviantart.com/oauth2/authorize?" + urlencode({
                "client_id": DA_CLIENT_ID, "response_type": "code",
                "state": state, "redirect_uri": DA_REDIRECT,
                "scope": "browse user.manage", "code_challenge_method": "S256",
                "code_challenge": _challenge(verifier)})
        if site == "tumblr":
            session = gdl_oauth.OAuth1Session(TumblrAPI.API_KEY,
                                              TumblrAPI.API_SECRET)
            try:
                resp = session.get("https://www.tumblr.com/oauth/request_token",
                                   params={"oauth_callback": TB_REDIRECT},
                                   proxies=self._proxies(), timeout=30)
                data = parse_qs(resp.text)
                token = data["oauth_token"][0]
                session.auth.token_secret = data["oauth_token_secret"][0]
            except Exception:
                raise ApiError("Tumblr не отвечает, попробуй позже") from None
            self._oauth = {"site": site, "session": session}
            return f"https://www.tumblr.com/oauth/authorize?oauth_token={token}"
        raise ApiError("Для этого сайта вход через окно не нужен")

    def pixiv_login_url(self):
        verifier = secrets.token_urlsafe(32)
        self.pixiv_verifier = verifier
        return (f"{PIXIV_LOGIN_URL}?client=pixiv-android"
                f"&code_challenge_method=S256"
                f"&code_challenge={_challenge(verifier)}")

    def login_catch(self, site, url):
        """The callback with the code, among the window's redirects?"""
        if site in LOGINS:  # nothing in the address: a cookie (logins.py)
            return None
        if site == "pixiv":
            code = pixiv_code(url)
            return {"code": code} if code else None
        prefix = {"deviantart": DA_REDIRECT, "tumblr": TB_REDIRECT}[site]
        if not url.startswith(prefix):
            return None
        q = {k: v[0] for k, v in parse_qs(urlparse(url).query).items()}
        return q if ("code" in q or "error" in q or "oauth_verifier" in q) \
            else None

    def login_finish(self, site, caught, acc=None):
        """Code -> token -> account (or a cookie, as it is); the page polls
        self.login. acc: the account the login was asked for."""
        title = SITES[site].title
        try:
            if site in LOGINS:
                self.login = self._finish_taken(site, caught, acc)
                return
            name, acc_id = getattr(self, f"_finish_{site}")(caught, acc)
            self.login = {"site": site, "state": "ok", "acc": acc_id,
                          "name": name, "other": bool(acc) and acc != acc_id}
        except ApiError as exc:
            self.login = {"site": site, "state": "error", "msg": str(exc)}
        except Exception as exc:
            self.login = {"site": site, "state": "error",
                          "msg": f"{title}: {exc}"}

    def _finish_taken(self, site, caught, meant):
        acc_id, expected = self._save_taken(site, caught, meant)
        acc = next(a for a in self.vault.settings["accounts"]
                   if a["id"] == acc_id)
        if caught.get("sure"):  # the site itself said who is logged in
            self.vault.set_login(acc_id, True)
        name, field = SITES[site].shown_name(acc), SITES[site].user_field
        if SITES[site].engine == "ytdl":
            # the check tells the name, too (Syncer._login_works); while
            # something else is at work, the next run does
            with contextlib.suppress(ApiError):
                self._download([], job={"check": acc_id})
        return {"site": site, "state": "ok", "acc": acc_id,
                "name": "" if name == SITES[site].nameless else name,
                # somebody else's login came instead of the account's own
                "other": not expected,
                # the sources need the nick, and the page didn't tell it
                "nick": bool(field) and not acc["fields"].get(field)}

    def _finish_pixiv(self, caught, meant):
        try:
            token, user = self._pixiv_exchange(caught["code"])
        except ApiError:
            raise ApiError("Pixiv не выдал токен, попробуй ещё раз") from None
        return user.get("name"), self._save_pixiv(token, user, meant)

    def _finish_deviantart(self, caught, meant):
        flow = self._oauth or {}
        if flow.get("site") != "deviantart" or "code" not in caught \
                or caught.get("state") != flow.get("state"):
            raise ApiError("DeviantArt не дал доступ — попробуй ещё раз")
        resp = requests.post(
            "https://www.deviantart.com/oauth2/token",
            data={"grant_type": "authorization_code", "code": caught["code"],
                  "redirect_uri": DA_REDIRECT,
                  "code_verifier": flow["verifier"]},
            auth=(DA_CLIENT_ID, DA_CLIENT_SECRET), proxies=self._proxies(),
            timeout=30)
        data = resp.json()
        if "refresh_token" not in data:
            raise ApiError("DeviantArt не выдал токен: "
                           f"{data.get('error_description') or resp.status_code}")
        # the token in a header, not in the address: an error text quotes
        # the address, and it would end up on the screen
        me = requests.get(
            "https://www.deviantart.com/api/v1/oauth2/user/whoami",
            headers={"Authorization": f"Bearer {data['access_token']}"},
            proxies=self._proxies(), timeout=30).json()
        return self._save_named("deviantart", me.get("username") or "", {
            "refresh_token": data["refresh_token"]}, meant)

    def _finish_tumblr(self, caught, meant):
        flow = self._oauth or {}
        if flow.get("site") != "tumblr" or "oauth_verifier" not in caught:
            raise ApiError("Tumblr не дал доступ — попробуй ещё раз")
        session = flow["session"]
        resp = session.get("https://www.tumblr.com/oauth/access_token",
                           params=caught, proxies=self._proxies(), timeout=30)
        data = {k: v[0] for k, v in parse_qs(resp.text).items()}
        if "oauth_token" not in data:
            raise ApiError("Tumblr не выдал токен, попробуй ещё раз")
        me = gdl_oauth.OAuth1Session(
            TumblrAPI.API_KEY, TumblrAPI.API_SECRET, data["oauth_token"],
            data["oauth_token_secret"]).get(
            "https://api.tumblr.com/v2/user/info", proxies=self._proxies(),
            timeout=30).json()
        name = ((me.get("response") or {}).get("user") or {}).get("name", "")
        return self._save_named("tumblr", name, {
            "access_token": data["oauth_token"],
            "access_token_secret": data["oauth_token_secret"]}, meant)

    def _save_named(self, site, name, fields, meant):
        """The site told the user's name -> (it, the account's id)"""
        return name, self._save_login(
            site, dict(fields, username=name),
            lambda a: (a["fields"].get("username") or "").lower()
            == name.lower(), meant=meant)

    def api_pixiv_start(self, _):
        url = self.pixiv_login_url()
        webbrowser.open(url)
        return {"ok": True, "url": url}

    def api_pixiv_code(self, body):
        raw = (body.get("code") or "").strip()
        if raw.startswith("token:"):
            token, user = raw[6:].strip(), None
        else:
            m = re.search(r"code=([\w-]+)", raw)
            code = m.group(1) if m else raw
            if not code or not self.pixiv_verifier:
                raise ApiError("Сначала нажми «Открыть вход в Pixiv»")
            token, user = self._pixiv_exchange(code)
        self._save_pixiv(token, user)
        return {"ok": True, "settings": self.public_settings()}

    def _pixiv_exchange(self, code):
        resp = requests.post(
            "https://oauth.secure.pixiv.net/auth/token",
            headers={"User-Agent":
                     "PixivAndroidApp/5.0.234 (Android 11; Pixel 5)"},
            data={"client_id": PIXIV_CLIENT_ID,
                  "client_secret": PIXIV_CLIENT_SECRET,
                  "code": code, "code_verifier": self.pixiv_verifier,
                  "grant_type": "authorization_code",
                  "include_policy": "true",
                  "redirect_uri": "https://app-api.pixiv.net/web/v1/users/"
                                  "auth/pixiv/callback"},
            proxies=self._proxies(), timeout=30)
        data = resp.json()
        if "refresh_token" not in data:
            raise ApiError("Pixiv не принял код — он живёт ~30 секунд, "
                           "попробуй ещё раз быстрее")
        user = data.get("user") or {}
        return data["refresh_token"], {"id": user.get("id"),
                                       "name": user.get("name"),
                                       "account": user.get("account")}
