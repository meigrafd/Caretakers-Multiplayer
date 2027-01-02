"""waves.lua: the same sea and the same clouds for everybody."""
import pytest

from conftest import table

SETUP = '''
clock, HOST, SENT, SET, WORLD, GENS = 100, true, {}, {}, 500, {}
local yes = function() return true end
WIND = 172
local water = { IsValid = yes, GetWaterTimeSeconds = function() return SET[#SET] and SET[#SET] >= 0 and SET[#SET] or WORLD end }
package.loaded.native = { first = function(c) if c == "WaterSubsystem" then return water end return { CurrentWind = { Direction = WIND } } end, hold = function(o) return o end, held = function(o) return o end,
    all = function(c) if c == "Ultra_Dynamic_Sky_C" then return { SKY } end assert(c == "VoyageGerstnerWaterWaveGenerator") return GENS end }
StaticFindObject = function() return { GetTimeSeconds = function() return WORLD end } end
function gen(name, p, n, l, d) local g = { IsValid = yes, GetFullName = function() return "X " .. name end, WindAnglePrev = p, WindAngleNext = n, WindLerp = l, WindLerpDir = d } GENS[#GENS + 1] = g return g end
waves = require("waves")
waves.init({ HOST = 1, send = function(...) SENT[#SENT + 1] = table.concat({ ... }, "|") end }, function() return clock end, function() return HOST end, function(v) SET[#SET + 1] = v if DLL == false then return nil, "no" end return DLL ~= "looking" end)
function go(s) for _ = 1, s * 50 do clock, WORLD = clock + 0.02, WORLD + 0.02 waves.tick() waves.frame() end end
function sea(t, p, n, l, d, from) waves.handle({ "sea", 0, tostring(t), p, n, l, d, from = from or 1 }) end
'''


@pytest.fixture
def w(game):
    game.run(SETUP)
    return game


def test_the_host_tells_its_clock_and_where_its_waves_come_from(w):
    w.run('gen("Lake", 1, 2, 0, -1) gen("WW_GerstnerWaves_Ocean:WaterWaves", -177.3383, 172.659, 1, 1) go(5)')
    sent = table(w.eval("SENT"))
    assert len(sent) == 3 and sent[0] == "sea|500.020|-177.338|172.659|1.0000|1|"
    assert w.eval("#SET") == 0                                   # the host's sea runs by its own clock


def test_a_guests_sea_runs_by_the_hosts_clock(w):
    w.run("HOST = false go(1)")
    assert w.eval("#SET") == 0                                   # nothing heard yet: its own
    w.run("sea(WORLD + 50) go(1)")
    assert abs(w.eval("SET[#SET] - WORLD") - 49.87) < 1e-6
    # The words come later or sooner: the soonest counts, and it is drawn there, not set.
    w.run("sea(WORLD + 49.7) go(1)")
    assert abs(w.eval("SET[#SET] - WORLD") - 49.87) < 1e-6
    w.run("sea(WORLD + 50.5) A = SET[#SET] - WORLD go(1) B = SET[#SET] - WORLD go(5) C = SET[#SET] - WORLD")
    assert 0.24 < w.eval("B - A") < 0.26 and abs(w.eval("C") - 50.37) < 1e-6
    w.run("sea(WORLD + 50.5, nil, nil, nil, nil, 3) sea(20) go(0.1)")     # the host's world came anew: at once
    assert abs(w.eval("SET[#SET]") - 20) < 0.3
    w.run("waves.reset() N = #SET go(2)")
    assert w.eval("SET[N]") == -1 and w.eval("#SET") == w.eval("N")      # its own again


def test_without_the_dll_it_keeps_its_own_clock(w):
    w.run("HOST, DLL = false, false sea(600) go(2)")
    assert w.eval("#SET") == 1


def test_a_guests_waves_come_from_where_the_hosts_do(w):
    w.run('HOST = false g = gen("Ocean", -167.86, -178.157, 1, 1) sea(600, "-177.338", "172.659", "1.0000", "1") go(0.1)')
    # The fade a little off its end, or the game would not build them anew.
    assert [w.eval("g." + k) for k in ("WindAnglePrev", "WindAngleNext", "WindLerp", "WindLerpDir")] == [-177.338, 172.659, 0.99, 1]
    w.run('g.WindLerp = 1 sea(602, "-177.338", "172.659", "1.0000", "1") go(0.1)')
    assert w.eval("g.WindLerp") == 1                             # the same already
    w.run('sea(604, "-177.338", "160", "0.0000", "-1") go(0.1)')
    assert w.eval("g.WindAngleNext") == 172.659                  # another wind here: -177 is 11 degrees from 172
    w.run('WIND = 179 sea(604, "-177.338", "160", "0.0000", "-1") go(0.1)')
    assert w.eval("g.WindAngleNext") == 160 and w.eval("g.WindLerp") == 0.01 and w.eval("g.WindLerpDir") == -1


