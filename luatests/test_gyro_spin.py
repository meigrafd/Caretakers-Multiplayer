"""vehicles.lua, the gyro's rotor (user 2026-12-14): the others saw the hull
tilt but not the rotor disc, and the rotor turned wrongly. The driver's game
measures each spinning part's turn between two following frames and sends axis
and rate (field 13 of veh; field 14 stays empty); the copies turn the
part themselves every frame and take only the swing (tilt) from the samples."""
import math

import pytest

from test_vehicle_owner import SETUP
from test_vehicle_gyro_parts import PARTS

# Sent lines as net.send got them: [1] kind, [2] key, ... [11] parts, [12]
# spins, [13] rotor state (a received line has its seq at [2]: one later).
CAPTURE = '''
lines = {}
fakeNet.send = function(...) lines[#lines + 1] = { ... } end
fakeNet.sendSure = fakeNet.send
gyro.PropellerVelocity = 0
gyro.CommandedTilt = { Pitch = 0, Yaw = 0, Roll = 0 }
'''


def _start(game, me=1, host=True):
    game.run(SETUP)
    game.run(f'start({me}, {"true" if host else "false"})')
    game.run(PARTS)
    game.run(CAPTURE)


def _rot(game, expr):
    p, y, r = game.eval(f'(function() local p, y, r = {expr} return {{ p, y, r }} end)()').values()
    return p, y, r


@pytest.mark.parametrize("rot", [(0, 0, 0), (10, 20, 30), (-45, 170, -100), (80, -30, 5)])
def test_rotator_and_quaternion_round_trip(game, rot):
    _start(game)
    p, y, r = _rot(game, 'vehicles.rotOf(vehicles.quat(%s, %s, %s))' % rot)
    for a, b in zip((p, y, r), rot):
        assert abs(((a - b + 180) % 360) - 180) < 1e-6


def test_a_turn_about_yaw_is_measured_with_its_axis(game):
    _start(game)
    game.run('n, deg = vehicles.turnOf({ 0, 10, 0 }, { 0, 40, 0 })')
    assert abs(game.eval('deg') - 30) < 1e-6
    assert abs(game.eval('n[3]') - 1) < 1e-6
    game.run('n, deg = vehicles.turnOf({ 0, 170, 0 }, { 0, -170, 0 })')  # across the wrap
    assert abs(game.eval('deg') - 20) < 1e-6 and abs(game.eval('n[3]') - 1) < 1e-6
    assert game.eval('vehicles.turnOf({ 1, 2, 3 }, { 1, 2, 3 })') is None


def test_the_spin_keeps_the_samples_tilt(game):
    # A part pitched 10 degrees, spun 90 about its own axis: the local turn
    # from the sample to the pose is exactly that spin, the tilt untouched.
    _start(game)
    game.run('p, y, r = vehicles.spinPose({ 10, 0, 0 }, { 10, 0, 0 }, 1, { 0, 0, 1 }, 90)')
    game.run('n, deg = vehicles.turnOf({ 10, 0, 0 }, { p, y, r })')
    assert abs(game.eval('deg') - 90) < 1e-4
    assert abs(game.eval('n[3]') - 1) < 1e-4


def test_the_field_is_parsed(game):
    _start(game)
    game.run('s = vehicles.parseSpin("0.000:0.000:2.000:900.0,-,1:0:0:-30.5")')
    assert game.eval('s[1][3]') == 1 and game.eval('s[1][4]') == 900
    assert game.eval('s[2]') is None and game.eval('s[3][4]') == -30.5
    assert game.eval('vehicles.parseSpin("")') is None
    assert game.eval('vehicles.parseState("120.50:3.0:0.0:-4.5")[4]') == -4.5
    assert game.eval('vehicles.parseState("x")') is None


