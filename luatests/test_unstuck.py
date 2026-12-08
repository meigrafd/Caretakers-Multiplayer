"""Pause menu "Free a stuck boat" (user 2026-12-08: the barge's bow wedged
under a quay railing). boat.unstuck lifts the boat this game drives and sets
it back against its bow, level and at rest; the menu row asks first and acts
on a second click within a few seconds."""
import math

from conftest import SCRIPTS

BOAT = '''
package.preload.UEHelpers = function() return {} end
function LoopInGameThreadWithDelay() end
logs = {}
net = { HOST = 1, me = 1 }
function net.send() end
function net.sendTo() end
CLASS = { IsValid = function() return true end }
function StaticFindObject(path)
    if path == "/Script/Voyage.VoyageBoatPawn" then return CLASS end
end
function FName(s) return s end
moved, vel = nil, nil
ROOT = {
    K2_GetComponentLocation = function() return { X = 1000, Y = 2000, Z = 300 } end,
    K2_GetComponentRotation = function() return { Pitch = 5, Yaw = 90, Roll = 1 } end,
    SetPhysicsLinearVelocity = function(_, v) vel = v end,
    SetPhysicsAngularVelocityInDegrees = function() end,
}
BOATPAWN = {
    RootComponent = ROOT,
    IsValid = function() return true end,
    GetClass = function() return { GetFName = function() return { ToString = function() return "BP_Boat_Barge_C" end } end } end,
    IsA = function(_, c) return c == CLASS end,
    GetComponentByClass = function() return nil end,
    GetFullName = function() return "BP_Boat_Barge_C /Game/World.Barge_1" end,
    K2_TeleportTo = function(_, loc, rot) moved = { loc = loc, rot = rot } return true end,
    K2_SetActorLocationAndRotation = function(_, loc, rot) moved = { loc = loc, rot = rot } end,
}
PC = { Pawn = nil }
boat = require("boat")
boat.reset()
boat.init(net, function(fmt, ...) logs[#logs + 1] = string.format(fmt, ...) end, function() return PC end,
    function() return 100 end, true)
'''


def test_not_at_a_helm_nothing_moves(game):
    game.run(BOAT)
    assert game.eval("boat.unstuck()") == "nodrive"
    game.run("PC.Pawn = { IsValid = function() return true end, IsA = function() return false end,"
             " GetClass = BOATPAWN.GetClass }")
    assert game.eval("boat.unstuck()") == "nodrive"
    assert game.eval("moved") is None


def test_the_driven_boat_is_lifted_and_set_back_level(game):
    game.run(BOAT)
    game.run("PC.Pawn = BOATPAWN")
    assert game.eval("boat.unstuck()") == "ok"
    x, y, z = (game.eval("moved.loc." + k) for k in "XYZ")
    # Yaw 90: the bow points to +Y, so the boat goes 500 cm to -Y, 200 cm up.
    assert math.isclose(x, 1000, abs_tol=0.01) and math.isclose(y, 1500, abs_tol=0.01) and z == 500
    assert (game.eval("moved.rot.Pitch"), game.eval("moved.rot.Yaw"), game.eval("moved.rot.Roll")) == (0, 90, 0)
    assert game.eval("vel.X") == 0 and game.eval("vel.Z") == 0
    assert any("lossad från menyn" in l for l in game.eval("logs").values())


def test_a_failed_move_says_so(game):
    game.run(BOAT)
    game.run("BOATPAWN.K2_TeleportTo = function() error('nope') end "
             "BOATPAWN.K2_SetActorLocationAndRotation = function() error('nope') end PC.Pawn = BOATPAWN")
    assert game.eval("boat.unstuck()") == "fail"


MENU = '''
package.preload.UEHelpers = function() return {} end
function LoopInGameThreadWithDelay() end
calls = 0
package.loaded.boat = { unstuck = function() calls = calls + 1 return RESULT end }
RESULT = "ok"
package.loaded.pausemenu = nil
PM = require("pausemenu")
PM.init(function() end, function() end, { role = function() return "host" end })
T = require("text")
'''


def test_the_row_asks_first_then_moves(game):
    game.run(MENU)
    assert game.eval('PM.labelOf("unstuck")') == game.eval('T("unstuck")')
    game.run("PM.unstuckClick()")
    assert game.eval("calls") == 0
    assert game.eval('PM.labelOf("unstuck")') == game.eval('T("unstuck_confirm")')
    game.clock += 1
    game.run("PM.unstuckClick()")
    assert game.eval("calls") == 1
    assert game.eval('PM.labelOf("unstuck")') == game.eval('T("unstuck_ok")')
    game.clock += 6
    assert game.eval('PM.labelOf("unstuck")') == game.eval('T("unstuck")')


def test_a_second_click_too_late_only_asks_again(game):
    game.run(MENU)
    game.run("PM.unstuckClick()")
    game.clock += 5
    game.run("PM.unstuckClick()")
    assert game.eval("calls") == 0
    assert game.eval('PM.labelOf("unstuck")') == game.eval('T("unstuck_confirm")')


def test_not_driving_is_shown(game):
    game.run(MENU)
    game.run('RESULT = "nodrive" PM.unstuckClick()')
    game.clock += 1
    game.run('PM.unstuckClick()')
    assert game.eval('PM.labelOf("unstuck")') == game.eval('T("unstuck_nodrive")')


def test_every_language_has_the_texts():
    src = (SCRIPTS / "text.lua").read_text(encoding="utf-8")
    langs = src.count("joining = ")
    for key in ("unstuck = ", "unstuck_confirm = ", "unstuck_ok = ", "unstuck_nodrive = ", "unstuck_fail = "):
        assert src.count(key) == langs, key


def test_the_row_is_in_the_menu_for_host_and_guest():
    pause = (SCRIPTS / "pausemenu.lua").read_text(encoding="utf-8")
    assert '"hset", "unstuck", "report" } or { "players", "hset", "unstuck", "report" }' in pause
    assert 'act == "unstuck"' in pause
