"""net.lua: states carry a version, so every game ends with the same word
(docs/realtime-protocol.md). Three real links, the lines between them handed
over in every order the network may give."""
import random

from conftest import Game


def _games(tmp_path, n=3):
    games = {}
    for slot in range(1, n + 1):
        g = Game(tmp_path, f"g{slot}")
        g.run(f'net = require("net") net.init("g{slot}") state = {{}}')
        g.write_in(f"steam|0|slot|{slot}|8\n")
        g.run("net.receive()")
        g.sent = 0
        games[slot] = g
    return games


def _press(g, kind, *fields):
    """This player changes it: its own game has it at once, the line goes out."""
    args = ", ".join(f'"{f}"' for f in fields)
    g.run(f'state["{kind}|{fields[0]}"] = "{fields[-1]}" net.send("{kind}", {args})')


def _new_lines(g):
    lines = [ln for ln in g.out_lines()]
    new, g.sent = lines[g.sent:], len(lines)
    return new


def _take(g, frm, line):
    g.write_in(f"{frm}>{line}\n")
    g.run('for _, m in ipairs(net.receive()) do state[m[1] .. "|" .. m[3]] = m[#m] end')


def _all(games, key):
    return {g.eval(f'state["{key}"]') for g in games.values()}


def test_crossed_presses_end_the_same_in_every_game(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    rng = random.Random(11)
    games = _games(tmp_path)
    queues = {(a, b): [] for a in games for b in games if a != b}
    for _ in range(60):
        # A few players press the same lever before anyone hears of the others.
        for slot in rng.sample(list(games), rng.randint(1, 3)):
            _press(games[slot], "switch", "i5", rng.randint(0, 1))
            for line in _new_lines(games[slot]):
                for b in games:
                    if b != slot:
                        queues[(slot, b)].append(line)
        while any(queues.values()) and rng.random() < 0.9:
            pair = rng.choice([p for p, q in queues.items() if q])
            _take(games[pair[1]], pair[0], queues[pair].pop(0))
        if not any(queues.values()):
            assert len(_all(games, "switch|i5")) == 1
    while any(queues.values()):
        pair = rng.choice([p for p, q in queues.items() if q])
        _take(games[pair[1]], pair[0], queues[pair].pop(0))
    assert len(_all(games, "switch|i5")) == 1


def test_the_handlers_get_the_fields_without_the_mark(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    a, b = _games(tmp_path, 2).values()
    a.run('net.send("cdir", "i9", "-", 1, 2) net.send("sockst", "i9", "In", 2)')
    lines = _new_lines(a)
    assert lines == ["cdir|1|i9|-|1|2|~1.1", "sockst|2|i9|In|2|~2.1"]
    b.write_in("".join(f"1>{ln}\n" for ln in lines))
    b.run('got = net.receive()')
    assert b.eval("#got[1]") == 6 and b.eval("got[1][6]") == "2" and b.eval("got[2][5]") == "2"


def test_two_sockets_of_one_module_are_two_states(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    b = _games(tmp_path, 2)[2]
    b.write_in("1>sockst|1|i9|In|2|~5.1\n1>sockst|2|i9|Out|1|~4.1\n1>sockst|3|i9|In|0|~4.1\n")
    b.run('got = net.receive()')
    assert b.eval("#got") == 2 and b.eval("net.outdated") == 1


def test_a_guest_just_come_in_is_heard(tmp_path, monkeypatch):
    """Its number starts above what the others have used: from the host's
    round trip table, before its world has settled."""
    monkeypatch.chdir(tmp_path)
    games = _games(tmp_path)
    for _ in range(5):
        _press(games[1], "switch", "i5", 1)
    for line in _new_lines(games[1]):
        _take(games[2], 1, line)
    late = games[3]
    late.run('lat = require("latency") lat.init(net, function() end)')
    host = games[1]
    host.run('lat = require("latency") lat.init(net, function() end) lat.hostTick()')
    late.write_in("1>" + _new_lines(host)[-1] + "\n")
    late.run("for _, m in ipairs(net.receive()) do lat.apply(m) end")
    _press(late, "switch", "i5", 0)
    for line in _new_lines(late):
        _take(games[1], 3, line)
        _take(games[2], 3, line)
    assert _all(games, "switch|i5") == {"0"}


def test_a_snapshot_names_the_word_that_counts_and_is_no_new_one(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    host = _games(tmp_path, 2)[1]
    host.write_in("2>switch|9|i5|1|~7.2\n")
    host.run('net.receive() net.sendTo(2, "switch", "i5", 1) net.sendTo(2, "switch", "i6", 1)')
    assert host.out_lines() == ["@2|switch|1|i5|1|~7.2", "@2|switch|2|i6|1"]
    host.run('net.worldLeft() net.sendTo(2, "switch", "i5", 1) net.send("switch", "i5", 0)')
    assert host.out_lines()[2:] == ["@2|switch|3|i5|1", "switch|4|i5|0|~8.1"]
