"""The settings: which there are, how a value must look, what the page gets
to see of them.
"""
import json
import re

from .. import cookietxt, media, sites
from ..sites import SITES
from ..vault import remote_dns
from .asks import ApiError, bad, within

THEMES = ("dark", "coal", "dusk", "jade", "mono")
VIEWS = ("gallery", "sync", "history", "accounts", "settings")
MAX_POST_FILES = 100_000


# --- how a value must look: (name, value) -> the value as it is kept. A wrong
# type saved as it is could break the app (every request -> 500)

def _limit(label, top):
    """A number the user types."""
    def check(name, value):
        if not within(value, 0, top):
            raise ApiError(f"{label}: число от 0 до {top}")
        return value
    return check


def _between(lo, hi, digits=None):
    """What a slider or the player gives, rounded."""
    def check(name, value):
        if not within(value, lo, hi):
            raise bad(name)
        return round(value, digits)
    return check


def _one_of(*values, otherwise=None):
    def check(name, value):
        if value not in values:
            raise ApiError(otherwise) if otherwise else bad(name)
        return value
    return check


def _switch(name, value):
    if not isinstance(value, bool):
        raise bad(name)
    return value


def _text(name, value):
    if not isinstance(value, str) or len(value) > 2000:
        raise bad(name)
    return value.strip()


def _proxy(name, value):
    value = _text(name, value)
    # a typo here would otherwise only show up as failed downloads
    if value and not re.fullmatch(
            r"(?i)(https?|socks4a?|socks5h?)://\S+", value):
        raise ApiError("Прокси: адрес вида http://host:port или "
                       "socks5://host:port")
    return remote_dns(value)


def _last_view(name, value):
    """{"view": a tab, "coll": a gallery choice, "sync": an open part}"""
    if not isinstance(value, dict) or value.get("view") not in VIEWS \
            or not re.fullmatch(r"[\w-]{1,40}", str(value.get("coll"))) \
            or not re.fullmatch(r"\w{0,40}", str(value.get("sync", ""))):
        raise bad(name)
    return {"view": value["view"], "coll": value["coll"],
            "sync": value.get("sync", "")}


def _site_choices(name, value):
    """{site: {"kinds": {kind: bool}, "sources": {source: bool},
    "max_post_files": int, "quality": one of the site's qualities}}"""
    if not isinstance(value, dict) or not all(map(sites.site_of, value)):
        raise bad(name)
    out = {}
    for site_id, prefs in value.items():
        if not isinstance(prefs, dict):
            raise bad(site_id)
        out[site_id] = {}
        for part in ("kinds", "sources"):
            if part not in prefs:
                continue
            known, val = getattr(sites.site_of(site_id), part), prefs[part]
            if not isinstance(val, dict) or not all(
                    k in known and isinstance(v, bool)
                    for k, v in val.items()):
                raise bad(f"{site_id}.{part}")
            out[site_id][part] = val
        if "max_post_files" in prefs:
            val = prefs["max_post_files"]
            if not isinstance(val, int) or not within(val, 0, MAX_POST_FILES):
                raise ApiError("Лимит файлов в посте: число от 0 до "
                               f"{MAX_POST_FILES}")
            out[site_id]["max_post_files"] = val
        if "quality" in prefs:
            out[site_id]["quality"] = _one_of(
                *sites.site_of(site_id).qualities)("quality", prefs["quality"])
    return out


# what /api/settings may change
CHECKS = {
    "autolock_min": _limit("Автоблокировка, мин", 24 * 60),
    "max_video_mb": _limit("Лимит размера видео, МБ", 1_000_000),
    "min_free_gb": _limit("Запас места на диске, ГБ", 100_000),
    "auto_sync_hours": _limit("Автоскачивание, ч", 24 * 30),
    "proxy": _proxy, "export_dir": _text, "backup_dir": _text,
    **dict.fromkeys(("export_gif", "backup_auto", "panic_minimize",
                     "lock_away", "group_albums", "hover_play", "video_muted",
                     "shelf", "backdrop_plates"), _switch),
    "theme": _one_of(*THEMES, otherwise="Нет такой темы"),
    "lang": _one_of("ru", "en"),
    # the player: its own 0…1, and the speeds it offers
    "video_volume": _between(0, 1, 3), "video_rate": _between(.25, 2, 2),
    # the gallery's tiles: squares, or whole pictures in rows; how big (px)
    "tile_view": _one_of("squares", "whole"), "tile_size": _between(100, 440),
    "sync_view": _one_of("side", "list"),
    # one's own background: how much of it is seen, and which part (%)
    **dict.fromkeys(("backdrop_seen", "backdrop_at"), _between(0, 100)),
    "last_view": _last_view, "sites": _site_choices,
}


