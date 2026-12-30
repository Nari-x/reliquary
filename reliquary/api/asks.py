"""What the page sends, checked: a wrong value is answered in words."""
import os


class ApiError(Exception):
    """An answer for the user to read, instead of what was asked for."""

    def __init__(self, message, status=400):
        Exception.__init__(self, message)
        self.status = status


def bad(name):
    return ApiError(f"Неверное значение: {name}")


def within(value, lo, hi):
    """Is it a number (no True, no text) from lo to hi?"""
    return isinstance(value, (int, float)) and not isinstance(value, bool) \
        and lo <= value <= hi


def whole(value, name, lo, hi):
    """A whole number, moved to the nearest one between lo and hi."""
    try:
        number = int(value)
    except (TypeError, ValueError):
        raise bad(name) from None
    return max(lo, min(hi, number))


def keys_of(body):
    keys = body.get("keys") or []
    if not isinstance(keys, list) or not all(isinstance(k, str) for k in keys):
        raise bad("keys")
    return keys


def inside(path, folder):
    """Is path the folder itself or somewhere inside it?"""
    try:
        return os.path.normcase(os.path.commonpath([path, folder])) \
            == os.path.normcase(folder)
    except ValueError:  # different drives
        return False
