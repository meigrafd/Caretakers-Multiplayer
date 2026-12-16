"""swarms.lua M.canKill: the game's KillParticle writes into a list it only
makes as long as the active particles at its handler's tick, with no check. A
guest whose world had no swarm creature yet crashed right at the join (report
20261215-204218): the copies made a moment before were removed again as the
zone's leader was named."""
import pytest

from test_swarm_guest import GUEST

EMPTY = GUEST + 'swarms.room.max, room = 0, 0'


@pytest.fixture
def g(game):
    game.run(EMPTY)
    return game


def test_the_join_that_crashed(g):
    g.run('swn("900", 1000) swn("901", 2000) scan() clock = clock + 0.13 swarms.setRole(false, 1)')
    assert g.eval('crashes') == 0
    # The same frame again: still no list.
    g.run('clock = clock + 0.6 swarms.tick()')
    assert g.eval('crashes') == 0
    g.run('for i = 1, 4 do scan() end')
    assert g.eval('next(parts)') is None and g.eval('crashes') == 0     # gone once it is safe


def test_a_swarm_that_grows_in_an_empty_world_is_not_removed_too_early(g):
    g.run('for i = 1, 3 do parts[i] = { X = i, Y = 0, Z = 0 } end scan() scan()')
    assert g.eval('next(parts)') is None
    g.run('for i = 1, 40 do parts[i] = { X = i, Y = 0, Z = 0 } end clock = clock + 0.5 swarms.tick()')
    assert g.eval('crashes') == 0 and g.eval('parts[40] ~= nil') is True
    g.run('scan()')
    assert g.eval('next(parts)') is None and g.eval('crashes') == 0


def test_what_the_host_took_away_waits_and_then_goes(g):
    g.run('swn("900", 1000) scan() swarms.handle({ "swd", "1", "900", from = 1 }) clock = clock + 0.5 swarms.tick()')
    assert g.eval('crashes') == 0 and g.eval('copyAt(1000) ~= nil') is True
    g.run('scan() scan()')
    assert g.eval('copyAt(1000)') is None and g.eval('crashes') == 0


def test_a_guests_kill_waits_at_the_host_too(game):
    game.run(EMPTY.replace("function() return clock end, false)", "function() return clock end, true)"))
    game.run('parts[7] = { X = 10, Y = 0, Z = 0 } clock = clock + 0.5 swarms.tick() swarms.handle({ "swk", "1", "7", from = 2 })')
    game.run('clock = clock + 0.5 swarms.tick()')
    assert game.eval('crashes') == 0 and game.eval('parts[7] ~= nil') is True
    game.run('scan() scan()')
    assert game.eval('parts[7]') is None and game.eval('crashes') == 0


def test_without_a_count_nothing_is_removed(g):
    g.run('KSL.GetFrameCount = nil parts[1] = { X = 1, Y = 0, Z = 0 } for i = 1, 5 do scan() end')
    assert g.eval('parts[1] ~= nil') is True
