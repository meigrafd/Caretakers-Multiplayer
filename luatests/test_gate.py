"""gate.lua: the change gate of the pos (P14), npc (P12) and boat (P16)
streams. A still sender sends a keepalive only; a moving one every time; the
receiver's playback stays as with the ungated stream."""
import math

SETUP = '''
gate = require("gate")
sent = {}
function sendFn(kind, ...) sent[#sent + 1] = { kind, ... } end
'''


def _setup(game):
    game.run(SETUP)
    return game.lua.globals()


def _pos_run(game, frames):
    """frames: list of (t, x, y, key, wx) at 30 Hz. Returns [(st, x)] sent."""
    g = _setup(game)
    game.run('pg = gate.newPos() e = {}')
    out = []
    step = game.eval('''function(t, x, y, key, wx)
        e.x, e.y, e.z, e.yaw, e.key = x, y, 0, 0, key
        e.wx, e.wy, e.wz = wx, 0, 0
        e.g1, e.g2, e.g3, e.g4, e.g5 = "0", "0", "0", "-", "0"
        gate.put(pg, string.format("%.3f", t), x)
        local send, pre = gate.pos(pg, e, t)
        sent = {}
        gate.emit(pg, sendFn, "pos", send, pre)
        return #sent, sent[1] and sent[1][2], sent[1] and sent[1][3], sent[2] and sent[2][2], sent[2] and sent[2][3]
    end''')
    for t, x, y, key, wx in frames:
        n, s1, x1, s2, x2 = step(t, x, y, key, wx)
        if n >= 1:
            out.append((float(s1), x1))
        if n >= 2:
            out.append((float(s2), x2))
    return out


def test_idle_with_jitter_sends_four_a_second(game):
    frames = [(i / 30, 0.1 * math.sin(i), 0, "", 0) for i in range(90)]   # 3 s, 0.1 cm wobble
    out = _pos_run(game, frames)
    # The first line and its 0.15 s hold, then one every 0.25 s.
    late = [s for s, _ in out if s >= 1.0]
    assert 7 <= len(late) <= 9
    gaps = [b - a for a, b in zip(late, late[1:])]
    assert max(gaps) <= 0.3


def test_moving_sends_every_frame(game):
    frames = [(i / 30, i * 10.0, 0, "", 0) for i in range(60)]
    out = _pos_run(game, frames)
    assert len(out) == 60


def test_moving_deck_sends_ten_a_second(game):
    # Standing still on a boat under way: the deck pose is the same, the world pose moves.
    frames = [(i / 30, 5.0, 5.0, "id7", i * 20.0) for i in range(150)]
    out = _pos_run(game, frames)
    late = [s for s, _ in out if s >= 2.5]      # after the 2 s at full rate for a new deck
    assert len(late) >= 20                      # >= 10 a second over 2.5..4.97 s
    assert max(b - a for a, b in zip(late, late[1:])) <= 0.11


def test_new_deck_full_rate_for_two_seconds(game):
    frames = [(i / 30, 5.0, 5.0, "", 0) for i in range(30)]
    frames += [(1 + i / 30, 5.0, 5.0, "id7", 0) for i in range(90)]
    out = _pos_run(game, frames)
    on_deck = [s for s, _ in out if 1.0 <= s < 2.95]
    assert len(on_deck) >= 58


def test_start_after_rest_sends_the_still_frame_first(game):
    frames = [(i / 30, 0.0, 0, "", 0) for i in range(30)]
    frames += [(1 + i / 30, 5.0 * (i + 1), 0, "", 0) for i in range(5)]
    out = _pos_run(game, frames)
    first_move = next(i for i, (_, x) in enumerate(out) if x != 0.0)
    # The frame before the move, with its own stamp, then the move.
    assert out[first_move - 1] == (round(29 / 30, 3), 0.0)
    stamps = [s for s, _ in out]
    assert stamps == sorted(stamps) and len(set(stamps)) == len(stamps)


def _speed(t):
    """Walk: still 1 s, up to 600 cm/s in 0.3 s, run, stop in 0.2 s, still, again."""
    pts = [(0, 0), (1.0, 0), (1.3, 600), (2.5, 600), (2.7, 0), (3.6, 0), (3.9, 600), (4.6, 600), (4.65, 0), (6, 0)]
    for (t0, v0), (t1, v1) in zip(pts, pts[1:]):
        if t0 <= t <= t1:
            return v0 + (v1 - v0) * (t - t0) / (t1 - t0)
    return 0


