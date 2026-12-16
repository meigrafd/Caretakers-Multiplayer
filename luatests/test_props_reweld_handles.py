"""props.lua's re-weld of a crate knocked off a boat this game follows: the
hook queued two paths and the tick looked both up. When the host took modules
off the boat they were gone at the guests before the tick: 26 lookups of
paths that no longer existed in one tick, 582 ms. A module is not queued at
all now, and the others are kept by the DLL's handles, which answer nil for
a gone object without any lookup."""
from test_props_watch import SETUP

HOOK = SETUP + '''
lookups = {}
StaticFindObject = function(path) lookups[#lookups + 1] = path return nil end
RegisterEndPlayPreHook = function() end
RegisterHook = function(name, fn) if name:find("OnActorDetached", 1, true) then detach = fn end end
props.arm()
boatActor = { IsValid = function() return true end }
hull = { IsValid = function() return true end, GetOwner = function() return boatActor end,
    GetFName = function() return { ToString = function() return "VehicleMesh" end } end,
    GetFullName = function() return "StaticMeshComponent /Game/L.L:Boat.VehicleMesh" end }
function thing(name, module)
    local a = { IsValid = function() return true end }
    function a:GetFullName() return "BP_Thing_C /Game/L.L:" .. name end
    function a:GetFName() return { ToString = function() return name end } end
    function a:GetComponentByClass() if module then return { IsValid = function() return true end } end end
    return a
end
function comesOff(a) detach(nil, { get = function() return a end }, { get = function() return hull end }) end
function gone(path)
    local n = 0
    for _, p in ipairs(lookups) do if p == path then n = n + 1 end end
    return n
end
'''

# The DLL's handles, as native.lua gives them: nil for an object that is gone.
HANDLES = '''
native = require("native")
native.on = true
kept, released, alive = {}, 0, {}
function native.keep(o) kept[#kept + 1] = o return #kept end
function native.get(h) return alive[h] and kept[h] or nil end
function native.release(h) if h then released = released + 1 end end
'''


def test_a_module_that_came_off_is_not_queued(game):
    game.run(HOOK)
    game.run('comesOff(thing("Recycler", true)) lookups = {} clock = clock + 0.05 pcall(props.tick)')
    assert game.eval('gone("/Game/L.L:Recycler")') == 0
    assert game.eval('gone("/Game/L.L:Boat.VehicleMesh")') == 0


def test_without_the_dll_a_crate_is_looked_up_by_path_as_before(game):
    game.run(HOOK)
    game.run('comesOff(thing("Crate", false)) lookups = {} clock = clock + 0.05 pcall(props.tick)')
    assert game.eval('gone("/Game/L.L:Crate")') == 1


def test_a_crate_gone_before_the_tick_costs_no_lookup_with_handles(game):
    game.run(HOOK + HANDLES)
    game.run('for i = 1, 26 do comesOff(thing("Crate" .. i, false)) end')
    assert game.eval('#kept') == 52
    game.run('lookups = {} clock = clock + 0.05 pcall(props.tick)')
    assert game.eval('#lookups') == 0 or all(
        "Crate" not in p and "VehicleMesh" not in p for p in game.eval('lookups').values())
    assert game.eval('released') == 52


def test_a_world_left_gives_the_queued_handles_back(game):
    game.run(HOOK + HANDLES)
    game.run('comesOff(thing("Crate", false)) props.reset()')
    assert game.eval('released') == 2
