"""Oversized lines (pieces, compression, caps), send results and backpressure
(the session's hold queue, the save transfer's gates)."""
import collections
import errno
import os
import random
import time
import zlib

import coopnet
import rudp
import session
import steam
import transfer
from test_session import MemLink, Wire, _table


# --- rudp: pieces, send errors, byte pending, queue cap -----------------------

def _bare(monkeypatch=None):
    link = rudp.DatagramLink()
    link.sock = object()
    sent = []
    link._wire = lambda data, addr: sent.append(data)
    return link, sent


def _pump(a, b, want, seconds=20):
    got = []
    end = time.monotonic() + seconds
    while time.monotonic() < end and len(got) < want:
        got.extend(f for _, f in b.receive())
        a.receive()
        a.tick()
        b.tick()
        time.sleep(0.001)
    return got


def test_big_frame_arrives_whole_under_loss_and_in_order():
    a, b = rudp.DatagramLink(), rudp.DatagramLink()
    a.sock, b.sock = rudp.DatagramLink.open_socket(47360), rudp.DatagramLink.open_socket(47361)
    rng = random.Random(7)
    a.loss = b.loss = lambda data: rng.random() < 0.05
    to_b = ("127.0.0.1", 47361)
    big = os.urandom(70_000)
    try:
        a.send_to(to_b, b"before")
        assert a.send_to(to_b, big) == rudp.OK
        a.send_to(to_b, b"between")
        a.send_to(to_b, big[:5000])
        a.send_to(to_b, b"after")
        got = _pump(a, b, 5)
        assert got == [b"before", big, b"between", big[:5000], b"after"]
    finally:
        a.sock.close()
        b.sock.close()


def test_pieces_fit_one_datagram():
    a, sent = _bare()
    a.send_to(("h", 1), b"x" * (rudp.PIECE * 3 + 10))
    assert len(sent) == 4
    assert all(len(d) <= rudp.PIECE + 40 for d in sent)
    assert [d.split(b"|", 1)[0].rsplit(b".", 1)[1] for d in sent] == [b"F", b"M", b"M", b"L"]
    # A frame that fits goes as before, without a flag.
    sent.clear()
    a.send_to(("h", 1), b"small")
    assert sent[0].count(b".") == 2


def _recv(link, pkts, addr=("p", 1)):
    out = []
    for p in pkts:
        link._reliable(p, addr, 1.0, out)
    return [f for _, f in out]


def test_new_epoch_in_the_middle_of_a_split_leaves_no_half_line():
    b, _ = _bare()
    got = _recv(b, [b"Re1.0.0|one", b"Re1.1.1.F|aa", b"Re1.2.1.M|bb",
                    b"Re2.0.0|fresh", b"Re1.3.1.L|cc", b"Re2.1.0|next"])
    assert got == [b"one", b"fresh", b"next"]


def test_base_resync_onto_a_piece_drops_it_cleanly():
    b, _ = _bare()
    # The receiver lost its side; the sender's oldest unacked is a middle piece.
    got = _recv(b, [b"Re1.5.5.M|bb", b"Re1.6.5.L|cc", b"Re1.7.5|ok", b"Re1.8.5.F|x", b"Re1.9.5.L|y"])
    assert got == [b"ok", b"xy"]


def test_forget_in_the_middle_of_a_split():
    b, _ = _bare()
    addr = ("p", 1)
    assert _recv(b, [b"Re1.0.0.F|aa", b"Re1.1.0.M|bb"], addr) == []
    assert b.channels[addr].partial == [b"aa", b"bb"]
    b.forget(addr)
    assert _recv(b, [b"Re1.2.2.L|cc", b"Re1.3.2|whole"], addr) == [b"whole"]


def test_too_many_pieces_are_dropped(monkeypatch):
    monkeypatch.setattr(rudp, "PIECES_MAX", 3)
    b, _ = _bare()
    got = _recv(b, [b"Re1.0.0.F|a", b"Re1.1.0.M|b", b"Re1.2.0.M|c", b"Re1.3.0.M|d", b"Re1.4.0.L|e", b"Re1.5.0|ok"])
    assert got == [b"ok"]


def test_bad_flag_is_ignored():
    b, _ = _bare()
    assert _recv(b, [b"Re1.0.0.X|bad", b"Re1.0.0|ok"]) == [b"ok"]


def test_send_error_is_logged_once(capsys):
    class Sock:
        def sendto(self, data, addr):
            raise OSError(errno.EMSGSIZE, "too big")

    a = rudp.DatagramLink()
    a.sock = Sock()
    a.send_to(("h", 1), b"one")
    a.send_to(("h", 1), b"two")
    out = capsys.readouterr().out
    assert out.count("send error") == 1 and f"errno {errno.EMSGSIZE}" in out


def test_big_unreliable_frame_is_dropped():
    a, sent = _bare()
    a.send_to(("h", 1), b"p" * (rudp.PIECE + 1), reliable=False)
    assert sent == [] and a.dropped_big == 1


