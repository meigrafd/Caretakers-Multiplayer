"""A player's character puppet keeps its health (report 20261221-215325):
under water the game takes a character's health after about 66 s, the puppet
of every diving player died in the other games every 80 s, with the game's
death sound. The look that asks every second whether a puppet broke fills
the health up again."""
from conftest import table
from test_peers_frame import _errors, _setup, _walk

SURVIVAL = '''
-- The puppet's survival component: health as the game keeps it (type 8).
function survival(a, health, max)
    local s = { v = { [8] = health }, max = { [8] = max }, sets = {}, maxReads = 0, reads = 0 }
    function s:IsValid() return true end
    function s:HasAttribute(t) return self.v[t] ~= nil end
    function s:GetAttributeMaxValue(t, o) self.maxReads = self.maxReads + 1 o.OutValue = self.max[t] return true end
    function s:GetAttributeValue(t, o) self.reads = self.reads + 1 o.OutValue = self.v[t] return true end
    function s:SetAttributeValue(t, v, notify)
        self.sets[#self.sets + 1] = string.format("%d=%s notify %s", t, tostring(v), tostring(notify))
        self.v[t] = v
    end
    a.SurvivalComponent = s
    return s
end
-- Debug lines go through log.lua itself.
local LOG = require("log")
LOG.debugOn = true
LOG.sink = function(_, fmt, ...) logs[#logs + 1] = string.format(fmt, ...) end
function healthLines()
    local out = {}
    for _, l in ipairs(logs) do if l:find("health", 1, true) then out[#out + 1] = l end end
    return out
end
'''


def _start(game, mode="pawn"):
    _setup(game, mode)
    game.run(SURVIVAL)


def test_a_puppets_lost_health_is_filled_up_again(game):
    _start(game)
    game.run('a = makePuppet(2) s = survival(a, 62.5, 100)')
    _walk(game, [2], 100, 101.5, frames=False)
    assert table(game.eval('s.sets')) == ["8=100 notify false"]
    assert game.eval('s.v[8]') == 100
    assert table(game.eval('healthLines()')) in (["puppet 2: health 63 of 100, filled up (said once per puppet)"],
                                                 ["puppet 2: health 62 of 100, filled up (said once per puppet)"])
    assert _errors(game) == []


def test_it_is_filled_up_every_second_and_said_once(game):
    _start(game)
    game.run('a = makePuppet(2) s = survival(a, 92.5, 100)')
    _walk(game, [2], 100, 100.5, frames=False)
    game.run('s.v[8] = 92.5')                                 # the game takes it again
    _walk(game, [2], 100.5, 102, frames=False)
    assert game.eval('#s.sets') == 2
    assert game.eval('s.v[8]') == 100
    assert game.eval('#healthLines()') == 1
    assert game.eval('s.maxReads') == 1                       # its full health is asked once
    assert game.eval('s.reads') <= 4                          # and its health once a second, not every tick


def test_full_health_is_left_alone(game):
    _start(game)
    game.run('a = makePuppet(2) s = survival(a, 100, 100)')
    _walk(game, [2], 100, 102, frames=False)
    assert game.eval('#s.sets') == 0
    assert table(game.eval('healthLines()')) == []


def test_a_puppet_without_health_or_survival_component_is_left_alone(game):
    _start(game)
    game.run('a = makePuppet(2) s = survival(a, 50, 100) s.v[8] = nil b = makePuppet(3)')
    _walk(game, [2, 3], 100, 102, frames=False)
    assert game.eval('#s.sets') == 0
    assert _errors(game) == []
    assert table(game.eval('healthLines()')) == []


def test_an_error_of_the_game_is_said_and_does_not_stop_the_puppet(game):
    _start(game)
    game.run('a = makePuppet(2) s = survival(a, 50, 100) s.GetAttributeValue = function() error("gone") end')
    _walk(game, [2], 100, 102, frames=False)
    assert game.eval('a.moves + a.rel') > 0                   # still placed
    assert "puppet health error (puppet 2)" in (game.eval('faults.repeats()') or "") + " ".join(table(game.eval('logs')))


def test_the_old_mesh_puppet_is_not_asked(game):
    _start(game, "mesh")
    game.run('a = makePuppet(2) s = survival(a, 50, 100)')
    _walk(game, [2], 100, 102, frames=False)
    assert (game.eval('s.reads'), game.eval('#s.sets')) == (0, 0)
