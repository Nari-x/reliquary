"""«О программе» and «Журнал соединений»: versions, updates, where the app
went, the links it opens.
"""
import os
import platform
import re
import webbrowser

import requests

from .. import __version__, loaders, media, netlog, update
from ..sites import SITES
from ..vault import Locked
from .asks import ApiError, bad

# «Поддержать» in «О программе»: (name, https address). The card stays hidden
# while every address is empty; the page may open only these (api_open)
SUPPORT = [("GitHub Sponsors", "")]


DOMAINS = [re.escape(site.domain) for site in SITES.values()]


class About:
    """The program itself, not the vault."""

    def api_about(self, _):
        from importlib.metadata import PackageNotFoundError, version

        def ver(name):
            try:
                return version(name)
            except PackageNotFoundError:
                return ""
        parts = [("gallery-dl", "скачивание с сайтов"),
                 ("yt-dlp", "скачивание с YouTube"),
                 ("cryptography", "шифрование"),
                 ("Pillow", "превью картинок"),
                 ("pywebview", "окно приложения")]
        return {"version": __version__,
                "support": [{"name": n, "url": u} for n, u in SUPPORT
                            if u.startswith("https://")],
                "data": os.path.dirname(os.path.abspath(self.home)),
                "python": platform.python_version(),
                "ffmpeg": media.ffmpeg_version(),
                "loaders": loaders.status(self.libs),
                "parts": [{"name": n, "what": w, "version": ver(n)}
                          for n, w in parts]}

    def api_loaders(self, body):
        """«Обновить загрузчики»: fresh gallery-dl / yt-dlp from PyPI, used
        from the next start; "reset": back to the built-in ones. Goes to
        the internet only on this button, through the proxy in settings."""
        if body.get("action") == "reset":
            return {"ok": True, "reset": loaders.reset(self.libs),
                    "loaders": loaders.status(self.libs)}
        if body.get("action") != "update":
            raise bad("action")
        if not self.loaders_lock.acquire(blocking=False):
            raise ApiError("Уже обновляю")
        try:
            rows = loaders.update(self.libs,
                                  self.vault.settings.get("proxy") or None)
        finally:
            self.loaders_lock.release()
        return {"ok": True, "rows": rows, "loaders": loaders.status(self.libs)}

    def api_update(self, body):
        """«Проверить обновления»: check / start / stop / state. GitHub is
        asked only here, through the proxy in settings."""
        action, up = body.get("action"), self.updater
        if action == "state":
            return {"ok": True, **up.state}
        if action == "stop":
            up.stop()
            return {"ok": True}
        if action not in ("check", "start"):
            raise bad("action")
        if up.running:
            raise ApiError("Уже обновляю")
        if action == "check":
            try:
                with requests.Session() as session:
                    up.found = update.check(session, self._proxies())
            except (requests.RequestException, ValueError, KeyError) as exc:
                raise ApiError(f"Не вышло спросить GitHub: {exc}"[:300]) from exc
            return {"ok": True, **up.found}
        found = up.found
        if not found or not found["newer"] or found["kind"] == "page" \
                or up.close is None:
            raise ApiError("Эту версию программа сама поставить не может — "
                           "скачай её со страницы выпуска")
        with self._alone():
            if up.running:  # the other of two clicks
                raise ApiError("Уже обновляю")
            up.start(requests.Session(), self._proxies())
        return {"ok": True}

    def api_netlog(self, _):
        """Where the app went («Журнал соединений»): since the launch,
        or since this vault was opened after another one. Names the sites in
        use, so only for an open vault."""
        if not self.vault.unlocked:
            raise Locked()
        return {"hosts": netlog.snapshot(self.vault.settings.get("proxy")),
                "since": netlog.since()}

    def api_open(self, body):
        url = body.get("url") or ""
        if not isinstance(url, str):
            raise bad("url")
        if not self._known_page(url):
            raise ApiError("Ссылка не на поддерживаемый сайт")
        webbrowser.open(url)
        return {"ok": True}

    def _known_page(self, url):
        """A page of one of the sites, of «Поддержать», of the program's
        release, the one a saved file of another site came from, or a link
        in the user's own records."""
        # nothing in it that an address can't have as it is: it goes to
        # Windows, which puts it on the browser's command line
        if not re.fullmatch(r'https?://[^\s"<>\\^`{|}]{4,2000}', url):
            return False
        files = self.vault.items() + self.vault.trash_items()  # (looked at there, too)
        if any(i["site"] == "note" and url in i["text"] for i in files):
            return True
        return url.startswith("https:") and bool(
            re.match(rf"https://([\w-]+\.)?({'|'.join(DOMAINS)})/", url)
            or url in (link for _, link in SUPPORT)
            or re.fullmatch(re.escape(update.PAGE)
                            + r"(/tag/v?[\d.]{1,30})?", url)
            or any(i["site"] == "other" and i.get("url") == url for i in files))
