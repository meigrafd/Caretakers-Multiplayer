"""boat.lua, what following a boat costs per frame (reports 2026-12-14: 1.9 and
2.7 ms every frame at the two guests, 0.6-0.9 ms of it with nothing placed).

- A viewer 40 m or more from the hull gets wider skip limits, as far as the
  step looks no bigger than the one accepted on deck; aboard and near, the
  limits of 2026-11-15 stay.
- The anchors are still held on a skipped frame (bench 2026-11-30), but only
  the cable is reset every frame; the anchor is put under its spool when the
  hull was placed and at the ANCHOR_CHECK, and the paths are not looked up
  again every frame.
- The sender's module anchors are followed once kept ANCHOR_STEADY, without
  asking every module here on every frame.
- What the own pawn is (a boat or not, its key) is kept by its address.
- The gravity check asks the hull alone between full walks.

The real module; follow and the tables it keeps are reached through
debug.getupvalue, so a rename of those breaks the test."""
import pytest

SETUP = '''
package.preload.UEHelpers = function() return {} end
function LoopInGameThreadWithDelay() end
function FindObjects() return {} end
function FName(s) return s end
function Rot(p, y, r) return { Pitch = p, Yaw = y, Roll = r } end
function RotP(r) return r and r.Pitch end
clock = 100
logs = {}
net = { HOST = 1, me = 3 }
function net.send() end
function net.sendTo() end

n = { find = 0, sim = 0, place = 0, anchorSet = 0, reset = 0, off = 0, walk = 0, isA = 0, grav = 0 }
local function obj(t)
    t.valid = true
    function t:IsValid() return self.valid end
    return t
end
KML = obj({ ComposeTransforms = function(_, a, b) return b end })
CLASS = obj({})
ANCHOR = obj({ simulating = true })
function ANCHOR:IsSimulatingPhysics() return self.simulating end
function ANCHOR:SetSimulatePhysics(on) self.simulating = on if not on then n.off = n.off + 1 end end
function ANCHOR:K2_SetWorldTransform() n.anchorSet = n.anchorSet + 1 end
SPOOL = obj({ K2_GetComponentToWorld = function() return {} end })
CABLE = obj({ Reset = function() n.reset = n.reset + 1 end })
down = false
MODULE = obj({ VoyageAnchor = { DropAnchor = function() drops = (drops or 0) + 1 down = true end,
    LiftAnchor = function() lifts = (lifts or 0) + 1 down = false end } })
setmetatable(MODULE.VoyageAnchor, { __index = function(_, k)
    if k == "AnchorDropped" then reads = (reads or 0) + 1 return down end
end })
PATHS = { ["/Script/Engine.Default__KismetMathLibrary"] = KML, ["/Script/Voyage.VoyageBoatPawn"] = CLASS,
    A = ANCHOR, R = SPOOL, C = CABLE, ["Lvl.BP_Anchor_C_1"] = MODULE }
function StaticFindObject(path)
    n.find = n.find + 1
    return PATHS[path]
end

-- The hull: a simulating body that stays where it was put.
HULL = obj({ at = { X = 0, Y = 0, Z = 0 }, rot = { Pitch = 0, Yaw = 0, Roll = 0 }, gravity = true })
function HULL:IsSimulatingPhysics() n.sim = n.sim + 1 return true end
function HULL:IsGravityEnabled() n.grav = n.grav + 1 return self.gravity end
function HULL:SetEnableGravity(on) self.gravity = on end
function HULL:K2_GetComponentLocation() return self.at end
function HULL:K2_GetComponentRotation() return self.rot end
function HULL:K2_SetWorldLocationAndRotation(l, r) n.place = n.place + 1 self.at, self.rot = l, r end
function HULL:SetPhysicsLinearVelocity() end
function HULL:SetPhysicsAngularVelocityInDegrees() end
function HULL:GetFName() return { ToString = function() return "Hull" end } end
ACTOR = obj({ RootComponent = HULL, AnchorsDropped = false })
function ACTOR:GetAddress() return 0x500 end
function ACTOR:GetFName() return { ToString = function() return "Barge" end } end
function ACTOR:K2_GetComponentsByClass() n.walk = n.walk + 1 return { HULL } end

viewer = { X = 0, Y = 0, Z = 0 }
PAWN = obj({ addr = 0x900, K2_GetActorLocation = function() return viewer end, CharacterMovement = { MovementMode = 1 } })
function PAWN:GetAddress() return self.addr end
function PAWN:IsA(c) n.isA = n.isA + 1 return self.boat == true and c == CLASS end
function PAWN:GetClass() return { GetFName = function() return { ToString = function() return "BP_Char_C" end } end } end
function PAWN:GetComponentByClass() return nil end
function PAWN:GetFullName() return "BP_Boat_C /Game/World.Boat_7" end

boat = require("boat")
boat.reset()
boat.init(net, function(fmt, ...) logs[#logs + 1] = string.format(fmt, ...) end, function() return { Pawn = PAWN } end,
    function() return clock end, false)
-- Whatever the module's own functions reach, by upvalue name (as it is now:
-- boat.reset puts new tables in).
function find(name)
    local seen = {}
    local function walk(fn)
        if seen[fn] then return end
        seen[fn] = true
        local i = 1
        while true do
            local k, v = debug.getupvalue(fn, i)
            if not k then return end
            if k == name then return v end
            if type(v) == "function" then
                local a = walk(v)
                if a ~= nil then return a end
            end
            i = i + 1
        end
    end
    for _, fn in pairs(boat) do
        if type(fn) == "function" then
            local a = walk(fn)
            if a ~= nil then return a end
        end
    end
end
follow = find("follow")
KEY = "id5"
require("rt").heard(2, clock, clock)
state = { from = 2, anchors = false, anchorMods = "", buf = { { st = clock, x = 0, y = 0, z = 0, pitch = 0, yaw = 0, roll = 0 } } }
function anchors() find("anchorParts")[KEY] = { { anchor = "A", root = "R", cable = "C", module = "Lvl.BP_Anchor_C_1" }, boat = ACTOR:GetAddress() } end
-- One rendered frame with the sender's boat at this pose.
function frame(x, roll)
    clock = clock + 0.016
    local e = state.buf[1]
    e.x, e.roll = x or e.x, roll or e.roll
    boat.watchJump()
    follow(KEY, ACTOR, state)
end
'''


