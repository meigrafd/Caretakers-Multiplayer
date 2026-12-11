"""The host opened the pause menu on a boat a guest steered: carried only while it
stood still, the character fell behind after 3 frames and was in the sea when the
menu closed (user 2026-12-10). It is now pinned where it stood on the boat."""

SETUP = '''
local kml = {
    MakeTransform = function(_, l) return l end,
    InverseTransformLocation = function(_, t, p) return { X = p.X - t.X, Y = p.Y - t.Y, Z = p.Z - t.Z } end,
    TransformLocation = function(_, t, p) return { X = p.X + t.X, Y = p.Y + t.Y, Z = p.Z + t.Z } end,
}
package.preload.UEHelpers = function() return { GetKismetMathLibrary = function() return kml end } end
function LoopInGameThreadWithDelay() end
clock = 100
logs = {}
menu = true
package.loaded.pausemenu = { isOpen = function() return menu end }
boatPos = { X = 1000, Y = 0, Z = 0 }
local boatActor = { K2_GetActorLocation = function() return boatPos end,
    K2_GetActorRotation = function() return { Pitch = 0, Yaw = 0, Roll = 0 } end }
pos = { X = 1100, Y = 50, Z = 300 }
pawn = { K2_GetActorLocation = function() return pos end,
    K2_SetActorLocation = function(_, l) pos = { X = l.X, Y = l.Y, Z = l.Z } end }
boat = require("boat")
boat.reset()
boat.init({ HOST = 1 }, function(fmt, ...) logs[#logs + 1] = string.format(fmt, ...) end,
    function() return { Pawn = pawn } end, function() return clock end, true)
boat.find = function() return boatActor end
local c = boat.carryState()
c.key, c.loc, c.rot = "b", { X = 1000, Y = 0, Z = 0 }, { Pitch = 0, Yaw = 0, Roll = 0 }
'''


def test_the_character_stays_on_its_spot_while_the_boat_sails_on(game):
    game.run(SETUP)
    # The menu opens while the character still walks along: it drifts 30 cm behind.
    game.run("pos = { X = 1070, Y = 50, Z = 300 } assert(boat.carryPaused(pawn, 1))")
    for x in (1500, 2000, 2500):
        game.run(f"boatPos = {{ X = {x}, Y = 0, Z = 0 }} pos = {{ X = pos.X - 3, Y = pos.Y, Z = pos.Z }}")
        # Falling (the floor moved away) does not end the pin.
        assert game.eval("boat.carryPaused(pawn, 3)")
        assert game.eval("pos.X") == x + 70 and game.eval("pos.Y") == 50
    game.run("menu = false")
    assert not game.eval("boat.carryPaused(pawn, 1)")
    assert game.eval("boat.carryState().pin") is None


def test_the_pinned_character_does_not_stop_the_boat(game):
    """Pinned a frame behind the hull, its capsule stood in the boat's way and the
    boat stopped at full throttle whenever the host opened the menu (user
    2026-12-10): no collision while pinned, back when the menu closes."""
    game.run(SETUP + """
coll = true
function pawn:IsValid() return true end
function pawn:SetActorEnableCollision(on) coll = on end
""")
    game.run("assert(boat.carryPaused(pawn, 1))")
    assert game.eval("coll") is False
    game.run("boatPos = { X = 1500, Y = 0, Z = 0 } assert(boat.carryPaused(pawn, 1))")
    assert game.eval("coll") is False
    game.run("menu = false")
    assert not game.eval("boat.carryPaused(pawn, 1)")
    assert game.eval("coll") is True