def test_degrees_between_two_directions(w):
    assert [w.eval(f"waves.apart({a}, {b})") for a, b in ((-177, 173), (10, 350), (0, 180), (-90, -80))] == [10, 20, 180, 10]


def test_the_clouds_are_where_the_hosts_are(w):
    w.run('function v(x, y, z) return { X = x, Y = y, Z = z } end SKY = { ["Clouds Position"] = v(-843857.04, 437494.4, -333413), ["Fog Position"] = v(1, 2, 3), ["Clouds B Time"] = 18.523 } go(1)')
    line = table(w.eval("SENT"))[0].split("|")[6]
    assert line == "-843857,437494,-333413,18.5230,1,2,3"
    w.run('HOST = false waves.reset() SKY = { ["Clouds Position"] = v(0, 0, 0), ["Fog Position"] = v(0, 0, 0), ["Clouds B Time"] = 10 } P = SKY["Clouds Position"] '
          'waves.handle({ "sea", 0, "600", "", "", "", "", "%s", from = 1 }) go(0.1)' % line)
    assert [w.eval("P." + k) for k in "XYZ"] == [-843857, 437494, -333413] and w.eval('SKY["Clouds B Time"]') == 18.523
    assert w.eval('SKY["Fog Position"].X') == 0                  # hardly off: left alone
    w.run('P.X = P.X + 900 waves.handle({ "sea", 0, "602", "", "", "", "", "%s", from = 1 }) waves.handle({ "sea", 0, "602", "", "", "", "", "1,2", from = 1 }) go(0.1)' % line)
    assert w.eval("P.X") == -842957


def test_it_waits_while_the_dll_looks_for_the_clock(w):
    w.run('HOST, DLL = false, "looking" sea(600) go(1) n = #SET DLL = true go(1)')
    assert w.eval("n") == 50 and w.eval("#SET") == 100          # asked every frame, set once it is found
    assert abs(w.eval("SET[#SET] - WORLD") - (600 - 0.13 - 500)) < 0.1


def test_without_the_dll_the_clouds_and_the_direction_follow_all_the_same(w):
    w.run("""waves.init({ HOST = 1, send = function() end }, function() return clock end, function() return false end)
        g = gen("Ocean", 1, 172, 0, -1) sea(600, "-177.0", "172.0", "1", "1") go(1)""")
    assert w.eval("g.WindAnglePrev") == -177 and w.eval("#SET") == 0


LONG = """
-- hours at 20 frames a second: the host's clock, a guest's that runs slow by a part of it, and the host's word
-- every 2 s, 30 to 150 ms on its way. Every 20 minutes the guest's game hangs for a while: no frame, its clock
-- stands still, and the words of that time come all at once. Gives the largest distance from the host's clock
-- and how long it was more than 0.35 s off after a hang.
function evening(hours, slow, hang)
    HOST = false
    local host, said, due, worst, seed, long, since = 1000, 0, {}, 0, 7, 0, nil
    for i = 1, hours * 72000 do
        host, clock = host + 0.05, clock + 0.05
        local hangs = i > 1000 and i % 24000 < hang * 20
        if host - said >= 2 then
            said = host
            seed = (seed * 16807) % 2147483647
            due[#due + 1] = { at = host + 0.03 + 0.12 * seed / 2147483647, t = host }
        end
        if not hangs then
            WORLD = WORLD + 0.05 * (1 - slow)
            while due[1] and host >= due[1].at do sea(table.remove(due, 1).t) end
            waves.tick() waves.frame()
            if i > 200 then
                local d = math.abs(SET[#SET] - host)
                if d > 0.35 then since = since or host long = math.max(long, host - since + 0.05) else since = nil end
                if not since then worst = math.max(worst, d) end
            end
            SET = { SET[#SET] }
        end
    end
    return worst, long
end
"""


@pytest.mark.parametrize("slow, hang", [(0, 0), (0.003, 0), (0.003, 0.5), (0.003, 1.5), (0.003, 5)])
def test_it_does_not_drift_in_a_long_session(w, slow, hang):
    """Told every 2 s: a clock that loses 11 s an hour stays within a third of a second of the host's (0.13 s of
    it are meant, BEHIND), and after the game hung the sea is the host's again within three seconds."""
    w.run(LONG + f"worst, long = evening(1, {slow}, {hang})")
    assert w.eval("worst") < 0.36 and w.eval("long") <= (3 if hang else 0)
