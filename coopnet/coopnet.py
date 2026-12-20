"""Bridge between the CoopSync Lua mod and the other player.

Lua writes lines to out.log and reads in.log; with the mod's DLL both move to
shared memory (ring.py). Most lines are passed through to the peer as they
are; `sendfile|<file>|<name>` sends a whole save, which the other side writes
into the save folder and announces with `savefile|<path>`.
"""
import argparse
import collections
import errno
import os
import socket
import sys
import time
import zipfile

import hostupdate
import modpack
import report
import ring
import rudp
import saves
import session
import social
import transfer
import update
import log

DEFAULT_SAVEDIR = os.path.join(os.environ.get("LOCALAPPDATA", ""), "Voyage", "Saved", "SaveGames", "Coop")
# Both links deliver reliably, so a chunk is only sent again when its ack is
# very late (a Steam session that broke and started over loses what it held;
# that case is also caught by the state check in pump_files). At 1 s every
# chunk refused by a full buffer came back in bursts.
RESEND_AFTER = 10.0
GUARD_EVERY = 2.0
# Lines from the game that could not be read are logged this many times a run.
BAD_LINES_LOGGED = 20
CHUNKS_PER_LOOP = 200   # upper bound per loop, whatever the gates allow
# Per player: no new chunk while the link has more than FILE_QUEUED bytes not
# yet sent, FILE_QUEUE_TIME s of queue, or IN_FLIGHT_BYTES unacknowledged.
# The loop comes round every 2.5 ms, so a small queue keeps the link busy.
# FILE_QUEUED stays well under the level where the session's gate opens again
# (HOLD_SOFT / 2, plus a chunk and Steam's uncounted bytes), and the pump
# stops for a player while the session holds lines for it: game lines first.
FILE_QUEUED = 16 * 1024
FILE_QUEUE_TIME = 0.05
IN_FLIGHT_BYTES = 160_000
# All transfers together, KB/s (--filerate). 0, the default: no fixed cap.
# Transfers run at whatever the links take until the host's uplink is full:
# another player's link has FILE_QUEUE_TIME of queue or holds game lines.
# Then a cap comes in at half the rate the files were going at, halved again
# each FILE_ADAPT_STEP the uplink stays full (not below FILE_RATE_MIN). While
# it is free the cap grows by a quarter each step, and after FILE_FREE_AFTER
# without a full uplink it is gone again.
FILE_RATE = 0
FILE_RATE_MIN = 32 * 1024
FILE_ADAPT_STEP = 0.25
FILE_FREE_AFTER = 5.0
FILE_BURST = 32 * 1024
ROTATE_BYTES = 32 << 20
# The shared memory of the mod's DLL (ring.py): looked for every RING_TRY while
# not open, and its name checked every RING_CHECK while open (a game started
# again names a new one). Lines for the game go in pieces of RING_PIECE; what
# the ring has no room for waits, up to RING_WAIT_MAX bytes (the game stalled).
RING_TRY = 0.5
RING_CHECK = 2.0
RING_PIECE = 256 * 1024
RING_WAIT_MAX = 64 << 20
# A guest's bug report at a host that keeps them: at most this many chunks
# (about 50 MB), so a broken header cannot make the host hold more.
REPORT_MAX_CHUNKS = 64000
# Loop cadence. In a session, or just after any traffic, the loop comes round
# every BUSY_SLEEP: the bench showed host-direct p50 7.6 -> 19 ms at 5 ms.
# Otherwise (menus, single player, a host waiting for joiners with nothing
# else going on) every IDLE_SLEEP: 400 idle wake-ups a second cost 1.5-2 %
# of a core for nothing. select() is no help: on Windows it idles ~15.5 ms
# with a 2 ms timeout, and out.log has no handle to wake on anyway.
BUSY_SLEEP = 0.002
IDLE_SLEEP = 0.02
ACTIVE_HOLD = 0.25
# A guest whose game has gone says !bye to its host and waits at most this
# long for it to be acknowledged before coopnet ends.
BYE_DRAIN = 2.0
# How often coopnet looks whether the game has ended (a handle wait, no
# subprocess). Every 3 s with the alive file, coopnet and with it the game in
# Steam's list ran on for seconds after the game had closed (user 2026-12-08).
GAME_CHECK = 0.5
ACCEPTED_FILE = (saves.CLIENT + ".sav").encode()
# The host's mod pack (modpack.py), taken only after the player said yes.
MOD_FILE = modpack.STAGE.encode()
# CoopSync itself, from a host of another build (hostupdate.py), also only after a yes.
SELF_FILE = hostupdate.STAGE.encode()
# Files that are no world: the game hears of them under a kind of their own,
# and a world for the same player does not replace them.
PACKS = (modpack.STAGE, hostupdate.STAGE)
# Steam session states that lost what the session held: ClosedByPeer and
# ProblemDetectedLocally. None (0) and Connecting/FindingRoute (1, 2) lose
# nothing; resending on them only doubled what was in flight.
LOST_STATES = (4, 5)
DISK_FULL = (112, 39)   # Windows: ERROR_DISK_FULL, ERROR_HANDLE_DISK_FULL


def game_lines(data):
    """The game's lines out of what it wrote: cut at the line feed and nowhere
    else. bytes.splitlines also cuts at a lone carriage return (and five more
    bytes), and a field a guest sent that the host's mod sends on (a swarm
    creature's, swarms.lua) came out as a line of its own: "\rsave|0|delete|
    <world>" inside it ran as the host's own command, and "\rsteam|0" ended
    coopnet (found by reading, tried in memory, 2026-12-15)."""
    return [line for line in data.split(b"\n") if line]


def disk_full(e):
    return getattr(e, "winerror", None) in DISK_FULL or e.errno == errno.ENOSPC


GAME_EXE = "VoyageSteam-Win64-Shipping.exe"


def game_running():
    import subprocess
    out = subprocess.run(["tasklist", "/FI", f"IMAGENAME eq {GAME_EXE}", "/NH"], capture_output=True, encoding="mbcs", errors="replace",
                         text=True, creationflags=0x08000000).stdout  # CREATE_NO_WINDOW
    return GAME_EXE[:25].lower() in out.lower()  # tasklist cuts names at 25 characters


def process_alive(pid):
    import ctypes
    k = ctypes.windll.kernel32
    h = k.OpenProcess(0x1000, False, pid)  # PROCESS_QUERY_LIMITED_INFORMATION
    if not h:
        return False
    code = ctypes.c_ulong()
    k.GetExitCodeProcess(h, ctypes.byref(code))
    k.CloseHandle(h)
    return code.value == 259  # STILL_ACTIVE


def game_pid():
    """The running game's process id (tasklist), or None."""
    import subprocess
    out = subprocess.run(["tasklist", "/FI", f"IMAGENAME eq {GAME_EXE}", "/NH", "/FO", "CSV"], capture_output=True,
                         encoding="mbcs", errors="replace", text=True, creationflags=0x08000000).stdout
    fields = [line.split('","') for line in out.splitlines() if GAME_EXE.lower() in line.lower()]
    return int(fields[0][1]) if fields else None


def open_game(pid=None):
    """Handle to the game, kept open so its exit code can be read after it ends."""
    import ctypes
    if pid is None:
        pid = game_pid()
        if pid is None:
            return None
    k = ctypes.windll.kernel32
    k.OpenProcess.restype = ctypes.c_void_p
    # PROCESS_QUERY_LIMITED_INFORMATION, with SYNCHRONIZE for game_ended;
    # without it if that is refused (game_ended then reads the exit code).
    return k.OpenProcess(0x1000 | 0x00100000, False, pid) or k.OpenProcess(0x1000, False, pid) or None


def own_game(args, game, watched, name):
    """(handle, pid) of the game to watch, once the shared memory has told
    which process it is. tasklist names the first game it finds: with two on
    one PC the guest's coopnet watched the host's game, and neither ended nor
    exchanged the files when its own had closed (test, 2026-12-19)."""
    pid = ring.game_pid(name) if args.watchgame else None
    if pid is None or pid == watched:
        return game, watched
    own = open_game(pid)
    if not own:
        return game, watched
    if game:
        import ctypes
        ctypes.windll.kernel32.CloseHandle(ctypes.c_void_p(game))
    return own, pid


