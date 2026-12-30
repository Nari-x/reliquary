"""YouTube: how its lists are read and its videos asked for, how tall they may
be, and which of them are Shorts."""
import time
from types import SimpleNamespace as NS
from unittest.mock import patch

from common import (LL, a_fan, a_server, a_tube, blob_files, cookie, opened, raises, run, take, test, until, wait_for)
from reliquary import defaults, ytdl
from reliquary.sites import SITES
from reliquary.sync import grab, youtube
from reliquary.sync.youtube import MIXED, WITHOUT_SHORTS, Playlist, Shorts

MB = grab.MB


def whose_login_it_is(client, says, text):
    """From the top of its own list, or from the menu under the avatar"""
    me = {"accountName": {"simpleText": "Ink Fan"}, "channelHandle": {"runs": [{"text": "@ink"}, {"text": "fan"}]}}
    menu, asked = {"multiPageMenuRenderer": {"header": {"activeAccountHeaderRenderer": me}}}, []

    def api(address, *_):
        asked.append(address)
        return {"actions": [{"openPopupAction": {"popup": menu}}]}
    client.ydl.get_info_extractor = lambda name: NS(
        _call_api=api, _get_text=text, get_temp_id=lambda url: None)
    says["mine"] = {"channel": "Fan", "uploader_id": "@fan", "channel_id": "UC1", "entries": [{"id": "a"}]}
    next(client.entries("mine"))
    assert client.whose() == {"id": "UC1", "account": "fan", "name": "Fan"} and not asked
    assert not list(client.entries("empty")) and client.whose() is None and not asked  # nobody is logged in
    client.login = True
    assert client.whose() == {"id": "", "account": "inkfan", "name": "Ink Fan"} and asked == ["account/account_menu"]
    del me["channelHandle"]
    assert client.whose() == {"id": "", "account": "", "name": "Ink Fan"}
    del menu["multiPageMenuRenderer"]["header"]  # a guest's
    assert client.whose() is None


@test
def a_youtube_list_comes_video_by_video():
    """yt-dlp lists it, newest first, and finds the streams of each video;
    the same limits, counters and marks as with every other site."""
    app = a_fan("youtube", max_video_mb=50)
    stop = {}
    videos = {
        "new": {"channel": "Chan", "upload_date": "20260102", "width": 640, "height": 360},
        "big": {"filesize": 60 * MB},  # over the limit by its streams
        "gone": ytdl.Refused("видео закрыто автором"),
        "old": {"ext": "exe", "while": lambda: stop and app.api_sync_stop(None)}}
    lists = {LL: [("new", 30), ("long", 5 * 3600), ("big", None), ("gone", None), ("old", None)]}
    with a_tube(lists, videos) as asked:
        # counted by its minutes, when the list tells them
        with patch.object(SITES["youtube"], "pace", 12):
            app.syncer.start(["youtube"], dry=True)
            st = wait_for(app.syncer)
        assert st.est["video"] == {"n": 4, "bytes": int(6.5 * MB) + 3 * 20 * MB}, st.est
        assert st.snapshot()["est_time"] == 4 * 12
        assert st.limited == 1 and not opened(asked)  # five hours: too much with the sound alone
        st, log = run(app, "youtube")
        assert (st.new, st.limited, st.failed) == (2, 2, 1), log
        assert opened(asked) == ["new", "big", "gone", "old"]
        assert any("watch?v=gone: видео закрыто автором" in line for line in log), log
        new, old = app.vault.item("yt:new:1"), app.vault.item("yt:old:1")
        assert new["date"] == "2026-01-02T00:00:00" and new["author"] == "Chan" and new["w"] == 640
        assert new["text"] == "new in the list" and new["order"] > old["order"] and new["kind"] == "video"
        assert new["ext"] == old["ext"] == "mp4"  # never what a site calls it
        with app.vault.open_blob(new["blob"]) as r:
            assert r.read_all() == b"video bytes"
        # stopped half way through a video: not a trace of it, and the pass
        # isn't one that has seen everything
        app.api_delete({"keys": ["yt:old:1"]})
        app.api_trash({"action": "empty"})
        app.api_trash({"action": "unblock"})
        before, stop["now"] = blob_files(app.vault.root), True
        st, log = run(app, "youtube", full=True)
        assert st.new == 0 and log[-1] == "Остановлено", log
        assert blob_files(app.vault.root) == before and not app.vault.has("yt:old:1")
        assert app.vault.index["runs"][-1]["stopped"]
        # a list that can't be had: the log says why
        lists[LL] = ZeroDivisionError("division by zero")
        assert "YouTube: division by zero" in run(app, "youtube")[1]
    app.shutdown()


