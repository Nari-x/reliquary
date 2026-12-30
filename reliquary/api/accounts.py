"""The list of accounts, and whose a login from the window is."""
import json
import secrets

from .. import sites
from ..sites import SITES
from .asks import ApiError, bad

MAX_FIELD = 4000
MAX_COOKIES = 200_000  # a whole cookies.txt


def _check_fields(site, fields, partial):
    """Account form values: known keys, strings, sane length. partial: an
    edit, where an empty secret means "keep the saved one"."""
    if not isinstance(fields, dict):
        raise bad("fields")
    out = {}
    for key, label, secret, _ in site.fields:
        val = fields.get(key)
        if val is None:
            continue
        if not isinstance(val, str) or len(val) > (
                MAX_COOKIES if secret == "text" else MAX_FIELD):
            raise bad(label)
        val = val.strip()
        if key == site.user_field:
            val = val.lstrip("@")
        if partial and secret and not val:
            continue
        out[key] = val
    return out


def _with(acc, new):
    """An account's fields after a change. A site may ask for others than it
    did when the account was made: those it no longer asks for go."""
    return {key: value for key, value in {**acc["fields"], **new}.items()
            if key in {field[0] for field in SITES[acc["site"]].fields}}


def _switch_site(accounts, on):
    """All of a site's accounts at once. Switched on again, those come back
    that went off this way; when there are none, all of them."""
    if not accounts or not isinstance(on, bool):
        raise bad("site")
    if on == any(a.get("on", True) for a in accounts):
        return
    if not on:
        for acc in accounts:
            acc["paused"], acc["on"] = acc.get("on", True), False
        return
    for acc in [a for a in accounts if a.pop("paused", False)] or accounts:
        acc["on"] = True


def _playlist(acc, body):
    one = next((one for one in acc.get("lists") or ()
                if one["id"] == body.get("list")), None)
    if one is None:
        raise ApiError("Нет такого плейлиста", 404)
    return one


