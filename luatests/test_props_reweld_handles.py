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


def test_a_built_in_module_that_came_off_is_not_queued(game):
    game.run(HOOK)
    game.run("""
        find = StaticFindObject
        StaticFindObject = function(path) return path:find("^/Script/") and { path = path, IsValid = function() return true end } or find(path) end
        recycler = thing("Recycler", true)
        function recycler:GetComponentByClass(c) if c.path:find("VoyageModuleComponent", 1, true) then return { IsValid = function() return true end } end end
    """)
    game.run('comesOff(recycler) lookups = {} clock = clock + 0.05 pcall(props.tick)')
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


def test_a_piece_taken_off_a_followed_boat_gets_the_speed_the_deck_lacks(game):
    """It fell behind the deck and knocked about for 3 s (user 2027-01-01). The
    flight stays the game's: the piece is never placed, only its speed is topped
    up by what the game counts too low."""
    game.run(HOOK + HANDLES)
    game.run("""
        FName = function(n) return n end
        native.hold, native.held = function(o) return o end, function(k) return not k.gone and k or nil end
        require("boat").speedOf = function() return { X = 1000, Y = 0, Z = 5 } end
        props.frameNow, props.prevFrameNow = function() return STEP end, function() return 0 end
        function take(tag)
            STEP, added = 0.02, {}
            box = thing("Box", false)
            box.RootComponent = { IsValid = function() return true end,
                SetPhysicsLinearVelocity = function(_, v, add) assert(add and v.Z == 0) added[#added + 1] = v.X end }
            function box:IsActorBeingDestroyed() return false end
            function box:ActorHasTag(t) return t == tag end
            comesOff(box) props.frame() props.frame()
        end
    """)
    game.run('take("Collecting")')
    # All of it once, then 12 x 1000 cm/s x 0.02 s a frame.
    assert [round(v) for v in game.eval("added").values()] == [1240, 240]
    game.run('STEP = 0.2 props.frame()')                    # the game counts 50 ms at most
    assert round(game.eval("added[3]")) == 600
    game.run('box.gone = true props.frame()')
    assert game.eval("#added") == 3
    game.run('take("Detachable")')                          # knocked loose
    assert game.eval("#added") == 0
    # Off a pallet on that boat the same; off one on land nothing.
    game.run("""
        local stack = require("stack")
        stack.isPallet = function(c) return c == hull end
        stack.carrier = function() return CARRIER end
        require("boat").isBoat = function(a) return a == boatActor end
        hull.GetFName = function() return { ToString = function() return "Pallet" end } end
        CARRIER = boatActor
        take("Collecting")
    """)
    assert [round(v) for v in game.eval("added").values()] == [1240, 240]
    game.run('box.gone = true CARRIER = {} take("Collecting")')
    assert game.eval("#added") == 0


def test_a_held_thing_gets_the_speed_the_deck_lacks(game):
    """It hung behind the hand and was torn out of it on a boat another steers."""
    game.run(HOOK + HANDLES)
    game.run("""
        FName = function(n) return n end
        require("boat").speedOf = function() return { X = SPEED, Y = 0, Z = 0 } end
        props.frameNow, props.prevFrameNow = function() return 0.02 end, function() return 0 end
        MINE, SPEED, MASS, OWN = false, 1000, 50, 0
        props.boatAt, props.ownsBoat = function() return {} end, function() return MINE end
        comp = { IsValid = function() return true end, GetAddress = function() return 5 end,
            IsSimulatingPhysics = function() return true end, GetAttachParent = function() end,
            GetPhysicsLinearVelocity = function() return { X = OWN, Y = 0, Z = 0 } end, GetMass = function() return MASS end,
            SetPhysicsLinearVelocity = function(_, v, add) assert(add) added = v.X end }
        HAND = comp
        grab = { IsValid = function() return true end, MassGrabStrength = 50, GrabbedComponent = { Get = function() return HAND end } }
        pawn = { IsValid = function() return true end, K2_GetActorLocation = function() return { X = 0, Y = 0, Z = 0 } end,
            GetComponentByClass = function() return grab end }
        props.init(net, function() end, function() return { Pawn = pawn } end, function() return clock end)
        StaticFindObject = function() return { IsValid = function() return true end, IsPrimitiveWelded = function() return WELDED == true end } end
        function frame() added = nil props.gripOnDeck(comp) return added and math.floor(added + 0.5) end
    """)
    assert game.eval("frame()") == 1000                     # just grabbed: all of it
    game.run("OWN = 1000")
    assert game.eval("frame()") == 47                       # 2350 x 50 / 50 x 0.02: half the grip's force
    game.run("SPEED, OWN = 100, 100")
    assert game.eval("frame()") == 30                       # the brake alone: 15 x 100 x 0.02
    game.run("OWN = 400")
    assert game.eval("frame()") == 0                        # well ahead of the boat
    game.run("SPEED, OWN, MASS = 1000, 900, 80")
    assert game.eval("frame()") == 20                       # too heavy to lift: drawn along
    for off in ("MINE = true", "MINE, WELDED = false, true", "WELDED, SPEED = false, 10", "SPEED, HAND = 1000, nil"):
        game.run(off)
        assert game.eval("frame()") is None, off


