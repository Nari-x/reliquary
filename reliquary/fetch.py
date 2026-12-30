"""Sync liked/bookmarked posts into the vault, using gallery-dl as a library
(YouTube: yt-dlp, see ytdl.py). What each site offers lives in sites.py, the
parts of the work in sync/.

gallery-dl only extracts (urls + metadata); downloading is done here so the
bytes go straight into encrypted blobs. Its token cache is kept in memory,
so no credentials end up in %APPDATA%\\gallery-dl.
"""
import contextlib
import logging
import threading
import time
from urllib.parse import urlparse

from gallery_dl import config as gdl_config, exception

from . import gdl, netlog, ytdl
from .sites import OTHER, SITES, site_of
from .sync.files import Files, text_of
from .sync.grab import GB, MB, Grab
from .sync.importer import Importer
from .sync.plan import plan, plan_links, settings_mark
from .sync.playlists import Playlists
from .sync.probe import Probe
from .sync.runlog import SyncState, listening
from .sync.walk import AUTH_FAILED, FAILED, NOT_LET_IN, Collector
from .sync.youtube import Guest, Playlist, YouTube
from .vault import post_of

COUNTED_TTL = 30 * 60  # an estimate's list of files can be downloaded so long
# «Нет на сайте»: a full pass missing more than this share of a source's
# files (and more than GONE_MANY of them) looks like the site holding back
# (an outage, a limit on how far back it lists), not like deletions
GONE_SHARE = 0.2
GONE_MANY = 50
GONE_FEW = 5  # so many files a site may not have, however short the list is

log = logging.getLogger("reliquary")


def _files_word(n):
    if n % 10 == 1 and n % 100 != 11:
        return "файл"
    return "файла" if 2 <= n % 10 <= 4 and not 12 <= n % 100 <= 14 \
        else "файлов"


def configure(settings):
    gdl_config.clear()
    gdl_config.set(("cache",), "file", ":memory:")
    gdl_config.set(("extractor",), "proxy", settings.get("proxy") or None)
    gdl_config.set(("extractor",), "retries", 4)
    gdl_config.set(("extractor",), "timeout", 60)
    gdl_config.set(("extractor",), "input", False)  # there is nobody to type
    for site in SITES.values():
        site.configure(None)  # each source sets its own account's login


def forget_logins():
    configure({})
    gdl.forget()


