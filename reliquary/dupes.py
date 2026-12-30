"""Repeats: copies of one picture that came more than once, and variants of
one (a mark on it, other colours, another face).

Found in two steps. A 64-bit hash of each preview, kept with the file, tells
in a moment which of a hundred thousand pictures may be alike (Finder.near).
It knows no more than 9x8 dots, though: eyes that are closed now, a mark in a
corner, even somebody else in the middle of the same white page are nothing to
it. So what it finds is looked at once more, a preview laid over the other
(Look): what is told to be a copy may go to the trash without anybody looking.
"""
import io
from collections import Counter, defaultdict
from functools import lru_cache
from itertools import chain, combinations, product
from operator import itemgetter

from PIL import Image, ImageChops, ImageStat

from .vault import post_of

NOTHING = "x", "0" * 16  # no hash; that of a blank preview
QUARTER = 0xFFFF
BITS = 7  # as far apart as two hashes may be
WORK = 20_000_000  # times to compare two hashes: about two seconds
MOST = 100_000  # pairs to look at, the closest first
SECONDS = .5  # a video saved twice may be a frame or two longer
SAME, LIKE = "same", "like"


def dhash(jpeg):
    with Image.open(io.BytesIO(jpeg), formats=("JPEG",)) as im:
        # tobytes(): one byte per pixel in mode "L" (getdata() goes away in
        # Pillow 14)
        px = im.convert("L").resize((9, 8), Image.LANCZOS).tobytes()
    bits = 0
    for row in range(8):
        for col in range(8):
            bits = bits << 1 | (px[row * 9 + col] > px[row * 9 + col + 1])
    return f"{bits:016x}"


def ensure_hashes(vault):
    """Hash thumbnails of items saved before hashing existed."""
    missing = [i for i in vault.items() if i.get("thumb") and not i.get("phash")]
    done = {}
    for item in missing:
        try:
            with vault.open_blob(item["thumb"]) as r:
                h = dhash(r.read_all())
        except Exception:
            h = "x"  # unreadable thumb: don't retry every time
        done[item["key"]] = {"phash": h}
        if len(done) >= 2000:  # one index write per batch, not per file
            vault.update_each(done)
            done = {}
    vault.update_each(done)


class Look:
    """A preview made small in two ways, to be laid over another one."""

    def __init__(self, jpeg):
        with Image.open(io.BytesIO(jpeg), formats=("JPEG",)) as im:
            im = im.convert("RGB")
        self.fine = im.resize((64, 64), Image.BOX)
        # a picture with next to nothing on it has to be nearer to another:
        # all there is to see on it is no more than a shade
        self.limit = min(18, max(hi - lo for lo, hi in
                                 self.fine.getextrema()) / 4)
        light, *tones = im.resize((32, 32), Image.BOX).convert("YCbCr").split()
        levels = light.histogram()
        page = levels.index(max(levels))  # an empty background tells nothing
        self.busy = light.point([255 * (abs(v - page) > 6)
                                 for v in range(256)])
        # brighter or paler all over: no matter
        stat = ImageStat.Stat(light)
        self.light = _spread(light, stat.mean[0], 50 / max(stat.stddev[0], 1))
        strong = sum(s.var[0] + (s.mean[0] - 128) ** 2
                     for s in map(ImageStat.Stat, tones)) ** .5
        self.gray = strong < 4  # it may be the sketch of a coloured one
        self.tones = [_spread(t, 128, 30 / max(strong, 1)) for t in tones]

    def same(self, other):
        """The same in every dot: a copy. (Blank ones never are.)"""
        off = ImageChops.difference(self.fine, other.fine).getextrema()
        return max(hi for _, hi in off) < min(self.limit, other.limit)

    def like(self, other):
        """The same in most of what there is to see: a variant."""
        busy = ImageChops.lighter(self.busy, other.busy)

        def near(off, limit):
            dots = off.histogram(busy)
            return sum(dots[:limit + 1]) > .7 * sum(dots)
        return near(ImageChops.difference(self.light, other.light), 12) and (
            self.gray or other.gray or near(ImageChops.lighter(*map(
                ImageChops.difference, self.tones, other.tones)), 16))


def _spread(im, middle, times):
    """Its levels, that many times as far from their middle; that is 128."""
    return im.point([round(max(0, min(255, 128 + (v - middle) * times)))
                     for v in range(256)])


