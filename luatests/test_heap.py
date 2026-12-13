"""heap.lua: the collector runs in portions after PORTION_KB of new garbage,
also does the full collections a long session needs, and times itself; and
parts.lua, the per-part timing of a module's tick."""

SETUP = '''
lines = {}
local LOG = require("log") LOG.debugOn = true LOG.sink = function(_, fmt, ...) lines[#lines + 1] = string.format(fmt, ...) end
'''


def test_the_heap_stays_bounded_in_small_portions(game):
    game.run(SETUP + '''
    heap = require("heap") heap.start()
    live = {} for i = 1, 20000 do live[i] = { i, "x" .. i } end
    heap.clean("test")
    base, top, ring, n = collectgarbage("count"), 0, {}, 0
    -- 60 frames a second for five minutes' worth of frames; some of what is
    -- made lives through a few portions and is only freed by a full one.
    for f = 1, 18000 do
        for k = 1, 60 do
            n = n + 1
            local u = setmetatable({ n .. "line" }, { __gc = function() end })
            if n % 20 == 0 then ring[(n // 20) % 2000] = u end
        end
        heap.step()
        top = math.max(top, collectgarbage("count"))
    end
    heap.log(0)
    ''')
    assert game.eval('top < base * 4 + 4096') is True
    line = game.eval('lines[#lines]')
    runs, full = game.eval('tonumber(("%s"):match("(%%d+) collections"))' % line), game.eval('tonumber(("%s"):match("%%((%%d+) full"))' % line)
    assert runs > 50 and 0 < full < runs / 4, line


def test_no_collection_before_a_portion_has_come(game):
    game.run(SETUP + 'heap = require("heap") heap.start() for i = 1, 100 do heap.step() end heap.log(0)')
    assert " 0 collections (0 full)" in game.eval('lines[#lines]')


def test_parts_names_the_slow_part_and_hands_on_errors(game):
    game.run(SETUP + '''
    clock = 10 os.clock = function() return clock end
    part = require("parts").new("props")
    ok1 = part("quick", function() clock = clock + 0.001 end)
    ok2, err = part("slow", function() clock = clock + 0.15 error("broken", 0) end)
    part.log() early = #lines
    clock = clock + 5 part.log()
    ''')
    assert game.eval('early') == 0
    assert game.eval('ok1') is True and game.eval('ok2') is False and game.eval('err') == "broken"
    assert "props parts" in game.eval('lines[1]') and "slow" in game.eval('lines[1]') and "/150" in game.eval('lines[1]')
    # The next round starts from nothing: no line while all is quick.
    game.run('part("quick", function() end) clock = clock + 6 part.log()')
    assert game.eval('#lines') == 1
