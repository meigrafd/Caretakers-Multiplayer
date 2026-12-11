"""An egg sack another player broke was taken away here with
K2_DestroyActor, which the save never knew: after loading, every broken
sack hung there again (user 2026-12-10). It now goes through the game's own
DestroyEgg(true); anything else is removed as before."""
from test_props_gone_race import SETUP

EGG = '''
function egg(id, destroyed)
    local a, pc = piece(id, 1)
    a.EggSackInfo = { bDestroyed = destroyed or false }
    function a:GetClass() return { GetFName = function() return { ToString = function() return "BP_EggSack02_Tiny_C" end } end } end
    function a:DestroyEgg(full) self.destroyEgg = full end
    COMPS[#COMPS + 1] = pc
    return a, pc
end
'''


def _destroyed(game):
    return [game.eval("destroyed[%d]" % i) for i in range(1, game.eval("#destroyed") + 1)]


def test_a_broken_egg_sack_goes_through_destroy_egg(game):
    game.run(SETUP + EGG)
    game.run("e = egg(-600) tick() goneFrom(-600, 2)")
    assert game.eval("e.destroyEgg") is True
    assert -600 not in _destroyed(game)


def test_an_egg_sack_the_game_already_destroyed_is_removed_as_before(game):
    game.run(SETUP + EGG)
    game.run("e = egg(-601, true) tick() goneFrom(-601, 2)")
    assert game.eval("e.destroyEgg") is None
    assert -601 in _destroyed(game)


def test_other_pieces_are_removed_as_before(game):
    game.run(SETUP + EGG)
    game.run("local a, pc = piece(-602, 1) COMPS[#COMPS + 1] = pc tick() goneFrom(-602, 2)")
    assert -602 in _destroyed(game)