@test
def shorts_are_told_from_videos():
    """By the same list without them: the length says it of the long ones only."""
    def told(whole, others):
        shorts, asked = Shorts(iter({"id": v} for v in others)), []
        for vid, seconds in whole:
            asked.append(shorts.kind({"id": vid, "duration": seconds}))
        return asked, shorts

    v, s = "video", "short"
    assert told([("a", 50), ("s1", 50), ("b", 900), ("s2", None), ("c", 180)], "abc")[0] == [v, s, v, s, v]
    # one that came to the list meanwhile, one that left it
    assert told([("a", 50), ("s1", 50), ("b", 60)], ["new", "a", "b"])[0] == [v, s, v]
    assert told([("a", 50), ("s1", 50), ("b", 60)], ["b"])[0] == [s, s, v]
    # nothing in it, or it breaks off: can't tell. The long ones never were any
    assert told([("a", 50), ("b", 500)], [])[0] == [None, v]
    broken = Shorts(iter({"id": v} if v else 1 / 0 for v in ("a", "")))
    assert [broken.kind({"id": n, "duration": 9}) for n in "abc"] == [v, None, None]
    # it is read no further than the list itself has come (100 are a request)
    ahead = iter([{"id": str(n)} for n in range(500)])
    shorts = Shorts(ahead)
    assert [shorts.kind({"id": n, "duration": 9}) for n in ("0", "s1", "s2")] == [v, s, s]
    assert int(next(ahead)["id"]) <= 3 + youtube.LATE
    many = Shorts(iter({"id": str(n)} for n in range(500)))
    assert all(many.kind({"id": str(n), "duration": 9}) == v for n in range(500))


@test
def videos_and_shorts_are_a_choice_each():
    whole = [("v1", 60), ("s1", 50), ("v2", 900), ("s2", None)]
    lists = {LL: whole, LL + WITHOUT_SHORTS: [("v1", 60), ("v2", 900)]}
    app = a_fan("kinds")

    def saved():
        return sorted(i["post_id"] for i in app.vault.items())
    with a_tube(lists) as asked:
        # counted apart; a Short without a length is an average one
        st, _ = run(app, "youtube", dry=True)
        assert st.est == {"video": {"n": 2, "bytes": 16 * 13 * MB},
                          "short": {"n": 2, "bytes": int(50 / 60 * 13 * MB) + int(48 / 60 * 13 * MB)}}, st.est
        app.api_settings({"max_video_mb": 5})
        assert run(app, "youtube", dry=True)[0].est["short"]["bytes"] == 2 * 5 * MB
        app.api_settings({"max_video_mb": 0})
        take(app, short=False)
        asked.clear()
        st, log = run(app, "youtube")
        assert saved() == ["v1", "v2"] and opened(asked) == ["v1", "v2"] and not st.failed, log
        # the others are wanted, too: they are found under all that is there
        # already, and nothing is opened twice
        take(app, short=True)
        lists[LL] = whole[:1] + [(f"v{n}", 900) for n in range(100, 150)] + whole[1:]
        for n in range(100, 150):
            app.vault.add_item({"key": f"yt:v{n}:1", "site": "youtube", "kind": "video", "blob": "00", "post_id": "x"})
        asked.clear()
        run(app, "youtube")
        assert opened(asked) == ["s1", "s2"], asked
        # both: no need to tell them apart
        assert LL + WITHOUT_SHORTS not in asked
        # and a kind that was off for a while: what came meanwhile isn't missed
        take(app, short=False)
        run(app, "youtube")
        assert app.vault.is_synced("youtube:a1:likes:video") and not app.vault.is_synced("youtube:a1:likes:short")
    app.shutdown()
    # YouTube has no such list any more: those that may be Shorts are opened to see
    lists = {LL: [("v1", 60), ("s1", 50), ("v2", 900)]}
    for wanted, there, seen in (("video", ["v1", "v2"], ["v1", "s1", "v2"]), ("short", ["s1"], ["v1", "s1"])):
        app = a_fan("blind-" + wanted)
        take(app, **{kind: kind == wanted for kind in ("video", "short")})
        with a_tube(lists) as asked:
            st, log = run(app, "youtube")
            assert saved() == there and opened(asked) == seen and not st.failed, (wanted, asked, log)
            assert {i["kind"] for i in app.vault.items()} == {"video"}  # in the gallery a Short is one, too
        app.shutdown()


