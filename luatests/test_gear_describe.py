"""gear.lua: the line a bug report gets on what is worn (user 2026-12-20,
report 20261220-013144: a puppet showed a tool at the holster its player said
he did not have; neither log said what that player's game listed as worn nor
what the puppet had been given). gear.describe names the pieces this game
sends and every other player's as last received, each with the bone it hangs
on; the body's paint is left out."""
from test_gear_wait import SETUP

TOOL = "K,/Game/Meshes/SK_PetrolDismantler.SK_PetrolDismantler,holster_r,1,2,3,0,0,0,1.00,1.00,1.00,-"
PACK = "K,/Game/Meshes/SK_Backpack.SK_Backpack,None,0,0,0,0,0,0,1.00,1.00,1.00,/Game/Mats/M_A.M_A"
PAINT = "M,0,/Game/Mats/MI_Head_Flames.MI_Head_Flames"


def test_what_a_puppet_was_given_is_named_with_the_bone_it_hangs_on(game):
    game.run(SETUP)
    game.run(f'recv("{PAINT};{TOOL};{PACK}")')
    assert game.eval("gear.describe()") == "own - | player 2 SK_Backpack@None SK_PetrolDismantler@holster_r"


def test_an_empty_list_and_no_list_read_as_nothing(game):
    game.run(SETUP)
    assert game.eval("gear.describe()") == "own -"
    game.run('recv("-")')
    assert game.eval("gear.describe()") == "own - | player 2 -"


def test_the_line_follows_the_list_last_received(game):
    game.run(SETUP)
    game.run(f'recv("{TOOL}") recv("{PACK}")')
    assert game.eval("gear.describe()") == "own - | player 2 SK_Backpack@None"


def test_the_report_asks_for_it():
    src = open("mod/CoopSync/Scripts/reportstate.lua", encoding="utf-8").read()
    assert 'bugreport.addState("worn", function() return require("gear").describe() end)' in src
