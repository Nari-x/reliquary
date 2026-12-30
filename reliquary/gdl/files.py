"""What is asked for only when a file is fetched, not to count it, and where
to look when its first address doesn't give it.
"""
import os
import re
from urllib.parse import urlparse

from gallery_dl.extractor import bluesky, patreon, pinterest, pixiv, tumblr

from . import tiktok
from .base import BY_PAGE, instead

TUMBLR_SIZE = r"/s\d+x\d+/"  # …/s2048x3072/… in a picture's address


def on_page(extr, url, kw):
    """The address of the file BY_PAGE stands for; what else is told only with
    it goes into kw."""
    url = url[len(BY_PAGE):]
    first, *kw["_fallback"] = {"tiktok": tiktok.on_page, "tumblr": _original,
                               "pixiv": _frames}[extr.category](extr, url, kw)
    return first


def _original(extr, url, _):
    """Tumblr has a web page for the original of a picture, with its address
    in it. In 7 cases of 8 it weighs what the one of the post does."""
    found, as_asked = extr._update_image_token(re.sub(
        TUMBLR_SIZE, "/s99999x99999/", url, count=1))
    return (found, url) if found and not as_asked else (url,)


def _frames(extr, work, kw):
    """An animation of Pixiv's whose list of frames didn't come at first."""
    told = {"id": work}
    found = extr._extract_ugoira(told, "")
    kw["frames"] = told["frames"]
    return [file["url"] for file in found]


@instead(tumblr, "TumblrExtractor._original_photo")
@instead(tumblr, "TumblrExtractor._original_inline_image")
def _picture(theirs):
    def address(self, url):
        return (BY_PAGE + url, False) if re.search(TUMBLR_SIZE, url) \
            else theirs(self, url)
    return address


@instead(pixiv, "PixivExtractor._extract_files")
def _pixiv(theirs):
    """An animation without its list of frames was passed over, for good."""
    def files(self, work):
        was, found = self.status, theirs(self, work)
        if not found and work.get("type") == "ugoira" and \
                not work.get("_mypixiv") and not work.get("_ajax"):
            self.status = was  # the list of works has nothing amiss
            return ({"url": f"{BY_PAGE}{work['id']}"},)
        return found
    return files


@instead(pinterest, "PinterestExtractor._extract_files")
def _pinterest(theirs):
    """Some originals it doesn't give (a 403), and their smaller copies it
    does. Each file with its own: gallery-dl left the next pin those of the
    one before."""
    def files(self, pin):
        found = theirs(self, pin)
        for file in found:
            smaller = [file["url"].replace("/originals/", f"/{size}/")
                       .rpartition(".")[0] + ".jpg" for size in ("1200x", "736x")
                       if "/originals/" in file["url"]]
            file["_fallback"] = (*file.get("_fallback", ()), *smaller)
        return found
    return files


@instead(patreon, "PatreonExtractor._filename")
def _patreon(theirs):
    """It was asked for the name of every file, to know its extension."""
    def name(self, url):
        path = urlparse(url).path
        return os.path.basename(path) if os.path.splitext(path)[1] \
            else theirs(self, url)
    return name


@instead(bluesky, "BlueskyExtractor._extract_media")
def _bluesky(theirs):
    """The size of the file is told with it."""
    def media(self, media, key):
        return {**theirs(self, media, key), "size": media[key].get("size")}
    return media