@test
def a_channel_has_a_tab_for_each_kind():
    app = a_fan("channel")
    chan = "https://www.youtube.com/@chan"
    app.api_authors({"action": "add", "text": chan})
    old = [(f"v{n}", 900) for n in range(60)]
    lists = {chan + "/videos": old, chan + "/shorts": [("s1", None)]}
    with a_tube(lists, {"abcdefghijk": {"title": "One", "channel": "Chan", "tags": ["cats"]}}) as asked:
        assert run(app, "authors")[0].new == 61
        # the videos end at what is there already, the Shorts are still looked at
        lists[chan + "/shorts"].append(("s2", None))
        asked.clear()
        assert run(app, "authors")[0].new == 1 and opened(asked) == ["s2"]
        take(app, video=False)
        asked.clear()
        run(app, "authors")
        assert asked == [chan + "/shorts"]
        # a link has it all, whatever is chosen, and one video is just that one
        app.api_links({"text": "https://www.youtube.com/watch?v=abcdefghijk&list=LL"})
        assert wait_for(app.syncer).new == 1
        one = app.vault.item("yt:abcdefghijk:1")
        assert (one["text"], one["author"], one["tags"]) == ("One", "Chan", ["cats"]), one
    app.shutdown()


@test
def videos_are_asked_for_in_turn():
    """With a pause: whoever takes more is shut out for an hour. And no more
    of them once YouTube has had enough."""
    app = a_fan("pace")
    enough = ytdl.Enough("просит сделать перерыв")
    lists = {LL: [(f"v{n}", 60) for n in range(20)]}
    videos = {}
    with a_tube(lists, videos) as asked, patch.object(SITES["youtube"], "pace", .3):
        lists[LL] = lists[LL][:3]
        began = time.monotonic()
        st, log = run(app, "youtube")
        assert st.new == 3 and .6 <= time.monotonic() - began < 3
        assert len([line for line in log if "не больше одного видео" in line]) == 1, log
        # «Остановить» doesn't wait for the turn
        lists[LL] = [(f"w{n}", 60) for n in range(5)]
        with patch.object(SITES["youtube"], "pace", 60):
            assert app.syncer.start(["youtube"])
            until(lambda: len(asked) > 5 and app.syncer.state.wait)
            began = time.monotonic()
            app.api_sync_stop(None)
            assert wait_for(app.syncer).new == 1 and time.monotonic() - began < 2
    with a_tube(lists, videos) as asked:
        # enough: nothing else is opened, in no list of the run; it isn't the
        # video's fault, and there is more to take the next time
        app.api_authors({"action": "add", "text": "https://www.youtube.com/@chan"})
        lists["https://www.youtube.com/@chan/videos"] = [("x1", 60)]
        videos["w2"] = enough
        st, log = run(app, "youtube", "authors")
        assert opened(asked) == ["w1", "w2"] and (st.new, st.failed) == (1, 0), (asked, log)
        assert log.count("YouTube: просит сделать перерыв") == 2, log
        assert not app.vault.is_synced("youtube:a1:likes:video")
        # the same while an estimate's list is downloaded
        videos.clear()
        assert run(app, "youtube", dry=True)[0].est["video"]["n"] == 3
        videos["w3"] = enough
        asked.clear()
        st, log = run(app, counted=True)
        assert st.new == 1 and opened(asked) == ["w2", "w3"] and "YouTube: просит сделать перерыв" in log, log
        assert log[-1] == "Готово", log
        # one after another they don't come: it isn't about the videos. (A
        # refusal is an answer)
        videos.clear()
        lists[LL] = [(f"z{n}", 60) for n in range(30)]
        videos.update((f"z{n}", RuntimeError("no idea")) for n in range(30) if n != 5)
        videos["z12"] = ytdl.Refused("видео платное")
        asked.clear()
        st, log = run(app, "youtube")
        assert len(opened(asked)) == 13 + youtube.IN_A_ROW and st.new == 1, asked
        assert any("Обновить загрузчики" in line for line in log), log
    app.shutdown()


