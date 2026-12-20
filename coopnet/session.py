"""The game session between coopnet instances: one host, up to seven guests.

Guests only talk to the host. The host gives each guest a slot (the host is 1,
guests 2..MAX_PLAYERS, set in the mod's maxplayers.lua) and relays what a guest sends to the other guests, so every game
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
    !kicked           host -> guest: the host removed you (kick); do not rejoin
    !ka               keep-alive, both ways
    !caps|z1          both ways: this coopnet reads wire.py's frames
    !caps|...|rep     host: this coopnet keeps bug reports itself (a guest sends
                      its report there as a file instead of to Discord)
    !file|... !fileack|...   save file transfer (see transfer.py)

A guest marks a line the mod wants sent reliably whatever its kind (`@<d>R|`
from Lua, net.sendSure) with `R` in the place of <from>, so the host relays
it reliably too.

Several lines for the same player are sent as one frame, separated by
newlines, which cuts the datagram count many times over when the host relays
seven players' positions. To a player that announced z1 every frame goes as
`\x02` + raw deflate with a preset dictionary (wire.py) when that is shorter;
to one that did not, a reliable frame of ZIP_FROM bytes or more goes as
`\x01` + zlib of it when that is shorter (a newline-separated frame never
starts with either byte). With two or more guests the host sends each guest
at most PACE apart, so a frame carries more lines (and packs better).

When the link to a player backs up (Steam's send buffer, rudp's queue), its
reliable lines wait in a hold queue here instead: one-off events in order and
never dropped, state lines replaced by the newer line for the same thing, and
bulk state that comes again anyway dropped. See HOLD_* below.
"""
import collections
import time
import zlib

import inspect

import limits
import rudp
import wire
import log

# Set in the mod's Scripts/maxplayers.lua, the one place (limits.py).
MAX_PLAYERS = limits.MAX_PLAYERS
HOST_SLOT = 1
# State streams: every line is the whole state of its object (or of its
# sender), sent again and again, and the next one replaces it. Sent without
# resending: reliable and ordered, one lost datagram held back every later
# line to that player, from every sender, until it was resent (200 ms and
# more), and the backlog then landed in one frame. net.lua drops a line older
# than one already handled for the same thing (its sequence number); a line
# that ends a stream goes reliable (net.sendSure: `@<d>R|`). Kept in step
# with net.lua's GUARD_KEY. bctl, doorpos/doorstate, npcs, rest, letgo,
# weld, gone and every other kind stay reliable.
STATE_KINDS = frozenset((b"pos", b"npc", b"boat", b"prop", b"veh", b"dron", b"anim", b"zap", b"swp", b"cflow", b"charge"))
# A longer state line (a big swp/cflow/charge batch, a zap with many rays)
# goes reliable: rudp sends no unreliable datagram over its PIECE, and one
# split up by IP is lost whole with any piece.
UNRELIABLE_MAX = 1000
MAX_FRAME = 1100
# Longest line taken at all: under Steam's 512 KB message limit and rudp's
# FRAME_MAX. A longer one is dropped where it enters (_queue) with a log line.
LINE_MAX = 256 * 1024
ZIP_FROM = 400
ZIP = b"\x01"
# The handshake must stay readable by an older coopnet, or it waits in
# silence instead of showing the version warning: never compressed.
# Nor the two lines by which a guest of another build gets this one
# (hostupdate.py): the codec may differ between the two.
NO_ZIP = (b"hello|", b"welcome|", b"refused|", b"cupd|")
# What this coopnet reads beyond the base protocol (!caps).
CAPS = (wire.CAP,)
# A host that keeps bug reports in a folder of its own (report.local_dir).
REPORT_CAP = b"rep"
KNOWN_CAPS = CAPS + (REPORT_CAP,)
# Host with two or more guests: frames to one guest at most this often (60 a
# second), sooner once a frame is full or a coopnet line waits. With one
# guest (two players), and on a guest's single link, nothing waits: it saved
# little there and would only add delay.
PACE = 1.0 / 60
# Kinds that may wait for Steam's Nagle timer (a few ms, merging messages):
# the state streams. Any other line in a reliable frame is an event someone
# waits for (a door, a hit, a pickup), and the frame goes out at once.
NAGLED = STATE_KINDS
BADZIP_LOG_EVERY = 10.0

