"""YouTube's playlists: which an account has, what is taken of them, and the
collection each one fills."""
from unittest.mock import patch

from common import (LL, a_fan, a_tube, in_node, opened, raises, run, take, test, until, wait_for)
from reliquary import ytdl
from reliquary.api.asks import ApiError

PL = "https://www.youtube.com/playlist?list="
MUSIC, CATS = PL + "PL1", PL + "PL2"


def known(app):
    """The playlists the account has, as it keeps them: {id: …}"""
    return {one["id"]: one for one in app.vault.settings["accounts"][0].get("lists") or ()}


def learn(app):
    """«Взять список» -> what the log warns of"""
    app.api_login_check({"id": "a1"})
    return [line["text"].split(": ", 1)[1] for line in wait_for(app.syncer).log if line["level"] == "warning"]


def choose(app, *lids, on=True):
    for lid in lids:
        app.api_accounts({"action": "list", "id": "a1", "list": lid, "on": on})


def filled(app):
    """{a collection's name: the videos in it}"""
    return {c["name"]: [key.split(":")[1] for key in c["keys"]] for c in app.vault.collections().values()}


@test
def the_login_check_brings_the_playlists():
    app = a_fan("lists")
    named = {"LL": "Liked videos", "WL": "Watch later", "PL1": "Mu\x00sic", "PL2": "Cats", "RDMM": "My Mix", "PL3": None}
    shown = lambda: app.public_settings()["accounts"][0]["lists"]
    with a_tube({LL: [("v1", 60)]}, named=named) as asked:
        run(app, "youtube", dry=True)
        assert shown() is None and "playlists" not in asked  # a run has no need of them
        assert not learn(app)
        # not the liked ones (a source by itself), nor a mix
        assert shown() == [{"id": lid, "title": title, "on": False} for lid, title in (
            ("WL", "Смотреть позже"), ("PL1", "Music"), ("PL2", "Cats"), ("PL3", "PL3"))], shown()
        # asked again: another name, one less, one more; the choice stays
        choose(app, "PL1", "PL2")
        named.update(PL1="Songs", PL9="New")
        del named["PL2"]
        assert not learn(app)
        assert [(one["title"], one["on"]) for one in shown()] == [
            ("Смотреть позже", False), ("Songs", True), ("PL3", False), ("New", False)]
        # they don't come: the old ones stay, and the login is as good as it was
        before = known(app)
        with patch.object(ytdl.Client, "playlists", side_effect=RuntimeError("no")):
            assert learn(app) == ["список плейлистов не пришёл (no)"]
        named.clear()
        assert "остаётся прежним" in learn(app)[0] and known(app) == before
        assert app.public_settings()["accounts"][0]["login"]["ok"]
        for wrong in ({"action": "list", "list": "PL7", "on": True}, {"action": "list", "list": "WL", "on": "yes"},
                      {"action": "list", "on": True}, {"action": "sync", "list": "PL7"}):
            raises(ApiError, app.api_accounts, {"id": "a1", **wrong})
        assert known(app) == before
    app.shutdown()
    # nobody has to have any
    app = a_fan("nolists")
    app.api_settings({"lang": "en"})
    with a_tube({}, named={}):
        assert not learn(app) and not learn(app)
        assert [one["title"] for one in known(app).values()] == ["Watch later"]
    app.shutdown()


@test
def a_playlist_fills_a_collection_of_its_name():
    app = a_fan("filled")
    lists = {LL: [("v1", 60)], MUSIC: [("m1", 60), ("v1", 60), ("gone", 60)], CATS: [("c1", 60)], PL + "PL3": [("gone", 60)]}
    with a_tube(lists, {"gone": ytdl.Refused("видео закрыто автором")},
                named={"PL1": "Music", "PL2": "Cats", "PL3": "Nothing left"}) as asked:
        learn(app)
        choose(app, "PL1", "PL3")
        st, log = run(app, "youtube")
        # what was here already is in it, too; an empty one isn't made
        assert filled(app) == {"Music": ["m1", "v1"]} and CATS not in asked, log
        assert st.per_source["YouTube: плейлист «Music»"] == 1, st.per_source
        # new ones may stand at its end, behind all that is here; and the
        # collection is known by its id, whatever it is called
        cid = next(iter(app.vault.collections()))
        app.vault.edit_collection("rename", cid, name="Songs")
        for n in range(100, 160):
            app.vault.add_item({"key": f"yt:v{n}:1", "site": "youtube", "kind": "video", "blob": "00", "post_id": "x"})
        lists[MUSIC] += [(f"v{n}", 60) for n in range(100, 160)] + [("last", 60)]
        run(app, "youtube")
        assert list(filled(app)) == ["Songs"] and filled(app)["Songs"][-1] == "last" and len(filled(app)["Songs"]) == 63
        # nothing new: the index isn't written for it
        with patch.object(app.vault, "edit_collection") as edited:
            run(app, "youtube")
        assert not edited.called
        # a collection the user has deleted stays so, until the list is chosen anew
        app.vault.edit_collection("delete", cid)
        lists[MUSIC].append(("later", 60))
        run(app, "youtube")
        assert app.vault.has("yt:later:1") and not filled(app)
        choose(app, "PL1", on=False)
        choose(app, "PL1")
        run(app, "youtube")
        assert list(filled(app)) == ["Music"]
        # one alone, by its button: chosen or not, and of an account that is off
        app.api_accounts({"action": "toggle", "id": "a1", "on": False})
        asked.clear()
        app.api_accounts({"action": "sync", "id": "a1", "list": "PL2"})
        assert wait_for(app.syncer).new == 1 and asked == [CATS, "c1"] and filled(app)["Cats"] == ["c1"], asked
        assert not known(app)["PL2"].get("on")
        run(app, "youtube")
        assert len(asked) == 2  # the account is off, and its lists with it
    app.shutdown()


