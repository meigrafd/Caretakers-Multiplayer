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


SWARMS = 'package.loaded.swarms = { fullDone = {} }'


def test_a_burst_sack_is_still_destroyed_in_full(game):
    # A burst sets bDestroyed too and the sack grows again; removed with
    # DestroyActor alone it could hang there again after loading.
    game.run(SETUP + EGG + SWARMS)
    game.run("e = egg(-603, true) tick() goneFrom(-603, 2)")
    assert game.eval("e.destroyEgg") is True
    assert -603 not in _destroyed(game)
    assert game.eval('package.loaded.swarms.fullDone["/Game/L.L:Piece-603"]') is True


def test_a_sack_destroyed_in_full_before_is_removed_as_before(game):
    game.run(SETUP + EGG + SWARMS)
    game.run('package.loaded.swarms.fullDone["/Game/L.L:Piece-604"] = true e = egg(-604, true) tick() goneFrom(-604, 2)')
    assert game.eval("e.destroyEgg") is None
    assert -604 in _destroyed(game)


def _far(game, cls, name, metres):
    game.run(f'''a = {{ K2_GetActorLocation = function() return {{ X = {metres * 100}, Y = 0, Z = 0 }} end,
        GetFName = function() return {{ ToString = function() return "{name}" end }} end,
        GetClass = function() return {{ GetFName = function() return {{ ToString = function() return "{cls}" end }} end }} end }}''')
    return game.eval("props.farAway(a)")


def test_egg_sacks_count_as_removed_up_to_200_m(game):
    # Night water sacks around the moored boat went 30-90 m from the host and
    # were taken for unloads: the guests kept them (2026-12-16).
    game.run(SETUP)
    assert _far(game, "BP_Night_Water_Eggsack_C", "BP_Night_Water_Eggsack_C_1", 60) is False
    assert _far(game, "BP_EggSack02_C", "BP_EggSack02_C_3", 150) is False
    assert _far(game, "BP_Night_Water_Eggsack_C", "BP_Night_Water_Eggsack_C_1", 250) is True
    assert _far(game, "BP_DynamicMeshActor_C", "Crate_1", 60) is True
    assert _far(game, "BP_DynamicMeshActor_C", "Crate_1", 20) is False
