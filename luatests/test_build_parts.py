"""The solid parts of a machine another player built on the boat are joined to
the hull with its root, as the game's own are (build.joinParts). Left as solid
bodies of their own they shoved the hull: a refinery and a food processor
guests built threw the ship into the sky (2026-12-30)."""
import pytest
from conftest import table
from test_build_guess import WORLD
from test_build import GHOSTS

PARTS = '''
PRIM, N = { IsValid = function() return true end }, 0
actors["/Script/Engine.PrimitiveComponent"] = PRIM
welds, watched = {}, {}
props.watchQueryOnly = function(c) watched[#watched + 1] = c.name end
function part(name, parent, col, auto)
    N = N + 1
    local c = { name = name, parent = parent, col = col, addr = 9000 + N, BodyInstance = { bAutoWeld = auto ~= false } }
    function c:IsValid() return true end
    function c:GetAddress() return self.addr end
    function c:GetAttachParent() return self.parent end
    function c:GetCollisionEnabled() return self.col end
    function c:SetCollisionEnabled(v) self.col = v end
    return c
end
function LIB:IsPrimitiveWelded(c) return c.welded == true end
function LIB:WeldPrimitive(p, c)
    welds[#welds + 1] = c.name .. ">" .. p.name
    if not c.stuck then c.welded = true c.parent = p end
    return c.welded
end
root = part("root", nil, 3) root.welded = true
function machine(list)
    return { RootComponent = root, K2_GetComponentsByClass = function(_, k)
        local out = {}
        if k == PRIM then for i, c in ipairs(list) do out[i] = { get = function() return c end } end end
        return out
    end }
end
'''


def _start(game):
    game.run(WORLD)
    game.run(GHOSTS)
    game.run(PARTS)


def _join(game, parts):
    game.run(parts + ' joined, loose = build.joinParts(machine(list))')
    return game.eval('joined'), game.eval('loose')


def test_solid_parts_are_joined_to_the_piece_they_hang_on(game):
    """The trim comes before its basket in the list and still joins to it."""
    _start(game)
    assert _join(game, '''basket = part("basket", root, 3) trim = part("trim", basket, 3)
        list = { root, trim, basket }''') == (2, 0)
    assert table(game.eval('welds')) == ["basket>root", "trim>basket"]
    assert game.eval('trim.col') == 3 and game.eval('basket.col') == 3
    assert table(game.eval('watched')) == []


def test_what_is_not_solid_or_joined_already_is_left_alone(game):
    _start(game)
    assert _join(game, '''socket, off = part("socket", root, 1), part("off", root, 0)
        done = part("done", root, 3) done.welded = true
        list = { root, socket, off, done }''') == (0, 0)
    assert table(game.eval('welds')) == []
    assert [game.eval(f'{n}.col') for n in ("socket", "off", "done")] == [1, 0, 3]


def test_a_part_on_one_joined_before_joins_too(game):
    _start(game)
    assert _join(game, '''done = part("done", root, 3) done.welded = true
        lid = part("lid", done, 3) list = { lid, done, root }''') == (1, 0)
    assert table(game.eval('welds')) == ["lid>done"]


@pytest.mark.parametrize("case", [
    'odd = part("odd", root, 3, false)',                            # the game does not join it either
    'odd = part("odd", root, 3) odd.stuck = true',                  # the game's call did not take
    'odd = part("odd", part("rotor", root, 0), 3)',                 # hangs on what is not in the hull
    'odd = part("odd", nil, 3)',
    'gone = part("gone", root, 3) gone.IsValid = function() return false end gone.welded = true odd = part("odd", gone, 3) list = { gone }',
    'odd = part("odd", root, 2)  odd.stuck = true',                 # physics only pushes as well
])
def test_what_cannot_be_joined_pushes_nothing(game, case):
    _start(game)
    assert _join(game, case + ' good = part("good", root, 3) list = { root, gone, odd, good } if not gone then list = { root, odd, good } end') == (1, 1)
    assert game.eval('odd.col') == 1 and game.eval('good.col') == 3