def test_pending_is_in_bytes_and_a_full_queue_refuses(monkeypatch):
    monkeypatch.setattr(rudp, "WINDOW", 2)
    monkeypatch.setattr(rudp, "QUEUE_CAP", 5000)
    a, sent = _bare()
    addr = ("h", 1)
    results = [a.send_to(addr, b"x" * 1000) for _ in range(8)]
    # Two in the window, five fill the queue, the rest is refused untouched.
    assert results == [rudp.OK] * 7 + [rudp.LIMIT]
    assert a.pending(addr) == 7000
    st = a.link_status(addr)
    assert st.queued == 5000 and st.pending == 7000 and st.connected
    a._ack(b"A%s.1|" % a.channels[addr].epoch, addr, time.monotonic())
    assert a.pending(addr) == 5000
    a.tick()
    assert a.link_status(addr).queued == 3000


# --- session: line cap and compression ---------------------------------------

def test_compressed_frames_reach_everyone():
    host, guests, lua, pump = _table(3)
    lines = [b"gear|%d|" % i + b"BP_Item_Something_C," * 40 for i in range(5)]
    for line in lines:
        guests[0].from_lua(line)
    pump()
    for line in lines:
        assert b"2>" + line in lua[id(host)]
        assert b"2>" + line in lua[id(guests[1])] and b"2>" + line in lua[id(guests[2])]


def test_broken_or_oversized_compressed_frame_is_dropped():
    host, guests, lua, pump = _table(1)
    g = guests[0]
    g.link.send_to("H", session.ZIP + b"not zlib at all")
    g.link.send_to("H", session.ZIP + zlib.compress(b"*0door|1|" + b"a" * (session.LINE_MAX * 2 + 10)))
    g.link.send_to("H", session.ZIP + zlib.compress(b"*0door|2|ok")[:-3])     # cut short
    g.from_lua(b"door|3|after")
    pump()
    assert b"2>door|3|after" in lua[id(host)]
    assert not any(b"door|1|" in l or b"door|2|" in l for l in lua[id(host)])
    assert host.stats["badzip"] == 3


def test_handshake_is_never_compressed():
    sent = []

    class Spy(MemLink):
        def send_to(self, addr, data, reliable=True):
            sent.append(data)

    g = session.Session()
    g.join(Spy(Wire(), "G"), "H")
    g.from_lua(b"hello|1|0.5-mp8|" + b"SomeMod:1," * 80 + b"|Gast")
    g.from_lua(b"@2|welcome|2|0.5-mp8|" + b"SomeMod:1," * 80)
    g.flush()
    assert sent and all(f[:1] != session.ZIP for f in sent)


def test_line_over_the_cap_is_refused_and_logged(capsys):
    g = session.Session()
    g.join(MemLink(Wire(), "G"), "H")
    g.from_lua(b"pinv|1|" + b"x" * session.LINE_MAX)
    g.from_lua(b"door|2|ok")
    assert [l for ls in g.outbox.values() for l in ls] == [b"*0door|2|ok"]
    assert "b'*0pinv'" in capsys.readouterr().out


def test_dropped_guest_sending_compressed_frames_hears_who():
    host, guests, lua, pump = _table(1)
    stranger = host.link.wire.link("X")
    stranger.send_to("H", session.ZIP + zlib.compress(b"*0door|1|x" * 100))
    host.step()
    host.flush()
    assert (b"H", b"!who") in [(b"H", d) for _, d in stranger.inbox]


# --- session: backpressure and the hold queue ------------------------------

class GateLink(MemLink):
    """Scripted link state: queued bytes, queue time, and refusals."""

    def __init__(self, wire, addr):
        super().__init__(wire, addr)
        self.queued, self.qt, self.refuse = 0, 0.0, False
        self.sent = []

    def send_to(self, addr, data, reliable=True):
        if reliable and self.refuse:
            return rudp.LIMIT
        self.sent.append((addr, data, reliable))
        super().send_to(addr, data, reliable)
        return rudp.OK

    def link_status(self, addr):
        return rudp.LinkStatus(pending=self.queued, queued=self.queued, queue_time=self.qt)


def _lines(sent, reliable=True):
    out = []
    for _, data, rel in sent:
        if rel != reliable:
            continue
        if data[:1] == session.ZIP:
            data = session.Session._unzip(data)
        out.extend(data.split(b"\n"))
    return out


def _guest(link_cls=GateLink):
    wire = Wire()
    g = session.Session()
    link = link_cls(wire, "G")
    g.join(link, "H")
    return g, link


def test_uncongested_frames_are_the_same_as_before():
    plain, gated = [], []

    class Spy(MemLink):
        def send_to(self, addr, data, reliable=True):
            plain.append((addr, data, reliable))

    a, _ = _guest(Spy)
    b, link = _guest()
    for s in (a, b):
        for i in range(60):
            s.from_lua(b"door|%d|open" % i)
            s.from_lua(b"pos|%d|0.1|1|2|3|4" % i)
            s.from_lua(b"npc|%d|K%d|1|2|3" % (i, i % 4))
        s.flush()
    assert link.sent == plain and not b.held and not b.congested


