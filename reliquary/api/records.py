"""The user's own records (Галерея → «Новая запись»): texts that live as tiles
among the files.

A record is plain text, and so it is kept, searched and exported. Light marks
in it mean a look, and the page draws them (records.js reads the same ones):

    # heading      - point      [ ] to do      [x] done      **bold**
    ![tw:123:1]    a file of the vault by its key, on a line of its own
"""
import re
import secrets
import time

from ..vault import utf8
from .asks import ApiError, bad
from .export import safe_name

MAX_RECORD = 100_000  # characters
PICTURE = re.compile(r"^!\[([a-z]{2}:.+:\d+)\]$", re.M)
_MARKS = re.compile(r"^(?:#|-|\[[ x]\]) |\*\*")


def name_of(text):
    """What a record is called: its first line with words in it."""
    for line in PICTURE.sub("", text).split("\n"):
        line = _MARKS.sub("", line).strip()
        if line:
            return safe_name(line[:60])
    return time.strftime("%Y-%m-%d %H-%M")


class Records:
    """Writing the user's own texts, and what stands in them."""

    def api_record(self, body):
        """{"text", "coll"?} makes one (into that collection too), {"key",
        "text"} rewrites it. The text is an encrypted .txt blob like any
        file, and a copy in the index for the search and the tile."""
        text = body.get("text")
        if not isinstance(text, str):
            raise bad("text")
        text = text.replace("\r\n", "\n").rstrip()
        if len(text) > MAX_RECORD:
            raise ApiError(f"Запись длиннее {MAX_RECORD} знаков")
        if not text.strip():
            raise ApiError("Пустая запись не сохраняется")
        self._may_write()
        fields = {"text": text, "filename": name_of(text) + ".txt",
                  "edited": time.time()}
        key = self._rewrite(body["key"], fields) \
            if body.get("key") is not None else \
            self._write_new(fields, body.get("coll"))
        return {"ok": True, "item": self._told([self.vault.item(key)])[0]}

    def _write_new(self, fields, coll):
        if coll is not None and coll not in self.vault.collections():
            raise ApiError("Подборка не найдена", 404)
        rid, now, data = secrets.token_hex(12), time.time(), utf8(fields["text"])
        item = dict(fields, key=f"nt:{rid}:1", site="note", source="note",
                    account="", post_id=rid, num=1, count=1, author="",
                    author_name="", tags=[], url="", kind="text",
                    date=time.strftime("%Y-%m-%dT%H:%M:%S", time.localtime(now)),
                    added=now, run=0, ext="txt", size=len(data),
                    mime="text/plain; charset=utf-8", thumb=None, w=None, h=None,
                    # on top of the gallery, under whatever the next
                    # download brings (its order is run * 1e7 - position)
                    order=max((i.get("order", 0) for i in self.vault.items()),
                              default=0) + 1,
                    blob=self.vault.put_bytes(data))
        self.vault.add_item(item)
        if coll is not None:
            self.vault.edit_collection("add", coll, keys=[item["key"]])
        return item["key"]

    def _rewrite(self, key, fields):
        item = self.vault.item(key) if isinstance(key, str) else None
        if not item or item.get("site") != "note":
            raise ApiError("Нет такой записи")
        if item.get("text") != fields["text"]:
            data = utf8(fields["text"])
            self.vault.update_items([key], blob=self.vault.put_bytes(data),
                                    size=len(data), **fields)
            self.vault.remove_blob(item["blob"])
        return key

    def _pictures(self, record):
        """The files that stand in a record, those the vault still has."""
        found = map(self.vault.item, dict.fromkeys(
            PICTURE.findall(record.get("text") or "")))
        return [i for i in found if i and i["site"] != "note"]

    def _readable(self, record):
        """A record as it goes out: with the names its pictures go out under
        instead of their keys, which say nothing outside the vault."""
        def name(found):
            item = self.vault.item(found[1])
            if not item:
                return found[0]
            folder, stem, ext, _ = self._export_name(item)
            return f"{folder}/{stem}.{ext}"
        text = PICTURE.sub(name, record["text"])
        return dict(record, text=text, size=len(utf8(text)))
