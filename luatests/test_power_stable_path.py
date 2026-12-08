"""power.lua: a boat another player sailed away is not loaded here; each try
of a wish for a cable on it looked up all twenty level-instance numbers for
every socket, about 190 ms a try, and the game of the player left in the dock
stuttered (user 2026-12-08). The other numbers are now searched once per
STABLE.PATH_EVERY s per path and one path per STABLE.ANY_EVERY s."""
from test_power_wish import SETUP

STABLE = SETUP + '''
lookups = 0
local real = StaticFindObject
StaticFindObject = function(p) if p:find("_LevelInstance_") then lookups = lookups + 1 end return real(p) end
NP = power.NP
P = "/Game/Maps/Boats/TestBoat_LevelInstance_#.TestBoat:PersistentLevel.Sock"
Q = "/Game/Maps/Boats/TestBoat_LevelInstance_#.TestBoat:PersistentLevel.Other"
'''


def test_a_missing_boat_is_searched_rarely(game):
    game.run(STABLE)
    game.run('NP.findStable(P)')
    first = game.eval('lookups')
    assert first == 20                                      # the last number and the 19 others
    game.run('lookups = 0 for i = 1, 10 do NP.findStable(P) NP.findStable(Q) end')
    assert game.eval('lookups') == 20                       # one each: only the last number
    game.run('clock = clock + 31 lookups = 0 NP.findStable(P) NP.findStable(Q)')
    assert game.eval("lookups") == 21                       # P searched again (20), Q waits ANY_EVERY (1)
    game.run('clock = clock + 6 lookups = 0 NP.findStable(Q)')
    assert game.eval('lookups') == 20


def test_a_boat_loaded_again_under_another_number_is_found(game):
    game.run(STABLE)
    game.run('NP.findStable(P) clock = clock + 31')
    game.run('obj("/Game/Maps/Boats/TestBoat_LevelInstance_7.TestBoat:PersistentLevel.Sock")')
    assert game.eval('NP.findStable(P) ~= nil') is True
    game.run('lookups = 0 NP.findStable(P)')
    assert game.eval('lookups') == 1                        # number 7 kept
