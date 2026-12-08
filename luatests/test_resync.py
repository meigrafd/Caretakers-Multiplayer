"""resync.lua (user 2026-12-08): a guest whose world has a boat the host has
moved far from where the guest's save had it does not have that boat loaded,
so the boat lines move nothing. When such a boat stays close by, the guest
fetches the world again through the title screen, at most once in EVERY s."""

SETUP = r'''
logs, gone, rejoined = {}, 0, 0
ROLE = "guest"
AT = { X = 0, Y = 0, Z = 0 }
PAWN = { IsValid = function() return true end, K2_GetActorLocation = function() return AT end }
lobby = { role = function() return ROLE end, rejoinFromTitle = function() rejoined = rejoined + 1 end }
package.loaded.inv = { flush = function() end }
package.loaded.props = { pause = function() end }
package.loaded.drops = { pause = function() end }
package.loaded.UEHelpers = { GetGameInstance = function() return { GotoInitialState = function() gone = gone + 1 end } end }
CLOCK = 1000
os.clock = function() return CLOCK end
resync = require("resync")
resync.reset() resync.lastAt = nil
resync.init(function(fmt, ...) logs[#logs + 1] = string.format(fmt, ...) end, function() return { Pawn = PAWN } end, lobby)
function step(dt) CLOCK = CLOCK + dt resync.tick() end
'''


def test_a_boat_close_by_that_is_not_here_fetches_the_world(game):
    game.run(SETUP)
    game.run('resync.boatMissing("id1", 5000, 0, 0) step(10)')
    assert game.eval('rejoined') == 0
    game.run('step(11)')
    assert game.eval('rejoined') == 1 and game.eval('gone') == 1
    # Not again soon after.
    game.run('resync.boatMissing("id1", 5000, 0, 0) step(30)')
    assert game.eval('rejoined') == 1


def test_a_boat_far_off_or_that_came_is_left_alone(game):
    game.run(SETUP)
    game.run('resync.boatMissing("id1", 900000, 0, 0) step(30) step(30)')
    assert game.eval('rejoined') == 0
    game.run('resync.boatMissing("id2", 100, 0, 0) step(5) resync.boatHere("id2") step(30)')
    assert game.eval('rejoined') == 0


def test_the_host_never_fetches(game):
    game.run(SETUP)
    game.run('ROLE = "host" resync.boatMissing("id1", 100, 0, 0) step(30)')
    assert game.eval('rejoined') == 0
