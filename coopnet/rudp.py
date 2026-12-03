"""Datagram links for coopnet with many peers and reliable, ordered delivery.

Plain UDP gave no guarantee at all: over a VPN or Wi-Fi a lost "door opened"
stayed lost. Every remote address gets a Channel: reliable frames are
numbered, acknowledged and resent until they arrive, and handed on in the
order they were sent; unreliable frames (positions) go as they are.

Wire format, one datagram each:
    R<epoch>.<seq>.<base>|<frame>   reliable frame
    U<frame>                        unreliable frame
    A<epoch>.<cum>|<s1>,<s2>        ack: everything up to cum, and the listed later ones

The epoch is a random mark the sender picks when its channel starts. A new
epoch from the same address means the other side started over (a restarted
game on the same port), so counting begins again instead of every new frame
being taken for an old one. The base is the sender's oldest frame not yet
acknowledged: a receiver that has lost its side of the channel (it dropped a
silent player who then came back) picks up from there instead of waiting for
frames that were delivered long ago.
"""
import collections
import os
import socket
import time

WINDOW = 256            # reliable frames in flight per peer; the rest wait in a queue
RTO_FIRST = 0.2
RTO_MAX = 2.0
RESENDS_PER_TICK = 64
HELD_MAX = 2048         # out-of-order frames kept per peer
SACK_MAX = 32
IDLE_FORGET = 60.0      # a channel nobody has used or heard on for this long is dropped
ADDRESSES_MAX = 256     # channels kept at once (strangers cannot grow it without end)


class Channel:
    def __init__(self, now):
        self.epoch = os.urandom(4).hex().encode()
        self.next_seq = 0
        self.base = 0                           # oldest seq not yet acknowledged
        self.unacked = {}                       # seq -> [frame, sent_at, rto]
        self.queue = collections.deque()        # frames waiting for room in the window
        self.peer_epoch = None
        self.dead_epochs = collections.deque(maxlen=4)
        self.expected = 0
        self.held = {}
        self.ack_due = False
        self.used = now

    def pending(self):
        return len(self.unacked) + len(self.queue)