def test_congested_link_holds_events_in_order_and_state_latest_wins():
    g, link = _guest()
    link.queued = 100 * 1024
    # State kinds go unreliable unless the mod asks for them reliably (@*R|):
    # those are held latest-wins like any reliable state line.
    for line in (b"door|1|a", b"@*R|npc|2|A|v1", b"door|3|b", b"@*R|npc|4|A|v2", b"@*R|npc|5|B|v1",
                 b"@*R|charge|6|x", b"@*R|swp|7|y", b"@*R|anim|8|1", b"@*R|anim|9|2", b"pos|10|0.1|1|2|3|4",
                 b"npc|12|C|v1"):
        g.from_lua(line)
    g._queue("H", b"!ka", False)
    g.flush()
    # Nothing reliable left; positions were dropped, other unreliable state is
    # held latest-wins, coopnet's own went. Bulk state sent reliably (a charge
    # drop to 0, sent once) is an event.
    assert _lines(link.sent) == [] and _lines(link.sent, False) == [b"!ka"]
    link.queued = 30 * 1024         # still above half: stays closed
    g.flush()
    assert _lines(link.sent) == []
    link.queued = 0
    g.from_lua(b"door|11|c")
    g.flush()
    assert _lines(link.sent) == [b"*0door|1|a", b"*0door|3|b", b"*Rnpc|4|A|v2", b"*Rnpc|5|B|v1",
                                 b"*Rcharge|6|x", b"*Rswp|7|y", b"*Ranim|9|2", b"*0npc|12|C|v1", b"*0door|11|c"]
    assert not g.held and not g.congested
    assert g.stats["dropped"] == 1 and g.stats["replaced"] == 2


def test_unreliable_bulk_state_is_dropped_while_congested():
    g, link = _guest()
    link.queued = 100 * 1024
    g.from_lua(b"door|1|a")
    g.flush()
    g.from_lua(b"charge|2|k=0:5.0")
    g.from_lua(b"swp|3|y")
    g.flush()
    link.queued = 0
    g.flush()
    assert _lines(link.sent) == [b"*0door|1|a"] and g.stats["dropped"] == 2


def test_each_cflow_part_is_held_on_its_own():
    # A snapshot in parts is applied only once every part has come: latest-wins
    # per sender left a congested player the last part alone.
    g, link = _guest()
    link.queued = 100 * 1024
    for snap, seq in ((1, 1), (2, 4)):
        for i in (1, 2, 3):
            g.from_lua(b"cflow|%d|%d|%d/3|c%d" % (seq + i - 1, snap, i, i))
    g.flush()
    link.queued = 0
    g.flush()
    assert _lines(link.sent) == [b"*0cflow|4|2|1/3|c1", b"*0cflow|5|2|2/3|c2", b"*0cflow|6|2|3/3|c3"]


def test_zap_header_is_not_replaced_by_ray_lines():
    g, link = _guest()
    link.queued = 100 * 1024
    g.from_lua(b"@*R|zap|1|H|mesh|mat|hdr|r1")
    g.flush()
    for seq in (2, 3, 4):
        g.from_lua(b"zap|%d|-|r%d" % (seq, seq))
    g.flush()
    link.queued = 0
    g.flush()
    # Both survive, in the order they were sent (net.lua drops an older seq).
    assert _lines(link.sent) == [b"*Rzap|1|H|mesh|mat|hdr|r1", b"*0zap|4|-|r4"]
    # A later header replaces the earlier one and goes after the rays before it.
    link.queued = 100 * 1024
    g.from_lua(b"zap|5|-|r5")
    g.from_lua(b"zap|6|H|mesh|mat|hdr|r6")
    g.from_lua(b"@*R|zap|7|0")
    g.flush()
    link.queued = 0
    g.flush()
    assert _lines(link.sent)[2:] == [b"*0zap|5|-|r5", b"*0zap|6|H|mesh|mat|hdr|r6", b"*Rzap|7|0"]


def test_congested_player_gets_the_latest_unreliable_state_once_drained():
    # boat, npc, anim go unreliable: while the link is backed up the newest
    # line per thing waits (latest-wins) instead of being lost, positions go.
    g, link = _guest()
    link.queued = 100 * 1024
    for i in range(1, 6):
        g.from_lua(b"boat|%d|B1|v%d" % (i, i))
        g.from_lua(b"npc|%d|K|v%d" % (10 + i, i))
        g.from_lua(b"anim|%d|a%d" % (20 + i, i))
        g.from_lua(b"pos|%d|0.1|1|2|3|4" % (30 + i))
    g.flush()
    assert _lines(link.sent) == [] and _lines(link.sent, False) == []
    link.queued = 0
    g.flush()
    assert _lines(link.sent) == [b"*0boat|5|B1|v5", b"*0npc|15|K|v5", b"*0anim|25|a5"]
    assert not g.held and g.stats["replaced"] == 12 and g.stats["dropped"] == 5
    # Open again: state goes unreliable as before.
    g.from_lua(b"boat|6|B1|v6")
    g.flush()
    assert _lines(link.sent, False)[-1:] == [b"*0boat|6|B1|v6"]


def test_reliable_end_replaces_the_held_unreliable_line_of_the_same_thing():
    g, link = _guest()
    link.queued = 100 * 1024
    g.from_lua(b"veh|1|V|a|1")
    g.from_lua(b"@*R|veh|2|V|b|0")
    g.flush()
    link.queued = 0
    g.flush()
    assert _lines(link.sent) == [b"*Rveh|2|V|b|0"]