def test_a_part_that_throws_does_not_stop_the_others(game):
    _start(game)
    assert _join(game, '''bad = part("bad", root, 3) bad.GetAttachParent = function() error("gone") end
        gone = part("gone", root, 3) gone.GetAddress = function() error("gone") end
        good = part("good", root, 3) list = { root, gone, bad, good }''') == (1, 1)
    assert game.eval('good.welded') is True and game.eval('bad.col') == 1


BUILT = '''
on = {}
local join = build.joinParts
build.joinParts = function(a) on[#on + 1] = a if THROWS then error("no parts") end return join(a) end
props.onBoat = function() return BOAT end
props.weldOnBoat = function(c) c.welded = WELDS end
local spawn = LIB.SpawnRuntimeActorFromClass
function LIB:SpawnRuntimeActorFromClass(world, c, t)
    local a = spawn(self, world, c, t)
    a.RootComponent = part("root", nil, 3)
    glass = part("glass", a.RootComponent, 3)
    a.RootComponent.K2_GetComponentLocation = function() return { X = 300, Y = 0, Z = 0 } end
    a.K2_GetComponentsByClass = function(_, k) return k == PRIM and { a.RootComponent, glass } or {} end
    made = a
    return a
end
build.handle({ "built", "x", "2:7", "/Game/Modules/BP_Module_Solar.BP_Module_Solar_C",
    "300", "0", "0", "0", "0", "0", "2:600", "/Game/Items/Item_Solar.Item_Solar",
    "-", "0", "0", "0", "0", "0", "0", from = 2 })
'''


@pytest.mark.parametrize("boat,welds,times,glass", [
    ("true", "true", 1, (True, 3)),         # in the hull: its parts with it
    ("true", "false", 0, (False, 1)),       # another game moves the boat: every part query only
    ("false", "true", 0, (False, 3)),       # on land: left as the game made it
])
def test_a_built_machine_takes_its_parts_into_the_hull(game, boat, welds, times, glass):
    _start(game)
    game.run(f"BOAT, WELDS = {boat}, {welds}" + BUILT)
    assert game.eval('#on') == times
    if times:
        assert game.eval('on[1] == made') is True
    assert (game.eval('glass.welded == true'), game.eval('glass.col')) == glass


def test_parts_that_cannot_be_read_do_not_undo_the_build(game):
    _start(game)
    game.run("BOAT, WELDS, THROWS = true, true, true" + BUILT)
    assert sum("not joined" in l for l in table(game.eval('logged'))) == 1
    game.run('runDelayed()')
    assert table(game.eval('aliases')) == ["2:600=771"]


@pytest.mark.parametrize("on,part", [("BATTERY", True), ("SHIP", False)])
def test_a_port_on_another_module_stays_on_it_and_is_told(game, on, part):
    """Put onto the hull a guest's data ports were the ship's (user 2027-01-02)."""
    _start(game)
    game.run("""
        BOAT, WELDS = true, true
        SHIP = { IsValid = function() return true end, GetAddress = function() return "ship" end }
        BATTERY = { IsValid = function() return true end, GetAddress = function() return "battery" end }
        build.boatAbove = function() return SHIP end
        package.loaded.persist = package.loaded.persist or require("persist")
        package.loaded.persist.tell = function(a) told = a return true end
        """ + BUILT.replace("glass = part(", "hang = part(\"hang\", nil, 3) hang.GetOwner = function() return %s end "
                            "a.RootComponent.parent = hang glass = part(" % on)
             .replace("props.weldOnBoat = function(c) c", "props.weldOnBoat = function(c, _, b, p) given = { b, p } c"))
    assert game.eval("given[1] == SHIP") is True
    assert game.eval("given[2] ~= nil and given[2] == hang") is part
    assert game.eval("told == made") is True
