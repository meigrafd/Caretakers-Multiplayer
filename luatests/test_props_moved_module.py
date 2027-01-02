"""props.lua: a module the game of the boat's driver moves on the boat with no
hand on it (a canister set on the deck pulled into the generator's socket,
user 2026-12-17) goes out as a weld at its new place; one carried or streamed
is left alone, and so is one taken off a boat another game drives."""
import pytest

from test_props_watch import OWN

SETUP = OWN + '''
local CLS = {}
StaticFindObject = function(path)
    if path:find("Component", 1, true) then
        CLS[path] = CLS[path] or { path = path, IsValid = function() return true end }
        return CLS[path]
    end
    return lib
end
RegisterEndPlayPreHook = function() end
RegisterHook = function(name, fn) if name:find("OnActorDetached", 1, true) then detach = fn end end
props.arm()
MINE = true
props.ownsBoat = function() return MINE end
boatActor = { IsValid = function() return true end, GetAddress = function() return 70 end,
    GetFullName = function() return "BP_Boat_C /Game/L.L:Boat" end,
    GetComponentByClass = function() return { IsValid = function() return true end, PersistentUniqueId = 900,
        GetOwner = function() return boatActor end } end }
hull = { IsValid = function() return true end, GetOwner = function() return boatActor end, GetAddress = function() return 71 end,
    GetFName = function() return { ToString = function() return "VehicleMesh" end } end,
    K2_GetComponentToWorld = function() return {} end,
    GetFullName = function() return "StaticMeshComponent /Game/L.L:Boat.VehicleMesh" end }
function canister(id)
    local a = { IsValid = function() return true end, GetAddress = function() return 500 + id end }
    local root = { IsValid = function() return true end, parent = nil }
    function root:GetAttachParent() return self.parent end
    function root:GetOwner() return a end
    function root:K2_GetComponentToWorld() return {} end
    a.RootComponent = root
    local pc = { IsValid = function() return true end, PersistentUniqueId = id, GetOwner = function() return a end,
        GetAddress = function() return 700 + id end }
    a.pc = pc
    function a:GetFullName() return "BP_SUModule_Oxygen_C /Game/L.L:Oxy" .. id end
    function a:GetFName() return { ToString = function() return "Oxy" .. id end } end
    function a:GetComponentByClass(c)
        if c.path:find("Persistent", 1, true) then return pc end
        if c.path:find("ModuleComponent", 1, true) then return { IsValid = function() return true end } end
        -- A canister is a piece a player can carry; a chip (below) is built in.
        if c.path:find("DynamicCollision", 1, true) and not a.builtIn then return { IsValid = function() return true end } end
    end
    return a
end
-- A built-in module standing on the hull at 1 2 3 of it.
function chip(id)
    local a = canister(id)
    a.builtIn, a.alive = true, true
    a.IsValid = function() return a.alive end
    local root = a.RootComponent
    root.IsValid = function() return a.alive end
    root.puts = {}
    function root:SetSimulatePhysics(on) self.sim = on end
    function root:SetCollisionEnabled() end
    function root:K2_SetWorldLocationAndRotation(l, r) self.puts[#self.puts + 1] = string.format("%d %d %d yaw %d", l.X, l.Y, l.Z, r.Yaw) end
    function root:GetAddress() return 900 + id end
    function root:GetFullName() return "StaticMeshComponent /Game/L.L:Chip" .. id .. ".Root" end
    function root:WakeAllRigidBodies() end
    function root:K2_AttachToComponent(p) self.parent = p end
    return a
end
lib.MakeRelativeTransform = function() return { Translation = { X = 1, Y = 2, Z = 3 }, Rotation = {} } end
lib.Quat_Rotator = function() return { Pitch = 0, Yaw = 90, Roll = 0 } end
lib.TransformLocation = function(_, _, l) return { X = l.X + 1000, Y = l.Y + 1000, Z = l.Z + 1000 } end
lib.ComposeRotators = function(_, r) return r end
lib.WeldPrimitive = function(_, parent, c) c.parent = parent return true end
lib.IsPrimitiveWelded = function(_, c) return c.parent ~= nil end
function hull:K2_GetComponentRotation() return { Pitch = 0, Yaw = 0, Roll = 0 } end
Rot = Rot or function(p, y, r) return { Pitch = p, Yaw = y, Roll = r } end
function logged(word) for _, l in ipairs(logs) do if l:find(word, 1, true) then return true end end return false end
native = require("native")
native.on = true
kept = {}
function native.keep(o) kept[#kept + 1] = o return #kept end
function native.get(h) return kept[h] end
function native.release() end
function comesOff(a) detach(nil, { get = function() return a end }, { get = function() return hull end }) end
'''