@test
def what_was_left_out_is_not_opened_again():
    """Each opening takes a turn: a refused video, or one over the limit,
    would take it on every run."""
    app = a_fan("left", max_video_mb=50)
    lists = {LL: [("v1", 60), ("big", 600), ("shut", 60), ("live", 60), ("v2", 60)]}
    videos = {"big": {"filesize": 60 * MB}, "shut": ytdl.Refused("видео платное"), "live": {"live_status": "is_live"}}
    with a_tube(lists, videos) as asked:
        def again(**how):
            asked.clear()
            return run(app, "youtube", **how)[0], opened(asked)
        st, seen = again()
        assert seen == ["v1", "big", "shut", "live", "v2"] and (st.new, st.limited, st.failed) == (2, 1, 2)
        # a broadcast isn't there yet: it is, the next time
        st, seen = again()
        assert seen == ["live"] and (st.limited, st.failed) == (1, 1), seen
        videos.pop("live")
        assert again()[1] == ["live"] and again()[1] == []
        # «Полный проход» asks for the refused ones again; how big the others
        # are is known
        videos.pop("shut")
        assert again(full=True)[1] == ["shut"] and app.vault.has("yt:shut:1")
        # the limit is raised: now it fits. At another quality it is another size
        assert app.api_settings({"max_video_mb": 55})["full_next"] and again()[1] == []
        r = app.api_settings({"sites": {"youtube": {"quality": 720}}})
        assert r["full_next"] and r["settings"]["sites"]["youtube"]["quality"] == 720
        assert again()[1] == ["big"] and again()[1] == []
        assert not app.api_settings({"sites": {"youtube": {"quality": 1440}}})["full_next"]  # they only grow
        assert app.api_settings({"max_video_mb": 0})["full_next"]
        assert again()[1] == ["big"] and app.vault.has("yt:big:1") and not app.vault.index["passed"]
        assert app.api_settings({"sites": {"youtube": {"quality": 480}}})["full_next"] is False  # nothing was left out
        raises(Exception, app.api_settings, {"sites": {"youtube": {"quality": 500}}})
        raises(Exception, app.api_settings, {"sites": {"twitter": {"quality": 480}}})
    app.shutdown()


@test
def older_settings_get_the_shorts_and_a_quality():
    def kinds(**saved):
        got = defaults.settings_from(saved)
        assert got["sites"]["youtube"]["quality"] == 1080 and "quality" not in got["sites"]["twitter"]
        return got["sites"]["youtube"]["kinds"], [a.get("kinds") for a in got["accounts"]]
    on, off = {"video": True, "short": True}, {"video": False, "short": False}
    assert kinds() == (on, [])
    # whoever had YouTube's videos off had its Shorts off, too
    assert kinds(sites={"youtube": {"kinds": {"video": False}}},
                 accounts=[{"site": "youtube", "kinds": {"video": True}}, {"site": "youtube"},
                           {"site": "twitter", "kinds": {"video": True}}]) == (off, [on, None, {"video": True}])
    assert kinds(sites={"youtube": {"kinds": {"video": True, "short": False}}}) == ({"video": True, "short": False}, [])


