"""state.json (store.lua) and its JSON (json.lua): one file for this game's own
values instead of a small file each (user 2026-12-09)."""
import json

from test_lobby import _lobby


def _json(game):
    game.run('J = require("json")')


def test_json_round_trip_keeps_types_and_text(game):
    _json(game)
    game.run(r'''
        V = { name = "Grüße \"x\" \\ /\n\t", n = 3, f = -12.25, yes = true, no = false,
              list = { 1, 2, "drei" }, empty = J.array(), obj = {}, nested = { a = { b = { 1.5 } } } }
        S = J.encode(V)
        B = J.decode(S)
    ''')
    s = game.eval("S")
    assert json.loads(s) == {"name": "Grüße \"x\" \\ /\n\t", "n": 3, "f": -12.25, "yes": True, "no": False,
                             "list": [1, 2, "drei"], "empty": [], "obj": {}, "nested": {"a": {"b": [1.5]}}}
    # Keys sorted, two spaces of indent: readable and stable.
    assert s.splitlines()[:3] == ['{', '  "empty": [],', '  "f": -12.25,']
    assert game.eval("B.name") == "Grüße \"x\" \\ /\n\t" and game.eval("math.type(B.n)") == "integer"
    assert game.eval("B.f") == -12.25 and game.eval("B.no") is False and game.eval("B.list[3]") == "drei"
    assert game.eval("#B.empty") == 0 and game.eval("J.encode(B.empty)") == "[]"
    assert game.eval("B.nested.a.b[1]") == 1.5


def test_json_reads_what_python_writes(game):
    _json(game)
    text = json.dumps({"a": "é ☃ \U0001F600", "n": [1, -2.5e3, None, True], "o": {}}, ensure_ascii=True)
    game.run("B = J.decode(%r)" % text)
    assert game.eval("B.a") == "é ☃ \U0001F600"
    assert game.eval("B.n[2]") == -2500 and game.eval("B.n[3]") is None and game.eval("B.n[4]") is True
    assert game.eval("J.decode('\\239\\187\\191{\"x\": 1}').x") == 1        # a byte order mark


def test_json_refuses_broken_text(game):
    _json(game)
    for bad in ['{"a": 1', '{"a" 1}', "[1, 2,]", '{"a": 1} x', '"open', "nope", ""]:
        game.run("V, ERR = J.decode(%r)" % bad)
        assert game.eval("V") is None and "json:" in game.eval("ERR"), bad
    assert game.eval("J.encode(0/0)") == "null" and game.eval("J.encode(1.0)") == "1"
    assert game.eval("J.encode(0.1 + 0.2)") == "0.3"


def test_store_writes_one_file_and_reads_it_back(game):
    game.run('S = require("store") S.init("main")')
    game.run('S.set("playerName", "Ann") S.setIn("friends", "765", { name = "B", state = "friend" })')
    data = game.state()
    assert data == {"version": 1, "playerName": "Ann", "friends": {"765": {"name": "B", "state": "friend"}}}
    assert not (game.io / "state.json.tmp").exists()
    game.run('package.loaded.store = nil S = require("store") S.init("main")')
    assert game.eval('S.get("playerName")') == "Ann" and game.eval('S.getIn("friends", "765").state') == "friend"


def test_store_takes_the_tmp_file_when_the_rename_did_not_happen(game):
    (game.io / "state.json.tmp").write_text('{"playerName": "Tmp"}', encoding="utf-8")
    game.run('S = require("store") S.init("main")')
    assert game.eval('S.get("playerName")') == "Tmp"


def test_a_broken_file_is_kept_aside_and_the_values_start_over(game):
    (game.io / "state.json").write_text('{"playerName": "Ann",', encoding="utf-8")
    game.run('LOGS = {} S = require("store") S.init("main", function(f, ...) LOGS[#LOGS + 1] = string.format(f, ...) end)')
    assert game.eval('S.get("playerName")') is None
    assert (game.io / "state.json.bad").read_text(encoding="utf-8") == '{"playerName": "Ann",'
    assert "state.json could not be read" in game.eval("LOGS[1]")


