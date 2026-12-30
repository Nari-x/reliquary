"""A look without downloading: does an account's login still work, and what
the app would make of a pasted link. Both walk up to the first file only.
"""
from ..sites import SITES, chosen, other_author, parse_author, site_of
from .plan import plan, plan_links, source_label
from .walk import NOT_LET_IN

KINDS = {"image": "картинка", "video": "видео", "gif": "анимация"}


class Probe:
    def _check_login(self, settings, acc_id):
        """«Проверить вход»: the account's first switched-on source; the
        verdict goes to the account."""
        say = self.state.say
        acc = next((a for a in settings.get("accounts") or []
                    if a["id"] == acc_id), None)
        site = SITES.get(acc["site"]) if acc else None
        if site is None:
            say("Проверка входа: аккаунт не найден", "error")
            return
        label = f"{site.title} · {site.shown_name(acc)}"
        self.state.source = label
        why = site.problem(acc)
        if why:
            say(f"{label}: {why}", "error")
            return
        on = [k for k, on in chosen(settings, acc)["sources"].items() if on]
        source = (on or list(site.sources))[0]
        say(f"{label}: проверяю вход («{source_label(site.id, source)}»)")
        found, walk = self._first(site, acc, source, site.url(acc, source),
                                  lambda url, kw: site.kind(kw))
        refused = walk.login_refused
        if self.state.stop:
            say(f"{label}: проверка остановлена", "warning")
        elif refused:
            self.vault.set_login(acc["id"], False, refused)
            say(f"{label}: вход устарел ({refused}) — войди заново "
                "или обнови данные входа во вкладке «Аккаунты»"
                if refused.startswith(NOT_LET_IN) else
                f"{label}: {refused}", "error")
        elif found or walk.known:
            self._login_works(acc, walk)
            if site.lists:
                self._learn_lists(acc, walk.client, label)
            say(f"{label}: вход работает" if found else
                f"{label}: вход работает, но здесь пусто", "done")
        elif walk.status:
            say(f"{label}: проверить не вышло (код {walk.status}) — "
                "подробности выше", "error")
        else:
            say(f"{label}: сайт ответил без ошибки, но ничего не "
                "нашлось — если там должно что-то быть, вход, "
                "скорее всего, устарел", "warning")

    def _preview(self, settings, url):
        """«Проверить» a link: site, author, date, text of its first file."""
        say, parsed = self.state.say, parse_author(url)
        author = {"site": parsed[0], "id": parsed[1]} if parsed else \
            other_author(url)
        # a profile is walked the way «Авторы целиком» would
        todo, problems = plan(
            dict(settings, authors=[dict(author, on=True)]), {"authors"}) \
            if author else plan_links(settings, [url])
        for line in problems:
            say(line, "error")
        if not todo:
            return
        src = todo[0]
        site, label = site_of(src["site"]), src["label"]
        self.state.source = label
        if site.engine == "ytdl":
            say(f"{label}: для YouTube проверки ссылки нет", "warning")
            return
        say(f"{label}: проверяю — до первого файла, ничего не скачиваю")
        ctx = self._ctx(src)
        found, walk = self._first(
            site, src["acc"], src["source"], src["url"],
            lambda file_url, kw: self._read(ctx, file_url, kw))
        if self.state.stop:
            say(f"{label}: проверка остановлена", "warning")
        elif found:
            say("Нашлось: " + self._told(site, *found[:2]), "done")
        elif walk.login_refused:
            say(f"{label}: сайт не пустил — нужен вход", "error")
        elif walk.status:
            say(f"{label}: проверить не вышло (код {walk.status}) — "
                "подробности выше", "error")
        else:
            say(f"{label}: файлов не нашлось", "warning")

    @staticmethod
    def _told(site, kind, meta):
        who = meta["author_name"] or meta["author"]
        text = " ".join(meta["text"].split())
        return " · ".join(filter(None, [
            meta.get("origin") or site.title,
            f"автор: {who}" if who else "автора не нашлось",
            f"дата: {meta['date'][:10]}" if meta["date"] else "",
            f"текст: {text[:80]}{'…' if len(text) > 80 else ''}"
            if text else "без текста", KINDS.get(kind, kind)]))
