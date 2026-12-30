"""Smoke tests: python tests/smoke.py               # all, one after another
                python tests/smoke.py -j 6          # in 6 processes at once
                python tests/smoke.py vaults name…  # only these topics or tests

They stand by topic in test_<topic>.py, what they share is in common.py.
Everything runs in a temporary folder; the real vault/ is never touched and
nothing goes to the internet.
"""
import glob
import importlib
import os
import re
import shutil
import subprocess
import sys
import time
import traceback

HERE = os.path.dirname(os.path.abspath(__file__))


def read_names():
    """{topic: its tests}, from the files as they stand: nothing is run."""
    found = {}
    for path in sorted(glob.glob(os.path.join(HERE, "test_*.py"))):
        with open(path, encoding="utf-8") as f:
            found[os.path.basename(path)[5:-3]] = re.findall(r"^@test\ndef (\w+)", f.read(), re.M)
    return found


def run(name, fn, skip):
    """-> how it went ("ok", "skip", "FAIL"), and why"""
    try:
        fn()
    except skip as exc:
        return "skip", f"needs {exc}"
    except Exception as exc:  # noqa: BLE001 (a test runner reports everything)
        # where in the tests it broke: a bare "AssertionError:" says nothing
        at = next((f"{os.path.basename(f.filename)}:{f.lineno}"
                   for f in reversed(traceback.extract_tb(exc.__traceback__))
                   if os.path.dirname(f.filename) == HERE), "?")
        return "FAIL", f"{exc.__class__.__name__}: {exc} ({at})"
    return "ok", ""


def run_all(topics, names):
    import common
    for topic, its in topics.items():
        if not names.isdisjoint(its):
            importlib.import_module("test_" + topic)
    counts = dict.fromkeys(("ok", "skip", "FAIL"), 0)
    for name, fn in common.TESTS.items():
        if name in names:
            how, why = run(name, fn, common.Skip)
            counts[how] += 1
            print(f"{how:6}{name}" + (f": {why}" if how == "skip" else f"\n      {why}" if why else ""), flush=True)
    time.sleep(0.2)
    shutil.rmtree(common.tmp, ignore_errors=True)
    return counts


def run_at_once(names, count):
    """Each process takes every Nth test and has a temporary folder of its own."""
    options = [f"-W{w}" for w in sys.warnoptions]
    runs = [subprocess.Popen(
        [sys.executable, *options, __file__, *names[n::count]], stdout=subprocess.PIPE,
        env=dict(os.environ, PYTHONIOENCODING="utf-8")) for n in range(min(count, len(names)))]
    lines = [line for r in runs for line in r.communicate()[0].decode("utf-8").splitlines()]
    counts = {how: sum(line.startswith(f"{how:6}") for line in lines) for how in ("ok", "skip", "FAIL")}
    print("\n".join(line for line in lines if line.strip() and not line.startswith("ok    ")
                    and not re.match(r"\d+ of \d+ passed", line)))
    return counts


def main(args):
    sys.stdout.reconfigure(errors="backslashreplace")  # a failure may speak of «▶»
    count = 1
    if "-j" in args:
        at = args.index("-j")
        count = int(args[at + 1])
        del args[at:at + 2]
    topics = read_names()
    every = [name for its in topics.values() for name in its]
    unknown = [a for a in args if a not in topics and a not in every]
    if unknown:
        sys.exit(f"no such topic or test: {', '.join(unknown)}")
    names = [name for topic, its in topics.items() for name in its
             if not args or topic in args or name in args]
    counts = run_at_once(names, count) if count > 1 else run_all(topics, set(names))
    print(f"\n{counts['ok']} of {len(names)} passed" + (f", {counts['skip']} skipped" if counts["skip"] else ""))
    # one that never came to an end (its process died) is no success either
    sys.exit(0 if counts["ok"] + counts["skip"] == len(names) else 1)


if __name__ == "__main__":
    main(sys.argv[1:])
