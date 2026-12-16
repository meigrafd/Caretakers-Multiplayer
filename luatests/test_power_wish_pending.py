"""power.lua + pending.lua: on the host, a power wish from a guest leading a
zone of its own (its object is in an area not loaded here) is kept in the
world's pending file too: a wish in memory went after W.AGE or when the game
quit, and the change never reached the save. Applied or overtaken, it is
cleared there."""
from test_power_wish import SETUP

PRE = '''
adds, clears, handlers = {}, {}, {}
package.loaded.pending = {
    add = function(k, key, d) adds[#adds + 1] = { k = k, key = key, d = d } end,
    clear = function(k, key) clears[#clears + 1] = k .. " " .. key end,
    register = function(k, fn) handlers[k] = fn end }
package.loaded.zone = { leaderOf = function(slot) return slot == 2 and 2 or 1 end }
'''
HOST = '''
power.init(fakeNet, function() end, function() return { Pawn = pawn } end, function() return clock end, fakeProps,
    function(cmd) consoles[#consoles + 1] = cmd end, true, nil)
'''


def _setup(game):
    game.run(PRE)
    game.run(SETUP)
    game.run(HOST)


def test_a_far_wish_is_kept_and_made_in_a_later_session(game):
    _setup(game)
    game.run('sw = addSwitch("Lever_7", 7, false) msg("switch", "2", "i7", "1")')
    assert game.eval('#adds') == 1 and game.eval('adds[1].key') == "switch i7"
    # A later session: nothing in memory, the switch is loaded now.
    game.run('power.NP.wish = {} load(sw) pass()')
    assert game.eval('handlers.pwish("switch i7", adds[1].d)') is True
    assert game.eval('sw.on') is True


def test_still_not_here_it_stays(game):
    _setup(game)
    game.run('sw = addSwitch("Lever_8", 8, false) msg("switch", "2", "i8", "1")')
    game.run('power.NP.wish = {}')
    assert game.eval('handlers.pwish("switch i8", adds[1].d)') is False
    assert game.eval('power.NP.wish["switch i8"]') is None    # not put back in memory


def test_while_in_memory_it_is_left_to_the_memory(game):
    _setup(game)
    game.run('sw = addSwitch("Lever_9", 9, false) msg("switch", "2", "i9", "1")')
    assert game.eval('handlers.pwish("switch i9", adds[1].d)') is False


def test_applied_from_memory_clears_it(game):
    _setup(game)
    game.run('sw = addSwitch("Lever_10", 10, false) msg("switch", "2", "i10", "1")')
    game.run('load(sw) pass() step() clock = clock + 13 step() step()')
    assert "pwish switch i10" in list(game.eval('clears').values())


def test_not_kept_from_the_hosts_zone_or_on_a_guest(game):
    _setup(game)
    game.run('sw = addSwitch("Lever_11", 11, false) local t = { "switch", "2", "i11", "1" } t.from = 3 power.handle(t)')
    assert game.eval('#adds') == 0