class Finder:
    """One search. preview(item) gives the jpeg of its preview, or None. kept:
    groups of keys that are to stay beside each other («Оставить обе»). seen:
    what was told of pairs before, {(preview, preview): SAME, LIKE or None}."""

    def __init__(self, items, preview, kept=(), seen=None):
        self.pool = sorted(
            (i for i in items if (i.get("phash") or "x") not in NOTHING),
            key=self.worth, reverse=True)  # the best first
        self.preview, self.seen = preview, {} if seen is None else seen
        self.look = lru_cache(3000)(self._look)  # ~50 MB
        # the files of one post stand beside each other because they are not
        # the same; and so do those that the user has kept
        self.beside = [{post_of(i)} for i in self.pool]
        numbers = {i["key"]: n for n, i in enumerate(self.pool)}
        for group in map(frozenset, kept):
            for key in group & numbers.keys():
                self.beside[numbers[key]].add(group)

    @staticmethod
    def worth(item):
        return (item.get("w") or 0) * (item.get("h") or 0), \
            item.get("size") or 0

    def _look(self, n):
        try:
            jpeg = self.preview(self.pool[n])
            return Look(jpeg) if jpeg else None
        except (OSError, SyntaxError, ValueError):  # a damaged one
            return None

    # --- the first step

    def near(self):
        """(bits, a, b): pairs within BITS of each other, some come up twice;
        a is the better one. Of the four quarters of two such hashes one
        differs in a single bit at most, so only pictures with the same
        quarter, or one a bit away, are ever compared: not n^2. What many
        have in common (an empty top, on any white page) comes last, and
        beyond WORK it is left out: copies meet in another quarter, too."""
        hashes = [int(i["phash"], 16) for i in self.pool]
        meetings = []
        for shift in (0, 16, 32, 48):
            same = defaultdict(list)
            for n, h in enumerate(hashes):
                same[h >> shift & QUARTER].append(n)
            for quarter, members in same.items():
                others = [n for bit in range(16) if not quarter >> bit & 1
                          for n in same.get(quarter | 1 << bit, ())]
                times = len(members) * ((len(members) - 1) / 2 + len(others))
                if times:
                    meetings.append((times, members, others))
        left = WORK
        for times, members, others in sorted(meetings, key=itemgetter(0)):
            left -= times
            if left < 0:
                break
            for a, b in chain(combinations(members, 2),
                              product(members, others)):
                bits = (hashes[a] ^ hashes[b]).bit_count()
                if bits <= BITS:
                    yield (bits, a, b) if a < b else (bits, b, a)

    def pairs(self):
        """What is worth a second look, the closest first."""
        found = [set() for _ in range(BITS + 1)]
        for bits, a, b in self.near():
            if len(found[bits]) < MOST and not self.apart(a, b) \
                    and self.pool[a]["kind"] == self.pool[b]["kind"]:
                found[bits].add((a, b))
        return [pair for some in found for pair in sorted(some)][:MOST]

    def apart(self, a, b):
        return not self.beside[a].isdisjoint(self.beside[b])

    # --- the second

    def told(self, a, b):
        pair = self.pool[a]["thumb"], self.pool[b]["thumb"]
        if pair not in self.seen:
            self.seen[pair] = self._compare(a, b)
        return self.seen[pair]

    def _compare(self, a, b):
        """Of a video a single picture is known, and many a one begins like
        another: at the most a variant, and only if it is as long."""
        still = self.pool[a]["kind"] == "image"
        first, second = (self.pool[n].get("duration") for n in (a, b))
        if not still and first and second and abs(first - second) > SECONDS:
            return None
        one, two = self.look(a), self.look(b)
        if not one or not two:
            return None
        return SAME if still and one.same(two) \
            else LIKE if one.like(two) else None

    # --- what comes of it

    def groups(self):
        """-> (copies, variants): groups of files, the newest group first, in
        each the file that should stay first."""
        same, alike = defaultdict(list), defaultdict(list)
        for a, b in self.pairs():
            told = self.told(a, b)
            if told:
                alike[a].append(b)
            if told == SAME:
                same[a].append(b)
        copies = self._gather(same, set())
        for group in copies:  # the first stands for all of them from now on
            self.beside[group[0]] = set().union(
                *(self.beside[n] for n in group))
        variants = self._gather(alike, {n for g in copies for n in g[1:]})
        stays = self._stays(copies)
        for group in copies:
            best = stays[group[0]]
            group.remove(best)
            group.insert(0, best)
        variants = [[stays.get(n, n) for n in g] for g in variants]
        return tuple(sorted(([self.pool[n] for n in g] for g in groups),
                            key=lambda g: max(i.get("order", 0) for i in g),
                            reverse=True) for groups in (copies, variants))

    def _gather(self, links, out):
        """Each of the best files with what is linked to it, so that nothing
        gets into a group by way of another one. out: numbers to leave out."""
        groups = []
        for a in sorted(links):
            if a in out:
                continue
            group = [a]
            for b in sorted(links[a]):
                if b not in out and not any(self.apart(b, m) for m in group):
                    group.append(b)
            if len(group) > 1:
                groups.append(group)
                out.update(group)
        return groups

    def _stays(self, copies):
        """{the first of a group: the one that stays}: of those that are as
        good as the first one with a link to its post, and of two albums the
        files of the same one each time, so that it stays whole."""
        weight = Counter()
        for n in (n for group in copies for n in group):
            weight[post_of(self.pool[n])] += self.pool[n].get("size") or 0

        def rank(n):
            item = self.pool[n]
            return item["site"] != "local", weight[post_of(item)], -n
        stays = {}
        for group in copies:
            dots, size = self.worth(self.pool[group[0]])
            good = [n for n in group if self.worth(self.pool[n])
                    >= (dots, size * .95)]
            stays[group[0]] = max(good, key=rank)
        return stays
