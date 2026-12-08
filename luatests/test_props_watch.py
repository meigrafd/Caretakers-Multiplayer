"""props.lua's F-move catch (P20): only player boxes the mod made query only
are looked at each frame, not every player box; one that gets physics there
is given its collision back and leaves the watch set."""

SETUP = '''
clock = 100
logs = {}
FName = function(s) return s end
StaticFindObject = function(path) return nil end
RotP = function(r) return r.Pitch end
Rot = function(p, y, r) return { Pitch = p, Yaw = y, Roll = r } end
package.loaded.boat = { list = function() return {} end, find = function() return nil end }
calls = 0
function makeBox(addr, col)
    local root = { col = col, sim = false, addr = addr }
    function root:IsValid() return true end
    function root:GetAddress() return self.addr end
    function root:GetCollisionEnabled() calls = calls + 1 return self.col end
    function root:IsSimulatingPhysics() calls = calls + 1 return self.sim end
    function root:SetCollisionEnabled(n) self.col = n end
    function root:K2_GetComponentLocation() return { X = 0, Y = 0, Z = 0 } end
    function root:GetOwner() return nil end
    local a = { bHidden = false, RootComponent = root }
    function a:IsValid() return true end
    function a:GetFullName() return "BP_Inventory_PlayerBox_C /Game/L.L:Box" .. addr end
    function a:GetClass() return { GetFName = function() return { ToString = function() return "BP_Inventory_PlayerBox_C" end } end } end
    function a:ActorHasTag() return true end
    function a:GetFName() return { ToString = function() return "Box" .. addr end } end
    root.owner = a
    return a, root
end
boxes = {}
FindObjects = function(_, cls)
    if cls == "BP_Inventory_PlayerBox_C" then return boxes end
    return {}
end
props = require("props")
props.init({ send = function() end, sendSure = function() end }, function(fmt, ...) logs[#logs + 1] = string.format(fmt, ...) end,
    function() return { Pawn = nil } end, function() return clock end)
'''


def test_only_query_only_boxes_are_checked_each_frame(game):
    game.run(SETUP)
    game.run('''
        for i = 1, 40 do local a = makeBox(i, 3) boxes[#boxes + 1] = a end
        qa, qroot = makeBox(99, 1)
        boxes[#boxes + 1] = qa
        pcall(props.tick)            -- the box list (and its query-only net)
        calls = 0
        for i = 1, 10 do props.frame() end
    ''')
    # One query-only box, two reads per frame; the 40 others not at all.
    assert game.eval('calls') == 20


def test_box_falling_with_physics_gets_collision_and_leaves_the_set(game):
    game.run(SETUP)
    game.run('''
        qa, qroot = makeBox(99, 3)
        boxes[1] = qa
        pcall(props.tick)
        props.watchQueryOnly(qroot)  -- as fastenWithoutWeld / build.lua do
        qroot.col = 1
        qroot.sim = true
        props.frame()
        fixed = qroot.col
        calls = 0
        props.frame()
    ''')
    assert game.eval('fixed') == 3
    assert game.eval('calls') == 0


def test_empty_set_costs_nothing(game):
    game.run(SETUP)
    game.run('''
        for i = 1, 10 do local a = makeBox(i, 3) boxes[#boxes + 1] = a end
        pcall(props.tick)
        calls = 0
        for i = 1, 10 do props.frame() end
    ''')
    assert game.eval('calls') == 0


def test_many_welds_into_one_hull_in_a_short_time_stop_welding(game):
    # A whole inventory thrown onto a standing boat (2026-12-04): after
    # WELD_BURST welds into one hull within WELD_BURST_SECONDS, no more.
    game.run(SETUP)
    game.run('''
        for i = 1, props.WELD_BURST do props.noteWeld(7) end
        burst = props.weldBurst(7)
        other = props.weldBurst(8)          -- another boat is not affected
        clock = clock + props.WELD_BURST_SECONDS + 1
        later = props.weldBurst(7)
    ''')
    assert game.eval('burst') is True
    assert game.eval('other') is False
    assert game.eval('later') is False


def test_a_burst_is_logged_once(game):
    game.run(SETUP)
    game.run('''
        dbgmod = require("dbg") dbgmod.on = true
        seen = {}
        dbgmod.log = function(fmt, ...) seen[#seen + 1] = fmt end
        for i = 1, props.WELD_BURST do props.noteWeld(7) end
        for i = 1, 5 do props.weldBurst(7) end
        n = 0
        for _, f in ipairs(seen) do if f:find("många föremål", 1, true) then n = n + 1 end end
    ''')
    assert game.eval('n') == 1


