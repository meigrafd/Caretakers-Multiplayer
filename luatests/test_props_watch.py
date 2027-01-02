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
    function a:GetAddress() return 100000 + addr end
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
        dbgmod = require("log") dbgmod.debugOn = true
        seen = {}
        dbgmod.debug = function(fmt, ...) seen[#seen + 1] = fmt end
        for i = 1, props.WELD_BURST do props.noteWeld(7) end
        for i = 1, 5 do props.weldBurst(7) end
        n = 0
        for _, f in ipairs(seen) do if f:find("many items", 1, true) then n = n + 1 end end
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
    K2_GetActorLocation = function() return { X = 0, Y = 0, Z = 0 } end,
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


SNAP = SETUP + '''
comps = {}
FindObjects = function(_, cls)
    if cls == "VoyagePersistentActorComponent" then return comps end
    return {}
end
simCalls, attachCalls, weldCalls = {}, {}, {}
local addr = 0
-- A crate with a save id: the first index pass puts it in the index, like
-- the game's own persistent components are found (test_props_index).
function addCrate(id)
    addr = addr + 16
    local root = { addr = addr + 1 }
    function root:IsValid() return true end
    function root:GetAddress() return self.addr end
    function root:GetAttachParent() return nil end
    function root:SetSimulatePhysics(on) simCalls[#simCalls + 1] = on end
    function root:K2_AttachToComponent() attachCalls[#attachCalls + 1] = true end
    function root:WeldTo() weldCalls[#weldCalls + 1] = true end
    function root:K2_SetWorldLocationAndRotation(l) self.loc = l end
    local owner = {}
    function owner:IsValid() return true end
    function owner:GetFullName() return "BP_Crate_C /Game/L.L:PersistentLevel.Crate_" .. id end
    function owner:GetAddress() return addr end
    function owner:SetActorHiddenInGame() end
    function owner:SetActorEnableCollision() end
    owner.RootComponent = root
    local pc = { addr = addr, PersistentUniqueId = id }
    function pc:IsValid() return true end
    function pc:GetAddress() return self.addr end
    function pc:GetOwner() return owner end
    comps[#comps + 1] = pc
    return pc, owner, root
end
-- The part the item is welded to: its actor holds a snap socket of its own
-- class object, so GetComponentByClass answers it for the CFG.SNAP path.
snapClass = {}
snapSocket = { IsValid = function() return true end }
podPart = { IsValid = function() return true end, GetAddress = function() return 77 end,
    GetFName = function() return { ToString = function() return "Hull" end } end,
    K2_GetComponentToWorld = function() return {} end,
    K2_GetComponentRotation = function() return { Pitch = 0, Yaw = 0, Roll = 0 } end }
podOwner = { IsValid = function() return true end,
    GetFullName = function() return "BP_Module_Human_Pod_C /Game/L.L:Pod" end,
    GetFName = function() return { ToString = function() return "HumanPod" end } end,
    K2_GetComponentsByClass = function() return { podPart } end,
    GetComponentByClass = function(_, cls) if cls == snapClass then return snapSocket end return nil end }
kml = { TransformLocation = function() return { X = 10, Y = 20, Z = 30 } end,
    ComposeRotators = function() return { Pitch = 0, Yaw = 0, Roll = 0 } end }
StaticFindObject = function(path)
    if path == "/Script/Voyage.VoyagePhysicalSnapSocketComponent" then return snapClass end
    if path == "/Script/Engine.Default__KismetMathLibrary" then return kml end
    if path == "/Game/L.L:Pod" then return podOwner end
    return nil
end
'''


def test_a_weld_on_a_part_with_a_snap_socket_is_left_to_the_game(game):
    # 2026-12-12: a part with a snap socket (the human pod's seed) must take
    # the item in itself; fastened by the mod, the two games pushed one seed
    # out of the pod. So the item is put where the other game has it, with its
    # physics on, attached to nothing, and the line says the socket takes it.
    game.run(SNAP)
    game.run('''
        pc, owner, root = addCrate("-60")
        props.indexStep()               -- the crate into the index
        props.handle({ "weld", "1", "-60", "p/Game/L.L:Pod", "Hull", "10", "20", "30", "0", "0", "0", from = 2 })
    ''')
    assert game.eval('#simCalls') == 1 and game.eval('simCalls[1]') is True
    assert game.eval('#attachCalls') == 0 and game.eval('#weldCalls') == 0
    assert any("snap socket" in l for l in game.eval('logs').values())


def test_the_games_weld_after_the_watch_is_not_told_a_second_time(game):
    # The poll of the boxes saw it first and told it (props.lua IX.toldThere).
    game.run(OWN)
    game.run('''
        c = piece()
        c.RelativeLocation = { X = 10, Y = 20, Z = 30 }
        c.welded = true
        props.sendFastened("h1", c)
        n1 = #sent
        props.awaitTick("h1", { comp = c, path = c.path, untilT = clock + 30 })
        n2 = #sent
        c.RelativeLocation = { X = 10, Y = 20, Z = 90 }      -- elsewhere since: news
        props.awaitTick("h1", { comp = c, path = c.path, untilT = clock + 30 })
        n3 = #sent
    ''')
    assert game.eval('n1') == 1 and game.eval('n2') == 1 and game.eval('n3') == 2


def test_this_players_own_crate_the_game_did_not_weld_is_sent_again_when_it_moved(game):
    """Report 20261219-213146: a crate let go onto other crates lay loose at
    the host (the game welds no pile) and fastened where it lay in the other
    games; nothing looked at it again when the crates under it were taken."""
    game.run(OWN)
    game.run('''
        function rests() local n = 0 for _, s in ipairs(sent) do if s:sub(1, 5) == "rest|" then n = n + 1 end end return n end
        c = piece()
        local o = c:GetOwner()
        o.RootComponent = c
        function o:IsActorBeingDestroyed() return false end
        at = { X = 0, Y = 0, Z = 0 }
        function c:K2_GetComponentLocation() return at end
        props.watch("h1", c, true)
        rested("h1")
        first = rests()
        at = { X = 0, Y = 0, Z = -120 }
        clock = clock + 3 props.resendMoved()
        clock = clock + 3 props.resendMoved()
    ''')
    assert game.eval('first') == 1
    assert game.eval('rests()') == 2