def test_the_driver_measures_the_spin_between_two_frames(game):
    _start(game)
    game.run('gyro.PropellerRotatorComp.RelativeRotation.Pitch = 0')  # spins about its own Z
    game.run('walker = gyro vehicles.tick()')              # this player flies it
    game.run('vehicles.sendOwned()')
    assert game.eval('lines[1][12]') == "-,-,-"          # nothing measured yet
    game.run('vehicles.frame()')                         # first read
    game.run('gyro.PropellerRotatorComp.RelativeRotation.Yaw = 6 clock = clock + 0.016')
    game.run('vehicles.frame()')                         # second read: 6 deg in 16 ms
    game.run('gyro.PropellerVelocity = 42 gyro.CommandedTilt = { Pitch = 4, Yaw = 0, Roll = -2 }')
    game.run('clock = clock + 0.05 vehicles.sendOwned()')
    spin = game.eval('lines[#lines][12]')
    assert spin.startswith("0.000:0.000:1.000:375.0,"), spin
    # The flight inputs are no longer sent (user 2026-12-14: the copy flew
    # with them after the driver got out); field 14 stays, empty.
    assert game.eval('lines[#lines][13]') == ""


def test_a_frame_pair_too_far_apart_is_no_measurement(game):
    _start(game)
    game.run('walker = gyro vehicles.tick() vehicles.sendOwned() vehicles.frame()')
    game.run('gyro.PropellerRotatorComp.RelativeRotation.Yaw = 6 clock = clock + 0.2 vehicles.frame()')
    game.run('clock = clock + 0.05 vehicles.sendOwned()')
    assert game.eval('lines[#lines][12]') == "-,-,-"


def test_the_copy_turns_the_part_by_the_rate_every_frame(game):
    _start(game)
    game.run('placeParts = upval(vehicles.frame, "placeParts")')
    game.run('c = vehicles.parseParts("0:0:0,0:20:0,-,0:0:0") s = vehicles.parseSpin("0:0:1:400.0,-,-")')
    game.run('placeParts(gyro, c, c, 1, s, 10.0)')
    y0 = game.eval('gyro.PropellerRotatorComp.set.Yaw')
    assert abs(y0 - 20) < 1e-6                           # starts where the sample has it
    game.run('placeParts(gyro, c, c, 1, s, 10.1)')
    y1 = game.eval('gyro.PropellerRotatorComp.set.Yaw')
    assert abs(((y1 - y0 + 180) % 360) - 180 - 40) < 1e-4
    # A part without a spin is still interpolated from the samples.
    assert game.eval('gyro.TiltControlComp.set.Roll') == 0


def test_a_line_leaves_the_copys_flight_inputs_alone(game):
    # An older game still sends the rotor state: the copy must not take it.
    _start(game, 5, False)
    game.run('vehicles.handle({ "veh", "1", "v9", "1", "0", "0", "0", "0", "0", "1", "100.000", '
             '"0:0:0,-,-,-", "0:0:1:500.0,-,-", "300.00:5.0:0.0:-3.0", from = 2 })')
    assert game.eval('gyro.PropellerVelocity') == 0
    assert game.eval('gyro.CommandedTilt.Pitch') == 0 and game.eval('gyro.CommandedTilt.Roll') == 0
    assert game.eval('upval(vehicles.handle, "remote")["v9"].buf[1].s[1][4]') == 500
    assert not math.isnan(game.eval('upval(vehicles.handle, "remote")["v9"].buf[1].s[1][3]'))


def test_the_spin_axis_is_kept_once_measured_at_a_clear_spin(game):
    # Running down after the driver got out, the tilt's own changes were most
    # of the measured turn: the axis swung, the rotor flailed and hit the deck
    # (user 2026-12-14). The copy keeps the first clear axis (snapped).
    _start(game)
    # Too slow to tell spin from tilt: no spin yet.
    assert game.eval('(vehicles.lockSpin(nil, {1, 0, 0, 50}))') is None
    # A clear spin, a little off the part's own Z: Z is kept.
    game.run('ax, rate = vehicles.lockSpin(nil, {0.1, 0, 0.995, 900})')
    assert list(game.eval('ax').values()) == [0, 0, 1]
    assert abs(game.eval('rate') - 900 * 0.995) < 1e-6
    # Later a measurement about X (a tilt change): no turn about the kept axis.
    game.run('ax2, rate2 = vehicles.lockSpin(ax, {1, 0, 0, 200})')
    assert list(game.eval('ax2').values()) == [0, 0, 1]
    assert game.eval('rate2') == 0
    # The axis measured the other way round turns the other way.
    game.run('_, rate3 = vehicles.lockSpin(ax, {0, 0, -1, 300})')
    assert game.eval('rate3') == -300
