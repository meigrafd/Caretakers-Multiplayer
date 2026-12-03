"""xform.lua (P25): the own sender's deck maths in Lua, against the formulas
of Unreal's FQuat/FTransform for hand-worked cases."""
import math

import pytest


def _x(game):
    game.run('xform = require("xform")')
    return game.lua.globals().xform


def _quat_yaw(deg):
    h = math.radians(deg) / 2
    return {"X": 0.0, "Y": 0.0, "Z": math.sin(h), "W": math.cos(h)}


def _tf(game, q, t, s=(1, 1, 1)):
    game.run(f'''tf = {{ Rotation = {{ X = {q["X"]}, Y = {q["Y"]}, Z = {q["Z"]}, W = {q["W"]} }},
        Translation = {{ X = {t[0]}, Y = {t[1]}, Z = {t[2]} }}, Scale3D = {{ X = {s[0]}, Y = {s[1]}, Z = {s[2]} }} }}
        t = xform.read(tf, {{}})''')


def test_yaw_90_turns_x_into_y(game):
    x = _x(game)
    q = _quat_yaw(90)
    rx, ry, rz = x.rotate(q["X"], q["Y"], q["Z"], q["W"], 100, 0, 0)
    assert (round(rx, 9), round(ry, 9), round(rz, 9)) == (0, 100, 0)


def test_inverse_location_on_a_turned_moved_boat(game):
    x = _x(game)
    _tf(game, _quat_yaw(90), (1000, 2000, 50))
    # 100 cm ahead of a boat facing +Y lies at world (1000, 2100, 50).
    lx, ly, lz = game.eval('xform.inverseLocation(t, 1000, 2100, 50)')
    assert (round(lx, 6), round(ly, 6), round(lz, 6)) == (100, 0, 0)
    wx, wy, wz = game.eval('xform.location(t, 100, 0, 0)')
    assert (round(wx, 6), round(wy, 6), round(wz, 6)) == (1000, 2100, 50)
    assert game.eval('xform.yaw(t)') == pytest.approx(90)


@pytest.mark.parametrize("pitch,yaw,roll", [(10, 30, -5), (-20, -170, 45), (89, 10, 0), (0, 180, 0)])
def test_round_trip_and_yaw_for_any_rotation(game, pitch, yaw, roll):
    _x(game)
    # Unreal's FRotator -> FQuat (UnrealMath.cpp).
    sp, cp = math.sin(math.radians(pitch) / 2), math.cos(math.radians(pitch) / 2)
    sy, cy = math.sin(math.radians(yaw) / 2), math.cos(math.radians(yaw) / 2)
    sr, cr = math.sin(math.radians(roll) / 2), math.cos(math.radians(roll) / 2)
    q = {"X": cr * sp * sy - sr * cp * cy, "Y": -cr * sp * cy - sr * cp * sy,
         "Z": cr * cp * sy - sr * sp * cy, "W": cr * cp * cy + sr * sp * sy}
    _tf(game, q, (12.5, -40, 300), (2, 2, 2))
    lx, ly, lz = game.eval('xform.inverseLocation(t, xform.location(t, 31, -7, 12))')
    assert (lx, ly, lz) == pytest.approx((31, -7, 12), abs=1e-9)
    got = game.eval('xform.yaw(t)')
    # Near pitch 90 the yaw of a quaternion is ill-defined; elsewhere exact.
    if abs(pitch) < 80:
        assert (got - yaw + 180) % 360 - 180 == pytest.approx(0, abs=1e-9)


def test_struct_without_fields_falls_back(game):
    _x(game)
    assert game.eval('xform.read({ Rotation = { X = 0, Y = 0, Z = 0 }, Translation = {}, Scale3D = {} }, {})') is None