def test_a_new_piece_drawn_to_the_player_gets_its_physics_and_the_boats_speed(game):
    """Frozen as it came on a followed boat, a guest's dismantled parts stayed there
    (user 2027-01-02)."""
    game.run(HOOK + HANDLES)
    game.run("""
        FName = function(n) return n end
        native.hold, native.held = function(o) return o end, function(k) return k end
        require("boat").speedOf = function() return { X = 1000, Y = 0, Z = 5 } end
        props.frameNow, props.prevFrameNow = function() return 0.02 end, function() return 0 end
        props.deckBoat = function() return boatActor end
        function new(tag)
            added, physics = {}, nil
            box = thing("Box", false)
            box.RootComponent = { IsValid = function() return true end, SetSimulatePhysics = function(_, on) physics = on end,
                SetPhysicsLinearVelocity = function(_, v) added[#added + 1] = v.X end }
            function box:IsActorBeingDestroyed() return false end
            function box:ActorHasTag(t) return t == tag end
            flew = props.flies(box, { X = 0, Y = 0, Z = 0 }) props.frame()
        end
        new("Collecting")
    """)
    assert game.eval("flew") is True and game.eval("physics") is True
    assert [round(v) for v in game.eval("added").values()] == [1240]
    game.run('new("Detachable")')
    assert game.eval("flew") is False and game.eval("physics") is None


def _welds(game):
    game.run(HOOK)
    game.run("""
        hullPhysics = {}
        local function comp(name, owner, parent)
            local c = { name = name, parent = parent }
            function c:IsValid() return true end
            function c:GetAddress() return name end
            function c:GetOwner() return owner end
            function c:GetFName() return { ToString = function() return name end } end
            function c:GetAttachParent() return self.parent end
            function c:IsSimulatingPhysics() return false end
            function c:SetSimulatePhysics(on) if name == "VehicleMesh" then hullPhysics[#hullPhysics + 1] = on end end
            function c:SetCollisionEnabled() end
            function c:K2_GetComponentLocation() return { X = 0, Y = 0, Z = 0 } end
            return c
        end
        boatActor.GetVelocity = function() return { X = 0, Y = 0 } end
        HULL = comp("VehicleMesh", boatActor)
        function boatActor:K2_GetComponentsByClass() return { HULL } end
        battery = { IsValid = function() return true end, GetVelocity = function() return { X = 0, Y = 0 } end }
        PART = comp("Root", battery, HULL)
        port = { IsValid = function() return true end, SetActorEnableCollision = function() end }
        ROOT = comp("PortRoot", port, PART)
        into = {}
        local misc = { IsValid = function() return true end, IsPrimitiveWelded = function() return true end,
            WeldPrimitive = function(_, p, c) into[#into + 1] = p.name c.parent = p return true end }
        StaticFindObject = function(path) if path:find("MiscBlueprint", 1, true) then return misc end end
        FName = function(n) return n end
        owned = {}
        local i = 1
        while true do
            local n, f = debug.getupvalue(props.weldOnBoat, i)
            if not n then break end
            if n == "weldInto" then
                for k = 1, 60 do
                    local m = debug.getupvalue(f, k)
                    if m == "ownsBoatPhysics" then debug.setupvalue(f, k, function(b) owned[#owned + 1] = b return true end) end
                end
            end
            i = i + 1
        end
    """)


def test_what_hangs_on_a_module_of_the_boat_is_joined_to_that_module(game):
    """Torn off to the hull, a data port was the ship's (user 2027-01-02)."""
    _welds(game)
    game.run('props.weldOnBoat(ROOT, { X = 0, Y = 0, Z = 0 }, boatActor, PART)')
    assert list(game.eval("into").values()) == ["Root"]
    assert list(game.eval("hullPhysics").values()) == [True, False]     # on for the weld only
    assert game.eval("owned[1] == boatActor") is True                   # the boat's owner counts, not the module's


def test_what_hangs_on_the_boat_itself_is_joined_to_its_hull(game):
    _welds(game)
    game.run('props.weldOnBoat(ROOT, { X = 0, Y = 0, Z = 0 }, boatActor)')
    assert list(game.eval("into").values()) == ["VehicleMesh"]
