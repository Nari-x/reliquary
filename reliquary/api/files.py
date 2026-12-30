"""What the user does with the files: favourites, collections, tags, notes
and marks, the trash.
"""
import re

from .. import sites
from ..sites import SITES
from .asks import ApiError, bad, keys_of, within
from .gallery import post_of

MAX_TAG, MAX_TAGS, MAX_NOTE = 60, 100, 5000
MAX_MARK, MAX_MARKS = 500, 100
MAX_PLACES = 300  # long videos whose place is kept (the newest)


def _own_tags(body, name):
    """Tags the user typed, or None: one is one short phrase, without commas
    (the input splits on them) and doubled spaces."""
    tags = body.get(name)
    if tags is None:
        return None
    if not isinstance(tags, list) or len(tags) > MAX_TAGS \
            or not all(isinstance(t, str) for t in tags):
        raise bad(name)
    out = {}
    for t in tags:
        t = " ".join(t.replace(",", " ").split())[:MAX_TAG]
        if t:
            out.setdefault(t.lower(), t)
    return list(out.values())


def _marks(body):
    """Words on a spot of a picture ({"x", "y": parts of its sides, "text"})
    or on a moment of a video ({"t": seconds, "text"}), or None."""
    marks = body.get("marks")
    if marks is None:
        return None
    if not isinstance(marks, list):
        raise bad("marks")
    if len(marks) > MAX_MARKS:
        raise ApiError(f"Больше {MAX_MARKS} отметок на одном файле не хранится")
    out = []
    for m in marks:
        if not isinstance(m, dict) or not isinstance(m.get("text"), str):
            raise bad("marks")
        ends = {"t": 1_000_000} if "t" in m else {"x": 1, "y": 1}
        if not all(within(m.get(name), 0, end) for name, end in ends.items()):
            raise bad("marks")
        text = m["text"].strip()
        if len(text) > MAX_MARK:
            raise ApiError(f"Отметка длиннее {MAX_MARK} знаков")
        if text:
            out.append({**{name: round(m[name], 4) for name in ends}, "text": text})
    return out


class Files:
    """What the user does with files."""

    def api_fav(self, body):
        self.vault.update_items(keys_of(body), soon=True,
                                fav=bool(body.get("on")))
        return {"ok": True}

    def api_collections(self, body):
        action = body.get("action")
        if action not in ("create", "rename", "delete", "add", "remove",
                          "merge"):
            raise ApiError("Неизвестное действие")
        name = (body.get("name") or "").strip()[:80]
        if action in ("create", "rename") and not name:
            raise ApiError("Пустое название")
        if action == "merge":  # "from" goes into "id" and is gone
            name = body.get("from")
            if not isinstance(name, str):
                raise bad("from")
        try:
            cid = self.vault.edit_collection(action, body.get("id"), name,
                                             keys_of(body))
        except KeyError:
            raise ApiError("Подборка не найдена", 404)
        return {"ok": True, "id": cid}

    def api_album(self, body):
        # "<prefix>:<post id>" of any site (ids are not only digits: Bluesky,
        # Instagram), and it has to be a post that is in the vault
        post = body.get("post")
        if not isinstance(post, str) or not re.fullmatch(r"[a-z]{2}:.{1,200}",
                                                         post) \
                or not any(post_of(i) == post for i in self.vault.items()):
            raise ApiError("Нет такого поста")
        self.vault.set_split(post, bool(body.get("split")))
        return {"ok": True}

    def api_note(self, body):
        """The user's own tags and words on files. One file: note, marks and /
        or tags as they are now; several: add / drop tags on all of them."""
        keys = keys_of(body)
        if not keys:
            raise bad("keys")
        note, marks, tags = body.get("note"), _marks(body), _own_tags(body, "tags")
        add = _own_tags(body, "add") or []
        drop = _own_tags(body, "remove") or []
        if note is not None and (not isinstance(note, str)
                                 or len(note) > MAX_NOTE):
            raise ApiError(f"Заметка длиннее {MAX_NOTE} знаков")
        if len(keys) != 1 and not (note is marks is tags is None):
            raise bad("keys")
        done = self.vault.note_items(keys, note=note, marks=marks, tags=tags,
                                     add=add, drop=drop)
        return {"ok": True, "done": done}

    def api_video_pos(self, body):
        """Where a long video was left (0: watched to the end / from the
        start — forgotten). Only the newest MAX_PLACES are kept."""
        key, pos = body.get("key"), body.get("pos")
        if not isinstance(key, str) or not self.vault.has(key):
            raise bad("key")
        if not within(pos, 0, 1_000_000):
            raise bad("pos")
        places = dict(self.vault.settings.get("video_pos") or {})
        places.pop(key, None)
        if pos:
            places[key] = int(pos)  # the newest last
        places = dict(list(places.items())[-MAX_PLACES:])
        self.vault.replace_setting("video_pos", places)
        return {"ok": True}

    def api_delete(self, body):
        # into the trash: the files themselves stay on the disk, so this
        # is safe next to a download, a backup or a check
        self.vault.delete_items(keys_of(body))
        return {"ok": True}

    def api_trash(self, body):
        action = body.get("action")
        if action == "restore":
            return {"ok": True, "done": self.vault.restore_items(keys_of(body))}
        # erasing files under a backup or a check would trip them up
        self._idle()
        if action == "purge":
            return {"ok": True, "done": self.vault.purge_trash(keys_of(body))}
        if action == "empty":
            return {"ok": True, "done": self.vault.purge_trash()}
        if action == "unblock":
            # files deleted for good may be downloaded again. A quick pass
            # stops at what it already has, so the sites they came from get
            # a whole walk next time, or the old ones would never be reached
            done, prefixes = self.vault.forget_deleted()
            for site in [*SITES.values(), sites.OTHER]:
                if site.prefix in prefixes:
                    self.vault.reset_synced(site.id)
            return {"ok": True, "done": done}
        raise ApiError("Неизвестное действие")