def test_older_unreliable_line_never_replaces_a_newer_held_reliable_one():
    # A flush holds its reliable lines first when one of them was queued
    # first: the older stream pose came after the sendSure final pose and
    # replaced it, and the receiver dropped it as older than the rest.
    g, link = _guest()
    link.queued = 100 * 1024
    for line in (b"door|9|x", b"prop|10|crate|1|2|3", b"@*R|prop|11|crate|4|5|6", b"rest|12|crate"):
        g.from_lua(line)
    g.flush()
    link.queued = 0
    g.flush()
    assert _lines(link.sent) == [b"*0door|9|x", b"*Rprop|11|crate|4|5|6", b"*0rest|12|crate"]


def test_unheld_line_waits_behind_an_older_held_one_of_its_kind():
    # A reliable charge batch (a drop to 0) still draining: the next round's
    # unreliable charge line went out ahead of it and the stale 0 came last.
    g, link = _guest()
    link.queued = 100 * 1024
    g.from_lua(b"@*R|charge|1|k=0:0")
    g.flush()
    link.queued = 0
    link.refuse = True                  # open, but the held batch not yet out
    g.congested.clear()
    g.from_lua(b"charge|2|k=0:5.0")
    g.from_lua(b"pos|3|0.1|1|2|3|4")
    g.flush()
    assert _lines(link.sent, False) == [b"*0pos|3|0.1|1|2|3|4"]
    link.refuse = False
    g.flush()
    assert _lines(link.sent) == [b"*Rcharge|1|k=0:0", b"*0charge|2|k=0:5.0"]
    assert not g.held and not g.held_unheld
    g.from_lua(b"charge|4|k=0:6.0")
    g.flush()
    assert _lines(link.sent, False)[-1:] == [b"*0charge|4|k=0:6.0"]


def test_npc_class_line_is_not_replaced_by_class_less_ones():
    # npc.lua sends the class on one line every 2 s; a receiver makes no copy
    # without it.
    g, link = _guest()
    link.queued = 100 * 1024
    g.from_lua(b"npc|1|K|/Game/Shark.Shark_C|1|2|3")
    g.from_lua(b"npc|2|K||4|5|6")
    g.from_lua(b"npc|3|K||7|8|9")
    g.flush()
    link.queued = 0
    g.flush()
    assert _lines(link.sent) == [b"*0npc|1|K|/Game/Shark.Shark_C|1|2|3", b"*0npc|3|K||7|8|9"]


def test_long_queue_time_closes_the_gate():
    g, link = _guest()
    link.qt = 0.4
    g.from_lua(b"door|1|a")
    g.flush()
    assert _lines(link.sent) == [] and "H" in g.congested


def test_refused_frames_go_first_when_the_link_opens():
    g, link = _guest()
    link.refuse = True
    g.from_lua(b"door|1|a")
    g.from_lua(b"door|2|b")
    g.flush()
    assert _lines(link.sent) == [] and len(g.held["H"]) == 2
    g.from_lua(b"door|3|c")
    g.flush()               # still refusing: nothing lost, nothing reordered
    link.refuse = False
    g.flush()               # the gate opens again once the link has room
    assert _lines(link.sent) == [b"*0door|1|a", b"*0door|2|b", b"*0door|3|c"]


def test_held_lines_are_cleared_when_the_player_is_dropped():
    wire = Wire()
    host = session.Session()
    link = GateLink(wire, "H")
    host.host(link, 8)
    peer = host._admit("G0", time.monotonic())
    link.queued = 1 << 20
    host.from_lua(b"door|1|x")
    host.flush()
    assert host.held.get("G0")
    host._drop(peer, "timeout")
    assert "G0" not in host.held and "G0" not in host.congested


def test_lines_held_too_long_tell_the_game(monkeypatch):
    t = [100.0]
    monkeypatch.setattr(session.time, "monotonic", lambda: t[0])
    g, link = _guest()
    g.slot = 2
    link.queued = 1 << 20
    g.from_lua(b"door|1|x")
    g.flush()
    t[0] += session.HOLD_LOST_AFTER + 1
    g.flush()
    g.flush()
    assert g.out.count(b"steam|0|linklost|1|congested") == 1


def test_backlog_that_keeps_moving_is_not_lost(monkeypatch):
    t = [100.0]
    monkeypatch.setattr(session.time, "monotonic", lambda: t[0])
    g, link = _guest()
    g.slot = 2
    link.queued = 1 << 20
    n = 0
    for _ in range(40):
        n += 1
        g.from_lua(b"door|%d|" % n + b"x" * 1000)
    g.flush()
    link.queued = 20 * 1024     # open, but each drain takes less than comes in
    for _ in range(8):
        t[0] += 1.0
        for _ in range(25):
            n += 1
            g.from_lua(b"door|%d|" % n + b"x" * 1000)
        g.flush()
        assert g.held.get("H")
    assert b"steam|0|linklost|1|congested" not in g.out


def _backed_up_host(monkeypatch, t):
    monkeypatch.setattr(session.time, "monotonic", lambda: t[0])
    host = session.Session()
    link = GateLink(Wire(), "H")
    host.host(link, 8)
    peer = host._admit("G0", t[0])
    link.queued = 1 << 20
    return host, link, peer


