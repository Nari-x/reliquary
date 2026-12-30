"""What a run takes: the accounts' switched-on sources, whole authors, pasted
links. Each is one dict, walked by Syncer._source:

  site, source, acc (or None), url
  label   what it is called in the log and in the history
  kinds   the file types to take
  flag    its "already synced" mark, without the kind; None: a pasted link,
          taken whole every time
  origin  another site's name (sites.OTHER), or None
"""
import collections
import hashlib
import json
from urllib.parse import urlparse

from gallery_dl import extractor

from ..sites import (LOCAL, OTHER, SITES, chosen, is_youtube, local_host,
                     shared, site_of)


def _todo(site, source, acc, label, url, kinds, flag=None, origin=None):
    return {"site": site.id, "source": source, "acc": acc, "label": label,
            "url": url, "kinds": list(kinds), "flag": flag, "origin": origin}


def _on(choice):
    return [name for name, on in choice.items() if on]


def source_label(site_id, source, lists=()):
    """Label for a stored item's source, same wording as the sync log. lists:
    the account's playlists, which have the names of them."""
    if site_id == LOCAL["id"]:
        return LOCAL["title"]
    site = site_of(site_id)
    if site is None:
        return f"{site_id}: {source}"
    if source.startswith("author-"):
        return site.author_label(source[7:])
    if source == "link":
        return f"{site.title}: по ссылке"
    if source.startswith("list-"):
        name = "".join(f" «{one['title']}»" for one in lists
                       if one["id"] == source[5:])
        return f"{site.title}: плейлист{name}"
    label = site.sources.get(source, (source,))[0]
    return f"{site.title}: {label[:1].lower()}{label[1:]}"


def _any_account(settings, site):
    """A working account of the site for authors and links, switched-on
    ones first (or None)."""
    return next((a for a in sorted(settings.get("accounts") or [],
                                   key=lambda a: not a.get("on", True))
                 if a["site"] == site.id and not site.problem(a)), None)


def plan(settings, wanted):
    """-> (todo, problems): the switched-on sources of the wanted sites'
    accounts, and whole authors: "authors" (the switched-on ones). One alone,
    by the button in its row: "author:<site>:<id>", "list:<account>:<id>" (a
    playlist). problems: log lines for what can't run (a missing login and
    the like)."""
    todo, problems = _of_accounts(settings, wanted)
    only = {w[len("author:"):] for w in wanted if w.startswith("author:")}

    def asked_for(author):
        if only:
            return f"{author['site']}:{author['id']}" in only
        return "authors" in wanted and author.get("on", True)
    for author in filter(asked_for, settings.get("authors") or []):
        one, problem = _whole_author(settings, author)
        if one:
            todo.append(one)
        if problem:
            problems.append(problem)
    return todo, problems


def _sources(acc, take, wanted):
    """Which lists of an account a run takes."""
    lists = acc.get("lists") or ()
    if acc["site"] in wanted and acc.get("on", True):
        return _on(take["sources"]) + [
            f"list-{one['id']}" for one in lists if one.get("on")]
    return [f"list-{one['id']}" for one in lists
            if f"list:{acc['id']}:{one['id']}" in wanted]


def _of_accounts(settings, wanted):
    todo, problems = [], []
    accounts = [a for a in settings.get("accounts") or []
                if a["site"] in SITES]
    of_site = collections.Counter(
        a["site"] for a in accounts if a.get("on", True))
    for acc in accounts:
        site, take = SITES[acc["site"]], chosen(settings, acc)
        kinds = _on(take["kinds"])
        for source in _sources(acc, take, wanted):
            label = source_label(site.id, source, acc.get("lists") or ())
            if of_site[site.id] > 1:
                label += f" ({site.shown_name(acc)})"
            why = site.problem(acc, source)
            if why:
                problems.append(f"{label}: {why} (вкладка «Аккаунты»)")
            elif kinds:
                todo.append(_todo(site, source, acc, label,
                                  site.url(acc, source), kinds,
                                  f"{site.id}:{acc['id']}:{source}"))
    return todo, problems


def _whole_author(settings, author):
    """-> (what to walk or None, what is wrong or None)"""
    site, aid = site_of(author["site"]), author["id"]
    # the kinds: the site's own choice
    kinds = _on(shared(settings, site)["kinds"]) if site else []
    if not kinds:
        return None, None
    source, flag = f"author-{aid}", f"{site.id}:author-{aid}"
    if site is OTHER:  # any other site's profile: its own link
        origin = author.get("origin")
        return (_todo(site, source, None, f"{origin or site.title}: {aid}",
                      author["url"], kinds, flag, origin)
                if author.get("url") else None), None
    acc, label = _any_account(settings, site), site.author_label(aid)
    if site.author_login and acc is None:
        return None, (f"{label}: нужен вход в {site.title} "
                      "(вкладка «Аккаунты»)")
    return _todo(site, source, acc, label, site.author_url.format(id=aid),
                 kinds, flag), None


def link_site(url):
    """(site, gallery-dl's category) of a post link: gallery-dl knows every
    site's link patterns; YouTube goes to yt-dlp; any other site gallery-dl
    knows is OTHER. (None, None): nobody knows it."""
    host = (urlparse(url).hostname or "").lower()
    if is_youtube(host):
        return SITES["youtube"], "youtube"
    if urlparse(url).scheme not in ("http", "https") or local_host(host):
        return None, None
    try:
        extr = extractor.find(url)
    except Exception:
        extr = None
    if extr is None:
        return None, None
    return SITES.get(extr.category) or OTHER, extr.category


def plan_links(settings, urls):
    """Pasted post links -> (todo, problems), like plan(): every file of
    each post, whatever the site card's file types say."""
    todo, problems = [], []
    for url in urls:
        site, category = link_site(url)
        if site is None:
            problems.append(f"Не знаю такой сайт: {url}")
        elif site is OTHER:  # no account, and its own name
            todo.append(_todo(site, "link", None, f"{category}: по ссылке",
                              url, site.kinds, origin=category))
        else:
            acc = _any_account(settings, site)
            if site.author_login and acc is None:
                problems.append(f"{url}: нужен вход в {site.title} "
                                "(вкладка «Аккаунты»)")
                continue
            todo.append(_todo(site, "link", acc, source_label(site.id, "link"),
                              url, site.kinds))
    return todo, problems


def settings_mark(settings):
    """What decides which files a run takes: an estimate's list is good
    only while this stays the same (a login token the site renewed does
    not count, nor does where the gallery was left)."""
    accounts = [(a.get("id"), a.get("site"), a.get("on", True),
                 chosen(settings, a) if a.get("site") in SITES else None,
                 [one["id"] for one in a.get("lists") or () if one.get("on")])
                for a in settings.get("accounts") or []]
    data = {"sites": settings.get("sites"), "accounts": accounts,
            "authors": settings.get("authors") or [],
            "video": settings.get("max_video_mb") or 0,
            "proxy": settings.get("proxy") or ""}
    return hashlib.sha256(json.dumps(data, sort_keys=True, default=str)
                          .encode()).hexdigest()
