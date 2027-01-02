"""seamines.lua: a sea mine floats at the same place for everybody."""
import pytest

from conftest import table

SETUP = """
SENT, HERE, KEEPS, MINES, NAMES = {}, { X = 0, Y = 0, Z = 0 }, true, {}, {}
CLOCK = 100
FName = function(s) return s end
local function yes() return true end
function mine(name, x, y)
    local a = { IsValid = yes, x = x, y = y, z = 50, vz = 7, GetAddress = function() return #name end }
    a.IsActorBeingDestroyed = function() return a.gone == true end
    a.K2_GetActorLocation = function() return { X = a.x, Y = a.y, Z = a.z } end
    a.K2_SetActorLocation = function(_, l) a.x, a.y, a.z, a.set = l.X, l.Y, l.Z, (a.set or 0) + 1 end
    a.GetClass = function() return { GetFName = function() return { ToString = function() return a.cls or "BP_SeaMine_C" end } end } end
    a.RootComponent = { GetPhysicsLinearVelocity = function() return { X = 1, Y = 1, Z = a.vz } end,
        SetPhysicsLinearVelocity = function(_, v) a.v = v end }
    a.name = name
    MINES[#MINES + 1], NAMES[name] = a, { IsValid = yes, GetOwner = function() return a end }
    return a
end
package.loaded.native = { hold = function(o) return o end, held = function(o) return o end, unhold = function() end, all = function() return MINES end }
package.loaded.alive = { of = function(o) return o and o.IsValid and o:IsValid() and o or nil end }
package.loaded.zone = { ownsAt = function() return KEEPS end }
package.loaded.boxes = { idOfActor = function(a) return a.name end }
PROPS = { wire = function(id) return id end, findById = function(w) return NAMES[w] end, taken = function(w) return w == HAND end }
local pawn = { IsValid = yes, K2_GetActorLocation = function() return HERE end }
FRIEND = { IsValid = yes, K2_GetActorLocation = function() return { X = 90000, Y = 0, Z = 0 } end }
PEERS = { each = function(f) if FRIEND then f(2, FRIEND) end end }
sm = require("seamines")
sm.init({ send = function(...) SENT[#SENT + 1] = table.concat({ ... }, "|") end }, function() return { IsValid = yes, Pawn = pawn } end,
    function() return CLOCK end, PROPS, PEERS)
function secs(n) for _ = 1, n * 20 do CLOCK = CLOCK + 0.05 sm.tick() end end
"""


@pytest.fixture
def sea(game):
    game.run(SETUP)
    return game


def test_the_one_who_keeps_the_place_tells_the_mines_near_anybody(sea):
    sea.run('mine("h1", 5000, 0) mine("h2", 100000, 0) mine("h3", 300000, 0) secs(1)')
    assert table(sea.eval("SENT")) == ["seam|h1=5000,0;h2=100000,0"]
    sea.run("KEEPS = false secs(8)")
    assert sea.eval("#SENT") == 1


def test_nobody_else_there_nothing_is_told(sea):
    sea.run('FRIEND = nil mine("h1", 5000, 0) secs(8)')
    assert sea.eval("#SENT") == 0


def test_out_of_sight_it_is_put_there_and_keeps_its_height(sea):
    sea.run('KEEPS = false a = mine("h1", 20000, 0) sm.handle({ "seam", "1", "h1=21000,500", from = 1 }) secs(1)')
    assert (sea.eval("a.x"), sea.eval("a.y"), sea.eval("a.z"), sea.eval("a.set")) == (21000, 500, 50, 1)


def test_in_sight_it_drifts_there_slowly(sea):
    sea.run('KEEPS = false a = mine("h1", 6000, 0) sm.handle({ "seam", "1", "h1=7000,0", from = 1 }) secs(1)')
    assert sea.eval("a.set") is None
    assert (round(sea.eval("a.v.X")), round(sea.eval("a.v.Y")), sea.eval("a.v.Z")) == (100, 0, 7)


@pytest.mark.parametrize("place, word", (("1000, 0", "2000,0"), ("6000, 0", "1000,0"), ("6000, 0", "6100,0"), ("6000, 0", "60000,0")))
def test_left_alone_close_to_the_player_or_as_good_as_there_or_far_off(sea, place, word):
    sea.run('KEEPS = false a = mine("h1", %s) sm.handle({ "seam", "1", "h1=%s", from = 1 }) secs(1)' % (place, word))
    assert sea.eval("a.set") is None and sea.eval("a.v") is None


def test_not_what_is_no_mine_nor_mine_to_keep_nor_in_a_hand(sea):
    sea.run('a = mine("h1", 20000, 0) sm.handle({ "seam", "1", "h1=21000,0", from = 1 }) secs(1)')
    assert sea.eval("a.set") is None                        # this game keeps the place itself
    sea.run('KEEPS = false a.cls = "BP_Buoy_C" sm.handle({ "seam", "1", "h1=21000,0", from = 1 }) secs(1) a.cls = nil')
    sea.run('HAND = "h1" sm.handle({ "seam", "1", "h1=21000,0;h9=1,1", from = 1 }) secs(1)')
    assert sea.eval("a.set") is None


def test_an_old_word_no_longer_counts(sea):
    sea.run('KEEPS = false a = mine("h1", 6000, 0) sm.handle({ "seam", "1", "h1=9000,0", from = 1 }) secs(11) a.v = nil secs(2)')
    assert sea.eval("a.v") is None