@test
def a_youtube_account_is_named_by_its_own_list():
    """The login window can't tell whose login it is; the account's list can."""
    app, asked = a_fan("ytname"), []
    app.vault.update_settings({"accounts": [
        {key: value for key, value in acc.items() if key != "user"} for acc in app.vault.settings["accounts"]]})
    acc = lambda: app.public_settings()["accounts"][0]
    me = {"id": "UC1", "account": "inkfan", "name": "Ink\x00 Fan"}

    def whose():  # in the middle of it the user gives the account a name of their own
        asked.append(1)
        app.api_accounts({"action": "rename", "id": "a1", "label": "Mine"})
        return me
    app.api_authors({"action": "add", "text": "https://www.youtube.com/@chan"})
    chan = "https://www.youtube.com/@chan/"
    lists = {LL: [("one", 30)], chan + "videos": [("two", 30)], chan + "shorts": []}
    with a_tube(lists, whose=whose):
        run(app, "authors")
        assert acc()["nameless"] and not asked  # that one is somebody else's
        lists[LL] = OSError("no")
        run(app, "youtube")
        assert acc()["nameless"] and not asked
        lists[LL] = [("one", 30)]
        run(app, "youtube", dry=True)
        assert asked == [1] and acc()["name"] == "Mine" and not acc()["nameless"]
        app.api_accounts({"action": "rename", "id": "a1", "label": ""})
        assert acc()["name"] == "Ink Fan" and app.vault.settings["accounts"][0]["user"]["id"] == "UC1"
        run(app, "youtube")
        assert asked == [1]  # known by now
        # other cookies, put in by hand: whose, unknown again. The check tells
        app.api_accounts({"action": "update", "id": "a1", "fields": {"cookies": cookie("SID", "y")}})
        assert acc()["name"] == "аккаунт YouTube"
        app.api_login_check({"id": "a1"})
        wait_for(app.syncer)
        assert acc()["label"] == "Mine" and len(asked) == 2
        # after the window it goes by itself, unless something else is at work
        caught = {"fields": {"cookies": cookie("SID", "z")}, "sure": True, "user": {"id": "", "account": "", "name": ""}}
        app.login_finish("youtube", caught)
        wait_for(app.syncer)
        assert app.login["state"] == "ok" and len(asked) == 3
        assert [a["name"] for a in app.public_settings()["accounts"]] == ["Mine", "Ink Fan"]
        app.syncer.state.running = True
        app.login_finish("youtube", caught)
        app.syncer.state.running = False
        assert app.login["state"] == "ok" and len(asked) == 3 and len(app.vault.settings["accounts"]) == 3
    app.shutdown()


