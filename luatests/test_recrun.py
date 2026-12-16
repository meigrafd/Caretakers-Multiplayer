"""recrun.lua: a recycler run by one game is seen running in the others (user
2026-12-15). Its pace is sent when a piece goes in, not while it runs down."""

SETUP = '''
clock, sent, mineRuns, sounds = 100, {}, true, 0
local function obj(t) function t:IsValid() return not self.dead end return t end
cls = obj({})
mill = obj({ CurrentSpeed = 0.1, IdleSpeed = 0, RecycleWorkThrownObject = obj({}),
    IsA = function(_, c) return c == cls end, GetFullName = function() return "BP_R_C /Game/P.Mill" end,
    GetFName = function() return { ToString = function() return "Mill" end } end,
    PlayRecycleAudio = function() sounds = sounds + 1 end })
comp = obj({ GetOwner = function() return mill end })
StaticFindObject = function(p)
    if p == "/Game/P.Mill" then return mill end
    if p:find("MasterRecycler", 1, true) then return cls end
end
found = comp
rec = require("recrun")
rec.init({ send = function(...) sent[#sent + 1] = table.concat({ ... }, "|") end }, function() return clock end,
    { wire = function(id) return id end, findById = function() return found end }, function() return "-301" end)
list = { { actor = "/Game/P.Mill", recycler = true }, { actor = "/Game/P.Fab" } }
function runs() return mineRuns end
function at(v, dt) mill.CurrentSpeed = v clock = clock + (dt or 1) rec.tick(list, runs) end
function got(v) return rec.handle({ "recrun", "1", "-301", v, from = 2 }, runs) end
'''


def test_one_line_per_piece_none_while_it_runs_down_or_idles(game):
    game.run(SETUP + "at(0.1) at(0.52) at(0.25) at(0.15) at(0.12) at(0.1) at(0.1)")
    assert game.eval("#sent") == 1
    assert game.eval("sent[1]") == "recrun|-301|0.52"
    game.run("at(0.52)")
    assert game.eval("#sent") == 2


def test_the_copy_of_a_job_run_elsewhere_sends_nothing(game):
    game.run(SETUP + "mineRuns = false at(0.52)")
    assert game.eval("#sent") == 0


def test_the_copy_shows_the_pace_with_its_sound(game):
    game.run(SETUP + 'mineRuns = false got("0.52")')
    assert game.eval("mill.CurrentSpeed") == 0.52 and game.eval("sounds") == 1
    game.run('mill.CurrentSpeed = 0.9 got("0.40")')     # never slowed down
    assert game.eval("mill.CurrentSpeed") == 0.9 and game.eval("sounds") == 1


def test_a_pace_shown_here_is_not_sent_back_when_the_machine_becomes_mine(game):
    game.run(SETUP + 'mineRuns = false got("0.52") mineRuns = true at(0.25)')
    assert game.eval("#sent") == 0


def test_my_own_job_bad_lines_and_a_machine_not_loaded_change_nothing(game):
    game.run(SETUP + 'got("0.52") mineRuns = false got("nan") got("x") got("99") got("-1") found = nil got("0.5")')
    assert game.eval("mill.CurrentSpeed") == 0.1
    assert game.eval('got(nil)') is True


def test_machines_hands_the_line_on_but_not_its_own(game):
    from test_machines import _machines
    m = _machines(game, 2, loaded=True)
    game.run('seen = 0 package.loaded.recrun.handle = function() seen = seen + 1 return true end')
    assert m.handle(game.eval('{ "recrun", 1, "-301", "0.5", from = 2 }'))
    assert m.handle(game.eval('{ "recrun", 1, "-301", "0.5", from = 1 }'))
    assert game.eval("seen") == 1
