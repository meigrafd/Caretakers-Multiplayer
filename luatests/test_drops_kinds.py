"""drops.lua: what is a drop is asked by what a thing has (a module component, a
save id, an item), not by its class's name.

Found by dropping every item of the game with two copies of it on one PC
(2026-12-19): a human seed, plant seeds and beds, ore, crates, carts and wall
sockets a player laid down were seen by nobody else, for their classes are
not called BP_Module_; and no module that stands where it is put down was ever
sent, for the rule asked drops.build, which nothing set."""
import pathlib
import re

import pytest

from conftest import table
from test_drops_bind import SETUP, _errors

KINDS = SETUP + '''
PAWNC, MODC = obj({ name = "pawn" }), obj({ name = "module" })
objects["/Script/Engine.Pawn"], objects["/Script/Voyage.VoyageModuleComponent"] = PAWNC, MODC
SEED = "/Game/Items/DA_HumanSeed.DA_HumanSeed"
objects[SEED] = item(SEED)
local kinds = 100
-- A thing of a class of its own. o: module, pawn, stands, parent, saved, copy, own.
function thing(cls, x, o)
    o = o or {}
    local a = looseItem(cls .. "_1", SEED, x)
    kinds = kinds + 1
    local n = kinds
    local c = obj({ GetAddress = function() return n end, GetFName = function() return { ToString = function() return cls end } end })
    function a:GetClass() return c end
    function a:IsA(k) return k == PAWNC and o.pawn == true end
    local byClass = a.GetComponentByClass
    function a:GetComponentByClass(k)
        if k == MODC then return o.module and obj() or nil end
        if k == INV then return nil end
        return byClass(self, k)
    end
    function a:GetParentActor() return o.parent end
    a.RootComponent.GetAttachParent = function() return nil end
    a.RootComponent.IsSimulatingPhysics = function() return not o.stands end
    a.o = o
    return a
end
byId = {}
function props.isCopy(id) return byId[id] == "copy" end
function props.isOwnNew(id) return byId[id] == "own" end
taken, claimed = {}, false
package.loaded.placed = {
    fromSave = function(a) return (a.o or {}).saved end,
    take = function(a) taken[#taken + 1] = a.name return true end,
    recordOf = function() return "0a0b" end,
    applyRecord = function(a, text) applied = a.name .. "=" .. text return true end,
}
package.loaded.build = { claimedNear = function() return claimed end }
function ticks(n) for i = 1, n do tick() end end
NEW = false     -- placed.fromSave: made this session
'''


def test_a_seed_laid_down_is_a_drop_and_takes_its_record_along(game):
    game.run(KINDS)
    game.run('a = thing("BP_Item_HumanSeed_C", 100, { saved = NEW }) begin(a) ticks(2)')
    assert table(game.eval('drops_sent()')) == ["1:501"]
    line = [s for s in table(game.eval('sent')) if s.startswith("drop|")][0]
    assert line.split("|")[2] == "/Game/Items/DA_HumanSeed.DA_HumanSeed"
    assert line.endswith("|0a0b")
    assert _errors(game) == []


def test_the_record_is_set_on_the_copy(game):
    game.run(KINDS)
    game.run('''
        function utils:SpawnActorsForItems(world, transform)
            local a = thing("BP_Item_HumanSeed_C", transform.Translation.X, {})
            copies[#copies + 1] = a
            begin(a)
        end
        drops.handle({ "drop", "1", "3:77", SEED, "100", "0", "0", "0", "0", "0", "1", "", "", "", "", "", "", "", "", "0a0b", from = 3 })
        ticks(2)
    ''')
    assert table(game.eval('aliases')) == ["3:77=501"]
    assert game.eval('applied') == "BP_Item_HumanSeed_C_1=0a0b"
    assert table(game.eval('drops_sent()')) == []
    assert _errors(game) == []


@pytest.mark.parametrize("o", ["saved = true", "saved = NEW, pawn = true", "saved = NEW, parent = { IsValid = function() return true end }",
                               "saved = NEW, stands = true"])
def test_what_is_not_the_players_is_no_drop(game, o):
    game.run(KINDS)
    game.run('a = thing("BP_Item_HumanSeed_C", 100, { %s }) begin(a) ticks(60)' % o)
    assert table(game.eval('drops_sent()')) == []
    assert game.eval('#taken') == 0
    assert _errors(game) == []


@pytest.mark.parametrize("how", ["copy", "own"])
def test_one_known_already_is_no_drop(game, how):
    game.run(KINDS)
    game.run('a = thing("BP_Item_HumanSeed_C", 100, { saved = NEW }) byId[a.id] = "%s" begin(a) ticks(2)' % how)
    assert table(game.eval('drops_sent()')) == []


