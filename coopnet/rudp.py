"""Datagram links for coopnet with many peers and reliable, ordered delivery.

Plain UDP gave no guarantee at all: over a VPN or Wi-Fi a lost "door opened"
stayed lost. Every remote address gets a Channel: reliable frames are
numbered, acknowledged and resent until they arrive, and handed on in the
order they were sent; unreliable frames (positions) go as they are.

Wire format, one datagram each:
    R<epoch>.<seq>.<base>|<frame>       reliable frame
    R<epoch>.<seq>.<base>.<F|M|L>|<piece>   piece of a reliable frame over PIECE
    U<frame>                            unreliable frame
    A<epoch>.<cum>|<s1>,<s2>            ack: everything up to cum, and the listed later ones

The epoch is a random mark the sender picks when its channel starts. A new
epoch from the same address means the other side started over (a restarted
game on the same port), so counting begins again instead of every new frame
being taken for an old one. The base is the sender's oldest frame not yet
acknowledged: a receiver that has lost its side of the channel (it dropped a
silent player who then came back) picks up from there instead of waiting for
frames that were delivered long ago.

A reliable frame longer than PIECE goes as consecutive pieces (first, middle,
last) and is handed on whole once the last one is in. Sent as one datagram it
was cut up by IP instead: one lost fragment lost the whole frame, and one
over 64 KB was refused by the socket, stayed unacknowledged for ever and
blocked the channel to that player for good.
"""
import collections
import os
import socket
import time
import log

WINDOW = 256            # reliable frames in flight per peer; the rest wait in a queue
# Resend timer. Fixed at RTO_FIRST, every loss cost at least 200 ms even on a
# LAN, and that was how long one lost datagram held back everything behind it.
# Now from the measured round trip (Jacobson/Karels: srtt + 4 * rttvar, from
# frames acknowledged without a resend only, Karn), at least RTO_MIN, plus a
# fast resend of a frame the other side has skipped (its later ones SACKed).
# On a long link (srtt over LONG_RTT: VPN, another continent) a frame took
# two copies anyway, the fast resend only made head-of-line waits longer, so
# there everything stays as it was: RTO_FIRST and no fast resend.
RTO_FIRST = 0.2
RTO_MIN = 0.03
RTO_MAX = 2.0
LONG_RTT = 0.15
# Windows sleeps 2.2-2.5 ms for 2 ms: timers and the reorder threshold allow for it.
TIMER_SLACK = 0.004
RESENDS_PER_TICK = 64
HELD_MAX = 2048         # out-of-order frames kept per peer
# Digits of a sequence number in a reliable header. Real ones count up from 0
# and stay near 12; a stranger's 5000 digits made int() raise (Python's
# 4300-digit limit) and ended coopnet.
SEQ_DIGITS = 18
SACK_MAX = 32
IDLE_FORGET = 60.0      # a channel nobody has used or heard on for this long is dropped
ADDRESSES_MAX = 256     # channels kept at once (strangers cannot grow it without end)
# Largest datagram payload: with the header and UDP/IP it stays under the
# 1280 B a WireGuard/Tailscale tunnel carries. A save chunk line
# (transfer.RAW_CHUNK) is sized to fit one piece.
PIECE = 1150
FRAME_MAX = 512 * 1024  # largest frame taken at all (session.LINE_MAX is below it)
PIECES_MAX = FRAME_MAX // PIECE + 1
# Bytes waiting behind the window. Past it send_to refuses (LIMIT) like
# Steam's full send buffer, so the session holds its lines instead of the
# queue growing without end while a player is unreachable.
QUEUE_CAP = 512 * 1024
SEND_ERROR_EVERY = 60.0

# Send results, the same numbers as Steam's EResult.
OK = 1
NO_CONNECTION = 3
LIMIT = 25

FIRST, MIDDLE, LAST = b"F", b"M", b"L"


