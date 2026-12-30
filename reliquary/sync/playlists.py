"""An account's playlists (YouTube's): which there are, for «Скачать» to choose
from, and the collection each one is in the gallery.

The account keeps them as "lists": [{"id", "title", "on": taken with every run,
"coll": its collection}]; there is no such key until YouTube was asked. In a
run a playlist is a source of the account, "list-<id>" (plan.py). It is read to
its end every time: new videos come on top or at the end, as its owner likes.
"""
from .files import text_of

LIKED, LATER = "LL", "WL"  # a source by itself; one that everybody has
LATER_TITLE = {"ru": "Смотреть позже", "en": "Watch later"}


class Playlists:
    def _learn_lists(self, acc, client, label):
        """The account's own playlists and those it has saved. What was chosen
        of them stays so."""
        say = self.state.say
        try:
            found = client.playlists()
        except Exception as exc:
            say(f"{label}: список плейлистов не пришёл ({exc})", "warning")
            return
        if not found and len(acc.get("lists") or ()) > 1:
            # more likely the page has changed than all of them are gone
            say(f"{label}: YouTube не показал ни одного плейлиста, список "
                "остаётся прежним", "warning")
            return
        titles = {LATER: LATER_TITLE[self.vault.ui_lang()], **{
            lid: text_of(title, 150) or lid for lid, title in found.items()
            # (a mix, RD…, is put together anew each time)
            if lid not in (LIKED, LATER) and not lid.startswith("RD")}}

        def now(lists):
            was = {one["id"]: one for one in lists or ()}
            return [{**was.get(lid, {}), "id": lid, "title": title}
                    for lid, title in titles.items()]
        self._rewrite(acc, "lists", now)
        say(f"{label}: плейлистов: {len(titles)}")

    def _into_collection(self, src, ctx):
        """The videos of a playlist go into its collection: those that came
        now and those that were here already."""
        if self.state.dry or not ctx["listed"] or not self.vault.unlocked:
            return
        keys = [key for key in ctx["listed"] if self.vault.has(key)]
        one = next((one for one in (src["acc"] or {}).get("lists") or ()
                    if src["source"] == f"list-{one['id']}"), None)
        name = text_of(one["title"] if one else ctx["title"], 80).strip()
        if not keys or not name:
            return
        cid, colls = (one or {}).get("coll"), self.vault.collections()
        if cid is None:
            cid = self._to_collections({name: keys})[name]
            if one:  # by its id from now on: either may get another name
                self._rewrite(src["acc"], "lists", lambda lists: [
                    dict(a, coll=cid) if a["id"] == one["id"] else a
                    for a in lists or ()])
        elif cid in colls and not set(keys) <= set(colls[cid]["keys"]):
            # (not there any more: the user has deleted it, and means it)
            self.vault.edit_collection("add", cid, keys=keys)