@test
def a_playlist_stopped_half_way_keeps_what_has_come():
    app = a_fan("halfway")
    stop = {"while": lambda: app.api_sync_stop(None)}
    with a_tube({LL: [], MUSIC: [("a", 60), ("b", 60), ("c", 60)]}, {"b": stop}, named={"PL1": "Music"}):
        learn(app)
        choose(app, "PL1")
        assert run(app, "youtube")[1][-1] == "Остановлено" and filled(app) == {"Music": ["a"]}
    app.shutdown()


@test
def what_is_in_two_lists_is_counted_once():
    """And «Скачать посчитанное» fills the collections as well."""
    app = a_fan("counted")
    app.vault.add_item({"key": "yt:here:1", "site": "youtube", "kind": "video", "blob": "00", "post_id": "here"})
    with a_tube({LL: [("v1", 60), ("v2", 60)], MUSIC: [("v2", 60), ("v3", 60), ("here", 60)]}, named={"PL1": "Music"}) as asked:
        learn(app)
        choose(app, "PL1")
        take(app, short=False)
        for _ in range(2):  # (each count begins anew)
            assert run(app, "youtube", dry=True)[0].est["video"]["n"] == 3 and not filled(app)
        # without the list it is another count
        choose(app, "PL1", on=False)
        assert app.syncer.counted_info() is None
        choose(app, "PL1")
        assert app.syncer.counted_info()["n"] == 3
        asked.clear()
        run(app, counted=True)
        assert asked == ["v1", "v2", "v3"] and filled(app) == {"Music": ["v2", "v3", "here"]}, (asked, filled(app))
    app.shutdown()


@test
def a_link_to_a_playlist_fills_one_too():
    app = a_fan("linked")
    lists = {PL + "PL7": [("x1", 60), ("x2", 60)], PL + "PL8": [("y1", 60)]}
    with a_tube(lists, named={"PL7": " Some\x00body's " + "x" * 100}) as asked:
        for link in ("PL7", "PL8"):  # (of the second nobody tells the name)
            app.api_links({"text": PL + link})
            wait_for(app.syncer)
        app.api_links({"text": "https://www.youtube.com/watch?v=abcdefghijk&list=PL7"})  # just that one
        until(lambda: not app.syncer.state.running)
        assert opened(asked) == ["x1", "x2", "y1", "abcdefghijk"]
        (name, videos), = filled(app).items()
        assert videos == ["x1", "x2"] and name.startswith("Somebody's x") and len(name) < 80, name
    app.shutdown()


@test
def the_page_gets_the_list_from_every_account():
    """«Взять список», in Node: one whose login fails doesn't stop the rest,
    and what went wrong is said once, at the end."""
    in_node(r"""
const said = [], asked = [], line = (level, text) => ({ level, text });
const logs = { b: [line("info", "asked"), line("warning", "no list")], c: [line("done", "works")] };
const state = { unlocked: true, sync: { running: false, log: [] } };
const learn = new Function("settings", "state", "api", "refresh", "sleep", "toast", "oops",
  cut("async function learnLists", "function sitePart") + "return learnLists;")(
  { accounts: ["a", "b", "x", "c"].map(id => ({ id, site: id === "x" ? "twitter" : "youtube" })) }, state,
  async (path, { id }) => { asked.push(id); if (!logs[id]) throw new Error("no cookies"); state.sync = { running: 2, log: logs[id] }; },
  async () => { state.sync.running--; }, async () => {}, (text, bad) => said.push([text, bad]), e => said.push([e.message, "oops"]));
await learn("youtube");
ok("everyone is asked", asked.join() === "a,b,c", asked);
ok("what was wrong", JSON.stringify(said) === JSON.stringify([["no cookies", "oops"], ["no list", true]]), said);
asked.length = said.length = 0; state.unlocked = false;
await learn("youtube");
ok("locked meanwhile", asked.join() === "a,b" && said.length === 1, asked, said);
""")
