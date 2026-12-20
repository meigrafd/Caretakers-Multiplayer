"""net.lua's shared object store ("States with a version"): the mark a sent
line carries, what counts when lines come (the number, then the lower slot),
the digests and entries drift.lua folds, the repairs (stateTake, statePrime,
stateResend, sendTo), worldLeft and M.STATE_KINDS."""
import re

from conftest import SCRIPTS, table


def _guest(game):
    """net as game slot 2, a guest the host has let in (steam|0|slot|2|8)."""
    net = game.require("net")
    net.init("main")
    game.write_in("steam|0|slot|2|8\n")
    net.receive()
    return net


def test_a_sent_state_line_carries_its_mark_and_is_kept(game):
    # net.send on a store kind writes "~<number>.<slot>" and keeps the word with it.
    net = _guest(game)
    net.send("doorstate", "/Door.A", "2")
    line = game.out_lines()[-1]
    f = line.split("|")
    assert f[:4] == ["doorstate", "1", "/Door.A", "2"]
    mark = f[4]
    assert mark[0] == "~" and mark.endswith(".2")
    assert int(mark[1:-2]) == net.stateTop()
    assert dict(net.stateEntries("doorstate").items()) == {"/Door.A": "2" + mark}


def test_a_newer_word_replaces_and_an_older_line_is_dropped(game):
    # A received line with a higher number replaces the entry and is delivered;
    # one with a lower number is dropped (outdated grows) and the entry stays.
    net = _guest(game)
    game.write_in("1>doorstate|5|/Door.A|2|~7.1\n")
    got = list(net.receive().values())
    assert len(got) == 1
    assert table(got[0]) == ["doorstate", "5", "/Door.A", "2"]
    assert got[0]["from"] == 1
    assert dict(net.stateEntries("doorstate").items()) == {"/Door.A": "2~7.1"}
    # The lower number: not delivered, counted as outdated, the entry stays.
    game.write_in("1>doorstate|6|/Door.A|3|~6.1\n")
    assert list(net.receive().values()) == []
    assert net.outdated == 1
    assert dict(net.stateEntries("doorstate").items()) == {"/Door.A": "2~7.1"}


def test_equal_numbers_the_lower_slot_wins_in_both_orders(game):
    # Equal version numbers: the lower slot counts, whichever order they come.
    net = _guest(game)
    game.write_in("1>doorstate|5|/Door.A|a|~7.3\n")
    assert len(list(net.receive().values())) == 1
    assert dict(net.stateEntries("doorstate").items()) == {"/Door.A": "a~7.3"}
    # The lower slot now: it replaces the higher one and is delivered.
    game.write_in("1>doorstate|6|/Door.A|b|~7.1\n")
    got = list(net.receive().values())
    assert len(got) == 1 and table(got[0]) == ["doorstate", "6", "/Door.A", "b"]
    assert dict(net.stateEntries("doorstate").items()) == {"/Door.A": "b~7.1"}
    # The other order: the higher slot after the lower one is dropped.
    game.write_in("1>doorstate|7|/Door.A|c|~7.3\n")
    assert list(net.receive().values()) == []
    assert net.outdated == 1
    assert dict(net.stateEntries("doorstate").items()) == {"/Door.A": "b~7.1"}


def test_state_digest_folds_the_entries_like_drifts_hash(game):
    # stateDigest(kind) is the count and xor of the entries' hashes, kept as
    # they change: equal to folding stateEntries by hand with drift's fnv,
    # also after a replacement and an added object; a cutoff later than the
    # first entries leaves only the later one in.
    net = _guest(game)
    d = game.require("drift")

    def folded(kind, cutoff=None):
        entries = net.stateEntries(kind) if cutoff is None else net.stateEntries(kind, cutoff)
        n, x = 0, 0
        for k, text in entries.items():
            n, x = n + 1, x ^ d.fnv(k + "=" + text)
        return n, x

    net.send("doorstate", "/Door.A", "2")
    assert net.stateDigest("doorstate") == folded("doorstate")
    # An entry replaced: the digest follows, still equal to the fold.
    net.send("doorstate", "/Door.A", "3")
    assert dict(net.stateEntries("doorstate").items()) == {"/Door.A": "3~2.2"}
    assert net.stateDigest("doorstate") == folded("doorstate")
    # A second object added.
    net.send("doorstate", "/Door.B", "0")
    assert dict(net.stateEntries("doorstate").items()) == {"/Door.A": "3~2.2", "/Door.B": "0~3.2"}
    assert net.stateDigest("doorstate") == folded("doorstate")
    # A cutoff later than the first entries: only the later one counts.
    game.clock += 1
    net.send("doorstate", "/Door.C", "4")
    assert net.stateDigest("doorstate", game.clock) == (1, d.fnv("/Door.C=4~4.2"))
    assert dict(net.stateEntries("doorstate", game.clock).items()) == {"/Door.C": "4~4.2"}
    assert net.stateDigest("doorstate") == folded("doorstate")


