"""vehicles.lua, a vehicle's key (M.keyFor): built this session it has another
save id in each game, so it is keyed by props.wire, the builder's tagged id in
every game (user 2026-12-13: the gyrocopter was three vehicles for three
players). One from the save keeps its bare id."""
import pytest

SETUP = '''
package.loaded.props = { wire = function(id)
    if id == "-111" then return "h-111" end      -- the host's own, built now
    if id == "-222" then return "h-111" end      -- a guest's copy of it
    return id
end }
v = require("vehicles")
'''


@pytest.fixture
def g(game):
    game.run(SETUP)
    return game


def test_same_key_for_the_builder_and_a_copy(g):
    assert g.eval('v.keyFor(-111)') == "vh-111"
    assert g.eval('v.keyFor(-222)') == "vh-111"


def test_from_the_save_keeps_its_id(g):
    assert g.eval('v.keyFor(-333)') == "v-333"


def test_no_id(g):
    assert g.eval('v.keyFor(0)') is None
    assert g.eval('v.keyFor(nil)') is None


def test_props_failing_keeps_the_bare_id(game):
    game.run('package.loaded.props = { wire = function() error("x") end } v = require("vehicles")')
    assert game.eval('v.keyFor(-5)') == "v-5"
