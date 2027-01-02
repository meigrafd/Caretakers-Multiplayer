"""boat.lua, M.DRIVE: a follower's hull is not put in its place every frame, it gets the speed
that takes it there, and the physics moves it. What is thrown, held or dropped on deck, a wall
met in a jump and the stairs then have a deck that moves, as in the game that steers.

A boat sails a turn through waves. Its states come 20 times a second with jitter, rounded and
with the speed as the sender measures it. A frame here is as in the game: the step of the
physics goes with the speed the hull was given a frame ago, for as long as the frame before
took; the frame hook sees the hull where that step had left it.

The real module; follow is reached through debug.getupvalue, as in test_boat_follow_cost."""
import math
import random

import pytest

from test_boat_follow_cost import SETUP

COM = (150.0, 20.0, -120.0)     # the hull's centre of mass, from its origin
FRAME = 1 / 60

HULL = '''
hull = { v = {X=0,Y=0,Z=0}, w = {X=0,Y=0,Z=0}, put = 0 }
function HULL:K2_SetWorldLocationAndRotation(l, r) self.at, self.rot = l, r hull.put = hull.put + 1 end
function HULL:SetPhysicsLinearVelocity(v) hull.v = v end
function HULL:SetPhysicsAngularVelocityInDegrees(w) hull.w = w end
function HULL:GetCenterOfMass() return { X = comAt(1), Y = comAt(2), Z = comAt(3) } end
function HULL:SetSimulatePhysics(on) hull.off = not on end
function HULL:IsSimulatingPhysics() return not hull.off end
function HULL:GetFullName() return "FastScene Lvl.Hull" end
PATHS["Lvl.Hull"] = HULL
state.buf = {}
function got(st, x, y, z, pitch, yaw, roll, vx, vy, vz, w)
    require("rt").heard(2, st, clock)
    require("rt").keep(state.buf, { st = st, x = x, y = y, z = z, pitch = pitch, yaw = yaw, roll = roll }, 30)
    state.v = { X = vx, Y = vy, Z = vz, W = w }
end
local function up(f, name) for i = 1, 80 do local k, v = debug.getupvalue(f, i) if k == name then return v end if not k then return end end end
FCT, OWN = up(follow, "FC"), up(follow, "own")
function frame(dt, n) OWN.frameNo = n FCT.dt = dt boat.watchJump() follow(KEY, ACTOR, state) end
-- How far the hull is behind the playback, cm.
function off()
    local d, p = OWN.driven[KEY], up(follow, "lastPlaced")[KEY]
    return d and math.sqrt((d.p.x - p.x) ^ 2 + (d.p.y - p.y) ^ 2 + (d.p.z - p.z) ^ 2)
end
'''


def axes(pitch, yaw, roll):
    p, y, r = (math.radians(a) for a in (pitch, yaw, roll))
    sp, cp, sy, cy, sr, cr = math.sin(p), math.cos(p), math.sin(y), math.cos(y), math.sin(r), math.cos(r)
    return ((cp * cy, cp * sy, sp), (sr * sp * cy - cr * sy, sr * sp * sy + cr * cy, -sr * cp),
            (-(cr * sp * cy + sr * sy), cy * sr - cr * sp * sy, cr * cp))


def world(pose, local):
    a = axes(*pose[3:])
    return [pose[i] + sum(a[k][i] * local[k] for k in range(3)) for i in range(3)]


def cross(a, b):
    return [a[1] * b[2] - a[2] * b[1], a[2] * b[0] - a[0] * b[2], a[0] * b[1] - a[1] * b[0]]


def turned(v, w, dt):
    """v turned by the turning vector w (degrees/s) for dt, as the physics integrates it."""
    w = [math.radians(x) * dt for x in w]
    n = math.sqrt(sum(x * x for x in w))
    if n < 1e-12:
        return list(v)
    k = [x / n for x in w]
    c, s, kv, d = math.cos(n), math.sin(n), cross(k, v), sum(a * b for a, b in zip(k, v))
    return [v[i] * c + kv[i] * s + k[i] * d * (1 - c) for i in range(3)]


