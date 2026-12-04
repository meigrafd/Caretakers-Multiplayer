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
