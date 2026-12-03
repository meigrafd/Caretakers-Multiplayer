"""lobby.lua with several guests: who is welcomed, who gets the world, who is told about whom.

The game is replaced by a few Lua stubs (UEHelpers, the save subsystem); the
link to coopnet is the real net.lua, read back from out.log.
"""
from conftest import table

STUBS = r'''
LEVEL = "Empty"
SAVES, PENDING = {}, false
local sub = {
    IsValid = function() return true end,
    GetFullName = function() return "VoyageGameStateSubsystem /Game/Sub.Sub" end,
    GetTimeSinceLastSave = function() return 0 end,
    RequestSaveGame = function(_, slot) SAVES[#SAVES + 1] = slot return true end,
    HasPendingSaveGame = function() return PENDING end,
}
function FindAllOf(name)
    if name == "VoyageGameStateSubsystem" then return { sub } end
    return {}
end
function StaticFindObject(path)
    if path == "/Game/Sub.Sub" then return sub end
    return nil
end
local gi = {
    GetCurrentState = function() return { ToString = function() return "MainMenu" end } end,
    GotoInitialState = function() end, GotoState = function() end, RequestPrimaryLocalPlayerLogin = function() end,
    TravelToWorldWithSaveGame = function() return true end,
}
package.preload["UEHelpers"] = function()
    return {
        GetGameInstance = function() return gi end,
        GetGameplayStatics = function() return { LoadGameFromSlot = function() return sub end } end,
    }
end
function FName(s) return s end
LOG = {}
function testlog(fmt, ...) LOG[#LOG + 1] = string.format(fmt, ...) end
EVENTS = {}
'''


def _lobby(game):
    game.run(STUBS)
    net = game.require("net")
    net.init("main")
    lobby = game.require("lobby")
    game.run('''
        local lobby, net = require("lobby"), require("net")
        lobby.init(net, testlog, function() return LEVEL end, function(r) EVENTS[#EVENTS + 1] = "role:" .. r end, "main")
        lobby.onPlayer = function(id, name) EVENTS[#EVENTS + 1] = "player:" .. id .. ":" .. tostring(name) end
        lobby.onPlayerLeft = function(id) EVENTS[#EVENTS + 1] = "left:" .. id end
        lobby.onDropped = function() EVENTS[#EVENTS + 1] = "dropped" end
        lobby.setPlayerName("Me")
        function pump()
            for _, m in ipairs(net.receive()) do lobby.handle(m) end
            lobby.tick()
        end
        function later(s)
            local t = os.time
            local base = t()
            NOW = (NOW or base) + s
            os.time = function() return NOW end
        end
    ''')
    return lobby, net


def _events(game):
    return table(game.eval("EVENTS"))


def _sent(game, kind):
    """Lines of a kind written to coopnet, with their @dest prefix kept."""
    return [l for l in game.out_lines() if l.split("|")[0 if not l.startswith("@") else 1] == kind]


def _host_in_world(game):
    lobby, net = _lobby(game)
    lobby.host("Huset", "online")
    game.write_in("save|0|guard|on\n")          # coopnet has moved the worlds in: the load starts
    game.run("pump()")
    game.run('LEVEL = "VoyageWorld2"')
    game.run("pump() later(11) pump()")       # in the world long enough to save
    return lobby, net


def test_host_tells_coopnet_to_host_and_is_slot_one(game):
    lobby, net = _host_in_world(game)
    assert net.me == 1
    assert any(l.split("|")[2:] == ["host", "8", lobby.VERSION] for l in _sent(game, "steam"))
    n = len([l for l in _sent(game, "steam") if "|host|" in l])
    game.run("later(4) pump()")
    assert len([l for l in _sent(game, "steam") if "|host|" in l]) == n + 1     # repeated while hosting


def test_lan_host_repeats_lanhost_and_never_plain_host(game):
    lobby, net = _lobby(game)
    lobby.host("Huset", "lan")
    game.run("pump() later(4) pump()")
    steam = _sent(game, "steam")
    assert not any(l.split("|")[2] == "host" for l in steam)
    lan = [l for l in steam if l.split("|")[2] == "lanhost"]
    assert len(lan) >= 2 and lan[-1].split("|")[3:] == ["Huset", "Me", lobby.VERSION, "8"]


