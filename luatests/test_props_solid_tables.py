"""props.lua: a table fastened query only on a followed boat is solid while
something is carried or comes to rest beside it; before, a monitor set on it
sank in and the boat's owner's game threw it out again (found by Bemno)."""
import pytest

from test_props_watch import SETUP

TABLES = SETUP + '''
local function up(name)
    for i = 1, 60 do
        local k, v = debug.getupvalue(props.solidTick, i)
        if k == name then return v, i end
    end
end
IX = up("IX")
function comp(addr, x)
    local c = { x = x, col = 1, BodyInstance = { bAutoWeld = true }, parent = { IsValid = function() return true end } }
    function c:IsValid() return true end
    function c:GetAddress() return addr end
    function c:GetAttachParent() return self.parent end
    function c:K2_GetComponentLocation() return { X = self.x, Y = 0, Z = 0 } end
    function c:GetCollisionEnabled() return self.col end
    function c:SetCollisionEnabled(n) self.col = n end
    return c
end
near, far, inHand = comp(1, 0), comp(2, 900), comp(3, 100)
IX.fastened[1], IX.fastened[2] = near, far
MINE, HAND, WELDED = false, inHand, nil
local _, i = up("heldNow")
debug.setupvalue(props.solidTick, i, function() return HAND end)
props.boatAt, props.ownsBoat = function() return {} end, function() return MINE end
pawn = { IsValid = function() return true end, K2_GetActorLocation = function() return { X = 0, Y = 0, Z = 0 } end }
props.init({ send = function() end, sendSure = function() end }, function() end, function() return { Pawn = pawn } end, function() return clock end)
OUTLETS = {}
package.loaded.machines = { outlets = function() return OUTLETS end }
StaticFindObject = function() return { IsValid = function() return true end, IsPrimitiveWelded = function(_, c) return c == WELDED end } end
function tick(seconds) clock = clock + (seconds or 0.25) props.solidTick() return near.col, far.col, near.BodyInstance.bAutoWeld end
'''


def test_only_the_table_beside_the_carried_thing_is_solid_and_only_for_a_while(game):
    game.run(TABLES)
    assert game.eval("{tick()}")[1] == 3 and game.eval("far.col") == 1
    assert game.eval("near.BodyInstance.bAutoWeld") is False        # or the engine welds it into the hull
    game.run("HAND = nil tick()")
    assert game.eval("near.col") == 3                               # what was let go is still falling
    game.run("tick(1)")
    assert game.eval("near.col") == 1 and game.eval("near.BodyInstance.bAutoWeld") is True


def test_on_the_own_boat_too(game):
    """Nothing loose is welded there either: a box set on a guest's table fell through it."""
    game.run(TABLES + "MINE = true tick()")
    assert game.eval("near.col") == 3 and game.eval("far.col") == 1
    game.run("HAND = nil tick(2) tick(2)")
    assert game.eval("near.col") == 1


def test_what_lies_in_an_outlet_is_solid_while_the_machine_has_something_to_hand_out(game):
    """The game asks for solid things there: a recycler never found its outlet full."""
    game.run(TABLES + "HAND = nil OUTLETS = { { X = 870, Y = 20, Z = 30 } } tick()")
    assert game.eval("far.col") == 3 and game.eval("near.col") == 1
    game.run("OUTLETS = { { X = 830, Y = 0, Z = 0 } } tick(2)")      # 70 cm off: not in its way
    assert game.eval("far.col") == 1


@pytest.mark.parametrize("list_", ["watching", "awaiting"])
def test_for_what_comes_to_rest_wherever_the_own_player_is(game, list_):
    """A guest's box on a guest's table: it falls in the game that moves the boat, whose player may be ashore."""
    game.run(TABLES + f'''HAND, MINE = nil, true
        props.boatAt = function() return nil end
        up("{list_}")["g2-9"] = {{ comp = inHand }}
        tick()''')
    assert game.eval("near.col") == 3 and game.eval("far.col") == 1


def test_a_box_let_go_finds_the_table_solid_at_the_next_tick(game):
    """Looked five times a second, half the boxes let go of 3 cm above a table were 5 cm in it by then."""
    game.run(TABLES + "HAND = nil tick() tick(0.01) pathOf = nil props.watch('g2-9', inHand)")
    game.run("clock = clock + 0.01 props.solidTick()")
    assert game.eval("near.col") == 3


def test_a_full_outlet_costs_one_look_a_second_and_what_lies_in_it_stays_solid(game):
    game.run(TABLES + """HAND = nil
        LOOKS, OUTLETS = 0, { { X = 870, Y = 20, Z = 30 } }
        package.loaded.machines.outlets = function() LOOKS = LOOKS + 1 return OUTLETS end
        tick() LOOKS, SOFT = 0, 0
        for _ = 1, 200 do clock = clock + 0.05 props.solidTick() if far.col ~= 3 then SOFT = SOFT + 1 end end""")
    assert game.eval("LOOKS") <= 10 and game.eval("SOFT") == 0


@pytest.mark.parametrize("meanwhile", ["near.parent = nil", "WELDED = near", "HAND = near"])
def test_a_table_taken_off_or_welded_meanwhile_keeps_what_it_got(game, meanwhile):
    game.run(TABLES + "tick() " + meanwhile + " tick() tick(2)")
    assert game.eval("near.col") == 3 and game.eval("near.BodyInstance.bAutoWeld") is True
    assert game.eval("IX.fastened[1]") is None