class Syncer(Files, Grab, YouTube, Playlists, Probe, Importer):
    def __init__(self, vault, lend, relayer=None):
        self.vault = vault
        self.lend = lend  # App.lend: a file's address for ffmpeg
        # App: relay_open/close — YouTube streams ffmpeg reads through the app
        self.relayer = relayer
        self.state = SyncState()
        self.thread = None
        self.on_done = None  # called after a real run that saved something
        # the last estimate's files, by source: "Скачать посчитанное" takes
        # them without walking the likes again. Memory only (the files'
        # links and the sites' sessions), gone on lock and on any other run
        self.counted = None
        self.video_ran = None  # the last run's video limit: App.api_settings
        # --- of the run under way ---
        self.task = {}        # a job instead of the sites (see start)
        self.replay = None    # the list it is downloading now
        self.collect = None   # sources an estimate is counting into
        self.counting = None  # the files of the source being counted
        self.met = set()      # and all that were, of any source
        self.resets = {}      # vault.resets as they were when it began
        self.proxy = None
        # 0: no limit ("lines": how tall YouTube's videos may be)
        self.limits = {"video": 0, "free": 0, "post": {}, "lines": 0}
        self.guest = None     # youtube.Guest: how videos are asked for
        self.big_posts = set()  # skipped for size, logged once per post
        self.avg = {}         # usual file sizes (Files._averages)
        self.run_no = 0       # 0: not a run for the history
        self.position = 0     # files taken so far
        self.streak = 0       # known files in a row
        self.post_urls = ("", set())  # the current post's files

    def start(self, sites, full=False, dry=False, note=None, auto=False,
              job=None, counted=False):
        """sites: site ids and/or "authors". dry=True walks the same posts
        without downloading and only counts files and estimated size.
        job instead of sites: {"links": [url, …]} — those posts,
        {"files": [path, …], "delete": bool, "skip": [dir, …]} — an import
        from the computer, {"check": account id}, {"preview": url}.
        counted=True: what the last estimate found (its sites, see
        counted_info)."""
        if self.thread and self.thread.is_alive():
            return False
        replay = self.counted if counted and self.counted_info() else None
        if counted and replay is None:
            return False
        self.counted = None  # any run makes the list stale
        if replay:
            sites, full = replay["sites"], replay["full"]
        self.replay = replay["sources"] if replay else None
        self.collect = {} if dry and not job else None
        self.task, self.run_no = job or {}, 0
        self.state.reset()
        if note:
            self.state.say(note)
        self.state.dry = dry
        self.state.job = next(iter(self.task), None)
        self.state.auto = auto
        self.state.running = True
        self.state.started = time.time()
        proxy = (self.vault.settings or {}).get("proxy")

        def work():
            # a post, a redirect, a pasted link may point anywhere
            with netlog.fence(proxy):
                self._run(set(sites), full)
        self.thread = threading.Thread(target=work, daemon=True)
        self.thread.start()
        return True

    def stop(self):
        self.state.stop = True

    def wait(self, timeout=None):
        if self.thread:
            self.thread.join(timeout)

    def forget(self):
        """On lock: all that holds the sites' sessions (logins). Not under a
        run that hasn't ended yet: it needs them, and a token the site has
        given in place of the vault's is nowhere else (see _keep_login)."""
        self.counted = None
        if not self.state.running:
            forget_logins()

    def counted_info(self):
        """The last estimate's list, if it can still be downloaded as it
        is: {"n", "bytes", "left" (seconds), "walk" (sources that will be
        walked again: short-lived links)} or None."""
        c = self.counted
        if not c or not self.vault.unlocked or \
                time.time() - c["at"] > COUNTED_TTL or \
                c["mark"] != settings_mark(self.vault.settings or {}):
            return None
        files = [f for found, _ in c["sources"].values() for f in found]
        if not files:
            return None
        return {"n": len(files),
                "bytes": sum(size for _, _, (size, _), _ in files),
                "left": int(c["at"] + COUNTED_TTL - time.time()),
                "walk": c["walk"]}

    # --- a run ---------------------------------------------------------------

    def _run(self, sites, full):
        st = self.state
        try:
            with listening(st), gdl.stoppable(lambda: st.stop):
                self._work(sites, full)
        except Exception as exc:
            log.exception("sync failed")
            st.say(f"Ошибка: {exc}", "error")
        finally:
            self.replay = self.collect = self.counting = self.guest = None
            with contextlib.suppress(Exception):  # (locked by now)
                self._into_history()
            st.running = False
            st.finished = time.time()
        if st.new and not st.dry and self.on_done:
            try:
                self.on_done()
            except Exception as exc:
                st.say(f"После скачивания: {exc}", "error")

    def _work(self, sites, full):
        st, task = self.state, self.task
        self.resets = dict(self.vault.resets)  # before the settings
        settings = self.vault.settings
        configure(settings)
        self.proxy = settings.get("proxy") or None
        if "check" in task:
            return self._check_login(settings, task["check"])
        if "preview" in task:
            return self._preview(settings, task["preview"])
        mark = settings_mark(settings)
        self._begin(settings)
        todo = []
        if "files" in task:
            self._import(task["files"], task.get("delete"), task.get("skip"))
        else:
            todo, problems = plan_links(settings, task["links"]) \
                if "links" in task else plan(settings, sites)
            for line in problems:
                st.say(line, "error")
            if not todo:
                st.say("Нечего качать по этим ссылкам" if "links" in task else
                       "Нечего качать: проверь, что выбрано, и аккаунты",
                       "warning")
        for src in todo:
            if st.stop:
                break
            self._source(src, full)
        if st.dry:
            n = sum(e["n"] for e in st.est.values())
            size = sum(e["bytes"] for e in st.est.values())
            st.say(f"Подсчёт {'прерван' if st.stop else 'готов'}:"
                   f" {n} новых файлов, примерно {size / GB:.2f} ГБ", "done")
            if self.collect is not None and not st.stop:
                self.counted = {
                    "at": time.time(), "mark": mark, "sites": sorted(sites),
                    "full": full, "sources": self.collect,
                    "walk": sorted({site_of(s["site"]).title for s in todo
                                    if s["flag"] not in self.collect})}
            return
        st.say("Остановлено" if st.stop else "Готово", "done")
        if not task:  # an import or links don't move the schedule
            self.vault.set_meta(last_sync=time.time(), last_new=st.new)

    def _begin(self, settings):
        """What holds for the whole run, whatever is changed meanwhile."""
        self.limits = {
            "video": (settings.get("max_video_mb") or 0) * MB,
            "free": (settings.get("min_free_gb") or 0) * GB,
            "post": {site: int(p.get("max_post_files") or 0)
                     for site, p in settings["sites"].items()},
            "lines": settings["sites"]["youtube"]["quality"]}
        self.guest = Guest(self._stranger, self.state, SITES["youtube"].pace)
        self.big_posts, self.met, self.avg = set(), set(), self._averages()
        self.position = 0
        if not self.state.dry:
            self.video_ran = settings.get("max_video_mb") or 0
            self.run_no = self.vault.next_run()

    def _into_history(self):
        """Runs with nothing new would only clutter the history; a manual one
        is still kept when it hit errors or limits, an auto one is not (a
        dead link would add a row every hour)."""
        st = self.state
        if self.run_no and (st.new or (not st.auto
                                       and (st.failed or st.limited))):
            self.vault.add_run({
                "run": self.run_no, "started": st.started,
                "finished": time.time(), "auto": st.auto, "stopped": st.stop,
                "sources": dict(st.per_source), "new": st.new,
                "bytes": st.bytes, "failed": st.failed,
                "limited": st.limited, "skipped": st.skipped})
        self.vault.save_index(force=True)

    # --- one source ------------------------------------------------------------

    def _source(self, src, full):
        ctx = self._open(src, full)
        try:
            status = self._walk(src, ctx)
        finally:
            self._keep_login(ctx["site"], src["acc"])
        self._into_collection(src, ctx)
        self._close(src, ctx, status)

    @staticmethod
    def _ctx(src, **more):
        """What the files of a source need to know."""
        if src["origin"]:  # another site's link: the log of connections names it
            netlog.link_owner(urlparse(src["url"]).hostname, src["origin"])
        # a pasted link: the whole post every time, no "already synced" mark
        explicit = src["flag"] is None
        return {"site": site_of(src["site"]), "source": src["source"],
                "acc": (src["acc"] or {}).get("id", ""),
                "kinds": set(src["kinds"]), "origin": src["origin"],
                "explicit": explicit, "link": src["url"] if explicit else "",
                "stopped_early": False, "refused": None, "no_file": 0,
                # a playlist: the keys of all its videos, and its name
                "listed": None, "title": None, **more}

    def _open(self, src, full):
        st, label = self.state, src["label"]
        ctx = self._ctx(src, new=st.new, failed=st.failed, skipped=st.skipped)
        site = ctx["site"]
        flags = [] if ctx["explicit"] else \
            [f"{src['flag']}:{kind}" for kind in src["kinds"]]
        ctx["thorough"] = full  # «Полный проход» was asked for
        full = full or not flags or src["source"].startswith("list-") or \
            not all(self.vault.is_synced(f) for f in flags)
        if flags and not st.dry:
            # until this pass ends cleanly the source counts as not synced:
            # a stop / lock / crash midway leaves new likes below the cut,
            # and a quick run (stops after STREAK known files) never gets
            # there. Nor would it, after this one, to those of a kind that is
            # switched off now
            self.vault.mark_synced(
                [f"{src['flag']}:{kind}" for kind in site.kinds], False)
        replay, listed = (self.replay or {}).get(src["flag"]) or (None, None)
        ctx.update(flags=flags, full=full, replay=replay, listed=listed)
        st.source = label
        if replay is not None:
            st.say(f"{label}: посчитанное — {len(replay)} "
                   f"{_files_word(len(replay))}, без нового прохода")
        elif ctx["explicit"]:
            st.say(f"{label}: {src['url']}")
        else:
            st.say(f"{label}: {'полный проход' if full else 'новое'}"
                   f" ({', '.join(src['kinds'])})")
        # an estimate keeps what it finds where the links last (see
        # counted_info); the rest is walked again when downloading
        self.counting = [] if self.collect is not None and site.lasting_links \
            else None
        self.streak, self.post_urls = 0, ("", set())
        # «Нет на сайте»: a whole walk of the site's list notes every post it
        # gives (any of the chosen kinds), downloaded before or not
        if flags and full and replay is None and not st.dry \
                and site.engine != "ytdl" and site is not OTHER:
            ctx["seen"] = set()
        site.configure(src["acc"])
        site.prepare(src["source"])  # e.g. reposts only for "own"
        return ctx

    def _walk(self, src, ctx):
        """-> the status of the pass, gallery-dl's (0: no errors)"""
        if ctx["replay"] is not None:
            return self._replay(ctx)
        walk = self._walker(src, ctx)
        status = walk.run()
        if ctx.get("held") and not self.state.stop:
            # the last post of a site that doesn't count its files
            with contextlib.suppress(exception.StopExtraction):
                self._release(ctx)
        ctx["refused"] = walk.login_refused
        if ctx["acc"] and not self.state.stop:
            status = self._mark_login(src, ctx, walk, status)
        return status

    def _mark_login(self, src, ctx, walk, status):
        """The account's mark («Аккаунты»): «Вход устарел» / fine. A page that
        isn't its own (a whole author, a link) may be closed for another
        reason; there only the site's own word on the login counts."""
        own = not ctx["explicit"] and not src["source"].startswith("author-")
        if walk.known is False or own and walk.login_refused:
            self.vault.set_login(ctx["acc"], False, walk.login_refused)
            if not ctx["explicit"]:  # what a stranger is shown isn't all
                status |= AUTH_FAILED  # there is, however well it ended
        elif walk.known or own and not status:
            self._login_works(src["acc"], walk if own else None)
        return status

    def _login_works(self, acc, walk):
        """The account's mark says so. walk: through a list of its own, which
        tells the name YouTube's login window can't."""
        self.vault.set_login(acc["id"], True)
        site = SITES[acc["site"]]
        if walk and site.engine == "ytdl" and \
                site.account_name(acc) == site.nameless:
            user = walk.client.whose()
            if user:
                self._learnt(acc, "user", {
                    key: text_of(value, 120) for key, value in user.items()})

    def _close(self, src, ctx, status):
        """The pass is over: what it has shown, the marks it has earned."""
        st, label, flags = self.state, src["label"], ctx["flags"]
        fine = not status or \
            ctx["stopped_early"] and not status & AUTH_FAILED
        if not st.dry:
            st.per_source[label] = (st.per_source.get(label, 0)
                                    + st.new - ctx["new"])
        if self.counting is not None and fine and not st.stop:
            # a source that ended with errors is walked again: its failed
            # posts would get no new try from the list
            self.collect[src["flag"]] = self.counting, ctx["listed"]
        self.counting = None
        if st.stop:
            return
        if ctx.get("seen") is not None and not status and \
                not ctx["stopped_early"]:
            self._gone(src, ctx)
        if src["source"].startswith("author-") and not st.dry:
            self._author_run(src, ctx, status, fine)
        if not fine:
            # (any other reason for a refusal has just been said in words)
            hint = " — вход не принят, обнови его во вкладке «Аккаунты»" \
                if (ctx["refused"] or "").startswith(NOT_LET_IN) else ""
            st.say(f"{label}: завершилось с ошибкой (код {status}){hint}",
                   "error")
            return
        # a quick pass that ended normally keeps the source synced; a full one
        # only when all has come, so failed files get another full try next
        # time. A limit raised meanwhile: this run went by the old one, and
        # what it skipped is for the next, which has to walk everything
        raised = self.vault.resets.get(src["site"]) != \
            self.resets.get(src["site"])
        if flags and not st.dry and not raised and \
                (not ctx["full"] or self._all_came(ctx)):
            self.vault.mark_synced(flags)

    def _all_came(self, ctx):
        """Is there nothing for another full pass to try? The files a site has
        no more it won't have the next time either; but if that is said of
        many at once, it may be the site that is out of order."""
        st, gone = self.state, ctx["no_file"]
        failed = st.failed - ctx["failed"]
        files = failed + st.new - ctx["new"] + st.skipped - ctx["skipped"]
        return failed == gone and gone <= max(GONE_FEW, files * GONE_SHARE)

    def _gone(self, src, ctx):
        """After a clean full pass: the source's files whose post it no
        longer lists are «Нет на сайте» (the author deleted the post or the
        account, or the like was taken back); listed again — the mark goes.
        A pass listing far less than the vault holds marks nothing."""
        seen, say = ctx["seen"], self.state.say
        author = src["source"].startswith("author-")  # any login may serve
        mine = [i for i in self.vault.items()
                if i["site"] == src["site"] and i.get("source") == src["source"]
                and i.get("kind") in ctx["kinds"]
                and (author or i.get("account", "") == ctx["acc"])]
        lost = [i for i in mine if post_of(i) not in seen]
        back = [i["key"] for i in mine if i.get("gone") and post_of(i) in seen]
        fresh = [i["key"] for i in lost if not i.get("gone")]
        if fresh and (not seen or len(lost) > GONE_MANY
                      and len(lost) > len(mine) * GONE_SHARE):
            say(f"{src['label']}: сайт показал меньше, чем есть в "
                f"сейфе (не нашлось {len(lost)} из {len(mine)}) — "
                "похоже на сбой или предел сайта, отметки «Нет на "
                "сайте» не ставлю", "warning")
            fresh = []
        if fresh or back:
            self.vault.mark_gone(fresh, back, time.time())
        if fresh:
            say(f"{src['label']}: больше нет на сайте — {len(fresh)} "
                f"{_files_word(len(fresh))} (фильтр «Нет на сайте» в галерее)",
                "warning")
        if back:
            say(f"{src['label']}: снова на сайте — {len(back)} "
                f"{_files_word(len(back))}")

    def _author_run(self, src, ctx, status, fine):
        """Its row in «Авторы целиком»: when, how many new, how many in the
        vault, an error in words, the name its posts give."""
        key = f"{src['site']}:{src['source'][len('author-'):]}"
        old = self.vault.author_run(key) or {}
        why = "" if fine else ctx["refused"] or \
            f"ошибка (код {status}) — подробности в журнале"
        self.vault.set_author_run(key, {
            "at": time.time(), "new": self.state.new - ctx["new"],
            "files": sum(1 for i in self.vault.items()
                         if i["site"] == src["site"]
                         and i.get("source") == src["source"]),
            "ok": fine, "why": why,
            "name": text_of(ctx.get("name"), 120) or old.get("name") or ""})

    # --- the ways to walk ---------------------------------------------------------

    def _replay(self, ctx):
        """An estimate's files of one source, without walking the site:
        the same checks as on the walk (saved since? limits? disk?)."""
        ctx = dict(ctx, full=True)  # no "N saved in a row" stop on a list
        try:
            for file in ctx["replay"]:
                if self.state.stop:
                    break
                self._take(ctx, *file)
        except exception.StopExtraction:
            pass
        except ytdl.Enough as exc:
            self.state.say(f"YouTube: {exc}", "error")
            return FAILED
        return 0

    def _walker(self, src, ctx):
        """What will go through the source's list."""
        if ctx["site"].engine == "ytdl":
            return self._tube(src, ctx)
        return Collector(
            src["url"],
            lambda url, kw, extr: self._file(ctx, url, kw, extr),
            lambda kw: self._post(ctx, kw))

    def _first(self, site, acc, source, url, wanted):
        """Up to the first file wanted(its address, what is known of it) has
        something to say about -> (that, or None; the walk)"""
        found = []

        def look(file_url, kw, _=None):
            if not self.state.stop and not found:
                answer = wanted(file_url, kw)
                if answer is None:
                    return
                found.append(answer)
            raise exception.StopExtraction()

        site.configure(acc)
        site.prepare(source)
        walk = Collector(url, look) if site.engine != "ytdl" else Playlist(
            lambda: self._youtube(acc), [(url, None)],
            lambda entry, _: look("", entry))
        try:
            walk.run()
        finally:
            self._keep_login(site, acc)
        return found[0] if found else None, walk

    def _keep_login(self, site, acc):
        """Save a token the site replaced during the run (DeviantArt)."""
        try:
            changed = site.after_run(acc)
            if changed:
                self._learnt(acc, "fields", changed)
        except Exception as exc:
            self.state.say(f"{site.title}: не сохранился новый токен входа "
                           f"({exc}) — может понадобиться войти заново",
                           "error")

    def _learnt(self, acc, part, new):
        """What a run found out of an account goes into its "fields" or its
        "user"."""
        self._rewrite(acc, part, lambda old: {**(old or {}), **new})

    def _rewrite(self, acc, part, change):
        """A part of an account's record, as it is now: it may have been
        changed since the run began."""
        self.vault.update_settings({"accounts": [
            dict(a, **{part: change(a.get(part))})
            if a["id"] == acc["id"] else a
            for a in self.vault.settings["accounts"]]})
        acc[part] = change(acc.get(part))  # for its next source
