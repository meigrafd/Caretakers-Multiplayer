"""A weld onto loose loot only the sender's game has (user 2026-12-15, two
crashes): the piece underneath goes out as a drop first, the receiver waits
for its copy, and an empty object is never asked for its name."""
from test_props_absent import ABSENT
from test_props_index import SETUP
from test_props_watch import OWN

SEND = OWN + '''
package.loaded.drops = { adopt = function(o) sent[#sent + 1] = "drop" if adoptable then props.sentDrops[1] = true return true end end }
adoptable = true
pcomp = { PersistentUniqueId = 0, IsValid = function() return true end, GetAddress = function() return 77 end,
    GetOwner = function() return wallOwner end }
wallOwner.GetComponentByClass = function() return pcomp end
wallOwner.GetFName = function() return { ToString = function() return "Pallet" end } end
wallOwner.GetAddress = function() return 78 end
function named(n) wallOwner.GetFullName = function() return "Pallet /Game/L.L:PersistentLevel." .. n end end
function go(id)
    c = piece()
    props.watch(id, c, true)
    c.welded = true
    props.watchTick(id)
end
function first(word) for i, s in ipairs(sent) do if s:sub(1, #word) == word then return i, s end end end
'''

RECEIVE = SETUP + ABSENT + '''
handled = 0
touched = 0
-- UE4SS's wrapper around nothing: only IsValid and GetAddress may be called.
null = setmetatable({ IsValid = function() return false end, GetAddress = function() return 0 end },
    { __index = function(_, k) touched = touched + 1 error("the game would be gone: " .. k) end })
step()
pc, owner = addThing(-60)
owner.RootComponent = { IsValid = function() return true end }
settle("-60")
'''


def _logs(game, name="logs"):
    return list(game.eval(name).values())


def test_the_piece_underneath_goes_out_before_the_weld(game):
    game.run(SEND)
    game.run('named("BP_Donk_Pallet_New_C_2147431369") go("h1")')
    drop, weld = game.eval('(first("drop"))'), game.eval('(first("weld|"))')
    assert drop and weld and drop < weld
    assert "p/Game" not in game.eval('select(2, first("weld|"))')


def test_a_piece_that_cannot_go_out_leaves_the_item_resting(game):
    game.run(SEND)
    game.run('adoptable = false named("BP_Donk_Pallet_New_C_2147431369") go("h1")')
    assert game.eval('first("weld|")') is None
    assert game.eval('first("rest|")') is not None
    assert game.eval('pcomp.PersistentUniqueId') == 0


def test_a_wall_of_the_level_still_goes_by_its_path(game):
    game.run(SEND)
    game.run('named("Wall_12") go("h1")')
    assert game.eval('first("drop")') is None
    assert "|p/Game/L.L:PersistentLevel.Wall_12|" in game.eval('select(2, first("weld|"))')


def test_an_empty_parent_is_not_asked_for_its_name(game):
    game.run(RECEIVE)
    game.run('StaticFindObject = function() return null end weld("-60", "p/Game/Pallet_2147431369")')
    assert game.eval('touched') == 0
    assert any("weld -60" in l and "the parent" in l for l in _logs(game))


def test_an_empty_owner_is_not_asked_for_its_name(game):
    game.run(RECEIVE)
    game.run('ppc = addThing(-61) ppc.owner = null settle("-61") weld("-60", "-61")')
    assert game.eval('touched') == 0


def test_the_weld_waits_for_the_copy_underneath(game):
    game.run(RECEIVE)
    game.run('''
        weld("-60", "g2x1_-5")
        IX = up("IX")
        waits = IX.hung["-60"] ~= nil
        props.claimed("g2x1_-5")
    ''')
    assert game.eval('waits') is True
    assert not any("cannot find the parent" in l for l in _logs(game))
    # Tried again as the copy came (here without an alias, so it waits anew).
    assert sum("waiting for it" in l for l in _logs(game, "dlogs")) == 2


def test_a_later_word_ends_the_wait(game):
    game.run(RECEIVE)
    game.run('''
        weld("-60", "g2x1_-5")
        pcall(props.handle, { "rest", "1", "-60", from = 2 })
    ''')
    assert game.eval('up("IX").hung["-60"]') is None
