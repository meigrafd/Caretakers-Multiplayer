"""npc.lua: creatures killed in a far zone (user 2026-12-14: killed enemies
were back after load). A player leading a zone of its own runs its creatures;
the session's host keeps their deaths per world and removes them from its own
world, without damage (no second loot). Dead for everyone (user 2026-12-14):
every game hears each death and removes its own living one with that id."""

from test_npc_line import SETUP

FAKES = '''
storeData = {}
package.loaded.store = {
    getIn = function(k, sub) local t = storeData[k] return type(t) == "table" and t[sub] or nil end,
    setIn = function(k, sub, v) storeData[k] = storeData[k] or {} storeData[k][sub] = v return true end,
}
package.loaded.lobby = { world = function() return "W1" end }
package.loaded.zone = { leaderOf = function(slot) return slot == 3 and 3 or 1 end, leader = function() return 1 end }
destroyed = {}
function dead(id) return npc.farDead()["id" .. id] ~= nil end
function hp(id, h, from) npc.handle({ "npchp", "9", "id" .. id, tostring(h), from = from }) end
function withDestroy(a) function a:K2_DestroyActor() destroyed[#destroyed + 1] = self:GetAddress() end return a end
'''


def _game(game, me=1):
    game.run(SETUP)
    game.run(FAKES)
    game.run('fakeNet.me = %d' % me)
    game.run('npc.init(fakeNet, function() end, function() return {} end, function() return clock end,'
             ' function() end, %s)' % ('true' if me == 1 else 'false'))


def _clean(game):
    game.run('package.loaded.store, package.loaded.lobby, package.loaded.zone = nil, nil, nil')


def test_the_host_keeps_a_death_in_a_far_zone(game):
    _game(game)
    game.run('hp(7, 0, 3)')
    assert game.eval('dead(7)')
    _clean(game)


def test_no_death_kept_from_the_hosts_zone_or_while_alive(game):
    _game(game)
    game.run('hp(7, 0, 2)')               # slot 2 is in the host's zone
    game.run('hp(8, 40, 3)')              # alive
    game.run('hp(9, 0, 1)')               # the host's own
    assert not game.eval('dead(7)') and not game.eval('dead(8)') and not game.eval('dead(9)')
    _clean(game)


def test_a_guest_keeps_nothing(game):
    _game(game, me=2)
    game.run('hp(7, 0, 3)')
    assert not game.eval('dead(7)')
    _clean(game)


def test_the_host_removes_a_kept_creature_only(game):
    _game(game)
    game.run('hp(7, 0, 3)')
    game.run('a, b = withDestroy(makeShark(7)), withDestroy(makeShark(8)) clock = 200 npc.removeFarDead({ a, b })')
    assert game.eval('#destroyed') == 1 and game.eval('destroyed[1]') == 1007
    _clean(game)


def test_an_idle_one_is_removed_too(game):
    # Far from the host a creature is loaded but not active; it is removed all the same.
    _game(game)
    game.run('hp(7, 0, 3)')
    game.run('a = withDestroy(makeShark(7)) a.Controller = nil a.IsActorTickEnabled = function() return false end')
    game.run('clock = 200 npc.removeFarDead({ a })')
    assert game.eval('#destroyed') == 1
    _clean(game)


def test_removal_runs_at_most_every_few_seconds(game):
    _game(game)
    game.run('hp(7, 0, 3)')
    game.run('a = withDestroy(makeShark(7)) clock = 200 npc.removeFarDead({ a })')
    game.run('clock = 205 npc.removeFarDead({ a })')
    assert game.eval('#destroyed') == 1
    game.run('clock = 211 npc.removeFarDead({ a })')
    assert game.eval('#destroyed') == 2
    _clean(game)


def test_old_deaths_stay(game):
    # No time limit (user 2026-12-14): a place reached weeks later must not have it back.
    _game(game)
    game.run('storeData.npcDead = { W1 = { id5 = os.time() - 365 * 86400, id6 = os.time() } }')
    game.run('hp(7, 0, 3)')
    assert game.eval('dead(5)') and game.eval('dead(6)') and game.eval('dead(7)')
    _clean(game)


def test_the_list_is_capped(game):
    _game(game)
    game.run('npc.FAR_DEAD_MAX = 2')
    game.run('storeData.npcDead = { W1 = { id5 = os.time() - 100, id6 = os.time() } }')
    game.run('hp(7, 0, 3)')
    assert not game.eval('dead(5)') and game.eval('dead(6)') and game.eval('dead(7)')
    game.run('npc.FAR_DEAD_MAX = 500')
    _clean(game)


def test_the_scan_removes_it(game):
    _game(game)
    game.run('hp(7, 0, 3)')
    game.run('a = withDestroy(makeShark(7)) found = { a } clock = 300 npc.tick()')
    assert game.eval('#destroyed') == 1
    _clean(game)


def test_a_guest_removes_its_living_one_after_any_death(game):
    _game(game, me=2)
    game.run('hp(7, 0, 3)')               # a far leader's kill
    game.run('hp(8, 0, 1)')               # the host's kill in its own zone
    game.run('a, b, c = withDestroy(makeShark(7)), withDestroy(makeShark(8)), withDestroy(makeShark(9))')
    game.run('clock = 200 npc.removeFarDead({ a, b, c })')
    assert game.eval('#destroyed') == 2
    assert game.eval('storeData.npcDead') is None     # only the host keeps a list
    _clean(game)


def test_one_dead_here_too_is_left_as_the_games_wreck(game):
    _game(game, me=2)
    game.run('hp(7, 0, 1)')
    game.run('a = withDestroy(makeShark(7)) a.health = 0 clock = 200 npc.removeFarDead({ a })')
    assert game.eval('#destroyed') == 0
    _clean(game)


def test_the_kept_list_takes_no_session_deaths(game):
    _game(game)
    game.run('hp(7, 0, 3)')               # kept
    game.run('hp(8, 0, 2)')               # in the host's zone: session only
    game.run('a = withDestroy(makeShark(8)) clock = 200 npc.removeFarDead({ a })')
    assert game.eval('#destroyed') == 1
    assert game.eval('dead(7)') and not game.eval('dead(8)')
    _clean(game)


def test_the_session_list_ends_with_the_world(game):
    _game(game, me=2)
    game.run('hp(7, 0, 3) npc.reset()')
    game.run('a = withDestroy(makeShark(7)) clock = 200 npc.removeFarDead({ a })')
    assert game.eval('#destroyed') == 0
    _clean(game)


def test_removed_through_the_persistent_subsystem(game):
    # The game's DestroyActor notes the removal for the save; K2_DestroyActor
    # only where the subsystem is missing (stock-take 2026-12-14).
    _game(game)
    game.run('''
        psGone = {}
        PS = { IsValid = function() return true end }
        function PS:DestroyActor(a, delay) psGone[#psGone + 1] = a:GetAddress() end
        FindFirstOf = function(name) if name == "VoyagePersistentSubsystem" then return PS end end
    ''')
    game.run('hp(7, 0, 3)')
    game.run('a = withDestroy(makeShark(7)) clock = 200 npc.removeFarDead({ a })')
    assert game.eval('#psGone') == 1 and game.eval('#destroyed') == 0
    game.run('FindFirstOf = function() return nil end')
    _clean(game)
