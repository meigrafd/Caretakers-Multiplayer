"""props.lua: an object not loaded in this game (audit #66). With players
spread over the map a pose, weld or level for something far away is the
normal case, and each wrote a line to the always-on log; what was noted for
it (early, missing) never went, nor goneFrom with a reset. Now "not here" is
a debug line, a present object lacking its parent or module still logs, old
notes go with the 30 s housekeeping, and reset clears goneFrom."""
from test_props_index import SETUP

ABSENT = '''
dlogs = {}
local dbg = require("dbg")
dbg.on = true
dbg.sink = function(_, fmt, ...) dlogs[#dlogs + 1] = string.format(fmt, ...) end
wall = 1000
os.time = function() return wall end
sent = {}
props.init({ send = function() end, sendSure = function() end }, function(fmt, ...) logs[#logs + 1] = string.format(fmt, ...) end,
    function() return { Pawn = pawn } end, function() return clock end)
function pose(id) props.handle({ "prop", "1", id, "1", "2", "3", "0", "0", "0", "", "", "1", from = 2 }) end
function weld(id, pid) props.handle({ "weld", "1", id, pid, "Hull", "0", "0", "0", "0", "0", "0", from = 2 }) end
-- An index pass after a miss of id: found then, or a miss that is final.
function settle(id) props.findById(id) props.noteBegin() clock = clock + 2.1 for i = 1, 5 do step() end end
function up(name)
    local i = 1
    while true do
        local n, v = debug.getupvalue(props.reset, i)
        if not n then return nil end
        if n == name then return v end
        i = i + 1
    end
end
'''


def _setup(game):
    game.run(SETUP)
    game.run(ABSENT)
    game.run('step()')


def _logs(game, name="logs"):
    return list(game.eval(name).values())


def test_a_pose_for_something_not_here_is_a_debug_line(game):
    _setup(game)
    game.run('pose("-50")')
    assert not any("saknas här" in l for l in _logs(game))
    assert any("föremål -50 saknas här" in l for l in _logs(game, "dlogs"))


def test_old_notes_go_and_the_line_comes_again(game):
    _setup(game)
    game.run('pose("-51")')
    game.run('pose("-51")')
    assert sum("föremål -51 saknas här" in l for l in _logs(game, "dlogs")) == 1
    assert game.eval('up("early")["-51"] ~= nil') is True
    game.run('clock = clock + 31 wall = wall + 31 pcall(props.tick)')
    assert game.eval('up("early")["-51"]') is None and game.eval('up("missing")["-51"]') is None
    game.run('pose("-51")')
    assert sum("föremål -51 saknas här" in l for l in _logs(game, "dlogs")) == 2


def test_a_note_is_kept_within_its_time(game):
    _setup(game)
    game.run('pose("-52") clock = clock + 10 wall = wall + 31 pcall(props.tick)')
    assert game.eval('up("early")["-52"] ~= nil') is True


def test_a_weld_for_something_not_here_is_a_debug_line(game):
    _setup(game)
    game.run('settle("-53") weld("-53", "p/Game/Hull")')
    assert not any("svetsning -53" in l for l in _logs(game))
    assert any("svetsning -53" in l and "föremålet" in l for l in _logs(game, "dlogs"))


def test_a_weld_for_a_present_crate_without_its_parent_still_logs(game):
    _setup(game)
    game.run('''
        pc, owner = addThing(-54)
        owner.RootComponent = { IsValid = function() return true end }
        settle("-54")
        weld("-54", "p/Game/Hull")
    ''')
    assert any("svetsning -54" in l and "föräldern" in l for l in _logs(game))


def test_a_level_for_something_not_here_is_a_debug_line(game):
    _setup(game)
    game.run('settle("-55") props.handle({ "lvl", "1", "-55", "0=1.0", from = 2 }) settle("-55")')
    assert not any("nivå för -55" in l for l in _logs(game))
    assert any("nivå för -55" in l for l in _logs(game, "dlogs"))


def test_a_level_for_a_present_thing_without_a_module_still_logs(game):
    _setup(game)
    game.run('''
        pc, owner = addThing(-56)
        function owner:GetComponentByClass() return nil end
        settle("-56")
        props.handle({ "lvl", "1", "-56", "0=1.0", from = 2 })
    ''')
    assert any("nivå för -56: ingen modul här" in l for l in _logs(game))


def test_reset_clears_gone_from(game):
    _setup(game)
    game.run('props.handle({ "gone", "1", "-57", from = 3 })')
    # Before the fix reset did not touch it: it was no upvalue of reset.
    assert game.eval('up("goneFrom") ~= nil') is True
    assert game.eval('up("goneFrom")["-57"]') == 3
    game.run('props.reset()')
    assert game.eval('next(up("goneFrom"))') is None
