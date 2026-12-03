"""interp.lua: the npc/veh receivers' delay follows the gaps between moving
samples (clamp(gap * 1.6, base, 0.9)), keepalive and rest gaps do not count,
and the delay is eased. At the full rate it stays the base (two players see
what they saw before). The receivers still converge on a thinned stream."""

import pytest


def _new(game, base):
    game.run(f'interp = require("interp") s = interp.new({base})')


def _feed(game, gaps, moved=True, start=10.0):
    st = start
    game.run(f'interp.note(s, {st}, true)')
    for g in gaps:
        st += g
        game.run(f'interp.note(s, {st}, {"true" if moved else "false"})')
    return st


def test_full_rate_keeps_the_base(game):
    _new(game, 0.15)
    _feed(game, [0.05] * 60)
    assert game.eval('interp.target(s)') == pytest.approx(0.15)
    _new(game, 0.1)
    _feed(game, [0.04, 0.05] * 30)
    assert game.eval('interp.target(s)') == pytest.approx(0.1)


def test_thinned_stream_widens_to_gap_times_factor(game):
    _new(game, 0.15)
    _feed(game, [0.2] * 40)                      # every 4th run of 0.05
    assert game.eval('interp.target(s)') == pytest.approx(0.32, abs=0.005)
    _new(game, 0.15)
    _feed(game, [0.4] * 40)                      # every 8th
    assert game.eval('interp.target(s)') == pytest.approx(0.64, abs=0.01)


def test_clamped_at_max(game):
    _new(game, 0.15)
    _feed(game, [0.7] * 40)
    assert game.eval('interp.target(s)') == pytest.approx(0.9)


def test_keepalive_and_long_gaps_do_not_count(game):
    _new(game, 0.15)
    st = _feed(game, [0.05] * 20)
    # Still: a keepalive a second, the pose unchanged.
    for _ in range(10):
        st += 1.0
        game.run(f'interp.note(s, {st}, false)')
    assert game.eval('interp.target(s)') == pytest.approx(0.15)
    # The first moving line after the pause (no pre-roll) is a long gap too.
    st += 0.9
    game.run(f'interp.note(s, {st}, true)')
    assert game.eval('interp.target(s)') == pytest.approx(0.15)


def test_delay_is_eased_both_ways_mid_motion(game):
    _new(game, 0.15)
    game.run('d0 = interp.delay(s, 0)')
    st = _feed(game, [0.4] * 40)
    # Up EASE_UP (0.3) a second: after 0.5 s 0.15 more, not the whole step.
    assert game.eval('interp.delay(s, 0.5)') == pytest.approx(0.30, abs=0.001)
    assert game.eval('interp.delay(s, 10)') == pytest.approx(game.eval('interp.target(s)'))
    # Back to the full rate in the same motion (no pause): the copy is moving,
    # so down EASE_DOWN (0.15) a second.
    _feed(game, [0.05] * 60, start=st)
    assert game.eval('interp.target(s)') == pytest.approx(0.15)
    hi = game.eval('s.delay')
    assert hi > 0.6
    assert game.eval('interp.delay(s, 11)') == pytest.approx(hi - 0.15, abs=0.001)
    assert game.eval('interp.delay(s, 30)') == pytest.approx(0.15)


def test_one_lost_line_does_not_widen(game):
    # Shortest of the last gaps: a lost unreliable line doubles one gap only.
    _new(game, 0.15)
    _feed(game, [0.2, 0.2, 0.4, 0.2, 0.2, 0.4, 0.2])
    assert game.eval('interp.target(s)') == pytest.approx(0.32, abs=0.005)


def test_gated_slow_npc_near_or_not_keeps_the_base(game):
    # A slow NPC through gate.lua (2 cm every 0.2 s, steps every 0.05 s): its
    # change line, NPC_TRAIL still lines, silence, the pre-roll (still) and the
    # next change line. The gaps are the gate's, not a thinned rate.
    _new(game, 0.15)
    st = 10.0
    game.run(f'interp.note(s, {st}, false)')
    for _ in range(40):
        game.run(f'interp.note(s, {st + 0.05}, false)')       # trail
        game.run(f'interp.note(s, {st + 0.10}, false)')       # trail
        game.run(f'interp.note(s, {st + 0.15}, false)')       # pre-roll
        st += 0.2
        game.run(f'interp.note(s, {st}, true)')               # 2 cm on
    assert game.eval('interp.target(s)') == pytest.approx(0.15)
    # Without its pre-roll (the window missed) the moving line comes 0.1 s
    # after the last trail line: still not counted as the stream's rate when
    # this player is near (the sender's first tier).
    _new(game, 0.15)
    st = 10.0
    game.run(f'interp.note(s, {st}, false, true)')
    for _ in range(40):
        game.run(f'interp.note(s, {st + 0.05}, false, true)')
        game.run(f'interp.note(s, {st + 0.10}, false, true)')
        st += 0.4
        game.run(f'interp.note(s, {st}, true, true)')
    assert game.eval('interp.delay(s, 0)') == pytest.approx(0.15)
    assert game.eval('interp.delay(s, 5)') == pytest.approx(0.15)