def _welds(game):
    return [s for s in game.eval("sent").values() if s.startswith("weld|")]


def test_a_module_the_game_moves_onto_the_hull_goes_out_at_its_new_place(game):
    game.run(SETUP)
    game.run("a = canister(7) comesOff(a) a.RootComponent.parent = hull")
    game.run("clock = clock + 0.5 props.movedTick(nil)")
    assert _welds(game) == []
    game.run("clock = clock + 1 props.movedTick(nil)")
    assert _welds(game) == ["weld|7|900|VehicleMesh|1.0|2.0|3.0|0.0|90.0|0.0"]
    game.run("clock = clock + 1 props.movedTick(nil)")
    assert len(_welds(game)) == 1


def test_one_in_the_hand_or_loose_is_not_sent(game):
    game.run(SETUP)
    game.run("a = canister(7) comesOff(a) a.RootComponent.parent = hull b = canister(8) comesOff(b)")
    game.run("held = { GetOwner = function() return a end, IsValid = function() return true end }")
    game.run("clock = clock + 2 props.movedTick(held)")
    assert _welds(game) == []


def test_off_a_boat_another_game_drives_is_left_to_that_game(game):
    game.run(SETUP)
    game.run("MINE = false a = canister(7) comesOff(a) a.RootComponent.parent = hull")
    game.run("clock = clock + 2 props.movedTick(nil)")
    assert _welds(game) == []


def test_a_built_in_module_that_falls_off_is_put_back_where_it_was(game):
    """User 2026-12-19: the host walked over a guest's signal chip, the game
    let it go and it sank; every cable to it popped up and was removed."""
    for mine in ("true", "false"):                     # the game that drives the boat and one that follows
        game.run(SETUP)
        game.run(f"MINE = {mine} a = chip(7) comesOff(a)")
        game.run("clock = clock + 0.5 props.movedTick(nil)")
        assert game.eval("#a.RootComponent.puts") == 0     # dismantled it would be gone in this moment
        game.run("clock = clock + 1 props.movedTick(nil)")
        assert game.eval("a.RootComponent.puts[1]") == "1001 1002 1003 yaw 90"
        assert game.eval("a.RootComponent.sim") is False        # welded without physics of its own, as the game does
        assert game.eval("a.RootComponent.parent == hull") is True      # and fastened to the part it came off
        assert game.eval('logged("put back")') is True
        assert _welds(game) == []                          # every game has it in place: nothing to tell
        game.run("clock = clock + 1 props.movedTick(nil)")
        assert game.eval("#a.RootComponent.puts") == 1


OWN_BOAT = '''
package.loaded.boat = { list = function() return { boatActor } end, find = function() return boatActor end,
    keyOf = function() return "id900" end, peerControls = function() return false end }
boatActor.GetVelocity = function() return { X = 0, Y = 0, Z = 0 } end
simAtWeld, by = {}, {}
lib.WeldPrimitive = function(_, parent, c) c.parent = parent simAtWeld[#simAtWeld + 1] = c.sim by[#by + 1] = "mod" return true end
package.loaded.persist = { attach = function(o, parent)
    o.RootComponent.parent = parent simAtWeld[#simAtWeld + 1] = o.RootComponent.sim by[#by + 1] = "game" return true end }
'''


def test_it_is_welded_without_physics_of_its_own_on_the_deck_and_on_a_pallet(game):
    """With physics on the game's own weld marks it as a loose piece, and
    coming off it falls."""
    game.run(SETUP + OWN_BOAT)
    game.run("a = chip(7) comesOff(a) clock = clock + 2 props.movedTick(nil)")
    game.run('require("stack").isPallet = function() return true end require("stack").carrier = function() return boatActor end')
    game.run('require("stack").freeChain = function() end')
    game.run("b = chip(8) comesOff(b) clock = clock + 2 props.movedTick(nil)")
    assert list(game.eval("by").values()) == ["mod", "game"]
    assert list(game.eval("simAtWeld").values()) == [False, False]
    # A piece one can carry gets its physics on for the weld, as before.
    game.run("c = chip(9) c.builtIn = false props.putBack(c, c.RootComponent, hull, { X = 0, Y = 0, Z = 0, Pitch = 0, Yaw = 0, Roll = 0 })")
    assert game.eval("simAtWeld[3]") is True


