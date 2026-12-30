"""Thumbnails and conversions. Everything goes through memory or ffmpeg pipes;
videos are read by ffmpeg from the app's own localhost endpoint, so decrypted
media never lands on disk."""
import io
import math
import os
import re
import subprocess
import sys
import threading
from collections import deque
from functools import reduce

from PIL import Image, ImageOps

from . import places

THUMB_W = 420
# Pillow tries every format it knows on a file, whatever its name says; for
# EPS it even starts Ghostscript, a program of its own, on it. Pictures come
# from the internet: only the kinds the app shows are ever opened.
FORMATS = ("JPEG", "PNG", "GIF", "WEBP", "AVIF", "BMP")
MIME = {
    "jpg": "image/jpeg", "jpeg": "image/jpeg", "png": "image/png",
    "gif": "image/gif", "webp": "image/webp", "mp4": "video/mp4",
    "avif": "image/avif", "bmp": "image/bmp", "webm": "video/webm",
    "m4v": "video/mp4", "mov": "video/mp4",
}
_NO_WINDOW = 0x08000000 if sys.platform == "win32" else 0
# ffmpeg gets files that came from the internet. It may read only plain media
# containers and only over plain http from the app's own local server, so a
# "video" that is really a playlist or a script can't make it open other
# files or connect anywhere. RELAY_INPUT: YouTube's streams (ytdl.py), which
# can be an HLS playlist whose pieces the local server hands out as well (its
# sound comes in pieces of bare AAC).
_CONTAINERS = "mov,mp4,m4a,3gp,3g2,mj2,matroska,webm,gif"
LOCAL_INPUT = ["-protocol_whitelist", "http,tcp",
               "-format_whitelist", _CONTAINERS]
RELAY_INPUT = ["-protocol_whitelist", "http,tcp",
               "-format_whitelist", "hls,mpegts,aac," + _CONTAINERS]


def ffmpeg():
    """The build's own ffmpeg, or one from PATH, from absolute folders only:
    shutil.which on Windows looks in the current folder first, and an
    ffmpeg.exe planted where the app was started from (Downloads) would run
    instead."""
    name = "ffmpeg.exe" if sys.platform == "win32" else "ffmpeg"
    if places.frozen() and os.path.isfile(places.bundled(name)):
        return places.bundled(name)
    for folder in os.environ.get("PATH", "").split(os.pathsep):
        folder = folder.strip().strip('"')
        if not folder or not os.path.isabs(folder):
            continue
        exe = os.path.join(folder, name)
        if os.path.isfile(exe) and os.access(exe, os.X_OK):
            return exe
    return None


_version = None


def ffmpeg_version():
    """"9.0.2" from "ffmpeg version 9.0.2-full_build…" ("" without ffmpeg)."""
    global _version
    if _version is None:
        _version = ""
        exe = ffmpeg()
        if exe:
            try:
                out = subprocess.run([exe, "-version"], capture_output=True,
                                     timeout=20, creationflags=_NO_WINDOW)
                words = out.stdout.decode(errors="replace").split()
                if len(words) > 2:
                    _version = words[2].split("-")[0][:40]
            except (OSError, subprocess.SubprocessError):
                pass
    return _version


def local_env():
    """ffmpeg's environment: it only reads from the app's own local server,
    so a proxy set for the whole system (http_proxy) must not catch those
    loopback addresses."""
    env = dict(os.environ)
    env["no_proxy"] = ",".join(filter(None, [env.get("no_proxy"),
                                             "127.0.0.1", "localhost"]))
    return env


class FfmpegError(RuntimeError):
    """It didn't work; the text is ffmpeg's own."""

    def __init__(self, said, code):
        super().__init__(said.decode(errors="replace")[-400:]
                         or f"ffmpeg exit {code}")


def _command(args):
    exe = ffmpeg()
    if not exe:
        raise RuntimeError("ffmpeg не найден в PATH")
    return [exe, "-hide_banner", "-loglevel", "error", *args]


def _run(args, data=None, timeout=600):
    proc = subprocess.run(_command(args), input=data, capture_output=True,
                          timeout=timeout, env=local_env(),
                          creationflags=_NO_WINDOW)
    if proc.returncode or not proc.stdout:
        raise FfmpegError(proc.stderr, proc.returncode)
    return proc.stdout


def pour(args, write, stopped, piece=256 * 1024):
    """ffmpeg's output, too long to be kept whole, goes to write() piece by
    piece; stopped() -> True breaks it off (InterruptedError)."""
    with subprocess.Popen(_command(args), stdout=subprocess.PIPE,
                          stderr=subprocess.PIPE, env=local_env(),
                          creationflags=_NO_WINDOW) as proc:
        # what it says is read meanwhile: with its pipe full (a damaged video
        # gives a line for every frame) ffmpeg would wait, and we for it
        said = deque(maxlen=20)
        listener = threading.Thread(target=said.extend, args=(proc.stderr,),
                                    daemon=True)
        listener.start()
        try:
            while data := proc.stdout.read(piece):
                if stopped():
                    raise InterruptedError()
                write(data)
            proc.wait(60)
        finally:
            proc.kill()  # (nothing happens if it has ended)
            listener.join(5)
    if proc.returncode:
        raise FfmpegError(b"".join(said), proc.returncode)


# what opening and turning over a picture may raise when it is damaged, is no
# picture at all, or says to be of an unbelievable size
BROKEN = (OSError, ValueError, SyntaxError, Image.DecompressionBombError)


