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
    K2_GetComponentRotation = function() return { Pitch = 0, Yaw = 0, Roll = 0 } end,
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
    if path == "/Script/Voyage.Default__VoyageMiscBlueprintFunctionLibrary" then
        return { IsPrimitiveWelded = function() return welded end }
    end
    if path == "/Script/Engine.Default__KismetSystemLibrary" then
        return { LineTraceSingle = function() return true end }
    end
    return nil
end
welded = false
props = require("props")
-- Holds as the DLL keeps them: gone is told without touching the object.
local nat = package.loaded.native
nat.hold = function(o) if o == nil then return nil end return { o = o, addr = o.GetAddress and o:GetAddress() } end
nat.held = function(k) if not k or k.o == nil then return nil end if k.addr == 7 and not alive then return nil end return k.o end
sent = {}
local function keep(kind, ...) sent[#sent + 1] = kind .. "|" .. table.concat({ ... }, "|") end
props.init({ send = keep, sendSure = keep, sendTo = function() end }, function(fmt, ...) logs[#logs + 1] = string.format(fmt, ...) end,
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


# Audit #40: the same for every component props.lua keeps over ticks. A piece
# let go and watched to its rest (watching), then awaited for the game's weld
# (awaiting), and a copy followed from another player (remote, takeOver): each
# entry keeps its path and looks it up before any call through the component.

HID = 'props.wire(tostring(-9223372031210930756))'


def _released_and_watched(game):
    game.run(SETUP)
    game.run("holding = true pcall(props.tick) clock = clock + 0.1 pcall(props.tick)")
    # Let go, and still there after RELEASE_WAIT: watched to its rest.
    game.run("holding = false clock = clock + 0.1 pcall(props.tick) clock = clock + 0.3 pcall(props.tick)")
    assert game.eval("props.watching(%s)" % HID)


def test_a_watched_piece_destroyed_is_not_touched_and_leaves_the_watch(game):
    _released_and_watched(game)
    game.run("alive = false")
    for _ in range(3):
        game.run("clock = clock + 0.05 pcall(props.tick)")
    assert game.eval("touched") == 0
    assert not game.eval("props.watching(%s)" % HID)


def test_a_watched_piece_still_there_rests_and_is_awaited(game):
    _released_and_watched(game)
    for _ in range(12):
        game.run("clock = clock + 0.05 pcall(props.tick)")
    rests = [l for l in game.eval("sent").values() if l.startswith("rest|")]
    assert rests
    assert not game.eval("props.watching(%s)" % HID)
    assert game.eval("props.awaiting(%s)" % HID)
    # The game's weld while awaited is still passed on: looked for every
    # REST_TICKS-th tick (10), not every tick.
    game.run("welded = true for _ = 1, 10 do clock = clock + 0.05 pcall(props.tick) end")
    assert not game.eval("props.awaiting(%s)" % HID)


def test_an_awaited_piece_destroyed_is_not_touched(game):
    _released_and_watched(game)
    for _ in range(12):
        game.run("clock = clock + 0.05 pcall(props.tick)")
    assert game.eval("props.awaiting(%s)" % HID)
    # Seen at the next look (every REST_TICKS-th tick), and never touched.
    game.run("alive = false for _ = 1, 10 do clock = clock + 0.05 pcall(props.tick) end")
    assert game.eval("touched") == 0
    assert not game.eval("props.awaiting(%s)" % HID)


def test_watch_from_drops_keeps_the_path_too(game):
    game.run(SETUP)
    game.run('props.watch("d1", comp, true) pcall(props.tick)')
    assert game.eval('props.watching("d1")')
    game.run("alive = false clock = clock + 0.05 pcall(props.tick)")
    assert game.eval("touched") == 0
    assert not game.eval('props.watching("d1")')


def _followed_copy(game):
    game.run(SETUP)
    game.run('''
        Rot = function(p, y, r) return { Pitch = p, Yaw = y, Roll = r } end
        package.loaded.boat.moveActor = function() end
        local ppc = { PersistentUniqueId = -77 }
        function ppc:IsValid() return true end
        function ppc:GetAddress() return 77 end
        function ppc:GetOwner() return owner end
        FindObjects = function(_, cls)
            if cls == "VoyagePersistentActorComponent" then return { ppc } end
            return {}
        end
        clock = clock + 0.05 props.indexStep()
        props.handle({ "prop", "1", "-77", "5", "0", "0", "0", "0", "0", "", "1.0", "1", from = 2 })
    ''')
    assert game.eval('props.remoteOf("-77")')


def test_a_followed_copy_destroyed_is_not_taken_over(game):
    _followed_copy(game)
    game.run('alive = false props.takeOver("-77", true)')
    assert game.eval("touched") == 0
    assert not game.eval('props.remoteOf("-77")') and not game.eval('props.watching("-77")')


def test_a_followed_copy_still_there_is_taken_over_and_watched(game):
    _followed_copy(game)
    game.run('props.takeOver("-77", true)')
    assert game.eval('props.watching("-77")')
    assert game.eval("touched") == 0


def test_a_box_next_to_a_destroyed_watch_does_not_touch_it(game):
    game.run(SETUP)
    game.run('''
        local root = { IsValid = function() return true end, GetAddress = function() return 501 end,
            GetCollisionEnabled = function() return 3 end, GetAttachParent = function() return nil end,
            K2_GetComponentLocation = function() return { X = 9, Y = 9, Z = 9 } end,
            IsSimulatingPhysics = function() return false end }
        local box = { bHidden = false, RootComponent = root }
        function box:IsValid() return true end
        function box:GetAddress() return 502 end
        function box:GetFullName() return "BP_Inventory_PlayerBox_C /Game/L.L:Box1" end
        function box:GetClass() return { GetFName = function() return { ToString = function() return "BP_Inventory_PlayerBox_C" end } end } end
        function box:ActorHasTag() return true end
        FindObjects = function(_, cls)
            if cls == "BP_Inventory_PlayerBox_C" then return { box } end
            return {}
        end
        props.watch("d2", comp, true)
        pcall(props.tick)
        alive = false
        clock = clock + 0.6 pcall(props.tick)
    ''')
    assert game.eval("touched") == 0
