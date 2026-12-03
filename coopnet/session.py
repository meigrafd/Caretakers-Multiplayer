"""The game session between coopnet instances: one host, up to seven guests.

Guests only talk to the host. The host gives each guest a slot (the host is 1,
guests 2..8) and relays what a guest sends to the other guests, so every game
hears every other game without the guests knowing each other's addresses.

Lines from Lua may start with `@<dest>|`: `@*|` everyone (the default without
a prefix), `@1|` the host only, `@<n>|` player n only. Lines handed to Lua
from another game start with `<from>>`, the sender's slot.

On the wire a game line is `<dest><from><line>`; the host fills in <from>
itself, so a guest cannot speak for another. Lines starting with `!` are
coopnet's own:

    !slot|<n>|<max>   host -> guest: you are player n
    !full             host -> joiner: no free slot
    !who              host -> stranger: you are not in this session (any more)
    !bye              guest -> host: leaving
    !ka               keep-alive, both ways
    !file|... !fileack|...   save file transfer (see transfer.py)

Several lines for the same player are sent as one frame, separated by
newlines, which cuts the datagram count many times over when the host relays
seven players' positions. A reliable frame of ZIP_FROM bytes or more goes as
`\x01` + zlib of it when that is shorter (a newline-separated frame never
starts with that byte).

When the link to a player backs up (Steam's send buffer, rudp's queue), its
reliable lines wait in a hold queue here instead: one-off events in order and
never dropped, state lines replaced by the newer line for the same thing, and
bulk state that comes again anyway dropped. See HOLD_* below.
"""
import collections
import time
import zlib

import rudp

MAX_PLAYERS = 8
HOST_SLOT = 1
# Sent without resending: the next one replaces it anyway.
UNRELIABLE = (b"pos|",)
MAX_FRAME = 1100
# Longest line taken at all: under Steam's 512 KB message limit and rudp's
# FRAME_MAX. A longer one is dropped where it enters (_queue) with a log line.
LINE_MAX = 256 * 1024
ZIP_FROM = 400
ZIP = b"\x01"
# The handshake must stay readable by an older coopnet, or it waits in
# silence instead of showing the version warning: never compressed.
NO_ZIP = (b"hello|", b"welcome|")

# Backpressure per player. Congested above HOLD_SOFT bytes not yet sent or
# HOLD_QUEUE_TIME s of queue, open again below half of both.
HOLD_SOFT = 48 * 1024
HOLD_QUEUE_TIME = 0.25
# The oldest held line this long without being sent: the game hears linklost.
HOLD_LOST_AFTER = 5.0
# Kinds held latest-wins while congested. Keyed by the first field (the
# object): npc.lua npc, boat.lua boat/bctl, vehicles.lua veh, props.lua prop,
# weather.lua wvol. Keyed by sender: anim.lua anim, drone.lua dron, zap.lua
# zap, power.lua cflow, weather.lua wtime, peerpower.lua pwrlvl (pos goes
# unreliable and is never held). Dropped while congested, sent again in full
# on the next round anyway: power.lua charge, swarms.lua swp. Every other
# kind, and every coopnet line, is an event: kept, in order.
HOLD_KEYED = frozenset((b"npc", b"boat", b"bctl", b"veh", b"prop", b"wvol"))
HOLD_PER_SENDER = frozenset((b"anim", b"dron", b"zap", b"cflow", b"wtime", b"pwrlvl"))
HOLD_DROP = frozenset((b"charge", b"swp"))
KEEPALIVE = 1.0
# A guest that has gone quiet keeps its slot (as the one guest did before):
# when its lines come back, the game simply goes on. The slot goes to a
# newcomer that finds no free one after PEER_QUIET, and to nobody else before
# PEER_TIMEOUT. Dropped at 20 s, a guest behind a short outage was thrown out
# for good (it never says hello again from inside a world).
PEER_QUIET = 10.0
PEER_TIMEOUT = 300.0
WHO_EVERY = 1.0
DESTS = frozenset(b"*12345678")


class Peer:
    def __init__(self, slot, addr, now):
        self.slot, self.addr = slot, addr
        self.heard = self.sent = now


