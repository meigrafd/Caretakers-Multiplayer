"""bolts.lua: lightning strikes where the host's does."""
import pytest

from conftest import table

SETUP = '''
clock, HOST, SENT, SPAWNED, CLOUDS, HOOKS, CLASS = 100, true, {}, {}, {}, {}, true
local yes = function() return true end
package.loaded.native = { onCall = function(p, fn) if not CLASS then return false end HOOKS[#HOOKS + 1] = { p, fn } return true end,
    all = function(c) assert(c == "BP_CloudMask_Object_Voyage_C") return CLOUDS end }
package.loaded.assets = { want = function() end, failed = function() return false end }
package.loaded.faults = { fold = function(_, _, err) error(err) end }
GS = { BeginDeferredActorSpawnFromClass = function(_, ctx, cls, at, coll) local a = { X = at.Translation.X, Y = at.Translation.Y, ElectricityAmount = 200 } SPAWNED[#SPAWNED + 1] = a return a end,
    FinishSpawningActor = function(_, a) a.done = a.ElectricityAmount if TOLD then TOLD() end end }
StaticFindObject = function(p) if p:find("GameplayStatics") then return GS end if p:find("BP_Lightning_Object_Voyage") then return CLASS and { IsValid = yes } or nil end end
PAWN = { IsValid = yes }
bolts = require("bolts")
bolts.init({ HOST = 1, send = function(...) SENT[#SENT + 1] = table.concat({ ... }, "|") end }, function() return { Pawn = PAWN } end,
    function() return clock end, function() return HOST end)
function bolt(addr, x, y) return { IsValid = yes, GetAddress = function() return addr end, K2_GetActorLocation = function() return { X = x, Y = y, Z = 50 } end } end
'''


@pytest.fixture
def b(game):
    game.run(SETUP)
    return game


def test_the_host_tells_each_strike_once(b):
    b.run('CLASS = false bolts.tick() CLASS = true bolts.tick()')
    assert b.eval('#HOOKS') == 0                     # the class comes with the first cloud: asked again later
    b.run('clock = clock + 6 bolts.tick() clock = clock + 6 bolts.tick()')
    assert b.eval('#HOOKS') == 1
    b.run('f = HOOKS[1][2] f(bolt(7, 1200.4, -90)) f(bolt(7, 1200.4, -90)) f(bolt(8, 5, 6)) clock = clock + 60 f(bolt(7, 1, 2))')
    assert table(b.eval('SENT')) == ["wbolt|1200|-90", "wbolt|5|6", "wbolt|1|2"]


def test_a_guests_clouds_are_quiet_and_the_hosts_strikes_are_made(b):
    b.run('HOST = false CLOUDS = { { IsValid = function() return true end, LightningTimer = 3 } } bolts.tick()')
    assert b.eval('CLOUDS[1].LightningTimer') == 1e9 and b.eval('#HOOKS') == 0
    b.run('TOLD = function() bolts.struck(bolt(9, 1, 1)) end '
          'bolts.handle({ "wbolt", 0, "1200", "-90", from = 1 }) bolts.handle({ "wbolt", 0, "1", "1", from = 3 }) bolts.tick() bolts.tick()')
    assert b.eval('#SPAWNED') == 1 and b.eval('SPAWNED[1].X') == 1200 and b.eval('SPAWNED[1].Y') == -90
    assert b.eval('SPAWNED[1].done') == 0            # it charges no lightning rod here: the host's has
    assert b.eval('#SENT') == 0


def test_strikes_wait_for_their_class_and_do_not_pile_up(b):
    b.run('HOST, CLASS = false, false for i = 1, 50 do bolts.handle({ "wbolt", 0, "1", "1", from = 1 }) end for i = 1, 60 do bolts.tick() end')
    assert b.eval('#SPAWNED') == 0
    b.run('for i = 1, 50 do bolts.handle({ "wbolt", 0, "1", "1", from = 1 }) end CLASS = true for i = 1, 60 do bolts.tick() end')
    assert b.eval('#SPAWNED') == 20


def test_the_host_makes_no_strike_of_a_guest(b):
    b.run('bolts.handle({ "wbolt", 0, "1", "1", from = 2 }) bolts.tick()')
    assert b.eval('#SPAWNED') == 0
