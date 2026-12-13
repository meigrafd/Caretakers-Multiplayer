"""2026-12-12: ESC still paused the world in multiplayer. The menu's own
switch is turned off, and a world it paused is let go on."""

SETUP = r'''
paused, unpauses = true, 0
GS = {}
function GS:IsGamePaused(ctx) return paused end
function GS:SetGamePaused(ctx, v) paused = v unpauses = unpauses + 1 end
package.preload.UEHelpers = function() return { GetGameplayStatics = function() return GS end } end
logs = {}
pm = require("pausemenu")
pm.init(function(fmt, ...) logs[#logs + 1] = string.format(fmt, ...) end, function() return {} end,
    { role = function() return "host" end })
menu = { PauseGameWorldWhenVisible = true }
function menu:GetAddress() return 9 end
'''


def test_menu_switch_off_and_world_let_go_on(game):
    game.run(SETUP)
    game.run('pm.keepWorldRunning(menu)')
    assert game.eval('menu.PauseGameWorldWhenVisible') is False
    assert game.eval('paused') is False
    assert game.eval('unpauses') == 1
    game.run('pm.keepWorldRunning(menu) pm.keepWorldRunning(menu)')
    assert game.eval('unpauses') == 1
    assert game.eval('#logs') == 1
