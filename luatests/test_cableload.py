"""cableload.lua: the game plugs the cables of a save in again some 14 s after
the load. A save before that took them out again (183 plugged in, then 132 out
at one end; two copies of the game, 2026-12-19), so no save until it is done."""
import pytest

SETUP = '''
CABLES = {}
function cable(a, b)
    local c = { SocketIDA = a, SocketIDB = b, bDisconnectedA = true, bDisconnectedB = true }
    function c:IsValid() return true end
    CABLES[#CABLES + 1] = c
    return c
end
function plug(c) c.bDisconnectedA, c.bDisconnectedB = false, false end
COUNTS = 0
require("native").all = function(name)
    assert(name == "ModulesConnectCable")
    COUNTS = COUNTS + 1
    return CABLES
end
load_ = require("cableload")
load_.reset()
T = 100
function run(s) for _ = 1, s * 4 do T = T + 0.25 load_.tick(T) end end
'''


@pytest.fixture
def cl(game):
    game.run(SETUP)
    return game


def test_waits_until_the_game_has_plugged_the_cables_in(cl):
    cl.run('a, b = cable(1, 2), cable(3, 4) run(6)')
    assert not cl.eval('load_.ready()')
    cl.run('plug(a) run(1)')
    assert not cl.eval('load_.ready()')                # the other may be a moment later
    cl.run('plug(b) run(1)')
    assert cl.eval('load_.ready()')


def test_a_cable_that_never_goes_in_holds_nothing_up_once_the_others_are_in(cl):
    cl.run('a = cable(1, 2) cable(5, 6) run(6) plug(a) run(4)')
    assert cl.eval('load_.ready()')


def test_a_world_without_cables_to_plug_is_ready_at_once(cl):
    cl.run('cable(0, 0) local c = cable(7, 0) c.bDisconnectedA = false load_.tick(T)')
    assert cl.eval('load_.ready()')


def test_not_waited_for_longer_than_the_limit(cl):
    cl.run('cable(5, 6) run(load_.CFG.LONGEST - 2)')
    assert not cl.eval('load_.ready()')
    cl.run('run(4)')
    assert cl.eval('load_.ready()')


def test_the_next_world_is_waited_for_again_and_nothing_is_counted_after(cl):
    cl.run('a = cable(1, 2) plug(a) load_.tick(T) N = COUNTS run(10)')
    assert cl.eval('load_.ready()') and cl.eval('COUNTS == N')
    cl.run('load_.reset() cable(3, 4) run(5)')
    assert not cl.eval('load_.ready()')