def test_host_lets_a_guest_go_that_stays_backed_up(monkeypatch):
    t = [100.0]
    host, link, peer = _backed_up_host(monkeypatch, t)
    host.from_lua(b"door|1|x")
    host.flush()
    t[0] += session.HOLD_LOST_AFTER + 1
    host.flush()
    assert "G0" in host.peers           # a short jam: only linklost
    t[0] += session.HOLD_DROP_AFTER
    host.flush()
    assert "G0" not in host.peers and "G0" not in host.held
    assert b"steam|0|peerleft|%d|slow" % peer.slot in host.out


def test_host_bounds_the_held_lines_of_a_slow_guest(monkeypatch, capsys):
    t = [100.0]
    host, link, peer = _backed_up_host(monkeypatch, t)
    for i in range(session.HOLD_MAX_LINES + 1):
        host.from_lua(b"door|%d|x" % i)
    host.flush()
    assert "G0" not in host.peers and not host.held
    assert "cannot keep up" in capsys.readouterr().out


def test_a_guest_never_drops_its_host_for_a_backlog(monkeypatch):
    t = [100.0]
    monkeypatch.setattr(session.time, "monotonic", lambda: t[0])
    g, link = _guest()
    link.queued = 1 << 20
    g.from_lua(b"door|1|x")
    g.flush()
    t[0] += session.HOLD_DROP_AFTER + 1
    g.flush()
    assert g.held.get("H")


def test_broadcast_frame_is_compressed_once(monkeypatch):
    host, guests, lua, pump = _table(3)
    calls = []
    real = session.wire.encode
    monkeypatch.setattr(session.wire, "encode", lambda data, dict_id=1: calls.append(data) or real(data, dict_id))
    host.from_lua(b"gear|1|" + b"BP_Item_Something_C," * 40)
    host.flush()
    assert len(calls) == 1
    pump()
    assert all(b"1>gear|1|" + b"BP_Item_Something_C," * 40 in lua[id(g)] for g in guests)


def test_broadcast_frame_is_zipped_once_for_guests_without_caps(monkeypatch):
    host, guests, lua, pump = _table(3)
    for p in host.peers.values():
        p.caps = set()          # an older coopnet that never said !caps
    calls = []
    real = zlib.compress
    monkeypatch.setattr(session.zlib, "compress", lambda data, level=-1: calls.append(data) or real(data, level))
    host.from_lua(b"gear|1|" + b"BP_Item_Something_C," * 40)
    host.flush()
    assert len(calls) == 1
    pump()
    assert all(b"1>gear|1|" + b"BP_Item_Something_C," * 40 in lua[id(g)] for g in guests)


def test_leaving_sends_what_was_held():
    g, link = _guest()
    link.queued = 1 << 20
    g.from_lua(b"hostbye|1|x")
    g.flush()
    g.leave()
    assert _lines(link.sent) == [b"*0hostbye|1|x", b"!bye"]


def test_session_failed_drops_the_guest_on_the_host():
    # Steam's SessionFailed: what it had taken and not delivered is gone both
    # ways, so the guest goes as for a backlog (HOLD_DROP_AFTER) and joins
    # again with a fresh world.
    host, guests, lua, pump = _table(7)
    host.link_lost("G1")
    host.link_lost("nobody")
    assert host.out == [b"steam|0|linklost|3|session", b"steam|0|peerleft|3|session"]
    assert "G1" not in host.peers and len(host.peers) == 6
    assert sorted(p.slot for p in host.peers.values()) == [2, 4, 5, 6, 7, 8]


def test_session_failed_dropped_guest_hears_who():
    host, guests, lua, pump = _table(2)
    host.link_lost("G1")
    host.out.clear()
    guests[1].from_lua(b"door|1|open")
    pump()
    assert b"steam|0|dropped" in lua[id(guests[1])]
    assert b"steam|0|dropped" not in lua[id(guests[0])]


def test_session_failed_leaves_a_kicked_guest_to_the_kick():
    host, guests, lua, pump = _table(2)
    assert host.kick(3, now=time.monotonic())
    host.out.clear()
    host.link_lost("G1")
    assert host.out == [b"steam|0|linklost|3|session"]
    assert "G1" in host.peers


def test_session_failed_on_a_guest_in_the_session_leaves_it(capsys):
    g, link = _guest()
    g.slot = 2
    link.queued = 1 << 20
    g.from_lua(b"door|1|x")
    g.from_lua(b"door|2|y")
    g.flush()
    assert g.held.get("H")
    link.sent.clear()
    g.link_lost("H")
    assert _lines(link.sent) == [b"!bye"]         # straight out, the old lines dropped
    assert not g.held.get("H") and not [k for k in g.outbox if k[0] == "H"]
    assert g.slot is None and g.role == "guest"
    assert g.out == [b"steam|0|linklost|1|session", b"steam|0|dropped"]
    g.link_lost("H")                              # a second report: no second dropped
    assert g.out.count(b"steam|0|dropped") == 1
    assert "the Steam session to the host broke" in capsys.readouterr().out


def test_session_failed_on_a_joining_guest_only_tells_the_game():
    g, link = _guest()
    g.link_lost("H")
    g.link_lost("stranger")
    assert g.out == [b"steam|0|linklost|1|session"]
    assert g.role == "guest" and g.host_addr == "H"
    assert b"!bye" not in _lines(link.sent)


