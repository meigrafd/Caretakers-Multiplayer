"""modsync.lua with several guests: the host asks each guest about its mods on
its own, and one guest's answer (or none) holds up only that guest's world.

Runs lobby.lua as test_lobby.py does (real net.lua, read back from out.log),
with modsync wired as main.lua wires it.
"""
from conftest import table
from test_lobby import _host_in_world, _sent

MANIFEST = "modpack|0|manifest|CoolMod=abcd1234abcd1234:2048\n"


def _wire(game):
    game.run('''
        local modsync, lobby, net = require("modsync"), require("lobby"), require("net")
        modsync.init(net, testlog)
        modsync.onReady = function(slot) lobby.guestReadyNow(slot) end
        local pumpLobby = pump
        function pump()
            for _, m in ipairs(net.receive()) do
                if not modsync.handle(m) then lobby.handle(m) end
            end
            modsync.tick()
            lobby.tick()
            lobby.afterNet(DRAINED ~= false)
        end
    ''')
    return game.require("modsync")


def _host(game):
    lobby, net = _host_in_world(game)
    modsync = _wire(game)
    game.write_in(MANIFEST)
    game.run("pump()")
    return lobby, net, modsync


def _hello(game, lobby, *slots):
    text = ""
    for s in slots:
        text += "steam|0|peer|%d|udp:%d\n%d>hello|1|%s||P%d|@WIRE@\n" % (s, s, s, lobby.VERSION, s)
    game.write_in(text)
    game.run("pump()")


def _dests(lines):
    return sorted(l.split("|")[0] for l in lines if l.startswith("@"))


def test_each_guest_is_asked_and_nobody_gets_a_world_before_answering(game):
    lobby, net, modsync = _host(game)
    saves = len(table(game.eval("SAVES")))
    _hello(game, lobby, 2, 3)
    assert _dests(_sent(game, "modman")) == ["@2", "@3"]
    assert _sent(game, "modman")[0].split("|")[3] == "CoolMod=abcd1234abcd1234:2048"
    game.run("later(2) pump()")
    assert len(table(game.eval("SAVES"))) == saves and _sent(game, "sendfile") == []
    assert modsync.answerOf(2) == "asked" and modsync.answerOf(3) == "asked"


def test_one_guest_says_ok_the_other_declines(game):
    lobby, net, modsync = _host(game)
    _hello(game, lobby, 2, 3)
    game.write_in("2>modok|2\n3>modno|2\n")
    game.run("pump() later(2) pump()")
    assert _dests(_sent(game, "sendfile")) == ["@2"]
    assert _dests([l for l in _sent(game, "savecut")]) == ["@2"]
    # The one who said no gets no world, also after the answer time is over.
    game.clock += modsync.ANSWER_SECONDS + 1
    game.run("pump() later(2) pump() later(2) pump()")
    assert _dests(_sent(game, "sendfile")) == ["@2"]
    assert modsync.answerOf(3) == "no"


def test_a_silent_guest_holds_up_only_itself(game):
    lobby, net, modsync = _host(game)
    _hello(game, lobby, 2)
    game.clock += 30
    _hello(game, lobby, 3)
    game.write_in("3>modok|2\n")
    game.run("pump() later(2) pump()")
    assert _dests(_sent(game, "sendfile")) == ["@3"]
    # Player 2 never answers (an older build): its world goes after the answer time.
    game.clock += modsync.ANSWER_SECONDS - 29
    game.run("later(1) pump() later(2) pump()")
    assert _dests(_sent(game, "sendfile")) == ["@2", "@3"]
    assert modsync.answerOf(2) == "timeout"


def test_answers_are_taken_from_their_own_slot(game):
    lobby, net, modsync = _host(game)
    _hello(game, lobby, 2, 3)
    # Player 3 cannot answer for player 2, and a guest's "ok" never counts
    # for the host's own slot.
    game.write_in("3>modok|2\n")
    game.run("pump() later(2) pump()")
    assert _dests(_sent(game, "sendfile")) == ["@3"]
    assert modsync.answerOf(2) == "asked"