# Backpressure per player. Congested above HOLD_SOFT bytes not yet sent or
# HOLD_QUEUE_TIME s of queue, open again below half of both.
HOLD_SOFT = 48 * 1024
HOLD_QUEUE_TIME = 0.25
# The oldest held line this long without being sent: the game hears linklost.
HOLD_LOST_AFTER = 5.0
# The host lets a guest go that stays backed up: held events are never dropped
# (that would split the worlds), so without a limit one slow link let the
# host's queue grow for ever. Its oldest held line this old, or this many held:
# dropped as "slow" (it hears !who and can join again with a fresh world).
HOLD_DROP_AFTER = 30.0
HOLD_MAX_LINES = 20000
# Kinds held latest-wins while congested. Keyed by the first field (the
# object): npc.lua npc, boat.lua boat/bctl, vehicles.lua veh, props.lua prop,
# weather.lua wvol. Keyed by sender: anim.lua anim, drone.lua dron, zap.lua
# zap, power.lua cflow, weather.lua wtime, peerpower.lua pwrlvl (pos goes
# unreliable and is never held). Dropped while congested when unreliable, sent
# again in full on the next round anyway: power.lua charge, swarms.lua swp
# (a reliable charge line carries a drop to 0, sent once: an event). Every other
# kind, and every coopnet line, is an event: kept, in order.
HOLD_KEYED = frozenset((b"npc", b"boat", b"bctl", b"veh", b"prop", b"wvol"))
HOLD_PER_SENDER = frozenset((b"anim", b"dron", b"zap", b"cflow", b"wtime", b"pwrlvl"))
# Of those, kinds whose lines of one sender need each other, kept per this
# field (the kind is 0, the sequence 1): power.lua's cflow|<snap>|<i>/<n>|...
# per part, zap.lua's zap|<H, - or 0>|... per mode.
HOLD_SUBKEYED = {b"cflow": 3, b"zap": 2}
# Dropped while congested when unreliable; a reliable one is an event.
HOLD_DROP = frozenset((b"charge", b"swp"))
# Unreliable lines not held for a congested player but dropped: positions
# (peers.lua's next one replaces them) and HOLD_DROP.
UNHELD = HOLD_DROP | {b"pos"}
KEEPALIVE = 1.0
# A guest that has gone quiet keeps its slot (as the one guest did before):
# when its lines come back, the game simply goes on. The slot goes to a
# newcomer that finds no free one after PEER_QUIET, and to nobody else before
# PEER_TIMEOUT. Dropped at 20 s, a guest behind a short outage was thrown out
# for good (it never says hello again from inside a world).
PEER_QUIET = 10.0
PEER_TIMEOUT = 300.0
WHO_EVERY = 1.0
# Kick (needle idea 8, without bans): the host tells the guest !kicked, and
# only after KICK_GRACE s forgets its link, so the notice is not thrown away
# with the channel. Until then nothing the guest sends is handed on. For
# KICK_BLOCK s the same address is answered !kicked instead of a slot: a
# hello already on its way (lobby repeats it every 3 s) or the guest's
# rejoin after a missed notice must not bring it straight back in. Per
# session: forgotten when the host hosts anew or leaves.
KICK_GRACE = 1.0
KICK_BLOCK = 60.0
# "*" (everyone) or a slot: one digit, 1..MAX_PLAYERS.
SLOT_DIGITS = frozenset(b"123456789"[:MAX_PLAYERS])
DESTS = SLOT_DIGITS | frozenset(b"*")


def kind_of(line):
    """The kind of a wire line (`<dest><from><kind>|...`); b"" for a
    coopnet line."""
    if line[:1] == b"!":
        return b""
    end = line.find(b"|", 2)
    return line[2:end] if end > 0 else line[2:]


