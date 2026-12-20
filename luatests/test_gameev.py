"""gameev.lua: the game's own call for something a module looks at every so
often (a ladder dropped, the phone ringing, a rocket's hatch) makes that
module look at once; the regular looks stay."""
from conftest import SCRIPTS

SETUP = r'''
logs, hooked, order, soon, LOADED, ADDR, DLL = {}, {}, {}, {}, {}, {}, true
package.loaded.native = { hooks = function() return DLL end,
    onCall = function(path, fn) hooked[path] = (hooked[path] or 0) + 1 order[path] = fn return true end }
for _, m in ipairs({ "ladders", "phone", "hoop", "terminals", "lamp", "rocket" }) do
    package.loaded[m] = { soon = function() soon[m] = (soon[m] or 0) + 1 end }
end
StaticFindObject = function(path)
    local cls = path:match("%.([%w_]+):")
    if not LOADED[cls] then return nil end
    return { IsValid = function() return true end, GetAddress = function() return ADDR[cls] or 1 end }
end
GE = require("gameev")
GE.init(function(fmt, ...) logs[#logs + 1] = string.format(fmt, ...) end)
function fn(name) for p, f in pairs(order) do if p:match("[^:]+$") == name then return f end end end
function count() local n = 0 for _ in pairs(hooked) do n = n + 1 end return n end
'''


def test_a_call_is_hooked_when_its_class_is_loaded_and_only_once(game):
    game.run(SETUP)
    game.run('GE.tick(1)')
    assert game.eval('count()') == 0
    game.run('LOADED.BP_Rocket_Functional_C = true GE.tick(5) ')
    assert game.eval('count()') == 0                        # not asked every tick
    game.run('GE.tick(11) GE.tick(21)')
    assert game.eval('count()') == 11                       # three hatches, the door, the capsule, six of the console
    assert all(n == 1 for n in game.eval('hooked').values())
    game.run('GE.reset() GE.tick(30)')                      # the next world, the class still loaded
    assert all(n == 1 for n in game.eval('hooked').values())
    game.run('ADDR.BP_Rocket_Functional_C = 7 GE.reset() GE.tick(40)')
    assert all(n == 2 for n in game.eval('hooked').values())


def test_a_call_heard_makes_its_module_look_at_once(game):
    game.run(SETUP)
    game.run('for _, w in ipairs(GE.CFG.WATCH) do LOADED[w[2]:match("%.([%w_]+):")] = true end GE.tick(1)')
    assert game.eval('count()') == game.eval('#GE.CFG.WATCH')
    game.run('fn("Extend")({}) fn("StartRinging")({}) fn("StopRinging")({}) fn("ToggleDoor")({})')
    assert dict(game.eval('soon').items()) == {"ladders": 1, "phone": 2, "rocket": 1}
    game.run('GE.reset()')
    assert any("StartRinging 1" in l and "Extend 1" in l for l in game.eval('logs').values())


def test_without_the_dll_nothing_is_hooked(game):
    game.run(SETUP)
    game.run('DLL = false LOADED.BP_Ladder_Extendable_C = true GE.tick(1) GE.tick(20)')
    assert game.eval('count()') == 0


def test_every_module_named_can_look_at_once():
    for mod in ("ladders", "phone", "hoop", "terminals", "lamp", "rocket"):
        assert "function M.soon()" in (SCRIPTS / (mod + ".lua")).read_text(encoding="utf-8"), mod


JOURNAL = r'''
asked, CALLS, LOST = {}, {}, 0
package.loaded.native.journalOn = function(level, window, rare) asked[#asked + 1] = { level, window, rare } return true end
package.loaded.native.journal = function() local c, l = CALLS, LOST CALLS, LOST = {}, 0 return c, l, 0 end
package.loaded.log.debugOn = true
package.loaded.log.sink = function(_, fmt, ...) logs[#logs + 1] = string.format(fmt, ...) end
os.time = function() return 1000000 end
function lines(what) local n, last = 0, nil for _, l in pairs(logs) do if l:find(what, 1, true) then n, last = n + 1, l end end return n, last end
'''


def test_seldom_game_calls_are_written_with_their_time(game):
    game.run(SETUP + JOURNAL)
    game.run('GE.tick(1)')
    assert game.eval('asked[1][1]') == 2 and game.eval('asked[1][2]') == 60 and game.eval('asked[1][3]') == 3
    game.run('CALLS = { { 4.0, "BP_Rocket_C:OnRequestLaunchSequence", "Rocket_1" }, { 1.0, "BP_Door_C:Open", "Door_7" },'
             ' { 1.0, "BP_Door_C:Open", "Door_7" } } GE.tick(7)')
    last = game.eval('select(2, lines("game calls: "))')
    assert "BP_Rocket_C:OnRequestLaunchSequence (Rocket_1)" in last
    assert "BP_Door_C:Open (Door_7) x2" in last
    # Three seconds between the two, as the DLL said.
    t = [p.strip()[:8] for p in last.split("game calls: ")[1].split(", ")]
    assert (int(t[1][-2:]) - int(t[0][-2:])) % 60 == 3
    # Not asked more often than EVERY.
    game.run('CALLS = { { 0.1, "A:B", "C" } } GE.tick(8)')
    assert game.eval('#CALLS') == 1
    game.run('GE.tick(13)')
    assert game.eval('#CALLS') == 0


def test_lost_calls_are_said_and_the_journal_is_off_without_debug_lines(game):
    game.run(SETUP + JOURNAL)
    game.run('GE.tick(1) LOST = 7 GE.tick(7)')
    assert game.eval('(lines("7 more than the DLL keeps"))') == 1
    game.run('GE.reset()')
    assert game.eval('(lines("0 written, 0 of weather and sky left out, 7 lost"))') == 1
    game.run('package.loaded.log.debugOn = false GE.tick(20)')
    assert game.eval('asked[#asked][1]') == 0
    game.run('CALLS = { { 0.1, "A:B", "C" } } GE.tick(40)')
    assert game.eval('#CALLS') == 1


def test_many_calls_go_in_lines_of_a_few(game):
    game.run(SETUP + JOURNAL)
    game.run('GE.tick(1) for i = 1, 30 do CALLS[i] = { 1, "A:F" .. i, "O" } end GE.tick(7)')
    assert game.eval('(lines("game calls: "))') == 1 + 3      # the start line, 12 + 12 + 6


def test_weather_calls_are_left_out_and_counted(game):
    game.run(SETUP + JOURNAL)
    game.run('GE.tick(1) CALLS = { { 1, "Ultra_Dynamic_Weather_C:Update Rain", "W" }, { 1, "BP_Module_Generic_Switch_C:Toggle", "S" },'
             ' { 1, "UDS_Occlusion_Portal_C:X", "P" } } GE.tick(7)')
    last = game.eval('select(2, lines("game calls: "))')
    assert "Switch_C:Toggle (S)" in last and "Ultra_Dynamic" not in last and "UDS_" not in last
    game.run('GE.reset()')
    assert game.eval('(lines("1 written, 2 of weather and sky left out"))') == 1