def test_near_keeps_the_base_whatever_the_gaps(game):
    _new(game, 0.15)
    _feed(game, [0.4] * 40)
    game.run('interp.delay(s, 0) interp.delay(s, 10)')
    assert game.eval('s.delay') == pytest.approx(0.64, abs=0.01)
    # This player walked up to the moving copy: eased down to the base.
    assert game.eval('interp.delay(s, 11, true)') == pytest.approx(0.64 - 0.15, abs=0.01)
    assert game.eval('interp.delay(s, 20, true)') == pytest.approx(0.15)


def test_new_motion_after_rest_starts_at_the_base(game):
    # Thinned at tier 8 (0.4 s), the copy at 0.64; it comes to rest (still
    # lines, then nothing). Later a full-rate motion (a player drives off
    # beside it): it plays at the base delay from its first line, not eased
    # down from 0.64 over seconds.
    _new(game, 0.1)
    st = _feed(game, [0.4] * 30)
    game.run('interp.delay(s, 0) interp.delay(s, 10)')
    assert game.eval('s.delay') == pytest.approx(0.64, abs=0.01)
    for _ in range(5):                            # rest lines
        st += 0.4
        game.run(f'interp.note(s, {st}, false)')
    st += 30.0                                    # parked a while
    game.run(f'interp.note(s, {st}, true)')
    for _ in range(20):
        st += 0.04
        game.run(f'interp.note(s, {st}, true)')
    assert game.eval('interp.delay(s, 10.05)') == pytest.approx(0.1)
    # Not near, no pause: the same. A far NPC standing between keepalives
    # that starts to move at the full rate (pre-roll 0.05 s before).
    _new(game, 0.15)
    st = _feed(game, [0.4] * 30)
    game.run('interp.delay(s, 0) interp.delay(s, 10)')
    for _ in range(3):                            # keepalives, still
        st += 1.0
        game.run(f'interp.note(s, {st}, false)')
    st += 0.95
    game.run(f'interp.note(s, {st}, false)')      # pre-roll
    st += 0.05
    game.run(f'interp.note(s, {st}, true)')
    assert game.eval('s.delay') == pytest.approx(0.15)


def test_new_motion_while_the_copy_still_moves_is_eased(game):
    # A short stop (one still line) right after a far motion: the copy, shown
    # 0.64 s behind, is still playing that motion, so the delay is not set at
    # once (it would jump the copy forward).
    _new(game, 0.15)
    st = _feed(game, [0.4] * 30)
    game.run('interp.delay(s, 0) interp.delay(s, 10)')
    st += 0.05
    game.run(f'interp.note(s, {st}, false)')
    for _ in range(10):
        st += 0.05
        game.run(f'interp.note(s, {st}, true)')
    assert game.eval('s.delay') > 0.6
    assert game.eval('interp.target(s)') == pytest.approx(0.15)

def test_reset_forgets_the_gaps(game):
    _new(game, 0.1)
    _feed(game, [0.4] * 20)
    game.run('interp.delay(s, 0) interp.delay(s, 10) interp.reset(s)')
    assert game.eval('interp.target(s)') == pytest.approx(0.1)
    assert game.eval('s.delay') == pytest.approx(0.1)


# --- the receivers -------------------------------------------------------------

NPC_RECV = '''
clock = 100
FindObjects = function() return {} end
StaticFindObject = function() return nil end
RotP = function(r) return r.Pitch end
Rot = function(p, y, r) return { Pitch = p, Yaw = y, Roll = r } end
placed = {}
package.loaded.boat = { moveActor = function(a, loc, rot) placed[#placed + 1] = { x = loc.X, t = clock } end }
fakeNet = { HOST = 1, me = 2 }
function fakeNet.send() end
npc = require("npc")
copy = { CharacterMovement = {} }
function copy:IsValid() return true end
function copy:GetAddress() return 5 end
pawn = { K2_GetActorLocation = function() return { X = 0, Y = 0, Z = 0 } end }
npc.init(fakeNet, function() end, function() return { Pawn = pawn } end, function() return clock end, function() end, true)
'''


