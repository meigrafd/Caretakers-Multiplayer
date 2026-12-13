"""machines.lua, who runs a machine (audit #55), beyond the host's settling
in test_machines.py: at a guest the host's word (mown) replaces the claims
that crossed, whatever order they came in; a guest's mown and a line from
this game itself change nothing; a machine not loaded here is no error; and
a player who leaves gives what it ran back to the host in every game."""
import pytest

from test_machines import _machines, _mown, _owner

LEAVE = '''
leaves = {}
MACH.peers = { onLeave = function(fn) leaves[#leaves + 1] = fn end }
local i = 1
while true do
    local n, v = debug.getupvalue(MACH.tick, i)
    if not n then break end
    if n == "listen" then v() break end
    i = i + 1
end
function leave(slot) for _, fn in ipairs(leaves) do fn(slot) end end
'''


@pytest.mark.parametrize("order", [(3, 4), (4, 3)])
def test_crossing_claims_at_a_guest_end_with_the_hosts_word(game, order):
    m = _machines(game, 2, loaded=True)
    for i, slot in enumerate(order):
        m.handle(game.eval('{ "recin", %d, "-301", from = %d }' % (i + 1, slot)))
    assert _owner(game) == order[1]                  # the claim seen last, for now
    m.handle(game.eval('{ "mown", 9, "-301", "3", from = 1 }'))
    assert _owner(game) == 3


def test_a_guests_mown_changes_nothing(game):
    m = _machines(game, 2, loaded=True)
    m.handle(game.eval('{ "recin", 1, "-301", from = 3 }'))
    m.handle(game.eval('{ "mown", 2, "-301", "4", from = 4 }'))
    assert _owner(game) == 3


def test_a_line_from_this_game_itself_is_dropped(game):
    m = _machines(game, 1, loaded=True)
    m.handle(game.eval('{ "recin", 1, "-301", from = 1 }'))
    assert _mown(game) == [] and _owner(game) is None


def test_a_claim_for_a_machine_not_loaded_at_a_guest_is_logged_only(game):
    m = _machines(game, 2, loaded=False)
    m.handle(game.eval('{ "recin", 1, "-301", from = 3 }'))
    m.handle(game.eval('{ "mown", 2, "-301", "3", from = 1 }'))
    assert _owner(game) is None
    assert any("does not exist here" in game.eval('LOG[%d]' % i) for i in range(1, int(game.eval('#LOG')) + 1))


@pytest.mark.parametrize("slot", [1, 2])
def test_a_player_who_leaves_gives_its_machines_back_to_the_host(game, slot):
    m = _machines(game, slot, loaded=True)
    game.run(LEAVE)
    m.handle(game.eval('{ "recin", 1, "-301", from = 3 }'))
    assert _owner(game) == 3
    game.run('leave(4)')
    assert _owner(game) == 3
    game.run('leave(3)')
    assert _owner(game) is None


def test_a_parked_claim_replayed_after_its_sender_left_is_dropped(game):
    m = _machines(game, 1, loaded=True)
    game.run(LEAVE)
    game.run('PARK_NEXT = true HIDDEN = true')       # not indexed yet
    m.handle(game.eval('{ "recin", 1, "-301", from = 2 }'))
    game.run('leave(2) HIDDEN = false')
    game.run('PARKED[1]()')
    assert _owner(game) is None                      # the host's, not the departed slot's


def test_a_parked_mown_naming_a_player_who_left_is_dropped_at_a_guest(game):
    m = _machines(game, 2, loaded=True)
    game.run(LEAVE)
    game.run('PARK_NEXT = true HIDDEN = true')
    m.handle(game.eval('{ "mown", 1, "-301", "3", from = 1 }'))
    game.run('leave(3) HIDDEN = false')
    game.run('PARKED[1]()')
    assert _owner(game) is None


def test_a_parked_claim_replayed_after_another_player_left_still_counts(game):
    m = _machines(game, 1, loaded=True)
    game.run(LEAVE)
    game.run('PARK_NEXT = true HIDDEN = true')
    m.handle(game.eval('{ "recin", 1, "-301", from = 2 }'))
    game.run('leave(4) HIDDEN = false')
    game.run('PARKED[1]()')
    assert _owner(game) == 2


def test_an_unclaimed_machine_runs_in_the_zone_leaders_game(game):
    # Report 20261208-193925: a guest far from the host made parts in the
    # fabricator on its boat by itself (no QueueItem, no claim) and its game
    # emptied the output for the host's game, which had not loaded the boat.
    m = _machines(game, 2)
    assert game.eval('MACH.runsJob({ actor = "/Game/P.Fab" })') is False
    game.run('package.loaded.zone = { leader = function() return 2 end }')
    assert game.eval('MACH.runsJob({ actor = "/Game/P.Fab" })') is True
    game.run('package.loaded.zone = { leader = function() return 1 end }')
    assert game.eval('MACH.runsJob({ actor = "/Game/P.Fab" })') is False
    # A claim still decides.
    m.handle(game.eval('{ "mown", 1, "-301", "3", from = 1 }'))
    game.run('package.loaded.zone = { leader = function() return 2 end }')
    assert game.eval('MACH.runsJob({ actor = "/Game/P.Fab" })') is (_owner(game) != 3)
    game.run('package.loaded.zone = nil')


def test_an_unclaimed_machine_runs_in_the_game_of_the_zone_it_stands_in(game):
    # User 2026-12-08: the host's game, which loads a far zone too, ran the
    # far guest's machines.
    _machines(game, 1)
    game.run('''
        FAB = { IsValid = function() return true end, K2_GetActorLocation = function() return { X = 9, Y = 9, Z = 0 } end }
        local sfo = StaticFindObject
        StaticFindObject = function(p) if p == "/Game/P.Fab" then return FAB end return sfo(p) end
        package.loaded.zone = { leader = function() return 1 end, authorityAt = function() return AUTH end }
        AUTH = 2
    ''')
    assert game.eval('MACH.runsJob({ actor = "/Game/P.Fab" })') is False
    game.run('AUTH = 1')
    assert game.eval('MACH.runsJob({ actor = "/Game/P.Fab" })') is True
    game.run('package.loaded.zone = nil')