def _looser(old, new):
    """Has a limit been raised, or taken away?"""
    return new is not None and bool(old) and (not new or new > old)


class Settings:
    """Settings out to the page and back."""

    def api_settings(self, body):
        # check everything first: nothing is saved if one value is wrong
        patch = {name: CHECKS[name](name, value)
                 for name, value in body.items() if name in CHECKS}
        if "theme" in patch:
            self.vault.set_ui_theme(patch["theme"])
        if "lang" in patch:
            self.vault.set_ui_lang(patch.pop("lang"))
        # a limit got looser (or removed): what it skipped can sit anywhere in
        # the history, so the next run walks all of it instead of stopping
        # at the first block of known files
        s = self.vault.settings
        relaxed = {site for site, prefs in (patch.get("sites") or {}).items()
                   if _looser(s["sites"][site].get("max_post_files"),
                              prefs.get("max_post_files"))}
        # a number is saved while it is typed: «50» may stand there for a
        # moment on the way to «500». What counts is the limit videos were
        # skipped for: the last run's, or the one this vault was opened with
        if "max_video_mb" in patch:
            if self.syncer.video_ran is None:
                self.syncer.video_ran = s["max_video_mb"]
            if _looser(self.syncer.video_ran, patch["max_video_mb"]):
                self.syncer.video_ran = patch["max_video_mb"]
                relaxed |= {site.id for site in [*SITES.values(), sites.OTHER]
                            if "video" in site.kinds}
        # and videos that were over it may be under it at a lower quality
        relaxed |= {site for site, prefs in (patch.get("sites") or {}).items()
                    if s["max_video_mb"] and "quality" in prefs
                    and _looser(prefs["quality"], s["sites"][site]["quality"])}
        self.vault.update_settings(patch)
        for site in relaxed:
            self.vault.reset_synced(site)
        return {"ok": True, "settings": self.public_settings(),
                "full_next": bool(relaxed)}

    def public_settings(self):
        """Settings for the page: secrets never leave, only "is it set"."""
        s = json.loads(json.dumps({name: value for name, value
                                   in self.vault.settings.items()
                                   if name != "accounts"}))
        s["accounts"] = self._public_accounts()
        for site in SITES.values():
            s["sites"][site.id].update(sites.shared(self.vault.settings, site))
        for a in s.get("authors") or []:  # «Авторы целиком»: how it went
            a["run"] = self.vault.author_run(f"{a['site']}:{a['id']}")
        s["backdrop_video"] = self._backdrop_video()
        s["theme"] = self.vault.ui_theme()  # one theme for every vault
        s["lang"] = self.vault.ui_lang()    # and one language
        s["ffmpeg"] = bool(media.ffmpeg())
        return s

    def _public_accounts(self):
        accounts = [self._public_account(SITES[acc["site"]], acc)
                    for acc in self.vault.settings["accounts"]
                    if acc["site"] in SITES]
        # accounts that would read the same (two YouTube logins have no
        # nick to show) get a number, until the user names them
        seen = {}
        for acc in accounts:
            n = seen[acc["site"], acc["name"]] = seen.get(
                (acc["site"], acc["name"]), 0) + 1
            if n > 1:
                acc["name"] += f" {n}"
        return accounts

    def _public_account(self, site, acc):
        fields, has = {}, {}
        for key, _, secret, _ in site.fields:
            val = acc["fields"].get(key) or ""
            if secret:
                has[key] = bool(val)
            else:
                fields[key] = val
        if has.get("cookies"):
            has["cookies_count"] = len(
                cookietxt.unpack(acc["fields"]["cookies"]))
        take = sites.chosen(self.vault.settings, acc)
        name = site.shown_name(acc)
        problem = site.problem(acc) or next(filter(None, (
            site.problem(acc, source)
            for source, on in take["sources"].items() if on)), "")
        return {"id": acc["id"], "site": site.id, "on": acc.get("on", True),
                **take,
                "own": [p for p in take if p in acc],  # not the site's choice
                "name": name, "nameless": name == site.nameless,
                "label": acc.get("label") or "",
                "problem": problem, "fields": fields, "has": has,
                # its playlists; None: nobody has asked for them yet
                "lists": acc.get("lists") and [
                    {"id": one["id"], "title": one["title"],
                     "on": bool(one.get("on"))} for one in acc["lists"]],
                "login": self.vault.login_state(acc["id"])}
