"""rt.lua: the order, the clock and the delay that every received stream shares
(docs/realtime-protocol.md), and the modules that play by them."""
import math
import random

import pytest

from test_boat_owner import KEY, _start


@pytest.fixture
def rt(game):
    game.run('rt = require("rt")')
    return game


def _frames(rt, slot, t0, t1, deliver=None, hz=60):
    """Own frames from t0 to t1; deliver: [(arrival, stamp)]. Returns the lags."""
    heard, lag = rt.eval("rt.heard"), rt.eval("rt.lag")
    queue = sorted(deliver or [])
    out, t = [], t0
    while t < t1:
        while queue and queue[0][0] <= t:
            at, st = queue.pop(0)
            heard(slot, st, at)
        out.append((t, lag(slot, t)))
        t += 1 / hz
    return out


# Order ----------------------------------------------------------------------

def test_order_is_told_by_run_and_number_only(rt):
    newer = rt.eval("function(a, b, c, d) return rt.newer({ run = a, seq = b }, { run = c, seq = d }) end")
    assert newer(1, 5, 1, 6)
    assert not newer(1, 5, 1, 5) and not newer(1, 5, 1, 4)
    # The sender's counter started over: its first line counts at once, and
    # what was still under way from before does not.
    assert newer(1, 9000, 2, 1)
    assert not newer(2, 1, 1, 9001)
    assert rt.eval("rt.newer(nil, { run = 1, seq = 1 })")


def test_net_numbers_the_starts_of_a_senders_counter(game):
    game.run('net = require("net") net.init("main") got = {} '
             'function take() for _, m in ipairs(net.receive()) do got[#got + 1] = m end end')
    game.write_in("2>boat|5000|id1|a\n2>boat|5001|id1|b\n")
    game.run("take()")
    game.clock += 0.5
    game.write_in("2>boat|1|id1|c\n2>boat|5002|id1|late\n")
    game.run("take()")
    lines = [(m["seq"], m["run"], m["at"]) for m in game.eval("got").values() if m["from"] == 2]
    assert [x[0] for x in lines[:3]] == [5000, 5001, 1]
    assert lines[0][1] == lines[1][1] < lines[2][1]
    assert lines[0][2] == 100.0 and lines[2][2] == 100.5


def test_a_stamp_that_stepped_back_replaces_what_was_stamped_later(rt):
    rt.run("buf = {} for _, st in ipairs({ 1, 2, 3, 2.5 }) do rt.keep(buf, { st = st }, 3) end")
    assert [e["st"] for e in rt.eval("buf").values()] == [1, 2, 2.5]
    rt.run("rt.keep(buf, { st = 4 }, 3)")
    assert [e["st"] for e in rt.eval("buf").values()] == [2, 2.5, 4]


# Clock ------------------------------------------------------------------------

def _link(rng, t0, t1, hz, delay, jitter, off):
    out, t = [], t0
    while t < t1:
        out.append((t + delay + rng.random() * jitter, t - off))
        t += 1 / hz
    return out


def test_a_calm_link_is_shown_the_base_delay_behind(rt):
    lags = _frames(rt, 2, 100, 110, _link(random.Random(1), 99.5, 110, 20, 0.03, 0.005, 7))
    base = rt.eval("rt.BASE")
    assert all(7 + base <= lag <= 7 + 0.04 + base for t, lag in lags if t > 101)


def test_jitter_widens_the_delay_without_a_jump_and_fades(rt):
    rng = random.Random(2)
    link = _link(rng, 99.5, 105, 20, 0.03, 0.005, 7) + _link(rng, 105, 110, 20, 0.03, 0.25, 7) + _link(rng, 110, 130, 20, 0.03, 0.005, 7)
    lags = _frames(rt, 2, 100, 130, link)
    steps = [abs(b[1] - a[1]) for a, b in zip(lags, lags[1:])]
    assert max(steps) <= 0.10 / 60 + 1e-6           # never faster than 10 %
    at = {round(t): lag for t, lag in lags}
    assert at[109] > at[104] + 0.08
    assert at[129] < at[104] + 0.01