class Accounts:
    """Logins of the sites, any number for each."""

    def api_accounts(self, body):
        """add / update / remove / rename / toggle: every switched-on account
        is downloaded; site: all of a site's are switched at once. source /
        kind: the account's own choice, apart from the site's (that one is a
        setting); same: back to the site's. list: one of its playlists is
        taken with every run, or not; sync: that one alone, now."""
        accounts = json.loads(json.dumps(self.vault.settings["accounts"]))
        action, patch = body.get("action"), None
        if action == "add":
            accounts.append(self._new_account(body, accounts))
        elif action == "site":
            _switch_site([a for a in accounts
                          if a["site"] == body.get("site")], body.get("on"))
        else:
            acc = next((a for a in accounts if a["id"] == body.get("id")),
                       None)
            if acc is None:
                raise ApiError("Нет такого аккаунта", 404)
            if action == "remove":
                accounts.remove(acc)
            else:
                patch = self._change_account(acc, SITES[acc["site"]], body)
        # a list is replaced whole by the settings merge
        self.vault.update_settings({"accounts": accounts, **(patch or {})})
        if action == "sync":
            self._download([f"list:{body['id']}:{body['list']}"])
        return {"ok": True, "settings": self.public_settings()}

    def _new_account(self, body, accounts):
        site = SITES.get(body.get("site"))
        if site is None:
            raise ApiError("Нет такого сайта")
        if site.login == "window":
            raise ApiError(f"В {site.title} входят кнопкой «Войти»")
        fields = _check_fields(site, body.get("fields"), partial=False)
        user = fields.get(site.user_field, "").lower()
        if user and any(a["site"] == site.id and (a["fields"].get(
                site.user_field) or "").lower() == user for a in accounts):
            raise ApiError("Такой аккаунт уже есть — измени его")
        acc = {"id": secrets.token_hex(4), "site": site.id, "on": True,
               "fields": fields}
        missing = site.problem(acc)
        if missing:
            raise ApiError(missing[:1].upper() + missing[1:])
        return acc

    def _change_account(self, acc, site, body):
        """-> what else of the settings changes with it"""
        action = body.get("action")
        if action == "update":
            new = _check_fields(site, body.get("fields"), partial=True)
            if site.login == "both" and any(
                    secret and new.get(key) not in (
                        None, acc["fields"].get(key))
                    for key, _, secret, _ in site.fields):
                acc.pop("user", None)  # another login: whose, unknown
            acc["fields"] = _with(acc, new)
            if new:
                self.vault.forget_login(acc["id"])
        elif action == "rename":
            # the user's own name for the account, shown instead of the
            # nick (two YouTube logins look the same otherwise)
            label = body.get("label")
            if not isinstance(label, str):
                raise bad("label")
            acc["label"] = label.strip()[:60]
        elif action == "toggle":
            acc["on"] = bool(body.get("on"))
            acc.pop("paused", None)
        elif action in ("source", "kind"):
            return self._own_choice(acc, site, action, body)
        elif action == "same":
            acc.pop("sources", None)
            acc.pop("kinds", None)
        elif action in ("list", "sync"):
            one = _playlist(acc, body)
            if one.get("coll") not in self.vault.collections():
                one.pop("coll", None)  # it was deleted: now it may come anew
            if action == "list":
                if not isinstance(body.get("on"), bool):
                    raise bad("on")
                one["on"] = body["on"]
        else:
            raise ApiError("Неизвестное действие")
        return None

    def _own_choice(self, acc, site, what, body):
        """One source or kind of files, for this account alone."""
        part, common = what + "s", sites.shared(self.vault.settings, site)
        mine = sites.chosen(self.vault.settings, acc)[part]
        if body.get(what) not in mine or not isinstance(body.get("on"), bool):
            raise bad(what)
        mine[body[what]] = body["on"]
        if mine == common[part]:  # nothing of its own any more
            acc.pop(part, None)
        else:
            acc[part] = mine
        # the site's choice is written down too: without it unlock() takes
        # the account's for one made before there was a common
        return {"sites": {site.id: {"sources": common["sources"]}}}

    def _save_login(self, site, fields, same, user=None, meant=None):
        """A login from the window adds an account, or updates the one of
        the same user (same(account) is true), or the one it was asked for
        (meant), when nobody knows whose that one is. -> its id"""
        accounts = json.loads(json.dumps(self.vault.settings["accounts"]))
        mine = [a for a in accounts if a["site"] == site]
        acc = next((a for a in mine if same(a)), None) or next(
            (a for a in mine if a["id"] == meant
             and not (a.get("user") or {}).get("id")
             and not a["fields"].get(SITES[site].user_field)), None)
        if acc is None:
            acc = {"id": secrets.token_hex(4), "site": site, "on": True,
                   "fields": {}}
            accounts.append(acc)
        acc["fields"] = _with(acc, fields)
        if user:
            acc["user"] = user
        self.vault.update_settings({"accounts": accounts})
        self.vault.forget_login(acc["id"])
        return acc["id"]

    def _save_taken(self, site, caught, meant):
        """A cookie login (logins.py). meant: the account the login was for,
        when it was asked for from its row. -> (account id, False when
        somebody else logged in there: then that one stays as it is)"""
        field = SITES[site].user_field
        fields, user = caught["fields"], caught.get("user") or {}
        nick, uid = fields.get(field) or "", user.get("id") or ""

        def same(acc):
            """Is it this user's account? None: it can't be told."""
            old = str((acc.get("user") or {}).get("id") or "")
            if uid and old:
                return uid == old
            mine = acc["fields"].get(field) or ""
            if nick and mine and "id:" not in (nick[:3], mine[:3]):
                return nick.lower() == mine.lower()
            return None
        target = next((a for a in self.vault.settings["accounts"]
                       if a["id"] == meant and a["site"] == site), None)
        hit = target is not None and same(target) is not False
        if hit and nick.startswith("id:") and target["fields"].get(field):
            # no nick this time: the one it has is better than a number
            fields = {k: v for k, v in fields.items() if k != field}
        return self._save_login(
            site, fields, (lambda a: a["id"] == meant) if hit else same,
            user), hit or target is None

    def _save_pixiv(self, token, user, meant=None):
        uid = (user or {}).get("id")
        return self._save_login(
            "pixiv", {"refresh_token": token},
            lambda a: uid and (a.get("user") or {}).get("id") == uid, user,
            meant)
