"""A site's cookies as a whole, for the sites that know a login by several of
them (YouTube, TikTok): the text of a browser's cookies.txt, Netscape's.
"""
import http.cookiejar
import re


def _of(domain, host):
    return ("." + domain).endswith("." + host)


def pack(cookies, host):
    """The cookies of a login window (logins.Cookie), host's own -> a text"""
    lines = ["# Netscape HTTP Cookie File"]
    for c in cookies:
        if not _of(c.domain, host) or \
                re.search(r"[\t\r\n]", c.name + c.value + c.path):
            continue
        lines.append("\t".join((
            ("#HttpOnly_" if c.http_only else "") + c.domain,
            "TRUE" if c.domain.startswith(".") else "FALSE", c.path,
            "TRUE" if c.secure else "FALSE", str(int(c.expires or 0)),
            c.name, c.value)))
    return "\n".join(lines) + "\n"


def unpack(text):
    """-> [http.cookiejar.Cookie], of whatever sites are there"""
    out = []
    for line in (text or "").splitlines():
        line = line.strip()
        http_only = line.startswith("#HttpOnly_")
        if http_only:
            line = line[len("#HttpOnly_"):]
        if not line or line.startswith("#"):
            continue
        parts = line.split("\t")
        if len(parts) != 7:
            continue
        domain, _, path, secure, expires, name, value = parts
        expires = int(expires) if expires.isdigit() else 0
        out.append(http.cookiejar.Cookie(
            0, name, value, None, False, domain, True,
            domain.startswith("."), path, True, secure.upper() == "TRUE",
            expires or None, not expires, None, None,
            {"HttpOnly": None} if http_only else {}))
    return out


def living(text, host):
    """{name: value} of host's own cookies that are still good"""
    return {c.name: c.value for c in unpack(text)
            if _of(c.domain, host) and not c.is_expired()}
