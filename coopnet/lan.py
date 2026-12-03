"""LAN link for coopnet: game traffic over UDP on the local network, without
Steam, and servers found by broadcast.

A host binds the game port and announces
`TLCLAN|<world>|<name>|<version>|<port>|<players>|<max>` every ANNOUNCE_EVERY
seconds. Who is let in is decided by the session (session.py): anyone saying
hello while a slot is free. Everyone listens on the announce port (shared with
SO_REUSEADDR, so several copies on one machine work) and reports servers to
the mod as `steam|0|lanserver|<ip:port>|<world>|<name>|<version>|<players>|<max>`.

Delivery (resending, order) is rudp.py's.
"""
import socket
import time

import limits
import rudp

GAME_PORT = 47020
ANNOUNCE_PORT = 47021
ANNOUNCE_EVERY = 2.0
PREFIX = b"TLCLAN|"


def _clean(s):
    return (s or "").replace("|", "/").replace("\n", " ").replace("\r", " ")


class LanLink(rudp.DatagramLink):
    def __init__(self, game_port=GAME_PORT, listen_port=ANNOUNCE_PORT, announce_to=("255.255.255.255", ANNOUNCE_PORT)):
        super().__init__()
        self.game_port = game_port
        self.announce_to = announce_to
        self.hosting = None
        self.players = (1, limits.MAX_PLAYERS)
        self.last_announce = 0.0
        self.events = []
        self.disc = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        self.disc.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        self.disc.setsockopt(socket.SOL_SOCKET, socket.SO_BROADCAST, 1)
        self.disc.bind(("", listen_port))
        self.disc.setblocking(False)

    def _bind(self, port):
        if self.sock:
            return
        # A second copy on the same machine takes the next free port.
        try:
            self.sock = self.open_socket(port, tries=10)
        except OSError:
            self.sock = self.open_socket(0)

    def port(self):
        return self.sock.getsockname()[1] if self.sock else None

    def host(self, world, name, version):
        info = (_clean(world), _clean(name), _clean(version))
        if self.hosting is None:
            self._bind(self.game_port)
            self.last_announce = 0.0
        self.hosting = info

    def join(self, addr):
        """The host's address as the session keys it, or None (and a joinfail
        event) when the name cannot be resolved."""
        ip, _, port = addr.rpartition(":")
        # A name (Tailscale's MagicDNS) is resolved once: the host's packets
        # are matched on its address.
        try:
            ip = socket.gethostbyname(ip)
            port = int(port)
        except (OSError, ValueError):
            self.events.append(f"steam|0|joinfail|{_clean(addr)}")
            return None
        if self.hosting is not None:
            self.leave()
        self._bind(0)
        return (ip, port)

    def leave(self):
        # The session's goodbye (hostbye, !bye) is still on its way: sent once
        # and the socket closed, a lost one left the others waiting for a timeout.
        self.drain()
        self.hosting = None
        self.channels = {}
        if self.sock:
            self.sock.close()
            self.sock = None

    def addr_id(self, addr):
        return f"lan:{addr[0]}:{addr[1]}"

    def receive_q(self):
        return []

    def tick(self):
        super().tick()
        now = time.monotonic()
        if self.hosting and self.sock and now - self.last_announce >= ANNOUNCE_EVERY:
            self.last_announce = now
            world, name, version = self.hosting
            msg = PREFIX + f"{world}|{name}|{version}|{self.port()}|{self.players[0]}|{self.players[1]}".encode("utf-8")
            try:
                self.disc.sendto(msg, self.announce_to)
            except OSError:
                pass
        while True:
            try:
                pkt, addr = self.disc.recvfrom(2048)
            except BlockingIOError:
                return
            except ConnectionResetError:
                continue
            except OSError:
                return
            if not pkt.startswith(PREFIX):
                continue
            parts = pkt[len(PREFIX):].decode("utf-8", "replace").split("|")
            # Four fields: a two-player host of the older mod (its version shows).
            if len(parts) not in (4, 6) or not parts[3].isdigit():
                continue
            parts = [_clean(p) for p in parts] + ["", ""]
            world, name, version, port, players, most = parts[:6]
            self.events.append(f"steam|0|lanserver|{addr[0]}:{port}|{world}|{name}|{version}|{players}|{most}")

    def take_events(self):
        ev, self.events = self.events, []
        return ev

    def close(self):
        self.leave()
        self.disc.close()