class LinkStatus:
    """What a link knows of one peer's outgoing side (both links fill it).

    connected:   a send can go out now
    state:       Steam's connection state (3 = connected); 3 on UDP
    pending:     bytes sent or queued but not acknowledged yet
    queued:      of those, bytes that have not left this machine yet
    queue_time:  seconds a frame sent now waits before it leaves
    send_rate:   bytes/s the link estimates it can send, or None
    """
    __slots__ = ("connected", "state", "pending", "queued", "queue_time", "send_rate")

    def __init__(self, connected=True, state=3, pending=0, queued=0, queue_time=0.0, send_rate=None):
        self.connected, self.state = connected, state
        self.pending, self.queued = pending, queued
        self.queue_time, self.send_rate = queue_time, send_rate

    def __repr__(self):
        return (f"LinkStatus(state={self.state}, pending={self.pending}, queued={self.queued}, "
                f"queue_time={self.queue_time:.3f}, send_rate={self.send_rate})")


class Channel:
    def __init__(self, now):
        self.epoch = os.urandom(4).hex().encode()
        self.next_seq = 0
        self.base = 0                           # oldest seq not yet acknowledged
        # seq -> [frame, sent_at, rto, flag, first_sent, tries]; in seq order
        self.unacked = {}
        self.srtt = self.rttvar = None
        self.rto = RTO_FIRST
        self.fast_resent = 0
        self.delivered_sent = 0.0               # latest send time of a frame acknowledged
        self.unacked_bytes = 0
        self.queue = collections.deque()        # (flag, frame) waiting for room in the window
        self.queued_bytes = 0
        self.peer_epoch = None
        self.dead_epochs = collections.deque(maxlen=4)
        self.expected = 0
        self.held = {}                          # seq -> (flag, frame)
        self.partial = None                     # pieces of a split frame being put together
        self.ack_due = False
        self.used = now

    def pending(self):
        """Frames not yet acknowledged (sent or waiting)."""
        return len(self.unacked) + len(self.queue)

    def pending_bytes(self):
        return self.unacked_bytes + self.queued_bytes

    def acked(self, seq):
        entry = self.unacked.pop(seq, None)
        if entry is not None:
            self.unacked_bytes -= len(entry[0])
        return entry

    def sample(self, r):
        """One round trip, of a frame acknowledged without a resend."""
        if self.srtt is None:
            self.srtt, self.rttvar = r, r / 2
        else:
            self.rttvar = 0.75 * self.rttvar + 0.25 * abs(self.srtt - r)
            self.srtt = 0.875 * self.srtt + 0.125 * r
        self.rto = min(RTO_MAX, max(RTO_MIN, self.srtt + 4 * self.rttvar + TIMER_SLACK))

    def long_link(self):
        return self.srtt is not None and self.srtt > LONG_RTT