def _n(game, what):
    return game.eval(f"n.{what}")


def test_aboard_and_near_the_tiny_limits_stay(game):
    game.run(SETUP)
    game.run("frame(0)")
    assert _n(game, "place") == 1
    game.run("frame(0.01)")                 # under 0.02 cm: the same pose
    assert _n(game, "place") == 1
    game.run("frame(0.05)")                 # half a millimetre is placed for a viewer aboard
    assert _n(game, "place") == 2
    game.run("viewer = { X = 3900, Y = 0, Z = 0 } frame(0.1)")      # 39 m: still near
    assert _n(game, "place") == 3
    game.run("frame(0.1, 0.003)")           # a turn over 0.002 degrees
    assert _n(game, "place") == 4


def test_seen_from_afar_a_step_too_small_to_show_is_not_placed(game):
    game.run(SETUP)
    game.run("viewer = { X = 10000, Y = 0, Z = 0 } frame(0)")
    assert _n(game, "place") == 1
    # 100 m: 80 m clear of the hull, 0.28 cm and 0.008 degrees.
    game.run("frame(0.05) frame(0.1) frame(0.2)")
    assert _n(game, "place") == 1
    # Against the last pose placed, not the last one received: slow drift is followed.
    game.run("frame(0.3)")
    assert _n(game, "place") == 2
    assert game.eval("HULL.at.X") == pytest.approx(0.3)
    game.run("frame(0.3, 0.005)")
    assert _n(game, "place") == 2
    game.run("frame(0.3, 0.01)")
    assert _n(game, "place") == 3
    # A real move is placed on its frame, as near.
    game.run("frame(8)")
    assert _n(game, "place") == 4 and game.eval("HULL.at.X") == pytest.approx(8)
    # Coming back near, the tiny limits are back.
    game.run("viewer = { X = 500, Y = 0, Z = 0 } frame(8.05)")
    assert _n(game, "place") == 5