def test_one_dismantled_carried_or_moved_is_not_put_back(game):
    game.run(SETUP)
    game.run("a = chip(7) comesOff(a) a.alive = false")                    # taken down: gone
    game.run("b = chip(8) comesOff(b) b.RootComponent.parent = hull")       # moved by the game: on a part again
    game.run("c = canister(9) comesOff(c)")                                 # a piece one can carry, lying loose
    game.run("d = chip(10) comesOff(d) held = { GetOwner = function() return d end, IsValid = function() return true end }")
    game.run("clock = clock + 2 props.movedTick(held)")
    assert game.eval("#a.RootComponent.puts + #b.RootComponent.puts + #d.RootComponent.puts") == 0
    assert game.eval('logged("put back")') is False
    # In a game that follows the boat too: one on a part again is left there.
    game.run(SETUP)
    game.run("MINE = false b = chip(8) comesOff(b) b.RootComponent.parent = hull clock = clock + 2 props.movedTick(nil)")
    assert game.eval("#b.RootComponent.puts") == 0


LOST = '''
count = 0            -- the other players here
props.peers = { count = function() return count end }
function asks() local n = 0 for _, s in ipairs(sent) do if s:sub(1, 8) == "weldask|" then n = n + 1 end end return n end
'''


def test_a_copy_lying_on_no_part_asks_the_others_for_its_place(game):
    """The chip that fell before this build: nothing here knows its place,
    its builder has it on the boat."""
    game.run(SETUP + LOST)
    game.run("a = chip(7)")
    assert game.eval("props.lostCopy(a, false)") is None        # this game's own, never a crate: not asked for
    assert game.eval("props.lostCopy(a, true)") == "7"          # it wore the crate's marks: a copy
    game.run("a.RootComponent.parent = hull")
    assert game.eval("props.lostCopy(a, true)") is None         # on a part
    assert game.eval("props.lostCopy(canister(8), true)") is None


def test_the_others_are_asked_when_one_joins_until_the_weld_came(game):
    game.run(SETUP + LOST)
    game.run('IXL = props.lostList() IXL["g2x1_7"] = true props.askLost()')
    assert game.eval("asks()") == 0                             # alone: nobody to ask
    game.run("count = 1 props.askLost() props.askLost()")
    assert game.eval("asks()") == 1 and game.eval("sent[#sent]") == "weldask|g2x1_7"
    game.run("count = 2 props.askLost()")
    assert game.eval("asks()") == 2                             # the next one may have it
    game.run('pcall(props.handle, { "weld", "1", "g2x1_7", "900", "VehicleMesh", "0", "0", "0", "0", "0", "0", from = 2 })')
    game.run("count = 3 props.askLost()")
    assert game.eval("asks()") == 2


def test_a_game_that_has_it_on_a_part_answers_with_its_weld(game):
    game.run(SETUP + LOST)
    game.run("a = chip(7) FindObjects = function(_, cls) return cls == 'VoyagePersistentActorComponent' and { a.pc } or {} end")
    game.run("props.indexStep()")
    game.run('props.handle({ "weldask", "1", "7", from = 2 })')
    assert _welds(game) == []                                   # lying loose here too: no answer
    game.run('a.RootComponent.parent = hull props.handle({ "weldask", "1", "7", from = 2 })')
    assert _welds(game) == ["weld|7|900|VehicleMesh|1.0|2.0|3.0|0.0|90.0|0.0"]
    # A piece one can carry is not answered for: its own sync has its place.
    game.run("c = canister(8) c.RootComponent.parent = hull FindObjects = function() return { c.pc } end props.indexStep()")
    game.run('props.handle({ "weldask", "1", "8", from = 2 })')
    assert len(_welds(game)) == 1


# A player box the game fastens or moves (F), in the game that drives the boat --

BOX = '''
function box(id)
    local a = canister(id)
    local root = a.RootComponent
    -- Welded into the hull it answers for the hull's body: simulated.
    root.sim, root.RelativeLocation = true, { X = 368, Y = -59, Z = -151 }
    function root:GetAddress() return 900 + id end
    function root:IsSimulatingPhysics() return self.sim end
    function root:K2_GetComponentLocation() return { X = 0, Y = 0, Z = 0 } end
    function root:K2_GetComponentRotation() return { Pitch = 0, Yaw = 0, Roll = 0 } end
    return { root = root, actor = a }, a, root
end
function count(kind, id)
    local n = 0
    for _, s in ipairs(sent) do if s:find("^" .. kind .. "|" .. id .. "|") then n = n + 1 end end
    return n
end
'''


