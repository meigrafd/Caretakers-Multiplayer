"""rudp's resend timing: RTT estimate, fast resend, the high-RTT guard.

On a virtual clock and an in-memory network with loss, delay and jitter, so
the numbers do not depend on the machine."""
import random

import pytest

import rudp


class Net:
    def __init__(self, delay, loss=0.0, jitter=0.0, seed=1):
        self.delay, self.loss, self.jitter = delay, loss, jitter
        self.rng = random.Random(seed)
        self.now = 0.0
        self.queue = []         # (at, n, dst, src, data)
        self.n = 0
        self.drop_next = set()  # reliable seqs to lose on their first send

    def push(self, src, dst, data):
        if data[:1] == b"R":
            seq = int(data[1:].split(b".")[1])
            if seq in self.drop_next:
                self.drop_next.discard(seq)
                return
        if self.loss and self.rng.random() < self.loss:
            return
        at = self.now + self.delay / 2 + (self.rng.random() * self.jitter if self.jitter else 0.0)
        self.n += 1
        self.queue.append((at, self.n, dst, src, data))

    def pop(self, dst):
        for i, item in enumerate(sorted(self.queue)):
            if item[2] == dst and item[0] <= self.now:
                self.queue.remove(item)
                return item[4], item[3]
        raise BlockingIOError


class Sock:
    def __init__(self, net, addr):
        self.net, self.addr = net, addr

    def sendto(self, data, addr):
        self.net.push(self.addr, addr, data)

    def recvfrom(self, size):
        return self.net.pop(self.addr)


def _pair(monkeypatch, **kw):
    net = Net(**kw)
    monkeypatch.setattr(rudp.time, "monotonic", lambda: net.now)
    a, b = rudp.DatagramLink(), rudp.DatagramLink()
    a.sock, b.sock = Sock(net, "A"), Sock(net, "B")
    return net, a, b


def _run(net, a, b, frames, every=0.005, until=10.0):
    """a sends frames to b, one every `every` s; returns delivery delays (s)
    in delivery order and the frames as delivered."""
    sent_at, got, delays = {}, [], []
    i = 0
    while net.now < until and len(got) < frames:
        if i < frames and net.now >= i * every:
            data = b"f%d" % i
            sent_at[data] = net.now
            a.send_to("B", data)
            i += 1
        for _, frame in b.receive():
            got.append(frame)
            delays.append(net.now - sent_at[frame])
        a.receive()
        a.tick()
        b.tick()
        net.now += 0.002
    return delays, got


def _p99(values):
    v = sorted(values)
    return v[int(len(v) * 0.99) - 1]


def test_lan_loss_recovers_in_a_few_ms(monkeypatch):
    net, a, b = _pair(monkeypatch, delay=0.002, loss=0.05)
    delays, got = _run(net, a, b, 2000)
    assert got == [b"f%d" % i for i in range(2000)]        # all, in order
    # Fixed at 0.2 s, each loss held everything behind it for 200 ms and more.
    assert _p99(delays) < 0.05
    ch = a.channels["B"]
    assert ch.srtt is not None and ch.rto < 0.06


def test_rto_follows_the_measured_round_trip(monkeypatch):
    net, a, b = _pair(monkeypatch, delay=0.04)
    _run(net, a, b, 200)
    ch = a.channels["B"]
    assert 0.035 < ch.srtt < 0.06
    assert rudp.RTO_MIN <= ch.rto < rudp.RTO_FIRST


def test_sack_hole_is_resent_before_its_timer(monkeypatch):
    net, a, b = _pair(monkeypatch, delay=0.01)
    _run(net, a, b, 50)                     # an RTT estimate first
    ch = a.channels["B"]
    lost = ch.next_seq
    net.drop_next.add(lost)
    start = net.now
    delays, got = _run(net, a, b, 20, until=start + 2.0)
    assert ch.fast_resent >= 1
    # Recovered within a few round trips, not at RTO_FIRST.
    assert max(delays) < 0.1
    assert got == sorted(got, key=lambda f: int(f[1:]))


def test_reordering_within_the_jitter_is_not_resent(monkeypatch):
    net, a, b = _pair(monkeypatch, delay=0.01, jitter=0.004)
    delays, got = _run(net, a, b, 1000, every=0.003)
    assert len(got) == 1000
    ch = a.channels["B"]
    # Nothing is lost: a fast resend would only be reordering taken for loss.
    assert ch.fast_resent <= 10


def test_long_link_keeps_the_old_timer_and_no_fast_resend(monkeypatch):
    net, a, b = _pair(monkeypatch, delay=0.25, loss=0.02)
    delays, got = _run(net, a, b, 300, until=30.0)
    assert len(got) == 300
    ch = a.channels["B"]
    assert ch.srtt > rudp.LONG_RTT
    assert ch.fast_resent == 0
    a.send_to("B", b"late")
    entry = ch.unacked[ch.next_seq - 1]
    assert entry[2] == rudp.RTO_FIRST


def test_no_sample_from_a_resent_frame(monkeypatch):
    # Karn: an ack of a resent frame says nothing about the round trip.
    net, a, b = _pair(monkeypatch, delay=0.01)
    net.drop_next.add(0)
    _run(net, a, b, 1)
    ch = a.channels["B"]
    assert ch.srtt is None
    # The timer backed off instead of guessing.
    assert ch.rto > rudp.RTO_FIRST


def test_unreliable_and_flush_flag_change_nothing_on_the_wire(monkeypatch):
    net, a, b = _pair(monkeypatch, delay=0.002)
    assert a.send_to("B", b"pos", reliable=False) == rudp.OK
    assert a.send_to("B", b"door", flush=True) == rudp.OK
    net.now += 0.01
    got = [f for _, f in b.receive()]
    assert got == [b"pos", b"door"] or got == [b"door", b"pos"]


@pytest.mark.parametrize("loss", [0.0, 0.05])
def test_old_receiver_logic_still_reads_the_same_wire(monkeypatch, loss):
    # Only the sender changed: the header and ack format are the same, so a
    # receiver of the last build (same _reliable/_ack code paths) agrees.
    net, a, b = _pair(monkeypatch, delay=0.005, loss=loss)
    delays, got = _run(net, a, b, 300)
    assert got == [b"f%d" % i for i in range(300)]


@pytest.mark.parametrize("field", ["seq", "base"])
def test_header_with_too_many_digits_is_dropped(monkeypatch, field):
    """A stranger's datagram with 5000 digits passed isdigit() and int() raised
    (Python's 4300-digit limit), which ended coopnet. Queued straight into the
    net: Net.push parses the header itself."""
    net, a, b = _pair(monkeypatch, delay=0.002)
    big = b"9" * 5000
    head = b"Rx." + (big + b".0" if field == "seq" else b"0." + big)
    net.queue.append((0.0, 0, "B", "X", head + b"|x"))
    assert b.receive() == []
    assert "X" not in b.channels
    a.send_to("B", b"after")
    net.now += 0.01
    assert [f for _, f in b.receive()] == [b"after"]


def test_long_but_parsable_header_makes_no_channel(monkeypatch):
    net, a, b = _pair(monkeypatch, delay=0.002)
    net.queue.append((0.0, 0, "B", "X", b"Rx." + b"9" * 4000 + b".0|x"))
    assert b.receive() == []
    assert "X" not in b.channels
