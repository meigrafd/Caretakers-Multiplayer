"""power.lua: a boat another player sailed away is not loaded here; each try
of a wish for a cable on it looked up all twenty level-instance numbers for
every socket, about 190 ms a try, and the game of the player left in the dock
stuttered worse and worse (user 2026-12-08). A path not found is looked up
again only after STABLE.MISS_EVERY s, a few numbers at a time."""
from test_power_wish import SETUP

STABLE = SETUP + '''
lookups = 0
local real = StaticFindObject
StaticFindObject = function(p) if p:find("_LevelInstance_") then lookups = lookups + 1 end return real(p) end
NP = power.NP
P = "/Game/Maps/Boats/TestBoat_LevelInstance_#.TestBoat:PersistentLevel.Sock"
Q = "/Game/Maps/Boats/TestBoat_LevelInstance_#.TestBoat:PersistentLevel.Other"
'''


def test_a_missing_boat_is_looked_up_rarely_and_a_little_at_a_time(game):
    game.run(STABLE)
    game.run('NP.findStable(P)')
    assert game.eval('lookups') == 2                        # the last number (1) and 2: STEP, 1 skipped
    game.run('lookups = 0 for i = 1, 10 do NP.findStable(P) NP.findStable(Q) end')
    assert game.eval('lookups') == 2                        # P waits MISS_EVERY, Q looked once
    game.run('clock = clock + 11 lookups = 0 NP.findStable(P)')
    assert game.eval('lookups') == 3                        # 1, then 3 and 4


def test_a_boat_loaded_again_under_another_number_is_found(game):
    game.run(STABLE)
    game.run('obj("/Game/Maps/Boats/TestBoat_LevelInstance_7.TestBoat:PersistentLevel.Sock")')
    found = None
    for _ in range(5):                                      # 2, 3 / 4, 5 / 6, 7
        game.run('clock = clock + 11 r = NP.findStable(P)')
        if game.eval('r ~= nil'):
            found = True
            break
    assert found
    game.run('lookups = 0 NP.findStable(P)')
    assert game.eval('lookups') == 1                        # number 7 kept
