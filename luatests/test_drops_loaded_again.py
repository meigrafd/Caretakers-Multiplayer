"""drops.lua: an area that loads around the player had the loot within reach taken for
the player's own drops (16 pieces at once in the game, 2026-12-29), and every other
game made a second one of each. The save's records know those as they begin play."""
import pytest

from conftest import table
from test_drops_bind import SETUP, _errors

HERE = SETUP + """
RECORDS = {}
function props.recorded(id) return RECORDS[id] == true end
function comes(name, known) a = looseItem(name, IRON, 100) RECORDS[a.id] = known begin(a) for _ = 1, 100 do tick() end end
"""


def test_loot_loaded_beside_the_player_is_no_drop(game):
    game.run(HERE + 'comes("Loot", true)')
    assert table(game.eval("drops_sent()")) == []
    assert game.eval("next(props.sentDrops)") is None        # and may be taken away for another player
    assert _errors(game) == []


def test_a_new_one_is(game):
    game.run(HERE + 'comes("New", false)')
    assert len(table(game.eval("drops_sent()"))) == 1


def test_an_inventory_emptied_as_the_area_loads_makes_no_difference(game):
    """The game says so for the area's own machines too (measured 2026-12-29)."""
    game.run(HERE + 'drops.handed() comes("Loot", true)')
    assert table(game.eval("drops_sent()")) == []


def test_a_grabbed_piece_is_told_though_the_save_knows_it(game):
    game.run(HERE + 'a = looseItem("Grabbed", IRON, 100) RECORDS[a.id] = true drops.adopt(a)')
    assert len(table(game.eval("drops_sent()"))) == 1


def test_one_the_save_takes_up_before_it_is_looked_at_is_still_a_drop(game):
    """Made while crafting it is looked at some seconds later, and an autosave may come first."""
    game.run(HERE + """
        BUSY = true
        PAWN_FAB = obj({ IsFabricating = function() return BUSY end, GetQueueLength = function() return 0 end })
        PLAYER.VoyageFabricator = PAWN_FAB
        tick()
        a = looseItem("New", IRON, 100) begin(a) tick()
        EARLY = #drops_sent()
        RECORDS[a.id], BUSY = true, false
        for _ = 1, 100 do tick() end
    """)
    assert game.eval("EARLY") == 0 and len(table(game.eval("drops_sent()"))) == 1


DECK = HERE + """
B = obj({ GetTransform = function() return {} end })
function props.onBoat() return true end
OWN, HIDDEN, SHOWN, welds = false, 0, 0, 0
function props.ownsPhysicsAt() return OWN end
function props.deckBoat() return B end
package.loaded.boat = { keyOf = function() return "b1" end, list = function() return {} end }
objects["/Script/Engine.Default__KismetMathLibrary"] = obj({ InverseTransformLocation = function(_, t, l) return l end })
function props.weldOnBoat() welds = welds + 1 end
function props.hideOutput() HIDDEN = HIDDEN + 1 end
function props.revealOutput() SHOWN = SHOWN + 1 end
"""


@pytest.mark.parametrize("known", ["false", "true"])
def test_cargo_loaded_on_a_boat_another_moves_is_fastened(game, known):
    game.run(DECK + 'comes("Deck", %s)' % known)
    assert game.eval("a.physics") is False and game.eval("welds") == 1


def test_cargo_loaded_on_a_boat_taken_over_meanwhile_is_not_welded(game):
    game.run(DECK + 'a = looseItem("Deck", IRON, 100) RECORDS[a.id] = true begin(a) OWN = true for _ = 1, 100 do tick() end')
    assert game.eval("welds") == 0


def test_cargo_hidden_as_it_came_is_shown_again(game):
    game.run(DECK + 'drops.machines = { nearMachine = function() return {} end, runsJob = function() return true end } comes("Deck", true)')
    assert game.eval("HIDDEN") == 1 and game.eval("SHOWN") == 1


@pytest.mark.parametrize("flies", ["true", "false"])
def test_a_piece_drawn_to_the_player_is_let_go_again(game, flies):
    """A guest's dismantled parts stayed lying on the ship, frozen (user 2027-01-02)."""
    game.run(DECK + """
        function props.flies(a) if %s then a.physics = true return true end return false end

        comes("Part", false)""" % flies)
    assert game.eval("a.physics") is (flies == "true")
    assert game.eval("welds") == (0 if flies == "true" else 1)
    assert len(table(game.eval("drops_sent()"))) == 1
    assert _errors(game) == []


def test_what_an_own_decoy_became_is_told_however_far_it_was_thrown(game):
    game.run(HERE + """
        function far(name) a = looseItem(name, IRON, 2000) begin(a) for _ = 1, 100 do tick() end end
        far("Else")
        EARLY = #drops_sent()
        package.loaded.thrown = { spentAt = function(l) return l.X == 2000 end }
        far("Spent")
    """)
    assert game.eval("EARLY") == 0 and len(table(game.eval("drops_sent()"))) == 1
