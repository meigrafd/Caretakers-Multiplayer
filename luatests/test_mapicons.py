"""mapicons.lua: an icon a player places on the map or removes there is placed
or removed for the others; a guest takes the host's whole list when it is in
the world. The game's list is VoyageMapIconSubsystem.Icons (read in the
running game 2026-12-18: AddIcon(IconId, Location), RemoveIcon(Index))."""

SETUP = r'''
sent, logs, ICONS, ROLE, clickFn, BREAK = {}, {}, {}, "host", nil, false
FName = function(s) return s end
SUB = { IsValid = function() return true end }
SUB.Icons = {
    GetArrayNum = function() return #ICONS end,
    ForEach = function(_, fn)
        if BREAK then error("no list") end
        for i, e in ipairs(ICONS) do
            fn(i, { get = function() return { IconId = { ToString = function() return e[1] end }, Location = { X = e[2], Y = e[3] } } end })
        end
    end,
}
function SUB:AddIcon(id, loc) ICONS[#ICONS + 1] = { id, loc.X, loc.Y } return #ICONS - 1 end
function SUB:RemoveIcon(i) assert(ICONS[i + 1], "no such icon") table.remove(ICONS, i + 1) return true end
package.loaded.native = { first = function(c) assert(c == "VoyageMapIconSubsystem") return SUB end, hooks = function() return true end,
    onCall = function(path, fn) clickFn = fn return true end }
StaticFindObject = function() return { IsValid = function() return true end, GetAddress = function() return 1 end } end
local function line(...) local t = { ... } for i = 1, #t do t[i] = tostring(t[i]) end return table.concat(t, "|") end
MI = require("mapicons")
MI.init({ send = function(...) sent[#sent + 1] = line(...) end, sendHost = function(...) sent[#sent + 1] = "H:" .. line(...) end,
          sendTo = function(to, ...) sent[#sent + 1] = to .. ":" .. line(...) end },
    { role = function() return ROLE end }, function(fmt, ...) logs[#logs + 1] = string.format(fmt, ...) end)
function msg(from, ...) local m = { ... } table.insert(m, 2, "1") m.from = from return MI.handle(m) end
'''


def _sent(game):
    return list(game.eval('sent').values())


def test_an_icon_set_or_removed_here_is_sent(game):
    game.run(SETUP)
    game.run('ICONS = { { "Done", 100.04, -200 } } MI.tick(1)')      # what is there at the start: nothing sent
    assert _sent(game) == []
    game.run('ICONS[2] = { "Done", 5000.26, 7000 } MI.tick(2.1)')      # the length changed
    assert _sent(game) == ["mapicon|+|Done|5000.3|7000.0"]
    game.run('table.remove(ICONS, 1) ICONS[2] = { "Flag", 1, 2 } MI.tick(2.5)')   # same length, inside the second: not seen yet
    assert len(_sent(game)) == 1
    game.run('clickFn() MI.tick(2.6)')                               # the map was clicked: looked at once
    assert sorted(_sent(game)[1:]) == ["mapicon|+|Flag|1.0|2.0", "mapicon|-|Done|100.0|-200.0"]
    game.run('ICONS[2] = { "Flag", 9, 9 } MI.tick(13)')              # nothing heard: the look every 10 s finds it
    assert len(_sent(game)) == 5


def test_another_players_icon_is_set_and_removed_here_and_not_sent_back(game):
    game.run(SETUP)
    game.run('ICONS = { { "Done", 1, 1 }, { "Done", 50, 60 } } MI.tick(1)')
    assert game.eval('msg(2, "mapicon", "+", "Done", "300.5", "-400.0")') is True
    assert game.eval('#ICONS') == 3 and game.eval('ICONS[3][2]') == 300.5
    game.run('msg(2, "mapicon", "+", "Done", "300.9", "-400.2")')    # the same place: not twice
    assert game.eval('#ICONS') == 3
    game.run('msg(3, "mapicon", "-", "Done", "50.0", "60.0") msg(3, "mapicon", "-", "Done", "50.0", "60.0")')
    assert game.eval('#ICONS') == 2 and game.eval('ICONS[2][2]') == 300.5
    game.run('msg(2, "mapicon", "+", "bad|id", "1", "1") msg(2, "mapicon", "?", "Done", "1", "1") msg(2, "mapicon", "+", "Done", "x", "1")')
    assert game.eval('#ICONS') == 2
    game.run('clickFn() MI.tick(5) MI.tick(20)')
    assert _sent(game) == []
    assert game.eval('MI.handle({ "scan", "1" })') is False


def test_a_guest_takes_the_hosts_list(game):
    game.run(SETUP)
    game.run('ROLE = "guest" ICONS = { { "Done", 1, 1 }, { "Old", 2, 2 }, { "Done", 3, 3 } } MI.tick(1) MI.tick(3) MI.tick(7)')
    assert _sent(game) == ["H:mapask", "H:mapask"]                   # asked again while unanswered
    game.run('msg(2, "mapicons", "Done:9.0:9.0")')                   # not from the host: ignored
    assert game.eval('#ICONS') == 3
    game.run('msg(1, "mapicons", "Done:3.0:3.0,Flag:70.5:80.0,Done:1.0:1.0")')
    got = sorted((e[1], e[2]) for e in ({k: v for k, v in i.items()} for i in game.eval('ICONS').values()))
    assert got == [("Done", 1), ("Done", 3), ("Flag", 70.5)]
    game.run('MI.tick(20) MI.tick(40)')
    assert len(_sent(game)) == 2                                     # answered: not asked again, nothing sent back
    game.run('msg(1, "mapicons", "-")')
    assert game.eval('#ICONS') == 0


def test_the_host_answers_with_its_list_and_nobody_else_does(game):
    game.run(SETUP)
    game.run('ICONS = { { "Done", 1.25, -2 }, { "Flag", 3, 4 } } MI.tick(1) msg(3, "mapask")')
    assert _sent(game) == ["3:mapicons|Done:1.2:-2.0,Flag:3.0:4.0"] or _sent(game) == ["3:mapicons|Done:1.3:-2.0,Flag:3.0:4.0"]
    game.run('sent = {} ICONS = {} msg(3, "mapask")')
    assert _sent(game) == ["3:mapicons|-"]
    game.run('sent = {} ROLE = "guest" msg(3, "mapask")')
    assert _sent(game) == []


def test_alone_nothing_is_read_and_a_failure_switches_it_off_for_the_world(game):
    game.run(SETUP)
    game.run('ROLE = nil BREAK = true MI.tick(1) MI.tick(30)')
    assert game.eval('#logs') == 0
    game.run('ROLE = "host" MI.tick(40)')
    assert any("not shared in this world any more" in l for l in game.eval('logs').values())
    game.run('BREAK = false n = #logs ICONS = { { "Done", 1, 1 } } MI.tick(60) msg(2, "mapicon", "+", "Done", "5", "5")')
    assert game.eval('#ICONS') == 1 and _sent(game) == []
    game.run('MI.reset() MI.tick(100) ICONS[2] = { "Done", 7, 7 } MI.tick(102)')   # the next world: on again
    assert _sent(game) == ["mapicon|+|Done|7.0|7.0"]