def test_the_limits_grow_with_the_distance_only(game):
    game.run(SETUP)
    game.run("limits = find('own').skipLimits")
    game.run("boat.watchJump()")
    assert game.eval("limits({ x = 0, y = 0, z = 0 })") == (0.02, 0.002)
    game.run("viewer.X = 4000 boat.watchJump()")
    move, angle, far = game.eval("limits({ x = 0, y = 0, z = 0 })")
    assert move == pytest.approx(0.0698, abs=1e-3) and angle == pytest.approx(0.002) and far is True
    game.run("viewer.X = 30000 boat.watchJump()")
    move, angle, far = game.eval("limits({ x = 0, y = 0, z = 0 })")
    assert move == pytest.approx(0.977, abs=1e-3) and angle == pytest.approx(0.028)
    # No pawn: nobody is known to be far.
    game.run("PAWN.valid = false boat.watchJump()")
    assert game.eval("limits({ x = 0, y = 0, z = 0 })") == (0.02, 0.002)


def test_a_boat_that_drifted_off_is_put_back_though_its_pose_is_the_same(game):
    game.run(SETUP)
    game.run("frame(0) frame(0)")
    assert _n(game, "place") == 1
    game.run("HULL.at = { X = 0, Y = 0, Z = -3 } frame(0)")
    assert _n(game, "place") == 2 and game.eval("HULL.at.Z") == 0


def test_the_hull_is_asked_for_once_a_frame(game):
    game.run(SETUP)
    game.run("frame(0)")
    game.run("n.sim = 0 frame(5)")
    assert _n(game, "sim") == 1
    game.run("n.sim = 0 frame(5)")
    assert _n(game, "sim") == 1


def test_an_anchor_is_held_on_a_skipped_frame(game):
    game.run(SETUP)
    game.run("frame(0) frame(0)")           # a still boat: every frame from here is skipped
    game.run("anchors() frame(0)")
    assert _n(game, "place") == 1
    assert game.eval("ANCHOR.simulating") is False
    assert _n(game, "anchorSet") == 1 and _n(game, "reset") == 1
    assert game.eval("find('anchorParts')[KEY][1].held") is True


def test_on_skipped_frames_only_the_cable_is_reset_every_frame(game):
    game.run(SETUP)
    game.run("anchors() frame(0)")
    finds, sets = _n(game, "find"), _n(game, "anchorSet")
    game.run("frame(0) frame(0) frame(0)")  # 48 ms, under ANCHOR_CHECK
    assert _n(game, "reset") == 4
    assert _n(game, "anchorSet") == sets
    assert _n(game, "find") == finds        # no path is looked up again
    game.run("for _ = 1, 4 do frame(0) end")    # past 0.1 s: under the spool again
    assert _n(game, "anchorSet") == sets + 1
    assert _n(game, "reset") == 8
    # The hull placed: the anchor goes with it on that frame.
    game.run("frame(50)")
    assert _n(game, "anchorSet") == sets + 2


def test_an_anchor_the_game_gave_physics_back_is_held_again_and_watched(game):
    game.run(SETUP)
    game.run("anchors() frame(0)")
    assert _n(game, "off") == 1
    game.run("ANCHOR.simulating = true for _ = 1, 8 do frame(0) end")   # 0.13 s
    assert game.eval("ANCHOR.simulating") is False and _n(game, "off") == 2
    # For ANCHOR_HOT s it is asked every frame: handed physics again, held on the next.
    game.run("ANCHOR.simulating = true frame(0)")
    assert game.eval("ANCHOR.simulating") is False and _n(game, "off") == 3


def test_an_anchor_that_is_gone_is_looked_for_again(game):
    game.run(SETUP)
    game.run("anchors() frame(0)")
    game.run("ANCHOR.valid = false for _ = 1, 8 do frame(0) end")
    assert game.eval("find('anchorParts')[KEY]") is None


def test_the_paths_are_looked_up_again_after_a_while(game):
    game.run(SETUP)
    game.run("anchors() frame(0)")
    # Another object under the same path (a module taken off and built again).
    game.run("NEW = { valid = true, IsValid = ANCHOR.IsValid, IsSimulatingPhysics = function() return false end,"
             " K2_SetWorldTransform = function() newSet = (newSet or 0) + 1 end } PATHS.A = NEW")
    game.run("for _ = 1, 130 do frame(0) end")      # 2.1 s, past ANCHOR_RESOLVE
    assert game.eval("newSet") >= 1


