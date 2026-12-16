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