def test_a_module_put_down_goes_out_with_its_record(game):
    game.run(KINDS)
    game.run('a = thing("BP_WallSocket_Water_C", 100, { saved = NEW, module = true, stands = true }) begin(a) drops.handed() ticks(2)')
    assert table(game.eval('taken')) == ["BP_WallSocket_Water_C_1"]
    assert table(game.eval('drops_sent()')) == []
    assert _errors(game) == []


def test_the_games_word_may_come_a_moment_after_the_module(game):
    game.run(KINDS)
    game.run('a = thing("BP_WallSocket_Water_C", 100, { saved = NEW, module = true, stands = true }) begin(a) ticks(3) drops.handed() ticks(2)')
    assert game.eval('#taken') == 1


def test_a_module_the_world_made_beside_the_player_is_not_sent(game):
    game.run(KINDS)
    game.run('drops.handed() clock = clock + 30')
    game.run('a = thing("BP_Module_Checkpoint_C", 100, { saved = NEW, module = true, stands = true }) begin(a) ticks(60)')
    assert game.eval('#taken') == 0


def test_a_module_at_a_blueprint_is_left_to_build(game):
    game.run(KINDS)
    game.run('claimed = true a = thing("BP_WallSocket_Water_C", 100, { saved = NEW, module = true, stands = true }) begin(a) drops.handed() ticks(3)')
    assert game.eval('#taken') == 0


OUTPUT = '''
pressed = {}
package.loaded.native.hooks = function() return true end
package.loaded.native.onCall = function(path, fn) pressed[#pressed + 1] = path hear = fn return true end
outputFn = obj({ GetAddress = function() return 4711 end })
objects["/Game/Blueprints/Fabrication/BP_Physical_Inventory_Output.BP_Physical_Inventory_Output_C:DropItem"] = outputFn
pawn.GetAddress = function() return 8 end
ticks(210)
function throws(addr) hear({ GetOwner = function() return obj({ GetAddress = function() return addr end }) end }) end
'''


def test_every_module_of_a_dropped_stack_is_sent(game):
    """One call for the stack, a call for each piece: 394 of 501 batteries were not sent (2027-01-01)."""
    game.run(KINDS + OUTPUT)
    game.run('''drops.handed()
        for i = 1, 20 do
            clock = clock + 1 throws(8)
            begin(thing("BP_Module_BatteryLarge_C" .. i, 100, { saved = NEW, module = true, stands = true })) ticks(2)
        end''')
    assert game.eval('#taken') == 20
    assert _errors(game) == []


def test_what_a_machine_throws_out_is_not_the_players_word(game):
    game.run(KINDS + OUTPUT)
    game.run('clock = clock + 30 throws(9)')
    game.run('begin(thing("BP_Module_BatteryLarge_C", 100, { saved = NEW, module = true, stands = true })) ticks(60)')
    assert game.eval('#taken') == 0


def test_the_output_is_hooked_once_and_again_where_it_was_loaded_anew(game):
    game.run(KINDS + OUTPUT)
    count = '(function() local n = 0 for _, p in ipairs(pressed) do if p:find("DropItem", 1, true) then n = n + 1 end end return n end)()'
    game.run('ticks(60) drops.reset() ticks(200)')
    assert game.eval(count) == 1
    game.run('outputFn.GetAddress = function() return 4712 end drops.reset() ticks(200)')
    assert game.eval(count) == 2


BIG = '''
    big = looseItem("Container", IRON, 900)
    function big:GetActorBounds(_, o, e) o.X, o.Y, o.Z, e.X, e.Y, e.Z = 700, 0, 0, 600, 120, 130 end
'''


# One of the world that streams in is no drop.
@pytest.mark.parametrize("saved, n", [("NEW", 1), ("true", 0)])
def test_a_big_thing_is_near_by_its_bounds_when_it_is_new(game, saved, n):
    game.run(KINDS)
    game.run(BIG + 'big.o = { saved = %s } begin(big) ticks(2)' % saved)
    assert game.eval('#drops_sent()') == n


SCRIPTS = pathlib.Path(__file__).parent.parent / "mod" / "CoopSync" / "Scripts"
# Set by hand only: a spy of the test bench.
BY_HAND = {("drops", "spy")}


def test_no_module_asks_a_field_that_nothing_sets():
    code = {p.stem: re.sub(r"--[^\n]*", "", p.read_text(encoding="utf-8")) for p in SCRIPTS.glob("*.lua")}
    unset = []
    for name, text in code.items():
        others = "\n".join(t for n, t in code.items() if n != name)
        for field in sorted(set(re.findall(r"\bM\.([A-Za-z_]\w*)", text))):
            here = re.search(r"\b%s\b\s*(?:,[^=\n]*)?=(?!=)|function M[.:]%s\b" % (field, field), text)
            there = re.search(r"\.%s\b\s*=(?!=)" % field, others)
            if not here and not there and (name, field) not in BY_HAND:
                unset.append(f"{name}.{field}")
    assert unset == []