def boat(t):
    """9 m/s through a turn of 6 degrees/s that comes and goes, in waves."""
    x = y = 0.0
    n = 400
    for i in range(n):
        h = math.radians(30 + 40 * math.sin(t * (i + 0.5) / n * 0.15))
        x, y = x + math.cos(h) * 900 * t / n, y + math.sin(h) * 900 * t / n
    return (x, y, 60 * math.sin(t * 1.1), 2.5 * math.sin(t * 1.1 + 0.6), 30 + 40 * math.sin(t * 0.15), 3.5 * math.sin(t * 0.9))


def sail(game):
    lua = game.lua
    lua.globals().comAt = lambda i: world(at(game), COM)[int(i) - 1]
    lua.execute(SETUP + HULL)
    return lua


def at(game):
    e = game.lua.eval
    return [e("HULL.at.X"), e("HULL.at.Y"), e("HULL.at.Z"), e("HULL.rot.Pitch"), e("HULL.rot.Yaw"), e("HULL.rot.Roll")]


def drive(game, seconds=10.0, seed=1, hitch=0, pull=(0, 0, 0), hang=0):
    """hitch: every so manieth frame here takes 90 ms. pull: cm/s the hull gets on top each frame.
    hang: s the driver's game stands still at second 6, and its boat with it."""
    lua, rnd = sail(game), random.Random(seed)
    start, e, g = lua.eval("clock"), lua.eval, lua.globals()
    queue, sent, last, v, t, n = [], 0.0, None, [0.0] * 4, 0.0, 0
    vel, spin, out = [0, 0, 0], [0, 0, 0], []
    while t < seconds:
        dt = 0.09 if hitch and n % hitch == hitch - 1 else FRAME * rnd.uniform(0.85, 1.2)
        t, n = t + dt, n + 1
        while sent <= t:
            if hang and 6 < sent < 6 + hang:
                sent += 0.05
                continue
            p = boat(sent - hang if hang and sent > 6 else sent)
            if last:
                d = [(p[i] - last[i]) / 0.05 for i in (0, 1, 2, 4)]
                v = [v[i] * 0.5 + d[i] * 0.5 for i in range(4)]
            last = p
            queue.append((sent + 0.03 + rnd.uniform(0, 0.03), sent, p, list(v)))
            sent += 0.05
        g.clock = start + t
        while queue and queue[0][0] <= t:
            _, st, p, u = queue.pop(0)
            g.got(start + st, *[round(x, 1) for x in p[:3]], *[round(x, 2) for x in p[3:]], *[round(x, 1) for x in u])
        if not e("#state.buf > 0"):
            continue
        g.frame(dt, n)
        d = e("OWN.driven[KEY]")
        told = d and [d.p[k] for k in ("x", "y", "z", "pitch", "yaw", "roll")]
        new = d and ([d.v[k] for k in "XYZ"], [d.w[k] for k in "XYZ"])
        # The step of this frame, with the speed of the one before.
        if d and out and out[-1]["driven"]:
            step = min(dt, 1 / 30)
            pose = at(game)
            c = world(pose, COM)
            c = [c[i] + (vel[i] + pull[i]) * step for i in range(3)]
            x, z = (turned(axes(*pose[3:])[k], spin, step) for k in (0, 2))
            y = cross(z, x)
            o = [c[i] - (x[i] * COM[0] + y[i] * COM[1] + z[i] * COM[2]) for i in range(3)]
            ang = (math.degrees(math.asin(x[2])), math.degrees(math.atan2(x[1], x[0])), math.degrees(math.atan2(-y[2], z[2])))
            lua.execute("HULL.at, HULL.rot = {X=%r,Y=%r,Z=%r}, {Pitch=%r,Yaw=%r,Roll=%r}" % (*o, *ang))
        out.append({"driven": bool(d), "told": told, "is": at(game), "off": d and e("off()"), "t": t,
                    "speed": math.hypot(e("hull.v.X"), e("hull.v.Y"))})
        if new:
            vel, spin = new
    return out


@pytest.mark.parametrize("seed", [1, 2, 3])
def test_the_hull_is_where_the_playback_has_it_and_that_is_known_beforehand(game, seed):
    out = [o for o in drive(game, seed=seed) if o["t"] > 3]
    assert all(o["driven"] for o in out)
    assert max(math.dist(o["told"][:3], o["is"][:3]) for o in out) < 0.05         # what stands on it is put there
    assert max(abs(o["told"][k] - o["is"][k]) for o in out for k in (3, 4, 5)) < 0.01
    offs = [o["off"] for o in out]
    assert sum(offs) / len(offs) < 1.0 and max(offs) < 4