def test_lines_held_up_by_a_stall_do_not_restart_the_clock(rt):
    """1.4 s of nothing on the link, then all of it at once (the longest echo
    in the friends' logs was 1369 ms)."""
    rng = random.Random(3)
    link = _link(rng, 99.5, 115, 20, 0.03, 0.005, 7)
    link = [(106.4 if 105 <= at < 106.4 else at, st) for at, st in link]
    lags = _frames(rt, 2, 100, 115, link)
    assert max(lag for _, lag in lags) < 7 + 0.04 + rt.eval("rt.MAX")
    assert max(abs(b[1] - a[1]) for a, b in zip(lags, lags[1:])) <= 0.10 / 60 + 1e-6


def test_this_games_own_stall_is_no_jitter_of_the_link(rt):
    link = _link(random.Random(4), 99.5, 115, 20, 0.03, 0.005, 7)
    _frames(rt, 2, 100, 105, [x for x in link if x[0] < 105])
    # No own frame for 0.6 s: everything of that time is read afterwards.
    late = [(105.6 if at < 105.6 else at, st) for at, st in link if at >= 105]
    _frames(rt, 2, 105.6, 106, late)
    assert rt.eval("rt.jitter(2)") < 0.02


@pytest.mark.parametrize("off", [-400, 400])
def test_a_restarted_game_is_followed_at_once(rt, off):
    _frames(rt, 2, 100, 105, _link(random.Random(5), 99.5, 105, 20, 0.03, 0, 7))
    lags = _frames(rt, 2, 106, 108, _link(random.Random(6), 106, 108, 20, 0.03, 0, off))
    shown = [lag for t, lag in lags if t > 106.1]
    assert all(abs(lag - off - 0.03 - rt.eval("rt.BASE")) < 1e-3 for lag in shown)


def test_a_clock_that_fell_behind_is_taken_up_again(rt):
    """A sender that lost 0.2 s: the old smallest difference goes out of the window."""
    link = _link(random.Random(7), 99.5, 105, 20, 0.03, 0, 7) + _link(random.Random(8), 105, 125, 20, 0.03, 0, 7.2)
    lags = _frames(rt, 2, 100, 125, link)
    assert abs(lags[-1][1] - 7.23 - rt.eval("rt.BASE")) < 0.01


def test_each_player_has_a_clock_of_its_own_and_takes_it_along(rt):
    rt.run("rt.heard(2, 10, 100) rt.heard(3, 50, 100)")
    base = rt.eval("rt.BASE")
    assert rt.eval("rt.lag(2, 100)") == pytest.approx(90 + base)
    assert rt.eval("rt.lag(3, 100)") == pytest.approx(50 + base)
    rt.run("rt.forget(2)")
    assert rt.eval("rt.lag(2, 100)") is None and rt.eval("rt.lag(3, 100)") is not None
    rt.run("rt.reset()")
    assert rt.eval("rt.lag(3, 100)") is None


# Curve ---------------------------------------------------------------------------

def test_the_curve_follows_waves_closer_and_smoother_than_lines(rt):
    curve = rt.eval("rt.curve")

    def f(t):
        return 60 * math.sin(1.1 * t) + 15 * math.sin(2.9 * t)

    rng, ts = random.Random(9), [0.0]
    while ts[-1] < 20:
        ts.append(ts[-1] + 0.05 + rng.random() * 0.02)
    got, line = [], []
    i = 1
    for n in range(60, 60 * 19):
        t = n / 60
        while ts[i + 1] < t:
            i += 1
        a, b, c, d = ts[i - 1:i + 3]
        got.append(curve(a, f(a), b, f(b), c, f(c), d, f(d), t) - f(t))
        line.append(f(b) + (f(c) - f(b)) * (t - b) / (c - b) - f(t))
    assert max(map(abs, got)) < 0.1 and max(map(abs, got)) < max(map(abs, line)) / 2

    def bend(e):
        return max(abs(x - 2 * y + z) for x, y, z in zip(e, e[1:], e[2:]))
    assert bend(got) < bend(line) / 2


