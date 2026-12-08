"""The session with up to eight players: slots, relaying, addressed lines."""
import os
import random
import time

import pytest

import coopnet
import rudp
import session


class Wire:
    """In-memory network: every link has an address, frames arrive in order."""

    def __init__(self):
        self.links = {}

    def link(self, addr):
        l = MemLink(self, addr)
        self.links[addr] = l
        return l


class MemLink:
    def __init__(self, wire, addr):
        self.wire, self.addr, self.inbox, self.raw = wire, addr, [], []

    def send_to(self, addr, data, reliable=True):
        if addr in self.wire.links:
            self.wire.links[addr].inbox.append((self.addr, data))

    def send_raw(self, addr, data):
        if addr in self.wire.links:
            self.wire.links[addr].raw.append((self.addr, data))

    def receive(self):
        out, self.inbox = self.inbox, []
        return out

    def addr_id(self, addr):
        return f"mem:{addr}"

    def pending(self, addr):
        return 0


def _table(n, most=8):
    """A host and n guests that have said hello; returns (host, guests, lua)
    where lua[s] collects what session s hands to its mod."""
    wire = Wire()
    host = session.Session()
    host.host(wire.link("H"), most)
    guests = []
    for i in range(n):
        g = session.Session()
        g.join(wire.link(f"G{i}"), "H")
        guests.append(g)
    lua = {id(s): [] for s in [host] + guests}

    def pump(rounds=4):
        for _ in range(rounds):
            for s in [host] + guests:
                lua[id(s)].extend(s.step())
                s.flush()

    for i, g in enumerate(guests):
        g.from_lua(b"hello|1|0.5||G%d" % i)
        pump()
    return host, guests, lua, pump


def test_eight_players_get_slots_one_to_eight():
    host, guests, lua, pump = _table(7)
    assert host.slot == 1 and [g.slot for g in guests] == [2, 3, 4, 5, 6, 7, 8]
    assert host.player_count() == 8
    for i, g in enumerate(guests):
        assert b"%d>hello|1|0.5||G%d" % (i + 2, i) in lua[id(host)]
        assert b"steam|0|slot|%d|8" % (i + 2) in lua[id(g)]


def test_ninth_player_is_told_the_session_is_full():
    host, guests, lua, pump = _table(7)
    late = session.Session()
    late.join(host.link.wire.link("late"), "H")
    late.from_lua(b"hello|1|0.5||Sen")
    got = []
    for _ in range(4):
        got.extend(late.step())
        late.flush()
        pump(1)
    assert b"steam|0|joinfull" in got and late.slot is None
    assert host.player_count() == 8
    assert not any(b"Sen" in l for l in lua[id(host)])


def test_smaller_table_is_full_sooner():
    host, guests, lua, pump = _table(3, most=3)
    assert [g.slot for g in guests] == [2, 3, None]
    assert host.is_full_for("mem:G2") and not host.is_full_for("mem:G0")


def test_broadcast_reaches_everyone_but_the_sender():
    host, guests, lua, pump = _table(7)
    guests[2].from_lua(b"door|5|open")          # slot 4
    pump()
    assert b"4>door|5|open" in lua[id(host)]
    for i, g in enumerate(guests):
        assert (b"4>door|5|open" in lua[id(g)]) == (i != 2)
    host.from_lua(b"weather|6|rain")
    pump()
    for g in guests:
        assert b"1>weather|6|rain" in lua[id(g)]
    assert not any(l.startswith(b"1>") for l in lua[id(host)])


def test_host_only_line_is_not_relayed():
    host, guests, lua, pump = _table(3)
    guests[0].from_lua(b"@1|ask|7|x")
    pump()
    assert b"2>ask|7|x" in lua[id(host)]
    assert not any(b"ask|7|x" in l for g in guests for l in lua[id(g)])


def test_line_for_one_player_reaches_only_that_player():
    host, guests, lua, pump = _table(3)
    host.from_lua(b"@3|reply|8|y")              # host -> slot 3
    guests[0].from_lua(b"@4|gift|9|z")          # slot 2 -> slot 4, through the host
    pump()
    assert b"1>reply|8|y" in lua[id(guests[1])]
    assert b"2>gift|9|z" in lua[id(guests[2])]
    assert not any(b"gift|9|z" in l for l in lua[id(host)] + lua[id(guests[0])] + lua[id(guests[1])])
    assert not any(b"reply|8|y" in l for l in lua[id(guests[0])] + lua[id(guests[2])])


