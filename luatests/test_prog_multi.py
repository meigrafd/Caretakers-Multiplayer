"""prog.lua with several players (audit #68): snapshots of several senders
arriving before a tick are merged (the larger of each value, skills of all),
and the host answers only a player whose snapshot is behind, to that player
alone; a player who left is not answered."""
from test_prog_skills import FAKE

MULTI = '''
TO = {}
NET.sendTo = function(slot, kind, ...) TO[#TO + 1] = { slot = slot, kind = kind } end
leaveFns = {}
prog.peers = { onLeave = function(fn) leaveFns[#leaveFns + 1] = fn end }
prog.init(NET, logFn, localPC, nowFn, LOBBY, "main")
function leave(slot) for _, fn in ipairs(leaveFns) do fn(slot) end end
function snap(from, level, cap, skills, enh)
    prog.handle({ "prog", "1", tostring(level), "0", tostring(cap), skills or "", enh or "", "3", from = from })
end
function answered()
    local t = {}
    for _, e in ipairs(TO) do t[#t + 1] = e.slot end
    table.sort(t)
    return table.concat(t, ",")
end
'''


def _game(game, host):
    game.run(FAKE)
    game.run('prog = require("prog")')
    if host:
        game.run('NET.isHost = function() return true end LOBBY.role = function() return "host" end')
    game.run(MULTI)
    game.run('PS = newPS({ "/Game/S/A.A" }, { ["/Game/E/X.X"] = 2 }, 5, 50)')
    game.run('CLOCK = CLOCK + 3 prog.tick() SENT = {}')


def test_snapshots_of_several_players_are_merged(game):
    _game(game, host=False)
    game.run('snap(2, 6, 40, "/Game/S/B.B", "/Game/E/X.X=1")')
    game.run('snap(3, 4, 90, "/Game/S/C.C", "/Game/E/X.X=4")')
    game.run('snap(4, 5, 10, "", "")')
    game.run('CLOCK = CLOCK + 3 prog.tick()')
    assert game.eval('PS.PlayerGameProgress.PlayerData.Level') == 6
    assert game.eval('PS.PlayerGameProgress.PlayerData.LevelCapExp') == 90
    assert game.eval('PS.held["/Game/S/B.B"] and PS.held["/Game/S/C.C"] and PS.held["/Game/S/A.A"]') is True
    assert game.eval('PS.enh["/Game/E/X.X"]') == 4


def test_the_host_answers_only_the_players_behind(game):
    _game(game, host=True)
    game.run('snap(2, 3, 50, "/Game/S/A.A", "/Game/E/X.X=2")')   # behind in level
    game.run('snap(3, 5, 50, "/Game/S/A.A", "/Game/E/X.X=2")')   # in step
    game.run('snap(4, 5, 50, "", "/Game/E/X.X=2")')              # lacks a skill
    game.run('CLOCK = CLOCK + 3 prog.tick()')
    assert game.eval('answered()') == "2,4"


def test_a_guest_never_answers(game):
    _game(game, host=False)
    game.run('snap(2, 3, 50, "", "") CLOCK = CLOCK + 3 prog.tick()')
    assert game.eval('answered()') == ""


def test_a_player_who_left_is_not_answered(game):
    _game(game, host=True)
    game.run('snap(2, 3, 50, "", "") snap(3, 3, 50, "", "") leave(3)')
    game.run('CLOCK = CLOCK + 3 prog.tick()')
    assert game.eval('answered()') == "2"