def test_the_curve_goes_through_its_points_also_at_the_ends(rt):
    curve = rt.eval("rt.curve")
    assert curve(None, None, 1, 10, 2, 20, None, None, 1) == 10
    assert curve(None, None, 1, 10, 2, 20, None, None, 1.5) == pytest.approx(15)
    assert curve(0, 5, 1, 10, 2, 20, 3, 25, 2) == 20
    assert curve(1, 10, 1, 10, 1, 20, 2, 5, 1) == 20          # two with the same stamp


# The boat ------------------------------------------------------------------------

def _state(game, n, st, x):
    f = [""] * 22
    f[0:3] = ["boat", str(n), KEY]
    f[3:13] = [str(x), "0", "0", "0", "0", "0", "900", "0", "0", "0"]
    f[13], f[14], f[15], f[20] = "0", "1", f"{st:.3f}", "1"
    t = game.lua.table_from(f)
    t["from"], t["seq"], t["run"] = 3, n, 1
    game.eval("boat.handle")(t)


def test_a_boat_whose_stamps_step_back_is_not_held_still(game):
    """Told apart by the stamp, every state was refused until a second of
    silence had passed: from full speed to nothing (user 2026-12-10)."""
    _start(game, 2, False)
    remote = 'upval(boat.handle, "remote")["%s"]' % KEY
    for n in range(20):
        game.run(f"clock = {100 + n * 0.05}")
        _state(game, n + 1, 50 + n * 0.05, n * 45)
    for n in range(20, 40):
        game.run(f"clock = {100 + n * 0.05}")
        _state(game, n + 1, 50 + n * 0.05 - 0.3, n * 45)     # 0.3 s back, nothing lost
        assert game.eval(f"{remote}.buf[#{remote}.buf].x") == n * 45
    # One that was kept while loading and is handled now does not count.
    _state(game, 3, 50.1, 90)
    assert game.eval(f"{remote}.buf[#{remote}.buf].x") == 39 * 45


def test_a_boat_whose_lines_stop_runs_on_a_little_and_stays_there(game):
    """It ran on for half a second on the fitted line and then fell back 1.6 m."""
    _start(game, 2, False)
    game.run('buf = {} for n = 1, 20 do buf[n] = { st = n * 0.05, x = n * 45, y = 0, z = 0, pitch = 0, yaw = 0, roll = 0 } end')
    xs = [game.eval(f"boat.sample(buf, {1 + f / 60}).x") for f in range(0, 90)]
    assert all(b >= a - 1e-6 for a, b in zip(xs, xs[1:]))
    assert xs[-1] == pytest.approx(900 + 0.3 * 900, abs=5)


def test_a_far_creatures_old_still_pose_is_no_jitter(rt):
    heard, lag = rt.eval("rt.heard"), rt.eval("rt.lag")
    t = 100.0
    for n in range(600):
        t += 1 / 30
        heard(1, t - 50, t)
        if n % 20 == 0:
            heard(1, t - 50.4, t)               # sent together with a moving one
            heard(1, t - 50, t)
        lag(1, t)
    assert rt.eval("rt.delay")(1) == pytest.approx(0.16, abs=0.005)


def test_a_line_kept_while_loading_leaves_the_clock_alone(rt):
    heard, lag = rt.eval("rt.heard"), rt.eval("rt.lag")
    for n in range(60):
        heard(1, 60 + n / 30, 110 + n / 30)
        lag(1, 110 + n / 30)
    before = lag(1, 112)
    heard(1, 50, 100.8)                         # read before those, after a stall of 0.8 s
    assert lag(1, 112.02) == pytest.approx(before, abs=0.01)


def test_a_game_that_comes_back_with_a_clock_ahead_is_taken_at_once(rt):
    heard, lag = rt.eval("rt.heard"), rt.eval("rt.lag")
    for n in range(60):
        heard(1, 10 + n / 30, 110 + n / 30)
        lag(1, 110 + n / 30)
    t = 172.0                                   # a minute later; its new clock shows 22, not 12 + 60
    for n in range(30):
        heard(1, 22 + n / 30, t + n / 30)
        lag(1, t + n / 30)
    assert lag(1, t + 1) == pytest.approx(150 + 0.16, abs=0.05)