def test_npc_receiver_plays_a_thinned_stream_without_standing(game):
    # A guest's frame for one copy of the host's NPC, lines every 0.4 s (tier
    # 8), moving 1 m a line: once the delay has widened the copy moves every
    # frame instead of standing at the newest sample between lines.
    game.run(NPC_RECV)
    game.run('''
        npc.reset()
        -- A guest: the copy is found through the host's list.
        npc.init(fakeNet, function() end, function() return { Pawn = pawn } end, function() return clock end, function() end, false)
        npc.handle({ "npcs", "", "id7", from = 1 })
    ''')
    # localFor finds nothing (no npcs scanned): give the frame the copy.
    game.run('''
        local up = 1
        while true do
            local name, val = debug.getupvalue(npc.frame, up)
            if not name then break end
            if name == "actorFor" then debug.setupvalue(npc.frame, up, function() return copy end) end
            up = up + 1
        end
    ''')
    st = 50.0
    x = 0
    stands = 0
    last_x = None
    for i in range(200):                         # 10 s of frames at 20 Hz
        t = 100 + i * 0.05
        if i % 8 == 0:
            game.run(f'npc.handle({{ "npc", "", "id7", "", "{x}", "0", "0", "0", "0", "{st + i * 0.05:.3f}", "", "0", from = 1 }})')
            x += 100
        game.run(f'clock = {t} npc.frame()')
        cur = game.eval('placed[#placed] and placed[#placed].x')
        if i > 120 and cur is not None and last_x is not None and cur == last_x:
            stands += 1
        last_x = cur
    # Without the wider delay it stood between most lines (7 of 8 frames).
    assert stands <= 4
    # Converges: the copy reaches the last sample once the lines stop.
    for i in range(40):
        game.run(f'clock = {110 + i * 0.05} npc.frame()')
    assert game.eval('placed[#placed].x') == pytest.approx(x - 100)


VEH_RECV = '''
clock = 100
objects = {}
StaticFindObject = function(path) return objects[path] end
FindObjects = function() return {} end
FName = function(s) return s end
RotP = function(r) return r.Pitch end
Rot = function(p, y, r) return { Pitch = p, Yaw = y, Roll = r } end
placed = {}
fakeBoat = { moveActor = function(a, loc) placed[#placed + 1] = loc.X end }
gyro = {}
function gyro:IsValid() return true end
function gyro:GetAddress() return 9 end
gyro.RootComponent = { IsValid = function() return false end }
objects["/Game/L.L:PersistentLevel.Gyro_1"] = gyro
fakeNet = { HOST = 1, me = 1, isHost = function() return true end }
function fakeNet.send() end
vehicles = require("vehicles")
vehicles.init(fakeNet, function() end, function() return {} end, function() return clock end, fakeBoat)
-- The vehicle is known here (scan would find it by its path).
local up = 1
while true do
    local name, val = debug.getupvalue(vehicles.reset, up)
    if not name then break end
    if name == "vehicles" then val["v9"] = "/Game/L.L:PersistentLevel.Gyro_1" end
    up = up + 1
end
'''


def test_vehicle_receiver_widens_and_converges(game):
    game.run(VEH_RECV)
    st = 50.0
    x = 0
    for i in range(200):
        if i % 8 == 0:
            game.run(f'vehicles.handle({{ "veh", "", "v9", "{x}", "0", "0", "0", "0", "0", "0", "{st + i * 0.05:.3f}", from = 2 }})')
            x += 100
        game.run(f'clock = {100 + i * 0.05} vehicles.frame()')
    d = game.eval('''(function()
        local up = 1
        while true do
            local name, val = debug.getupvalue(vehicles.frame, up)
            if not name then break end
            if name == "remote" then return val["v9"].ip.delay end
            up = up + 1
        end end)()''')
    assert d == pytest.approx(0.64, abs=0.03)
    # The last line (the rest line, reliable) is where the copy ends up.
    for i in range(40):
        game.run(f'clock = {110 + i * 0.05} vehicles.frame()')
    assert game.eval('placed[#placed]') == pytest.approx(x - 100)
