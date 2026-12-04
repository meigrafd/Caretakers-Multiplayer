"""props.lua: an item let go into the recycler is destroyed by the game; the
mod must not call through its kept object afterwards (freed memory crashed
the guest's game, 2026-12-04)."""

SETUP = '''
clock = 100
logs = {}
FName = function(s) return s end
RotP = function(r) return r.Pitch end
FindObjects = function() return {} end
package.loaded.boat = { list = function() return {} end, find = function() return nil end }
alive, holding, touched = true, false, 0
local pc = { PersistentUniqueId = -9223372031210930756 }
function pc:IsValid() return true end
owner = { }
function owner:IsValid() return true end
function owner:GetComponentByClass() return pc end
function owner:GetFullName() return "BP_DynamicMeshActor_C /Game/L.L:Tyre" end
function owner:GetFName() return { ToString = function() return "Tyre" end } end
function owner:IsA() return false end
function owner:GetAttachParentActor() return nil end
function owner:SetActorEnableCollision() end
function pc:GetOwner() return owner end
local impl = {
    IsValid = function() return true end,
    GetOwner = function() return owner end,
    GetFullName = function() return "StaticMeshComponent /Game/L.L:Tyre.Mesh" end,
    K2_GetComponentLocation = function() return { X = 0, Y = 0, Z = 0 } end,
    GetCollisionObjectType = function() return 1 end,
    GetPhysicsLinearVelocity = function() return { X = 0, Y = 0, Z = 0 } end,
}
comp = setmetatable({}, { __index = function(_, k)
    if k == "GetAddress" then return function() return 7 end end
    if not alive then
        touched = touched + 1
        return function() error("freed memory") end
    end
    return impl[k] or function() return nil end
end })
owner.RootComponent = comp
local grab = {
    IsValid = function() return true end,
    GrabbedComponent = { Get = function() return holding and comp or nil end },
    StowedComponent = { Get = function() return nil end },
}
local pawn = { IsValid = function() return true end, GetComponentByClass = function() return grab end,
    GetAddress = function() return 1 end }
StaticFindObject = function(path)
    if path == "/Game/L.L:Tyre.Mesh" then return alive and comp or nil end
    return nil
end
props = require("props")
props.init({ send = function() end, sendSure = function() end }, function(fmt, ...) logs[#logs + 1] = string.format(fmt, ...) end,
    function() return { Pawn = pawn } end, function() return clock end)
'''


def test_an_item_destroyed_after_letting_go_is_not_touched_again(game):
    game.run(SETUP)
    game.run("holding = true pcall(props.tick) clock = clock + 0.1 pcall(props.tick)")
    # Let go into the recycler: the game destroys it before the next tick.
    game.run("holding = false alive = false")
    for _ in range(5):
        game.run("clock = clock + 1 pcall(props.tick)")
    assert game.eval("touched") == 0


def test_an_item_still_there_is_released_as_before(game):
    game.run(SETUP)
    game.run("holding = true pcall(props.tick) clock = clock + 0.1 pcall(props.tick)")
    game.run("holding = false")
    for _ in range(5):
        game.run("clock = clock + 1 pcall(props.tick)")
    assert game.eval("touched") == 0
