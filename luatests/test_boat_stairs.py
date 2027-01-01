"""boat.lua: on the stairs of a boat another player drives the hull's physics are
off and the mod carries the character with the boat; with them on he was pushed
down the stairs each frame (user 2026-12-18; found and measured by Bemno)."""
from test_boat_camera_step import SETUP

STAIRS = SETUP + '''
boat.init({ HOST = 1 }, function() end, function() return { Pawn = pawn } end, function() return CLOCK end, false)
seen = {} hulls = up(boat.carryOnStairs, "hulls")
CLOCK, SLOPE, FOUND, AHEAD = 100, 1, false, 1
placed, looks = nil, 0
ME = { X = 0, Y = 0, Z = 200 }
pawn.K2_GetActorLocation = function() return ME end
pawn.K2_SetActorLocation = function(_, l) ME = { X = l.X, Y = l.Y, Z = l.Z } placed = l.X end
pawn.K2_GetActorRotation = function() return { Pitch = 0, Yaw = 0, Roll = 0 } end
pawn.CapsuleComponent = { GetScaledCapsuleHalfHeight = function() return 90 end }
cm.CurrentFloor = { HitResult = { ImpactNormal = setmetatable({}, { __index = function() return SLOPE end }) } }
cm.GetCurrentAcceleration = function() return { X = WALK or 0, Y = 0, Z = 0 } end
cm.OldBaseLocation, cm.OldBaseQuat = { X = 0, Y = 0, Z = 0 }, { X = 0, Y = 0, Z = 0, W = 1 }
pawn.BasedMovement = { MovementBase = { K2_GetComponentToWorld = function()
    return { Translation = { X = at, Y = 0, Z = 0 }, Rotation = { X = 0, Y = 0, Z = 0, W = 1 }, Scale3D = { X = 1, Y = 1, Z = 1 } } end } }
KML.TransformLocation = function(_, a, r) local l = a.Translation return { X = l.X + r.X, Y = l.Y + r.Y, Z = l.Z + r.Z } end
KML.InverseTransformLocation = function(_, a, p) local l = a.Translation return { X = p.X - l.X, Y = p.Y - l.Y, Z = p.Z - l.Z } end
StaticFindObject = function() return { LineTraceSingle = function(_, _, _, _, _, _, _, _, hit)
    looks = looks + 1 hit.ImpactNormal = { Z = AHEAD } return true end } end
PEER = true
boat.peerControls = function() return PEER end
remote.id1 = { v = { X = 1000, Y = 0, Z = 0, W = 0 }, t = 100 }
function step(x) placed = nil CLOCK = CLOCK + 0.02 frame(x) return placed end
'''


def test_on_the_stairs_he_goes_with_the_boat_once_its_hull_is_off(game):
    game.run(STAIRS + "SLOPE = 0.8")
    assert game.eval("step(20)") is None and game.eval("boat.riding('id1')")     # follow() now takes the physics off
    game.run("hulls.id1 = 'Hull' cm.OldBaseLocation = { X = 20, Y = 0, Z = 0 }")
    assert game.eval("step(40)") == 20                                           # the boat's step, not its place
    assert game.eval("cm.OldBaseLocation.X") == 40                               # told to the engine as done
    game.run("SLOPE = 1")
    assert game.eval("step(60)") == 40                                           # still for a second
    game.run("CLOCK = CLOCK + 1")
    assert game.eval("step(80)") is None and not game.eval("boat.riding('id1')")


def test_a_jump_of_the_boat_is_the_engines_matter(game):
    game.run(STAIRS + "SLOPE = 0.8 hulls.id1 = 'Hull'")
    assert game.eval("step(5000)") is None


def test_stairs_ahead_of_a_slow_walker_count_too_but_are_looked_for_seldom(game):
    game.run(STAIRS + "AHEAD = 0.8 step(20)")
    assert not game.eval("boat.riding('id1')") and game.eval("looks") == 0       # he stands
    game.run("WALK = 500 for i = 1, 10 do step(20) end")
    assert game.eval("boat.riding('id1')") and 1 <= game.eval("looks") <= 3


def test_not_on_a_slow_boat_nor_on_the_own_one(game):
    game.run(STAIRS + "SLOPE = 0.8 remote.id1.v.X = 50 step(20)")
    assert not game.eval("boat.riding('id1')")
    game.run("remote.id1.v.X = 1000 step(20)")
    assert game.eval("boat.riding('id1')")
    game.run("PEER = false step(20)")
    assert not game.eval("boat.riding('id1')")
