"""boat.lua over long frames (Bemno, upstream 2026-12-27): the game counts at most
50 ms of a frame, and what its clock lost came back as one step of the followed
boat; and a boat whose driver's game hung was thrown back to the late state."""
import pytest

from test_boat_follow_cost import SETUP

CLOCK = SETUP + '''
FC = find("FC")
rt = 0
FC.gs = { IsValid = function() return true end, GetRealTimeSeconds = function() return rt end }
PAWN.IsValid = PAWN.IsValid or function() return true end
pcHere = { Pawn = PAWN, IsValid = function() return true end }
boat.init(net, function() end, function() return pcHere end, function() return clock end, false)
function pass(seconds) clock = clock + seconds rt = rt + math.min(seconds, 0.05) FC.update() end
worst = 0
function steady(n, seconds)
    for i = 1, n do
        local a = FC.t
        pass(type(seconds) == "function" and seconds(i) or seconds)
        worst = math.max(worst, math.abs(FC.t - a - (type(seconds) == "function" and seconds(i) or seconds)))
    end
end
'''


def test_every_second_frame_long_loses_no_time(game):
    game.run(CLOCK + 'pass(0.016) steady(60, 0.016) steady(200, function(i) return i % 2 == 0 and 0.08 or 0.016 end)')
    assert game.eval("worst") < 0.002
    assert game.eval("math.abs(FC.t - clock)") < 0.05


EASE = SETUP + '''
FC = find("FC")
function course(n) local b = {} for i = 1, n do b[i] = { st = i * 0.05, x = i * 40, y = 0 } end return b end   -- 8 m/s
function run(places)       -- one per frame of 20 ms
    local e, out = nil, {}
    for i, x in ipairs(places) do
        local p = { x = x, y = 0 }
        e = FC.eased(e, p, course(20), i * 0.02)
        out[i] = p.x
    end
    return out
end
'''


def test_a_state_behind_the_course_is_reached_gradually(game):
    game.run(EASE)
    game.run('''
        places = {}
        for i = 1, 200 do places[i] = i * 16 - (i > 50 and 200 or 0) end    -- thrown back 2 m at frame 51
        out = run(places)
    ''')
    steps = [game.eval(f"out[{i + 1}] - out[{i}]") for i in range(1, 200)]
    assert min(steps) > 8 and max(steps) < 24                # on along its course all the time
    assert game.eval("out[200] - places[200]") == pytest.approx(0, abs=2)


def test_a_real_move_and_an_even_course_are_left_alone(game):
    game.run(EASE)
    game.run('''
        places = {}
        for i = 1, 40 do places[i] = i * 16 + (i > 20 and 1200 or 0) end
        out = run(places)
        same = true
        for i = 1, 40 do same = same and out[i] == places[i] end
    ''')
    assert game.eval("same")