def game_ended(handle):
    """True when the process of the handle has ended, False while it runs,
    None when the handle cannot tell (a call failed)."""
    import ctypes
    k = ctypes.windll.kernel32
    h = ctypes.c_void_p(handle)
    r = k.WaitForSingleObject(h, 0) & 0xFFFFFFFF
    if r == 0:              # WAIT_OBJECT_0: signalled, it has ended
        return True
    if r == 0x102:          # WAIT_TIMEOUT
        return False
    # WAIT_FAILED (no SYNCHRONIZE): the exit code, if the call works. A
    # process that returned 259 (STILL_ACTIVE) itself counts as running.
    code = ctypes.c_ulong()
    if not k.GetExitCodeProcess(h, ctypes.byref(code)):
        return None
    return code.value != 259


def game_gone(args, game):
    """Whether coopnet should end: the --gamepid process has ended, or with
    --watchgame the game found at the start (its handle). tasklist, a
    subprocess that held the loop up 75-130 ms, only when there is no handle
    or it cannot tell."""
    if args.gamepid and not process_alive(args.gamepid):
        return True
    if not args.watchgame:
        return False
    ended = game_ended(game) if game else None
    if ended is None:
        return not game_running()
    return ended


def game_exit_code(handle):
    """The game's exit code, and its handle is closed: it is read once, at the end."""
    import ctypes
    code = ctypes.c_ulong()
    ok = ctypes.windll.kernel32.GetExitCodeProcess(ctypes.c_void_p(handle), ctypes.byref(code))
    ctypes.windll.kernel32.CloseHandle(ctypes.c_void_p(handle))
    if not ok or code.value == 259:
        return None
    return code.value


def left_mouse_down():
    import ctypes
    # Bit 0 = pressed since the last call: catches clicks shorter than one poll
    # (remote desktop tools send down and up together).
    return bool(ctypes.windll.user32.GetAsyncKeyState(0x01) & 0x8001)


class UdpLink(rudp.DatagramLink):
    """Test bench link: every game on one machine, told apart by port. The
    host is the game the others point --peer at. Friend-list traffic (channel
    1 on Steam) travels as lines starting with q|, addressed udp:<port>."""

    def __init__(self, listen, peer=None):
        super().__init__()
        host, port = peer.rsplit(":", 1) if peer else ("127.0.0.1", "0")
        self.q_host = socket.gethostbyname(host)
        self.default_peer = (self.q_host, int(port)) if peer else None
        self.my_id = f"udp:{listen}"
        self.q = []
        self.sock = self.open_socket(listen)

    def addr_id(self, addr):
        return f"udp:{addr[1]}"

    def hello_lines(self):
        return [f"steam|0|me|{self.my_id}|".encode()]

    def send_q(self, to_id, data):
        try:
            port = int(str(to_id).split(":", 1)[1])
        except (IndexError, ValueError):
            return
        self._wire(b"q|" + data, (self.q_host, port))

    def _raw(self, pkt, addr):
        if pkt.startswith(b"q|"):
            self.q.append((f"udp:{addr[1]}", pkt[2:]))
            return True
        return False

    def receive_q(self):
        # Friend-list lines arrive on the game socket: read it even when the
        # session is on another link (LAN) or idle.
        q, self.q = self.q, []
        return q


class NoSteamLink:
    """Stands in for Steam when it cannot start (no Steam client, a game copy
    without it): coopnet keeps running for LAN play, saves and bug reports
    instead of exiting. The mod is told with steam|0|nosteam and offers LAN only."""

    def __init__(self, reason):
        self.reason = str(reason).replace("|", "/").replace("\n", " ")
        self.my_id = ""

    def hello_lines(self):
        return [b"steam|0|me||", f"steam|0|nosteam|{self.reason}".encode("utf-8")]

    def send(self, data, reliable=True):
        pass

    def send_q(self, to_id, data):
        pass

    def receive(self):
        return []

    def receive_q(self):
        return []

    def tick(self):
        pass


class Outgoing:
    """One file being sent to one player; chunks are resent until acked.

    Kept in O(1) per step: first sends go by a counter, resends wait in a
    deque in the order they were sent, acks are a byte per chunk. Walking
    every chunk each loop cost over a millisecond with several joiners."""

    def __init__(self, src, name, addr, slot, now=None):
        self.src = src                          # transfer.Chunks, shared by all targets
        self.name, self.addr, self.slot = name, addr, slot
        self.tid, self.n = src.tid, src.n
        self.next = 0                           # first chunk never sent
        self.resend = collections.deque()       # (sent_at, i), oldest first
        self.acked = bytearray(self.n)
        self.left = self.n
        self.started = time.monotonic() if now is None else now
        self.refused = self.resent = self.requeued = 0
        self.told_refused = False
        self.link_down = False

    def peek(self, now):
        """The chunk to send next, or None: a resend when its ack is late,
        else the next new one."""
        q = self.resend
        while q and self.acked[q[0][1]]:
            q.popleft()
        if q and now - q[0][0] >= RESEND_AFTER:
            return q[0][1]
        return self.next if self.next < self.n else None

    def sent(self, i, now):
        if i == self.next:
            self.next += 1
        else:
            self.resend.popleft()
            self.resent += 1
        self.resend.append((now, i))

    def requeue(self):
        """Every chunk in flight is due again at once (the link lost them)."""
        self.resend = collections.deque((-RESEND_AFTER, i) for _, i in self.resend if not self.acked[i])
        self.requeued += 1

    def ack(self, i):
        if 0 <= i < self.n and not self.acked[i]:
            self.acked[i] = 1
            self.left -= 1

    def done(self):
        return self.left == 0


