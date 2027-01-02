"""jumphand.lua: what a player holds while jumping on a boat under way goes along with the boat. The
game's hand brakes it towards the character's own speed, which has none of the boat's in the air: at
50 km/h it hung 1.4 m astern of the hand, and thrown to the bow it came back at the thrower."""
import pytest

SETUP = r'''
T, SPEED = 100, 1400
FName = function(s) return s end
require("log").sink = function() end
local addr = 0
function obj(t) addr = addr + 8 local a = addr t.ok = true function t:IsValid() return self.ok end function t:GetAddress() return a end return t end
package.loaded.native = setmetatable({ hold = function(o) return { o = o } end,
    held = function(k) return k and k.o and k.o.ok and k.o or nil end, unhold = function(k) k.o = nil end },
    { __index = package.loaded.native })
HULL = obj({ GetPhysicsLinearVelocityAtPoint = function() return { X = SPEED, Y = 0, Z = 0 } end })
HELD = obj({ v = { X = 1500, Y = 0, Z = 0 }, at = { X = 100, Y = 0, Z = 60 }, sets = 0, puts = 0 })
function HELD:IsSimulatingPhysics() return true end
function HELD:GetPhysicsLinearVelocity() return self.v end
function HELD:SetPhysicsLinearVelocity(v) self.v = v self.sets = self.sets + 1 end
function HELD:K2_GetComponentLocation() return self.at end
function HELD:K2_SetWorldLocation(l) self.at = l self.puts = self.puts + 1 end
function HELD:GetOwner() return { IsA = function(_, c) return CABLE and c == CLS.ModulesConnectCable or DOOR and c == CLS.VoyageDoorActor or false end } end
function HELD:GetAttachParent() return nil end
THING, WAITED = HELD, nil
GRAB = obj({ GrabbedComponent = { Get = function() return HELD end } })
CLS = {} StaticFindObject = function(p) local n = p:match("[^.]+$") CLS[n] = CLS[n] or obj({}) return CLS[n] end
PAWN = obj({ x = 0, z = 0, CharacterMovement = { Velocity = { X = 100, Y = 0, Z = 0 } }, BasedMovement = { MovementBase = HULL } })
function PAWN:GetComponentByClass() return GRAB end
function PAWN:K2_GetActorLocation() return { X = self.x, Y = 0, Z = self.z } end
-- A view straight ahead: what is before the eyes stays there as they are carried along.
PC = { Pawn = PAWN, GetControlRotation = function() return { Yaw = 0 } end,
    PlayerCameraManager = { GetCameraLocation = function() return { X = PAWN.x, Y = 0, Z = 70 + PAWN.z } end } }
ON = "id1"
local function same(_, v) return { X = v.X, Y = v.Y, Z = v.Z } end
jumphand = require("jumphand")
jumphand.init(function() return PC end, function() return T end,
    { deckKey = function() return ON end, poseNow = function() return obj({}), {} end, body = function() return HULL end },
    { letGoing = function() return WAITED end, kml = function() return { LessLess_VectorRotator = same, GreaterGreater_VectorRotator = same } end })
local function on() T = T + 1 / 60 PAWN.x = PAWN.x + SPEED / 60 jumphand.frame() end
-- On deck the game's own hand takes it along.
function deck(n) PAWN.BasedMovement.MovementBase = HULL for _ = 1, n do THING.at.X = THING.at.X + SPEED / 60 on() end end
function jump(n) PAWN.BasedMovement.MovementBase = nil for _ = 1, n do PAWN.z = PAWN.z + 5 on() end end
'''


@pytest.fixture
def g(game):
    game.run(SETUP)
    return game


def test_on_deck_the_games_own_hand_is_left_alone(g):
    g.run("deck(10)")
    assert g.eval("HELD.puts") == 0 and g.eval("HELD.sets") == 0


def test_in_a_jump_it_stays_before_the_hand_with_the_players_own_speed(g):
    g.run("deck(5) OFF = HELD.at.X - PAWN.x jump(10)")
    assert g.eval("HELD.puts") == 10
    assert abs(g.eval("HELD.at.X - PAWN.x - OFF")) < 0.01 and g.eval("HELD.at.Z") == 60 + 50
    assert g.eval("HELD.v.X") == 100
    g.run("deck(1)")                                     # on deck again: the boat's speed with it
    assert g.eval("HELD.v.X") == 1500 and g.eval("jumphand.air()") is None


@pytest.mark.parametrize("told", [True, False])
def test_what_leaves_the_hand_in_a_jump_gets_the_boats_speed_once(g, told):
    g.run("deck(5) jump(5)")
    g.run("HELD.v = { X = 100 - 900, Y = 0, Z = 200 } HELD = nil " + ("WAITED = THING" if told else ""))     # thrown aft by the game
    g.run("jump(3)")
    assert g.eval("THING.v.X") == 600 and g.eval("THING.v.Z") == 200          # 800 aft over the deck
    n = g.eval("THING.sets")
    g.run("jump(5)")
    assert g.eval("THING.sets") == n


@pytest.mark.parametrize("what", ["CABLE = true", "DOOR = true", "HELD.KinematicBonesUpdateType = 1", "SPEED = 5"])
def test_a_cables_end_a_door_a_body_and_a_boat_at_rest_are_left_to_the_game(g, what):
    g.run(what + " deck(5) jump(5)")
    assert g.eval("THING.puts") == 0


def test_caught_in_the_air_or_overboard_nothing_is_done(g):
    g.run("jump(5)")                                     # never seen before the hand on deck
    assert g.eval("THING.puts") == 0
    g.run("deck(2) ON = nil jump(5)")
    assert g.eval("THING.puts") == 0


def test_a_new_world_forgets_it(g):
    g.run("deck(2) jump(2) jumphand.reset()")
    assert g.eval("jumphand.air()") is None


def test_just_taken_off_it_gets_the_boats_speed_and_never_twice(g):
    """An engine's cylinder pulled out at 50 km/h stayed 400 m behind."""
    g.run("HELD.v = { X = 0, Y = 0, Z = 0 } deck(1)")
    assert g.eval("HELD.v.X") == 1400
    g.run("HELD.v = { X = 800, Y = 0, Z = 0 } deck(1) HELD.v = { X = 300, Y = 0, Z = 0 } deck(60)")     # it had it: what it loses now is the game's
    assert g.eval("HELD.v.X") == 300