# --- save transfer: gates, budget, bookkeeping ------------------------------

class BufLink:
    """Steam-like: a send buffer per player drained at rate bytes/s; a send
    that does not fit is refused (LIMIT), as SendMessageToUser does."""
    my_id = "fake"

    def __init__(self, cap=512 * 1024, rate=256 * 1024):
        self.cap, self.rate = cap, rate
        self.buf = collections.defaultdict(collections.deque)
        self.size = collections.Counter()
        self.delivered = collections.defaultdict(list)
        self.refused = 0
        self.peak = 0
        self.state = 3

    def send_to(self, addr, data, reliable=True):
        if self.size[addr] + len(data) > self.cap:
            self.refused += 1
            return rudp.LIMIT
        self.buf[addr].append(data)
        self.size[addr] += len(data)
        self.peak = max(self.peak, self.size[addr])
        return rudp.OK

    def advance(self, dt):
        for addr, q in self.buf.items():
            budget = self.rate * dt
            while q and budget > 0:
                data = q.popleft()
                budget -= len(data)
                self.size[addr] -= len(data)
                self.delivered[addr].append(data)

    def link_status(self, addr):
        q = self.size[addr]
        return rudp.LinkStatus(connected=self.state == 3, state=self.state, pending=q, queued=q,
                               queue_time=q / self.rate, send_rate=self.rate)

    def receive(self):
        return []

    def receive_q(self):
        return []

    def addr_id(self, addr):
        return str(addr)

    def hello_lines(self):
        return []

    def tick(self):
        pass


def _host_bridge(tmp_path, link, guests):
    d = tmp_path / "io"
    d.mkdir()
    b = coopnet.Bridge(str(d), link, str(tmp_path / "save"))
    b.session.host(link, 8)
    for i in range(guests):
        b.session._admit(100 + i, 0.0)
    return b


def _transfer(b, link, src, slots, dt=0.0025, seconds=120):
    """Runs the file pump against the fake link with a receiver per player;
    returns (simulated seconds, lua lines)."""
    for s in slots:
        coopnet.Bridge.from_lua(b, f"@{s}|sendfile|1|{src.name}|_client.sav".encode())
    rx = {}
    lua = []
    t = 0.0
    while t < seconds:
        t += dt
        link.advance(dt)
        for addr, got in link.delivered.items():
            for data in got:
                parsed = transfer.parse(data[1:])
                b.file_packet(addr, b"fileack|%s|%d" % (parsed[0].encode(), parsed[1]))
                rx.setdefault(addr, transfer.Receiver(str(src) + f".{addr}")).feed(data[1:])
            got.clear()
        b.pump_files(t, lua)
        if not b.outgoing:
            break
    return t, lua


def test_file_never_overflows_the_send_buffer(tmp_path):
    link = BufLink()
    b = _host_bridge(tmp_path, link, 1)
    src = tmp_path / "save" / "w.sav"    # in the host's Coop folder
    src.write_bytes(os.urandom(600_000))
    t, lua = _transfer(b, link, src, [2])
    assert b"filesent|0|_client.sav|2" in lua
    assert link.refused == 0 and link.peak <= coopnet.FILE_QUEUED + 2000
    assert open(str(src) + ".100" + os.sep + "_client.sav", "rb").read() == src.read_bytes()
    # One guest is not held to the shared budget: the link's own rate rules.
    assert t < 600_000 * 1.4 / link.rate + 1.0


class UplinkLink(BufLink):
    """BufLink behind one uplink: every player's buffer drains from the same
    rate bytes/s, in the order things were sent, as a host's upload does.
    queue_time is what a frame sent now waits: the whole uplink's queue."""

    def __init__(self, rate):
        super().__init__(cap=1 << 30, rate=rate)
        self.fifo = collections.deque()
        self.credit = 0.0

    def send_to(self, addr, data, reliable=True):
        res = super().send_to(addr, data, reliable)
        if res == rudp.OK:
            self.fifo.append(addr)
        return res

    def advance(self, dt):
        self.credit += self.rate * dt
        while self.fifo and self.credit > 0:
            addr = self.fifo.popleft()
            data = self.buf[addr].popleft()
            self.credit -= len(data)
            self.size[addr] -= len(data)
            self.delivered[addr].append(data)
        if not self.fifo:
            self.credit = min(self.credit, 0.0)

    def link_status(self, addr):
        q = sum(self.size.values())
        return rudp.LinkStatus(connected=True, state=3, pending=self.size[addr], queued=self.size[addr],
                               queue_time=q / self.rate, send_rate=self.rate)


def _transfer_while_playing(b, link, src, slots, player, dt=0.0025, seconds=60):
    """_transfer, while one more player gets a 300 B game line every 20 ms;
    returns (seconds, lua lines, worst wait of a game line)."""
    for s in slots:
        coopnet.Bridge.from_lua(b, f"@{s}|sendfile|1|{src.name}|_client.sav".encode())
    rx, lua, sent_at, worst = {}, [], collections.deque(), 0.0
    t = next_line = 0.0
    while t < seconds:
        t += dt
        if t >= next_line:
            next_line += 0.02
            link.send_to(player, b"g" * 300, True)
            sent_at.append(t)
        link.advance(dt)
        for addr, got in link.delivered.items():
            for data in got:
                if addr == player:
                    worst = max(worst, t - sent_at.popleft())
                    continue
                parsed = transfer.parse(data[1:])
                b.file_packet(addr, b"fileack|%s|%d" % (parsed[0].encode(), parsed[1]))
                rx.setdefault(addr, transfer.Receiver(str(src) + f".{addr}")).feed(data[1:])
            got.clear()
        b.pump_files(t, lua)
        if not b.outgoing:
            break
    return t, lua, worst