def test_the_hull_has_the_boats_speed(game):
    speeds = [o["speed"] for o in drive(game, seconds=8) if o["t"] > 3]
    assert min(speeds) > 800 and max(speeds) < 1000             # 9 m/s; placed it said 0


def test_long_frames_leave_it_behind_only_for_a_moment(game):
    out = [o for o in drive(game, seed=4, hitch=60) if o["t"] > 3]
    offs = [o["off"] for o in out]
    assert all(o["driven"] for o in out)
    assert max(offs) < 80 and sorted(offs)[len(offs) // 2] < 3


@pytest.mark.parametrize("hang", [0.3, 0.5, 0.9])
def test_a_drivers_game_that_hangs_does_not_throw_the_boat_back(game, hang):
    """Here it ran on along its course meanwhile, 2.7 m at 9 m/s: reached gradually (FC.eased),
    the hull stays driven and never goes astern."""
    out = [o for o in drive(game, seconds=12, seed=6, hang=hang) if o["t"] > 5]
    assert all(o["driven"] for o in out)
    way = []
    for a, b in zip(out, out[1:]):
        h = math.radians(a["is"][4])
        way.append(((b["is"][0] - a["is"][0]) * math.cos(h) + (b["is"][1] - a["is"][1]) * math.sin(h)) / (b["t"] - a["t"]))
    assert min(way) > 0
    assert out[-1]["off"] < 4


def test_what_pulls_at_the_hull_does_not_take_it_away(game):
    out = [o for o in drive(game, seed=5, pull=(0, 0, -16)) if o["t"] > 3]        # gravity, taken off anew each frame
    assert max(o["off"] for o in out) < 5


@pytest.mark.parametrize("far", ["HULL.at = { X = HULL.at.X + 5000, Y = HULL.at.Y, Z = HULL.at.Z }", "boat.DRIVE.ON = false"])
def test_far_off_or_switched_off_it_is_put_there(game, far):
    drive(game, seconds=5)
    game.run(far + " N = hull.put clock = clock + 0.02 frame(0.02, OWN.frameNo + 1)")
    assert game.eval("hull.put") == game.eval("N") + 1 and game.eval("OWN.driven[KEY]") is None


def test_the_speed_is_the_centre_of_masss(game):
    """A boat that turns on the spot about its origin: the centre of mass goes round it."""
    lua = sail(game)
    lua.execute('''
        for i = 0, 20 do got(clock - 1 + i * 0.05, 0, 0, 0, 0, i * 0.5, 0, 0, 0, 0, 10) end
        clock = clock + 0.02 frame(0.02, 1) HULL.at.X = 5000 frame(0.02, 2)''')        # (put there: no catching up in it)
    e = lua.eval
    yaw, w = math.radians(e("HULL.rot.Yaw")), math.radians(10)
    x, y = (COM[0] * math.cos(yaw) - COM[1] * math.sin(yaw), COM[0] * math.sin(yaw) + COM[1] * math.cos(yaw))
    assert e("hull.w.Z") == pytest.approx(10, abs=0.05)
    assert abs(e("hull.w.X")) < 0.01 and abs(e("hull.w.Y")) < 0.01
    assert e("hull.v.X") == pytest.approx(-w * y, abs=0.3) and e("hull.v.Y") == pytest.approx(w * x, abs=0.3)


def test_a_playback_that_has_run_out_stands_still(game):
    lua = sail(game)
    lua.execute('''for i = 0, 20 do got(clock - 1 + i * 0.05, i * 45, 0, 0, 0, 0, 0, 900, 0, 0, 0) end
        clock = clock + 0.02 frame(0.02, 1) HULL.at.X = 5000 frame(0.02, 2)''')
    assert lua.eval("hull.v.X") == pytest.approx(900, abs=2)
    lua.execute("clock = clock + 0.9 HULL.at.X = 5000 frame(0.02, 3)")
    assert lua.eval("hull.v.X") == 0