def test_sockst_takes_two_fields_as_its_object(game):
    # sockst names its object with fields 3 and 4: the key is "object|field".
    net = _guest(game)
    net.send("sockst", "/Box.A", "3", "on")
    assert game.out_lines()[-1] == "sockst|1|/Box.A|3|on|~1.2"
    assert dict(net.stateEntries("sockst").items()) == {"/Box.A|3": "on~1.2"}


def test_several_value_fields_and_an_empty_value_are_kept(game):
    # A value of several fields stays joined with "|" on the wire and in the
    # entry; a state line with no value field is kept as "~.." with "".
    net = _guest(game)
    net.send("paint", "/Wall.A", "0.5", "0.25", "1")
    assert game.out_lines()[-1] == "paint|1|/Wall.A|0.5|0.25|1|~1.2"
    assert dict(net.stateEntries("paint").items()) == {"/Wall.A": "0.5|0.25|1~1.2"}
    net.send("lvl", "/Gate.A")
    assert game.out_lines()[-1] == "lvl|2|/Gate.A|~2.2"
    assert dict(net.stateEntries("lvl").items()) == {"/Gate.A": "~2.2"}


def test_state_take_mends_an_older_entry_from_the_host(game):
    # A repair from the host: a newer word replaces the entry and hands the
    # line on (from = M.HOST); the same text again is "same"; an older text
    # is "newer" and the entry stays; text without a version is nil.
    net = _guest(game)
    net.send("doorstate", "/Door.A", "2")            # the entry is "2~1.2"
    got = net.stateTake("doorstate", "/Door.A", "0~99.1")
    assert table(got) == ["doorstate", "1", "/Door.A", "0"]
    assert got["from"] == net.HOST
    assert dict(net.stateEntries("doorstate").items()) == {"/Door.A": "0~99.1"}
    assert net.stateTake("doorstate", "/Door.A", "0~99.1") == "same"
    assert net.stateTake("doorstate", "/Door.A", "2~1.1") == "newer"
    assert dict(net.stateEntries("doorstate").items()) == {"/Door.A": "0~99.1"}
    assert net.stateTake("doorstate", "/Door.A", "open") is None


def test_state_prime_notes_a_host_entry_only_when_there_is_none(game):
    # statePrime notes the host's word for an object this game has none for;
    # an object that already has a word keeps it.
    net = _guest(game)
    assert net.statePrime("doorstate", "/Door.A", "2~7.1") is True
    assert dict(net.stateEntries("doorstate").items()) == {"/Door.A": "2~7.1"}
    assert net.statePrime("doorstate", "/Door.A", "5~8.1") is False
    assert dict(net.stateEntries("doorstate").items()) == {"/Door.A": "2~7.1"}


def test_state_resend_says_the_word_again_with_the_same_mark(game):
    # A repair resend: the line again to everyone ("@*R|") with the version
    # it already has, no new number; false for an object without an entry.
    net = _guest(game)
    net.send("doorstate", "/Door.A", "2")
    first = game.out_lines()[-1]
    mark = first.rsplit("|", 1)[1]
    top = net.stateTop()
    assert net.stateResend("doorstate", "/Door.A") is True
    lines = game.out_lines()
    assert lines[-1].startswith("@*R|doorstate|")
    assert lines[-1].endswith("|/Door.A|2|" + mark)
    assert net.stateTop() == top
    assert net.stateResend("doorstate", "/Door.Nope") is False


def test_send_to_one_player_carries_the_mark_without_making_a_new_one(game):
    # A line to one player carries the word that counts already (no new
    # number); an object without an entry goes without a mark.
    net = _guest(game)
    net.send("doorstate", "/Door.A", "2")
    top = net.stateTop()
    net.sendTo(3, "doorstate", "/Door.A", "2")
    net.sendTo(3, "doorstate", "/Door.Nope", "1")
    lines = game.out_lines()
    assert lines[-2] == "@3|doorstate|2|/Door.A|2|~1.2"
    assert lines[-1] == "@3|doorstate|3|/Door.Nope|1"
    assert net.stateTop() == top