@test
def yt_dlp_is_asked_and_read_right():
    client = ytdl.Client()
    says = {"list": {"entries": [{"id": "a"}, None, {"id": ""}, {"id": "b"}]}, "empty": {},
            "channel": {"entries": [{"id": "UC", "entries": iter([{"id": tab}])} for tab in ("video", "short")]}}
    ie = client.ydl.get_info_extractor("Youtube")
    client.ydl = NS(extract_info=lambda url, **how: says[url], cookiejar=None, get_info_extractor=lambda name: ie)
    assert [[e["id"] for e in client.entries(url)] for url in says] == [
        ["a", "b"], [], ["video", "short"]]
    # a link to one video is that one, also out of a list, and nobody is asked
    for link in ("watch?v=abcdefghijk", "watch?v=abcdefghijk&list=LL&index=3", "shorts/abcdefghijk"):
        assert list(client.entries("https://www.youtube.com/" + link)) == [{"id": "abcdefghijk"}], link
    whose_login_it_is(client, says, ie._get_text)
    # the page of its playlists, as yt-dlp hands it over
    tube = "https://www.youtube.com/"
    says[tube + "feed/playlists"] = {"entries": iter([
        {"id": "PL-1_a", "title": "Music", "url": tube + "playlist?list=PL-1_a"}, None,
        {"id": "abcdefghijk", "title": "A video", "url": tube + "watch?v=abcdefghijk"}, {"id": "x"},
        {"url": tube + "playlist?list=WL&x=1"}])}
    assert client.playlists() == {"PL-1_a": "Music", "WL": None}
    says["named"] = {"title": "Music", "entries": [{"id": "a"}]}
    assert list(client.entries("named")) and client.title == "Music"
    assert client.size({"filesize": 5}) == 5
    assert client.size({"requested_formats": [{"filesize": 5}, {"filesize_approx": 6}]}) == 11
    assert client.size({"requested_formats": [{"filesize": 5}, {}]}) == 0  # half known is not known
    # one plain file: read here, with the headers it wants
    data, wanted = b"v" * 300_000, []

    def site(path, headers):
        wanted.append(headers.get("Referer"))
        return (200 if path == "/v.webm" else 403), {}, data

    with a_server(site) as port:
        got = bytearray()
        video = {"url": f"http://site.x.com:{port}/v.webm", "ext": "webm", "http_headers": {"Referer": "https://a/"}}
        assert client.stream(video, got.extend, lambda: False, relay=None) == "webm"
        assert bytes(got) == data and wanted == ["https://a/"]
        raises(InterruptedError, client.stream, video, got.extend, lambda: True, None)
        refused = dict(video, url=f"http://site.x.com:{port}/no")
        assert "403" in str(raises(OSError, client.stream, refused, got.extend, lambda: False, None))
    assert len(got) == len(data)  # not a byte of a refusal


def streams():
    """A video's formats as YouTube lists them: a wide film (2.4 : 1), each
    picture as a file and in pieces, the sound as well."""
    out = []
    for n, (w, h, note, mb) in enumerate((
            (640, 266, "360p", 20), (854, 356, "480p", 35), (1280, 534, "720p", 70), (1920, 800, "1080p", 130),
            (2560, 1066, "1440p", 260), (3840, 1600, "2160p", 600))):
        same = {"width": w, "height": h, "fps": 24, "acodec": "none", "dynamic_range": "SDR", "quality": n, "tbr": mb}
        out += [dict(same, format_id=f"web{note}", ext="webm", vcodec="vp9", filesize=mb * MB, format_note=note),
                dict(same, format_id=f"av1{note}", ext="mp4", vcodec="av01.0", filesize=mb * MB * 2, format_note=note),
                dict(same, format_id=f"hls{note}", ext="mp4", vcodec="vp09.00", protocol="m3u8_native")]
        if note == "1080p":
            out.append(dict(same, format_id="premium", ext="mp4", vcodec="vp09.00", protocol="m3u8_native",
                            format_note="Premium", source_preference=99, tbr=999))
    sound = {"vcodec": "none", "acodec": "mp4a.40.2", "ext": "m4a"}
    out += [dict(sound, format_id="low", filesize=4 * MB, tbr=48), dict(sound, format_id="file", filesize=9 * MB, tbr=129),
            dict(sound, format_id="opus", ext="webm", acodec="opus", filesize=12 * MB, tbr=150),
            dict(sound, format_id="dub", ext="mp4", protocol="m3u8_native", language="de", language_preference=-1),
            dict(sound, format_id="hls", ext="mp4", protocol="m3u8_native", language="en", language_preference=10)]
    return [{"url": f"https://x.example/{f['format_id']}", "protocol": "https", "language": None, **f} for f in out]