def open_image(data):
    return Image.open(io.BytesIO(data), formats=FORMATS)


def picture_ext(data, said):
    """The extension for a picture: the one said, unless its bytes are of
    another format. Outside the vault other programs go by the name."""
    try:
        with open_image(data) as im:
            told = {"JPEG": "jpg", "MPO": "jpg"}.get(im.format, im.format.lower())
    except Exception:  # noqa: BLE001 (whatever a broken file holds)
        return said
    return said if MIME.get(said) == MIME[told] else told


def _on_its_side(im):
    """A phone stores a photo as the camera saw it, with a note (EXIF) how to
    turn it: is it to be turned by a quarter? A damaged note: no."""
    try:
        return im.getexif().get(0x0112) in (5, 6, 7, 8)
    except Exception:  # noqa: BLE001 (whatever a broken file holds)
        return False


def image_thumb(data, px=None):
    """-> (jpeg bytes, width, height) of the full image, all as it is shown:
    turned the way its EXIF says, like the browser does it. px: at most that
    many pixels (a sharper preview, api/previews.py) instead of THUMB_W."""
    with open_image(data) as im:
        im.seek(0)
        w, h = im.size
        box = _box(w, h, px)
        turned = _on_its_side(im)
        if turned and not px:  # THUMB_W is of the picture as it is shown
            box = box[::-1]
        if im.format in ("JPEG", "MPO"):  # a big photo is read at 1/2 … 1/8
            im.draft("RGB", (box[0] * 2, box[1] * 2))
        small = im.convert("RGB")
        small.thumbnail(box)
        try:
            small = ImageOps.exif_transpose(small)
        except Exception:  # noqa: BLE001
            turned = False
        out = io.BytesIO()
        small.save(out, "JPEG", quality=82)
        return out.getvalue(), *((h, w) if turned else (w, h))


def _box(w, h, px):
    if not px:
        return THUMB_W, THUMB_W * 3
    k = min(1, math.sqrt(px / (w * h)))
    return max(1, round(w * k)), max(1, round(h * k))


def is_animated(data):
    """An animated GIF (more than one frame)?"""
    try:
        with open_image(data) as im:
            return getattr(im, "n_frames", 1) > 1
    except Exception:
        return False


def video_thumb(url, px=None):
    """A frame as a jpeg, THUMB_W wide (px: at most that many pixels)."""
    width = THUMB_W if not px else \
        f"'trunc(iw*min(1,sqrt({int(px)}/(iw*ih)))/2)*2'"
    for seek in ("1", "0"):
        try:
            return _run([*LOCAL_INPUT, "-ss", seek, "-i", url, "-frames:v", "1",
                         "-vf", f"scale={width}:-2", "-f", "image2pipe",
                         "-vcodec", "mjpeg", "-q:v", "4", "pipe:1"],
                        timeout=120)
        except RuntimeError:
            continue
    return None


def video_length(url):
    """Seconds of a video, from ffmpeg's «Duration:» (it finds it in
    fragmented mp4 too, the input being seekable), or None."""
    exe = ffmpeg()
    if not exe:
        return None
    try:
        proc = subprocess.run([exe, "-hide_banner", *LOCAL_INPUT, "-i", url],
                              capture_output=True, timeout=60,
                              env=local_env(), creationflags=_NO_WINDOW)
    except (OSError, subprocess.TimeoutExpired):
        return None
    m = re.search(rb"Duration: (\d+):(\d\d):(\d\d(?:\.\d+)?)", proc.stderr)
    if not m:
        return None
    h, mi, s = m.groups()
    return round(int(h) * 3600 + int(mi) * 60 + float(s), 1)


def is_video_file(item):
    """A video blob (video, or a gif kept as mp4 / webm), not a picture."""
    return item.get("kind") in ("video", "gif") and \
        (item.get("ext") or "").lower() != "gif"


def ugoira_to_mp4(frames, delays):
    """Pixiv ugoira (separate frames + per-frame delays in ms) -> mp4.
    Frames are repeated on a common time grid so variable delays survive."""
    delays = [max(10, int(d)) for d in delays]
    step = reduce(math.gcd, delays)
    if 1000 / step > 60:
        step = 1000 / 60
    repeats = [max(1, round(d / step)) for d in delays]
    stream = b"".join(f * n for f, n in zip(frames, repeats))
    rate = f"{1000}/{step:g}" if isinstance(step, int) else "60"
    # told, not guessed: from a pipe ffmpeg doesn't recognise small plain
    # JPEGs ("Output file does not contain any stream")
    codec = {b"\xff\xd8": "mjpeg", b"\x89P": "png"}.get(stream[:2])
    if codec is None:
        raise ValueError("кадры анимации — не картинки")
    return _run([
        "-f", "image2pipe", "-framerate", rate,
        "-c:v", codec, "-i", "pipe:0",
        "-vf", "scale=trunc(iw/2)*2:trunc(ih/2)*2", "-pix_fmt", "yuv420p",
        "-c:v", "libx264", "-preset", "veryfast", "-crf", "17",
        "-movflags", "frag_keyframe+empty_moov+default_base_moof",
        "-f", "mp4", "pipe:1"], data=stream)


def video_to_gif(url):
    return _run([
        *LOCAL_INPUT, "-i", url, "-vf",
        "fps=20,scale='min(iw,720)':-2:flags=lanczos,split[a][b];"
        "[a]palettegen=stats_mode=diff[p];[b][p]paletteuse=dither=sierra2_4a",
        "-f", "gif", "pipe:1"])