def test_a_module_anchor_is_followed_once_its_state_was_kept(game):
    game.run(SETUP)
    game.run("anchors() frame(0)")
    game.run("state.anchorMods = 'BP_Anchor_C_1=1' reads = 0")
    game.run("for _ = 1, 60 do frame(0) end")       # 0.96 s: not yet kept a second
    assert game.eval("drops") is None
    # Asked twice a second, for one worked by hand here, and ten times a second whether it is dropped.
    assert game.eval("reads") <= 13
    game.run("for _ = 1, 3 do frame(0) end")        # 0.992 s since the frame the list came on
    assert game.eval("drops") is None
    game.run("frame(0)")
    assert game.eval("drops") == 1                  # on the frame it has been kept 1 s
    game.run("for _ = 1, 120 do frame(0) end")      # 2 s more
    assert game.eval("drops") == 1
    # Asked for the command and so, not every frame.
    assert game.eval("reads") <= 9 + 26
    # An anchor that agrees with the sender is asked twice a second, not every frame.
    game.run("find('moduleHeld')[KEY].names['BP_Anchor_C_1'].cmdAt = nil reads = 0 for _ = 1, 120 do frame(0) end")
    assert 3 <= game.eval("reads") <= 10 + 26 and game.eval("drops") == 1
    # Up again at the sender: followed after a second, though the last command is recent
    # (the state changed: a new entry without the retry time).
    game.run("state.anchorMods = 'BP_Anchor_C_1=0' for _ = 1, 66 do frame(0) end")
    assert game.eval("lifts") == 1


def test_a_module_anchor_that_stays_wrong_is_tried_again_only_after_the_retry_time(game):
    game.run(SETUP)
    game.run("anchors() frame(0)")
    game.run("MODULE.VoyageAnchor.DropAnchor = function() drops = (drops or 0) + 1 end")   # winds, reads as up
    game.run("state.anchorMods = 'BP_Anchor_C_1=1' for _ = 1, 300 do frame(0) end")        # 4.8 s
    assert game.eval("drops") == 1
    game.run("clock = clock + 15 frame(0)")
    assert game.eval("drops") == 2


def test_what_the_own_pawn_is_is_kept_by_its_address(game):
    game.run(SETUP)
    game.run("driven = find('drivenKey')")
    game.run("for _ = 1, 20 do clock = clock + 0.03 assert(driven() == nil) end")
    assert _n(game, "isA") == 1
    game.run("clock = clock + 1 driven()")          # bounded in time: asked again after 1 s
    assert _n(game, "isA") == 2
    # Another pawn (the boat, at the helm) has another address: asked at once.
    game.run("PAWN.addr, PAWN.boat = 0x901, true")
    assert game.eval("(driven())") == "p/Game/World.Boat_7"
    game.run("for _ = 1, 10 do clock = clock + 0.03 driven() end")
    assert _n(game, "isA") == 3
    # A new world: nothing kept.
    game.run("boat.reset() find('drivenKey')()")
    assert _n(game, "isA") == 4


def test_the_gravity_check_asks_the_hull_alone_between_full_walks(game):
    game.run(SETUP)
    game.run("boat.ensureGravity(KEY, ACTOR, 'test', true)")
    walks = _n(game, "walk")
    assert walks >= 1
    game.run("for _ = 1, 5 do clock = clock + 1 boat.ensureGravity(KEY, ACTOR, 'test', true) end")
    assert _n(game, "walk") == walks and _n(game, "grav") >= 5
    # Off on the hull: everything is walked at once and it is turned on.
    game.run("HULL.gravity = false clock = clock + 1 boat.ensureGravity(KEY, ACTOR, 'test', true)")
    assert _n(game, "walk") == walks + 1 and game.eval("HULL.gravity") is True
    assert any("gravity was off" in l for l in map(str, [game.eval(f"logs[{i}]") for i in range(1, game.eval("#logs") + 1)]))
    # And a full walk every GRAVITY_FULL s whatever the hull says.
    game.run("clock = clock + 11 boat.ensureGravity(KEY, ACTOR, 'test', true)")
    assert _n(game, "walk") == walks + 2


def test_the_followed_hull_keeps_its_physics_unless_the_test_switch_is_on(game):
    # boat.followKinematic: for a test in the running game (user 2026-12-18,
    # passengers walk jerkily on a sailing boat). Off, nothing changes.
    game.run(SETUP)
    game.run('''
        sims = {}
        function HULL:SetSimulatePhysics(on) sims[#sims + 1] = on end
        function HULL:GetFullName() return "StaticMeshComponent Lvl.Barge.Hull" end
        PATHS["Lvl.Barge.Hull"] = HULL
    ''')
    game.run('frame(10) frame(20)')
    assert game.eval('#sims') == 0
    game.run('boat.followKinematic = true frame(30) frame(40)')
    assert list(game.eval('sims').values()) == [False]          # once, not every frame
    # Off again: the hull simulates again (as when a moored boat sails off).
    game.run('boat.followKinematic = false frame(50) frame(60)')
    assert list(game.eval('sims').values()) == [False, True]