class Bridge:
    def __init__(self, io_dir, link, savedir, lan=None):
        self.bad_lines = 0
        self.link = link
        # Game traffic goes over Steam (or the bench's UDP) unless the mod
        # hosts or joins on the LAN; friend-list traffic always uses link.
        self.lan = lan
        self.game = link
        self.session = session.Session()
        self.session.on_file = self.file_packet
        self.io_dir = io_dir
        self.in_index, self.in_bytes, self.in_file = 0, 0, None
        self.in_path = self.in_name(0)
        open(self.in_path, "wb").close()
        self.clear_rotated()
        self.out_file = None
        self.out_pending = None     # the out file net.lua said it moved on to
        self.open_out()
        # The shared memory (ring.py): open, read (the mod writes to it) and
        # written (coopnet writes to it), each on its own.
        self.ring = None
        self.ring_in = self.ring_out = False
        self.ring_wait = collections.deque()
        self.ring_wait_bytes = 0
        self.ring_rest = b""
        self.ring_try_at = self.ring_check_at = 0.0
        self.ring_dropped = 0
        self.try_ring(time.monotonic())
        self.last_activity = float("-inf")
        self.rx = transfer.Receiver(savedir)
        # io_dir is ue4ss/Mods/CoopSync/io/<name>: Mods is three levels up from it.
        self.mods_dir = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(io_dir))))
        self.mod_stage = os.path.join(self.mods_dir, modpack.DOWNLOAD)
        self.rx_mods = None            # made by modpack|want, after the click
        self.mod_received = None
        os.makedirs(savedir, exist_ok=True)
        self.saves = saves.Saves(savedir)
        self.guarding = False
        self.guard_ending = False   # guard off not done yet (a file held open)
        self.last_guard = 0.0
        self.outgoing = []
        self.file_rate = FILE_RATE
        self.file_tokens = float(FILE_BURST)
        self.file_tokens_at = time.monotonic()
        self.file_rr = 0
        self.file_cap = None        # adaptive cap in bytes/s, None: none
        self.file_cuts = 0          # times the cap came in or went down
        self.file_full_at = float("-inf")
        self.file_step_at = 0.0
        self.file_meter = 0         # chunk bytes since file_meter_at
        self.file_meter_at = 0.0
        self.file_measured = 0.0    # bytes/s the files went at, last step
        self.file_lua = []
        self.reported = {}
        self.sent = self.received = 0
        # The mod's menu buttons swallow clicks before the game sees them, so
        # the mouse button is read here and the mod pairs it with hover.
        self.mouse_down = left_mouse_down
        self.mouse_was = False
        self.social = social.Social()
        self.social.full_fn = self.session.is_full_for
        self.social.friend_fn = lambda sid: bool(getattr(self.link, "is_friend", lambda _: False)(sid))
        self.updater = None
        self.hostupdate = hostupdate.HostUpdate(None, io_dir)   # main() gives it the mod folder
        kinds = {"SteamLink": "steam", "LanLink": "lan", "UdpLink": "udp", "NoSteamLink": "none"}
        self.reporter = report.Sender(report.load_webhook(), report.Paths(io_dir, os.environ.get("LOCALAPPDATA", "")), time.time(),
                                      transport=lambda: kinds.get(type(self.game).__name__, type(self.game).__name__))
        # Development: report_dir.txt names a folder for the bug reports. This
        # game's own go there, and as host it tells its guests (!caps), whose
        # reports then come here as files (file_packet) instead of to Discord.
        self.reporter.local_dir = report.load_local_dir(self.reporter.paths.mod_dir)
        if self.reporter.local_dir:
            self.session.own_caps = session.CAPS + (session.REPORT_CAP,)
            log.info(f"bug reports are kept in {self.reporter.local_dir}")
        s = self.session
        self.reporter.to_host = lambda: (s.role == "guest" and s.host_addr is not None
                                         and session.REPORT_CAP in s.host_caps)
        self.rx_reports = {}        # host: addr -> transfer.Receiver of that guest's reports
        # What the game was last told: can a report go anywhere (report|0|enabled
        # or disabled)? A guest without a webhook can still hand its reports to
        # a host that keeps them, but learns that only from the host's !caps
        # after joining; told once at the start, its send button stayed off.
        # The start itself is told by main() (pending or disabled).
        self.report_on = self.reporter.enabled()

    def in_name(self, index):
        return os.path.join(self.io_dir, "in.log" if index == 0 else f"in.{index}.log")

    def out_name(self, index):
        return os.path.join(self.io_dir, "out.log" if index == 0 else f"out.{index}.log")

    def open_out(self):
        """At the start: the out file net.lua writes now (out.cur), read from
        its end, so nothing a mod wrote before this coopnet is sent (as when
        out.log was emptied here). Not emptied: the mod may move on to a new
        file (rotate) at any time, and a file emptied under it lost lines.
        The others are leftovers and removed."""
        index = 0
        try:
            with open(os.path.join(self.io_dir, "out.cur")) as f:
                index = int(f.read().strip() or 0)
        except (OSError, ValueError):
            index = 0
        self.out_index, self.out_path = index, self.out_name(index)
        with open(self.out_path, "ab") as f:
            self.out_offset = f.seek(0, os.SEEK_END)
        for f in os.listdir(self.io_dir):
            if f.startswith("out.") and f.endswith(".log") and os.path.join(self.io_dir, f) != self.out_path:
                try:
                    os.remove(os.path.join(self.io_dir, f))
                except OSError:
                    pass    # still held by a mod: it moves on by rotate or out.cur

    def clear_rotated(self):
        """A fresh start writes in.log again. A mod still reading a rotated
        file of the last coopnet is sent back to in.log; files nobody holds
        are removed."""
        # Never removed here: a mod that starts before this coopnet may already
        # be on its way to a rotated file named in in.cur (it opens the file
        # later), and a removed one left it reading nothing. Each is cut down
        # to the way back; the mod removes it when it follows that line.
        for f in os.listdir(self.io_dir):
            if f.startswith("in.") and f.endswith(".log") and f != "in.log":
                try:
                    with open(os.path.join(self.io_dir, f), "wb") as h:
                        h.write(b"rotate|0|0\n")
                except OSError:
                    pass
        self.note_index()

    def note_index(self):
        # For a mod that starts (hot reload) while a rotated file is current.
        try:
            with open(os.path.join(self.io_dir, "in.cur"), "w") as f:
                f.write(str(self.in_index))
        except OSError:
            pass

    def try_ring(self, now):
        """Opens the mod's shared memory once the mod has named it, and goes
        over to it: coopnet's lines go there after the marker in in.log; the
        mod's come from there after its marker in out.log, or at once when it
        writes there already (this coopnet started after the game had)."""
        if self.ring is not None:
            if now < self.ring_check_at:
                return
            self.ring_check_at = now + RING_CHECK
            if ring.read_name(self.io_dir) == self.ring.name:
                return
            log.info(f"the game's shared memory changed, leaving {self.ring.name}")
            self.leave_ring()
        if now < self.ring_try_at:
            return
        self.ring_try_at = now + RING_TRY
        name = ring.read_name(self.io_dir)
        if name is None:
            return
        try:
            shared = ring.Shared(name)
        except OSError:
            return
        if not shared.ready:
            shared.close()
            return
        self.ring, self.ring_check_at = shared, now + RING_CHECK
        # What a coopnet before this one left unread is old.
        shared.to_peer.skip()
        self.ring_in = bool(shared.word(ring.W_GAME_WRITES))
        shared.set_word(ring.W_PEER_READS, 1)
        self.to_lua([ring.MARKER])
        self.ring_out = True
        shared.set_word(ring.W_PEER_WRITES, 1)
        log.info(f"shared memory {name}: coopnet writes there, reads there {'now' if self.ring_in else 'after the mod says'}")

    def leave_ring(self):
        if self.ring is None:
            return
        self.ring.close()
        self.ring, self.ring_in, self.ring_out, self.ring_rest = None, False, False, b""
        self.ring_wait.clear()
        self.ring_wait_bytes = 0

    def flush_ring(self):
        """Lines that waited for room in the ring, oldest first."""
        while self.ring_wait and self.ring.to_game.write(self.ring_wait[0]):
            self.ring_wait_bytes -= len(self.ring_wait.popleft())

    def sleep(self, seconds):
        """The loop's pause; with the shared memory it ends as soon as the game wrote."""
        if self.ring is not None:
            self.ring.wait(seconds * 1000)
        else:
            time.sleep(seconds)

    def to_lua(self, lines):
        if not lines:
            return
        data = b"".join(line + b"\n" for line in lines)
        if self.ring_out:
            for piece in ring.split_lines(data, RING_PIECE):
                self.ring_wait.append(piece)
                self.ring_wait_bytes += len(piece)
            while self.ring_wait_bytes > RING_WAIT_MAX:
                self.ring_wait_bytes -= len(self.ring_wait.popleft())
                self.ring_dropped += 1
                if self.ring_dropped == 1 or self.ring_dropped % 100 == 0:
                    log.warn(f"the game reads nothing: {self.ring_dropped} pieces of lines dropped")
            self.flush_ring()
            return
        if self.in_file is None:
            self.in_file = open(self.in_path, "ab")
        self.in_file.write(data)
        self.in_bytes += len(data)
        if self.in_bytes < ROTATE_BYTES:
            self.in_file.flush()
            return
        # With eight players in.log grew by hundreds of MB an hour: past
        # ROTATE_BYTES the mod is sent on to a new file and removes the old.
        nxt = self.in_index + 1
        open(self.in_name(nxt), "wb").close()
        self.in_file.write(b"rotate|0|%d\n" % nxt)
        self.in_file.close()
        self.in_index, self.in_path, self.in_bytes, self.in_file = nxt, self.in_name(nxt), 0, None
        self.note_index()

    def read_lua(self):
        # The size comes from an open handle: os.path.getsize reads the
        # directory entry, which Windows updates late while the game holds the
        # file open, and messages waited up to 2 s.
        if self.ring_in:
            data = self.ring_rest + self.ring.to_peer.read()
            end = data.rfind(b"\n") + 1
            self.ring_rest = data[end:]
            return game_lines(data[:end])
        if self.out_pending is not None and not self.switch_out():
            return []
        if self.out_file is None:
            self.out_file = open(self.out_path, "rb")
        f = self.out_file
        size = f.seek(0, os.SEEK_END)
        if size < self.out_offset:
            self.out_offset = 0
        if size <= self.out_offset:
            return []
        f.seek(self.out_offset)
        data = f.read(size - self.out_offset)
        end = data.rfind(b"\n") + 1
        self.out_offset += end
        lines = game_lines(data[:end])
        # net.lua moves on to out.<n>.log past ROTATE_BYTES (as in.log does
        # here): its last line in the old file says which. Only coopnet's
        # own form counts (sequence 0, no @ prefix): no game line looks so.
        for i, line in enumerate(lines):
            if line.startswith(b"rotate|0|") and line[9:].isdigit():
                self.out_pending = int(line[9:])
                self.switch_out()
                return lines[:i]
            # The mod's last line in the file: the rest comes from the ring.
            if line == ring.MARKER and self.ring is not None:
                self.ring_in = True
                self.out_file.close()
                self.out_file = None
                log.info("the mod writes to the shared memory now")
                return lines[:i]
        return lines

    def switch_out(self):
        """On to the out file net.lua named; False while it is not there yet."""
        path = self.out_name(self.out_pending)
        try:
            new = open(path, "rb")
        except FileNotFoundError:
            return False
        if self.out_file is not None:
            self.out_file.close()
        old, self.out_file = self.out_path, new
        if old != path:
            try:
                os.remove(old)
            except OSError:
                pass
        self.out_index, self.out_path, self.out_offset, self.out_pending = self.out_pending, path, 0, None
        return True

    def _drop_old_transfer(self, was):
        """A host or join that started another session without a leave first:
        a world half received in the old one never finishes, and its pending
        entry kept busy() true and check_guard's retry waiting. A repeated
        command for the same session (the mod repeats join while it joins)
        keeps the transfer on its way."""
        s = self.session
        if (s.role, s.link, s.host_addr) != was:
            self.rx.clear()

    def control(self, args):
        """steam|<seq>|<cmd>|... from Lua; returns lines for Lua."""
        if not args:
            return []
        link, cmd = self.link, args[0]
        s = self.session
        was = (s.role, s.link, s.host_addr)
        if cmd == "lanhost" and self.lan:
            world, name, version, most = (args[1:5] + ["", "", "", ""])[:4]
            try:
                self.lan.host(world, name, version)
            except OSError as e:
                return [f"steam|0|error|LAN: {str(e).replace('|', '/')}"]
            self.game = self.lan
            self.session.version = version
            self.session.host(self.lan, most if most.isdigit() else session.MAX_PLAYERS)
            self._drop_old_transfer(was)
            return []
        if isinstance(link, NoSteamLink) and self.game is not self.lan and (
                cmd == "host" or (cmd == "join" and len(args) > 1 and not args[1].startswith("lan:"))):
            # Without Steam only the LAN carries a session: the mod hosts on
            # the LAN then (lobby.lua), and its repeated host command finds
            # nothing to do until the LAN host runs.
            if cmd == "host":
                return []
            return [f"steam|0|joinfail|{args[1]}", f"steam|0|error|{cmd} requires Steam"]
        if cmd == "host":
            # Repeated by the mod while it hosts (coopnet may have started
            # late): hosting on the LAN stays on the LAN.
            most = args[1] if len(args) > 1 and args[1].isdigit() else session.MAX_PLAYERS
            if len(args) > 2:
                self.session.version = args[2]
            if self.session.role != "host":
                self.game = link
            self.session.host(self.game, most)
            self._drop_old_transfer(was)
            return []
        if cmd == "join" and len(args) > 1 and args[1].startswith("lan:") and self.lan:
            try:
                addr = self.lan.join(args[1][4:])
            except OSError as e:
                return [f"steam|0|joinfail|{args[1]}", f"steam|0|error|LAN: {str(e).replace('|', '/')}"]
            if addr:
                self.game = self.lan
                self.session.join(self.lan, addr)
                self._drop_old_transfer(was)
            return []
        if cmd == "join" and len(args) > 1:
            # Steam id, or "udp" on the bench (the host is the --peer).
            if isinstance(link, UdpLink):
                addr = link.default_peer
            else:
                try:
                    addr = int(args[1])
                except ValueError:
                    addr = None
            if addr is None:
                return [f"steam|0|joinfail|{args[1]}"]
            if self.game is self.lan:
                self.session.leave()
                self.lan.leave()
                self.game = link
            self.session.join(link, addr)
            self._drop_old_transfer(was)
            return []
        if cmd == "kick":
            # Host: steam|<seq>|kick|<slot> (a host setting or the Kick in the
            # pause menu's player list). The game hears peerleft|<slot>|kicked.
            slot = args[1] if len(args) > 1 else ""
            if not self.session.kick(slot):
                log.info(f"no player {slot} to kick")
            return []
        if cmd == "leave":
            self.session.leave()
            if self.lan:
                self.lan.leave()
            self.game = link
            self.outgoing = []
            self.rx.clear()
            # A pack accepted for this session is not taken in the next one.
            if self.rx_mods is not None:
                self.rx_mods.clear()
            self.rx_mods = self.mod_received = None
            self.hostupdate.left()
            return []
        if cmd in ("approved", "state", "ask", "qsend"):
            packets, lines = self.social.command(args)
            for to_id, data in packets:
                link.send_q(to_id, data)
            return lines
        if cmd == "whoami":
            return [l.decode("utf-8") for l in link.hello_lines()]
        if cmd == "resolve":
            text = args[1] if len(args) > 1 else ""
            return [f"steam|0|resolved|{social.parse_id(text) or ''}|{text}"]
        if cmd == "clipid":
            import clip
            clip.write(link.my_id)
            return [f"steam|0|clippedid|{link.my_id}"]
        if cmd == "presence":
            if hasattr(link, "presence"):
                link.presence(args[1] if len(args) > 1 else "", args[2] if len(args) > 2 else "")
            return []
        if cmd == "name":
            name = link.name(args[1]) if hasattr(link, "name") else ""
            return [f"steam|0|name|{args[1]}|{(name or '').replace('|', '/')}"]
        if cmd in ("clip", "readclip"):
            import clip
            import steam
            if cmd == "clip":
                code = steam.encode_code(link.me) if hasattr(link, "me") else ""
                clip.write(code)
                return [f"steam|0|clipped|{code}"]
            sid = steam.decode_code(clip.read())
            return [f"steam|0|clipcode|{sid}"] if sid else ["steam|0|clipbad"]
        if not hasattr(link, "friends"):
            return [f"steam|0|error|{cmd} requires Steam"]
        if cmd == "friends":
            return [f"steam|0|friend|{fid}|{name.replace('|', '/')}" for fid, name in link.friends()] + ["steam|0|friendsdone"]
        if cmd == "modfriends":
            # The online Steam friends (sfriend lines), each asked whether the
            # mod runs there (mod? -> modfriend, social.py).
            online = link.friends()
            packets, _ = self.social.command(["probe", ",".join(str(fid) for fid, _ in online)])
            for to_id, data in packets:
                link.send_q(to_id, data)
            return [f"steam|0|sfriend|{fid}|{name.replace('|', '/')}" for fid, name in online] + ["steam|0|sfrienddone"]
        if cmd == "invite":
            ok = link.invite(int(args[1]), f"-coopJoin={link.me}")
            return [f"steam|0|invited|{args[1]}|{1 if ok else 0}"]
        if cmd == "status":
            out = []
            for sid in filter(None, args[1].split(",")):
                name, online = link.status(int(sid))
                out.append(f"steam|0|status|{sid}|{name.replace('|', '/')}|{1 if online else 0}")
            return out
        return [f"steam|0|error|unknown command {cmd}"]

    def save_command(self, args):
        if not args:
            return []
        cmd = args[0]
        if cmd == "list":
            return [f"save|0|world|{n}|{int(t)}" for n, t in self.saves.worlds()] + ["save|0|listdone"]
        if cmd == "splist":
            return [f"save|0|sp|{n}|{int(t)}" for n, t in self.saves.sp_slots()] + ["save|0|spdone"]
        if cmd == "import":
            try:
                target = args[2] if len(args) > 2 and args[2] else None
                return [f"save|0|imported|{self.saves.import_slot(int(args[1]), target)}"]
            except (OSError, ValueError) as e:
                return [f"save|0|error|{e}"]
        if cmd == "delete":
            try:
                self.saves.delete(args[1])
                return [f"save|0|deleted|{args[1]}"]
            except (OSError, ValueError) as e:
                return [f"save|0|error|{e}"]
        if cmd == "prune":
            try:
                return [f"save|0|pruned|{n}" for n in self.saves.prune_autosaves(int(args[1]))]
            except (OSError, ValueError) as e:
                return [f"save|0|error|{e}"]
        if cmd == "rename":
            try:
                self.saves.rename(args[1], args[2])
                return [f"save|0|renamed|{args[1]}|{args[2].strip()}"]
            except (OSError, ValueError) as e:
                return [f"save|0|error|{e}"]
        if cmd == "guard":
            self.guarding = args[1] == "on"
            if self.guarding:
                self.guard_ending = False
                try:
                    self.saves.guard_on()
                except OSError as e:
                    self.guarding = False
                    log.error(f"the guard could not be turned on: {e}")
                    return [f"save|0|guardfail|{'disk' if disk_full(e) else 'other'}|{str(e).replace('|', '/')}"]
            else:
                self.end_guard()
            return [f"save|0|guard|{args[1]}"]
        return [f"save|0|error|unknown command {cmd}"]

    def end_guard(self):
        """The singleplayer files back one last time and the worlds out of
        SaveGames. A file held open (a virus scanner, a cloud client) leaves
        guard_ending set: check_guard tries again while no session runs,
        and guard on drops it."""
        try:
            self.saves.guard_check()
            self.saves.guard_off()
        except OSError as e:
            self.guard_ending = True
            log.error(f"the guard could not be turned off, trying again: {e}")
            return
        self.guard_ending = False

    def check_guard(self, now, lua_lines):
        if now - self.last_guard < GUARD_EVERY:
            return
        if self.guard_ending:
            # Not in a session or while a file arrives: it would move a
            # guest's new client copy out of Coop (guard on drops it too).
            s = self.session
            if s.role is None and not self.rx.pending and not self.guarding:
                self.last_guard = now
                self.end_guard()
            return
        if not self.guarding:
            return
        self.last_guard = now
        try:
            touched = self.saves.guard_check()
        except OSError as e:
            # The game may still be writing; the next check gets it.
            log.info(f"guard waiting: {e}")
            return
        if touched:
            log.info(f"the guard restored {touched}")
            lua_lines.append(f"save|0|guarded|{len(touched)}".encode())

    def mod_command(self, args, dest=b"*"):
        """modpack|<cmd>|... from Lua; a guest says modpack|want first. The
        host packs for one guest at a time: `@<slot>|modpack|<seq>|pack|...`,
        and its answers name that slot, so several guests can ask at once."""
        cmd = args[0] if args else ""
        if cmd == "manifest":
            try:
                man = modpack.manifest(self.mods_dir)
            except OSError as e:
                return [f"modpack|0|error|{e}"]
            return [f"modpack|0|manifest|{modpack.encode(man)}"]
        if cmd == "want":
            # Only from here on may a pack arrive; before this it is dropped.
            self.rx_mods = transfer.Receiver(self.mod_stage)
            log.info("mod pack accepted")
            return ["modpack|0|wanted"]
        if cmd == "pack":
            slot = dest.decode("ascii", "replace")
            p = self.session.by_slot(int(slot)) if self.session.role == "host" and slot.isdigit() else None
            if p is None:
                return [f"modpack|0|packerror|{slot}|player {slot} is not here"]
            names = [n for n in (args[1] if len(args) > 1 else "").split(",") if n]
            try:
                path, total = modpack.pack(self.mods_dir, names, self.mod_stage)
                lines = transfer.chunks(path, modpack.STAGE)
                digest = modpack.sha256_file(path)[:16]
            except (OSError, ValueError) as e:
                return [f"modpack|0|packerror|{p.slot}|{str(e).replace('|', '/')}"]
            # The chunks are read into memory: the next guest's pack may
            # reuse the file. A world going to the same player is not touched.
            self.outgoing = [o for o in self.outgoing if not (o.addr == p.addr and o.name == modpack.STAGE)]
            self.outgoing.append(Outgoing(lines, modpack.STAGE, p.addr, p.slot, time.monotonic()))
            log.info(f"sending mod pack {total} bytes to player {p.slot}")
            return [f"modpack|0|packed|{digest}|{total}|{p.slot}"]
        if cmd == "install":
            if not self.mod_received:
                return ["modpack|0|error|no pack received"]
            try:
                names, backup = modpack.install(self.mods_dir, self.mod_received,
                                                expect=args[1] if len(args) > 1 else None)
            except (OSError, ValueError, zipfile.BadZipFile) as e:
                self.mod_received, self.rx_mods = None, None
                return [f"modpack|0|error|{e}"]
            self.mod_received, self.rx_mods = None, None
            log.info(f"installed mods {names} (backup: {backup})")
            return [f"modpack|0|installed|{len(names)}|{','.join(names)}"]
        return [f"modpack|0|error|unknown command {cmd}"]

    def from_lua(self, line):
        # out.log carries bytes, not text: names and world names come from
        # other machines (or a file edited in an ANSI editor) and need not be
        # UTF-8. A bad byte becomes U+FFFD; a strict decode ended coopnet.
        if line.startswith(b"update|"):
            if self.updater:
                self.updater.command(line.decode("utf-8", "replace").split("|")[2:])
            return
        if line.startswith(b"report|"):
            self.reporter.command(line.decode("utf-8", "replace").split("|")[2:])
            return
        if line.startswith(b"save|"):
            self.to_lua([r.encode("utf-8") for r in self.save_command(line.decode("utf-8", "replace").split("|")[2:])])
            return
        if line.startswith(b"steam|"):
            reply = self.control(line.decode("utf-8", "replace").split("|")[2:])
            if reply:
                self.to_lua([r.encode("utf-8") for r in reply])
            return
        dest, body = b"*", line
        if line[:1] == b"@":
            head, sep, rest = line.partition(b"|")
            if sep:
                dest, body = head[1:], rest
        if body.startswith(b"modpack|"):
            reply = self.mod_command(body.decode("utf-8", "replace").split("|")[2:], dest)
            if reply:
                self.to_lua([r.encode("utf-8") for r in reply])
            return
        if body.startswith(b"selfupd|"):
            slot = int(dest) if dest.isdigit() and self.session.role == "host" else None
            self.hostupdate.command(body.decode("utf-8", "replace").split("|")[2:], slot)
            return
        if body.startswith(b"sendfile|"):
            self.send_file(dest, body)
            return
        self.session.from_lua(line)
        self.sent += 1

    def send_file(self, dest, body):
        """`sendfile|<seq>|<file>|<name>`: the save <file> of the Coop folder
        to every guest, or with `@<n>|` in front to player n. Only the host
        sends files (the world, to a guest that joins). The mod names no
        path: its LOCALAPPDATA is in the ANSI code page, not UTF-8."""
        if self.session.role != "host":
            self.to_lua([b"fileerror|0|not hosting"])
            return
        if dest == b"*":
            targets = [(p.addr, p.slot) for p in self.session.peers.values()]
        else:
            p = self.session.by_slot(int(dest)) if dest.isdigit() else None
            targets = [(p.addr, p.slot)] if p else []
        if not targets:
            self.to_lua([f"fileerror|0|player {dest.decode()} is not here|{dest.decode()}".encode("utf-8")])
            return
        try:
            _, _, file, name = body.decode("utf-8").split("|", 3)
            path = os.path.join(self.saves.coop, os.path.basename(file))
            lines = transfer.chunks(path, name)
        except (OSError, ValueError) as e:
            self.to_lua([f"fileerror|0|{str(e).replace('|', '/')}|{dest.decode()}".encode("utf-8")])
            return
        now = time.monotonic()
        for addr, slot in targets:
            self.outgoing = [o for o in self.outgoing if o.addr != addr or o.name in PACKS]
            self.outgoing.append(Outgoing(lines, name, addr, slot, now))
        log.info(f"sending {path} as {name} to {[s for _, s in targets]}")

    def send_self(self, now, lua_lines):
        """Host: this copy of CoopSync to the guests that asked for it, once
        it is packed (hostupdate.py)."""
        for slot, src in self.hostupdate.take_ready():
            p = self.session.by_slot(slot) if self.session.role == "host" else None
            if p is None:
                continue
            self.outgoing = [o for o in self.outgoing if not (o.addr == p.addr and o.name == hostupdate.STAGE)]
            self.outgoing.append(Outgoing(src, hostupdate.STAGE, p.addr, p.slot, now))
            lua_lines.append(f"selfupd|0|sending|{p.slot}|{src.size}".encode("utf-8"))

    def send_reports(self):
        """A guest's bug reports to its host, which keeps them (report.py)."""
        for name, data in self.reporter.take_files():
            s = self.session
            if s.role != "guest" or s.host_addr is None:
                log.warn(f"{name} not sent: no host any more")
                continue
            self.outgoing.append(Outgoing(transfer.Chunks(None, name, data), name, s.host_addr, session.HOST_SLOT,
                                          time.monotonic()))

    def report_packet(self, addr, pkt, parsed):
        """A chunk of a guest's bug report at a host that keeps them."""
        tid, i, n = parsed
        slot = self.session.slot_of(addr)
        if slot is None or n > REPORT_MAX_CHUNKS:
            return
        self.session.send_control(addr, f"fileack|{tid}|{i}".encode())
        rx = self.rx_reports.get(addr)
        if rx is None:
            rx = self.rx_reports[addr] = transfer.Receiver(self.reporter.local_dir)
        try:
            done = rx.feed(pkt)
        except (transfer.Failed, ValueError, KeyError, IndexError) as e:
            log.error(f"a bug report of player {slot} could not be kept: {e}")
            return
        if done:
            # Every game names its report by its role: several guests' reports
            # of one request get the slot in their name.
            base, ext = os.path.splitext(done)
            final = f"{base}-p{slot}{ext}"
            try:
                os.replace(done, final)
            except OSError:
                final = done
            log.info(f"bug report of player {slot} kept in {final}")

    def file_packet(self, addr, pkt):
        """A `file|` or `fileack|` line from a player of the session."""
        if pkt.startswith(b"file|") and self.session.role == "host":
            parsed = transfer.parse(pkt)
            fname = pkt.split(b"|", 6)[5] if parsed else b""
            if parsed and self.reporter.local_dir and report.FILE_RE.fullmatch(fname.decode("utf-8", "replace")):
                self.report_packet(addr, pkt, parsed)
            return
        if pkt.startswith(b"file|"):
            # Only a guest takes a file, only from its host, and only the
            # world copy or, after the player's yes (modpack|want), the mod
            # pack: with seven guests anyone could otherwise write over the
            # host's worlds by name.
            if self.session.role != "guest":
                return
            parsed = transfer.parse(pkt)
            if not parsed:
                return
            fname = pkt.split(b"|", 6)[5]
            is_mods = fname == MOD_FILE
            if fname != ACCEPTED_FILE and not is_mods and fname != SELF_FILE:
                return
            tid, i, n = parsed
            self.session.send_control(addr, f"fileack|{tid}|{i}".encode())
            if fname == SELF_FILE:
                self.file_progress(tid, self.hostupdate.take_chunk(pkt, parsed), "selfupd|0|progress")
                return
            if is_mods and self.rx_mods is None:
                # No yes from this player: acknowledged so the host stops
                # resending, and nothing is written.
                return
            rx = self.rx_mods if is_mods else self.rx
            try:
                done = rx.feed(pkt)
            except transfer.Failed as e:
                # Every chunk is acknowledged, so the host counts it as sent:
                # the game hears it here, or it waits for the world for ever.
                self.reported.pop(tid, None)
                reason = " ".join(str(e).replace("|", "/").split())[:80]
                if is_mods:
                    self.rx_mods = None
                    log.error(f"the mod pack could not be taken: {reason}")
                    self.file_lua.append(f"modpack|0|error|{reason}".encode("utf-8"))
                    return
                log.error(f"the world file could not be taken: {reason}")
                self.file_lua.append(f"fileerror|0|{reason}".encode("utf-8"))
                return
            except (ValueError, KeyError, IndexError) as e:
                log.warn(f"broken file chunk ignored: {e}")
                return
            if done and is_mods:
                self.reported.pop(tid, None)
                self.mod_received = done
                self.file_lua.append(f"modpack|0|received|{done}|{n}".encode("utf-8"))
                log.info(f"mod pack received in {done}")
                return
            if done:
                self.reported.pop(tid, None)
                self.file_lua.append(f"savefile|0|{done}".encode("utf-8"))
                log.info(f"received {done}")
                return
            self.file_progress(tid, rx.progress(tid), "modpack|0|progress" if is_mods else "fileprogress|0")
            return
        if pkt.startswith(b"fileack|"):
            try:
                _, tid, i = pkt.decode().split("|")
                i = int(i)
            except ValueError:
                return
            for o in self.outgoing:
                if o.tid == tid and o.addr == addr:
                    o.ack(i)

    def file_progress(self, tid, got, kind):
        """The game hears of a file coming in about twenty times."""
        if not got:
            self.reported.pop(tid, None)
            return
        step = max(1, got[1] // 20)
        if got[0] // step != self.reported.get(tid, -1):
            self.reported[tid] = got[0] // step
            self.file_lua.append(f"{kind}|{got[0]}|{got[1]}".encode())

    def link_lost(self, addr):
        """The link's session with addr broke (Steam SessionFailed): what it
        held for that player is gone, so the file's chunks in flight are
        sent again once the link is back (pump_files, once, whether the state
        or this callback saw it first), and the game hears linklost."""
        for o in self.outgoing:
            if o.addr == addr:
                o.link_down = True
        self.session.link_lost(addr)

    def _file_waits(self, addr):
        """No chunk to addr while the session has reliable lines for it that
        are not sent yet: they were sent before the file (worldname, welcome)
        and must arrive first, and while the gate is shut the game's lines
        go before the file's."""
        s = self.session
        return addr in s.congested or bool(s.held.get(addr)) or bool(s.outbox.get((addr, True)))

    def _uplink_full(self, status):
        """Whether the host's uplink is full: a player that gets no file has
        a queue on its link, or game lines held. Its own queue is each
        transfer's gate; another player's is the only sign of a shared
        uplink at its limit, whatever its size."""
        s = self.session
        sending = {o.addr for o in self.outgoing}
        for addr in s.peers:
            if addr in sending:
                continue
            if addr in s.congested or s.held.get(addr):
                return True
            st = status(addr) if status else None
            if st is not None and st.connected and st.queue_time >= FILE_QUEUE_TIME:
                return True
        return False

    def _adapt(self, now, status):
        """Once per FILE_ADAPT_STEP: the cap down while the uplink is full,
        up while it is free, gone after FILE_FREE_AFTER free."""
        full = self._uplink_full(status)
        if full:
            self.file_full_at = now
        if now - self.file_step_at < FILE_ADAPT_STEP:
            return
        took = now - self.file_meter_at
        if took > 0:
            self.file_measured = self.file_meter / took
        self.file_meter, self.file_meter_at, self.file_step_at = 0, now, now
        if full:
            base = self.file_measured if self.file_cap is None else min(self.file_cap, max(self.file_measured, FILE_RATE_MIN))
            cap = max(FILE_RATE_MIN, base / 2)
            if self.file_cap is None:
                log.info(f"uplink full, files capped at {cap / 1024:.0f} KB/s")
            self.file_cap = cap
            self.file_cuts += 1
        elif self.file_cap is not None:
            if now - self.file_full_at >= FILE_FREE_AFTER:
                self.file_cap = None
                log.info("uplink free again, files uncapped")
            else:
                self.file_cap *= 1.25

    def pump_files(self, now, lua_lines):
        for o in list(self.outgoing):
            if o.done():
                self.outgoing.remove(o)
                if o.name == modpack.STAGE:
                    lua_lines.append(f"modpack|0|sent|{o.slot}".encode("utf-8"))
                    continue
                if o.name == hostupdate.STAGE:
                    lua_lines.append(f"selfupd|0|sent|{o.slot}".encode("utf-8"))
                    continue
                if report.FILE_RE.fullmatch(o.name):
                    log.info(f"{o.name} is at the host")
                    continue
                lua_lines.append(f"filesent|0|{o.name}|{o.slot}".encode("utf-8"))
                took = max(0.001, now - o.started)
                log.info(f"{o.name} to player {o.slot} done in {took:.1f} s ({o.src.size / took / 1024:.0f} KB/s), "
                      f"refused {o.refused}, resent {o.resent}, requeued {o.requeued}, guests {len(self.session.peers)}, "
                      f"cuts for a full upstream {self.file_cuts}")
                continue
            if self.session.slot_of(o.addr) != o.slot:
                self.outgoing.remove(o)
                if o.name not in PACKS and not report.FILE_RE.fullmatch(o.name):
                    lua_lines.append(f"fileerror|0|player left|{o.slot}".encode("utf-8"))
        if not self.outgoing:
            return
        # Steam's numbers read now, not from the cache (fresh_status).
        status = getattr(self.game, "fresh_status", None) or getattr(self.game, "link_status", None)
        # The host's uplink also carries every player's game traffic: the
        # files are capped only once it is full (measured), and at most
        # file_rate if that is set.
        self._adapt(now, status)
        rates = [r for r in (self.file_rate or None, self.file_cap) if r]
        rate = min(rates) if rates else 0
        limited = rate > 0
        if limited:
            self.file_tokens = min(FILE_BURST, self.file_tokens + max(0.0, now - self.file_tokens_at) * rate)
        self.file_tokens_at = now
        # Round robin: the player first in line changes every loop.
        n = len(self.outgoing)
        self.file_rr = (self.file_rr + 1) % n
        order = self.outgoing[self.file_rr:] + self.outgoing[:self.file_rr]
        budget = CHUNKS_PER_LOOP
        active = []
        for o in order:
            st = status(o.addr) if status else None
            if st is not None:
                if st.state in LOST_STATES:
                    o.link_down = True
                elif o.link_down and st.connected:
                    # The session broke and can send again (a new one, or
                    # none yet and the next send starts it): whatever the old
                    # one still held is lost.
                    o.link_down = False
                    o.requeue()
            if self.session.outbox.get((o.addr, True)):
                # Lines paced for this player (session.PACE) go now: they
                # must arrive before the chunks, but need not wait for their
                # turn; with a steady flow of events the pump never ran.
                self.session.out_now.add((o.addr, True))
                self.session.flush()
            if self._file_waits(o.addr):
                continue
            if st is not None:
                if not st.connected or st.queue_time >= FILE_QUEUE_TIME:
                    continue
                room = min(FILE_QUEUED - st.queued, IN_FLIGHT_BYTES - st.pending)
            else:
                room = IN_FLIGHT_BYTES
            if room > 0:
                active.append([o, room])
        while active and budget > 0:
            for entry in list(active):
                o, room = entry
                i = o.peek(now)
                if i is None:
                    active.remove(entry)
                    continue
                line = b"!" + o.src.line(i)
                if limited and self.file_tokens < len(line):
                    return
                # Straight to the link, not through the session's outbox: the
                # link's answer has to reach this chunk. A chunk line is a
                # frame of its own anyway (longer than session.MAX_FRAME).
                res = self.game.send_to(o.addr, line, True)
                if res is not None and res != rudp.OK:
                    o.refused += 1
                    if not o.told_refused:
                        o.told_refused = True
                        log.warn(f"file chunk to player {o.slot} refused (result {res}), waiting")
                    active.remove(entry)
                    continue
                o.sent(i, now)
                self.file_meter += len(line)
                budget -= 1
                if limited:
                    self.file_tokens -= len(line)
                entry[1] = room = room - len(line)
                if room <= 0:
                    active.remove(entry)
                if budget <= 0:
                    return

    def goodbye(self):
        """The game has gone (closed or crashed) while this coopnet still
        holds the session: a guest says !bye, so the host drops it at once
        instead of after HOLD_DROP_AFTER, PEER_QUIET or PEER_TIMEOUT. Waits
        at most BYE_DRAIN for the link to have it acknowledged."""
        s = self.session
        if s.role != "guest" or s.host_addr is None or s.link is None:
            return
        addr, link = s.host_addr, s.link
        backlog = bool(s.held.get(addr)) or addr in s.congested
        s.leave()
        if backlog:
            # leave() puts the bye behind the held lines, and they are dropped
            # with the session: it goes straight to the link.
            link.send_to(addr, b"!bye", True)
        end = time.monotonic() + BYE_DRAIN
        while link.pending(addr) and time.monotonic() < end:
            link.receive()      # the acks
            link.tick()         # resends
            time.sleep(BUSY_SLEEP)
        log.info(f"goodbye sent to the host (acknowledged: {'no' if link.pending(addr) else 'yes'})")

    def busy(self, now):
        """Whether the loop should come round every BUSY_SLEEP: in a session,
        a file going either way, the updater at work, or traffic of any kind
        within ACTIVE_HOLD."""
        s = self.session
        return bool(s.peers or s.host_addr is not None or self.outgoing or self.rx.pending or self.ring_wait
                    or (self.rx_mods is not None and self.rx_mods.pending)
                    or (self.updater is not None and self.updater.busy) or self.hostupdate.busy
                    or now - self.last_activity < ACTIVE_HOLD)

    def step(self):
        now = time.monotonic()
        self.try_ring(now)
        if self.ring_wait:
            self.flush_ring()
        lines = self.read_lua()
        if lines:
            self.last_activity = time.monotonic()
        for line in lines:
            try:
                self.from_lua(line)
            except (IndexError, ValueError, KeyError, TypeError) as e:
                # A local command with a field missing or one that is no
                # number: said and passed over. It ended coopnet, and with it
                # the session for everyone when this is the host.
                self.bad_lines += 1
                if self.bad_lines <= BAD_LINES_LOGGED:
                    log.error(f"line from the game not understood ({e!r}): {line[:120]!r}")
        lua_lines = []
        if self.session.link is not self.link:
            # No session on this link (idle, or playing on the LAN): Steam's
            # channel 0 is drained, and the bench's socket is read for the
            # friend-list lines that share it.
            self.link.receive()
        from_games = self.session.step()
        self.received += len(from_games)
        lua_lines.extend(from_games)
        if self.file_lua:
            lua_lines.extend(self.file_lua)
            self.file_lua = []
        for sender, data in self.link.receive_q():
            packets, lines = self.social.incoming(sender, data)
            for to_id, reply in packets:
                self.link.send_q(to_id, reply)
            lua_lines.extend(line.encode("utf-8") for line in lines)
        # The game's lines of this step go to the link before any file chunk:
        # lobby.lua sends worldname just before sendfile, and the guest must
        # have it first. The pump also waits while lines are held (_file_waits).
        self.session.flush()
        self.pump_files(time.monotonic(), lua_lines)
        self.check_guard(time.monotonic(), lua_lines)
        down = self.mouse_down()
        if down != self.mouse_was:
            self.mouse_was = down
            lua_lines.append(b"mouse|0|1" if down else b"mouse|0|0")
        if hasattr(self.link, "take_events"):
            lua_lines.extend(self.link.take_events())
        if hasattr(self.link, "take_lost"):
            for addr in self.link.take_lost():
                self.link_lost(addr)
        if self.updater:
            lua_lines.extend(self.updater.take_events())
        self.send_self(time.monotonic(), lua_lines)
        lua_lines.extend(self.hostupdate.take_events())
        lua_lines.extend(self.reporter.take_events())
        on = self.reporter.enabled()
        if on != self.report_on:
            self.report_on = on
            lua_lines.append(b"report|0|enabled" if on else b"report|0|disabled")
        self.send_reports()
        if self.session.outbox:
            self.session.flush()
        if self.lan:
            self.lan.players = (max(1, self.session.player_count()), self.session.max_players)
            self.lan.tick()
            lua_lines.extend(e.encode("utf-8") for e in self.lan.take_events())
        if lua_lines:
            self.last_activity = time.monotonic()
            self.to_lua(lua_lines)
        self.link.tick()


def game_closed(bridge, code):
    """The game has ended (exit code, None when not known): goodbye to the
    host first, then the session's logs, the saves and the update. Each step
    says how long it took: Steam counts the game as running until coopnet ends."""
    t0 = time.monotonic()
    log.info("the game is gone, cleaning up")
    # No game is served from here on. Left behind, the file told a game that
    # started within 10 s (the restart after an update) that its coopnet was
    # running, and it started none (live test, 2026-12-19).
    try:
        os.remove(os.path.join(bridge.io_dir, "coopnet.alive"))
    except OSError:
        pass
    bridge.goodbye()
    r = bridge.reporter
    try:
        info = r.save_last(code)
        log.info(f"session saved in {r.paths.last_dir} (crash: {'yes' if info['crashed'] else 'no'}, exit code {code})")
    except OSError as e:
        log.error(f"the session could not be saved: {e}")
    try:
        bridge.saves.recover_leftover()
    except OSError as e:
        log.error(f"the guard could not be turned off, trying again: {e}")   # at the next start
    t1 = time.monotonic()
    r.wait(60)
    log.info(f"the game has closed, exiting (cleanup {t1 - t0:.1f} s, report upload {time.monotonic() - t1:.1f} s)")
    # What the host gave and the player said yes to, else a release from GitHub.
    if not bridge.hostupdate.install():
        bridge.updater.install()


# The mod's inventory files by their names until 0.3.28 (inv.lua): the new
# name for the old prefix and ending. The mod renames one too when it needs
# it; here all at once, also those of worlds not played for a while.
# Until 0.3.30 the key by the host's player name began with namn_: those
# first, the first prefix that fits is taken.
OLD_INVENTORIES = (
    ("inv_namn_", ".saknas.txt", "guest_inventory_name_", ".missing.txt"),
    ("inv_namn_", ".txt", "guest_inventory_name_", ".txt"),
    ("guest_inventory_namn_", ".missing.txt", "guest_inventory_name_", ".missing.txt"),
    ("guest_inventory_namn_", ".txt", "guest_inventory_name_", ".txt"),
    ("spelare_", ".txt.bak", "host_inventory_", ".txt.bak"),
    ("spelare_", ".txt", "host_inventory_", ".txt"),
    ("inv_", ".saknas.txt", "guest_inventory_", ".missing.txt"),
    ("inv_", ".txt", "guest_inventory_", ".txt"),
)


def rename_old_inventories(io_dir):
    """Renames the inventory files with an old name in io_dir; one whose new name is taken stays."""
    try:
        names = os.listdir(io_dir)
    except OSError:
        return 0
    done = 0
    for name in names:
        for old, old_end, new, new_end in OLD_INVENTORIES:
            if name.startswith(old) and name.endswith(old_end) and len(name) > len(old) + len(old_end):
                target = new + name[len(old):-len(old_end)] + new_end
                try:
                    if not os.path.exists(os.path.join(io_dir, target)):
                        os.rename(os.path.join(io_dir, name), os.path.join(io_dir, target))
                        done += 1
                except OSError as e:
                    log.error(f"{name} could not be renamed: {e}")
                break
    if done:
        log.info(f"{done} inventory files renamed")
    return done


def main():
    if sys.argv[1:2] == ["--startgame"]:
        hostupdate.start_game(int(sys.argv[2]), os.path.abspath(sys.argv[0]),
                              start=lambda pid, mod: hostupdate.wait_and_start(pid, mod, game_there=game_running))
        return
    if not sys.argv[1:]:
        exe = os.path.abspath(sys.argv[0])
        pid = hostupdate.handed_over(exe)
        if pid is not None:
            hostupdate.wait_and_start(pid, os.path.dirname(os.path.dirname(exe)), game_there=game_running)
            return
    ap = argparse.ArgumentParser()
    ap.add_argument("--dir", required=True, help="CoopSync io folder")
    ap.add_argument("--savedir", default=DEFAULT_SAVEDIR)
    ap.add_argument("--udp", action="store_true", help="plain UDP (test bench) instead of Steam")
    ap.add_argument("--listen", type=int)
    ap.add_argument("--peer", help="host:port of the other coopnet (UDP)")
    ap.add_argument("--dll", help="steam_api64.dll (Steam)")
    ap.add_argument("--gamepid", type=int, help="exit when this process ends")
    ap.add_argument("--watchgame", action="store_true", help="exit when no game process is left")
    env_rate = os.environ.get("COOPNET_FILERATE", "")
    ap.add_argument("--filerate", type=int, default=int(env_rate) if env_rate.isdigit() else FILE_RATE // 1024,
                    help="fixed cap in KB/s for save transfers (default 0: none, they slow down only while the uplink is full; also COOPNET_FILERATE)")
    args = ap.parse_args()
    args.dir, args.savedir = os.path.abspath(args.dir), os.path.abspath(args.savedir)
    if args.dll:
        args.dll = os.path.abspath(args.dll)

    os.makedirs(args.dir, exist_ok=True)
    if not args.udp:
        # Started with start /B its output went nowhere; the bench redirects it itself.
        log_path = os.path.join(args.dir, "coopnet.log")
        try:
            if os.path.exists(log_path):
                os.replace(log_path, os.path.join(args.dir, "coopnet.prev.log"))
            sys.stdout = sys.stderr = open(log_path, "w", encoding="utf-8", buffering=1)
        except OSError:
            pass  # held by a coopnet that has not quit yet; the log is a help, not a need
    rename_old_inventories(args.dir)
    try:
        game = open_game(args.gamepid)
    except (OSError, ValueError, IndexError):
        game = None
    with open(os.path.join(args.dir, "coopnet.pid"), "w") as f:
        f.write(str(os.getpid()))
    try:
        leftover = saves.Saves(args.savedir).recover_leftover() if os.path.isdir(args.savedir) else []
        leftover_held = False
    except OSError as e:
        # A file held open: the bridge's check_guard tries again.
        log.error(f"the guard could not be turned off, trying again: {e}")
        leftover, leftover_held = [], True
    if leftover:
        log.info(f"restored singleplayer files from the last session: {leftover}")
    if args.udp:
        link = UdpLink(args.listen, args.peer)
    else:
        import steam
        try:
            link = steam.SteamLink(args.dll, args.dir)
        except steam.SteamUnavailable as e:
            # LAN works without Steam (user 2026-12-07): coopnet used to exit here.
            log.warn(f"no Steam, LAN only: {e}")
            link = NoSteamLink(e)
    import lan
    try:
        lan_link = lan.LanLink()
    except OSError as e:
        lan_link = None
        log.warn(f"no LAN: {e}")
    bridge = Bridge(args.dir, link, args.savedir, lan=lan_link)
    bridge.guard_ending = leftover_held
    bridge.file_rate = max(0, args.filerate) * 1024
    bridge.to_lua(link.hello_lines())
    try:
        if report.recover_unsaved(bridge.reporter.paths):
            log.info("the last run was never saved, built from the prev logs")
        removed = report.prune(bridge.reporter.paths)
        if removed:
            log.error(f"{removed} old crash files removed (the 2 newest are kept)")
    except OSError as e:
        log.error(f"the last run's logs could not be saved: {e}")
    pending = bridge.reporter.pending() if bridge.reporter.enabled() else b"report|0|disabled"
    if pending:
        bridge.to_lua([pending])
    # Next to the built exe: <mod>\coopnet\coopnet.exe; the source folder has no update.ini.
    # UDP is the bench and Spelstartare's split screen, where player 2 runs from a
    # mirror (H:\TLC-sp2): an update there would install into the mirror.
    mod_dir = None if args.udp else os.path.dirname(os.path.dirname(os.path.abspath(sys.argv[0])))
    bridge.updater = update.Updater(mod_dir)
    bridge.updater.check()
    # With update.ini only, like the updater: the Nexus copy stays as Nexus gave it.
    bridge.hostupdate = hostupdate.HostUpdate(mod_dir, args.dir, bridge.updater.enabled)
    log.info(f"{args.dir} ({'udp' if args.udp else 'steam'})")

    last_report = last_alive = last_check = time.monotonic()
    watched = None      # the game's process as the shared memory has it
    while True:
        bridge.step()
        now = time.monotonic()
        if now - last_alive > 3:
            last_alive = now
            with open(os.path.join(args.dir, "coopnet.alive"), "w") as f:
                f.write(str(int(time.time())))
        # Without a handle (or one that cannot tell) game_gone runs tasklist,
        # 75-130 ms: then only every 3 s as before.
        if now - last_check > (GAME_CHECK if game else 3):
            last_check = now
            if bridge.ring is not None:
                game, watched = own_game(args, game, watched, bridge.ring.name)
            if game_gone(args, game):
                game_closed(bridge, game_exit_code(game) if game else None)
                return
        if now - last_report > 10:
            s = bridge.session
            log.info(f"sent {bridge.sent}, received {bridge.received}, passed on {s.relayed}, "
                  f"role {s.role or '-'}, players {s.player_count() or '-'}")
            if s.stats:
                log.info(f"queues {dict(s.stats)}, held {sum(len(h) for h in s.held.values())}")
            if s.bytes_raw:
                log.info(f"frames {s.bytes_raw // 1024} KB as {s.bytes_wire // 1024} KB "
                      f"({s.bytes_wire * 100 // s.bytes_raw} %)")
            # The numbers the gates go by, so the first real sessions show
            # how full Steam's buffers get and whether it ever refuses.
            if hasattr(bridge.game, "diag"):
                for a in s.addresses():
                    try:
                        log.info(f"link {s.slot_of(a)}: {bridge.game.diag(a)}")
                    except (OSError, ValueError) as e:
                        log.info(f"link {s.slot_of(a)}: {e!r}")
            last_report = now
        # Each loop is a file seek (or a look into the shared memory) and a
        # socket poll; 2 ms keeps the wait between the game and the link short
        # without busy-looping, and with the shared memory a line from the
        # game ends the wait at once. Nothing going on: 20 ms (see BUSY_SLEEP).
        bridge.sleep(BUSY_SLEEP if bridge.busy(time.monotonic()) else IDLE_SLEEP)


if __name__ == "__main__":
    main()