def test_transfers_slow_down_while_the_uplink_is_full(tmp_path):
    # 400 KB/s upload, two guests joining, one playing: no fixed cap, yet
    # once the player's game lines queue the files are capped, the lines
    # never wait long, and the files still use most of the line.
    link = UplinkLink(rate=400 * 1024)
    b = _host_bridge(tmp_path, link, 3)
    assert b.file_rate == 0
    src = tmp_path / "save" / "w.sav"    # in the host's Coop folder
    src.write_bytes(os.urandom(300_000))
    t, lua, worst = _transfer_while_playing(b, link, src, [3, 4], player=100)
    assert all(b"filesent|0|_client.sav|%d" % s in lua for s in (3, 4))
    assert worst < 0.15, worst
    wire_bytes = 2 * 300_000 * 4 / 3
    assert t < wire_bytes / link.rate * 1.5, t
    assert b.file_cuts > 0
    for a in (101, 102):
        assert open(str(src) + f".{a}" + os.sep + "_client.sav", "rb").read() == src.read_bytes()


def test_fast_uplink_sends_at_full_speed(tmp_path):
    # Plenty of upload: three guests take the world far above the old
    # fixed 150 KB/s, one after another or together.
    link = UplinkLink(rate=6 << 20)
    b = _host_bridge(tmp_path, link, 3)
    src = tmp_path / "save" / "w.sav"    # in the host's Coop folder
    src.write_bytes(os.urandom(1_000_000))
    t, lua = _transfer(b, link, src, [2, 3, 4])
    assert all(b"filesent|0|_client.sav|%d" % s in lua for s in (2, 3, 4))
    assert 3 * 1_000_000 * 4 / 3 / t > 1 << 20, t


def test_fixed_cap_still_holds_when_set(tmp_path):
    link = BufLink(rate=1 << 20)
    b = _host_bridge(tmp_path, link, 3)
    b.file_rate = 100 * 1024
    src = tmp_path / "save" / "w.sav"    # in the host's Coop folder
    src.write_bytes(os.urandom(100_000))
    t, lua = _transfer(b, link, src, [2, 3, 4])
    assert all(b"filesent|0|_client.sav|%d" % s in lua for s in (2, 3, 4))
    wire_bytes = 3 * 100_000 * 4 / 3
    assert t >= (wire_bytes - coopnet.FILE_BURST) / b.file_rate * 0.9
    assert link.refused == 0


def test_refused_chunk_stays_due(tmp_path):
    link = BufLink(cap=3000)       # smaller than the gate thinks: refusals happen
    b = _host_bridge(tmp_path, link, 1)
    src = tmp_path / "save" / "w.sav"    # in the host's Coop folder
    src.write_bytes(os.urandom(50_000))
    t, lua = _transfer(b, link, src, [2])
    assert b"filesent|0|_client.sav|2" in lua and link.refused > 0
    assert open(str(src) + ".100" + os.sep + "_client.sav", "rb").read() == src.read_bytes()


def test_session_that_broke_sends_its_chunks_again(tmp_path):
    link = BufLink()
    b = _host_bridge(tmp_path, link, 1)
    src = tmp_path / "save" / "w.sav"    # in the host's Coop folder
    src.write_bytes(os.urandom(50_000))
    coopnet.Bridge.from_lua(b, f"@2|sendfile|1|{src.name}|_client.sav".encode())
    lua = []
    b.pump_files(1.0, lua)
    o = b.outgoing[0]
    first = o.next
    assert first > 0
    # Steam lost what it held (never delivered) and the session left Connected.
    link.buf.clear()
    link.size.clear()
    link.state = 5
    b.pump_files(1.01, lua)
    assert o.next == first          # nothing sent while it is down
    link.state = 3
    b.pump_files(1.02, lua)
    assert o.requeued == 1 and o.resent > 0
    # Steam's SessionFailed: the player is dropped (it joins again with a
    # fresh world), so its transfer ends instead of being sent again.
    b.link_lost(100)
    assert b"steam|0|linklost|2|session" in b.session.out
    assert b"steam|0|peerleft|2|session" in b.session.out
    b.pump_files(1.03, lua)
    assert not b.outgoing and b"fileerror|0|player left|2" in lua


def test_connecting_states_do_not_resend(tmp_path):
    link = BufLink()
    b = _host_bridge(tmp_path, link, 1)
    src = tmp_path / "save" / "w.sav"    # in the host's Coop folder
    src.write_bytes(os.urandom(50_000))
    coopnet.Bridge.from_lua(b, f"@2|sendfile|1|{src.name}|_client.sav".encode())
    lua = []
    for k, state in enumerate((0, 1, 2, 3, 0, 3)):
        link.state = state
        b.pump_files(1.0 + k * 0.01, lua)
    assert b.outgoing[0].requeued == 0