def test_a_loose_box_set_on_the_hull_with_F_goes_out_as_welded_there(game):
    """Report 20261219-213146: a crate lying loose on other crates was set on
    the ceiling with F; it came off nothing, the poll took it for physics
    (welded into the simulated hull), and it hung in the air in the other
    games where it had lain."""
    game.run(SETUP + BOX)
    game.run("e, a, root = box(7) props.pollBox(e)")                # first seen: loose
    assert game.eval('count("weld", 7) + count("prop", 7)') == 0
    game.run("root.parent, root.RelativeLocation = hull, { X = 60, Y = 180, Z = 70 } props.pollBox(e)")
    assert game.eval('count("prop", 7)') == 1
    assert _welds(game) == ["weld|7|900|VehicleMesh|1.0|2.0|3.0|0.0|90.0|0.0"]
    game.run("props.pollBox(e) props.pollBox(e)")
    assert len(_welds(game)) == 1


def test_a_loose_box_that_fell_is_left_to_its_physics(game):
    game.run(SETUP + BOX)
    game.run("e, a, root = box(7) props.pollBox(e)")
    game.run("function root:K2_GetComponentLocation() return { X = 0, Y = 0, Z = -200 } end props.pollBox(e)")
    assert game.eval('count("weld", 7) + count("prop", 7) + count("rest", 7)') == 0


def test_a_box_moved_on_the_hull_is_told_once_whichever_way_sees_it_first(game):
    # Off the hull and on it again: the part it came off tells it (movedTick)
    # and so does its place (the poll).
    game.run(SETUP + BOX)
    game.run("e, a, root = box(7) root.parent = hull props.pollBox(e)")
    game.run("comesOff(a) root.RelativeLocation = { X = 60, Y = 180, Z = 70 } props.pollBox(e)")
    assert len(_welds(game)) == 1
    game.run("clock = clock + 2 props.movedTick(nil)")
    assert len(_welds(game)) == 1
    # The other way round.
    game.run("comesOff(a) root.RelativeLocation = { X = 180, Y = 180, Z = 70 } clock = clock + 2 props.movedTick(nil)")
    assert len(_welds(game)) == 2
    game.run("props.pollBox(e)")
    assert len(_welds(game)) == 2
    # Moved again to where it was told before: told again.
    game.run("comesOff(a) root.RelativeLocation = { X = 60, Y = 180, Z = 70 } props.pollBox(e)")
    assert len(_welds(game)) == 3


def test_another_games_word_about_the_box_ends_what_this_game_told(game):
    # Put elsewhere by the other game and back here by this one: news again.
    game.run(SETUP + BOX)
    game.run("e, a, root = box(7) props.pollBox(e)")
    game.run("root.parent, root.RelativeLocation = hull, { X = 60, Y = 180, Z = 70 } props.pollBox(e)")
    assert game.eval('props.toldThere("7", root)') is True
    game.run('FindObjects = function(_, cls) return cls == "VoyagePersistentActorComponent" and { a.pc } or {} end props.indexStep()')
    game.run('pcall(props.handle, { "weld", "1", "7", "900", "VehicleMesh", "300", "60", "70", "0", "0", "0", from = 2 })')
    assert game.eval('props.toldThere("7", root)') is False


PARTS = '''
withParts = {}
package.loaded.build = { boatAbove = function(a) return not LAND and a.RootComponent.parent == hull and boatActor or nil end, fastenParts = function(a)
    withParts[#withParts + 1] = a:GetFName():ToString() .. (a.RootComponent.parent == hull and " on the hull" or " loose")
    if THROWS then error("no parts") end
end }
local chip0 = chip
function chip(id)
    local a, tags = chip0(id), {}
    a.Tags = { ForEach = function(_, fn) for i, t in ipairs(tags) do fn(i, { get = function() return { ToString = function() return t end } end }) end end }
    setmetatable(a.Tags, { __len = function() return #tags end, __newindex = function(_, i, v) tags[i] = tostring(v) end })
    a.SetActorHiddenInGame, a.SetActorEnableCollision = function() end, function() end
    a.RootComponent.IsSimulatingPhysics = function() return false end
    return a
end
boatActor.K2_GetComponentsByClass = function() return { hull } end
hull.GetAttachParent = function() end
local boatPc = boatActor:GetComponentByClass()
boatPc.GetAddress = function() return 72 end
boatActor.GetComponentByClass = function(_, c) return (not c or c.path:find("Persistent", 1, true)) and boatPc or nil end
hull.IsSimulatingPhysics = function() return true end
'''