def test_save_cut_keeps_its_place_among_relayed_lines():
    # lobby.lua's savecut to a joining guest marks where the host's save was
    # made: the other guests' events relayed before it must arrive before it,
    # those relayed after it after it, on the one reliable stream.
    host, guests, lua, pump = _table(3)
    guests[1].from_lua(b"drop|5|a")             # slot 3
    guests[1].flush()
    host.step()                                 # relayed to slot 2 and 4, not sent yet
    host.from_lua(b"@2|savecut|6")
    guests[1].from_lua(b"drop|7|b")
    guests[1].flush()
    host.step()
    pump()
    got = [l for l in lua[id(guests[0])] if b"drop|" in l or b"savecut|" in l]
    assert got == [b"3>drop|5|a", b"1>savecut|6", b"3>drop|7|b"]
    assert not any(b"savecut" in l for l in lua[id(guests[2])])


def test_guest_cannot_speak_for_another():
    host, guests, lua, pump = _table(3)
    # Slot 2 claims to be slot 4 on the wire: the host writes the real one.
    guests[0]._queue("H", b"*4door|1|forged", True)
    pump()
    assert b"2>door|1|forged" in lua[id(host)] and b"2>door|1|forged" in lua[id(guests[1])]
    assert not any(l.startswith(b"4>door") for s in [host] + guests for l in lua[id(s)])


def test_bad_destinations_are_dropped():
    host, guests, lua, pump = _table(2)
    for bad in (b"@9|door|1|x", b"@12|door|1|x", b"@|door|1|x", b"@x|door|1|x", b"@2"):
        guests[0].from_lua(bad)
        host.from_lua(bad)
    guests[0].from_lua(b"@7|door|2|nobody-there")
    pump()
    assert not any(b"door|" in l for s in [host] + guests for l in lua[id(s)])


def test_positions_go_unreliable_everything_else_reliable():
    sent = []

    class Spy(MemLink):
        def send_to(self, addr, data, reliable=True):
            sent.append((data, reliable))

    g = session.Session()
    g.join(Spy(Wire(), "G"), "H")
    g.from_lua(b"pos|1|0.5|1|2|3|90")
    g.from_lua(b"door|2|open")
    g.from_lua(b"@1|pos|3|0.6|1|2|3|90")
    g.flush()
    assert (b"*0pos|1|0.5|1|2|3|90\n10pos|3|0.6|1|2|3|90", False) in sent
    assert (b"*0door|2|open", True) in sent


def test_lines_are_bundled_into_frames_below_the_limit():
    sent = []

    class Spy(MemLink):
        def send_to(self, addr, data, reliable=True):
            sent.append(data)

    g = session.Session()
    g.join(Spy(Wire(), "G"), "H")
    for i in range(100):
        g.from_lua(b"door|%d|" % i + b"x" * 40)
    g.flush()
    assert 1 < len(sent) < 10
    # Packed by the raw size; big frames then go compressed.
    raw = [session.Session._unzip(f) if f[:1] == session.ZIP else f for f in sent]
    assert any(f[:1] == session.ZIP for f in sent)
    assert all(len(f) <= session.MAX_FRAME for f in raw + sent)
    assert sum(f.count(b"\n") + 1 for f in raw) == 100


def test_leaving_guest_frees_its_slot_for_the_next():
    host, guests, lua, pump = _table(3)
    guests[1].leave()
    pump()
    assert b"steam|0|peerleft|3|bye" in lua[id(host)]
    assert host.player_count() == 3
    new = session.Session()
    new.join(host.link.wire.link("N"), "H")
    lua[id(new)] = []
    new.from_lua(b"hello|1|0.5||Ny")
    for _ in range(4):
        lua[id(new)].extend(new.step())
        new.flush()
        pump(1)
    assert new.slot == 3
    # The player's last lines come before the word that it left.
    h = lua[id(host)]
    assert h.index(b"steam|0|peerleft|3|bye") < h.index(b"steam|0|peer|3|mem:N")


def test_second_hello_keeps_the_slot():
    host, guests, lua, pump = _table(2)
    guests[0].from_lua(b"hello|2|0.5||G0")
    pump()
    assert guests[0].slot == 2 and host.player_count() == 3
    assert sum(l.startswith(b"steam|0|peer|2|") for l in lua[id(host)]) == 1


def test_old_two_player_client_gets_a_version_answer():
    host, guests, lua, pump = _table(1)
    host.version = "0.5"
    old = host.link.wire.link("old")
    old.send_to("H", b"hello|3|0.4|mods|Gammal")
    pump()
    assert old.raw == [("H", b"welcome|1|0.5||")]
    assert host.player_count() == 2
    assert not any(b"Gammal" in l for l in lua[id(host)])