def _who(line):
    """The sender of a wire line. A guest's own line says 0, or R when sent
    reliably: the same sender, so its reliable end and unreliable stream
    share a key."""
    return b"0" if line[1:2] == b"R" else line[1:2]


def _seq(line):
    """The sender's sequence number of a wire line (field 1), -1 if none."""
    a = line.find(b"|", 2)
    if a < 0:
        return -1
    b = line.find(b"|", a + 1)
    try:
        return int(line[a + 1:b if b > 0 else len(line)])
    except ValueError:
        return -1


def unreliable(payload, forced=False):
    """Whether a game line (its kind first) goes without resending."""
    if forced or len(payload) > UNRELIABLE_MAX:
        return False
    end = payload.find(b"|")
    return end > 0 and payload[:end] in STATE_KINDS


def urgent(lines):
    """A reliable frame with an event (or a coopnet line) in it goes past
    Nagle's wait; one of state lines only may wait and merge."""
    for line in lines:
        if line[:1] == b"!" or kind_of(line) not in NAGLED:
            return True
    return False


def _takes_flush(link):
    try:
        return "flush" in inspect.signature(link.send_to).parameters
    except (TypeError, ValueError):
        return False


class Peer:
    def __init__(self, slot, addr, now):
        self.slot, self.addr = slot, addr
        self.heard = self.sent = now
        # What its coopnet announced (!caps); cleared on every hello, since
        # a coopnet that started over may be another build.
        self.caps = set()
        # When the host kicked it (monotonic), None while it is welcome.
        self.kicked = None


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
        self.out_size = {}          # (addr, reliable) -> bytes of its lines
        self.out_now = set()        # outbox keys with a coopnet line: not paced
        self.last_flush = {}        # (addr, reliable) -> when it last went out
        self.host_caps = set()      # guest: what the host's coopnet announced
        self.flush_hint = False     # the link takes send_to(..., flush=True)
        self.bytes_raw = self.bytes_wire = 0
        self.badzip_at = -BADZIP_LOG_EVERY
        # Lines for Lua (bytes), events and game lines in the order they
        # happened: a player's last lines come before the word that it left.
        self.out = []
        self.who_at = {}
        self.version = ""
        self.on_file = None         # callback(addr, line): a !file / !fileack line
        self.own_caps = CAPS        # what this coopnet announces (!caps)
        self.relayed = 0
        self.held = {}              # addr -> OrderedDict(key -> (when held, line)), reliable lines waiting
        self.congested = set()      # addrs whose gate is closed
        self.lost_told = set()      # addrs whose linklost the game has heard
        self.held_seq = 0
        self.held_unheld = {}       # addr -> {(sender, kind) -> UNHELD lines held}
        self.stats = collections.Counter()
        self._zipped = {}           # frame -> compressed, within one flush
        self.kicked = {}            # host: addr_id -> when kicked (KICK_BLOCK)

    # --- roles ----------------------------------------------------------

    def host(self, link, max_players=MAX_PLAYERS):
        max_players = max(2, min(MAX_PLAYERS, int(max_players or MAX_PLAYERS)))
        if self.role == "host" and self.link is link:
            self.max_players = max_players
            return
        self.leave()
        self.role, self.link, self.max_players, self.slot = "host", link, max_players, HOST_SLOT
        self.flush_hint = _takes_flush(link)
        link.protected = self.is_member
        self._event(f"steam|0|slot|{HOST_SLOT}|{max_players}")

    def join(self, link, host_addr):
        if self.role == "guest" and self.link is link and self.host_addr == host_addr:
            return
        self.leave()
        self.role, self.link, self.host_addr, self.slot = "guest", link, host_addr, None
        self.host_caps = set()
        self.flush_hint = _takes_flush(link)
        link.protected = self.is_member
        self.host_heard = time.monotonic()

    def leave(self):
        if self.role == "guest" and self.host_addr is not None:
            self._queue(self.host_addr, b"!bye", True)
        # What Lua sent just before leaving (hostbye) goes out first; the link
        # keeps resending it on its own ticks until it is acknowledged.
        self.flush(force=True)
        self.role, self.peers, self.host_addr, self.slot = None, {}, None, None
        self.outbox, self.out_size, self.out_now, self.last_flush, self.who_at = {}, {}, set(), {}, {}
        self.host_caps = set()
        self.held, self.congested, self.lost_told = {}, set(), set()
        self.held_unheld = {}
        self.kicked = {}

    def kick(self, slot, now=None):
        """Host: removes the guest in slot. It hears !kicked at once (past
        any held backlog: the notice must not wait behind seconds of state)
        and is dropped as "kicked" KICK_GRACE s later (_host_upkeep). True
        when there was such a guest."""
        if self.role != "host":
            return False
        try:
            slot = int(slot)
        except (TypeError, ValueError):
            return False
        peer = self.by_slot(slot)
        if peer is None or slot == HOST_SLOT:
            return False
        now = time.monotonic() if now is None else now
        if peer.kicked is None:
            peer.kicked = now
            self.kicked[self.link.addr_id(peer.addr)] = now
            log.info(f"player {slot} kicked by the host ({self.link.addr_id(peer.addr)})")
        self._send_kicked(peer.addr)
        return True

    def _send_kicked(self, addr):
        if self.flush_hint:
            self.link.send_to(addr, b"!kicked", True, flush=True)
        else:
            self.link.send_to(addr, b"!kicked", True)

    def _blocked(self, addr, now):
        """Host: an address kicked less than KICK_BLOCK s ago."""
        at = self.kicked.get(self.link.addr_id(addr))
        if at is None:
            return False
        if now - at >= KICK_BLOCK or now < at:
            del self.kicked[self.link.addr_id(addr)]
            return False
        return True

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
            log.warn(f"file line ignored: {e!r}")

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
            log.warn(f"line {kind[:40]!r} of {len(line)} bytes is too long, dropped")
            self.stats["toolong"] += 1
            return
        key = (addr, reliable)
        box = self.outbox.get(key)
        if box is None:
            box = self.outbox[key] = []
            self.out_size[key] = 0
        box.append(line)
        self.out_size[key] += len(line) + 1
        if line[:1] == b"!":
            self.out_now.add(key)

    def from_lua(self, line):
        """A game line from the mod, with an optional @<dest>| prefix
        (`@<dest>R|`: reliable whatever its kind)."""
        dest, forced = b"*", False
        if line[:1] == b"@":
            head, sep, rest = line.partition(b"|")
            if not sep:
                return
            dest, line = head[1:], rest
            if dest[-1:] == b"R":
                dest, forced = dest[:-1], True
        if len(dest) != 1 or dest[0] not in DESTS:
            return
        reliable = not unreliable(line, forced)
        if self.role == "host":
            if dest == b"*":
                # One object for every guest: equal frames are then
                # compressed once per flush (_send).
                out = b"*1" + line
                for p in self.peers.values():
                    self._queue(p.addr, out, reliable)
            elif dest != b"1":
                p = self.by_slot(int(dest))
                if p:
                    self._queue(p.addr, dest + b"1" + line, reliable)
        elif self.role == "guest" and self.host_addr is not None:
            # <from> is the host's to fill in; R asks it to relay reliably.
            self._queue(self.host_addr, dest + (b"R" if forced else b"0") + line, reliable)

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
        coded = wire.CAP in self._caps(addr)
        for a, b in self._frames(lines):
            frame = lines[a] if b - a == 1 else b"\n".join(lines[a:b])
            raw_len = len(frame)
            if any(n in frame for n in NO_ZIP):
                pass
            elif coded and raw_len <= wire.OUT_MAX:
                # The host sends the same broadcast or relayed frame to up to
                # seven guests: compressed once per flush, not once per guest.
                z = self._zipped.get((2, frame))
                if z is None:
                    z = self._zipped[(2, frame)] = wire.encode(frame)
                frame = z
            elif reliable and raw_len >= ZIP_FROM:
                z = self._zipped.get(frame)
                if z is None:
                    z = zlib.compress(frame, 6)
                    z = self._zipped[frame] = ZIP + z if len(z) + 1 < len(frame) else frame
                frame = z
            if reliable and self.flush_hint and urgent(lines[a:b]):
                # An event: past Steam's Nagle wait (twice on a relayed line).
                # The flag flushes what waits before it on that link too.
                res = self.link.send_to(addr, frame, reliable, flush=True)
            else:
                res = self.link.send_to(addr, frame, reliable)
            if res == rudp.LIMIT and reliable:
                return a
            self.bytes_raw += raw_len
            self.bytes_wire += len(frame)
        return len(lines)

    def _caps(self, addr):
        if self.role == "host":
            p = self.peers.get(addr)
            return p.caps if p else ()
        return self.host_caps if addr == self.host_addr else ()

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
                log.info(f"the link to {self.link.addr_id(addr)} is free again ({len(self.held.get(addr) or ())} lines waiting)")
        elif st.queued > HOLD_SOFT or st.queue_time > HOLD_QUEUE_TIME:
            self.congested.add(addr)
            self.stats["congested"] += 1
            log.warn(f"the link to {self.link.addr_id(addr)} is full ({st.queued} B, {st.queue_time * 1000:.0f} ms), lines held")
        return addr in self.congested

    def _hold(self, addr, lines, now, reliable=True):
        """Into the hold queue: events in order, state latest-wins, bulk
        state dropped while congested. Never reorders two lines that both stay."""
        held = self.held.get(addr)
        if held is None:
            held = self.held[addr] = collections.OrderedDict()
        congested = addr in self.congested
        for line in lines:
            key = None
            if line[:1] != b"!":
                parts = line[2:].split(b"|", 4)
                kind = parts[0]
                who = _who(line)
                if kind in HOLD_DROP:
                    # Only an unreliable one comes again: a reliable charge
                    # batch carries a drop to 0 that power.lua sends once.
                    if congested and not reliable:
                        self.stats["dropped"] += 1
                        continue
                elif kind in HOLD_KEYED:
                    if len(parts) >= 3:
                        key = (who, kind, parts[2])
                        # npc.lua sends an NPC's class on one line every 2 s;
                        # a receiver makes no copy without it, so the class
                        # line is not replaced by the class-less ones.
                        if kind == b"npc" and len(parts) > 3 and parts[3]:
                            key = (who, kind, parts[2], b"class")
                elif kind in HOLD_SUBKEYED:
                    # Lines of one sender that need each other: each part of a
                    # cflow snapshot (a receiver applies a snapshot only once it
                    # has every part), and a zap header apart from the ray lines
                    # that need it. Each latest-wins on its own; reinserted at
                    # the end, they still drain in the order they were sent.
                    field = HOLD_SUBKEYED[kind]
                    key = (who, kind, parts[field] if len(parts) > field else b"")
                elif kind in HOLD_PER_SENDER:
                    key = (who, kind)
            if key is None:
                self.held_seq += 1
                key = self.held_seq
            else:
                old = held.get(key)
                if old is not None and _seq(old[1]) > _seq(line):
                    # Latest-wins by the sender's sequence, not by arrival
                    # here: a flush holds its reliable lines before its
                    # unreliable ones, so an older stream line can come after
                    # the newer reliable end of the same thing. It loses.
                    self.stats["replaced"] += 1
                    continue
                if old is not None:
                    del held[key]
                    self.stats["replaced"] += 1
            if kind_of(line) in UNHELD:
                n = self.held_unheld.setdefault(addr, {})
                k = (_who(line), kind_of(line))
                n[k] = n.get(k, 0) + 1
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
        n = self.held_unheld.get(addr)
        if n:
            for line in lines[:taken]:
                k = (_who(line), kind_of(line))
                if k in n:
                    n[k] -= 1
                    if n[k] <= 0:
                        del n[k]
        if taken < len(lines):
            for (key, t), line in zip(reversed(items[taken:]), reversed(lines[taken:])):
                held[key] = (t, line)
                held.move_to_end(key, last=False)
            self.congested.add(addr)
        if not held:
            self._unhold(addr)

    def _unhold(self, addr):
        self.held.pop(addr, None)
        self.held_unheld.pop(addr, None)
        self.lost_told.discard(addr)

    def _due(self, key, now):
        """Whether an outbox entry goes out in this flush (pacing). On one
        grid of PACE shared by every guest: due once a grid line has passed
        since the entry last went out. Timed from each entry's own last
        flush, one early flush (a coopnet line, a full frame) moved that
        guest's turn away from the others for good, and a frame sent to
        several guests was no longer encoded once for all (_zipped)."""
        if key in self.out_now or self.out_size.get(key, 0) >= MAX_FRAME:
            return True
        return now // PACE > self.last_flush.get(key, -PACE) // PACE

    def flush(self, force=False, now=None):
        if not self.link:
            self.outbox, self.out_size, self.out_now = {}, {}, set()
            return
        now = time.monotonic() if now is None else now
        outbox = self.outbox
        if not force and PACE > 0 and self.role == "host" and len(self.peers) >= 2:
            # Paced: what is not due waits in the outbox for a later flush,
            # behind nothing (each (addr, reliable) keeps its own order).
            waiting = {k: v for k, v in outbox.items() if not self._due(k, now)}
            if waiting:
                outbox = {k: v for k, v in outbox.items() if k not in waiting}
            self.outbox = waiting
            self.out_size = {k: self.out_size[k] for k in waiting}
            self.out_now = set()
        else:
            self.outbox, self.out_size, self.out_now = {}, {}, set()
        for (addr, reliable), lines in outbox.items():
            self.last_flush[(addr, reliable)] = now
            if not reliable:
                # To a backed-up player only coopnet's own (!ka) go now. The
                # other state lines wait in the hold queue latest-wins (HOLD_KEYED,
                # HOLD_PER_SENDER) and go once the link drains, as they did when
                # they were reliable: dropped, a congested player's boat, NPCs
                # and carried crates stood still for the whole congestion.
                # Positions and HOLD_DROP come again anyway and are dropped.
                # While older lines still wait there (draining), the state
                # lines queue up behind them too, so a held line never lands
                # after a newer one of the same thing.
                # The gate is asked here too (as for reliable lines), so a
                # player that only gets state still has its congestion seen.
                if not force and (addr in self.held or self._gate(addr, now)):
                    congested = addr in self.congested
                    waiting = self.held_unheld.get(addr) or {}
                    keep, state = [], []
                    for l in lines:
                        if l[:1] == b"!":
                            keep.append(l)
                        elif kind_of(l) not in UNHELD:
                            state.append(l)
                        elif congested:
                            self.stats["dropped"] += 1
                        elif (_who(l), kind_of(l)) in waiting:
                            # An older line of the same kind (a reliable
                            # charge batch with a drop to 0) still waits:
                            # this one queues behind it, not ahead.
                            state.append(l)
                        else:
                            keep.append(l)
                    if state:
                        self._hold(addr, state, now, False)
                    lines = keep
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
                log.info(f"{len(self.held[addr])} lines to player {slot} have waited for {HOLD_LOST_AFTER:.0f} s")
                if slot is not None:
                    self._event(f"steam|0|linklost|{slot}|congested")
            peer = self.peers.get(addr) if self.role == "host" else None
            if held and peer and (len(held) > HOLD_MAX_LINES or now - next(iter(held.values()))[0] > HOLD_DROP_AFTER):
                log.warn(f"player {peer.slot} cannot keep up ({len(held)} lines waiting), disconnected")
                self._drop(peer, "slow")

    def link_lost(self, addr):
        """The link says its session with addr failed (Steam's
        SessionFailed): the game hears it as linklost. What Steam had taken
        and not delivered is gone both ways, so the worlds may have split:
        as for a backlog (HOLD_DROP_AFTER) the guest goes and joins again
        with a fresh world. The host drops it (unless a kick is already
        under way); a guest that was in says !bye, past the lines it held,
        and the game hears dropped."""
        slot = self.slot_of(addr)
        if slot is None:
            return
        self._event(f"steam|0|linklost|{slot}|session")
        if self.role == "host":
            peer = self.peers.get(addr)
            if peer is not None and peer.kicked is None:
                self._drop(peer, "session")
        elif self.role == "guest" and self.slot is not None:
            for key in [k for k in self.outbox if k[0] == addr]:
                del self.outbox[key]
                self.out_size.pop(key, None)
                self.out_now.discard(key)
            self.held.pop(addr, None)
            self.held_unheld.pop(addr, None)
            self.congested.discard(addr)
            self.lost_told.discard(addr)
            self.link.send_to(addr, b"!bye", True)
            self.slot = None
            log.warn("the Steam session to the host broke, leaving the session")
            self._event("steam|0|dropped")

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
                    self._guest_frame(addr, frame, lua, now)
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
        if len(self.peers) >= self.max_players - 1:
            # The host lowered its limit during the session (a host setting):
            # the players in high slots stay, but a free low slot is no room.
            free = []
        if not free:
            # The slot of the player quiet longest, if any has been for a while.
            # Only when that makes room: with the limit lowered below the
            # players already in, one eviction frees nothing and the retry
            # would drop every quiet guest for a newcomer still refused.
            quiet = [p for p in self.peers.values() if now - p.heard > PEER_QUIET]
            if quiet and len(self.peers) <= self.max_players - 1:
                self._drop(min(quiet, key=lambda p: p.heard), "timeout")
                return self._admit(addr, now)
            if now - self.who_at.get(addr, -WHO_EVERY) >= WHO_EVERY:
                self.who_at[addr] = now
                self.link.send_to(addr, b"!full", False)
            return None
        peer = self.peers[addr] = Peer(free[0], addr, now)
        self._event(f"steam|0|peer|{peer.slot}|{self.link.addr_id(addr)}")
        log.info(f"player {peer.slot} connected ({self.link.addr_id(addr)}), {len(self.peers) + 1}/{self.max_players}")
        return peer

    def _drop(self, peer, why):
        self.peers.pop(peer.addr, None)
        for key in [k for k in self.outbox if k[0] == peer.addr]:
            del self.outbox[key]
            self.out_size.pop(key, None)
            self.out_now.discard(key)
        for key in [k for k in self.last_flush if k[0] == peer.addr]:
            del self.last_flush[key]
        self.held.pop(peer.addr, None)
        self.held_unheld.pop(peer.addr, None)
        self.congested.discard(peer.addr)
        self.lost_told.discard(peer.addr)
        if hasattr(self.link, "forget") and why != "bye":
            self.link.forget(peer.addr)
        self._event(f"steam|0|peerleft|{peer.slot}|{why}")
        log.info(f"player {peer.slot} gone ({why}), {len(self.peers) + 1}/{self.max_players}")

    def _bad_frame(self, addr, now, why):
        self.stats["badzip"] += 1
        if now - self.badzip_at >= BADZIP_LOG_EVERY:
            self.badzip_at = now
            log.warn(f"packed frame from {self.link.addr_id(addr)} dropped ({why})")

    def _host_frame(self, addr, frame, now, lua):
        peer = self.peers.get(addr)
        if peer is not None and peer.kicked is not None:
            # Kicked, waiting for KICK_GRACE: nothing it says goes on.
            return
        if peer is None and self._blocked(addr, now):
            # Kicked a moment ago and saying hello again: the notice once more
            # (as often as !who), never a slot.
            if now - self.who_at.get(addr, -WHO_EVERY) >= WHO_EVERY:
                self.who_at[addr] = now
                self._send_kicked(addr)
            return
        if frame[:1] == ZIP or frame[:1] == wire.MARK:
            if peer is None:
                # Not unpacked for a stranger; a guest the host has dropped
                # still learns that it is out (as for a plain frame below).
                self._unknown(addr, now)
                return
            # A player's coded frame is read whatever its caps say now: after
            # a repeated hello the host forgets them until the next !caps,
            # while the guest still codes what it sends.
            frame = self._unzip(frame) if frame[:1] == ZIP else wire.decode(frame)
            if frame is None:
                self._bad_frame(addr, now, "broken")
                return
        for line in frame.split(b"\n"):
            if not line or b"\r" in line:
                # No game line has a carriage return in it (net.lua writes
                # none); one that does is not passed on (coopnet.game_lines).
                continue
            if line[:1] == b"!":
                if peer is None:
                    continue
                peer.heard = now
                if line == b"!bye":
                    self._drop(peer, "bye")
                    peer = None
                elif line.startswith(b"!caps|"):
                    peer.caps = set(line.split(b"|")[1:]) & set(KNOWN_CAPS)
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
                # Every hello: the guest's coopnet may have started over, as
                # another build: plain frames until it announces itself again.
                peer.caps = set()
                self._queue(addr, b"!slot|%d|%d" % (peer.slot, self.max_players), True)
                self._queue(addr, b"!caps|" + b"|".join(self.own_caps), True)
            tag = b"%d" % peer.slot
            if dest == b"*" or dest == b"1":
                lua.append(tag + b">" + payload)
            if dest == b"1":
                continue
            # The guest's R (net.sendSure): the end of a stream, relayed
            # reliably like the guest sent it.
            reliable = not unreliable(payload, line[1:2] == b"R")
            if dest == b"*":
                # Built once for every other guest (the same bytes as before).
                relay = b"*" + tag + payload
                for other in self.peers.values():
                    if other is not peer:
                        self._queue(other.addr, relay, reliable)
                        self.relayed += 1
            else:
                other = self.by_slot(int(dest))
                if other and other is not peer:
                    self._queue(other.addr, dest + tag + payload, reliable)
                    self.relayed += 1

    def _host_upkeep(self, now):
        for peer in list(self.peers.values()):
            if peer.kicked is not None:
                if now - peer.kicked >= KICK_GRACE or now < peer.kicked:
                    self._drop(peer, "kicked")
            elif now - peer.heard > PEER_TIMEOUT:
                self._drop(peer, "timeout")
            elif now - peer.sent >= KEEPALIVE:
                peer.sent = now
                self._queue(peer.addr, b"!ka", False)

    def _guest_frame(self, addr, frame, lua, now=0.0):
        # Only the host's frames come here (step), so a coded one is read
        # also before its !caps: a coopnet of the guest that started over
        # has not heard it again yet.
        if frame[:1] == ZIP or frame[:1] == wire.MARK:
            frame = self._unzip(frame) if frame[:1] == ZIP else wire.decode(frame)
            if frame is None:
                self._bad_frame(addr, now, "broken")
                return
        for line in frame.split(b"\n"):
            if not line or b"\r" in line:
                # No game line has a carriage return in it (net.lua writes
                # none); one that does is not passed on (coopnet.game_lines).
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
                    # Answered every time: the host forgets it on each hello.
                    self._queue(addr, b"!caps|" + b"|".join(self.own_caps), True)
                elif line.startswith(b"!caps|"):
                    self.host_caps = set(line.split(b"|")[1:]) & set(KNOWN_CAPS)
                elif line == b"!full":
                    self._event("steam|0|joinfull")
                elif line == b"!who":
                    # Only news for a guest that was in: one still saying hello
                    # is let in by the hello itself.
                    if self.slot is not None:
                        self.slot = None
                        self._event("steam|0|dropped")
                elif line == b"!kicked":
                    # Told to the game every time (also to one still saying
                    # hello: that join must end, not wait for a slot). The game
                    # leaves the session itself (steam|leave), without a rejoin.
                    self.slot = None
                    self._event("steam|0|kicked")
                elif line.startswith((b"!file|", b"!fileack|")) and self.on_file:
                    self._file(addr, line[1:])
                continue
            if len(line) < 3 or line[0] not in DESTS or line[1] not in SLOT_DIGITS:
                continue
            lua.append(line[1:2] + b">" + line[2:])
