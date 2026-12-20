"""power.lua: which change of a cable's plugs a message is about (NP.ver). The
owner's message about a new length names the plugs too; it undid what the player
here had plugged in the seconds before, unsent. And two changes that cross on
the way end the same in every game. Mocks from test_power_kept_real.py."""

from test_power_kept_real import _plugs, _setup

LINE = '''
function line(from, a, b, ver)
    power.handle({ "cable", tostring(from), "i101", "/Game/Cable.BP_ModuleCable_Electric_C", a, b,
        "1000.0", "500.0", "0", "", "", "", "", "", "", ver, from = from })
end
function lastSent()
    for i = #sent, 1, -1 do if sent[i][2]:sub(1, 11) == "cable|i101|" then return sent[i][2] end end
end
'''


def _at(game, me, others):
    _setup(game, me=me, others=others)
    game.run(LINE)
    # The other's change, taken here: the cable's plugs as everyone has them.
    other = others[0]
    game.run(f'line({other}, "i11#Socket_1", "i12#Socket_1", "1:{other}")')


def _b(game):
    return game.eval("(c1.socks.B and c1.socks.B.path or '-')")


def test_a_message_about_the_length_does_not_undo_what_was_plugged_here(game):
    _at(game, 2, (1,))
    game.run('c1.socks.B = s7 line(1, "i11#Socket_1", "i12#Socket_1", "1:1")')
    assert _b(game) == game.eval('s7.path')
    # And it is told to the others, as a newer change.
    game.run('clock = clock + 5 poll() clock = clock + 5 poll()')
    assert "Socket_7" in game.eval('lastSent()') and game.eval('lastSent()').endswith("|2:2")


def test_a_newer_change_of_the_other_is_followed(game):
    _at(game, 2, (1,))
    game.run('line(1, "i11#Socket_1", "-", "2:1")')
    assert _b(game) == "-"


def test_the_same_plugs_told_again_are_followed_while_this_game_has_yet_to(game):
    _at(game, 2, (1,))
    ask = 'power.NP.oldNews("i101", c1, "i11#Socket_1", "i12#Socket_1", "1:1")'
    game.run('c1.socks.B = s7')
    assert game.eval(ask) is True
    game.run('power.NP.wanted.i101 = power.NP.plugsSent.i101')
    assert game.eval(ask) is False


def _crossed(game, me, other):
    """This player's change is sent (2:me) and the other's, made at the same
    moment (2:other), comes in after it."""
    _at(game, me, (other,))
    game.run('clock = clock + 5 poll() c1.socks.B = s7 clock = clock + 5 poll()')
    assert game.eval('lastSent()').endswith(f"|2:{me}")
    game.run(f'line({other}, "i11#Socket_1", "-", "2:{other}")')
    return _b(game)


def test_of_two_changes_at_one_moment_the_lower_slots_is_kept_by_the_lower(game):
    assert _crossed(game, 1, 2) == game.eval('s7.path')


def test_of_two_changes_at_one_moment_the_lower_slots_is_taken_by_the_higher(game):
    assert _crossed(game, 2, 1) == "-"


def test_a_change_with_a_low_number_counts_once_messages_cannot_cross(game):
    # A player who came back into the game counts from nothing.
    _at(game, 1, (2,))
    game.run('power.NP.ver.i101 = { n = 7, by = 1, at = clock } line(2, "i11#Socket_1", "-", "1:2")')
    assert _b(game) != "-"
    game.run('clock = clock + 6 line(2, "i11#Socket_1", "-", "1:2")')
    assert _b(game) == "-"


def test_a_message_without_a_number_is_followed(game):
    _at(game, 2, (1,))
    game.run('c1.socks.B = s7 line(1, "i11#Socket_1", "-", nil)')
    assert _b(game) == "-"


def test_the_numbers_are_forgotten_with_the_world(game):
    _at(game, 2, (1,))
    assert game.eval('next(power.NP.ver) ~= nil')
    game.run('power.reset()')
    assert game.eval('next(power.NP.ver) == nil')


def _unread(game, a, b, line):
    # A newcomer: no cable read yet, the state of the host comes in.
    _setup(game, me=2, others=(1,))
    game.run(LINE)
    game.run(f'power.NP.plugsSent.i101 = nil power.NP.ver.i101 = nil power.NP.farFromPlayer = function() return far == true end c1.socks = {{ A = {a}, B = {b} }} {line}')


def test_an_end_plugged_before_the_cables_were_first_read_stays_in_and_is_told(game):
    _unread(game, "s1", "nil", 'sent = {} line(1, "-", "-", "0:0")')
    assert game.eval("c1.socks.A ~= nil")
    game.run('for _ = 1, 3 do clock = clock + 5 poll() end')
    assert "Socket_1|-|" in game.eval('lastSent()') and game.eval('lastSent()').endswith("|1:2")


def test_but_a_change_the_host_has_made_since_the_save_is_followed(game):
    _unread(game, "s1", "nil", 'line(1, "-", "-", "1:1")')
    assert game.eval("c1.socks.A == nil")


def test_nor_is_an_end_in_far_away_or_in_a_mooring_line_this_players(game):
    for how in ("far = true", "far = false c1.bMooringCable = true"):
        _unread(game, "s1", "nil", how)
        assert game.eval('power.NP.oldNews("i101", c1, "-", "-", "0:0")') is False
    game.run('c1.bMooringCable = false')
    assert game.eval('power.NP.oldNews("i101", c1, "-", "-", "0:0")') is True


def test_an_end_still_out_here_is_not_taken_for_pulled(game):
    _unread(game, "s1", "nil", "")
    assert game.eval('power.NP.oldNews("i101", c1, "i11#Socket_1", "i12#Socket_1", "0:0")') is False


def test_nor_once_somebody_has_changed_the_cable(game):
    # Its number was taken when it came and the cable was not here yet.
    _unread(game, "s1", "nil", 'power.NP.takeVer("i101", "1:1")')
    assert game.eval('power.NP.oldNews("i101", c1, "-", "-", "1:1")') is False
