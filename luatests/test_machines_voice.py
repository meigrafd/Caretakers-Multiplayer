"""machines.lua: the debug line about a fabricator's sound. Its working sound
was missing for the host (user 2026-12-15 and 2026-12-20: only the first job
had sound, minutes later it was back by itself), and the line written then
said "plays true" for both of its sounds while nothing was heard. The line
now carries everything that steers the sound (read live 2026-12-20: the
module's state and workload, each sound's play state and the parameters the
game has set on it) and is written when any of it changes."""

SETUP = '''
local function name(s) return { ToString = function() return s end } end
local function at(x) return function() return { X = x, Y = 0, Z = 0 } end end
local function valid(t) t.IsValid = function() return true end return t end
local function param(n, kind, v)
    return { ParamName = name(n), ParamType = kind, BoolParam = kind == 1 and v, IntParam = kind == 2 and v or 0,
             FloatParam = kind == 3 and v or 0 }
end
-- The game's own: module state, power, work intensity on the ejector; none on the emitter.
STATE, POWER, WORK, PLAY, PRINTING, PAUSED = 2, true, 0, 0, false, false
EJECTOR = valid({ GetPlayState = function() return PLAY end })
setmetatable(EJECTOR, { __index = function(_, k)
    if k == "InstanceParameters" then
        return { param("ModuleState", 2, STATE), param("PowerState", 1, POWER), param("WorkIntensity", 3, WORK),
                 param("Wave", 7, 0) }
    end
end })
EMITTER = valid({ GetPlayState = function() return 0 end, InstanceParameters = {} })
MODULE = valid({})
setmetatable(MODULE, { __index = function(_, k)
    if k == "ModuleState" or k == "DesiredModuleState" then return STATE end
    if k == "bHasPower" then return POWER end
    if k == "WorkloadVisualization" then return WORK end
end })
FABC = valid({ GetFullName = function() return "C /Game/P.Fab.FC" end, GetQueueLength = function() return 0 end,
               CurrentFabricationId = 7 })
FABC.ItemQueue = { GetArrayNum = function() return 0 end }
FAB = valid({ K2_GetActorLocation = at(0), GetFullName = function() return "BP_Module_Fabricator_C /Game/P.Fab" end,
              GetFName = function() return name("Fab") end, IsA = function() return false end,
              GetClass = function() return { GetFName = function() return name("BP_Module_Fabricator_C") end } end,
              ModuleComponent = MODULE, AudioEmitter = EMITTER, AudioEjector = EJECTOR })
setmetatable(FABC, { __index = function(_, k) if k == "bPaused" then return PAUSED end end })
setmetatable(FAB, { __index = function(_, k) if k == "IsPrinting" then return PRINTING end end })
FABC.GetOwner = function() return FAB end
StaticFindObject = function(path)
    if path == "/Game/P.Fab" then return FAB elseif path == "/Game/P.Fab.FC" then return FABC end
    return valid({ path = path })
end
FindObjects = function(_, cls) if cls == "VoyageFabricatorComponent" then return { FABC } end return {} end
RegisterHook = function() end
package.loaded.slots = { take = function() return true end }
lines, errors = {}, {}
log = require("log")
oldSink, oldDebug = log.sink, log.debugOn
log.sink = function(level, fmt, ...)
    local l = string.format(fmt, ...)
    if level == "error" then errors[#errors + 1] = l end
    if level == "debug" and l:find("^machines: fabricator") then lines[#lines + 1] = l end
end
log.debugOn = true
CLOCK = 0
local fakeNet = setmetatable({ send = function() end }, { __index = package.loaded.net })
package.loaded.machines = nil
MACH = require("machines")
MACH.init(fakeNet, log, function() return { Pawn = { K2_GetActorLocation = at(300) } } end, function() return CLOCK end,
    { findById = function() return nil end, wire = function(id) return id end, parkIfUnsure = function() return false end },
    { idOfActor = function() return "-301" end, modulesNamed = function() return {} end }, true)
function step() CLOCK = CLOCK + 5 MACH.tick() end
function said() local t = table.concat(lines, "; ") lines = {} return t end
'''


def _fab(game):
    net = game.require("net")
    net.init("main")
    game.write_in("steam|0|slot|1|8\n")
    net.receive()
    game.run(SETUP)
    game.run('step()')
    assert game.eval('said()') == ""                    # idle at the first look: nothing


def _clean(game):
    game.run('log.sink, log.debugOn = oldSink, oldDebug')


def test_the_line_says_what_steers_the_sound(game):
    _fab(game)
    game.run('PRINTING, WORK = true, 1 step()')
    assert game.eval('said()') == (
        "machines: fabricator Fab printing true (job 7, paused false, module on wanted on power true workload 1.00, "
        "emitter playing, ejector playing ModuleState=2 PowerState=true WorkIntensity=1, 3 m from me, runs here: true)")
    assert game.eval('#errors') == 0
    _clean(game)


def test_a_sound_that_stops_while_the_job_runs_is_a_line(game):
    """What the old line could not tell: printing and the pause stay as they
    are, the module's own sound stops, or the game takes its work intensity
    back. Each is a change, each is written once."""
    _fab(game)
    game.run('PRINTING, WORK = true, 1 step() said()')
    game.run('step()')
    assert game.eval('said()') == ""                    # nothing changed: no line
    game.run('PLAY = 1 step()')
    assert "ejector stopped ModuleState=2 PowerState=true WorkIntensity=1," in game.eval('said()')
    game.run('PLAY, WORK = 0, 0 step()')
    line = game.eval('said()')
    assert "printing true" in line and "workload 0.00" in line and "ejector playing ModuleState=2 PowerState=true WorkIntensity=0," in line
    game.run('STATE, POWER = 1, false step()')
    assert "module standby wanted standby power false" in game.eval('said()')
    game.run('step() step()')
    assert game.eval('said()') == ""
    _clean(game)


def test_a_read_that_fails_is_one_error_line(game):
    _fab(game)
    game.run('EJECTOR.GetPlayState = function() error("no such function") end PRINTING = true')
    game.run('step() step() step()')
    assert game.eval('said()') == ""
    assert game.eval('#errors') == 1
    assert game.eval('errors[1]').startswith("machines: a fabricator's sound could not be read:")
    _clean(game)