def test_late_chunk_of_a_finished_file_is_ignored(tmp_path):
    src = tmp_path / "w.sav"
    src.write_bytes(os.urandom(3000))
    c = transfer.chunks(str(src), "_client.sav")
    rx = transfer.Receiver(str(tmp_path / "in"))
    done = [rx.feed(line) for line in c]
    assert done[-1] and not any(done[:-1])
    assert rx.feed(c[0]) is None and rx.progress(c.tid) is None and not rx.pending


def test_game_lines_reopen_the_gate_while_a_file_runs(tmp_path):
    link = BufLink(rate=1 << 20)
    b = _host_bridge(tmp_path, link, 1)
    src = tmp_path / "save" / "w.sav"    # in the host's Coop folder
    src.write_bytes(os.urandom(3_000_000))
    coopnet.Bridge.from_lua(b, f"@2|sendfile|1|{src.name}|_client.sav".encode())
    lua = []
    t, dt = 0.0, 0.0025
    for _ in range(40):         # the transfer gets going
        t += dt
        link.advance(dt)
        b.pump_files(t, lua)
        b.session.flush()
    # A burst of world-state lines to the joiner shuts the gate.
    rnd = random.Random(3)
    for i in range(400):
        b.session.from_lua(b"@2|door|%d|" % i + bytes(rnd.randrange(65, 91) for _ in range(300)))
    b.session.flush()
    b.session.from_lua(b"@2|door|400|x")
    b.session.flush()
    assert 100 in b.session.congested and b.session.held
    opened = None
    while t < 10 and b.outgoing:
        t += dt
        link.advance(dt)
        for got in link.delivered.values():
            for data in got:
                if data[:1] == b"!":
                    parsed = transfer.parse(data[1:])
                    b.file_packet(100, b"fileack|%s|%d" % (parsed[0].encode(), parsed[1]))
            got.clear()
        b.pump_files(t, lua)
        b.session.flush()
        if not b.session.held and 100 not in b.session.congested:
            opened = t
            break
    # Open again, every held line sent, long before the file is through.
    assert opened is not None and opened < 1.0 and b.outgoing, (opened, t)


def test_lines_sent_before_the_file_arrive_before_it(tmp_path):
    link = BufLink()
    b = _host_bridge(tmp_path, link, 1)
    src = tmp_path / "save" / "w.sav"    # in the host's Coop folder
    src.write_bytes(os.urandom(20_000))
    # As lobby.lua's hostSend: worldname, then sendfile, in the same step.
    b.session.from_lua(b"@2|worldname|1|W")
    coopnet.Bridge.from_lua(b, f"@2|sendfile|1|{src.name}|_client.sav".encode())
    lua = []
    b.pump_files(1.0, lua)
    b.session.flush()
    b.pump_files(1.01, lua)
    first = link.buf[100][0]
    assert b"worldname" in first and any(d.startswith(b"!file|") for d in link.buf[100])


def test_pump_cost_does_not_grow_with_the_file(tmp_path):
    link = BufLink(cap=1 << 30, rate=1)       # nothing drains: every gate stays shut
    b = _host_bridge(tmp_path, link, 7)
    src = tmp_path / "save" / "w.sav"    # in the host's Coop folder
    src.write_bytes(os.urandom(5_000_000))
    coopnet.Bridge.from_lua(b, f"sendfile|1|{src.name}|_client.sav".encode())     # to every guest
    assert len(b.outgoing) == 7
    lua = []
    b.file_rate = 0
    b.pump_files(1.0, lua)          # fills each player's queue
    start = time.perf_counter()
    for k in range(200):
        b.pump_files(1.0 + k * 0.0025, lua)
    per_loop = (time.perf_counter() - start) / 200
    assert per_loop < 0.0005, per_loop
    # One read and hash for all seven players.
    assert len({id(o.src) for o in b.outgoing}) == 1


def test_lazy_chunks_match_the_old_wire_format(tmp_path):
    import base64
    import hashlib
    src = tmp_path / "w.sav"
    data = os.urandom(5000)
    src.write_bytes(data)
    c = transfer.chunks(str(src), "_client.sav")
    digest = hashlib.sha1(data).hexdigest()
    n = (len(data) + transfer.RAW_CHUNK - 1) // transfer.RAW_CHUNK
    old = [f"file|{c.tid}|{i}|{n}|{digest}|_client.sav|".encode()
           + base64.b64encode(data[i * transfer.RAW_CHUNK:(i + 1) * transfer.RAW_CHUNK]) for i in range(n)]
    assert list(c) == old and len(c) == n and c[-1] == old[-1] and c[1:3] == old[1:3]


def test_chunk_line_fits_one_lan_piece(tmp_path):
    src = tmp_path / "w.sav"
    src.write_bytes(os.urandom(20_000_000 // 10))
    c = transfer.chunks(str(src), "_client.sav")
    assert len(b"!" + c[0]) <= rudp.PIECE


def test_steam_status_layout():
    import ctypes
    assert ctypes.sizeof(steam.RealTimeStatus) == 120
    assert steam.RealTimeStatus.queue_time.offset == 48