class DatagramLink:
    """Shared by the LAN link and the test bench's UDP link."""

    def __init__(self):
        self.sock = None
        self.channels = {}
        self.legacy = []        # addresses that spoke the old two-player protocol
        self.loss = None        # tests: callable(datagram) -> True to drop it

    # --- socket ---------------------------------------------------------

    def _wire(self, data, addr):
        if not self.sock or (self.loss and self.loss(data)):
            return
        try:
            self.sock.sendto(data, addr)
        except OSError:
            pass

    def _raw(self, pkt, addr):
        """Subclasses take packets that are not channel traffic; True = taken."""
        return False

    def _channel(self, addr, now):
        """The channel of an address, made on first use; None when the table
        is full of channels that are in use."""
        ch = self.channels.get(addr)
        if ch is None:
            if len(self.channels) >= ADDRESSES_MAX:
                # A burst from strangers must not push out a player's channel
                # (its frames in flight would be lost): only idle channels of
                # addresses outside the session make room.
                idle = [a for a, c in self.channels.items()
                        if not self.protected(a) and not c.pending() and not c.held]
                if not idle:
                    return None
                del self.channels[min(idle, key=lambda a: self.channels[a].used)]
            ch = self.channels[addr] = Channel(now)
        return ch

    def protected(self, addr):
        """Set by the session: addresses of its players."""
        return False

    # --- sending --------------------------------------------------------

    def send_to(self, addr, data, reliable=True):
        if not self.sock or addr is None:
            return
        now = time.monotonic()
        if not reliable:
            self._wire(b"U" + data, addr)
            ch = self.channels.get(addr)
            if ch:
                ch.used = now
            return
        ch = self._channel(addr, now)
        if ch is None:
            return
        ch.used = now
        # Behind what is already queued: sent ahead of it, a new frame got a
        # lower number and reached the other side first.
        if ch.queue or len(ch.unacked) >= WINDOW:
            ch.queue.append(data)
            return
        self._transmit(ch, addr, data, now)

    def _transmit(self, ch, addr, data, now):
        seq = ch.next_seq
        ch.next_seq += 1
        ch.unacked[seq] = [data, now, RTO_FIRST]
        self._wire(b"R%s.%d.%d|" % (ch.epoch, seq, ch.base) + data, addr)

    def send_raw(self, addr, data):
        """A datagram outside the channels (answer to an old-protocol client)."""
        self._wire(data, addr)

    def pending(self, addr):
        ch = self.channels.get(addr)
        return ch.pending() if ch else 0

    def forget(self, addr):
        self.channels.pop(addr, None)

    # --- receiving ------------------------------------------------------

    def receive(self):
        """[(addr, frame)] in order per address."""
        out = []
        now = time.monotonic()
        while self.sock:
            try:
                pkt, addr = self.sock.recvfrom(65535)
            except BlockingIOError:
                break
            except ConnectionResetError:
                continue        # Windows: an earlier send met a closed port
            except OSError:
                break
            if not pkt or self._raw(pkt, addr):
                continue
            kind = pkt[:1]
            if kind == b"U":
                ch = self.channels.get(addr)
                if ch:
                    ch.used = now
                out.append((addr, pkt[1:]))
            elif kind == b"R":
                self._reliable(pkt, addr, now, out)
            elif kind == b"A":
                self._ack(pkt, addr, now)
            elif pkt.startswith(b"hello|"):
                self.legacy.append(addr)
        return out

    def _reliable(self, pkt, addr, now, out):
        head, sep, frame = pkt[1:].partition(b"|")
        parts = head.split(b".")
        if not sep or len(parts) != 3 or not parts[1].isdigit() or not parts[2].isdigit():
            return
        epoch, seq, base = parts[0], int(parts[1]), int(parts[2])
        if base > seq:
            return
        ch = self._channel(addr, now)
        if ch is None:
            return
        ch.used = now
        if epoch != ch.peer_epoch:
            if epoch in ch.dead_epochs:
                return
            if ch.peer_epoch is not None:
                ch.dead_epochs.append(ch.peer_epoch)
            ch.peer_epoch, ch.expected, ch.held = epoch, 0, {}
        if base > ch.expected:
            # Everything below base reached this address before (the sender
            # has its acks); only this side's memory of it is gone.
            ch.expected = base
            ch.held = {s: f for s, f in ch.held.items() if s >= base}
        ch.ack_due = True
        if seq < ch.expected:
            return
        if seq > ch.expected:
            if len(ch.held) < HELD_MAX:
                ch.held[seq] = frame
            return
        out.append((addr, frame))
        ch.expected += 1
        while ch.expected in ch.held:
            out.append((addr, ch.held.pop(ch.expected)))
            ch.expected += 1

    def _ack(self, pkt, addr, now):
        ch = self.channels.get(addr)
        if not ch:
            return
        head, _, sacks = pkt[1:].partition(b"|")
        epoch, dot, cum = head.partition(b".")
        if epoch != ch.epoch or not dot:
            return
        try:
            cum = int(cum)
            extra = [int(s) for s in sacks.split(b",") if s]
        except ValueError:
            return
        ch.used = now
        if cum >= 0:
            for seq in [s for s in ch.unacked if s <= cum]:
                del ch.unacked[seq]
        for seq in extra:
            ch.unacked.pop(seq, None)
        while ch.base < ch.next_seq and ch.base not in ch.unacked:
            ch.base += 1

    # --- upkeep ---------------------------------------------------------

    def tick(self):
        now = time.monotonic()
        gone = []
        for addr, ch in self.channels.items():
            if ch.ack_due:
                ch.ack_due = False
                sacks = b",".join(b"%d" % s for s in sorted(ch.held)[:SACK_MAX])
                self._wire(b"A%s.%d|" % (ch.peer_epoch, ch.expected - 1) + sacks, addr)
            resent = 0
            for seq, entry in ch.unacked.items():
                if now - entry[1] >= entry[2]:
                    entry[1], entry[2] = now, min(RTO_MAX, entry[2] * 1.5)
                    self._wire(b"R%s.%d.%d|" % (ch.epoch, seq, ch.base) + entry[0], addr)
                    resent += 1
                    if resent >= RESENDS_PER_TICK:
                        break
            while ch.queue and len(ch.unacked) < WINDOW:
                self._transmit(ch, addr, ch.queue.popleft(), now)
            if now - ch.used > IDLE_FORGET:
                gone.append(addr)
        for addr in gone:
            del self.channels[addr]

    def drain(self, seconds=1.0):
        """Before the socket closes: what is still unacknowledged (a goodbye)
        is resent until it arrives or the time is up. Frames that come in
        meanwhile are thrown away."""
        end = time.monotonic() + seconds
        while self.sock and time.monotonic() < end and any(c.unacked or c.queue for c in self.channels.values()):
            self.receive()
            DatagramLink.tick(self)
            time.sleep(0.02)

    def take_legacy(self):
        out, self.legacy = self.legacy, []
        return out

    @staticmethod
    def open_socket(port, tries=1):
        """A non-blocking UDP socket on port, or one of the next tries-1 ports."""
        sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        try:
            # A burst of positions from seven other players must not be dropped
            # by the default 64 KB buffer while the loop sleeps.
            sock.setsockopt(socket.SOL_SOCKET, socket.SO_RCVBUF, 1 << 20)
            sock.setsockopt(socket.SOL_SOCKET, socket.SO_SNDBUF, 1 << 20)
        except OSError:
            pass
        last = None
        for p in ([port + i for i in range(tries)] if port else [0]):
            try:
                sock.bind(("0.0.0.0", p))
                last = None
                break
            except OSError as e:
                last = e
        if last is not None:
            sock.close()
            raise last
        sock.setblocking(False)
        return sock
