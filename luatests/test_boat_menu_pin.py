"""The pause menu on a boat that sails does nothing to the character. It was pinned to its spot
without collision while the menu was open (2026-12-10): with no deck under it the game had it
fall for that long."""
import pathlib

SETUP = '''
local kml = {
    MakeTransform = function(_, l) return l end,
    InverseTransformLocation = function(_, t, p) return { X = p.X - t.X, Y = p.Y - t.Y, Z = p.Z - t.Z } end,
    TransformLocation = function(_, t, p) return { X = p.X + t.X, Y = p.Y + t.Y, Z = p.Z + t.Z } end,
}
package.preload.UEHelpers = function() return { GetKismetMathLibrary = function() return kml end } end
function LoopInGameThreadWithDelay() end
clock = 100
logs = {}
menu = true
package.loaded.pausemenu = { isOpen = function() return menu end }
boatPos = { X = 1000, Y = 0, Z = 0 }
local boatActor = { K2_GetActorLocation = function() return boatPos end,
    K2_GetActorRotation = function() return { Pitch = 0, Yaw = 0, Roll = 0 } end }
pos = { X = 1100, Y = 50, Z = 300 }
pawn = { K2_GetActorLocation = function() return pos end,
    K2_SetActorLocation = function(_, l) pos = { X = l.X, Y = l.Y, Z = l.Z } end }
boat = require("boat")
boat.reset()
boat.init({ HOST = 1 }, function(fmt, ...) logs[#logs + 1] = string.format(fmt, ...) end,
    function() return { Pawn = pawn } end, function() return clock end, true)
boat.find = function() return boatActor end
local c = boat.carryState()
c.key, c.loc, c.rot = "b", { X = 1000, Y = 0, Z = 0 }, { Pitch = 0, Yaw = 0, Roll = 0 }
'''


def test_the_pause_menu_touches_nothing(game):
    game.run(SETUP + """
        function FName(s) return s end
        touched = {}
        function pawn:IsValid() return true end
        function pawn:SetActorEnableCollision() touched[#touched + 1] = "collision" end
        function pawn:K2_SetActorLocation() touched[#touched + 1] = "moved" end""")
    assert game.eval("boat.carryPaused") is None
    assert list(game.eval("touched").values()) == []
    src = (pathlib.Path(__file__).parent.parent / "mod/CoopSync/Scripts/boat.lua").read_text(encoding="utf-8")
    assert "pausemenu" not in src
