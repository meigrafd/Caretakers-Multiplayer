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
seven players' positions.
"""
import time

MAX_PLAYERS = 8
HOST_SLOT = 1
# Sent without resending: the next one replaces it anyway.
UNRELIABLE = (b"pos|",)
MAX_FRAME = 1100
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
        self.flush()
        self.role, self.peers, self.host_addr, self.slot = None, {}, None, None
        self.outbox, self.who_at = {}, {}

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

    def flush(self):
        if not self.link:
            self.outbox = {}
            return
        now = time.monotonic()
        for (addr, reliable), lines in self.outbox.items():
            frame, size = [], 0
            for line in lines:
                if frame and size + len(line) + 1 > MAX_FRAME:
                    self.link.send_to(addr, b"\n".join(frame), reliable)
                    frame, size = [], 0
                frame.append(line)
                size += len(line) + 1
            if frame:
                self.link.send_to(addr, b"\n".join(frame), reliable)
            p = self.peers.get(addr)
            if p:
                p.sent = now
            elif addr == self.host_addr:
                self.last_sent = now
        self.outbox = {}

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
        if hasattr(self.link, "forget") and why != "bye":
            self.link.forget(peer.addr)
        self._event(f"steam|0|peerleft|{peer.slot}|{why}")
        print(f"coopnet: spelare {peer.slot} borta ({why}), {len(self.peers) + 1}/{self.max_players}", flush=True)

    def _host_frame(self, addr, frame, now, lua):
        peer = self.peers.get(addr)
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