def test_a_machine_put_back_takes_its_other_parts_with_it(game):
    """weldInto takes the root alone: a machine's other solid parts shoved the
    hull and threw the ship into the sky (2026-12-30)."""
    game.run(SETUP + PARTS)
    game.run("a = chip(7) comesOff(a) clock = clock + 2 props.movedTick(nil)")
    assert list(game.eval("withParts").values()) == ["Oxy7 on the hull"]
    # Not to be read: said, and the module is put back all the same.
    game.run("THROWS = true b = chip(8) comesOff(b) clock = clock + 2 props.movedTick(nil)")
    assert game.eval("b.RootComponent.parent == hull") is True and game.eval('logged("not fastened")') is True


def test_so_does_one_another_game_tells_the_place_of(game):
    game.run(SETUP + LOST + PARTS)
    game.run('''a, c = chip(7), chip(8) c.builtIn = false
        FindObjects = function(_, cls) return cls == 'VoyagePersistentActorComponent' and { a.pc, c.pc, boatActor:GetComponentByClass() } or {} end
        props.indexStep()''')
    for i in (7, 8):                                            # 8: a piece one can carry, as before
        game.run(f'ok, err = pcall(props.handle, {{ "weld", "1", "{i}", "900", "VehicleMesh", "1", "2", "3", "0", "0", "0", from = 2 }})')
        assert game.eval("ok") is True, game.eval("tostring(err)")
    assert game.eval("a.RootComponent.parent == hull and c.RootComponent.parent == hull") is True
    assert list(game.eval("withParts").values()) == ["Oxy7 on the hull"]


def test_on_land_its_parts_keep_their_collision(game):
    """A built-in module can be told to hang on a piece on land: no hull is there to
    shove, and parts that could not be joined would let everything through."""
    game.run(SETUP + LOST + PARTS)
    game.run('''LAND = true a = chip(7)
        FindObjects = function(_, cls) return cls == 'VoyagePersistentActorComponent' and { a.pc, boatActor:GetComponentByClass() } or {} end
        props.indexStep()''')
    game.run('ok, err = pcall(props.handle, { "weld", "1", "7", "900", "VehicleMesh", "1", "2", "3", "0", "0", "0", from = 2 })')
    assert game.eval("ok") is True, game.eval("tostring(err)")
    assert game.eval("a.RootComponent.parent == hull") is True       # fastened all the same
    assert list(game.eval("withParts").values()) == []


# A pod a player can carry, standing on the followed boat at 1 2 3 of it.
POD = '''
MINE, clock = false, 50
SPEED, PLAYER = 0, 5000
require("boat").speedOf = function() return { X = SPEED, Y = 0, Z = 0 } end
later = {}
ExecuteInGameThreadWithDelay = function(_, fn) later[#later + 1] = fn end
function pod(id)
    local a = chip(id)
    a.builtIn = false
    a.ActorHasTag = function(_, t) return t == a.tag end
    a.SetActorEnableCollision = function() end
    a.K2_GetActorLocation = function() return { X = 0, Y = 0, Z = 0 } end
    return a
end
PAWN = { IsValid = function() return true end, K2_GetActorLocation = function() return { X = PLAYER, Y = 0, Z = 0 } end,
    GetComponentByClass = function() end }
'''


def _pod(game, setup=""):
    game.run(SETUP + POD)
    game.run('FName = function(n) return n end P = pod(7) ' + setup)
    game.run('props.init(net, function(...) end, function() return { Pawn = PAWN } end, function() return clock end)')
    game.run('comesOff(P) clock = clock + 0.05 props.followedTick(nil)')
    return list(game.eval('P.RootComponent.puts').values())


def test_a_pod_knocked_off_a_followed_boat_goes_back_where_it_stood(game):
    """Left loose, two pods stayed in the sea at the host while the guest sailed on."""
    assert _pod(game) == ["1001 1002 1003 yaw 90"]
    assert game.eval('P.RootComponent.parent == hull')


def test_next_to_the_player_it_goes_back_at_once_under_way_else_after_the_grace(game):
    assert _pod(game, 'PLAYER, SPEED = 0, 900') == ["1001 1002 1003 yaw 90"]
    assert game.eval('P.RootComponent.parent == hull and #later == 0')


