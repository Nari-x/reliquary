"""The libraries Reliquary runs on: exact versions, hashes, known holes.

    python tools/deps.py audit   # ask OSV about every installed library
    python tools/deps.py lock    # write requirements.lock (versions + sha256)
    python tools/deps.py diff    # installed vs requirements.lock, no network

requirements.txt names what the app needs and the oldest safe versions.
requirements.lock is the exact set it was tested with — every library the
first file pulls in, pinned, with the sha256 of each file PyPI serves for
that version. Installing from it takes nothing else:

    python -m pip install --require-hashes -r requirements.lock

`--build` works on requirements-build.txt / .lock instead: PyInstaller, which
only tools/build.py needs (run it with that build's own Python).

The lock is made from what is installed here (Windows, this Python), so it
describes this platform. Only package names and versions are sent out:
to pypi.org (lock) and api.osv.dev (audit).
"""
import argparse
import json
import os
import re
import sys
import urllib.request
from importlib import metadata

try:  # pip carries its own copy; a separate `packaging` may be missing
    from packaging.requirements import Requirement
except ImportError:
    from pip._vendor.packaging.requirements import Requirement

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
WANTED = os.path.join(ROOT, "requirements.txt")
LOCK = os.path.join(ROOT, "requirements.lock")


def norm(name):
    return re.sub(r"[-_.]+", "-", name).lower()


def wanted():
    with open(WANTED, encoding="utf-8-sig") as f:
        return [Requirement(line.split("#")[0].strip()) for line in f
                if line.split("#")[0].strip()]


def installed():
    """{name: version} of requirements.txt and everything it pulls in on
    this machine (markers decide: pywebview needs pythonnet on Windows
    only). Extras nobody asked for are left out."""
    found, missing = {}, []
    todo = [(r, ()) for r in wanted()]
    while todo:
        req, _ = todo.pop()
        name = norm(req.name)
        if name in found:
            continue
        try:
            dist = metadata.distribution(req.name)
        except metadata.PackageNotFoundError:
            missing.append(req.name)
            continue
        found[name] = dist.version
        for line in dist.requires or []:
            dep = Requirement(line)
            extras = req.extras or {""}
            if dep.marker is None or any(
                    dep.marker.evaluate({"extra": e}) for e in extras):
                todo.append((dep, ()))
    return dict(sorted(found.items())), missing


def fetch(url, body=None):
    req = urllib.request.Request(
        url, data=json.dumps(body).encode() if body is not None else None,
        headers={"Content-Type": "application/json",
                 "User-Agent": "reliquary-deps"})
    with urllib.request.urlopen(req, timeout=30) as r:
        return json.load(r)


def read_lock():
    """{name: version} from requirements.lock ({} when there is none)."""
    if not os.path.exists(LOCK):
        return {}
    with open(LOCK, encoding="utf-8") as f:
        return {norm(m[1]): m[2] for m in
                re.finditer(r"^([A-Za-z0-9_.-]+)==(\S+)", f.read(), re.M)}


def cmd_lock(_):
    found, missing = installed()
    if missing:
        sys.exit("not installed: " + ", ".join(missing))
    out = ["# Made by `python tools/deps.py lock` — do not edit by hand.",
           f"# Python {sys.version_info[0]}.{sys.version_info[1]}, "
           f"{sys.platform}. Install:",
           "#   python -m pip install --require-hashes -r requirements.lock",
           ""]
    for name, version in found.items():
        files = fetch(f"https://pypi.org/pypi/{name}/{version}/json")["urls"]
        hashes = sorted({f["digests"]["sha256"] for f in files
                         if not f.get("yanked")})
        if not hashes:
            sys.exit(f"{name} {version}: PyPI has no files for it")
        out.append(f"{name}=={version} \\")
        out += [f"    --hash=sha256:{h}" + (" \\" if h != hashes[-1] else "")
                for h in hashes]
        print(f"  {name} {version}: {len(hashes)} files")
    with open(LOCK, "w", encoding="utf-8", newline="\n") as f:
        f.write("\n".join(out) + "\n")
    print(f"{len(found)} libraries -> {os.path.relpath(LOCK, ROOT)}")


def cmd_diff(_):
    found, missing = installed()
    locked = read_lock()
    if not locked:
        sys.exit("no requirements.lock yet: python tools/deps.py lock")
    bad = [f"  {n}: installed {found.get(n, '—')}, locked {locked.get(n, '—')}"
           for n in sorted(set(found) | set(locked))
           if found.get(n) != locked.get(n)]
    bad += [f"  {n}: not installed" for n in missing]
    print("\n".join(bad) if bad else
          f"installed = requirements.lock ({len(found)} libraries)")
    return 1 if bad else 0


def cmd_audit(_):
    found, missing = installed()
    names = list(found)
    res = fetch("https://api.osv.dev/v1/querybatch", {"queries": [
        {"package": {"name": n, "ecosystem": "PyPI"}, "version": found[n]}
        for n in names]})["results"]
    holes = 0
    for name, r in zip(names, res):
        ids = [v["id"] for v in r.get("vulns") or []]
        holes += bool(ids)
        print(f"  {'!!' if ids else 'ok'} {name} {found[name]}"
              + ("  " + ", ".join(ids) if ids else ""))
    for name in missing:
        print(f"  ?? {name}: not installed")
    locked = read_lock()
    if locked and locked != found:
        print("note: installed differs from requirements.lock "
              "(python tools/deps.py diff)")
    print(f"{len(names)} libraries, with known vulnerabilities: {holes}"
          + ("  -> https://osv.dev/vulnerability/<id>" if holes else ""))
    return 1 if holes or missing else 0


def main():
    global WANTED, LOCK
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    sub = ap.add_subparsers(dest="cmd", required=True)
    for name, fn in (("audit", cmd_audit), ("lock", cmd_lock),
                     ("diff", cmd_diff)):
        sub.add_parser(name).set_defaults(fn=fn)
    ap.add_argument("--build", action="store_true",
                    help="requirements-build instead of requirements")
    args = ap.parse_args()
    if args.build:
        WANTED, LOCK = (os.path.join(ROOT, "requirements-build" + x)
                        for x in (".txt", ".lock"))
    sys.exit(args.fn(args) or 0)


if __name__ == "__main__":
    main()