class DatagramLink:
    """Shared by the LAN link and the test bench's UDP link."""

    def __init__(self):
        self.sock = None
        self.channels = {}
        self.legacy = []        # addresses that spoke the old two-player protocol
        self.loss = None        # tests: callable(datagram) -> True to drop it
        self.send_errors = {}   # addr -> when the last send error was printed
        self.dropped_big = 0    # unreliable frames over PIECE, not sent

    # --- socket ---------------------------------------------------------

    def _wire(self, data, addr):
        if not self.sock or (self.loss and self.loss(data)):
            return
        try:
            self.sock.sendto(data, addr)
        except OSError as e:
            # Not fatal (the frame is resent), but never silent: a refused
            # datagram once blocked a channel for good without a trace.
            now = time.monotonic()
            if now - self.send_errors.get(addr, -SEND_ERROR_EVERY) >= SEND_ERROR_EVERY:
                if len(self.send_errors) > 64:
                    self.send_errors = {}
                self.send_errors[addr] = now
                log.error(f"send error to {addr}: errno {e.errno}, {len(data)} bytes")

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
                # What a stranger sent ahead of its turn does not make its
                # channel one in use: 256 addresses with one such frame each
                # kept the table full and a joining player out.
                idle = [a for a, c in self.channels.items()
                        if not self.protected(a) and not c.pending()]
                if not idle:
                    return None
                del self.channels[min(idle, key=lambda a: self.channels[a].used)]
            ch = self.channels[addr] = Channel(now)
        return ch

    def protected(self, addr):
        """Set by the session: addresses of its players."""
        return False

    # --- sending --------------------------------------------------------

    def send_to(self, addr, data, reliable=True, flush=False):
        """OK, LIMIT (the queue to this peer is full: nothing was taken) or
        NO_CONNECTION. flush (Steam's no-Nagle) changes nothing here: every
        frame leaves at once."""
        if not self.sock or addr is None:
            return NO_CONNECTION
        now = time.monotonic()
        if not reliable:
            if len(data) + 1 > PIECE:
                # Positions are only worth it whole and now; split they would
                # need the reliable channel's reassembly.
                self.dropped_big += 1
                return OK
            self._wire(b"U" + data, addr)
            ch = self.channels.get(addr)
            if ch:
                ch.used = now
            return OK
        ch = self._channel(addr, now)
        if ch is None:
            return NO_CONNECTION
        if len(data) > FRAME_MAX:
            log.warn(f"frame of {len(data)} bytes to {addr} too big, dropped")
            return OK
        if ch.queued_bytes + len(data) > QUEUE_CAP:
            return LIMIT
        ch.used = now
        if len(data) <= PIECE:
            self._send_piece(ch, addr, b"", data, now)
            return OK
        # All pieces in one go: their numbers follow each other, and the
        # receiver joins whatever comes between the first and the last.
        last = (len(data) - 1) // PIECE
        for k in range(last + 1):
            flag = FIRST if k == 0 else LAST if k == last else MIDDLE
            self._send_piece(ch, addr, flag, data[k * PIECE:(k + 1) * PIECE], now)
        return OK

    def _send_piece(self, ch, addr, flag, data, now):
        # Behind what is already queued: sent ahead of it, a new frame got a
        # lower number and reached the other side first.
        if ch.queue or len(ch.unacked) >= WINDOW:
            ch.queue.append((flag, data))
            ch.queued_bytes += len(data)
            return
        self._transmit(ch, addr, flag, data, now)

    def _transmit(self, ch, addr, flag, data, now):
        seq = ch.next_seq
        ch.next_seq += 1
        # The high-RTT guard: today's timer there (see LONG_RTT).
        ch.unacked[seq] = [data, now, RTO_FIRST if ch.long_link() else ch.rto, flag, now, 0]
        ch.unacked_bytes += len(data)
        self._wire(self._header(ch, seq, flag) + data, addr)

    @staticmethod
    def _header(ch, seq, flag):
        if flag:
            return b"R%s.%d.%d.%s|" % (ch.epoch, seq, ch.base, flag)
        return b"R%s.%d.%d|" % (ch.epoch, seq, ch.base)

    def send_raw(self, addr, data):
        """A datagram outside the channels (answer to an old-protocol client)."""
        self._wire(data, addr)

    def pending(self, addr):
        """Bytes to addr not acknowledged yet (sent or waiting)."""
        ch = self.channels.get(addr)
        return ch.pending_bytes() if ch else 0

    def queue_time(self, addr):
        return 0.0

    def link_status(self, addr):
        ch = self.channels.get(addr)
        if ch is None:
            return LinkStatus(connected=self.sock is not None)
        # "Queued" is what waits behind the full window: the part that has
        # not left this machine, like Steam's pending bytes.
        return LinkStatus(connected=self.sock is not None, pending=ch.pending_bytes(), queued=ch.queued_bytes)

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
        if not sep or len(parts) not in (3, 4) or not parts[1].isdigit() or not parts[2].isdigit():
            return
        if len(parts[1]) > SEQ_DIGITS or len(parts[2]) > SEQ_DIGITS:
            return
        flag = parts[3] if len(parts) == 4 else b""
        if flag not in (b"", FIRST, MIDDLE, LAST):
            return
        epoch, seq, base = parts[0], int(parts[1]), int(parts[2])
        if base > seq:
            return
        # No sender makes a piece longer than PIECE; one that is comes from
        # elsewhere and gets no channel.
        if len(frame) > PIECE:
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
            ch.peer_epoch, ch.expected, ch.held, ch.partial = epoch, 0, {}, None
        if base > ch.expected:
            # Everything below base reached this address before (the sender
            # has its acks); only this side's memory of it is gone. A frame
            # half put together is gone with it.
            ch.expected = base
            ch.held = {s: f for s, f in ch.held.items() if s >= base}
            ch.partial = None
        ch.ack_due = True
        if seq < ch.expected:
            return
        if seq > ch.expected:
            # A sender has at most WINDOW frames in flight, and `base` has
            # moved `expected` to its oldest: a number further ahead is not
            # from a sender of ours. Kept, 2048 of them at 64 KB made 123 MB
            # for one address (tried, 2026-12-15).
            if seq - ch.expected < WINDOW and len(ch.held) < HELD_MAX:
                ch.held[seq] = (flag, frame)
            return
        self._deliver(ch, addr, flag, frame, out)
        ch.expected += 1
        while ch.expected in ch.held:
            self._deliver(ch, addr, *ch.held.pop(ch.expected), out)
            ch.expected += 1

    @staticmethod
    def _deliver(ch, addr, flag, frame, out):
        """In order: a whole frame is handed on, pieces are joined first."""
        if not flag:
            ch.partial = None       # a split frame never finished: its pieces are gone
            out.append((addr, frame))
        elif flag == FIRST:
            ch.partial = [frame]
        elif ch.partial is None:
            return                  # the rest of a frame whose start this side never had
        elif len(ch.partial) >= PIECES_MAX:
            ch.partial = None
        elif flag == MIDDLE:
            ch.partial.append(frame)
        else:
            ch.partial.append(frame)
            out.append((addr, b"".join(ch.partial)))
            ch.partial = None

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
        done = []
        if cum >= 0:
            for seq in [s for s in ch.unacked if s <= cum]:
                done.append(ch.acked(seq))
        for seq in extra:
            done.append(ch.acked(seq))
        for entry in done:
            if entry is not None:
                if entry[5] == 0:
                    ch.sample(now - entry[4])
                if entry[1] > ch.delivered_sent:
                    ch.delivered_sent = entry[1]
        while ch.base < ch.next_seq and ch.base not in ch.unacked:
            ch.base += 1
        if extra and ch.srtt is not None and not ch.long_link():
            self._fast_resend(ch, addr, max(extra), now)

    def _fast_resend(self, ch, addr, hi, now):
        """Frames below a SACKed one that are still missing went lost: sent
        again now instead of at their timer. Lost means sent more than the
        reorder window before a frame that has arrived (RACK): a frame only
        overtaken within the jitter (2 rttvar) is left alone, and so is a
        resend that nothing sent after it has overtaken yet."""
        window = max(ch.srtt / 8, 2 * ch.rttvar) + TIMER_SLACK
        cutoff = ch.delivered_sent - window
        resent = 0
        for seq, entry in ch.unacked.items():
            if seq >= hi or resent >= RESENDS_PER_TICK:
                break
            if entry[1] > cutoff:
                continue
            entry[1], entry[2] = now, min(RTO_MAX, ch.rto * 1.5)
            entry[5] += 1
            self._wire(self._header(ch, seq, entry[3]) + entry[0], addr)
            ch.fast_resent += 1
            resent += 1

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
                    if ch.srtt is None:
                        # No round trip measured yet (Karn): the frames after
                        # it start no shorter than this one has waited.
                        ch.rto = min(RTO_MAX, max(ch.rto, 2 * (now - entry[4])))
                    entry[1], entry[2] = now, min(RTO_MAX, entry[2] * 1.5)
                    entry[5] += 1
                    self._wire(self._header(ch, seq, entry[3]) + entry[0], addr)
                    resent += 1
                    if resent >= RESENDS_PER_TICK:
                        break
            while ch.queue and len(ch.unacked) < WINDOW:
                flag, data = ch.queue.popleft()
                ch.queued_bytes -= len(data)
                self._transmit(ch, addr, flag, data, now)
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