def test_two_guests_are_welcomed_one_each_and_share_one_save(game):
    lobby, net = _host_in_world(game)
    saves_before = len(table(game.eval("SAVES")))
    game.write_in("steam|0|peer|2|udp:1\n2>hello|1|%s||Anna\nsteam|0|peer|3|udp:2\n3>hello|1|%s||Bo\n" % (lobby.VERSION, lobby.VERSION))
    game.run("pump()")
    welcomes = _sent(game, "welcome")
    assert [w.split("|")[0] for w in welcomes] == ["@2", "@3"]
    assert welcomes[0].split("|")[-2:] == ["2", "8"]        # the slot and the limit
    assert len(table(game.eval("SAVES"))) == saves_before + 1
    assert _sent(game, "sendfile") == []
    game.run("later(2) pump()")                               # the save is written
    files = _sent(game, "sendfile")
    assert sorted(f.split("|")[0] for f in files) == ["@2", "@3"]
    assert all(f.endswith("|_klient.sav") for f in files)
    assert sorted(w.split("|")[0] for w in _sent(game, "worldname") if w.startswith("@")) == ["@2", "@3"]
    assert "player:2:Anna" in _events(game) and "player:3:Bo" in _events(game)
    assert lobby.nameOf(2) == "Anna" and lobby.playerCount() == 3


def test_hello_during_a_transfer_gets_the_next_save(game):
    lobby, net = _host_in_world(game)
    game.write_in("steam|0|peer|2|a\n2>hello|1|x||Anna\n")
    game.run("pump() later(2) pump()")
    assert [f.split("|")[0] for f in _sent(game, "sendfile")] == ["@2"]
    game.write_in("steam|0|peer|3|b\n3>hello|1|x||Bo\n")
    game.run("pump() later(2) pump()")
    assert [f.split("|")[0] for f in _sent(game, "sendfile")] == ["@2"]      # still sending to 2
    game.write_in("filesent|0|_klient.sav|2\n")
    game.run("pump() pump() later(2) pump()")
    assert [f.split("|")[0] for f in _sent(game, "sendfile")] == ["@2", "@3"]


def test_repeated_hello_is_not_queued_twice(game):
    lobby, net = _host_in_world(game)
    game.write_in("steam|0|peer|2|a\n2>hello|1|x||Anna\n")
    game.run("pump() later(2) pump()")
    game.write_in("2>hello|2|x||Anna\n")                      # the welcome was slow to arrive
    game.run("pump()")
    game.write_in("filesent|0|_klient.sav|2\n")
    game.run("pump() later(2) pump() later(2) pump()")
    assert len(_sent(game, "sendfile")) == 1


def test_roster_goes_out_on_changes_and_names_everyone(game):
    lobby, net = _host_in_world(game)
    game.write_in("steam|0|peer|2|a\n2>hello|1|x||Anna\nsteam|0|peer|3|b\n3>hello|1|x||Bo\n")
    game.run("pump() pump()")
    roster = _sent(game, "roster")[-1].split("|")[2:]
    assert roster[0:3] == ["1", "0", "Me"]
    assert roster[3] == "2" and roster[5] == "Anna" and roster[6] == "3" and roster[8] == "Bo"
    assert roster[4] != roster[7]                              # each join has its own mark
    n = len(_sent(game, "roster"))
    game.write_in("steam|0|peerleft|2|bye\n")
    game.run("pump() pump()")
    assert len(_sent(game, "roster")) == n + 1
    assert _sent(game, "roster")[-1].split("|")[2:] == ["1", "0", "Me", "3", roster[7], "Bo"]
    assert "left:2" in _events(game) and lobby.nameOf(2) is None


def test_player_leaving_mid_transfer_frees_the_job(game):
    lobby, net = _host_in_world(game)
    game.write_in("steam|0|peer|2|a\n2>hello|1|x||Anna\n")
    game.run("pump() later(2) pump()")
    game.write_in("steam|0|peerleft|2|timeout\nfileerror|0|player left|2\n")
    game.run("pump()")
    game.write_in("steam|0|peer|2|c\n2>hello|1|x||Cia\n")     # someone else takes the slot
    game.run("pump() later(2) pump()")
    assert len(_sent(game, "sendfile")) == 2
    assert lobby.nameOf(2) == "Cia"
    ev = _events(game)
    assert ev.index("left:2") < ev.index("player:2:Cia")