def test_next_to_the_player_at_rest_it_waits_for_the_grace(game):
    assert _pod(game, 'PLAYER = 0') == []
    game.run('later[1]()')
    assert list(game.eval('P.RootComponent.puts').values()) == ["1001 1002 1003 yaw 90"]


def test_one_being_picked_up_is_left_to_the_game(game):
    assert _pod(game, 'PLAYER, SPEED, P.tag = 0, 900, "Collecting"') == []


def _couch(game, before="", tags="Fabricated"):
    """Comes off the boat this game moves."""
    game.run(SETUP)
    game.run("""
        FName = function(n) return n end
        P = chip(7) P.builtIn = false
        local get = P.GetComponentByClass
        function P:GetComponentByClass(c) if c.path:find("ModuleComponent", 1, true) then return nil end return get(self, c) end
        function P:ActorHasTag(t) return t == "%s" end
        P.RootComponent.sim, P.RootComponent.col = true, 3
        function P.RootComponent:IsSimulatingPhysics() return self.sim end
        function P.RootComponent:GetCollisionEnabled() return self.col end
        %s
        detach(nil, { get = function() return P end }, { get = function() return hull end }) clock = clock + 0.1 props.followedTick(HAND)
    """ % (tags, before))
    return list(game.eval('P.RootComponent.puts').values())


def test_a_couch_knocked_off_the_own_boat_goes_back_where_it_was_built(game):
    """It lay on the deck here and stood in its place in the others' games."""
    assert _couch(game) == ["1001 1002 1003 yaw 90"]
    assert game.eval('P.RootComponent.parent == hull')


@pytest.mark.parametrize("before, tags", [
    ("", "Detachable"),                                  # not built: it falls, as the game has it
    ("P.RootComponent.col = 0", "Fabricated"),           # the player is moving it
    ("HAND = P.RootComponent", "Fabricated")])           # lifted
def test_else_what_comes_off_the_own_boat_is_left_to_the_game(game, before, tags):
    assert _couch(game, before, tags) == []


# An engine's cylinder another player has in the hand, still plugged in here.
PLUG = """
    FName = function(n) return n end
    apart = 0
    holder = { IsValid = function() return true end, GetFName = function() return { ToString = function() return "Engine" end } end }
    socket = { IsValid = function() return true end, IsPlugSocket = function() return true end, IsPlugged = function() return snap.bEnabled end,
        AttachedToSocket = { Get = function() return { Owner = { GetOwner = function() return holder end, K2_GetComponentLocation = function() return { X = 0, Y = 0, Z = 0 } end } } end } }
    snap = { bEnabled = true, IsValid = function() return true end, K2_GetComponentLocation = function() return { X = apart, Y = 0, Z = 0 } end,
        Sockets = { ForEach = function(_, f) f(1, { get = function() return socket end }) end } }
    C = chip(7) C.GetComponentByClass = function(_, c) return c.path:find("Snap", 1, true) and snap or nil end
    local i, remote, IX = 1
    while true do local n, v = debug.getupvalue(props.followedTick, i) if not n then break end if n == "IX" then IX = v end i = i + 1 end
    i = 1 while true do local n, v = debug.getupvalue(IX.plugTick, i) if not n then break end if n == "remote" then remote = v end i = i + 1 end
    remote["7"] = { comp = C.RootComponent } REM, PX = remote, IX
"""


def test_a_plug_pulled_far_by_another_player_is_let_go_here_and_can_go_in_again(game):
    """It stayed "in a snap socket" however far it was carried, was left to the game and went overboard."""
    game.run(SETUP + PLUG + "PX.plugTick() apart = 50 PX.plugTick()")
    assert game.eval("snap.bEnabled") is True and game.eval("(PX.plugOf(C))") == "Engine"
    game.run("apart = 70 PX.plugTick()")
    assert game.eval("snap.bEnabled") is False
    game.run("PX.plugTick()")
    assert game.eval("snap.bEnabled") is False                     # still in the other's hand
    game.run('REM["7"] = nil PX.plugTick()')
    assert game.eval("snap.bEnabled") is True and game.eval("next(PX.pulled)") is None


def test_far_from_its_hole_it_is_in_none(game):
    game.run(SETUP + PLUG + "apart = 400 near, far = PX.plugOf(C)")
    assert game.eval("near") is None and game.eval("far") == "Engine"
