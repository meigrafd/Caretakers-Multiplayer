"""A fastened cable on the roof glitched all through a trip (user 2026-12-10):
its shape went in world points, written where the sender's hull had been. On
the boat the points go relative to the hull and come back on the receiver's."""
from test_power_gate import SETUP

BOATS = r'''
KMLO = {
    InverseTransformLocation = function(_, t, p) return { X = p.X - t.X, Y = p.Y - t.Y, Z = p.Z - t.Z } end,
    TransformLocation = function(_, t, p) return { X = p.X + t.X, Y = p.Y + t.Y, Z = p.Z + t.Z } end,
}
objects["/Script/Engine.Default__KismetMathLibrary"] = KMLO
hull = { X = 1000, Y = 0, Z = 0 }
boatObj = { GetTransform = function() return hull end }
package.loaded.boat.list = function() return { boatObj } end
fakeProps.boatAt = function() return boatObj end
cab = { SphereA = { K2_GetComponentLocation = function() return { X = 1000, Y = 0, Z = 0 } end } }
'''


def test_points_on_the_boat_are_sent_relative_and_put_on_this_hull(game):
    game.run(SETUP + BOATS)
    pts = "{ { X = 1010, Y = 0, Z = 5 }, { X = 1100, Y = 0, Z = 5 } }"
    game.run("rel = power.NP.toBoat(cab, %s)" % pts)
    # In no socket, so it counts as on the boat it lies on.
    assert game.eval("rel.onBoat") is True and game.eval("rel[1].X") == 10
    game.run("fakeProps.ON, fakeProps.boatAt = fakeProps.boatAt, function() return nil end")
    assert game.eval("power.NP.toBoat(cab, %s).onBoat" % pts) is None
    game.run("fakeProps.boatAt = fakeProps.ON")
    game.run("rel = { onBoat = true, { X = 10, Y = 0, Z = 5 }, { X = 100, Y = 0, Z = 5 } }")
    game.run("hull = { X = 5000, Y = 0, Z = 0 }")
    game.run("w = power.NP.fromBoat(cab, rel)")
    assert game.eval("w[1].X") == 5010 and game.eval("w[2].X") == 5100
    # World points pass through.
    assert game.eval("power.NP.fromBoat(cab, { { X = 1, Y = 2, Z = 3 } })[1].X") == 1


TAKEN = r'''
quay = addActor("/Game/L.L:PersistentLevel.Quay_UAID_1", 0)
qs = addSocket(quay, "VoyageModuleSocketView")
gen = addActor("/Game/L.L:PersistentLevel.Gen_UAID_2", 0)
gs = addSocket(gen, "VoyageModuleSocketView")
mine = addCable("own", 41, qs, gs)
function mine:IsActorBeingDestroyed() return false end
'''


def test_no_copy_goes_into_a_socket_another_cable_holds_here(game):
    """Host and guest moored with the same boat socket within a second: the
    guest's line was copied into the quay socket beside the host's own."""
    game.run(SETUP + TAKEN)
    held = game.eval('power.NP.heldElsewhere("ig3x1_99", "p/Game/L.L:PersistentLevel.Quay_UAID_1#VoyageModuleSocketView", "-")')
    assert held is not None and held != "ig3x1_99"
    assert game.eval('power.NP.heldElsewhere("ig3x1_99", "pSomewhere#Else", "-")') is None
    # Only mooring lines: a distributor's input takes many cables, and refused
    # copies of a guest's wind turbine cables carried no power (user 2026-12-10).
    q = '"p/Game/L.L:PersistentLevel.Quay_UAID_1#VoyageModuleSocketView", "-"'
    assert game.eval('power.NP.busyFor("ig3x1_99", "/Game/B/BP_ModuleCable_Electric.BP_ModuleCable_Electric_C", %s)' % q) is None
    assert game.eval('power.NP.busyFor("ig3x1_99", "/Game/B/BP_ModuleCable_Mooring.BP_ModuleCable_Mooring_C", %s)' % q) is not None


def test_a_followed_end_is_never_further_than_a_player_carries_it(game):
    """Ends taken for held stretched from a station to the boat at sea (user
    2026-12-10); past FOLLOW_MAX the end stops following the puppet."""
    game.run(SETUP)
    assert game.eval("power.NP.tooFar({ X = 0, Y = 0, Z = 0 }, { X = 3000, Y = 0, Z = 0 })") is False
    assert game.eval("power.NP.tooFar({ X = 0, Y = 0, Z = 0 }, { X = power.NP.FOLLOW_MAX + 1, Y = 0, Z = 0 })") is True
    # Proximity counts as held only after the first seconds in the world.
    assert game.eval("power.NP.HELD_AFTER") >= 10
