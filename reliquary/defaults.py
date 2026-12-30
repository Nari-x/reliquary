"""The settings as they are kept: what a new vault begins with, and what an
older one lacks.
"""
import copy
import os

from .sites import OTHER, SITES

DEFAULT_SETTINGS = {
    # what to take from each site, for all its accounts: "kinds" and
    # "sources" ({id: bool}; not there until chosen: the site's defaults,
    # see sites.shared); max_post_files: skip posts with more files than
    # this (0 = all); quality: how tall videos may be (Site.qualities)
    "sites": {s.id: {"kinds": {k: True for k in s.kinds},
                     "max_post_files": 0,
                     **({"quality": s.quality} if s.qualities else {})}
              for s in [*SITES.values(), OTHER]},
    # logins: {"id", "site", "on", "fields": {...}} (+ "user", "label", and
    # "sources" / "kinds" where the account has a choice of its own, see
    # sites.chosen); every switched-on account is downloaded ("paused": was it
    # on, when its whole site was switched off?)
    "accounts": [],
    "proxy": "",
    "autolock_min": 15,
    "max_video_mb": 0,
    "min_free_gb": 10,
    "export_dir": os.path.join(os.path.expanduser("~"), "Downloads",
                               "Reliquary export"),
    "export_gif": False,
    "backup_dir": "",
    "backup_auto": False,
    "auto_sync_hours": 0,
    "panic_minimize": True,
    "lock_away": True,  # lock with Windows (Win+L) and on sleep
    "theme": "coal",
    # a picture of one's own under it all (api/backdrop.py): its blob; how
    # much of it is seen, in % (0: the page decides by its brightness); and
    # which part, where it doesn't fit whole, from 0 to 100
    "backdrop": "",
    "backdrop_video": "",  # the picture is a frame of this file, and it moves
    "backdrop_seen": 0,
    "backdrop_at": 50,
    "backdrop_plates": False,  # the words on it have the panels' colour behind them
    "group_albums": True,   # gallery: files of one post as one tile
    "hover_play": True,     # gallery: a video tile plays (muted) under the mouse
    # gallery: "squares" (cropped) or "whole" (rows of whole pictures), and
    # how big a tile is, in px
    "tile_view": "squares",
    "tile_size": 180,
    "shelf": True,  # the gallery's column (collections, the trash) is there
    # «Скачать»: "side" (the sites on the left, the open one beside them) or
    # "list" (cards that open)
    "sync_view": "side",
    # the viewer's player: the sound as it was left, not 100 % every time
    "video_volume": 1.0,
    "video_muted": False,
    "video_rate": 1.0,
    # long videos reopen where they were left: {item key: seconds}
    "video_pos": {},
    # where the page was: opened there again after the next unlock ("sync":
    # the open part of «Скачать»)
    "last_view": {"view": "gallery", "coll": "all", "sync": ""},
    # whole-account sources: {"site", "id", "on"}
    "authors": [],
}


def merge(defaults, data):
    out = copy.deepcopy(defaults)
    for key, value in (data or {}).items():
        if isinstance(out.get(key), dict) and isinstance(value, dict):
            out[key] = merge(out[key], value)
        else:
            out[key] = value
    return out


def _with_shorts(saved):
    """Up to 2026-12-29 a Short was a video like any other: whoever had those
    on, or off, has the same for both."""
    places = [(saved.get("sites") or {}).get("youtube") or {}]
    places += [acc for acc in saved.get("accounts") or []
               if acc.get("site") == "youtube"]
    for kinds in filter(None, (place.get("kinds") for place in places)):
        kinds.setdefault("short", kinds.get("video", True))
    return saved


def settings_from(saved):
    """What a vault has kept (None: a new one), whole."""
    return merge(DEFAULT_SETTINGS, _with_shorts(saved or {}))