def test_quiet_guest_keeps_its_slot_until_a_newcomer_needs_it(monkeypatch):
    host, guests, lua, pump = _table(2, most=3)
    t = [1000.0]
    monkeypatch.setattr(session.time, "monotonic", lambda: t[0])
    for p in host.peers.values():
        p.heard = t[0]
    t[0] += 60                              # both guests quiet for a minute
    host.step()
    assert host.player_count() == 3        # nobody thrown out for being quiet
    guests[0].from_lua(b"door|1|back")     # slot 2 is back and simply goes on
    guests[0].flush()
    got = host.step()
    assert b"2>door|1|back" in got
    late = session.Session()
    late.join(host.link.wire.link("late"), "H")
    late.from_lua(b"hello|1|0.5||Sen")
    late.flush()
    got = host.step()
    # Full, but slot 3 has been quiet: the newcomer gets it.
    assert b"steam|0|peerleft|3|timeout" in got and any(l.startswith(b"steam|0|peer|3|mem:late") for l in got)
    assert host.player_count() == 3


def test_malformed_file_line_does_not_end_the_session(tmp_path):
    host, guests, lua, pump = _table(1)
    calls = []

    def boom(addr, line):
        calls.append(line)
        raise ValueError("kaputt")

    host.on_file = boom
    guests[0]._queue("H", b"!file|x|notanumber|1|d|_klient.sav|AAAA", True)
    guests[0].from_lua(b"door|1|after")
    pump()
    assert calls and b"2>door|1|after" in lua[id(host)]


def test_transfer_parse_refuses_bad_lines():
    import transfer
    assert transfer.parse(b"file|t|x|2|d|n|AA") is None
    assert transfer.parse(b"file|t|5|2|d|n|AA") is None
    assert transfer.parse(b"file|t|-1|2|d|n|AA") is None
    assert transfer.parse(b"file|\xff|0|2|d|n|AA") is None
    assert transfer.parse(b"file|t|1|2|d|n|AA") == ("t", 1, 2)


def test_new_frame_waits_behind_the_queue():
    sent = []
    a = rudp.DatagramLink()
    a.sock = object()
    a._wire = lambda data, addr: sent.append(data)
    addr = ("127.0.0.1", 1)
    for i in range(rudp.WINDOW + 3):
        a.send_to(addr, b"f%d" % i)
    ch = a.channels[addr]
    assert len(ch.queue) == 3
    # Acks free the window; a frame sent before the next tick goes behind the queue.
    ch.unacked.clear()
    a.send_to(addr, b"new")
    assert list(ch.queue)[-1] == (b"", b"new")
    a.tick()
    order = [d.split(b"|", 1)[1] for d in sent if d.startswith(b"R")][rudp.WINDOW:]
    assert order == [b"f%d" % i for i in range(rudp.WINDOW, rudp.WINDOW + 3)] + [b"new"]


def test_strangers_cannot_push_out_a_players_channel(monkeypatch):
    monkeypatch.setattr(rudp, "ADDRESSES_MAX", 4)
    a = rudp.DatagramLink()
    a.sock = object()
    a._wire = lambda data, addr: None
    player = ("10.0.0.1", 5)
    a.protected = lambda addr: addr == player
    a.send_to(player, b"x")
    for i in range(20):
        a._reliable(b"Re%d.0.0|hi" % i, ("6.6.6.6", i), 100.0 + i, [])
    assert player in a.channels and len(a.channels) <= 4


def test_guest_ignores_everyone_but_its_host():
    host, guests, lua, pump = _table(2)
    stranger = host.link.wire.link("X")
    stranger.send_to("G0", b"*1door|1|fake-host")
    stranger.send_to("G0", b"!slot|7|8")
    pump()
    assert guests[0].slot == 2
    assert not any(b"fake-host" in l for l in lua[id(guests[0])])


def test_host_role_is_kept_when_asked_again():
    host, guests, lua, pump = _table(2)
    host.host(host.link, 4)
    assert host.player_count() == 3 and host.max_players == 4


# --- over real sockets --------------------------------------------------

def _lua(bridge, line):
    with open(bridge.out_path, "ab") as f:
        f.write(line.encode("utf-8") + b"\n")


def _in(bridge):
    return open(bridge.in_path, "rb").read().decode("utf-8")


