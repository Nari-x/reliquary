"""«Повторы» in the gallery: copies and variants of pictures (../dupes.py),
and what the user has decided about them.
"""
from .. import crypto, dupes
from .asks import bad, keys_of


class Dupes:
    """What came more than once."""

    def api_dupes(self, _):
        """{"same": copies, "like": variants: groups of files, in each the
        one that should stay first; "kept": how many groups the user has told
        to leave as they are}"""
        with self._comparing:  # asked twice at once: one search
            return self._cached("dupes", None, self._find_dupes)

    def _find_dupes(self):
        v, seen = self.vault, self._alike  # those of this vault
        dupes.ensure_hashes(v)

        def preview(item):
            try:
                return v.read_small(item["thumb"])
            except (OSError, crypto.CorruptBlob):
                return None

        kept = [g for g in v.kept_apart() if sum(map(v.has, g)) > 1]
        same, like = (list(map(self._told, groups)) for groups in
                      dupes.Finder(v.items(), preview, kept, seen).groups())
        return {"same": same, "like": like, "kept": len(kept)}

    def api_dupes_drop(self, body):
        """{"groups": [[the key that stays, those of its copies…]…]}"""
        groups = body.get("groups")
        if not isinstance(groups, list) or not all(
                isinstance(g, list) and len(g) > 1
                and all(isinstance(k, str) for k in g) for g in groups):
            raise bad("groups")
        return {"ok": True, "done": self.vault.merge_items(groups)}

    def api_dupes_keep(self, body):
        """«Оставить обе»: {"keys"}, not asked about again; {"again": true}:
        asked about all of them anew («Показать снова»)."""
        keys = keys_of(body)
        if not body.get("again") and len(set(keys)) < 2:
            raise bad("keys")
        self.vault.keep_apart(keys)
        return {"ok": True}
