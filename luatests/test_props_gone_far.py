"""props.lua + pending.lua: an item a guest takes in a zone of its own, far
from the host, is not loaded in the host's game; the host keeps it
(pending "gone") and removes it through the game once its area is loaded,
or it was back after load. Only from a far zone leader, only real save ids,
and a copy linked to the id again means nothing is left to remove."""
from test_props_absent import SETUP, ABSENT

FAR = '''
adds, clears = {}, {}
package.loaded.pending = { add = function(k, key) adds[#adds + 1] = k .. " " .. key end,
    clear = function(k, key) clears[#clears + 1] = k .. " " .. key end,
    register = function(k, fn) handlers = handlers or {} handlers[k] = fn end }
leaders = { [2] = 2, [3] = 1 }
package.loaded.zone = { leaderOf = function(slot) return leaders[slot] end }
'''
AFTER = '''
props.isHost = true
function gone(id, from) props.handle({ "gone", "1", id, from = from }) end
'''


def _setup(game):
    game.run(FAR)
    game.run(SETUP)
    game.run(AFTER)
    game.run(ABSENT)
    game.run('step()')


def test_a_far_leaders_item_not_here_is_kept(game):
    _setup(game)
    game.run('gone("-70", 2) settle("-70") gone("-70", 2)')
    assert "gone -70" in list(game.eval('adds').values())


def test_not_from_a_guest_in_the_hosts_zone(game):
    _setup(game)
    game.run('gone("-71", 3) settle("-71") gone("-71", 3)')
    assert game.eval('#adds') == 0


def test_not_on_a_guest(game):
    _setup(game)
    game.run('props.isHost = false gone("-72", 2) settle("-72") gone("-72", 2)')
    assert game.eval('#adds') == 0


def test_not_for_an_id_made_in_the_session(game):
    _setup(game)
    game.run('gone("g2x5_-73", 2) settle("g2x5_-73") gone("g2x5_-73", 2)')
    assert game.eval('#adds') == 0


def test_a_linked_copy_clears_it(game):
    _setup(game)
    game.run('props.claimed("-74")')
    assert "gone -74" in list(game.eval('clears').values())


def test_the_kept_item_is_removed_once_it_is_loaded(game):
    _setup(game)
    assert game.eval('handlers.gone("-75")') is False        # not loaded yet
    game.run('''
        pc, owner = addThing(-75)
        function owner:GetAddress() return 4242 end
        function owner:K2_DestroyActor() self.gone = true end
        props.noteBegin() clock = clock + 2.1 for i = 1, 40 do step() end
    ''')
    assert game.eval('handlers.gone("-75")') is True
    assert game.eval('owner.gone') is True
