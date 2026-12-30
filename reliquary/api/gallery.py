"""What the gallery shows: the tiles of one look at it (filters, order,
albums), and what is counted over all the files: sites, room, runs.
"""
import collections
import random
import re
import shutil
import threading
import time

from .. import media, sites
from ..sites import SITES
from ..sync.plan import source_label
from ..vault import TRASH_DAYS, Locked, post_of
from .asks import whole

PERIODS = {"week": 7, "month": 31, "year": 366}  # days
# the orders with the biggest first; the others see _in_order
ORDERS = {
    "date": lambda i: (i.get("date") or "", -i["num"]),
    "size": lambda i: (i.get("size") or 0, i.get("order", 0)),  # the room
    "length": lambda i: (i.get("duration") or 0, i.get("order", 0)),
    "trashed": lambda i: (i["trashed"], i.get("order", 0)),
    "noted": lambda i: (i.get("noted") or i.get("edited") or i.get("added") or 0,
                        i.get("order", 0)),
    "liked": lambda i: i.get("order", 0),
}
# what stands in a place of the column by an order of its own
OWN_ORDER = {"trash": "trashed", "notes": "noted"}


_DAY = re.compile(r"\d{4}-\d\d-\d\d")


def day_of(item):
    """'2025-12-07': the post's day, or the day it was saved without one."""
    date = item.get("date")
    if isinstance(date, str) and _DAY.match(date):
        return date[:10]
    added = item.get("added")
    return time.strftime("%Y-%m-%d", time.localtime(added)) if added else None


def year_of(item):
    day = day_of(item)
    return int(day[:4]) if day else None


def of_author(item):
    """Came with a whole author («Авторы целиком»), not by a like."""
    return item.get("source", "").startswith("author")


def liked(item):
    """By a like or a bookmark: not whole authors, links, own posts, records
    or files from the computer."""
    return not of_author(item) and \
        item.get("source") not in ("link", "import", "own", "note")


def worded(item):
    """With words of the user's own: a note, marks, or nothing but them."""
    return item["site"] == "note" or bool(item.get("note") or item.get("marks"))


