"""pending.lua: changes a guest made in a far zone, kept by the host per world
and made through the game's functions once the area is loaded here. Kinds
register how (M.register); their function returns true when the change was made
(then the entry goes) or false to try again later. The list is capped (MAX, the
oldest goes first), saved to a file per world, and a tick spends at most
COST[kind] of a kind."""

from conftest import table

SETUP = '''
DIR = "%s"
WORLD = 'w1'
package.loaded.store = { dir = function() return DIR end }
package.loaded.lobby = { world = function() return WORLD end }
clock = 0
os.clock = function() return clock end
package.loaded.pending = nil
pending = require('pending')
pending.isHost = true
'''


def _host(game, tmp_path):
    """pending as the host of world w1: its own directory for the file, and a
    clock the tests move by hand."""
    game.run(SETUP % (tmp_path.as_posix() + "/"))


def test_a_tick_makes_a_kept_change_and_true_removes_it(game, tmp_path):
    _host(game, tmp_path)
    game.run('''
        calls = {}
        pending.register('gone', function(key, data) calls[#calls + 1] = { key, data } return true end)
        pending.add('gone', 'x1', 'd1')
        clock = 11
        pending.tick()
    ''')
    assert game.eval('calls[1][1]') == 'x1'           # the handler got the key...
    assert game.eval('calls[1][2]') == 'd1'           # ...and the data with it
    assert game.eval('pending.count()') == 0          # it returned true: done, entry gone

    game.run('''
        pending.register('gone', function() return false end)
        pending.add('gone', 'x2', 'd2')
        clock = 21
        pending.tick()
    ''')
    assert game.eval('pending.count()') == 1          # it returned false: kept for later


def test_a_guest_adds_nothing(game, tmp_path):
    _host(game, tmp_path)
    game.run('pending.isHost = false pending.add("gone", "x1", "d1")')
    assert game.eval('pending.count()') == 0


def test_past_max_the_oldest_goes(game, tmp_path):
    _host(game, tmp_path)
    game.run('''
        tt = 100 os.time = function() tt = tt + 1 return tt end   -- a wall clock that moves
        pending.MAX = 3
        pending.add('gone', 'a', '1')
        pending.add('gone', 'b', '2')
        pending.add('gone', 'c', '3')
        pending.add('gone', 'd', '4')                             -- past MAX: 'a', the oldest, goes
    ''')
    assert game.eval('pending.count()') == 3
    game.run('''
        got = {}
        pending.register('gone', function(key) got[#got + 1] = key return false end)
        clock = 500
        pending.tick()
    ''')
    assert sorted(table(game.eval('got'))) == ['b', 'c', 'd']     # only the kept three remain
    assert game.eval('pending.count()') == 3


def test_the_list_lives_in_a_file_of_its_own(game, tmp_path):
    _host(game, tmp_path)
    game.run('pending.add("gone", "x1", "d1") clock = 11 pending.tick()')
    assert (tmp_path / "pending_w1.json").exists()    # saved once past SAVE_EVERY

    # A new game (same world): the kept change comes back from the file.
    game.run('pending.reset() package.loaded.pending = nil pending = require("pending") pending.isHost = true')
    assert game.eval('pending.count()') == 1


def test_one_of_a_kind_a_tick(game, tmp_path):
    _host(game, tmp_path)
    game.run('''
        pending.COST.swed = 1
        calls = 0
        pending.register('swed', function() calls = calls + 1 return false end)
        pending.add('swed', 'a', '1')
        pending.add('swed', 'b', '2')
        pending.add('swed', 'c', '3')
        clock = 11 pending.tick()
    ''')
    assert game.eval('calls') == 1                    # at most COST.swed of the kind a tick
    game.run('clock = 21 pending.tick()')
    game.run('clock = 31 pending.tick()')
    assert game.eval('calls') == 3                    # the rest on the following ticks


def test_clear_removes_an_entry(game, tmp_path):
    _host(game, tmp_path)
    game.run('pending.add("gone", "x1", "d1")')
    assert game.eval('pending.count()') == 1
    game.run('pending.clear("gone", "x1")')
    assert game.eval('pending.count()') == 0


def test_a_handler_that_errors_keeps_the_entry(game, tmp_path):
    _host(game, tmp_path)
    game.run('''
        pending.register('gone', function() error('boom') end)
        pending.add('gone', 'x1', 'd1')
        clock = 11
        pending.tick()
    ''')
    assert game.eval('pending.count()') == 1          # the error was caught: try again later


def test_a_guest_keeps_what_is_only_not_loaded_there_in_memory(game, tmp_path):
    _host(game, tmp_path)
    game.run('''
        pending.isHost = false
        tries = 0
        pending.register('gone', function(key, how) tries = tries + 1 return READY == true end)
        pending.add('gone', '-77', 'l', true)
        clock = 11 pending.tick()
    ''')
    assert game.eval('pending.count()') == 1 and game.eval('tries') == 1
    # It comes into the world: looked at now, not at the next pass.
    game.run("READY = true clock = 12 pending.tick()")
    assert game.eval('tries') == 1
    game.run("pending.hurry('gone', '-77') pending.tick()")
    assert game.eval('tries') == 2 and game.eval('pending.count()') == 0
    game.run("pending.add('gone', '-78', 'l', true) clock = 99 pending.tick()")
    assert not [p for p in tmp_path.rglob("*") if p.is_file()]     # a guest's world is in no file