def test_beyond_what_the_game_loads_a_pixel_is_the_limit(game):
    # 600 m off: the boat is there only because it is kept loaded
    # (own.keepLoaded), and was placed every frame at 2.7 ms (2027-01-02).
    game.run(SETUP)
    game.run("viewer = { X = 60000, Y = 0, Z = 0 } frame(0) frame(40)")
    assert _n(game, "place") == 1
    game.run("frame(60)")
    assert _n(game, "place") == 2
    # However far, never a step that counts as a jump (150 cm).
    game.run("viewer = { X = 3000000, Y = 0, Z = 0 } frame(61) frame(155)")
    assert _n(game, "place") == 2
    game.run("frame(161)")
    assert _n(game, "place") == 3
    assert game.eval('#logs == 0 or not table.concat(logs, "|"):find("jump of")') is True


def test_a_boat_another_game_moves_stays_loaded_at_any_distance(game):
    game.run(SETUP)
    game.run('''PC = { RuntimeGrid = "None", IsValid = function() return true end }
        function ACTOR:GetComponentByClass() return PC end
        own = find("own")
        own.keepLoaded(KEY, ACTOR, false)''')
    assert game.eval('PC.RuntimeGrid') == "None" and game.eval('#logs') == 0
    game.run('own.keepLoaded(KEY, ACTOR, true)')
    assert game.eval('PC.RuntimeGrid') == "Weather"
    # Said once; loaded again it is another actor with the game's own setting.
    game.run('PC.RuntimeGrid = "x" own.keepLoaded(KEY, ACTOR, true)')
    assert game.eval('PC.RuntimeGrid') == "x"
    game.run('own.loaded(KEY) own.keepLoaded(KEY, ACTOR, true)')
    assert game.eval('PC.RuntimeGrid') == "Weather"
    # This game moves it: loaded by distance again, as in singleplayer.
    game.run('own.keepLoaded(KEY, ACTOR, false)')
    assert game.eval('PC.RuntimeGrid') == "None"


def test_a_held_anchor_does_not_pull_the_boat_to_where_it_once_lay(game):
    """The winch pulls the hull to the anchor's place by its strength, and that place stays where the
    boat last lay at anchor: let go by this game for a moment, the boat went astern with up to 61 m/s."""
    game.run(SETUP)
    game.run("MODULE.AnchorStrength = 1000 MODULE.AnchorLockLocation = { X = 9, Y = 9, Z = 9 }")
    game.run("function ANCHOR:K2_GetComponentLocation() return { X = 1, Y = 2, Z = 3 } end anchors() frame(0)")
    assert game.eval("MODULE.AnchorStrength") == 0
    # A module built anew has its strength again: taken once more.
    game.run("MODULE.AnchorStrength = 1000 for _ = 1, 140 do frame(0) end")
    assert game.eval("MODULE.AnchorStrength") == 0
    # This game moves the boat now: its strength again, and the place where the anchor is.
    game.run("release = find('releaseAnchors') release(KEY)")
    assert game.eval("MODULE.AnchorStrength") == 1000
    assert [game.eval(f"MODULE.AnchorLockLocation.{k}") for k in "XYZ"] == [1, 2, 3]
    # The list was made anew in between (nothing in it counts as held): still given back.
    game.run("anchors() frame(0) anchors() release(KEY)")
    assert game.eval("MODULE.AnchorStrength") == 1000


DROPPED = """
    MODULE.AnchorStrength, MODULE.CurrentLength = 1000, 100
    MODULE.AnchorLockLocation = { X = 9, Y = 9, Z = 9 }
    aat = { X = 0, Y = 0, Z = -80 }
    function ANCHOR:K2_GetComponentLocation() return aat end
    function ANCHOR:SetPhysicsLinearVelocity() end
    function ANCHOR:SetPhysicsAngularVelocityInDegrees() end
    function SPOOL:K2_GetComponentLocation() return { X = 0, Y = 0, Z = 0 } end
    function SPOOL:K2_GetComponentToWorld() return { Translation = { X = 4, Y = 5, Z = 6 } } end
    anchors()
    part = function() return find('anchorParts')[KEY][1] end
    secs = function(s) for _ = 1, math.floor(s / 0.016) do frame(0) end end
    frame(0)
"""