def test_the_pack_goes_to_the_guest_who_asked(game):
    lobby, net, modsync = _host(game)
    _hello(game, lobby, 2, 3)
    game.write_in("3>modget|2|CoolMod\n")
    game.run("pump()")
    packs = [l for l in game.out_lines() if "|modpack|" in l and "|pack|" in l]
    assert len(packs) == 1 and packs[0].startswith("@3|modpack|") and packs[0].endswith("|pack|CoolMod")
    game.write_in("modpack|0|packed|0123456789abcdef|2048|3\n")
    game.run("pump()")
    hashes = _sent(game, "modhash")
    assert _dests(hashes) == ["@3"] and hashes[0].split("|")[3:] == ["0123456789abcdef", "2048"]
    # Downloading: no world for it, not even after the answer time.
    game.clock += modsync.ANSWER_SECONDS + 1
    game.run("pump() later(2) pump()")
    assert "@3" not in _dests(_sent(game, "sendfile"))
    assert modsync.answerOf(3) == "sending"


def test_no_pack_for_a_guest_is_told_to_that_guest(game):
    lobby, net, modsync = _host(game)
    _hello(game, lobby, 2)
    game.write_in("2>modget|2|CoolMod\nmodpack|0|packerror|2|no mods to send\n")
    game.run("pump()")
    nos = _sent(game, "modno")
    assert _dests(nos) == ["@2"] and nos[0].endswith("|no mods to send")
    assert modsync.answerOf(2) == "no"


def test_a_guest_who_said_yes_is_not_asked_again(game):
    lobby, net, modsync = _host(game)
    _hello(game, lobby, 2)
    game.write_in("2>modok|2\n")
    game.run("pump() later(2) pump()")
    n = len(_sent(game, "modman"))
    _hello(game, lobby, 2)                 # after following the host to another world
    assert len(_sent(game, "modman")) == n


def test_a_left_slot_is_asked_afresh(game):
    lobby, net, modsync = _host(game)
    _hello(game, lobby, 2)
    game.write_in("2>modok|2\n")
    game.run("pump()")
    modsync.forgetSlot(2)
    assert modsync.answerOf(2) is None
    _hello(game, lobby, 2)
    assert len(_sent(game, "modman")) == 2


def test_a_world_already_sent_is_not_sent_twice(game):
    # A hello before the host's own manifest: the world goes as upstream does,
    # and the late question's answer does not send it a second time.
    lobby, net = _host_in_world(game)
    modsync = _wire(game)
    _hello(game, lobby, 2)
    game.run("later(2) pump()")
    assert _dests(_sent(game, "sendfile")) == ["@2"]
    game.write_in(MANIFEST)
    game.run("pump()")
    assert _dests(_sent(game, "modman")) == ["@2"]
    game.write_in("2>modok|2\n")
    game.run("pump() later(2) pump() later(2) pump()")
    assert _dests(_sent(game, "sendfile")) == ["@2"]


# The guest's side ------------------------------------------------------------

GUEST_STUBS = r'''
LOG = {}
function testlog(fmt, ...) LOG[#LOG + 1] = string.format(fmt, ...) end
'''


def _guest(game, own="CoolMod=abcd1234abcd1234:2048"):
    game.run(GUEST_STUBS)
    net = game.require("net")
    net.init("main")
    net.me = 2
    modsync = game.require("modsync")
    game.run('''
        local modsync, net = require("modsync"), require("net")
        modsync.init(net, testlog)
        function gpump() for _, m in ipairs(net.receive()) do modsync.handle(m) end end
    ''')
    game.write_in("modpack|0|manifest|%s\n" % own)
    game.run("gpump()")
    return net, modsync


def test_guest_with_the_same_mods_says_ok_to_the_host_only(game):
    net, modsync = _guest(game)
    game.write_in("1>modman|5|CoolMod=abcd1234abcd1234:2048\n")
    game.run("gpump()")
    assert [l.split("|")[0] for l in _sent(game, "modok")] == ["@1"]
    assert not modsync.pending()


def test_guest_takes_the_question_only_from_the_host(game):
    net, modsync = _guest(game, own="")
    game.write_in("3>modman|5|Evil=ffff:1\n3>modhash|6|ffff|1\n")
    game.run("gpump()")
    assert not modsync.pending() and _sent(game, "modok") == []


def test_guest_yes_asks_its_coopnet_and_the_host(game):
    net, modsync = _guest(game, own="")
    game.write_in("1>modman|5|CoolMod=abcd1234abcd1234:2048\n")
    game.run("gpump()")
    assert modsync.pending()
    assert modsync.accept()
    lines = game.out_lines()
    assert any(l.split("|")[0] == "modpack" and l.endswith("|want") for l in lines)
    gets = _sent(game, "modget")
    assert [g.split("|")[0] for g in gets] == ["@1"] and gets[0].endswith("|CoolMod")
    # The host could not pack: the join is over with a readable line.
    game.write_in("1>modno|7|no mods to send\n")
    game.run("gpump()")
    assert modsync.state() == "failed"
