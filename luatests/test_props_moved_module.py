"""props.lua: a module the game of the boat's driver moves on the boat with no
hand on it (a canister set on the deck pulled into the generator's socket,
user 2026-12-17) goes out as a weld at its new place; one carried or streamed
is left alone, and so is one taken off a boat another game drives."""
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
    local pc = { IsValid = function() return true end, PersistentUniqueId = id, GetOwner = function() return a end }
    function a:GetFullName() return "BP_SUModule_Oxygen_C /Game/L.L:Oxy" .. id end
    function a:GetFName() return { ToString = function() return "Oxy" .. id end } end
    function a:GetComponentByClass(c)
        if c.path:find("Persistent", 1, true) then return pc end
        if c.path:find("ModuleComponent", 1, true) then return { IsValid = function() return true end } end
    end
    return a
end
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
    assert _welds(game) == ["weld|7|900|VehicleMesh|0.0|0.0|0.0|0.0|0.0|0.0"]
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
