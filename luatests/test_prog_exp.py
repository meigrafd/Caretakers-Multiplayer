"""prog.lua: shared exp with several players (audit #63). Every game sent its
absolute level/exp and the receivers took the largest: when A, B and C gained
50, 30 and 20 at the same time, all ended at A's +50. Now a guest's own gain
goes with its line (field 9) and the host alone counts it; everyone else still
takes the largest, so a line seen twice changes nothing. Several games, each
its own Lua, with a router that plays the host's relay."""
import pytest

from conftest import Game
from test_prog_skills import FAKE

HOST_ROLE = 'NET.isHost = function() return true end LOBBY.role = function() return "host" end'


class Session:
    def __init__(self, tmp_path, n):
        self.games = []
        for slot in range(1, n + 1):
            g = Game(tmp_path / ("g%d" % slot))
            g.run(FAKE)
            if slot == 1:
                g.run(HOST_ROLE)
            g.run('prog = require("prog") prog.init(NET, logFn, localPC, nowFn, LOBBY, "main")')
            g.run('PS = newPS({}, {}, 1, 0)')              # level 1, exp 0: 1000 in all
            self.games.append(g)

    def game(self, slot):
        return self.games[slot - 1]

    def take_sent(self, slot):
        g = self.game(slot)
        out = [list(g.eval('SENT[%d]' % i).values()) for i in range(1, g.eval('#SENT') + 1)]
        g.run('SENT = {}')
        return out

    def deliver(self, slot, line, sender):
        fields = ", ".join('"%s"' % str(v) for v in line[1:])
        self.game(slot).run('prog.handle({ "%s", "1", %s, from = %d })' % (line[0], fields, sender))

    def route(self):
        for sender in range(1, len(self.games) + 1):
            for line in self.take_sent(sender):
                for slot in range(1, len(self.games) + 1):
                    if slot != sender:
                        self.deliver(slot, line, sender)

    def rounds(self, n=6, seconds=3):
        for _ in range(n):
            for g in self.games:
                g.run('CLOCK = CLOCK + %d prog.tick()' % seconds)
            self.route()

    def gain(self, slot, amount):
        self.game(slot).run('PS.PlayerGameProgress.PlayerData.exp = PS.PlayerGameProgress.PlayerData.exp + %d' % amount)

    def total(self, slot):
        g = self.game(slot)
        return g.eval('PS.PlayerGameProgress.PlayerData.Level') * 1000 + g.eval('PS.PlayerGameProgress.PlayerData.exp')


def _settled(tmp_path, n):
    s = Session(tmp_path, n)
    s.rounds(3)                    # the world settles (prog.RESTORE_DELAY)
    for g in s.games:
        g.run('SENT = {}')
    return s


def test_gains_at_the_same_time_add_up_everywhere(tmp_path):
    s = _settled(tmp_path, 4)      # slot 4 gains nothing and stays quiet
    s.gain(1, 20)
    s.gain(2, 50)
    s.gain(3, 30)
    s.rounds()
    assert [s.total(slot) for slot in range(1, 5)] == [1100] * 4


def test_two_players(tmp_path):
    s = _settled(tmp_path, 2)
    s.gain(1, 20)
    s.gain(2, 50)
    s.rounds()
    assert [s.total(1), s.total(2)] == [1070, 1070]
    s.gain(2, 5)
    s.rounds()
    assert [s.total(1), s.total(2)] == [1075, 1075]


def test_a_line_seen_twice_does_nothing_at_a_guest(tmp_path):
    s = _settled(tmp_path, 3)
    s.gain(2, 50)
    s.game(2).run('CLOCK = CLOCK + 3 prog.tick()')
    line = s.take_sent(2)[0]
    assert line[0] == "prog" and line[-1] == 50       # the own gain goes with it
    for _ in range(2):
        s.deliver(3, line, 2)
        s.game(3).run('CLOCK = CLOCK + 3 prog.tick()')
    assert s.total(3) == 1050


def test_the_host_says_no_gain(tmp_path):
    s = _settled(tmp_path, 2)
    s.gain(1, 20)
    s.game(1).run('CLOCK = CLOCK + 3 prog.tick()')
    line = s.take_sent(1)[0]
    assert line[-1] == 0


def test_no_gain_before_the_world_has_settled(tmp_path):
    s = _settled(tmp_path, 2)
    g = s.game(2)
    # A new world: the save's exp comes in as a jump, not as a gain.
    g.run('prog.reset() PS = newPS({}, {}, 4, 0)')
    g.run('CLOCK = CLOCK + 3 prog.tick()')
    assert all(line[-1] == 0 for line in s.take_sent(2))


def test_exp_inside_the_mirror_wrapper_is_no_gain(tmp_path):
    s = _settled(tmp_path, 3)
    # A quest completed by guest 2: its own game gives the reward, and every
    # other game gives it again when the quest is completed there on its word.
    s.gain(2, 40)
    for slot in (1, 3):
        s.game(slot).run('prog.mirrored(function() PS:GainExp({ Amount = 40 }) end)')
    s.rounds()
    assert [s.total(slot) for slot in range(1, 4)] == [1040] * 3


def test_a_line_without_a_gain_is_merged_as_the_largest(tmp_path):
    s = _settled(tmp_path, 2)
    s.game(1).run('prog.handle({ "prog", "9", "1", "60", "0", "", "", "3", from = 2 })')
    s.game(1).run('CLOCK = CLOCK + 3 prog.tick()')
    assert s.total(1) == 1060
    s.game(1).run('prog.handle({ "prog", "9", "1", "30", "0", "", "", "3", from = 2 })')
    s.game(1).run('CLOCK = CLOCK + 3 prog.tick()')
    assert s.total(1) == 1060


@pytest.mark.parametrize("bad", ["-50", "x", ""])
def test_a_bad_gain_counts_nothing(tmp_path, bad):
    s = _settled(tmp_path, 2)
    s.game(1).run('prog.handle({ "prog", "9", "1", "0", "0", "", "", "3", "%s", from = 2 })' % bad)
    s.game(1).run('CLOCK = CLOCK + 3 prog.tick()')
    assert s.total(1) == 1000
