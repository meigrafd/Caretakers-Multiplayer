"""A guest standing high on the boat was 17 m away and falling a second later,
with nothing in any log (user 2026-12-10). boat.lua now logs every jump of the
own player of more than 5 m from one frame to the next."""

SETUP = '''
package.preload.UEHelpers = function() return {} end
function LoopInGameThreadWithDelay() end
clock = 100
logs = {}
pos = { X = 0, Y = 0, Z = 1100 }
pawn = { IsValid = function() return true end, K2_GetActorLocation = function() return pos end,
    CharacterMovement = { MovementMode = 3 } }
boat = require("boat")
boat.reset()
boat.init({ HOST = 1 }, function(fmt, ...) logs[#logs + 1] = string.format(fmt, ...) end,
    function() return { Pawn = pawn } end, function() return clock end, false)
function step(x, y, z) clock = clock + 0.016 pos = { X = x, Y = y, Z = z } boat.watchJump() end
'''


def test_a_big_jump_is_logged_and_walking_is_not(game):
    game.run(SETUP)
    game.run("step(0, 0, 1100) step(10, 0, 1100) step(20, 0, 1100)")
    assert game.eval("#logs") == 0
    game.run("step(1720, 0, 968)")
    line = game.eval("logs[1]")
    assert "1705 cm" in line and "20 0 1100 -> 1720 0 968" in line
    assert "by the mod: no" in line