def test_world_left_empties_the_store_but_the_number_goes_on(game):
    # worldLeft drops every entry and digest; stateTop does not fall back.
    net = _guest(game)
    net.send("doorstate", "/Door.A", "2")
    assert net.stateDigest("doorstate")[0] == 1
    top = net.stateTop()
    net.worldLeft()
    assert dict(net.stateEntries("doorstate").items()) == {}
    assert net.stateDigest("doorstate") == (0, 0)
    assert net.stateTop() == top


def test_state_kinds_are_sorted_and_cover_every_kind_of_the_source(game):
    # M.STATE_KINDS lists every kind of STATE_KEY in net.lua's source, sorted.
    src = (SCRIPTS / "net.lua").read_text(encoding="utf-8")
    block = re.search(r"local STATE_KEY = \{([^}]*)\}", src).group(1)
    expected = sorted(re.findall(r"(\w+) = \d+", block))
    assert expected  # the source really was read
    net = game.require("net")
    assert table(net.STATE_KINDS) == expected

def _host(tmp_path, monkeypatch):
    from conftest import Game
    h = Game(tmp_path / "h")
    monkeypatch.chdir(h.root)
    hn = h.require("net")
    hn.init("main")
    h.write_in("steam|0|slot|1|8\n")
    hn.receive()
    return h, hn


def test_a_change_made_while_alone_is_noted_and_the_next_guest_gets_it_as_the_newer_word(tmp_path, monkeypatch):
    # Friend leaves, the host plays on, the friend comes back: the store kept
    # "on" from before, the snapshot said "off" under that old number, and the
    # comparison then switched it on again at the guest only (audit 2026-12-15).
    h, hn = _host(tmp_path, monkeypatch)
    hn.send("switch", "iS", 1)
    hn.alone = True
    hn.send("switch", "iS", 0)
    hn.alone = False
    assert dict(hn.stateEntries("switch").items()) == {"iS": "0~2.1"}
    assert not any("iS|0" in l for l in h.out_lines())          # nothing was written while alone
    hn.sendTo(2, "switch", "iS", 0)
    assert [l for l in h.out_lines() if l.startswith("@2|switch")][-1].endswith("|iS|0|~2.1")


def test_the_hosts_snapshot_with_another_value_than_noted_is_a_change(tmp_path, monkeypatch):
    h, hn = _host(tmp_path, monkeypatch)
    hn.send("switch", "iS", 1)
    hn.sendTo(2, "switch", "iS", 1)                              # as noted: the old number
    assert [l for l in h.out_lines() if l.startswith("@2|switch")][-1].endswith("|iS|1|~1.1")
    hn.sendTo(2, "switch", "iS", 0)                              # the world says otherwise
    assert [l for l in h.out_lines() if l.startswith("@2|switch")][-1].endswith("|iS|0|~2.1")
    assert dict(hn.stateEntries("switch").items()) == {"iS": "0~2.1"}


def test_a_guests_line_for_one_player_never_gets_a_new_number(tmp_path, monkeypatch):
    from conftest import Game
    g = Game(tmp_path / "g")
    monkeypatch.chdir(g.root)
    gn = g.require("net")
    gn.init("main")
    g.write_in("steam|0|slot|2|8\n")
    gn.receive()
    gn.send("switch", "iS", 1)
    gn.sendTo(3, "switch", "iS", 0)
    assert dict(gn.stateEntries("switch").items()) == {"iS": "1~1.2"}


def test_a_long_line_is_hashed_by_the_dll_and_the_word_can_be_read(game):
    # A chip's program is 37 kB of text: 2 ms in Lua. Short ones stay here.
    net = _guest(game)
    game.run('asked = 0 CoopNativeFnv = function(s) asked = asked + 1 local h = 0x811c9dc5 '
             'for i = 1, #s do h = ((h ~ s:byte(i)) * 0x01000193) & 0xffffffff end return h end')
    net.send("sigset", "i-5", "ab" * 200, "0102=i-9#Mod")
    assert game.eval("asked") == 1
    assert net.stateValue("sigset", "i-5") == "ab" * 200 + "|0102=i-9#Mod"
    assert net.stateValue("sigset", "i-6") is None
    drift = game.require("drift")
    assert "%d:%08x" % net.stateDigest("sigset") == drift.fold(net.stateEntries("sigset"))
    net.send("doorstate", "/Door.A", "2")
    assert game.eval("asked") == 1