def test_guest_lines_do_not_pass_for_the_host(game):
    lobby, net = _lobby(game)
    lobby.join("76561190000000001")
    game.run("pump()")
    assert _sent(game, "hello")[0].startswith("@1|hello|")    # to the host only
    assert any(l.split("|")[2:4] == ["join", "76561190000000001"] for l in _sent(game, "steam"))
    # Another guest's welcome, world name and "host is moving" do nothing.
    game.write_in("3>welcome|1|x||Elak|2|8\n3>worldname|2|Fel\n3>hostmove|3\n3>roster|4|1|0|Elak\n")
    game.run("pump()")
    assert lobby.isJoining() and lobby.nameOf(1) is None
    game.write_in("steam|0|slot|4|8\n1>welcome|1|%s||Vard|4|8\n1>worldname|2|Huset\n" % lobby.VERSION)
    game.run("pump()")
    assert not lobby.isJoining() and net.me == 4 and lobby.hostName() == "Vard"
    assert lobby.guestKey() == "76561190000000001_Huset"
    assert lobby.modWarning is None


def test_guest_learns_of_the_others_from_the_roster(game):
    lobby, net = _lobby(game)
    lobby.join("76561190000000001")
    game.write_in("steam|0|slot|3|8\n1>welcome|1|x||Vard|3|8\n1>roster|2|1|0|Vard|2|5|Anna|3|6|Me\n")
    game.run("pump()")
    assert lobby.nameOf(2) == "Anna" and lobby.playerCount() == 3
    assert "player:2:Anna" in _events(game) and not any(e.startswith("player:3") for e in _events(game))
    # Anna leaves, Bo takes her slot: the old one is gone before the new one comes.
    game.write_in("1>roster|3|1|0|Vard|2|9|Bo|3|6|Me\n")
    game.run("pump()")
    ev = _events(game)
    assert ev.index("left:2") < ev.index("player:2:Bo") and lobby.nameOf(2) == "Bo"
    game.write_in("1>roster|4|1|0|Vard|3|6|Me\n")
    game.run("pump()")
    assert lobby.nameOf(2) is None and _events(game).count("left:2") == 2


def test_world_file_is_only_loaded_when_the_host_announced_it(game):
    lobby, net = _lobby(game)
    lobby.join("76561190000000001")
    game.run("pump()")
    game.write_in("savefile|0|C:/x/_klient.sav\n")
    game.run("pump()")
    assert lobby.isJoining()                                   # nothing was promised yet
    assert not any("guard" in l for l in _sent(game, "save")[1:])
    game.write_in("1>welcome|1|x||Vard|2|8\n")
    game.run("pump()")
    n = len(_sent(game, "save"))
    game.write_in("savefile|0|C:/x/_klient.sav\n")
    game.run("pump()")
    assert len(_sent(game, "save")) > n                        # asks the guard, then loads


def test_full_host_ends_the_join(game):
    lobby, net = _lobby(game)
    lobby.join("76561190000000001")
    game.run("pump()")
    game.write_in("steam|0|joinfull\n")
    game.run("pump()")
    assert not lobby.isJoining() and lobby.role() is None
    assert any(l.split("|")[2] == "leave" for l in _sent(game, "steam"))


def test_new_world_from_the_esc_menu_keeps_guests_and_queue(game):
    lobby, net = _host_in_world(game)
    game.write_in("steam|0|peer|2|a\n2>hello|1|x||Anna\n")
    game.run("pump()")
    assert lobby.newWorldFromGame("Nytt")
    game.run('LEVEL = "Empty"')
    game.run("pump()")                                         # the new world is made from the title
    assert lobby.role() == "host" and lobby.nameOf(2) == "Anna"
    assert "left:2" not in _events(game)
    game.write_in("save|0|guard|on\n")
    game.run('LEVEL = "VoyageWorld2"')
    game.run("pump() later(11) pump() later(2) pump()")
    assert [f.split("|")[0] for f in _sent(game, "sendfile")] == ["@2"]   # still gets a world
    game.write_in("steam|0|peerleft|2|bye\n")
    game.run("pump()")
    assert "left:2" in _events(game)


def test_leaving_clears_slot_and_players(game):
    lobby, net = _host_in_world(game)
    game.write_in("steam|0|peer|2|a\n2>hello|1|x||Anna\n")
    game.run("pump()")
    game.run('LEVEL = "Empty"')
    game.run("pump() later(6) pump()")                         # on the title long enough: session over
    assert lobby.role() is None and net.me is None and lobby.playerCount() == 0
    assert "left:2" in _events(game)
    assert _sent(game, "hostbye")
    # Joining someone else afterwards writes the hello (the slot is not 1 any more).
    lobby.join("76561190000000002")
    game.run("pump()")
    assert _sent(game, "hello")