def run_of(item):
    """Download run of an item; older items only have order = run * 1e7 - pos."""
    return item.get("run") or -(-int(item.get("order", 0)) // 10_000_000)


class Gallery:
    """What is shown, and what is counted over all of it."""

    def api_items(self, q):
        offset = whole(q.get("offset", 0), "offset", 0, 10 ** 9)
        limit = whole(q.get("limit", 120), "limit", 1, 500)
        # the same look at the gallery, page after page: worked out once
        look = tuple(str(q.get(k, "")) for k in (
            "coll", "site", "kind", "q", "sort", "seed", "group", "run",
            "author", "account", "period", "gone")) + (time.strftime("%Y-%m-%d"),)
        found = self._cached("items", look, lambda: self._gallery(q))
        entries, files, years = found
        if q.get("keys"):  # «Выбрать все», with what the page hasn't come to
            return {"keys": [i["key"] for g in entries for i in g]}
        page, groups = [], entries[offset:offset + limit]
        # a preview not opened for long waits for the antivirus (see Thumbs):
        # hundreds of videos from the computer one by one would take seconds
        list(self.thumbs.pool.map(self._shape, [
            i for g in groups for i in g if not (i.get("w") and i.get("h"))
            and i.get("thumb") not in self._shapes]))
        for group in groups:
            files_ = self._told(sorted(group, key=lambda i: i["num"]))
            for i in files_:
                shape = self._shape(i)
                if shape:
                    i["r"] = shape
            entry = dict(files_[0])
            if len(files_) > 1:
                entry["album"] = files_
            page.append(entry)
        out = {"total": len(entries), "files": files, "items": page,
               "years": None if offset else years}
        if not offset:  # the user's own tags, for the input's suggestions
            out["my_tags"] = self._cached("my_tags", None, self._my_tags)
            if q.get("sort") == "length" and q.get("coll") != "trash":
                out["lengths_left"] = self._fill_lengths()
        return out

    def _told(self, files):
        """Files as the page gets them: with their collections and post, a
        record with the files that stand in it."""
        member, split = self._cached("places", None, self._places)
        told = [dict(i, colls=member.get(i["key"], []), post=post_of(i),
                     split=post_of(i) in split) for i in files]
        for i in told:
            if i["site"] == "note":
                i["pics"] = {p["key"]: p for p in self._told(self._pictures(i))}
        return told

    def _places(self):
        """-> ({key: the collections it is in}, the posts that are split)"""
        member = {}
        for cid, coll in self.vault.collections().items():
            for key in coll["keys"]:
                member.setdefault(key, []).append(cid)
        return member, self.vault.split_posts()

    def _shown(self, q):
        """-> (what the filters and the search leave, in no order; the years
        there are)"""
        site = q.get("site", "all")
        kind = q.get("kind", "all")
        coll = q.get("coll", "all")
        trash = coll == "trash"
        items = self.vault.trash_items() if trash else self.vault.items()
        colls = self.vault.collections()
        if coll == "fav":
            items = [i for i in items if i.get("fav")]
        elif coll == "notes":
            items = [i for i in items if worded(i)]
        elif coll == "likes":
            items = [i for i in items if liked(i)]
        elif coll == "authors":
            items = [i for i in items if of_author(i)]
        elif coll in colls:
            keys = set(colls[coll]["keys"])
            items = [i for i in items if i["key"] in keys]
        if q.get("gone") == "1":  # «Нет на сайте»: see Syncer._gone
            items = [i for i in items if i.get("gone")]
        if q.get("run"):
            run = whole(q["run"], "run", 0, 10 ** 9)
            items = [i for i in items if run_of(i) == run]
        if site != "all":
            items = [i for i in items if i["site"] == site]
        if kind != "all":
            items = [i for i in items if i["kind"] == kind]
        # one author (a click on the name in the viewer): "<site>:<author>"
        if q.get("author"):
            a_site, _, a_name = q["author"].partition(":")
            items = [i for i in items if i["site"] == a_site
                     and i.get("author", "").lower() == a_name.lower()]
        # what one login brought (likes, bookmarks, own posts); a whole
        # author only borrows a login, so it doesn't count
        if q.get("account"):
            items = [i for i in items if i.get("account") == q["account"]
                     and not of_author(i)]
        items = self._search(items, q.get("q") or "", trash)
        # the years to choose from are those of what is shown, before the
        # period itself narrows it
        years = sorted({y for y in map(year_of, items) if y}, reverse=True)
        period = q.get("period") or "all"
        if period in PERIODS:
            since = time.strftime("%Y-%m-%d", time.localtime(
                time.time() - PERIODS[period] * 86400))
            items = [i for i in items if (day_of(i) or "") >= since]
        elif re.fullmatch(r"\d{4}", period):
            items = [i for i in items if year_of(i) == int(period)]
        return items, years

    def _gallery(self, q):
        """-> (entries: the tiles in order, each a list of files; files;
        years) for one look."""
        sort = q.get("sort", "liked")
        items, years = self._shown(q)
        self._in_order(items, sort, q)
        # files of one post become one album tile (at the place of its first
        # file in this order), unless the user split that post; a note is on
        # its own file
        _, split = self._cached("places", None, self._places)
        alone = q.get("group", "1") == "0" or q.get("coll") == "notes"
        entries, albums = [], {}
        for i in items:
            post = post_of(i)
            if alone or post in split:
                entries.append([i])
            elif post in albums:
                albums[post].append(i)
            else:
                albums[post] = [i]
                entries.append(albums[post])
        if sort == "size":  # an album by what the whole post takes
            entries.sort(key=lambda g: sum(i.get("size") or 0 for i in g),
                         reverse=True)
        return entries, len(items), years

    @staticmethod
    def _in_order(items, sort, q):
        if sort == "random":
            # the same seed for every page of one look at the gallery, so
            # scrolling doesn't repeat or lose files
            rng = random.Random(whole(q.get("seed", 1), "seed", 0, 2 ** 31))
            items.sort(key=lambda i: i["key"])
            rng.shuffle(items)
        elif sort == "author":
            items.sort(key=lambda i: (i.get("author", "").lower(),
                                      -i.get("order", 0)))
        else:
            if sort not in ("date", "size", "length"):
                sort = OWN_ORDER.get(q.get("coll"), "liked")
            items.sort(key=ORDERS[sort], reverse=True)

    def _fill_lengths(self):
        """Videos saved before their length was kept: found once, in the
        background, when the gallery is first sorted by length (ffmpeg
        reads only the start of each). -> how many are still unknown."""
        v = self.vault
        left = [i for i in v.items()
                if media.is_video_file(i) and "duration" not in i]
        if not left or not media.ffmpeg():
            return 0
        with self._lengths_lock:
            if self._lengths and self._lengths.is_alive():
                return len(left)

            def open_():  # the same vault, open, its files not being rekeyed
                return self.vault is v and v.unlocked and \
                    not self.rekey.running and not v.rekeying

            def work():
                found = {}
                try:
                    for item in left:
                        if not open_():
                            return
                        with self.lend(item["blob"]) as url:
                            length = media.video_length(url)
                        if not open_():  # the read may have failed for that
                            return
                        found[item["key"]] = {"duration": length or 0}
                        if len(found) >= 25:
                            v.update_each(found)
                            found = {}
                    v.update_each(found)
                except Locked:
                    pass
            self._lengths = threading.Thread(target=work, daemon=True,
                                             name="video-lengths")
            self._lengths.start()
        return len(left)

    def _my_tags(self):
        count = {}
        for i in self.vault.items():
            for tag in i.get("my_tags") or ():
                count[tag] = count.get(tag, 0) + 1
        return sorted(count, key=lambda t: (-count[t], t.lower()))[:300]

    def stats(self):
        def make():
            items = self.vault.items()
            out = {"total": len(items), "by": {}, "likes": 0, "authors": 0,
                   "size": sum(i.get("size") or 0 for i in items),
                   "fav": sum(1 for i in items if i.get("fav")),
                   "notes": sum(1 for i in items if worded(i)),
                   "gone": sum(1 for i in items if i.get("gone"))}
            groups = collections.Counter(
                (i["site"], i["kind"], i.get("source", "")) for i in items)
            for (site, kind, source), n in groups.items():
                key = f"{site}:{kind}"
                out["by"][key] = out["by"].get(key, 0) + n
                out["likes"] += n * liked({"source": source})
                out["authors"] += n * of_author({"source": source})
            trash = self.vault.trash_items()
            # deleted for good, by site: «Разрешить скачать снова»
            by_prefix = {s.prefix: s.title for s in [*SITES.values(), sites.OTHER]}
            blocked = {}
            for key in self.vault.deleted_keys():
                # a file from the computer or a record can be added again
                # anyway: only the sites' files are kept from coming back
                title = by_prefix.get(key.split(":", 1)[0])
                if title:
                    blocked[title] = blocked.get(title, 0) + 1
            out["trash"] = {"count": len(trash), "days": TRASH_DAYS,
                            "size": sum(i.get("size") or 0 for i in trash),
                            "blocked": blocked}
            return out
        out = self._cached("stats", None, make)
        return dict(out, by=dict(out["by"]))

    TOP_AUTHORS = 15

    def api_space(self, _):
        """What takes the room (История → «Место»): by site, by kind, the
        biggest authors, the trash, what's left on the disk."""
        if not self.vault.unlocked:
            raise Locked()
        by_site, by_kind, authors = {}, {}, {}
        for it in self.vault.items():
            size = it.get("size") or 0
            for table, key in ((by_site, it["site"]), (by_kind, it["kind"])):
                row = table.setdefault(key, {"n": 0, "bytes": 0})
                row["n"] += 1
                row["bytes"] += size
            if it.get("author") and it["site"] != "note":
                a = authors.setdefault((it["site"], it["author"]), {
                    "site": it["site"], "id": it["author"],
                    "name": it.get("author_name") or it["author"],
                    "n": 0, "bytes": 0})
                a["n"] += 1
                a["bytes"] += size
        trash = list((self.vault.index.get("trash") or {}).values())
        try:
            free = shutil.disk_usage(self.vault.root).free
        except OSError:
            free = None
        top = sorted(authors.values(), key=lambda a: a["bytes"], reverse=True)
        return {"sites": by_site, "kinds": by_kind,
                "authors": top[:self.TOP_AUTHORS], "author_count": len(authors),
                "trash": {"n": len(trash), "bytes": sum(
                    (t.get("item") or {}).get("size") or 0 for t in trash)},
                "free": free}

    def api_history(self, _):
        """Download runs, newest first. Runs from before the history existed
        are rebuilt from the items themselves (no errors/auto flag there)."""
        groups = {}
        for it in self.vault.items():
            if it["site"] == "note":  # written here, not downloaded
                continue
            g = groups.setdefault(run_of(it), {
                "count": 0, "size": 0, "first": None, "last": None,
                "sources": {}})
            g["count"] += 1
            g["size"] += it.get("size") or 0
            added = it.get("added")
            if added:
                g["first"] = min(g["first"] or added, added)
                g["last"] = max(g["last"] or added, added)
            label = source_label(it["site"], it.get("source", ""))
            g["sources"][label] = g["sources"].get(label, 0) + 1
        recorded = {r["run"]: r for r in self.vault.runs()}
        out = []
        for run in sorted(set(groups) | set(recorded), reverse=True):
            g = groups.get(run, {"count": 0, "size": 0, "sources": {},
                                 "first": None, "last": None})
            r = recorded.get(run)
            if r:
                entry = dict(r, sources={k: n for k, n in r["sources"].items()
                                         if n})
            else:
                entry = {"run": run, "started": g["first"],
                         "finished": g["last"], "auto": None,
                         "stopped": False, "sources": g["sources"],
                         "new": g["count"], "bytes": g["size"],
                         "failed": 0, "limited": 0, "old": True}
            entry["present"] = g["count"]
            entry["present_size"] = g["size"]
            out.append(entry)
        return {"runs": out}