OWN = SETUP + '''
sent, welds = {}, 0
props.init({ send = function(...) sent[#sent + 1] = table.concat({ ... }, "|") end,
             sendSure = function(...) sent[#sent + 1] = table.concat({ ... }, "|") end },
    function(fmt, ...) logs[#logs + 1] = string.format(fmt, ...) end,
    function() return { Pawn = nil } end, function() return clock end)
local zero = { X = 0, Y = 0, Z = 0 }
lib = {
    IsPrimitiveWelded = function(_, c) return c.welded end,
    WeldPrimitive = function() welds = welds + 1 return true end,
    MakeRelativeTransform = function() return { Translation = zero, Rotation = {} } end,
    Quat_Rotator = function() return { Pitch = 0, Yaw = 0, Roll = 0 } end,
}
-- Pieces are found by their path while they exist (audit #40), the rest is lib.
pieces = {}
StaticFindObject = function(path) return pieces[path] or lib end
wallOwner = { IsValid = function() return true end, GetFullName = function() return "Wall /Game/L.L:Wall" end,
    GetComponentByClass = function() return nil end, GetClass = function() return { GetFName = function()
        return { ToString = function() return "Wall" end } end } end }
wall = { IsValid = function() return true end, GetOwner = function() return wallOwner end,
    K2_GetComponentToWorld = function() return {} end, GetAddress = function() return 5 end,
    GetFName = function() return { ToString = function() return "Mesh" end } end }
local nextAddr = 100
function piece()
    local o = { IsValid = function() return true end }
    nextAddr = nextAddr + 1
    local c = { welded = false, addr = nextAddr, path = "/Game/L.L:Piece" .. nextAddr .. ".Mesh" }
    pieces[c.path] = c
    function c:GetFullName() return "StaticMeshComponent " .. self.path end
    function c:GetAddress() return self.addr end
    function c:IsValid() return true end
    function c:IsBeingDestroyed() return false end
    function c:GetOwner() return o end
    function c:K2_GetComponentLocation() return zero end
    function c:K2_GetComponentRotation() return { Pitch = 0, Yaw = 0, Roll = 0 } end
    function c:K2_GetComponentToWorld() return {} end
    function c:GetAttachParent() return self.welded and wall or nil end
    function c:SetSimulatePhysics() end
    function c:WakeAllRigidBodies() end
    return c
end
function rested(id)
    for i = 1, 12 do props.watchTick(id) end
end
function has(word)
    for _, s in ipairs(sent) do if s:sub(1, #word + 1) == word .. "|" then return true end end
    return false
end
'''


def test_own_piece_at_rest_is_not_welded_by_the_mod(game):
    # 2026-12-04: the mod welded 32 of the host's own piles that the game
    # would weld itself; the boat rolled over.
    game.run(OWN)
    game.run('''
        c = piece()
        props.watch("h1", c, true)
        rested("h1")
        restSent, waiting, weldSent = has("rest"), props.awaiting("h1"), has("weld")
        c.welded = true                         -- the game welds it a moment later
        props.awaitTick("h1", { comp = c, path = c.path, untilT = clock + 30 })
        weldLater = has("weld")
    ''')
    assert game.eval('welds') == 0
    assert game.eval('restSent') is True and game.eval('waiting') is True
    assert game.eval('weldSent') is False
    assert game.eval('weldLater') is True


def test_the_wait_for_the_games_weld_ends(game):
    game.run(OWN)
    game.run('''
        c = piece()
        props.watch("h2", c, true)
        rested("h2")
        clock = clock + 31
        props.awaitTick("h2", { comp = c, path = c.path, untilT = clock - 1 })
    ''')
    assert game.eval('has("weld")') is False


def test_the_games_weld_while_watched_is_passed_on_and_counted(game):
    game.run(OWN)
    game.run('''
        c = piece()
        props.watch("h3", c, true)
        c.welded = true
        props.watchTick("h3")
        for i = 2, props.WELD_BURST do props.noteWeld(5) end
        burst = props.weldBurst(5)
    ''')
    assert game.eval('has("weld")') is True
    assert game.eval('burst') is True


BOAT = OWN + '''
lib.InverseTransformLocation = function() return { X = 0, Y = 0, Z = 0 } end
hull = { IsValid = function() return true end, GetAddress = function() return 77 end,
    GetFName = function() return { ToString = function() return "VehicleMesh" end } end,
    K2_GetComponentToWorld = function() return {} end }
boatActor = { IsValid = function() return true end, GetAddress = function() return 9 end,
    GetActorBounds = function(_, _, o, e) o.X, o.Y, o.Z = 0, 0, 0 e.X, e.Y, e.Z = 1000, 1000, 1000 end,
    GetTransform = function() return {} end, GetVelocity = function() return { X = 0, Y = 0, Z = 0 } end,
    K2_GetComponentsByClass = function() return { hull } end,
    GetFName = function() return { ToString = function() return "Boat" end } end,
    GetFullName = function() return "BP_Boat_Barge_C /Game/L.L:Boat" end,
    GetComponentByClass = function() return nil end,
    GetClass = function() return { GetFName = function() return { ToString = function() return "BP_Boat_Barge_C" end } end } end }
function hull:GetOwner() return boatActor end
package.loaded.boat = { list = function() return { boatActor } end, find = function() return boatActor end,
    keyOf = function() return "id1" end, peerControls = function() return false end }
lib.WeldPrimitive = function(_, parent, c) welds = welds + 1 c.welded, c.parent = true, parent return true end
function boatPiece()
    local c = piece()
    function c:GetAttachParent() return self.parent end
    function c:SetCollisionEnabled() end
    return c
end
'''


def test_on_a_boat_only_the_other_players_piece_is_welded_by_the_mod(game):
    game.run(BOAT)
    game.run('''
        mine, theirs = boatPiece(), boatPiece()
        props.watch("h4", mine, true)
        props.watch("g2x1_5", theirs)
        rested("h4")
        mineWelds = welds
        rested("g2x1_5")
        theirWelds = welds - mineWelds
    ''')
    assert game.eval('mineWelds') == 0
    assert game.eval('theirWelds') == 1