def test_a_dropped_anchor_falls_and_lies_as_the_game_has_it(game):
    game.run(SETUP)
    game.run(DROPPED)
    assert game.eval("part().held") is True and game.eval("MODULE.AnchorStrength") == 0
    # Dropped: let go within a tenth of a second, and it falls (the game's drop finds it
    # without physics here).
    game.run("down = true secs(0.13)")
    assert game.eval("part().held") is None and game.eval("part().free") is True
    assert game.eval("ANCHOR.simulating") is True and game.eval("MODULE.AnchorSimulating") is True
    # From then on neither it nor its chain is touched, and its winch pulls nothing.
    game.run("aat = { X = 500, Y = 0, Z = -9000 } ANCHOR.simulating = false MODULE.CurrentLength = 9000"
             " sets, resets = n.anchorSet, n.reset secs(3)")
    assert _n(game, "anchorSet") == game.eval("sets") and _n(game, "reset") == game.eval("resets")
    assert game.eval("ANCHOR.simulating") is False and game.eval("MODULE.AnchorStrength") == 0
    # Wound up: by the game, and held under the spool when it is up.
    game.run("down = false ANCHOR.simulating = true MODULE.CurrentLength = 5000 secs(3)")
    assert game.eval("ANCHOR.simulating") is True and _n(game, "anchorSet") == game.eval("sets")
    game.run("MODULE.CurrentLength = 100 secs(0.13)")
    assert game.eval("part().held") is True and game.eval("part().free") is None
    assert game.eval("ANCHOR.simulating") is False and _n(game, "anchorSet") > game.eval("sets")


def test_who_takes_the_boat_over_at_anchor_finds_the_anchor_where_it_lies(game):
    game.run(SETUP)
    game.run(DROPPED)
    game.run("down = true secs(0.13) aat = { X = 500, Y = 0, Z = -9000 } ANCHOR.simulating = false"
             " sets = n.anchorSet find('releaseAnchors')(KEY)")
    assert _n(game, "anchorSet") == game.eval("sets") and game.eval("ANCHOR.simulating") is False
    assert game.eval("MODULE.AnchorStrength") == 1000
    # The hull is held where the winch is now.
    assert [game.eval(f"MODULE.AnchorLockLocation.{k}") for k in "XYZ"] == [4, 5, 6]
    # The other game takes it back: not under the spool either.
    game.run("secs(1)")
    assert _n(game, "anchorSet") == game.eval("sets") and game.eval("MODULE.AnchorStrength") == 0


def test_a_dropped_anchor_that_hangs_beside_its_winch_or_lies_far_off_is_dropped_anew(game):
    game.run(SETUP)
    game.run(DROPPED)
    game.run("down = true secs(0.13) ANCHOR.simulating = false MODULE.AnchorSimulating = false secs(1.1)")
    assert game.eval("ANCHOR.simulating") is True and game.eval("MODULE.AnchorSimulating") is True
    # The boat was put elsewhere: 400 m to the side.
    game.run("aat = { X = 40000, Y = 0, Z = -9000 } ANCHOR.simulating = false sets = n.anchorSet"
             " secs(1.1)")
    assert _n(game, "anchorSet") == game.eval("sets") + 1 and game.eval("ANCHOR.simulating") is True


def test_an_anchor_that_never_comes_up_is_held_after_a_while(game):
    game.run(SETUP)
    game.run(DROPPED)
    game.run("down = true secs(0.13) aat = { X = 0, Y = 0, Z = -9000 } down, MODULE.CurrentLength = false, 5000 secs(30)")
    assert game.eval("part().free") is True
    game.run("secs(31)")
    assert game.eval("part().held") is True


