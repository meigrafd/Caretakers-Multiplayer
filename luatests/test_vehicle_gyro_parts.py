"""vehicles.lua, the gyrocopter's controls (user 2026-12-14): the driver's tilted
rotor and turned wheel were seen still by the others. The driver sends each
control part's relative rotation (field 12 of veh), the copies set them."""

from test_vehicle_owner import SETUP

PARTS = '''
gyroCls = { IsValid = function() return true end }
objects["/Script/Voyage.VoyageVehicleGyroCopter"] = gyroCls
local isA = gyro.IsA
function gyro:IsA(c) return c == gyroCls or isA(self, c) end
function part(p, y, r)
    local c = { RelativeRotation = { Pitch = p, Yaw = y, Roll = r } }
    function c:IsValid() return true end
    function c:K2_SetRelativeRotation(rot) self.set = rot end
    return c
end
gyro.TiltControlComp = part(0, 0, -12.5)
gyro.PropellerRotatorComp = part(3, 0, 0)
gyro.SteeringWheelComp = part(0, 20, 0)
-- SteeringComp missing
partsText = upval(upval(vehicles.sendOwned, "send"), "partsText")
placeParts = upval(vehicles.frame, "placeParts")
'''


def _start(game):
    game.run(SETUP)
    game.run('start(1, true)')
    game.run(PARTS)


def test_the_parts_are_read_from_a_gyro(game):
    _start(game)
    # PropellerMesh and BackPropellerMesh appended (missing on this mock).
    assert game.eval('partsText("v9", gyro)') == "0.0:0.0:-12.5,3.0:0.0:0.0,-,0.0:20.0:0.0,-,-"


def test_another_vehicle_sends_no_parts(game):
    _start(game)
    game.run('gyro.IsA = function() return false end')
    assert game.eval('partsText("v9", gyro)') == ""


def test_the_field_is_parsed(game):
    _start(game)
    game.run('c = vehicles.parseParts("0.0:0.0:-12.5,3.0:0.0:0.0,-,0.0:20.0:0.0")')
    assert game.eval('c[1][3]') == -12.5 and game.eval('c[2][1]') == 3.0
    assert game.eval('c[3]') is None and game.eval('c[4][2]') == 20.0
    assert game.eval('vehicles.parseParts("")') is None and game.eval('vehicles.parseParts(nil)') is None


def test_the_copy_sets_its_parts_between_two_lines(game):
    _start(game)
    game.run('c0 = vehicles.parseParts("0:0:0,0:0:0,-,0:0:0") c1 = vehicles.parseParts("0:0:-10,4:0:0,-,0:20:0")')
    game.run('placeParts(gyro, c0, c1, 0.5)')
    assert game.eval('gyro.TiltControlComp.set.Roll') == -5
    assert game.eval('gyro.PropellerRotatorComp.set.Pitch') == 2
    assert game.eval('gyro.SteeringWheelComp.set.Yaw') == 10


def test_a_veh_line_keeps_the_parts(game):
    _start(game)
    game.run('vehicles.handle({ "veh", "1", "v9", "1", "0", "0", "0", "0", "0", "1", "100.000", "0:0:-10,-,-,-", from = 2 })')
    assert game.eval('upval(vehicles.handle, "remote")["v9"].buf[1].c[1][3]') == -10


FREE = '''
gyro.PropellerRotatorComp.K2_GetComponentLocation = function() return { X = 10, Y = 20, Z = 300 } end
gyro.PropellerRotatorComp.GetAttachParent = function() return { IsValid = function() return true end } end
blades = part(0, 0, 0)
blades.GetAttachParent = function() return nil end
function blades:K2_SetWorldLocationAndRotation(l, r) self.at, self.rot = l, r end
function blades:SetSimulatePhysics(on) self.sim = on end
function blades:WakeAllRigidBodies() self.woken = true end
gyro.PropellerMesh = blades
'''


def test_the_free_rotor_blades_go_with_the_rotor_head(game):
    """User 2026-12-18: the blades (a body of their own, held by a physics
    constraint only) stayed on deck while the copy flew off with the driver."""
    _start(game)
    game.run(FREE)
    game.run('c1 = vehicles.parseParts("0:0:0,0:0:0,-,0:0:0,5:90:0") placeParts(gyro, c1, c1, 1)')
    assert game.eval('blades.at.Z') == 300 and game.eval('blades.at.X') == 10
    assert game.eval('blades.rot.Yaw') == 90
    assert game.eval('blades.set') is None          # not as a relative rotation


def test_the_free_blades_have_no_physics_while_followed(game):
    _start(game)
    game.run(FREE)
    game.run('vehicles.freePartsPhysics(gyro, false)')
    assert game.eval('blades.sim') is False
    game.run('vehicles.freePartsPhysics(gyro, true)')
    assert game.eval('blades.sim') is True and game.eval('blades.woken') is True