class Session:
    def __init__(self):
        self.role = None            # None | "host" | "guest"
        self.link = None
        self.max_players = MAX_PLAYERS
        self.peers = {}             # host: addr -> Peer
        self.host_addr = None       # guest
        self.host_heard = 0.0
        self.slot = None
        self.last_sent = 0.0
        self.outbox = {}            # (addr, reliable) -> [lines]
        # Lines for Lua (bytes), events and game lines in the order they
        # happened: a player's last lines come before the word that it left.
        self.out = []
        self.who_at = {}
        self.version = ""
        self.on_file = None         # callback(addr, line): a !file / !fileack line
        self.relayed = 0
        self.held = {}              # addr -> OrderedDict(key -> (when held, line)), reliable lines waiting
        self.congested = set()      # addrs whose gate is closed
        self.lost_told = set()      # addrs whose linklost the game has heard
        self.held_seq = 0
        self.stats = collections.Counter()
        self._zipped = {}           # frame -> compressed, within one flush

    # --- roles ----------------------------------------------------------

    def host(self, link, max_players=MAX_PLAYERS):
        max_players = max(2, min(MAX_PLAYERS, int(max_players or MAX_PLAYERS)))
        if self.role == "host" and self.link is link:
            self.max_players = max_players
            return
        self.leave()
        self.role, self.link, self.max_players, self.slot = "host", link, max_players, HOST_SLOT
        link.protected = self.is_member
        self._event(f"steam|0|slot|{HOST_SLOT}|{max_players}")

    def join(self, link, host_addr):
        if self.role == "guest" and self.link is link and self.host_addr == host_addr:
            return
        self.leave()
        self.role, self.link, self.host_addr, self.slot = "guest", link, host_addr, None
        link.protected = self.is_member
        self.host_heard = time.monotonic()

    def leave(self):
        if self.role == "guest" and self.host_addr is not None:
            self._queue(self.host_addr, b"!bye", True)
        # What Lua sent just before leaving (hostbye) goes out first; the link
        # keeps resending it on its own ticks until it is acknowledged.
        self.flush(force=True)
        self.role, self.peers, self.host_addr, self.slot = None, {}, None, None
        self.outbox, self.who_at = {}, {}
        self.held, self.congested, self.lost_told = {}, set(), set()

    def is_member(self, addr):
        """An address of this session (its channel is never evicted for a stranger)."""
        if self.role == "host":
            return addr in self.peers
        return self.role == "guest" and addr == self.host_addr

    def _file(self, addr, line):
        # From another computer: whatever goes wrong with one line must not
        # end coopnet's loop, and with it the session for everyone.
        try:
            self.on_file(addr, line)
        except Exception as e:      # noqa: BLE001
            print(f"coopnet: filrad ignoreras: {e!r}", flush=True)

    def _event(self, text):
        self.out.append(text.encode("utf-8"))

    def by_slot(self, slot):
        for p in self.peers.values():
            if p.slot == slot:
                return p
        return None

    def player_count(self):
        return 1 + len(self.peers) if self.role == "host" else 0

    def is_full_for(self, addr_id):
        """Host: no room for this asker (someone already in is never refused)."""
        if self.role != "host" or len(self.peers) < self.max_players - 1:
            return False
        return all(self.link.addr_id(a) != addr_id for a in self.peers)

    def addresses(self):
        if self.role == "host":
            return list(self.peers)
        return [self.host_addr] if self.role == "guest" and self.host_addr is not None else []

    def slot_of(self, addr):
        if self.role == "host":
            p = self.peers.get(addr)
            return p.slot if p else None
        return HOST_SLOT if addr == self.host_addr else None

    def addr_of(self, slot):
        if self.role == "host":
            p = self.by_slot(slot)
            return p.addr if p else None
        return self.host_addr if slot == HOST_SLOT else None

    # --- sending --------------------------------------------------------

    def _queue(self, addr, line, reliable):
        if len(line) > LINE_MAX:
            # Covers the mod's lines, relayed ones and coopnet's own: one
            # line this size would block the link to that player for seconds.
            kind = line[:line.find(b"|")] if b"|" in line else line[:16]
            print(f"coopnet: rad {kind[:40]!r} på {len(line)} byte är för lång, kastas", flush=True)
            self.stats["toolong"] += 1
            return
        self.outbox.setdefault((addr, reliable), []).append(line)

    def from_lua(self, line):
        """A game line from the mod, with an optional @<dest>| prefix."""
        dest = b"*"
        if line[:1] == b"@":
            head, sep, rest = line.partition(b"|")
            if not sep:
                return
            dest, line = head[1:], rest
        if len(dest) != 1 or dest[0] not in DESTS:
            return
        reliable = not line.startswith(UNRELIABLE)
        if self.role == "host":
            if dest == b"*":
                for p in self.peers.values():
                    self._queue(p.addr, b"*1" + line, reliable)
            elif dest != b"1":
                p = self.by_slot(int(dest))
                if p:
                    self._queue(p.addr, dest + b"1" + line, reliable)
        elif self.role == "guest" and self.host_addr is not None:
            self._queue(self.host_addr, dest + b"0" + line, reliable)

    def send_control(self, addr, line, reliable=True):
        self._queue(addr, b"!" + line, reliable)

    @staticmethod
    def _frames(lines):
        """The lines packed into frames of at most MAX_FRAME (a longer line
        is a frame of its own): [(first index, end index)]."""
        out, start, size = [], 0, 0
        for i, line in enumerate(lines):
            if i > start and size + len(line) + 1 > MAX_FRAME:
                out.append((start, i))
                start, size = i, 0
            size += len(line) + 1
        if start < len(lines):
            out.append((start, len(lines)))
        return out

    def _send(self, addr, lines, reliable):
        """Sends the lines as frames. Returns how many were taken: fewer than
        all when the link refused a frame (LIMIT), from that frame on."""
        for a, b in self._frames(lines):
            frame = lines[a] if b - a == 1 else b"\n".join(lines[a:b])
            if reliable and len(frame) >= ZIP_FROM and not any(n in frame for n in NO_ZIP):
                # The host sends the same broadcast or relayed frame to up to
                # seven guests: compressed once per flush, not once per guest.
                z = self._zipped.get(frame)
                if z is None:
                    z = zlib.compress(frame, 6)
                    z = self._zipped[frame] = ZIP + z if len(z) + 1 < len(frame) else frame
                frame = z
            if self.link.send_to(addr, frame, reliable) == rudp.LIMIT and reliable:
                return a
        return len(lines)

    def _status(self, addr):
        fn = getattr(self.link, "link_status", None)
        return fn(addr) if fn else None

    def _gate(self, addr, now):
        """True while the link to addr is backed up (with hysteresis)."""
        st = self._status(addr)
        if st is None:
            return False
        if addr in self.congested:
            if st.queued < HOLD_SOFT // 2 and st.queue_time < HOLD_QUEUE_TIME / 2:
                self.congested.discard(addr)
                print(f"coopnet: länken till {self.link.addr_id(addr)} är fri igen ({len(self.held.get(addr) or ())} rader väntar)", flush=True)
        elif st.queued > HOLD_SOFT or st.queue_time > HOLD_QUEUE_TIME:
            self.congested.add(addr)
            self.stats["congested"] += 1
            print(f"coopnet: länken till {self.link.addr_id(addr)} är full ({st.queued} B, {st.queue_time * 1000:.0f} ms), rader hålls", flush=True)
        return addr in self.congested

    def _hold(self, addr, lines, now):
        """Into the hold queue: events in order, state latest-wins, bulk
        state dropped while congested. Never reorders two lines that both stay."""
        held = self.held.get(addr)
        if held is None:
            held = self.held[addr] = collections.OrderedDict()
        congested = addr in self.congested
        for line in lines:
            key = None
            if line[:1] != b"!":
                parts = line[2:].split(b"|", 3)
                kind = parts[0]
                if kind in HOLD_DROP:
                    if congested:
                        self.stats["dropped"] += 1
                        continue
                elif kind in HOLD_KEYED:
                    if len(parts) >= 3:
                        key = (line[1:2], kind, parts[2])
                elif kind in HOLD_PER_SENDER:
                    key = (line[1:2], kind)
            if key is None:
                self.held_seq += 1
                key = self.held_seq
            elif held.pop(key, None) is not None:
                self.stats["replaced"] += 1
            # A replaced state line counts as new: the age that tells the
            # game (HOLD_LOST_AFTER) is the oldest line's, the first one.
            held[key] = (now, line)

    def _drain(self, addr, now, room):
        """Held lines out, oldest first, up to about room bytes. A refused
        frame and everything after it go back to the front."""
        held = self.held.get(addr)
        if not held:
            self._unhold(addr)
            return
        items, lines, size = [], [], 0
        while held and size < room:
            key, (t, line) = held.popitem(last=False)
            items.append((key, t))
            lines.append(line)
            size += len(line) + 1
        taken = self._send(addr, lines, True)
        if taken < len(lines):
            for (key, t), line in zip(reversed(items[taken:]), reversed(lines[taken:])):
                held[key] = (t, line)
                held.move_to_end(key, last=False)
            self.congested.add(addr)
        if not held:
            self._unhold(addr)

    def _unhold(self, addr):
        self.held.pop(addr, None)
        self.lost_told.discard(addr)

    def flush(self, force=False):
        if not self.link:
            self.outbox = {}
            return
        now = time.monotonic()
        for (addr, reliable), lines in self.outbox.items():
            if not reliable:
                # Positions to a backed-up player only add to its queue, and
                # the next one replaces them anyway; coopnet's own (!ka) go.
                if addr in self.congested and not force:
                    lines = [l for l in lines if l[:1] == b"!"]
                if lines:
                    self._send(addr, lines, False)
            elif force:
                if addr in self.held:
                    self._hold(addr, lines, now)
                    self._drain(addr, now, LINE_MAX * 4)
                else:
                    self._send(addr, lines, True)
            elif addr in self.held or self._gate(addr, now):
                self._hold(addr, lines, now)
            else:
                taken = self._send(addr, lines, True)
                if taken < len(lines):
                    self.congested.add(addr)
                    self.stats["refused"] += 1
                    self._hold(addr, lines[taken:], now)
            p = self.peers.get(addr)
            if p:
                p.sent = now
            elif addr == self.host_addr:
                self.last_sent = now
        self.outbox = {}
        self._zipped.clear()
        for addr in list(self.held):
            if force or not self._gate(addr, now):
                st = self._status(addr)
                self._drain(addr, now, LINE_MAX * 4 if force or st is None else max(MAX_FRAME, HOLD_SOFT - st.queued))
            # By the oldest line still waiting, not by when the hold began: a
            # backlog that keeps moving never empties but is not lost.
            held = self.held.get(addr)
            if held and addr not in self.lost_told and now - next(iter(held.values()))[0] > HOLD_LOST_AFTER:
                self.lost_told.add(addr)
                slot = self.slot_of(addr)
                print(f"coopnet: {len(self.held[addr])} rader till spelare {slot} har väntat i {HOLD_LOST_AFTER:.0f} s", flush=True)
                if slot is not None:
                    self._event(f"steam|0|linklost|{slot}|congested")

    def link_lost(self, addr):
        """The link says its session with addr failed (Steam's
        SessionFailed): the game hears it as linklost."""
        slot = self.slot_of(addr)
        if slot is not None:
            self._event(f"steam|0|linklost|{slot}|session")

    @staticmethod
    def _unzip(frame):
        """A compressed frame's text, or None for a broken or oversized one
        (from another computer: never an exception)."""
        try:
            d = zlib.decompressobj()
            out = d.decompress(frame[1:], LINE_MAX * 2)
        except zlib.error:
            return None
        if d.unconsumed_tail or not d.eof:
            return None
        return out

    # --- receiving ------------------------------------------------------

    def step(self, now=None):
        """Reads the link; returns the lines for Lua (bytes), in order."""
        if not self.link:
            lua, self.out = self.out, []
            return lua
        now = time.monotonic() if now is None else now
        lua = self.out
        frames = self.link.receive()
        if self.role == "host":
            for addr, frame in frames:
                self._host_frame(addr, frame, now, lua)
            self._host_upkeep(now)
        elif self.role == "guest":
            for addr, frame in frames:
                if addr == self.host_addr:
                    self.host_heard = now
                    self._guest_frame(addr, frame, lua)
            if self.host_addr is not None and now - self.last_sent >= KEEPALIVE:
                self.last_sent = now
                self._queue(self.host_addr, b"!ka", False)
        if hasattr(self.link, "take_legacy"):
            for addr in self.link.take_legacy():
                self._legacy(addr, now)
        self.out = []
        return lua

    def _legacy(self, addr, now):
        """A two-player client says hello: answered in its own protocol with our
        version, so it shows a version warning instead of waiting in silence."""
        if self.role != "host" or now - self.who_at.get(addr, -WHO_EVERY) < WHO_EVERY:
            return
        self.who_at[addr] = now
        self.link.send_raw(addr, f"welcome|1|{self.version or 'mp8'}||".encode("utf-8"))

    def _unknown(self, addr, now):
        if now - self.who_at.get(addr, -WHO_EVERY) < WHO_EVERY:
            return
        if len(self.who_at) > 512:
            self.who_at = {}
        self.who_at[addr] = now
        self.link.send_to(addr, b"!who", False)

    def _admit(self, addr, now):
        used = {p.slot for p in self.peers.values()}
        free = [s for s in range(HOST_SLOT + 1, self.max_players + 1) if s not in used]
        if not free:
            # The slot of the player quiet longest, if any has been for a while.
            quiet = [p for p in self.peers.values() if now - p.heard > PEER_QUIET]
            if quiet:
                self._drop(min(quiet, key=lambda p: p.heard), "timeout")
                return self._admit(addr, now)
            if now - self.who_at.get(addr, -WHO_EVERY) >= WHO_EVERY:
                self.who_at[addr] = now
                self.link.send_to(addr, b"!full", False)
            return None
        peer = self.peers[addr] = Peer(free[0], addr, now)
        self._event(f"steam|0|peer|{peer.slot}|{self.link.addr_id(addr)}")
        print(f"coopnet: spelare {peer.slot} ansluten ({self.link.addr_id(addr)}), {len(self.peers) + 1}/{self.max_players}", flush=True)
        return peer

    def _drop(self, peer, why):
        self.peers.pop(peer.addr, None)
        for key in [k for k in self.outbox if k[0] == peer.addr]:
            del self.outbox[key]
        self.held.pop(peer.addr, None)
        self.congested.discard(peer.addr)
        self.lost_told.discard(peer.addr)
        if hasattr(self.link, "forget") and why != "bye":
            self.link.forget(peer.addr)
        self._event(f"steam|0|peerleft|{peer.slot}|{why}")
        print(f"coopnet: spelare {peer.slot} borta ({why}), {len(self.peers) + 1}/{self.max_players}", flush=True)

    def _host_frame(self, addr, frame, now, lua):
        peer = self.peers.get(addr)
        if frame[:1] == ZIP:
            if peer is None:
                # Not unpacked for a stranger; a guest the host has dropped
                # still learns that it is out (as for a plain frame below).
                self._unknown(addr, now)
                return
            frame = self._unzip(frame)
            if frame is None:
                self.stats["badzip"] += 1
                return
        for line in frame.split(b"\n"):
            if not line:
                continue
            if line[:1] == b"!":
                if peer is None:
                    continue
                peer.heard = now
                if line == b"!bye":
                    self._drop(peer, "bye")
                    peer = None
                elif line.startswith((b"!file|", b"!fileack|")) and self.on_file:
                    self._file(addr, line[1:])
                continue
            if len(line) < 3 or line[0] not in DESTS:
                if peer is None and line.startswith(b"hello|"):
                    self._legacy(addr, now)
                continue
            dest, payload = line[:1], line[2:]
            hello = payload.startswith(b"hello|")
            if peer is None:
                if not hello:
                    self._unknown(addr, now)
                    return
                peer = self._admit(addr, now)
                if peer is None:
                    return
            peer.heard = now
            if hello:
                # Every hello: the guest's coopnet may have started over.
                self._queue(addr, b"!slot|%d|%d" % (peer.slot, self.max_players), True)
            tag = b"%d" % peer.slot
            if dest == b"*" or dest == b"1":
                lua.append(tag + b">" + payload)
            if dest == b"1":
                continue
            reliable = not payload.startswith(UNRELIABLE)
            if dest == b"*":
                for other in self.peers.values():
                    if other is not peer:
                        self._queue(other.addr, b"*" + tag + payload, reliable)
                        self.relayed += 1
            else:
                other = self.by_slot(int(dest))
                if other and other is not peer:
                    self._queue(other.addr, dest + tag + payload, reliable)
                    self.relayed += 1

    def _host_upkeep(self, now):
        for peer in list(self.peers.values()):
            if now - peer.heard > PEER_TIMEOUT:
                self._drop(peer, "timeout")
            elif now - peer.sent >= KEEPALIVE:
                peer.sent = now
                self._queue(peer.addr, b"!ka", False)

    def _guest_frame(self, addr, frame, lua):
        if frame[:1] == ZIP:
            frame = self._unzip(frame)
            if frame is None:
                self.stats["badzip"] += 1
                return
        for line in frame.split(b"\n"):
            if not line:
                continue
            if line[:1] == b"!":
                if line.startswith(b"!slot|"):
                    parts = line.split(b"|")
                    try:
                        slot, most = int(parts[1]), int(parts[2])
                    except (IndexError, ValueError):
                        continue
                    if slot != self.slot:
                        self.slot = slot
                        self._event(f"steam|0|slot|{slot}|{most}")
                elif line == b"!full":
                    self._event("steam|0|joinfull")
                elif line == b"!who":
                    # Only news for a guest that was in: one still saying hello
                    # is let in by the hello itself.
                    if self.slot is not None:
                        self.slot = None
                        self._event("steam|0|dropped")
                elif line.startswith((b"!file|", b"!fileack|")) and self.on_file:
                    self._file(addr, line[1:])
                continue
            if len(line) < 3 or line[0] not in DESTS or not (49 <= line[1] <= 56):
                continue
            lua.append(line[1:2] + b">" + line[2:])