def test_an_anchor_that_follows_the_other_game_is_no_players_hand(game):
    """Two copies 2027-01-02: the module anchors were let fall as the host said, the boat's own flag went
    with them, and that was told to the host as anchors dropped by hand."""
    game.run(SETUP)
    game.run("anchors() frame(0)")
    game.run("state.anchorMods = 'BP_Anchor_C_1=0' for _ = 1, 70 do frame(0) end")
    assert game.eval("find('anchorHeld')[KEY].agreed") is True
    game.run("state.anchorMods = 'BP_Anchor_C_1=1' for _ = 1, 400 do if (drops or 0) > 0 then break end frame(0) end")
    assert game.eval("drops") == 1 and game.eval("find('anchorHeld')[KEY].agreed") is None


SAIL = '''
hull = { v = { X = 0, Y = 0, Z = 0 }, put = 0 }
function HULL:K2_SetWorldLocationAndRotation(l, r) self.at, self.rot = l, r hull.put = hull.put + 1 end
function HULL:SetPhysicsLinearVelocity(v) hull.v = v end
function HULL:SetPhysicsAngularVelocityInDegrees() end
function HULL:GetCenterOfMass() return { X = self.at.X, Y = self.at.Y, Z = self.at.Z } end
function HULL:SetSimulatePhysics(on) hull.off = not on end
function HULL:IsSimulatingPhysics() return not hull.off end
function HULL:GetFullName() return "FastScene Lvl.Hull" end
PATHS["Lvl.Hull"] = HULL
HULL.at, HULL.rot, state.buf = { X = 0, Y = 0, Z = 0 }, { Pitch = 0, Yaw = 0, Roll = 0 }, {}
local function up(f, name) for i = 1, 80 do local k, v = debug.getupvalue(f, i) if k == name then return v end if not k then return end end end
FCT, OWN = up(follow, "FC"), up(follow, "own")
t0, ahead, frames, moves = clock, 0, 0, 0
-- secs of a boat under way at 50 km/h, this game's player OFF cm beside it; mine: this game moves it meanwhile.
function sail(secs, mine)
    for _ = 1, secs * 60 do
        frames = frames + 1
        clock = clock + 1 / 60
        while t0 + ahead <= clock - 0.05 do
            if not mine then
                require("rt").heard(2, t0 + ahead, clock)
                require("rt").keep(state.buf, { st = t0 + ahead, x = ahead * 1400, y = 0, z = 0, pitch = 0, yaw = 0, roll = 0 }, 30)
                state.v = { X = 1400, Y = 0, Z = 0, W = 0 }
            end
            ahead = ahead + 0.05
        end
        if mine then
            state.buf, HULL.at = {}, { X = HULL.at.X + 1400 / 60, Y = 0, Z = 0 }
        elseif #state.buf > 0 then
            OWN.frameNo, FCT.dt, OWN.lastPawn.l = frames, 1 / 60, { X = HULL.at.X, Y = OFF, Z = 0 }
            local put = hull.put
            follow(KEY, ACTOR, state)
            local driven = OWN.driven and OWN.driven[KEY] ~= nil
            if driven then HULL.at = { X = HULL.at.X + hull.v.X / 60, Y = 0, Z = 0 } end
            if driven or hull.put > put then moves = moves + 1 end
        end
    end
end
function off() return (clock - t0) * 1400 - HULL.at.X end
'''


def test_from_afar_a_followed_boat_is_moved_now_and_then_only(game):
    """Every move of a hull with 480 parts costs milliseconds; 600 m off nobody stands on it."""
    lua = game.lua
    lua.execute(SETUP + SAIL + "OFF = 10000 sail(3) moves = 0 sail(5) NEAR = moves OFF = 60000 sail(1) moves = 0 sail(5)")
    assert lua.eval("NEAR") == 300 and lua.eval("moves") < 150
    assert lua.eval("off()") < 600


def test_followed_again_after_a_short_change_of_mover_it_is_not_set_back(game):
    """It was put where it had been followed last: 28 m astern after two seconds."""
    lua = game.lua
    lua.execute(SETUP + SAIL + """OFF = 1000 sail(3) LAG = off()
        local function find(name) for _, f in pairs(boat) do if type(f) == "function" then local v = up and up(f, name) if v then return v end end end end
        function up(f, name) for i = 1, 120 do local k, v = debug.getupvalue(f, i) if k == name then return v end if not k then return end end end
        up(OWN.takeNow, "take")(KEY) sail(2, true) WORST = 0
        for _ = 1, 60 do sail(1 / 60) WORST = math.max(WORST, off()) end""")
    assert lua.eval("WORST") < lua.eval("LAG") + 150