# A piece the game fastened itself as it made it ---------------------------------

BUILT = SETUP + '''
fastened = {}
function props.sendFastened(id, comp) fastened[#fastened + 1] = id end
local function tag(s) return { ToString = function() return s end } end
-- A piece a blueprint turned into: the game's tags on it, and what it hangs on.
function builtPiece(tags, parent)
    local a = looseItem("Stair", IRON, 100)
    a.Tags = {}
    for i, s in ipairs(tags) do a.Tags[i] = tag(s) end
    a.RootComponent.GetAttachParent = function() return parent end
    return a
end
WALL = { IsValid = function() return true end }
function rests() local n = 0 for _, s in ipairs(sent) do if s:sub(1, 5) == "rest|" then n = n + 1 end end return n end
'''


def test_a_piece_built_from_a_blueprint_goes_out_as_fastened_where_it_was_built(game):
    # Laid to rest like a drop it got physics in the other games and fell: 24
    # stair plates built up to 53 m high, seen only by their builder (reports
    # 20261219-211712, -212019).
    game.run(BUILT)
    game.run('a = builtPiece({ "ExcludeFromModuleGroups", "Fabricated" }, WALL) begin(a)')
    for _ in range(200):
        game.run('tick()')
    assert table(game.eval('drops_sent()')) == ["1:501"]
    assert table(game.eval('fastened')) == ["501"]
    assert game.eval('rests()') == 0
    assert _errors(game) == []


@pytest.mark.parametrize("tags, parent", [('{ "Fabricated" }', "nil"), ('{ "ExcludeFromModuleGroups" }', "WALL"), ("{}", "nil")])
def test_a_piece_that_is_not_both_built_and_fastened_comes_to_rest_like_any_drop(game, tags, parent):
    game.run(BUILT)
    game.run('a = builtPiece(%s, %s) begin(a)' % (tags, parent))
    for _ in range(200):
        game.run('tick()')
    assert table(game.eval('drops_sent()')) == ["1:501"]
    assert table(game.eval('fastened')) == []
    assert game.eval('rests()') == 1
    assert _errors(game) == []


# On a boat another game moves: frozen at its first moment.
FOLLOWED = BUILT + '''
BOAT = { IsValid = function() return true end, x = 1000, GetTransform = function(self) return { x = self.x } end }
package.loaded.boat = { keyOf = function() return "B1" end, find = function(k) return k == "B1" and BOAT or nil end }
objects["/Script/Engine.Default__KismetMathLibrary"] = { IsValid = function() return true end,
    InverseTransformLocation = function(_, tf, l) return { X = l.X - tf.x, Y = l.Y, Z = l.Z } end,
    TransformLocation = function(_, tf, l) return { X = l.X + tf.x, Y = l.Y, Z = l.Z } end,
    InverseTransformRotation = function(_, _, r) return r end, TransformRotation = function(_, _, r) return r end }
function props.onBoat() return true end
function props.deckBoat() return BOAT end
function props.weldOnBoat(c) welds = (welds or 0) + 1 end
-- The player goes along with the boat.
function pawn:K2_GetActorLocation() return { X = BOAT.x - 1000, Y = 0, Z = 0 } end
function props.revealOutput() end
'''


def test_a_piece_built_on_a_followed_boat_stays_there_and_goes_out_as_fastened(game):
    """A guest's couch was put back where it had appeared in the world, 29 m behind the boat."""
    game.run(FOLLOWED)
    game.run('a = builtPiece({ "Fabricated" }, WALL) a.id = nil begin(a) tick() BOAT.x, a.at.X = 2000, 1100 a.id = "501" tick() tick()')
    assert game.eval('a.placed') is None
    assert table(game.eval('drops_sent()')) == ["1:501"] and table(game.eval('fastened')) == ["501"]
    assert _errors(game) == []


def test_a_drop_on_a_followed_boat_keeps_its_place_on_the_boat_while_it_waits_for_its_id(game):
    game.run(FOLLOWED)
    game.run('a = builtPiece({}, nil) a.id = nil begin(a) tick() BOAT.x = 2000 a.id = "501" tick() tick()')
    assert game.eval('a.at.X') == 1100                   # 100 beside the player, and the boat went 1000 on
    assert table(game.eval('fastened')) == [] and game.eval('welds') == 1
    assert _errors(game) == []


def test_a_piece_built_beside_a_machine_that_runs_here_is_no_output_of_it(game):
    game.run(BUILT)
    game.run("""
        drops.machines = { nearMachine = function() return {} end, runsJob = function() return true end, positions = function() return {} end }
        a = builtPiece({ "Fabricated" }, WALL) begin(a) for _ = 1, 40 do tick() end""")
    assert table(game.eval('fastened')) == ["501"] and game.eval('rests()') == 0