def test_lobby_moves_the_name_and_the_last_address_over(game):
    (game.io / "spelarnamn.txt").write_text("Old|Name\n", encoding="utf-8")
    (game.io / "senaste_ip.txt").write_text(" 10.0.0.5:47021 \n", encoding="utf-8")
    lobby, _ = _lobby(game)                 # its setup sets the name "Me" after init
    assert not (game.io / "spelarnamn.txt").exists() and not (game.io / "senaste_ip.txt").exists()
    assert game.state()["playerName"] == "Me"
    assert lobby.loadLastIp() == "10.0.0.5:47021"
    lobby.joinIp("192.168.1.9")
    assert game.state()["lastJoinAddress"] == "192.168.1.9"


def test_friends_move_over_with_their_states_in_english(game):
    (game.io / "vanner.txt").write_text("1001|Ann|ok\n1002|Bo|vantar\n1003|Cy|inkommen\n1004|Di|nekad\n1005|Ed|borttagen\n",
                                        encoding="utf-8")
    _lobby(game)
    game.run('F = require("friends") F.init(require("net"), testlog, require("lobby"), "main")')
    assert not (game.io / "vanner.txt").exists()
    assert game.state()["friends"] == {
        "1001": {"name": "Ann", "state": "friend"}, "1002": {"name": "Bo", "state": "requested"},
        "1003": {"name": "Cy", "state": "incoming"}, "1004": {"name": "Di", "state": "declined"},
        "1005": {"name": "Ed", "state": "removed"},
    }
    # The code keeps its own states.
    assert game.eval('F.entries["1002"].state') == "requested" and game.eval('F.entries["1001"].state') == "ok"
    # And reads them back from state.json on the next start.
    game.run('package.loaded.friends, package.loaded.store = nil, nil F = require("friends") '
             'F.init(require("net"), testlog, require("lobby"), "main")')
    assert game.eval('F.entries["1003"].state') == "incoming" and game.eval('F.entries["1003"].name') == "Cy"


MOD = "ue4ss/Mods/CoopSync/"


def test_a_file_with_an_old_name_is_moved_to_its_new_name(game):
    # 0.3.31: the Swedish file names became English ones.
    (game.root / MOD / "byggklasser.txt").write_text("a b\n")
    assert game.eval(f'require("store").renamed("{MOD}byggklasser.txt", "{MOD}build_classes.txt")') == MOD + "build_classes.txt"
    assert not (game.root / MOD / "byggklasser.txt").exists()
    assert (game.root / MOD / "build_classes.txt").read_text() == "a b\n"


def test_the_new_name_wins_and_the_old_file_stays(game):
    (game.root / MOD / "byggklasser.txt").write_text("old\n")
    (game.root / MOD / "build_classes.txt").write_text("new\n")
    assert game.eval(f'require("store").renamed("{MOD}byggklasser.txt", "{MOD}build_classes.txt")') == MOD + "build_classes.txt"
    assert (game.root / MOD / "build_classes.txt").read_text() == "new\n"
    assert (game.root / MOD / "byggklasser.txt").read_text() == "old\n"


def test_without_either_file_the_new_name_is_used(game):
    assert game.eval(f'require("store").renamed("{MOD}spion_funktioner.txt", "{MOD}spy_functions.txt")') == MOD + "spy_functions.txt"
    assert not (game.root / MOD / "spy_functions.txt").exists()


def test_build_classes_learnt_under_the_old_name_are_kept(game):
    (game.root / MOD / "byggklasser.txt").write_text("/Game/Items/DA_Lamp.DA_Lamp /Game/Modules/BP_Lamp.BP_Lamp_C\n")
    game.run('package.preload.UEHelpers = function() return {} end build = require("build")')
    assert (game.root / MOD / "build_classes.txt").exists()
    assert not (game.root / MOD / "byggklasser.txt").exists()