@test
def videos_are_as_tall_as_they_may_be():
    """The ceiling holds by what YouTube calls 1080p, not by the lines alone;
    the size is that of the file that is the same."""
    def chosen(lines, formats):
        client = ytdl.Client(lines=lines)
        info = client.ydl.process_video_result(
            {"id": "x", "title": "x", "extractor": "youtube", "extractor_key": "Youtube", "duration": 600,
             "webpage_url": "https://www.youtube.com/watch?v=x", "formats": formats}, download=False)
        return [f["format_id"] for f in info.get("requested_formats") or [info]], client.size(info) // MB

    assert [chosen(lines, streams()) for lines in SITES["youtube"].qualities] == [
        (["hls2160p", "hls"], 609), (["hls1440p", "hls"], 269), (["hls1080p", "hls"], 139),
        (["hls720p", "hls"], 79), (["hls480p", "hls"], 44)]
    # (h264 begins with the same letters as AV1, whose file is another one)
    h264 = [dict(f, vcodec="avc1.64") if f["vcodec"][:2] == "vp" else f for f in streams()]
    assert chosen(720, h264) == (["hls720p", "hls"], 79)
    # nothing in pieces: the files; nothing so small: the smallest there is
    files = [f for f in streams() if f["protocol"] == "https"]
    assert chosen(1080, files)[1] in (139, 142) and chosen(1080, files)[0][0] == "web1080p"
    tall = [f for f in streams() if f.get("height") not in (266, 356, 534)]
    assert chosen(480, tall)[0][0].endswith("1080p")
    # a better 1080p of twice the size, whose size nobody tells: only at the best
    few = [f for f in streams() if f.get("height") not in (1066, 1600)]
    assert chosen(0, few) == (["premium", "hls"], 0) and chosen(1080, few) == (["hls1080p", "hls"], 139)


@test
def a_refusal_of_youtubes_is_told_in_words():
    from yt_dlp.utils import DownloadError

    def told(text, tab=False):
        client = ytdl.Client()

        def refuse(url, **how):
            raise DownloadError(text)
        with patch.object(client.ydl, "extract_info", refuse):
            return raises(Exception, lambda: list(client.entries(LL)) if tab else client.resolve("https://x"))
    hint = " Use --cookies-from-browser or --cookies for the authentication. See  https://github.com/x  for how"
    for kind, said, words in (
            (ytdl.Refused, "Private video. Sign in if you've been granted access to this video." + hint, "видео закрыто автором"),
            (ytdl.Enough, "Sign in to confirm you’re not a bot." + hint, "я не робот"),
            (ytdl.Refused, "Sign in to confirm your age. This video may be inappropriate for some users." + hint, "18+"),
            (ytdl.Enough, "Video unavailable. This content isn’t available, try again later. The current session has been "
                          "rate-limited by YouTube for up to an hour.", "просит сделать перерыв"),
            (ytdl.Refused, "Video unavailable. This video is no longer available", "удалено"),
            (ytdl.NotYet, "Premieres in 5 hours", "ещё не вышло"),
            (RuntimeError, "Requested format is not available. Use --list-formats for a list", "форматов"),
            (RuntimeError, "Something new; please report this issue on  https://github.com/yt-dlp", "Something new")):
        exc = told(f"ERROR: [youtube] abc-_123456: {said}")
        assert type(exc) is kind and words in str(exc) and "--" not in str(exc) and "ERROR" not in str(exc), (said, exc)
        assert "report" not in str(exc)
    assert "только хозяин" in str(told("ERROR: [youtube:tab] LL: YouTube said: The playlist does not exist.", tab=True))
    # a channel without Shorts has no such tab: nothing to see, and no error
    client = ytdl.Client()
    with patch.object(client.ydl, "extract_info", side_effect=DownloadError(
            "ERROR: [youtube:tab] @x: This channel does not have a shorts tab")):
        assert list(client.entries("https://www.youtube.com/@x/shorts")) == []


@test
def youtube_starts_no_foreign_program():
    """yt-dlp looks for a JavaScript engine in PATH and in the current folder,
    and starts what it finds there."""
    client = ytdl.Client(lines=1080)
    assert client.ydl.params["js_runtimes"] == {} and not client.ydl._js_runtimes
    walk = Playlist(lambda: client, [(LL, MIXED)], None)
    assert walk.status == 0
