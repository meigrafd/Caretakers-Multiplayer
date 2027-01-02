"""On a boat this game follows the deck is placed before the camera goes along: a
name drawn for the new place jumped by up to 31 cm a frame at a guest (measured
2027-01-01). boat.asCameraSees takes the deck's step of this frame off again."""
import pytest

SETUP = """
local function t(l) return { l = l } end
KML = { MakeTransform = function(_, l) return t(l) end,
    TransformLocation = function(_, a, r) return { X = a.l.X + r.X, Y = a.l.Y + r.Y, Z = a.l.Z + r.Z } end,
    InverseTransformLocation = function(_, a, p) return { X = p.X - a.l.X, Y = p.Y - a.l.Y, Z = p.Z - a.l.Z } end }
package.preload.UEHelpers = function() return { GetKismetMathLibrary = function() return KML end } end
function LoopInGameThreadWithDelay() end
at, MODE = 0, 1
B = { K2_GetActorLocation = function() return { X = at, Y = 0, Z = 0 } end, K2_GetActorRotation = function() return {} end,
    IsValid = function() return true end }
cm = { IsValid = function() return true end }
pawn = { IsValid = function() return true end, CharacterMovement = cm, GetAddress = function() return 7 end,
    K2_GetActorLocation = function() return { X = at, Y = 0, Z = 200 } end, K2_SetActorLocation = function() end }
boat = require("boat")
boat.reset()
boat.init({ HOST = 1 }, function() end, function() return { Pawn = pawn } end, function() return 100 end, false)
local seen = {}
local function up(fn, name, set)
    if seen[fn] then return end
    seen[fn] = true
    for i = 1, 255 do
        local n, v = debug.getupvalue(fn, i)
        if not n then return end
        if n == name then if set ~= nil then debug.setupvalue(fn, i, set) end return v end
        if type(v) == "function" and debug.getinfo(v, "S").source == debug.getinfo(boat.arm, "S").source then
            local r = up(v, name, set)
            if r ~= nil then return r end
        end
    end
end
carry = up(boat.arm, "carryAirborne")
seen = {} up(carry, "boatUnder", function() return ON and B or nil, ON and "id1" or nil end)
seen = {} up(carry, "setImpart", function() end)
seen = {} remote = up(carry, "remote")
boat.isBoat = function() return false end
ON = true
function frame(x) at = x cm.MovementMode = MODE carry() end
function seenX() return boat.asCameraSees({ X = 1000, Y = 5, Z = 9 }).X end
"""


def test_the_step_of_a_followed_deck_is_taken_off(game):
    game.run(SETUP + "remote.id1 = {} frame(0) first = seenX() frame(30) second = seenX() frame(30)")
    assert game.eval("first") == 1000 and game.eval("second") == 970
    assert game.eval("seenX()") == 1000             # lies still


@pytest.mark.parametrize("change", ["remote.id1 = nil", "ON = false"])
def test_not_on_the_own_boat_nor_ashore(game, change):
    game.run(SETUP + "remote.id1 = {} frame(0) " + change + " frame(30)")
    assert game.eval("seenX()") == 1000


def test_the_speed_of_a_followed_boat_is_what_its_owner_sent(game):
    """Its hull is stilled every frame, the engine says 0."""
    game.run(SETUP + """
        B.GetVelocity = function() return { X = 1, Y = 2, Z = 3 } end
        B.GetComponentByClass = function() return { IsValid = function() return true end, PersistentUniqueId = 1 } end
        StaticFindObject = function() end
        remote.id1 = { v = { X = 1200, Y = 0, Z = 5, W = 9 }, t = 99.5 }
        followed = boat.speedOf(B).X
        remote.id1.t = 90 old = boat.speedOf(B).X       -- nothing heard any more
        remote.id1 = nil own = boat.speedOf(B).X
    """)
    assert (game.eval("followed"), game.eval("old"), game.eval("own")) == (1200, 1, 1)


LAYING = SETUP + """
CAM = { X = 0, Y = 0, Z = 250 }
ITEM = { IsValid = function() return true end }
pawn.LocationFabricatorPlacementComponent = { CurrentItem = ITEM }
seen = {} localPCof = up(carry, "localPC")
seen = {} up(carry, "localPC", function() return { Pawn = pawn,
    PlayerCameraManager = { CameraCachePrivate = { POV = { Location = CAM } } } } end)
seen = {} own = up(carry, "own")
remote.id1 = {}
function step(x) frame(x) own.aimAlong(pawn) end
"""


def test_while_something_is_placed_the_camera_goes_with_the_deck(game):
    """The game aims from the last frame's camera at the deck placed just now: a cable
    laid under way jumped about (user 2027-01-02)."""
    game.run(LAYING + "step(0) step(30) moved = CAM.X step(30)")
    assert game.eval("moved") == 30 and game.eval("CAM.X") == 30
    assert game.eval("CAM.Z") == 250


@pytest.mark.parametrize("change", ["remote.id1 = nil", "ON = false", "pawn.LocationFabricatorPlacementComponent.CurrentItem = nil"])
def test_the_camera_is_left_alone_otherwise(game, change):
    game.run(LAYING + "step(0) " + change + " step(30)")
    assert game.eval("CAM.X") == 0
