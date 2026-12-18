"""power.lua: a saved cable that loads with both ends out is plugged in by the
game some seconds later. The other game's word for it must not plug it in as
well in those seconds: both guests crashed at every join that way
(2026-12-15). Mocks from test_power_kept_real.py and test_power_game_plug.py."""

from test_power_kept_real import SETUP, EXTRA
from test_power_game_plug import LIB


def _start(game):
    game.run(SETUP)
    game.run(EXTRA)
    game.run(LIB)
    game.run('players(2, { 1 }) poll() poll()')
    game.run('''for _, c in ipairs({ c1, c2 }) do for _, n in ipairs({ "SphereA", "SphereB" }) do
        c[n] = c[n] or {}
        c[n].IsValid = function() return true end
        c[n].K2_SetWorldLocation = function() end
    end end''')
    # c1 as it loads: here, with both ends out.
    game.run('a, b = plugsOf(c1) full = { A = c1.socks.A, B = c1.socks.B } c1.socks = {} clock = clock + 100')


def _wait(game, seconds):
    game.run(f'for _ = 1, {int(seconds * 4)} do clock = clock + 0.25 power.tick() end')


def _calls(game):
    return int(game.eval('#libCalls'))


def test_the_hosts_word_does_not_plug_in_a_cable_that_just_loaded(game):
    _start(game)
    game.run('cableFrom(1, "i101", a, b)')
    assert _calls(game) == 0
    _wait(game, 10)
    assert _calls(game) == 0


def test_the_game_plugs_it_in_and_the_mod_never_does(game):
    _start(game)
    game.run('cableFrom(1, "i101", a, b)')
    _wait(game, 5)
    game.run('c1.socks = full')
    _wait(game, 40)
    assert _calls(game) == 0
    assert game.eval('#destroyed') == 0


def test_one_the_game_leaves_out_is_plugged_in_after_the_wait(game):
    _start(game)
    game.run('cableFrom(1, "i101", a, b)')
    _wait(game, 25)
    assert _calls(game) == 1
    assert game.eval('(plugsOf(c1)) == a') is True


def test_the_wait_is_for_the_first_time_only(game):
    _start(game)
    game.run('cableFrom(1, "i101", a, b)')
    game.run('c1.socks = full')
    _wait(game, 30)
    game.run('c1.socks = {} cableFrom(1, "i101", a, b)')
    assert _calls(game) == 1


def test_a_copy_of_the_mod_is_not_waited_for(game):
    _start(game)
    game.run('power.NP.copies["101"] = 1 cableFrom(1, "i101", a, b)')
    assert _calls(game) == 1


def test_the_direction_waits_too(game):
    _start(game)
    game.run('c1.DirectionA, c1.DirectionB = 0, 0')
    game.run('power.handle({ "cdir", "1", "i101", a, "2", "1", from = 1 })')
    assert game.eval('c1.DirectionA') == 0
    game.run('c1.socks = full')
    _wait(game, 3)
    assert game.eval('c1.DirectionA') == 2


def test_the_next_one_left_out_comes_after_the_gap(game):
    _start(game)
    game.run('a2, b2 = plugsOf(c2) c2.socks = {}')
    game.run('cableFrom(1, "i101", a, b) cableFrom(1, "i102", a2, b2) clock = clock + 30')
    game.run('cableFrom(1, "i101", a, b) n1 = #libCalls cableFrom(1, "i102", a2, b2) n2 = #libCalls')
    assert game.eval('n1') == 1 and game.eval('n2') == 1
    _wait(game, 5)     # the first 3 s of a world the waiting list rests
    assert _calls(game) == 2


def test_a_new_world_starts_anew(game):
    _start(game)
    game.run('cableFrom(1, "i101", a, b)')
    assert game.eval('power.NP.looseSince["i101"] ~= nil') is True
    game.run('power.reset()')
    assert game.eval('next(power.NP.looseSince) == nil') is True


def _half(game, fresh):
    _start(game)
    game.run('c1.socks = { A = full.A }')
    if fresh:
        game.run('power.reset() power.tick()')       # the world just loaded


def test_one_with_one_end_in_just_after_the_load_is_left_to_the_game(game):
    # user 2026-12-18 (report 024525): at a guest's rejoin 20 cables with one end in
    # were plugged by the mod at once and all ended with both ends out.
    _half(game, True)
    game.run('cableFrom(1, "i101", a, b)')
    assert _calls(game) == 0
    game.run('c1.socks = full')
    _wait(game, 30)
    assert _calls(game) == 0


def test_one_with_one_end_in_later_in_the_world_is_plugged_at_once(game):
    _half(game, False)
    game.run('cableFrom(1, "i101", a, b)')
    assert _calls(game) == 1
