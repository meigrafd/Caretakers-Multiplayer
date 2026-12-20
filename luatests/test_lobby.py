"""lobby.lua with several guests: who is welcomed, who gets the world, who is told about whom.

The game is replaced by a few Lua stubs (UEHelpers, the save subsystem); the
link to coopnet is the real net.lua, read back from out.log.
"""
from conftest import table

STUBS = r'''
LEVEL = "Empty"
SAVES, PENDING, TRAVELS = {}, false, 0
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
    TravelToWorldWithSaveGame = function() TRAVELS = TRAVELS + 1 return true end,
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
        -- As main.lua: the lines handled (pumpNet), then the cut with the
        -- host's backlog drained unless a test says otherwise (DRAINED).
        function pump()
            for _, m in ipairs(net.receive()) do lobby.handle(m) end
            lobby.tick()
            lobby.afterNet(DRAINED ~= false)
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


def test_headless_host_without_steam_hosts_on_the_lan(game):
    # -coopHost on a server with no Steam client (Pelican, wine): coopnet says
    # "nosteam" once it runs, which may be before or after the command line.
    # The host must then announce a LAN session (lanhost), or coopnet never
    # opens UDP 47020 and "Join by IP" finds nobody (2026-12-09).
    lobby, net = _lobby(game)
    lobby.fromCommandLine(None, None, None, "Slot3")
    game.run("pump()")
    game.write_in("steam|0|nosteam|no Steam client\n")
    game.run("pump()")
    steam = _sent(game, "steam")
    lan = [l for l in steam if l.split("|")[2] == "lanhost"]
    assert lan and lan[-1].split("|")[3] == "Slot3"
    assert lobby.hostMode == "lan"
    n = len([l for l in _sent(game, "steam") if l.split("|")[2] == "host"])
    game.run("later(4) pump()")
    assert len([l for l in _sent(game, "steam") if l.split("|")[2] == "host"]) == n   # no Steam host any more


def test_headless_host_knows_no_steam_before_the_command_line(game):
    lobby, net = _lobby(game)
    game.write_in("steam|0|nosteam|no Steam client\n")
    game.run("pump()")
    lobby.fromCommandLine(None, None, None, "Slot3")
    assert lobby.hostMode == "lan"


def test_two_guests_are_welcomed_one_each_and_share_one_save(game):
    lobby, net = _host_in_world(game)
    saves_before = len(table(game.eval("SAVES")))
    game.write_in("steam|0|peer|2|udp:1\n2>hello|1|%s||Anna|@WIRE@\nsteam|0|peer|3|udp:2\n3>hello|1|%s||Bo|@WIRE@\n" % (lobby.VERSION, lobby.VERSION))
    game.run("pump()")
    welcomes = _sent(game, "welcome")
    assert [w.split("|")[0] for w in welcomes] == ["@2", "@3"]
    assert welcomes[0].split("|")[-4:-2] == ["2", "8"]      # the slot and the limit
    assert welcomes[0].split("|")[-2:] == [lobby.WIRE_SIG, lobby.BUILD]
    assert len(table(game.eval("SAVES"))) == saves_before + 1
    assert _sent(game, "sendfile") == []
    game.run("later(2) pump()")                               # the save is written
    files = _sent(game, "sendfile")
    assert sorted(f.split("|")[0] for f in files) == ["@2", "@3"]
    assert all(f.endswith("|_client.sav") for f in files)
    assert sorted(w.split("|")[0] for w in _sent(game, "worldname") if w.startswith("@")) == ["@2", "@3"]
    assert "player:2:Anna" in _events(game) and "player:3:Bo" in _events(game)
    assert lobby.nameOf(2) == "Anna" and lobby.playerCount() == 3


def test_sendfile_names_only_the_save(game):
    # No path: Lua's LOCALAPPDATA is in the ANSI code page, coopnet takes the
    # file from its own Coop folder.
    lobby, net = _host_in_world(game)
    game.write_in("steam|0|peer|2|udp:1\n2>hello|1|%s||Anna|@WIRE@\n" % lobby.VERSION)
    game.run("pump() later(2) pump()")
    saves = table(game.eval("SAVES"))
    files = _sent(game, "sendfile")
    assert len(files) == 1
    assert saves[-1].startswith("Coop/")
    assert files[0].split("|")[3] == saves[-1][len("Coop/"):] + ".sav"


def test_hello_during_a_transfer_gets_the_next_save(game):
    # Audit #25: the next save waits only for the save before it, not for
    # the transfers that follow it (coopnet serves several at once).
    lobby, net = _host_in_world(game)
    game.write_in("steam|0|peer|2|a\n2>hello|1|x||Anna|@WIRE@\n")
    game.run("pump() later(2) pump()")
    assert [f.split("|")[0] for f in _sent(game, "sendfile")] == ["@2"]
    game.write_in("steam|0|peer|3|b\n3>hello|1|x||Bo|@WIRE@\n")
    game.run("pump() later(2) pump()")
    assert [f.split("|")[0] for f in _sent(game, "sendfile")] == ["@2", "@3"]  # no filesent for 2


def test_repeated_hello_is_not_queued_twice(game):
    lobby, net = _host_in_world(game)
    game.write_in("steam|0|peer|2|a\n2>hello|1|x||Anna|@WIRE@\n")
    game.run("pump() later(2) pump()")
    game.write_in("2>hello|2|x||Anna|@WIRE@\n")                      # the welcome was slow to arrive
    game.run("pump()")
    game.write_in("filesent|0|_client.sav|2\n")
    game.run("pump() later(2) pump() later(2) pump()")
    assert len(_sent(game, "sendfile")) == 1


def test_roster_goes_out_on_changes_and_names_everyone(game):
    lobby, net = _host_in_world(game)
    game.write_in("steam|0|peer|2|a\n2>hello|1|x||Anna|@WIRE@\nsteam|0|peer|3|b\n3>hello|1|x||Bo|@WIRE@\n")
    game.run("pump() pump()")
    roster = _sent(game, "roster")[-1].split("|")[2:]
    assert roster[0:4] == ["1", "0", "Me", "1"]
    assert roster[4] == "2" and roster[6] == "Anna" and roster[8] == "3" and roster[10] == "Bo"
    assert roster[5] != roster[9]                              # each join has its own mark
    assert len({roster[3], roster[7], roster[11]}) == 3        # and its own colour (colors.lua)
    n = len(_sent(game, "roster"))
    game.write_in("steam|0|peerleft|2|bye\n")
    game.run("pump() pump()")
    assert len(_sent(game, "roster")) == n + 1
    assert _sent(game, "roster")[-1].split("|")[2:] == ["1", "0", "Me", "1", "3", roster[9], "Bo", roster[11]]
    assert "left:2" in _events(game) and lobby.nameOf(2) is None


def test_player_leaving_mid_transfer_frees_the_job(game):
    lobby, net = _host_in_world(game)
    game.write_in("steam|0|peer|2|a\n2>hello|1|x||Anna|@WIRE@\n")
    game.run("pump() later(2) pump()")
    game.write_in("steam|0|peerleft|2|timeout\nfileerror|0|player left|2\n")
    game.run("pump()")
    game.write_in("steam|0|peer|2|c\n2>hello|1|x||Cia|@WIRE@\n")     # someone else takes the slot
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
    game.write_in("3>welcome|1|x||Elak|2|8|@WIRE@\n3>worldname|2|Fel\n3>hostmove|3\n3>roster|4|1|0|Elak|1\n")
    game.run("pump()")
    assert lobby.isJoining() and lobby.nameOf(1) is None
    game.write_in("steam|0|slot|4|8\n1>welcome|1|%s||Vard|4|8|@WIRE@\n1>worldname|2|Huset\n" % lobby.VERSION)
    game.run("pump()")
    assert not lobby.isJoining() and net.me == 4 and lobby.hostName() == "Vard"
    assert lobby.guestKey() == "76561190000000001_Huset"
    assert lobby.modWarning is None


def test_guest_learns_of_the_others_from_the_roster(game):
    lobby, net = _lobby(game)
    lobby.join("76561190000000001")
    game.write_in("steam|0|slot|3|8\n1>welcome|1|x||Vard|3|8|@WIRE@\n1>roster|2|1|0|Vard|1|2|5|Anna|4|3|6|Me|7\n")
    game.run("pump()")
    assert lobby.nameOf(2) == "Anna" and lobby.playerCount() == 3
    assert "player:2:Anna" in _events(game) and not any(e.startswith("player:3") for e in _events(game))
    # Anna leaves, Bo takes her slot: the old one is gone before the new one comes.
    game.write_in("1>roster|3|1|0|Vard|1|2|9|Bo|-|3|6|Me|7\n")
    game.run("pump()")
    ev = _events(game)
    assert ev.index("left:2") < ev.index("player:2:Bo") and lobby.nameOf(2) == "Bo"
    game.write_in("1>roster|4|1|0|Vard|1|3|6|Me|7\n")
    game.run("pump()")
    assert lobby.nameOf(2) is None and _events(game).count("left:2") == 2


def test_world_file_is_only_loaded_when_the_host_announced_it(game):
    lobby, net = _lobby(game)
    lobby.join("76561190000000001")
    game.run("pump()")
    game.write_in("savefile|0|C:/x/_client.sav\n")
    game.run("pump()")
    assert lobby.isJoining()                                   # nothing was promised yet
    assert not any("guard" in l for l in _sent(game, "save")[1:])
    game.write_in("1>welcome|1|x||Vard|2|8|@WIRE@\n")
    game.run("pump()")
    n = len(_sent(game, "save"))
    game.write_in("savefile|0|C:/x/_client.sav\n")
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


def _timeout_text(game):
    return game.eval('require("text")("join_timeout")')


def test_join_without_welcome_times_out(game):
    lobby, net = _lobby(game)
    game.run("later(0)")                                       # the clock is ours from here
    lobby.join("lan:192.168.1.20:47020")
    game.run("pump() later(29) pump()")
    assert lobby.isJoining() and lobby.role() == "guest"
    hellos = len(_sent(game, "hello"))
    assert hellos >= 2                                         # still asking until then
    game.run("later(1) pump()")
    assert not lobby.isJoining() and lobby.role() is None
    assert any(l.split("|")[2] == "leave" for l in _sent(game, "steam"))
    assert lobby.statusText() == _timeout_text(game) and "30" in lobby.statusText()
    game.run("later(60) pump()")
    assert len(_sent(game, "hello")) == hellos                 # no hello after giving up
    assert lobby.statusText() == _timeout_text(game)           # stays until something replaces it
    assert any("no reply" in l for l in table(game.eval("LOG")))


def test_welcome_before_the_timeout_keeps_the_join(game):
    lobby, net = _lobby(game)
    game.run("later(0)")
    lobby.join("76561190000000001")
    game.run("pump() later(25) pump()")
    game.write_in("steam|0|slot|2|8\n1>welcome|1|%s||Vard|2|8|@WIRE@\n" % lobby.VERSION)
    game.run("pump()")
    # The world transfer after the welcome may take minutes.
    game.run("later(120) pump() later(120) pump()")
    assert lobby.role() == "guest" and not lobby.isJoining() and lobby.isConnecting()
    assert lobby.statusText() != _timeout_text(game)
    game.write_in("savefile|0|C:/x/_client.sav\n")
    game.run("pump()")
    assert lobby.role() == "guest" and lobby.statusText() == game.eval('require("text")("loading_host")')


def test_an_old_clock_does_not_end_a_new_join(game):
    lobby, net = _lobby(game)
    game.run("later(0)")
    lobby.join("76561190000000001")
    game.run("pump() later(20) pump()")
    lobby.cancelJoin()
    lobby.join("76561190000000002")                            # 20 s into the first one's clock
    game.run("pump() later(20) pump()")
    assert lobby.isJoining()                                   # 40 s since the first, 20 since this one
    game.run("later(10) pump()")
    assert not lobby.isJoining() and lobby.statusText() == _timeout_text(game)


def test_rejoin_after_a_lost_host_waits_however_long(game):
    lobby, net = _lobby(game)
    game.run("later(0)")
    lobby.join("76561190000000001")
    game.write_in("steam|0|slot|2|8\n1>welcome|1|%s||Vard|2|8|@WIRE@\n" % lobby.VERSION)
    game.run("pump()")
    game.run('LEVEL = "VoyageWorld2"')
    game.run("pump() later(30) pump()")
    # The host is lost: back to the title, the same join again (hostlost.lua).
    lobby.rejoinFromTitle()
    game.run('LEVEL = "Empty"')
    game.run("pump() later(6) pump()")
    assert lobby.isJoining()
    game.run("later(60) pump() later(60) pump()")
    assert lobby.isJoining() and lobby.role() == "guest"
    assert lobby.statusText() != _timeout_text(game)


def test_host_gone_while_waiting_for_the_world_waits_however_long(game):
    lobby, net = _lobby(game)
    game.run("later(0)")
    lobby.join("76561190000000001")
    game.write_in("steam|0|slot|2|8\n1>welcome|1|%s||Vard|2|8|@WIRE@\n1>hostbye|2\n" % lobby.VERSION)
    game.run("pump()")
    assert lobby.isJoining()                                   # saying hello again
    game.run("later(60) pump() later(60) pump()")
    assert lobby.isJoining() and lobby.statusText() != _timeout_text(game)


def test_bench_guest_from_the_command_line_waits_for_the_host(game):
    for role, join in (("guest", "udp"), ("guest", "76561190000000001"), (None, "udp")):
        lobby, net = _lobby(game)
        game.run("later(0)")
        lobby.fromCommandLine(role, None, join, None)
        game.run("pump() later(60) pump() later(60) pump()")
        assert lobby.isJoining(), (role, join)
        lobby.cancelJoin()


def test_steam_join_from_the_command_line_times_out_after_the_title_screen(game):
    # Steam starts a closed game for an invite or "Join game" with
    # -coopJoin=<host> (coopnet's rich presence connect) and no -coopRole.
    lobby, net = _lobby(game)
    game.run('LEVEL = "Boot"')
    game.run("later(0)")
    lobby.fromCommandLine(None, None, "76561190000000001", None)
    game.run("pump() later(45) pump()")                        # the game's own boot
    assert lobby.isJoining()
    game.run('LEVEL = "Empty"')
    game.run("pump() later(29) pump()")
    assert lobby.isJoining()
    game.run("later(1) pump()")
    assert not lobby.isJoining() and lobby.role() is None
    assert lobby.statusText() == _timeout_text(game)


def _menu(game, lobby):
    game.run('''
        package.loaded.menu = nil
        MENU = require("menu")
        MENU.init(require("lobby"), testlog, function() end, {
            setActive = function() end, list = function() return {} end,
            requests = function() return {} end, online = function() return false end,
            invite = function() return nil end,
        })
        MENU.noWindow()     -- no window offline: the "mp" page's fallback rows
    ''')


def _menu_texts(game):
    game.run("LIST = MENU.entries()")
    return [game.eval("LIST[%d].text" % i) for i in range(1, int(game.eval("#LIST")) + 1)]


def test_join_timeout_shows_on_the_menu_after_a_join_from_the_main_page(game):
    # Steam's "Join game" with the game running starts on the title menu's
    # main page, which has no status line.
    lobby, net = _lobby(game)
    _menu(game, lobby)
    assert game.eval('require("text")("multiplayer")') in _menu_texts(game)
    game.run("later(0)")
    # As friends.lua wires it, fed by coopnet's line for Steam's "Join game".
    game.run('require("lobby").onJoinRequest = function(host) require("lobby").join(host) end')
    game.write_in("steam|0|joinrequest|76561190000000001\n")
    game.run("pump()")
    assert lobby.isJoining()
    assert _menu_texts(game)[0] == game.eval('require("text")("joining")')
    game.run("pump() later(30) pump()")
    assert not lobby.isJoining()
    assert _timeout_text(game) in _menu_texts(game)


def test_full_host_still_says_full_and_no_timeout_follows(game):
    lobby, net = _lobby(game)
    game.run("later(0)")
    lobby.join("76561190000000001")
    game.write_in("steam|0|joinfull\n")
    game.run("pump() later(40) pump()")
    assert lobby.role() is None
    assert lobby.statusText() == game.eval('require("text")("full")')


def test_every_language_has_the_join_timeout_text():
    from conftest import SCRIPTS
    src = (SCRIPTS / "text.lua").read_text(encoding="utf-8")
    langs = src.count("joining = ")
    assert langs >= 13 and src.count("join_timeout = ") == langs


def test_new_world_from_the_esc_menu_keeps_guests_and_queue(game):
    lobby, net = _host_in_world(game)
    game.write_in("steam|0|peer|2|a\n2>hello|1|x||Anna|@WIRE@\n")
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
    game.write_in("steam|0|peer|2|a\n2>hello|1|x||Anna|@WIRE@\n")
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


def test_import_singleplayer_save_into_an_empty_slot(game):
    # Empty slot -> "use a singleplayer save" (0.3.1): coopnet copies it under the slot's name.
    lobby, net = _lobby(game)
    game.write_in("save|0|world|Slot1|1\n")
    game.run("pump()")
    imp = 'require("lobby").import(%s)'
    assert game.eval(imp % '5, "Slot2"')
    assert not game.eval(imp % '5, "Slot1"')                    # taken: refused
    assert not game.eval(imp % '5, "a/b"')                      # not a file name
    assert game.eval(imp % '3')                                 # the old way: a dated name
    sent = [l.split("|", 2)[2] for l in _sent(game, "save")]
    assert "import|5|Slot2" in sent and "import|3" in sent
    assert not any(s.startswith("import|5|Slot1") or s.startswith("import|5|a") for s in sent)


def test_host_alone_writes_no_game_lines(game):
    # With no guest in, coopnet dropped every game line; they are not written
    # now. Its own lines still go, and the first guest's welcome goes out in
    # the same pump as its "peer".
    lobby, net = _host_in_world(game)
    assert net.alone is True
    before = len(game.out_lines())
    net.send("door", "d1", "open")
    net.sendSure("zap", "0")
    assert len(game.out_lines()) == before
    net.send("steam", "x")
    net.send("save", "x")
    assert len(game.out_lines()) == before + 2
    game.write_in("steam|0|peer|2|a\n2>hello|1|%s||Anna|@WIRE@\n" % lobby.VERSION)
    game.run("pump()")
    assert net.alone is False
    assert [w.split("|")[0] for w in _sent(game, "welcome")] == ["@2"]
    net.send("door", "d1", "shut")
    assert game.out_lines()[-1].startswith("door|")
    game.write_in("steam|0|peerleft|2|bye\n")
    game.run("pump()")
    assert net.alone is True


def test_guest_is_never_alone(game):
    lobby, net = _lobby(game)
    lobby.join("76561190000000001")
    assert net.alone is False
    net.send("door", "d1", "open")
    assert game.out_lines()[-1].startswith("door|")


def test_periodic_save_follows_the_autosave_setting_and_is_silent(game):
    game.run('AUTOSAVE = 2 package.loaded.hostset = { get = function(k) if k == "autosave" then return AUTOSAVE end end }')
    lobby, net = _host_in_world(game)
    game.run("later(70) pump()")                  # settled for a minute: the first save
    n = game.eval("#SAVES")
    assert n >= 1 and game.eval('require("lobby").quietUntil') > game.eval("os.time()")
    game.run("later(60) pump()")
    assert game.eval("#SAVES") == n                # 2 min not yet over
    game.run("later(61) pump()")
    assert game.eval("#SAVES") == n + 1
    game.run("AUTOSAVE = 0 later(4000) pump()")
    assert game.eval("#SAVES") == n + 1            # off: no periodic saves


# The save cut (savecut): a guest buffers the session's lines until its world
# has settled. What happened before the host's save is in the world file, so
# the guest drops what it buffered up to the cut, which goes in the same
# ordered stream right when the save is asked for.

def _dests(game, kind):
    return [l.split("|")[0] for l in _sent(game, kind)]


def test_two_guests_in_one_tick_get_the_cut_before_the_world(game):
    lobby, net = _host_in_world(game)
    game.write_in("steam|0|peer|2|a\n2>hello|1|x||Anna|@WIRE@\nsteam|0|peer|3|b\n3>hello|1|x||Bo|@WIRE@\n")
    game.run("pump()")
    assert sorted(_dests(game, "savecut")) == ["@2", "@3"]
    game.run("later(2) pump()")
    out = game.out_lines()
    for dest in ("@2", "@3"):
        cut = out.index(dest + "|" + [l for l in _sent(game, "savecut") if l.startswith(dest)][0].split("|", 1)[1])
        sent = [i for i, l in enumerate(out) if l.startswith(dest + "|sendfile|")]
        assert sent and cut < sent[0]


def test_joiner_behind_a_transfer_gets_its_cut_with_its_own_save(game):
    lobby, net = _host_in_world(game)
    game.write_in("steam|0|peer|2|a\n2>hello|1|x||Anna|@WIRE@\n")
    game.run("pump() later(2) pump()")
    saves = game.eval("#SAVES")
    game.write_in("steam|0|peer|3|b\n3>hello|1|x||Bo|@WIRE@\n")
    game.run("pump()")
    assert _dests(game, "savecut") == ["@2", "@3"]           # not behind 2's transfer (audit #25)
    assert game.eval("#SAVES") == saves + 1                  # in the same tick as its save
    game.run("later(2) pump()")
    out = game.out_lines()
    cut3 = max(i for i, l in enumerate(out) if l.startswith("@3|savecut|"))
    assert cut3 > max(i for i, l in enumerate(out) if l.startswith("@2|sendfile|"))


def test_a_failed_transfer_gets_a_second_cut(game):
    lobby, net = _host_in_world(game)
    game.write_in("steam|0|peer|2|a\n2>hello|1|x||Anna|@WIRE@\n")
    game.run("pump() later(2) pump()")
    assert _dests(game, "savecut") == ["@2"]
    game.write_in("fileerror|0|broken|2\n")
    game.run("pump() later(2) pump()")
    assert _dests(game, "savecut") == ["@2", "@2"]
    assert _dests(game, "sendfile") == ["@2", "@2"]


def test_cut_waits_for_the_hosts_backlog(game):
    lobby, net = _host_in_world(game)
    saves = game.eval("#SAVES")
    game.run("DRAINED = false")
    game.write_in("steam|0|peer|2|a\n2>hello|1|x||Anna|@WIRE@\n")
    game.run("pump()")
    assert _dests(game, "savecut") == [] and game.eval("#SAVES") == saves
    game.run("DRAINED = true pump()")
    assert _dests(game, "savecut") == ["@2"] and game.eval("#SAVES") == saves + 1


def test_no_save_for_a_joiner_while_the_game_still_plugs_the_cables_in(game):
    lobby, net = _host_in_world(game)
    saves = game.eval("#SAVES")
    game.run('MAY = false require("lobby").maySave = function() return MAY end')
    game.write_in("steam|0|peer|2|a\n2>hello|1|x||Anna|@WIRE@\n")
    game.run("pump() later(2) pump()")
    assert _dests(game, "savecut") == [] and game.eval("#SAVES") == saves
    game.run("MAY = true pump()")
    assert _dests(game, "savecut") == ["@2"] and game.eval("#SAVES") == saves + 1


def test_the_menus_save_waits_for_the_cables_too_and_is_made_once(game):
    lobby, net = _host_in_world(game)
    saves = game.eval("#SAVES")
    game.run('MAY = false require("lobby").maySave = function() return MAY end')
    assert lobby.saveNow("Neu") and lobby.saveResult == "saving"
    game.run("pump() later(2) pump()")
    assert game.eval("#SAVES") == saves
    game.run("MAY = true pump() later(2) pump()")
    assert game.eval("#SAVES") == saves + 1 and game.eval("SAVES[#SAVES]") == "Coop/Neu"


def test_the_menus_save_waits_for_one_the_game_still_writes(game):
    lobby, net = _host_in_world(game)
    saves = game.eval("#SAVES")
    game.run("PENDING = true")
    assert lobby.saveNow("Neu") and lobby.saveResult == "saving"
    # Not tried again before that one is written: each try is a log line.
    game.run('tries, L = 0, require("lobby") local f = L.saveNow L.saveNow = function(...) tries = tries + 1 return f(...) end')
    game.run("pump() later(2) pump()")
    assert game.eval("#SAVES") == saves and game.eval("tries") == 0
    game.run("PENDING = false pump() later(2) pump()")
    assert game.eval("#SAVES") == saves + 1 and game.eval("SAVES[#SAVES]") == "Coop/Neu"


def test_cut_does_not_wait_for_ever_on_a_backlog(game):
    lobby, net = _host_in_world(game)
    game.run("DRAINED = false")
    game.write_in("steam|0|peer|2|a\n2>hello|1|x||Anna|@WIRE@\n")
    game.run("pump() later(2) pump()")
    assert _dests(game, "savecut") == []
    game.run("later(10) pump()")
    assert _dests(game, "savecut") == ["@2"]


def test_guest_heeds_only_the_hosts_cut_while_it_waits_for_the_world(game):
    lobby, net = _lobby(game)
    game.run('require("lobby").onSaveCut = function() EVENTS[#EVENTS + 1] = "cut" end')
    lobby.join("76561190000000001")
    game.write_in("1>savecut|1\n")                         # not let in yet
    game.run("pump()")
    assert "cut" not in _events(game)
    game.write_in("steam|0|slot|2|8\n1>welcome|2|x||Vard|2|8|@WIRE@\n3>savecut|1\n")
    game.run("pump()")
    assert "cut" not in _events(game)                      # another guest's
    game.write_in("1>savecut|3\n")
    game.run("pump()")
    assert _events(game).count("cut") == 1
    game.write_in("savefile|0|C:/x/_client.sav\n1>savecut|4\n")
    game.run("pump()")
    assert _events(game).count("cut") == 1                 # the world is in: no cut any more


def _guest_in_world(game):
    lobby, net = _lobby(game)
    game.run("later(0)")
    lobby.join("76561190000000001")
    game.write_in("steam|0|slot|2|8\n1>welcome|1|%s||Vard|2|8|@WIRE@\n" % lobby.VERSION)
    game.run("pump()")
    game.write_in("worldname|0|W\nsavefile|0|C:/x/_client.sav\n")
    game.run("pump()")
    game.run('LEVEL = "VoyageWorld2"')
    game.run("pump() later(11) pump()")
    return lobby, net


def test_session_failed_on_the_guest_reaches_on_dropped(game):
    # coopnet (session.link_lost): the host's Steam session failed, so the
    # guest says !bye and hears dropped; the game goes the way of a lost host.
    lobby, net = _guest_in_world(game)
    assert lobby.role() == "guest" and not lobby.isJoining()
    game.run('LINKLOST = 0 require("lobby").onLinkLost = function() LINKLOST = LINKLOST + 1 end')
    game.write_in("steam|0|linklost|1|session\nsteam|0|dropped\n")
    game.run("pump()")
    assert game.eval("LINKLOST") == 1
    assert _events(game).count("dropped") == 1


def test_session_failed_on_the_host_frees_the_slot(game):
    lobby, net = _host_in_world(game)
    game.write_in("steam|0|peer|3|a\n3>hello|1|%s||Anna|@WIRE@\n" % lobby.VERSION)
    game.run("pump() later(2) pump()")
    assert lobby.nameOf(3) == "Anna"
    game.write_in("steam|0|linklost|3|session\nsteam|0|peerleft|3|session\n")
    game.run("pump()")
    assert "left:3" in _events(game)
    assert lobby.playerCount() == 1


def test_world_file_that_cannot_be_taken_ends_the_join(game):
    # coopnet (Bridge.file_packet): the world came in whole but could not be
    # written or was broken; the host counts it as sent, so the guest must
    # not wait for it for ever.
    lobby, net = _lobby(game)
    game.run("later(0)")
    lobby.join("76561190000000001")
    game.write_in("steam|0|slot|2|8\n1>welcome|1|%s||Vard|2|8|@WIRE@\n" % lobby.VERSION)
    game.run("pump()")
    game.write_in("fileprogress|0|19|20\n")
    game.run("pump()")
    assert lobby.role() == "guest" and game.eval("require('lobby').progress") is not None
    game.write_in("fileerror|0|Access is denied\n")
    game.run("pump()")
    assert lobby.role() is None and not lobby.isJoining()
    assert game.eval("require('lobby').progress") is None
    assert any(l.split("|")[2] == "leave" for l in _sent(game, "steam"))
    assert "Access is denied" in lobby.statusText()
    n = len(_sent(game, "save"))
    game.write_in("savefile|0|C:/x/_client.sav\n")
    game.run("pump()")
    assert len(_sent(game, "save")) == n                        # nothing loaded


def test_file_error_from_another_player_is_not_ours(game):
    lobby, net = _lobby(game)
    lobby.join("76561190000000001")
    game.write_in("steam|0|slot|2|8\n1>welcome|1|%s||Vard|2|8|@WIRE@\n" % lobby.VERSION)
    game.run("pump()")
    game.write_in("1>fileerror|1|x\n")
    game.run("pump()")
    assert lobby.role() == "guest"


# Audit #21: on a world change the host's "worldname" went out as a broadcast
# from setWorld; a guest still in the old world took the next world's name and
# its inventory save wrote the old world's things under the new world's key.
# Only saveNow (the same world under another name) broadcasts it now; the next
# world's name goes to each guest just before its world file (hostSend).

def _plain(game, kind):
    """Broadcast lines of a kind (no @dest prefix)."""
    return [l for l in _sent(game, kind) if not l.startswith("@")]


def _host_with_guest(game):
    lobby, net = _host_in_world(game)
    game.write_in("steam|0|peer|2|a\n2>hello|1|x||Anna|@WIRE@\n")
    game.run("pump() later(2) pump()")
    game.write_in("filesent|0|_client.sav|2\n")
    game.run("pump()")
    assert _dests(game, "sendfile") == ["@2"]
    return lobby, net


def _back_in_world_and_rehello(game):
    game.write_in("save|0|guard|on\n")
    game.run('LEVEL = "VoyageWorld2"')
    game.run("pump() later(11) pump()")
    game.write_in("2>hello|2|x||Anna|@WIRE@\n")
    game.run("pump() later(2) pump()")


def _worldname_before_sendfile(game, dest, name):
    out = game.out_lines()
    names = [i for i, l in enumerate(out) if l.startswith(dest + "|worldname|")]
    files = [i for i, l in enumerate(out) if l.startswith(dest + "|sendfile|")]
    assert len(files) == 2 and names
    last = max(i for i in names if i < files[-1])
    assert out[last].split("|")[3] == name


def test_loading_another_world_sends_no_broadcast_worldname(game):
    lobby, net = _host_with_guest(game)
    assert lobby.loadWorld("Andra")
    game.run('LEVEL = "Empty"')
    game.write_in("save|0|guard|on\n")
    game.run("pump()")
    assert _sent(game, "hostmove")
    assert _plain(game, "worldname") == []
    assert lobby.world() == "Andra"
    _back_in_world_and_rehello(game)
    assert _plain(game, "worldname") == []
    _worldname_before_sendfile(game, "@2", "Andra")


def test_new_world_from_the_game_sends_no_broadcast_worldname(game):
    lobby, net = _host_with_guest(game)
    assert lobby.newWorldFromGame("Nytt")
    game.run('LEVEL = "Empty"')
    game.run("pump()")
    assert _sent(game, "hostmove")
    assert _plain(game, "worldname") == []
    assert lobby.world() == "Nytt"
    _back_in_world_and_rehello(game)
    assert _plain(game, "worldname") == []
    _worldname_before_sendfile(game, "@2", "Nytt")


def test_save_into_another_slot_broadcasts_the_name_once_before_hsaved(game):
    lobby, net = _host_with_guest(game)
    assert lobby.saveNow("Neu")
    out = game.out_lines()
    names = [i for i, l in enumerate(out) if l.startswith("worldname|")]
    saved = [i for i, l in enumerate(out) if l.startswith("hsaved|")]
    assert len(names) == 1 and out[names[0]].split("|")[2] == "Neu"
    assert saved and names[0] < saved[-1]
    assert lobby.saveNow("Neu")                                # same slot again: no new name
    assert len(_plain(game, "worldname")) == 1


# Audit #22: A hosted W with B and C, B hosts its copy "A-W" later. C's things
# from W are in inv_name_A_W.txt, but C's keys in "A-W" name B, and ownOrigin
# only reads the copy for A. copyNameKeys gives the name-file keys of every
# split of the copy's name, so inv.lua can try them after ownOrigin.

def _guest_of(game, lobby, host, world):
    lobby.join("76561190000000009")
    game.write_in("steam|0|slot|3|8\n1>welcome|1|x||%s|3|8|@WIRE@\n1>worldname|2|%s\n" % (host, world))
    game.run("pump()")


def test_copy_name_keys_split_the_copy_name(game):
    lobby, net = _lobby(game)
    assert lobby.copyNameKeys() is None                        # no role
    _guest_of(game, lobby, "Bo", "Al-ice-W 1")
    keys = lobby.copyNameKeys()
    assert table(keys) == ["name_Al_ice-W_1", "name_Al-ice_W_1"]
    assert lobby.guestKey() == "76561190000000009_Al-ice-W_1"
    assert lobby.guestNameKey() == "name_Bo_Al-ice-W_1"


def test_copy_name_keys_skip_the_own_split_and_plain_names(game):
    lobby, net = _lobby(game)
    lobby.setPlayerName("Al")
    _guest_of(game, lobby, "Bo", "Al-ice-W 1")
    assert table(lobby.copyNameKeys()) == ["name_Al-ice_W_1"]  # "Al-" is ownOrigin's
    lobby.cancelJoin()
    _guest_of(game, lobby, "Bo", "Huset")
    assert lobby.copyNameKeys() is None                        # no "-": not a copy


def test_copy_name_key_matches_the_name_file_written_as_guest_of_the_first_host(game):
    lobby, net = _lobby(game)
    lobby.setPlayerName("Cia")
    # As a guest of "Al ice" in "W 1": the name file key, and the copy's name
    # from the host's hsaved (what B saved as its copy and hosts later).
    _guest_of(game, lobby, "Al ice", "W 1")
    game.write_in("1>hsaved|3|Al ice|W 1\n")
    game.run("pump()")
    first, copy = lobby.guestNameKey(), lobby.hostCopy()
    assert first == "name_Al_ice_W_1" and copy == "Al_ice-W 1"
    lobby.cancelJoin()
    _guest_of(game, lobby, "Bo", copy)
    assert first in table(lobby.copyNameKeys())


# Audit #25: one sendJob held the save and the transfers after it, so a
# guest that came during a transfer (or behind a receiver that had died)
# waited for that transfer to end. The save (saveJob) and the transfers (by
# slot) are apart now.

def test_a_dead_receiver_holds_up_no_later_join(game):
    lobby, net = _host_in_world(game)
    game.write_in("steam|0|peer|2|a\n2>hello|1|x||Anna|@WIRE@\n")
    game.run("pump() later(2) pump()")
    game.run("later(100) pump()")                             # 2 never answers
    game.write_in("steam|0|peer|3|b\n3>hello|1|x||Bo|@WIRE@\n")
    game.run("pump() later(2) pump()")
    game.write_in("steam|0|peer|4|c\n4>hello|1|x||Cia|@WIRE@\n")
    game.run("pump() later(2) pump()")
    assert _dests(game, "sendfile") == ["@2", "@3", "@4"]
    assert _dests(game, "savecut") == ["@2", "@3", "@4"]


def test_hellos_during_one_save_still_share_the_next(game):
    lobby, net = _host_in_world(game)
    game.run("PENDING = true")
    game.write_in("steam|0|peer|2|a\n2>hello|1|x||Anna|@WIRE@\n")
    game.run("pump()")
    saves = game.eval("#SAVES")
    game.write_in("steam|0|peer|3|b\n3>hello|1|x||Bo|@WIRE@\n")
    game.run("pump() later(2) pump()")                        # 2's save is still being written
    assert game.eval("#SAVES") == saves and _dests(game, "sendfile") == []
    game.run("PENDING = false pump()")
    assert _dests(game, "sendfile") == ["@2"]
    game.run("pump() later(2) pump()")
    assert _dests(game, "sendfile") == ["@2", "@3"]
    assert game.eval("#SAVES") == saves + 1


def test_file_error_for_a_player_still_here_waits_for_the_next_save(game):
    lobby, net = _host_in_world(game)
    game.write_in("steam|0|peer|2|a\n2>hello|1|x||Anna|@WIRE@\nsteam|0|peer|3|b\n3>hello|1|x||Bo|@WIRE@\n")
    game.run("pump() later(2) pump()")
    assert sorted(_dests(game, "sendfile")) == ["@2", "@3"]
    game.write_in("fileerror|0|broken|2\n")
    game.run("pump() later(2) pump()")
    assert sorted(_dests(game, "sendfile")) == ["@2", "@2", "@3"]    # 3's transfer goes on
    game.write_in("filesent|0|_client.sav|3\n2>hello|2|x||Anna|@WIRE@\n")   # 2 is being sent to again
    game.run("pump() later(2) pump()")
    assert sorted(_dests(game, "sendfile")) == ["@2", "@2", "@3"]


def test_file_error_without_a_slot_puts_the_transfers_back(game):
    lobby, net = _host_in_world(game)
    game.write_in("steam|0|peer|2|a\n2>hello|1|x||Anna|@WIRE@\n")
    game.run("pump() later(2) pump()")
    game.write_in("fileerror|0|not hosting\n")
    game.run("pump() later(2) pump()")
    assert _dests(game, "sendfile") == ["@2", "@2"]


def test_session_on_the_title_waits_for_a_transfer(game):
    lobby, net = _host_in_world(game)
    game.write_in("steam|0|peer|2|a\n2>hello|1|x||Anna|@WIRE@\n")
    game.run("pump() later(2) pump()")
    game.run('LEVEL = "Empty"')
    game.run("pump() later(6) pump() later(6) pump()")
    assert lobby.role() == "host"                              # still sending to 2
    game.write_in("filesent|0|_client.sav|2\n")
    game.run("pump() later(6) pump()")
    assert lobby.role() is None


# Audit #37: progression snapshots are bound to the host's world. The host
# counts its worlds (worldGen, up by one on leaving the map), the number rides
# on the worldname that goes with the world file (hostSend; not on saveNow's
# rename broadcast), and a guest takes it over with the file itself.

def _worldname_gens(game, dest):
    return [l.split("|")[4] for l in game.out_lines() if l.startswith(dest + "|worldname|")]


def test_worldname_with_the_file_carries_the_world_number(game):
    lobby, net = _host_with_guest(game)
    first = _worldname_gens(game, "@2")
    assert first == [str(lobby.worldGen())]
    assert lobby.loadWorld("Andra")
    game.run('LEVEL = "Empty"')
    game.write_in("save|0|guard|on\n")
    game.run("pump()")
    assert lobby.worldGen() == int(first[0]) + 1
    _back_in_world_and_rehello(game)
    assert _worldname_gens(game, "@2")[-1] == str(int(first[0]) + 1)
    assert lobby.worldGen() == int(first[0]) + 1             # only leaving the map counts


def test_rename_broadcast_carries_no_world_number(game):
    lobby, net = _host_with_guest(game)
    assert lobby.saveNow("Neu")
    plain = _plain(game, "worldname")
    assert len(plain) == 1 and plain[0].split("|")[2:] == ["Neu", "", "Huset"]


def test_guest_takes_the_world_number_with_the_file(game):
    lobby, net = _lobby(game)
    lobby.join("76561190000000001")
    game.write_in("steam|0|slot|2|8\n1>welcome|1|%s||Vard|2|8|@WIRE@\n" % lobby.VERSION)
    game.run("pump()")
    start = lobby.worldGen()
    game.write_in("1>worldname|2|W|5\n")
    game.run("pump()")
    assert lobby.worldGen() == start                          # not before the file
    game.write_in("1>worldname|3|W2\n")                     # a rename keeps the number to come
    game.run("pump()")
    game.write_in("savefile|0|C:/x/_client.sav\n")
    game.run("pump()")
    assert lobby.worldGen() == 5
    game.write_in("1>worldname|4|W3|6\n")                   # announced, but no file follows
    game.run('LEVEL = "VoyageWorld2"')
    game.run("pump() later(11) pump()")
    assert lobby.worldGen() == 5


# Audit #47: the session's state transitions. (a) hostmove plus worldname is
# held by the host-side tests of audit #21 above, (c) by
# test_a_dead_receiver_holds_up_no_later_join, (d) and (e) on the coopnet
# side (test_bridge.py, test_saves.py, test_transfer.py).

def test_direct_join_from_a_guest_on_the_title_forgets_the_old_hosts_world(game):
    # (b1) lobby.join straight from a session whose hostWorld and hostCopy
    # are still set: nothing of the old host may carry over.
    lobby, net = _guest_in_world(game)
    game.write_in("1>worldname|2|W\n1>hsaved|3|Vard|W\n")
    game.run("pump()")
    assert lobby.guestKey() == "76561190000000001_W" and lobby.hostCopy() == "Vard-W"
    game.run('LEVEL = "Empty"')
    game.run("pump()")
    assert lobby.join("76561190000000008")
    assert lobby.role() == "guest" and lobby.isJoining()
    assert lobby.guestKey() is None and lobby.hostCopy() is None
    game.write_in("steam|0|slot|3|8\n1>welcome|1|%s||Bo|3|8|@WIRE@\n1>worldname|2|X\n" % lobby.VERSION)
    game.run("pump()")
    assert lobby.guestKey() == "76561190000000008_X"


def test_join_refused_while_the_guard_is_awaited_loads_the_own_world_once_as_host(game):
    # (b2) pendingLoad of the own session: the refused join must not leave a
    # second load behind, nor load the own world as a guest.
    lobby, net = _lobby(game)
    lobby.host("Huset", "online")
    game.run("pump()")
    assert not lobby.join("76561190000000008")
    assert game.eval("TRAVELS") == 0
    game.write_in("save|0|guard|on\n")
    game.run("pump() pump()")
    assert game.eval("TRAVELS") == 1 and lobby.role() == "host"
    game.run('LEVEL = "VoyageWorld2"')
    game.run("pump() later(11) pump()")
    assert game.eval("TRAVELS") == 1 and lobby.role() == "host"


def test_guest_saves_into_the_copy_the_hosts_hsaved_names(game):
    # (f) hsaved from the host names the guest's copy, and the guest's next
    # save goes to Coop/<hostCopy>; a guest's hsaved passed on is not the host's.
    lobby, net = _guest_in_world(game)
    game.write_in("3>hsaved|5|Cia|Fel\n")
    game.run("pump()")
    assert lobby.hostCopy() is None
    game.write_in("1>hsaved|3|Vard|W 1\n")
    game.run("pump()")
    assert lobby.hostCopy() == "Vard-W 1"
    n = len(table(game.eval("SAVES")))
    game.run("later(61) pump()")
    saves = table(game.eval("SAVES"))
    assert saves[n:] == ["Coop/Vard-W 1"]


def test_guest_saves_on_its_own_after_the_hosts_interval(game):
    # Upstream 0.2.44 (the guest follows the host's choice): without the
    # host's hsaved a guest saves after the host's autosave setting (its hset
    # value, the same for every guest and sent to late joiners in their
    # hello), not after its own 10 minutes; with the host's saves off, after 10.
    game.run('AUTOSAVE = 2 package.loaded.hostset = { get = function(k) if k == "autosave" then return AUTOSAVE end end }')
    lobby, net = _guest_in_world(game)
    game.run("later(60) pump()")
    n = len(table(game.eval("SAVES")))
    game.run("later(100) pump()")
    assert len(table(game.eval("SAVES"))) == n            # 2.5 min not over yet
    game.run("later(51) pump()")
    assert len(table(game.eval("SAVES"))) == n + 1
    game.run("AUTOSAVE = 0 later(300) pump()")
    assert len(table(game.eval("SAVES"))) == n + 1        # host's saves off: 10.5 min
    game.run("later(331) pump()")
    assert len(table(game.eval("SAVES"))) == n + 2


def test_a_guest_of_another_protocol_is_refused_and_not_let_in(game):
    # VERSION stays the same until a release while the kinds change: two
    # builds of one VERSION only warned, and odd bugs followed (2026-12-14).
    lobby, net = _host_in_world(game)
    game.write_in("steam|0|peer|2|udp:1\n2>hello|1|%s||Anna|0000000000000000\n" % lobby.VERSION)
    game.run("pump()")
    assert _sent(game, "welcome") == []
    refused = _sent(game, "refused")
    assert refused and refused[0].startswith("@2|refused|")
    assert refused[0].split("|")[-1] == lobby.WIRE_SIG
    assert lobby.nameOf(2) is None                           # never set up from its hello


def test_a_guest_of_another_build_is_refused_and_not_let_in(game):
    # The same message kinds but other scripts: let in with a warning, the
    # two games acted differently and nobody could explain the bugs (the
    # host had a newer build than its guests, 2026-12-14). Also a guest from
    # before the check, whose hello has no build.
    lobby, net = _host_in_world(game)
    for hello in ("2>hello|1|%s||Anna|%s|0123456789ab\n", "2>hello|1|%s||Anna|%s\n"):
        game.write_in("steam|0|peer|2|udp:1\n" + hello % (lobby.VERSION, lobby.WIRE_SIG))
        game.run("pump()")
        assert _sent(game, "welcome") == []
        refused = _sent(game, "refused")
        assert refused and refused[-1].startswith("@2|refused|") and "|build|" in refused[-1]
        assert lobby.BUILD in refused[-1]
        assert lobby.nameOf(2) is None


def test_a_guest_welcomed_by_a_host_of_another_protocol_leaves(game):
    lobby, net = _lobby(game)
    game.run("later(0)")
    lobby.join("76561190000000001")
    game.write_in("steam|0|slot|2|8\n1>welcome|1|%s||Vard|2|8|0000000000000000\n" % lobby.VERSION)
    game.run("pump()")
    assert not lobby.isJoining() and lobby.role() is None
    assert "Both need the same version" in lobby.status


def test_a_guest_chooses_a_free_colour_and_not_a_taken_one(game):
    # The Settings page's own colour (user 2026-12-16): the host takes it
    # while nobody else has it and tells everyone in the roster.
    lobby, net = _host_in_world(game)
    game.write_in("steam|0|peer|2|a\n2>hello|1|x||Anna|@WIRE@\nsteam|0|peer|3|b\n3>hello|1|x||Bo|@WIRE@\n")
    game.run("pump() pump()")
    game.write_in("2>colour|1|6\n")
    game.run("pump() pump()")
    roster = _sent(game, "roster")[-1].split("|")[2:]
    assert roster[4] == "2" and roster[7] == "6"
    game.write_in("3>colour|1|6\n")                 # Anna has it
    game.run("pump() pump()")
    roster = _sent(game, "roster")[-1].split("|")[2:]
    assert roster[7] == "6" and roster[11] != "6"


def test_a_guest_asks_for_its_colour_until_it_has_it(game):
    lobby, net = _lobby(game)
    game.run('require("marks").setMany({ mycolour = 4 })')
    lobby.join("76561190000000001")
    game.write_in("steam|0|slot|3|8\n1>welcome|1|x||Vard|3|8|@WIRE@\n1>roster|2|1|0|Vard|1|3|6|Me|7\n")
    game.run("pump() pump()")
    asks = [l for l in _sent(game, "colour")]
    assert asks and asks[-1].startswith("@1|colour|") and asks[-1].split("|")[-1] == "4"
    n = len(asks)
    game.run("pump() later(31) pump()")
    assert len(_sent(game, "colour")) == n + 1       # asked again after 30 s
    game.write_in("1>roster|3|1|0|Vard|1|3|6|Me|4\n")
    game.run("later(31) pump()")
    assert len(_sent(game, "colour")) == n + 1       # has it: no more asking


# 2026-12-17: the guests kept their things per slot name. The host saved its
# test world (Slot6) into the real slot (Slot1); the guests took the new name
# and wrote the test world's things over their real ones in Slot1. The guests'
# key is now the world's id: the slot name for every world from before, kept
# by a world saved into another slot, and a fresh one for a new world.

def _worldname_ids(game, dest):
    return [l.split("|")[5] for l in game.out_lines() if l.startswith(dest + "|worldname|")]


def test_a_world_from_before_the_ids_is_its_slot_name(game):
    lobby, net = _host_with_guest(game)
    assert lobby.worldId() == "Huset"
    assert _worldname_ids(game, "@2") == ["Huset"]


def test_saving_into_another_slot_keeps_the_world_id(game):
    lobby, net = _host_with_guest(game)
    assert lobby.saveNow("Slot1")
    assert lobby.home() == "Slot1" and lobby.worldId() == "Huset"
    plain = _plain(game, "worldname")
    assert plain[-1].split("|")[2:] == ["Slot1", "", "Huset"]
    # Loaded again later from that slot (and its autosaves): still the same world.
    assert lobby.loadWorld("Auto-Slot1-20261217-201500")
    game.run('LEVEL = "Empty"')
    game.write_in("save|0|guard|on\n")
    game.run("pump()")
    assert lobby.worldId() == "Huset"


def test_a_new_world_gets_an_id_of_its_own(game):
    lobby, net = _lobby(game)
    assert lobby.newWorld("Slot3", "online")
    wid = lobby.worldId()
    assert wid != "Slot3" and wid.startswith("w")
    lobby.deleteWorld("Slot3")
    game.run('require("lobby").host("Slot3", "online")')
    assert lobby.worldId() == "Slot3"                          # emptied: no id left behind


def test_guest_keeps_its_key_when_the_host_saves_into_another_slot(game):
    lobby, net = _lobby(game)
    lobby.join("76561190000000001")
    game.write_in("steam|0|slot|2|8\n1>welcome|1|%s||Vard|2|8|@WIRE@\n1>worldname|2|Slot6|3|Slot6\n" % lobby.VERSION)
    game.run("pump()")
    lobby.peerName = "Vard"
    assert lobby.guestKey() == "76561190000000001_Slot6"
    game.write_in("1>worldname|3|Slot1||Slot6\n")             # the host saved Slot6 into Slot1
    game.run("pump()")
    assert lobby.guestKey() == "76561190000000001_Slot6"
    assert lobby.guestNameKey() == "name_Vard_Slot6"


def test_guest_of_a_host_without_ids_keys_by_the_name(game):
    lobby, net = _lobby(game)
    lobby.join("76561190000000001")
    game.write_in("steam|0|slot|2|8\n1>welcome|1|%s||Vard|2|8|@WIRE@\n1>worldname|2|Huset|3\n" % lobby.VERSION)
    game.run("pump()")
    assert lobby.guestKey() == "76561190000000001_Huset"
    game.write_in("1>worldname|3|w20261217203000123|3|w20261217203000123\n")
    game.run("pump()")
    assert lobby.guestKey() == "76561190000000001_w20261217203000123"
