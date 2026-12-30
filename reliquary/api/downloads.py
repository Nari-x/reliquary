"""Starting a download: the sites, whole authors, pasted links, files from
the computer. The work itself is fetch.py's.
"""
import os
import re

from .. import sites
from ..sites import SITES
from .asks import ApiError, bad, inside, whole

RUNNING = "Уже идёт скачивание"


def _words(text, most):
    """What was pasted: one link a line, or several with spaces or commas
    between them."""
    if not isinstance(text, str) or len(text) > most:
        raise bad("text")
    return [w for w in re.split(r"[\s,]+", text) if w]


def _listed(authors, site, author):
    return any(a["site"] == site and a["id"].lower() == author.lower()
               for a in authors)


class Downloads:
    """Everything that starts self.syncer."""

    def _download(self, what, *how, refused=RUNNING, **more):
        """Syncer.start(…), when nothing else is at work."""
        if self.syncer.state.running:
            raise ApiError(RUNNING)
        with self._alone():
            if not self.syncer.start(what, *how, **more):
                raise ApiError(refused)
        return {"ok": True}

    def api_sync(self, body):
        if body.get("counted"):
            # what the last «Посчитать объём» found, without a new walk
            return self._download(None, counted=True, refused=(
                "Подсчёт устарел — посчитай заново или просто скачай новое"))
        return self._download(
            [s for s in body.get("sites", []) if s in SITES or s == "authors"],
            bool(body.get("full")), bool(body.get("dry")))

    def api_sync_stop(self, _):
        self.syncer.stop()
        return {"ok": True}

    def api_login_check(self, body):
        """«Проверить вход»: the account's first source up to its first
        file, nothing downloaded; the verdict goes to the account."""
        acc = next((a for a in self.vault.settings["accounts"]
                    if a["id"] == body.get("id")), None)
        if acc is None or acc["site"] not in SITES:
            raise ApiError("Нет такого аккаунта", 404)
        return self._download([], job={"check": acc["id"]})

    # --- links ---------------------------------------------------------------

    def api_link_info(self, body):
        """What pasted links are, as the user types (no network): the page
        says «подходит» / «один пост» / «не поддерживается» under the box."""
        words = [w.rstrip(".,;)") for w in _words(body.get("text"), 200_000)]
        words = [w for w in words if "." in w and len(w) < 2000][:20]
        return {"links": [dict(sites.link_kind(w), url=w[:300])
                          for w in words]}

    def api_preview(self, body):
        """«Проверить» a link: up to its first file in the download log."""
        url = body.get("url")
        if not isinstance(url, str) or not url.strip() or len(url) > 2000:
            raise ApiError("Вставь ссылку")
        url = url.strip().split()[0]
        if not re.match(r"(?i)https?://", url):
            url = "https://" + url
        return self._download([], job={"preview": url})

    def api_links(self, body):
        """Pasted links to single posts: each whole post is downloaded."""
        text = body.get("text")
        if not isinstance(text, str) or len(text) > 200_000:
            raise ApiError("Вставь ссылки на посты")
        urls = list(dict.fromkeys(
            u.rstrip(".,;)") for u in re.findall(r"https?://[^\s<>\"']+", text)))
        if not urls:
            raise ApiError("Вставь ссылки на посты")
        if len(urls) > 500:
            raise ApiError("Слишком много ссылок за раз (больше 500)")
        return dict(self._download([], job={"links": urls}), count=len(urls))

    # --- files from the computer -----------------------------------------------

    def api_import(self, body):
        """delete: remove the originals once they are in the vault."""
        paths = body.get("paths")
        if not isinstance(paths, list) or not paths or len(paths) > 10_000 \
                or not all(isinstance(p, str) and p.strip() for p in paths):
            raise ApiError("Не выбрано, что импортировать")
        paths = [os.path.abspath(p.strip().strip('"')) for p in paths]
        missing = next((p for p in paths if not os.path.exists(p)), None)
        if missing:
            raise ApiError(f"Не найдено: {missing}")
        own = [os.path.abspath(self.home), os.path.abspath(self.extra_dir)]
        if any(inside(p, d) for p in paths for d in own):
            raise ApiError("Это папка самого сейфа — оттуда импортировать нельзя")
        return self._download([], job={
            "files": paths, "delete": bool(body.get("delete")), "skip": own})

    # --- «Авторы целиком» --------------------------------------------------------

    def api_authors(self, body):
        """add (pasted links) / follow (an author from the gallery) / remove
        / toggle / rename / sync (this one alone, now)."""
        authors = [dict(a) for a in self.vault.settings.get("authors") or []]
        action, told = body.get("action"), {"added": 0, "skipped": []}
        if action == "add":
            told = self._add_authors(authors, body.get("text") or "")
        elif action == "follow":
            authors.append(self._followed(authors, body))
            told["added"] = 1
        else:
            idx = whole(body.get("index", -1), "index", -1, 10 ** 6)
            if not 0 <= idx < len(authors):
                raise ApiError("Нет такого автора")
            author = authors[idx]
            if action == "sync":
                self._download([f"author:{author['site']}:{author['id']}"])
                return {"ok": True, "settings": self.public_settings()}
            if action == "remove":
                authors.pop(idx)
            elif action == "toggle":
                author["on"] = bool(body.get("on"))
            elif action == "rename":
                label = body.get("label")
                if not isinstance(label, str):
                    raise bad("label")
                author["label"] = " ".join(label.split())[:60]
                if not author["label"]:
                    del author["label"]
            else:
                raise bad("action")
        self.vault.replace_setting("authors", authors)
        return {"ok": True, "settings": self.public_settings(), **told}

    @staticmethod
    def _add_authors(authors, text):
        words = _words(text, 50_000)[:200]
        if not words:
            raise ApiError("Вставь ссылку на профиль")
        added, skipped = 0, []
        for word in words:
            parsed = sites.parse_author(word)
            # any other site gallery-dl knows: the profile link itself
            new = {"site": parsed[0], "id": parsed[1]} if parsed else \
                sites.other_author(word)
            if not new:
                skipped.append(word[:200])
            elif not _listed(authors, new["site"], new["id"]):
                authors.append(dict(new, on=True))
                added += 1
            elif len(words) == 1:
                raise ApiError("Этот автор уже в списке")
        if skipped and not added:
            raise ApiError("Не понял ссылку. Вставь адрес профиля, "
                           "например x.com/nick, pixiv.net/users/12345 "
                           "или bsky.app/profile/name.bsky.social")
        return {"added": added, "skipped": skipped}

    @staticmethod
    def _followed(authors, body):
        """«Следить за автором» from the gallery: one of our sites' authors."""
        site, author = SITES.get(body.get("site")), body.get("id")
        author = author.strip() if isinstance(author, str) else ""
        # the id has to lead to the same author: a Pixiv file has the nick
        # in it, and an author there is a number
        if site is None or not site.author_url or not 0 < len(author) <= 300 \
                or site.author_id(site.author_url.format(id=author)) != author:
            raise ApiError("Этого автора так не добавить — вставь ссылку "
                           "на его профиль")
        if _listed(authors, site.id, author):
            raise ApiError("Этот автор уже в списке")
        return {"site": site.id, "id": author, "on": True}
