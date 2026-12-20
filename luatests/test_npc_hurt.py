"""npc.lua: the damage this player takes, in the debug log. The cold takes
health every frame (0.25 a second in 60 parts), and each part was a line
"player: took 0.0 damage": 60 lines a second, 91 % of a guest's log (two
copies on one PC, 2026-12-20). It is summed: written when nothing came for a
second, or every 10 s while it goes on, with the largest single hit."""

from test_npc_line import SETUP

FAKES = '''
hooks, lines = {}, {}
RegisterHook = function(name, fn) hooks[name] = fn end
log = require("log")
oldSink, oldDebug = log.sink, log.debugOn
log.sink = function(level, fmt, ...) if level == "debug" then lines[#lines + 1] = string.format(fmt, ...) end end
log.debugOn = true
me = { IsValid = function() return true end, GetAddress = function() return 77 end }
function box(v) return { get = function() return v end } end
function hit(d) hooks["/Script/Voyage.VoyageBaseCharacter:OnTakeAnyDamageHandler"](nil, box(me), box(d), nil, box(nil)) end
function took()
    local t = {}
    for _, l in ipairs(lines) do if l:find("^player: took") then t[#t + 1] = l end end
    lines = {}
    return table.concat(t, "; ")
end
'''


def _guest(game):
    game.run(SETUP)
    game.run(FAKES)
    game.run('fakeNet.me = 2')
    game.run('npc.init(fakeNet, function() end, function() return { Pawn = me } end, function() return clock end,'
             ' function() end, false)')
    game.run('npc.reset() npc.tick()')          # a guest's tick puts the hook in
    assert game.eval('hooks["/Script/Voyage.VoyageBaseCharacter:OnTakeAnyDamageHandler"] ~= nil')
    game.run('took()')


def _clean(game):
    game.run('npc.reset() log.sink, log.debugOn = oldSink, oldDebug')


def test_a_bite_is_one_line_once_nothing_more_comes(game):
    _guest(game)
    game.run('hit(1) npc.tick()')
    assert game.eval('took()') == ""             # the same moment: more may come
    game.run('clock = clock + 0.5 npc.tick()')
    assert game.eval('took()') == ""
    game.run('clock = clock + 0.5 npc.tick()')
    assert game.eval('took()') == "player: took 1.0 damage"
    game.run('clock = clock + 5 npc.tick()')
    assert game.eval('took()') == ""             # written once
    _clean(game)


def test_the_cold_is_a_line_every_ten_seconds_not_one_a_frame(game):
    _guest(game)
    # 25 s of cold, a tick each frame, a bite at 12 s (64 frames a second:
    # the test's clock then has no rounding).
    game.run('for f = 1, 1600 do clock = clock + 1 / 64 hit(0.25 / 64) if f == 768 then hit(1) end npc.tick() end')
    got = game.eval('took()').split("; ")
    assert len(got) == 2, got
    assert got[0] == "player: took 2.5 damage in 641 hits over 10.0 s, largest 0.004"
    assert got[1] == "player: took 3.5 damage in 642 hits over 10.0 s, largest 1.000"
    # Warm again: the rest follows a second after the last part.
    game.run('clock = clock + 0.9 npc.tick()')
    assert game.eval('took()') == ""
    game.run('clock = clock + 0.2 npc.tick()')
    assert game.eval('took()') == "player: took 1.2 damage in 318 hits over 5.0 s, largest 0.004"
    _clean(game)


def test_what_was_not_written_is_written_when_the_world_ends(game):
    _guest(game)
    game.run('hit(2) hit(3) npc.reset()')
    assert game.eval('took()') == "player: took 5.0 damage in 2 hits over 0.0 s, largest 3.000"
    game.run('clock = clock + 20 npc.tick()')
    assert game.eval('took()') == ""
    _clean(game)


def test_nothing_is_kept_with_the_debug_log_off(game):
    _guest(game)
    game.run('log.debugOn = false hit(1)')
    assert game.eval('npc.hurt == nil')
    _clean(game)


def test_damage_to_this_player_is_not_looked_up_as_a_creature(game):
    # Before, with the debug log off, each part of the cold went on to be
    # looked up as a puppet and as a creature's copy (its full name read).
    _guest(game)
    game.run('names = 0 function me:GetFullName() names = names + 1 return "BP_Player_C /Game/Map.Map:PersistentLevel.Me" end')
    game.run('log.debugOn = false hit(1) log.debugOn = true hit(1)')
    assert game.eval('names') == 0
    _clean(game)
