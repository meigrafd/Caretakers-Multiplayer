"""resync.lua (user 2026-12-08): a guest whose world has a boat the host has
moved far from where the guest's save had it does not have that boat loaded,
so the boat lines move nothing. When such a boat stays close by, the guest
fetches the world again through the title screen, at most once in EVERY s."""

import pytest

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


def test_revived_on_a_boat_never_loaded_here_fetches_at_once(game):
    game.run(SETUP)
    game.run('package.loaded.spot = { startOn = function(k, at) put = k .. " " .. at.X end, aboard = function() end }')
    game.run('resync.boatMissing("id1", 500000, 0, 0) step(400)')      # lying still, told long ago
    assert game.eval('resync.farBoat("id1").X') == 500000 and game.eval('resync.farBoat(nil).X') == 500000
    game.run('resync.revivedAt({ X = 480000, Y = 0, Z = 0 })')          # beside it, not on it
    assert game.eval('rejoined') == 0
    game.run('resync.revivedAt({ X = 503000, Y = 0, Z = 400 })')
    assert game.eval('rejoined') == 1 and game.eval('put') == "id1 500000"
    game.run('resync.boatMissing("id2", 0, 0, 0) ROLE = "host" resync.revivedAt(AT)')
    assert game.eval('rejoined') == 1
    game.run('package.loaded.spot = nil')


HOP = SETUP + '''
Rot = function(p, y, r) return { Pitch = p, Yaw = y, Roll = r } end
StaticFindObject = function(p) return p end
PAWN.IsA = function() return FOOT ~= false end
PAWN.K2_GetActorRotation = function() return Rot(0, 90, 0) end
PAWN.K2_TeleportTo = function(_, l) AT = l end
HERE, FOLLOWED, scans = false, false, 0
package.loaded.boat = { find = function() return HERE and {} or nil end, followed = function() return FOLLOWED end,
    lastSeen = function(k) return "id1", { X = 100000, Y = 0, Z = 300 } end, rescan = function() scans = scans + 1 end }
package.loaded.spot = { lastBoat = "id1", board = function(k) boarded = k end, startOn = function(k) startedOn = k end,
    aboard = function(l) aboard = l.X end }
'''


def _done(game):
    game.run('package.loaded.boat, package.loaded.spot = nil, nil')


@pytest.mark.parametrize("role", ["host", "guest"])
def test_revived_on_a_boat_that_sailed_on_it_is_fetched_from_where_it_was(game, role):
    # The host swam where its friend stood on deck, for good (rig 2027-01-02).
    game.run(HOP + f'ROLE = "{role}" resync.boatMissing("id1", 500000, 0, 0)')
    game.run('AT = { X = 500500, Y = 0, Z = 700 } resync.revivedAt(AT)')
    assert game.eval('AT.X') == 100000
    game.run('step(0.1) HERE = true step(0.1)')                         # loaded, not yet put in its place
    assert game.eval('boarded') is None and game.eval('scans') > 0
    game.run('FOLLOWED = true resync.boatHere("id1") step(0.1)')
    assert game.eval('boarded') == "id1" and game.eval('rejoined') == 0
    _done(game)


@pytest.mark.parametrize("role,rejoined", [("host", 0), ("guest", 1)])
def test_a_boat_that_does_not_come(game, role, rejoined):
    game.run(HOP + f'ROLE = "{role}" resync.boatMissing("id1", 500000, 0, 0)')
    game.run('AT = { X = 500500, Y = 0, Z = 700 } resync.revivedAt(AT) step(10) step(6)')
    assert game.eval('AT.X') == 500500 and game.eval('rejoined') == rejoined
    assert game.eval('startedOn') == ("id1" if rejoined else None)
    _done(game)


def test_close_to_a_boat_that_is_not_here_the_host_gets_it_and_stays_where_it_is(game):
    game.run(HOP + 'ROLE = "host" AT = { X = 510000, Y = 0, Z = 20 } resync.boatMissing("id1", 500000, 0, 0) step(10) step(11)')
    assert game.eval('AT.X') == 100000
    game.run('HERE, FOLLOWED = true, true step(1)')
    assert game.eval('AT.X') == 510000 and game.eval('boarded') is None
    # In a vehicle it is left alone.
    game.run('FOOT, HERE, FOLLOWED = false, false, false resync.boatMissing("id1", 500000, 0, 0) step(10) step(11)')
    assert game.eval('AT.X') == 510000
    _done(game)


def test_died_far_from_the_own_boat_it_is_gone_back_to(game):
    # Out of range it is no longer loaded: "on the boat" meant where the world
    # had loaded.
    game.run(HOP + 'ROLE = "host"')
    assert game.eval('resync.farBoat("id1").X') == 100000
    game.run('AT = { X = 100000, Y = 0, Z = 700 } HERE = true resync.revivedAt(AT)')
    assert game.eval('boarded') is None                                 # loaded: nothing to wait for
    assert game.eval('aboard') == 100000                                # but kept on the deck while it sails
    game.run('HERE = false resync.revivedAt(AT)')
    assert game.eval('boarded') == "id1" and game.eval('AT.X') == 100000
    _done(game)
