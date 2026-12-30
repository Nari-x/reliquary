"""The gallery's search: words, #tags, and what a word begun there may be."""
import collections
import heapq
import itertools
import re
import time

_HASHTAG = re.compile(r"(?<![\w&/#])#(\w+)")


def tag_of(name):
    """A tag as it is compared: «Blue hair», «blue_hair», «#Blue_Hair» are one."""
    return "_".join(name.lower().replace("_", " ").lstrip("# ").split())


def tag_names(item):
    """The site's tags, the user's own, and those in the text: some sites
    (TikTok, Pinterest, Fansly) give them only there."""
    tags, text = item.get("tags") or (), item.get("text") or ""
    more = [*(item.get("my_tags") or ()),
            *(_HASHTAG.findall(text) if "#" in text else ())]
    return [*tags, *more] if more else tags


def place(piece, name):
    """Where what is typed stands in a name: 0 it is the name, 1 its
    beginning, 2 the beginning of a word in it, 3 inside; None: not there."""
    at = name.find(piece)
    if at < 1:
        return None if at < 0 else int(len(name) != len(piece))
    while at > 0:
        if not name[at - 1].isalnum():
            return 2
        at = name.find(piece, at + 1)
    return 3


def words_of(item):
    """All of a file's text that the search looks through."""
    return " ".join([
        item.get("author", ""), item.get("author_name", ""),
        item.get("text", ""), item.get("filename", ""), item.get("note", ""),
        *(m["text"] for m in item.get("marks", ())),
        *item.get("tags", []), *item.get("my_tags", [])]).lower()


class Search:
    """Finding files by words, tags and authors."""

    def _hay(self, trash=False):
        """Every file's searchable text (built once per change of the vault,
        not at every typed letter)."""
        def make():
            return {i["key"]: words_of(i) for i in (
                self.vault.trash_items() if trash else self.vault.items())}
        return self._cached("trash hay" if trash else "hay", None, make)

    def _tagged(self, trash=False):
        """({file: its tags as they are compared}, {tag: how it is written
        most often}), built once per change of the vault too."""
        def make():
            names = {i["key"]: tag_names(i) for i in (
                self.vault.trash_items() if trash else self.vault.items())}
            same, best = {}, {}
            for name, n in collections.Counter(
                    itertools.chain.from_iterable(names.values())).items():
                tag = same[name] = tag_of(name)
                if n > best.get(tag, (0,))[0]:
                    best[tag] = (n, name)
            return ({key: tuple(set(map(same.get, have)))
                     for key, have in names.items()},
                    {tag: name.lstrip("#") for tag, (n, name) in best.items()})
        return self._cached("trash tags" if trash else "tags", None, make)

    def _search(self, items, text, trash):
        """Files with every word of it somewhere. «#word» is a tag of theirs:
        the beginning of one while it is being typed, that very one as soon
        as something follows (a space will do)."""
        words = text.lower().split()
        typing = bool(words) and not text[-1].isspace() and \
            words[-1].startswith("#")
        tags = [t for t in map(tag_of, [w for w in words if w[0] == "#"]) if t]
        begun = tags.pop() if typing and tag_of(words[-1]) else None
        words = [w for w in words if w[0] != "#"]
        if words:
            hay = self._hay(trash)
            items = [i for i in items
                     if all(w in hay.get(i["key"], "") for w in words)]
        if tags or begun:
            tagged = self._tagged(trash)[0]

            def fits(have):
                return all(t in have for t in tags) and (
                    not begun or any(t.startswith(begun) for t in have))
            items = [i for i in items if fits(tagged.get(i["key"], ()))]
        return items

    # what a word begun in the search may be: so many at most, authors among
    HINTS, HINT_AUTHORS = 8, 3

    def api_suggest(self, q):
        """Tags and authors with the typed word in their names, those of what
        is shown now (the filters and the other words count): whatever is
        picked is there. n: how many files it leaves; words: how many of the
        typed ones it takes the place of («blue ha» may be a tag)."""
        typed, rest = q.get("typed") or "", q.get("rest") or ""
        words = typed.lower().split()
        if not words or typed[-1].isspace():
            return {"hints": []}
        others = " ".join([*words[:-1], *rest.split(), ""])
        look = (others, *(str(q.get(k, "")) for k in (
            "coll", "site", "kind", "run", "author", "account", "period",
            "gone")), time.strftime("%Y-%m-%d"))
        tags, authors = self._cached("suggest", look, lambda: self._used(
            dict(q, q=others)))
        only = {"#": "tag", "@": "author"}.get(words[-1][0])
        runs = [(1, words[-1][1:] if only else words[-1])]
        for n in range(2, 1 if only else min(len(words), 4) + 1):
            if words[-n][0] in "#@":
                break
            runs.insert(0, (n, " ".join(words[-n:])))
        there = {tag_of(w) for w in others.split() if w[0] == "#"}
        spelled = self._tagged(q.get("coll") == "trash")[1]
        found, people = {}, {}
        for n, run in runs:  # the longest first: it says the most
            piece = tag_of(run)
            if only != "author" and (piece or only):
                for tag, files in tags.items():
                    at = None if tag in found or tag in there \
                        else place(piece, tag)
                    if at is not None:
                        found[tag] = (-n, at, -files, tag)
            if only != "tag" and not q.get("author"):
                for who, (files, nick, name) in authors.items():
                    at = [p for p in (place(run, nick.lower()),
                                      place(run, name.lower()))
                          if p is not None]
                    if at and who not in people:
                        people[who] = (-n, min(at), -files, who)
        people = heapq.nsmallest(max(self.HINT_AUTHORS, self.HINTS - len(found)),
                                 people.values())
        found = heapq.nsmallest(self.HINTS - len(people), found.values())
        return {"hints": [
            {"tag": spelled.get(tag, tag), "n": -files, "words": -n}
            for n, _, files, tag in found] + [
            {"site": who[0], "author": authors[who][1], "name": authors[who][2],
             "n": -files, "words": -n} for n, _, files, who in people]}

    def _used(self, q):
        """-> ({tag: files}, {(site, author): [files, nick, name]})"""
        items, authors = self._shown(q)[0], {}
        tagged = self._tagged(q.get("coll") == "trash")[0]
        for i in items:
            nick = i.get("author")
            if nick:
                who = authors.setdefault((i["site"], nick.lower()), [
                    0, nick, i.get("author_name") or ""])
                who[0] += 1
        tags = collections.Counter(itertools.chain.from_iterable(
            tagged.get(i["key"], ()) for i in items))
        tags.pop("", None)  # «#» and the like: nothing to look for
        return tags, authors