@pytest.mark.parametrize("loss", [0.0, 0.2])
def test_eight_bridges_over_udp(tmp_path, loss):
    """Eight coopnets on loopback, optionally losing a fifth of all datagrams:
    every reliable line reaches every other game exactly once and in order."""
    base = 47300 if loss == 0.0 else 47320
    bridges = []
    for i in range(8):
        d = tmp_path / f"p{i}"
        d.mkdir()
        link = coopnet.UdpLink(base + i, None if i == 0 else f"127.0.0.1:{base}")
        if loss:
            rng = random.Random(i)
            link.loss = lambda data, rng=rng: rng.random() < loss
        bridges.append(coopnet.Bridge(str(d), link, str(tmp_path / f"save{i}")))
    host, guests = bridges[0], bridges[1:]

    def run(until, seconds=30):
        end = time.monotonic() + seconds
        while time.monotonic() < end:
            for b in bridges:
                b.step()
            if until():
                return True
            time.sleep(0.001)
        return False

    try:
        _lua(host, "steam|1|host|8|0.5")
        for i, g in enumerate(guests):
            _lua(g, "steam|1|join|udp")
            _lua(g, f"hello|2|0.5||G{i}")
            assert run(lambda: g.session.slot is not None)
        assert sorted(g.session.slot for g in guests) == [2, 3, 4, 5, 6, 7, 8]
        slot = {id(b): b.session.slot for b in bridges}

        n = 30
        for k in range(n):
            for b in bridges:
                _lua(b, f"evt|{k}|from{slot[id(b)]}")
                _lua(b, f"pos|{k}|0.1|1|2|3|4")

        def all_in():
            for b in bridges:
                text = _in(b)
                for other in bridges:
                    if other is not b and f"{slot[id(other)]}>evt|{n - 1}|" not in text:
                        return False
            return True

        assert run(all_in)
        for b in bridges:
            lines = _in(b).splitlines()
            for other in bridges:
                s = slot[id(other)]
                got = [l.split("|")[1] for l in lines if l.startswith(f"{s}>evt|")]
                assert got == ([] if other is b else [str(k) for k in range(n)])
            if not loss:
                assert sum(l.split(">", 1)[-1].startswith("pos|") for l in lines) == 7 * n
        # 7 guests' lines to 6 others each.
        assert host.session.relayed >= 7 * 6 * n

        # The world copy goes to one joining player while the others play on.
        src = tmp_path / "save0" / "w.sav"    # in the host's Coop folder
        src.write_bytes(os.urandom(200_000))
        target = guests[3]
        _lua(host, f"@{target.session.slot}|sendfile|9|{src.name}|_klient.sav")
        assert run(lambda: "savefile|0|" in _in(target) and f"filesent|0|_klient.sav|{target.session.slot}" in _in(host), seconds=40)
        assert (tmp_path / "save4" / "_klient.sav").read_bytes() == src.read_bytes()
        assert not any("savefile|" in _in(g) for g in guests if g is not target)
    finally:
        for b in bridges:
            b.link.sock.close()


def test_reliable_frames_survive_heavy_loss_in_order():
    a, b = rudp.DatagramLink(), rudp.DatagramLink()
    a.sock, b.sock = rudp.DatagramLink.open_socket(47340), rudp.DatagramLink.open_socket(47341)
    rng = random.Random(1)
    a.loss = b.loss = lambda data: rng.random() < 0.4
    to_b, to_a = ("127.0.0.1", 47341), ("127.0.0.1", 47340)
    try:
        for i in range(600):                # more than the window
            a.send_to(to_b, b"n%d" % i)
        got = []
        end = time.monotonic() + 30
        while time.monotonic() < end and len(got) < 600:
            got.extend(f for _, f in b.receive())
            a.receive()
            a.tick()
            b.tick()
            time.sleep(0.001)
        assert got == [b"n%d" % i for i in range(600)]
        assert a.pending(to_b) == 0 or a.channels[to_b].unacked  # acks may still be on their way
        # The other side starts over (a restarted game on the same port).
        b.channels = {}
        a.channels = {}
        a.send_to(to_b, b"again")
        back = []
        end = time.monotonic() + 10
        while time.monotonic() < end and not back:
            back.extend(f for _, f in b.receive())
            a.receive()
            a.tick()
            b.tick()
            time.sleep(0.001)
        assert back == [b"again"]
        assert to_a in b.channels
    finally:
        a.sock.close()
        b.sock.close()


def test_restarted_sender_is_not_taken_for_old_frames():
    a, b = rudp.DatagramLink(), rudp.DatagramLink()
    a.sock, b.sock = rudp.DatagramLink.open_socket(47342), rudp.DatagramLink.open_socket(47343)
    to_b = ("127.0.0.1", 47343)

    def deliver(want):
        got = []
        end = time.monotonic() + 5
        while time.monotonic() < end and len(got) < want:
            got.extend(f for _, f in b.receive())
            a.receive()
            a.tick()
            b.tick()
            time.sleep(0.001)
        return got

    try:
        for i in range(5):
            a.send_to(to_b, b"old%d" % i)
        assert deliver(5) == [b"old%d" % i for i in range(5)]
        a.channels = {}                     # a's game restarted: numbering begins again
        a.send_to(to_b, b"new0")
        a.send_to(to_b, b"new1")
        assert deliver(2) == [b"new0", b"new1"]
    finally:
        a.sock.close()
        b.sock.close()