def _trajectory():
    x, t, out = 0.0, 0.0, []
    dt = 1 / 30
    while t < 6:
        out.append((round(t, 4), x))
        x += _speed(t) * dt
        t += dt
    return out


def _playback(samples, times, delay=0.16, max_extra=0.2):
    """peers.lua's puppetSample, in one dimension and without network jitter."""
    res = []
    for t in times:
        r = t - delay
        got = None
        for (sa, xa), (sb, xb) in zip(samples, samples[1:]):
            if sa <= r <= sb:
                got = xa + (xb - xa) * (r - sa) / max(sb - sa, 0.001)
                break
        if got is None:
            if len(samples) >= 2 and r > samples[-1][0]:
                (sp, xp), (sl, xl) = samples[-2], samples[-1]
                k = min(r - sl, max_extra) / max(sl - sp, 0.001)
                got = xl + (xl - xp) * k
            elif samples and r < samples[0][0]:
                got = samples[0][1]
            else:
                got = samples[-1][1] if samples else 0
        res.append(got)
    return res


def test_playback_stays_with_the_ungated_stream(game):
    traj = _trajectory()
    out = _pos_run(game, [(t, x, 0, "", 0) for t, x in traj])
    gated = [(s, float(x)) for s, x in out]
    full = [(round(t, 3), x) for t, x in traj]
    times = [0.5 + i / 120 for i in range(int(5.3 * 120))]
    a, b = _playback(full, times), _playback(gated, times)
    assert max(abs(p - q) for p, q in zip(a, b)) < 1.0
    assert len(gated) < len(full) * 0.75


def test_step_trail_keepalive_and_force(game):
    g = _setup(game)
    # A boat at 20 ticks a second (with 0-30 ms jitter): one change, then still.
    res = game.eval('''function(force_at)
        local g = gate.new()
        local t, sends, lastKey = 0, {}, nil
        for i = 1, 100 do
            t = t + 0.05 + ((i * 7) % 4) * 0.01
            local k = (i == 10 or i == 60) and ("k" .. i) or (lastKey or "k0")
            local changed = k ~= g.k
            g.k, lastKey = k, k
            gate.put(g, i)
            local send, pre = gate.step(g, changed, t, 0, 8, 0.25, i == force_at)
            if pre then sends[#sends + 1] = -(i - 1) end
            if send then sends[#sends + 1] = i end
        end
        return sends
    end''')
    sends = list(res(77).values())
    # The trail: ticks 10..18 all go out.
    assert all(i in sends for i in range(10, 19))
    # The change at 60 after skipped ticks: 59 first (pre-roll), then 60.
    assert sends[sends.index(60) - 1] == -59
    assert 77 in sends
    # Still in between: far fewer than every tick.
    assert len([i for i in sends if 25 <= i <= 55]) <= 12


def test_no_preroll_after_a_gap_or_with_force(game):
    # npc.lua and boat.lua step a gate only while they own the thing: the line
    # kept from before a hand-over is no pre-roll.
    g = _setup(game)
    res = game.eval('''function(gap, force)
        local g = gate.new()
        local t = 0
        for i = 1, 20 do
            t = t + 0.05
            gate.put(g, i)
            gate.step(g, i == 1, t, 0, 0, 1.0)
        end
        t = t + gap
        gate.put(g, 99)
        local send, pre = gate.step(g, true, t, 0, 0, 1.0, force)
        return send, pre
    end''')
    assert tuple(res(0.05, False)) == (True, True)
    assert tuple(res(2.0, False)) == (True, False)
    assert tuple(res(0.05, True)) == (True, False)


def test_gait_wobble_while_still_is_no_change(game):
    g = _setup(game)
    game.run('pg = gate.newPos() e = {}')
    step = game.eval('''function(t, g1, g4)
        e.x, e.y, e.z, e.yaw, e.key = 0, 0, 0, 0, ""
        e.wx, e.wy, e.wz = 0, 0, 0
        e.g1, e.g2, e.g3, e.g4, e.g5 = g1, "0", "1", g4, "0"
        local send = gate.pos(pg, e, t)
        return send
    end''')
    # 3 s still, the forward speed flipping between 0 and 1 (and -1) every frame.
    sends = [step(i / 30, str((i % 3) - 1), "-") for i in range(90)]
    late = [i for i, s in enumerate(sends) if s and i >= 30]
    assert 7 <= len(late) <= 9
    # A real gait change (past the step) or a new flag still goes at once.
    assert step(3.0, "40", "-") is True
    for i in range(1, 10):
        step(3.0 + i / 30, "40", "-")
    assert step(3.4, "40", "c") is True
