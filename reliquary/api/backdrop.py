"""The open vault's own background: a picture or a video of the user's in place
of the theme's ink. It lies in the vault like any file, so the lock screen,
which is one for all the vaults, has the ink. A video plays from its place in
the gallery; the picture is a frame of it then.
"""
from .. import crypto, media
from .asks import ApiError, bad

PX = 5_000_000  # as many pixels as a wide screen takes
MOST = 200_000_000  # bytes of a file on the computer: nobody's picture is bigger


def _picture(data):
    """What will lie there: a jpeg, but one that moves (a gif) as it is. None:
    it is no picture."""
    try:
        with media.open_image(data) as im:
            if im.format != "MPO" and getattr(im, "is_animated", False):
                return data
        return media.image_thumb(data, PX)[0]
    except media.BROKEN:
        return None


def _bytes_at(path):
    try:
        with open(path, "rb") as f:
            return f.read(MOST)  # (one that is bigger is torn off there)
    except (OSError, ValueError):
        return b""


class Backdrop:
    def api_backdrop(self, body):
        """{"key": a file of the gallery} or {"path": a picture on the
        computer}; {}: the theme's again."""
        key, path = body.get("key", ""), body.get("path", "")
        if not isinstance(key, str) or not isinstance(path, str):
            raise bad("backdrop")
        self._may_write()
        picture, video = None, ""
        if key or path:
            item = self.vault.item(key)
            if item and self._kind_of(item["blob"]) == "video":
                picture, video = self.still(item["blob"], PX), key
            else:
                picture = _picture(self._bytes_of(item) if item
                                   else _bytes_at(path))
            if not picture:
                raise ApiError("Из этого файла фон не сделать — выбери другой")
        self.vault.set_backdrop(picture, self._part_of(picture), video)
        return {"ok": True, "settings": self.public_settings()}

    def _bytes_of(self, item):
        try:
            with self.vault.open_blob(item["blob"]) as r:
                return r.read_all()
        except (OSError, crypto.CorruptBlob):
            return b""

    def _backdrop_video(self):
        """The blob that moves there, or "": none does, or it is no longer in
        the gallery."""
        item = self.vault.item(self.vault.settings["backdrop_video"])
        return item["blob"] if item else ""

    @staticmethod
    def _part_of(picture):
        """Which part of it to show where it doesn't fit whole, in %: the
        middle, but of a tall one nearer to the top, where the faces are."""
        w, h = media.open_image(picture).size if picture else (1, 1)
        return 20 if h > w else 50
