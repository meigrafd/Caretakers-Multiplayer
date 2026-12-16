"""Headless guests for testing a session you host on the LAN.

Each bot is a coopnet from the source folder (LAN guest mode) plus a small
stand-in for the mod's Lua side: it says hello, takes the world the host
sends, reports ready, sends its name and positions on a circle around the
host, and answers pings. Nothing loads a real game, so the bots never touch
the world: the point is the host's side (lobby, roster, slots, file
transfer, relaying, traffic, kicks) with up to MAX_PLAYERS - 1 guests.

    py -3.13 bench\bots.py 3

(three bots, host on this PC). --host ip[:port] for a host on another PC.

Host first (Multiplayer -> Host on LAN), then start the bots. Ctrl+C makes
every bot leave the way a player does. Everything a bot writes (io folder,
received save, coopnet log) lives in a temp folder; the game's own save and
log folders are never used.
"""
import argparse
import math
import os
import pathlib
import shutil
import subprocess
import sys
import tempfile
import time

ROOT = pathlib.Path(__file__).resolve().parent.parent
COOPNET = ROOT / "coopnet" / "coopnet.py"
SCRIPTS = ROOT / "mod" / "CoopSync" / "Scripts"

HELLO_EVERY = 3.0       # lobby.lua HELLO_EVERY
PNAME_EVERY = 30.0      # lobby.lua sends the name again every 30 s
POS_EVERY = 0.1         # about the rate peers.lua sends at
LOAD_SECONDS = 3.0      # stands in for loading the world
# The host's game sends pings and positions all the time, also to a guest still
# waiting for the world: this long without a line from it, it is gone (a host
# that quit without hostbye, a closed game). hostlost.lua waits 10 s.
HOST_SILENT = 20.0
JOIN_GIVE_UP = 60.0     # no welcome in this long: nobody hosts there


def mod_version():
    """lobby.lua's M.VERSION: the host compares it with ours."""
    text = (SCRIPTS / "lobby.lua").read_text(encoding="utf-8")
    for line in text.splitlines():
        line = line.strip()
        if line.startswith("M.VERSION") and '"' in line:
            return line.split('"')[1]
    raise RuntimeError("M.VERSION not found in lobby.lua")


def wire_sig():
    """lobby.lua's M.WIRE_SIG: the host refuses a hello without the same one."""
    text = (SCRIPTS / "lobby.lua").read_text(encoding="utf-8")
    for line in text.splitlines():
        line = line.strip()
        if line.startswith("M.WIRE_SIG") and '"' in line:
            return line.split('"')[1]
    raise RuntimeError("M.WIRE_SIG not found in lobby.lua")


WIRE_SIG = wire_sig()


GAME_MODS = pathlib.Path("steamapps", "common", "Voyage", "Voyage", "Binaries", "Win64", "ue4ss", "Mods", "mods.txt")


def steam_libraries():
    """Steam's library folders (Windows registry + libraryfolders.vdf)."""
    try:
        import winreg
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, r"Software\Valve\Steam") as k:
            steam = pathlib.Path(winreg.QueryValueEx(k, "SteamPath")[0])
    except (ImportError, OSError):
        return []
    libs = [steam]
    try:
        text = (steam / "steamapps" / "libraryfolders.vdf").read_text(encoding="utf-8", errors="replace")
    except OSError:
        return libs
    for line in text.splitlines():
        parts = line.split('"')
        if len(parts) >= 4 and parts[1].lower() == "path":
            libs.append(pathlib.Path(parts[3].replace("\\\\", "\\")))
    return libs


def find_mods():
    """The game's ue4ss/Mods/mods.txt in any Steam library, or None."""
    for lib in steam_libraries():
        path = lib / GAME_MODS
        if path.is_file():
            return path
    return None


def read_mods(path):
    """The mod list as lobby.lua's readModList sends it ("name:on,...")."""
    if not path:
        return ""
    mods = []
    for line in pathlib.Path(path).read_text(encoding="utf-8", errors="replace").splitlines():
        s = line.strip()
        if not s or s[0] in ";:" or ":" not in s:
            continue
        name, _, on = s.partition(":")
        on = on.strip()[:1]
        if name.strip() and on.isdigit():
            mods.append(f"{name.strip()}:{on}")
    return ",".join(sorted(mods))


class Bot:
    def __init__(self, index, host, name, mods, version, base, radius, log):
        self.index, self.host, self.name, self.mods, self.version = index, host, name, mods, version
        self.radius, self.log_fn = radius, log
        self.dir = base / f"bot{index}"
        # io sits at <mod>/io/<name> like the real one, so coopnet's report
        # paths (mod folder, reports/) land in the temp folder too.
        self.io = self.dir / "Mods" / "CoopSync" / "io" / f"bot{index}"
        self.saves = self.dir / "saves"
        self.io.mkdir(parents=True, exist_ok=True)
        self.saves.mkdir(parents=True, exist_ok=True)
        self.seq = 0
        self.state = "start"
        self.slot = None
        self.in_index, self.in_offset = 0, 0
        self.last_hello = self.last_pname = self.last_pos = float("-inf")
        self.load_done = None
        self.host_pos = None
        self.started = time.monotonic()
        self.host_heard = None      # set by the welcome
        self.join_since = None
        self.proc = None
        self.out = None

    def log(self, text):
        self.log_fn(f"[{self.name}] {text}")

    # --- process -------------------------------------------------------
    def start(self):
        env = dict(os.environ)
        env["LOCALAPPDATA"] = str(self.dir / "localappdata")   # crash folder lookups
        env["COOPNET_WEBHOOK"] = ""                            # no bug reports from bots
        env["PYTHONUNBUFFERED"] = "1"
        logf = open(self.dir / "coopnet.log", "w", encoding="utf-8")
        self.proc = subprocess.Popen([sys.executable, str(COOPNET), "--udp", "--listen", "0",
                                      "--dir", str(self.io), "--savedir", str(self.saves)],
                                     stdout=logf, stderr=subprocess.STDOUT, env=env, cwd=str(self.dir))
        logf.close()
        self.out = open(self.io / "out.log", "ab")
        self.state = "joining"
        self.join_since = time.monotonic()
        self.log(f"coopnet started (pid {self.proc.pid}), joining {self.host}")

    def leave(self):
        """Out of the session as a player leaves: coopnet says !bye."""
        self.stop()

    def stop(self):
        if self.proc and self.proc.poll() is None and self.state != "gone":
            self.send("steam", "leave")
            self.flush()
        self.state = "gone"

    def kill(self):
        if self.proc and self.proc.poll() is None:
            self.proc.terminate()
            try:
                self.proc.wait(5)
            except subprocess.TimeoutExpired:
                self.proc.kill()
        if self.out:
            self.out.close()
            self.out = None

    # --- the Lua side's files ------------------------------------------
    def send(self, kind, *fields, dest=None):
        self.seq += 1
        line = "|".join([kind, str(self.seq), *map(str, fields)])
        if dest is not None:
            line = f"@{dest}|{line}"
        self.out.write(line.encode("utf-8") + b"\n")

    def flush(self):
        if self.out:
            self.out.flush()

    def read_in(self):
        """New complete lines from in.log, following its rotations."""
        lines = []
        while True:
            path = self.io / ("in.log" if self.in_index == 0 else f"in.{self.in_index}.log")
            try:
                with open(path, "rb") as f:
                    f.seek(0, os.SEEK_END)
                    size = f.tell()
                    if size < self.in_offset:
                        self.in_offset = 0      # coopnet started over
                    f.seek(self.in_offset)
                    data = f.read(size - self.in_offset)
            except OSError:
                return lines
            end = data.rfind(b"\n") + 1
            self.in_offset += end
            moved = False
            for raw in data[:end].splitlines():
                if raw.startswith(b"rotate|0|") and raw[9:].isdigit():
                    self.in_index, self.in_offset, moved = int(raw[9:]), 0, True
                    break
                lines.append(raw.decode("utf-8", "replace"))
            if not moved:
                return lines

    # --- behaviour -----------------------------------------------------
    def handle(self, line, now):
        sender = None
        if len(line) > 2 and line[0].isdigit() and line[1] == ">":
            sender, line = int(line[0]), line[2:]
        p = line.split("|")
        kind = p[0]
        if sender is None:
            if kind == "steam" and len(p) > 2:
                what = p[2]
                if what == "slot" and len(p) > 3:
                    self.slot = p[3]
                elif what == "kicked":
                    self.log("kicked by the host")
                    self.state = "gone"
                elif what == "dropped" or (what == "linklost" and len(p) > 3 and p[3] == "1"):
                    self.log(f"the host no longer has us ({' '.join(p[2:])}), leaving")
                    self.leave()
                elif what in ("joinfail", "error", "full", "hostgone", "peerleft"):
                    self.log(" ".join(p[2:]))
            elif kind == "savefile" and self.state in ("waiting", "joining"):
                self.log(f"world received, loading ({LOAD_SECONDS:.0f} s)")
                self.state, self.load_done = "loading", now + LOAD_SECONDS
            elif kind == "fileprogress" and len(p) > 3 and p[2] == p[3]:
                pass
            return
        if sender == 1:
            self.host_heard = now
        if kind == "welcome" and sender == 1 and self.state == "joining":
            self.slot = p[5] if len(p) > 5 else self.slot
            other = p[2] if len(p) > 2 else "?"
            note = "" if other == self.version else f" (host has CoopSync {other}, we {self.version})"
            self.log(f"welcome as player {self.slot}, waiting for the world{note}")
            self.state = "waiting"
        elif kind == "ping" and sender == 1 and len(p) > 3:
            self.send("pong", p[2], p[3], dest=1)
        elif kind == "pos" and sender == 1 and len(p) > 5:
            try:
                self.host_pos = (float(p[3]), float(p[4]), float(p[5]))
            except ValueError:
                pass
        elif kind == "hostmove" and sender == 1:
            self.log("host moves to another world, waiting for it")
            self.state = "waiting"
        elif kind == "hostbye" and sender == 1:
            self.log("host left the session")
            self.state = "gone"

    def tick(self, now, count):
        if self.state == "gone":
            return
        if self.proc.poll() is not None:
            self.log(f"coopnet exited ({self.proc.returncode}), see {self.dir / 'coopnet.log'}")
            self.state = "gone"
            return
        for line in self.read_in():
            self.handle(line, now)
        if self.state == "gone":
            return
        if self.state == "joining" and now - self.join_since >= JOIN_GIVE_UP:
            self.log(f"no welcome in {JOIN_GIVE_UP:.0f} s: is the game hosting on the LAN at {self.host}? Giving up")
            self.leave()
            return
        if self.host_heard is not None and now - self.host_heard >= HOST_SILENT:
            self.log(f"nothing from the host for {HOST_SILENT:.0f} s (game closed?), leaving")
            self.leave()
            return
        if self.state == "joining" and now - self.last_hello >= HELLO_EVERY:
            self.last_hello = now
            self.send("steam", "join", f"lan:{self.host}")
            self.send("hello", self.version, self.mods, self.name, WIRE_SIG, dest=1)
        if self.state == "loading" and now >= self.load_done:
            self.state = "playing"
            self.send("ready")
            self.send("pname", self.name)
            self.last_pname = now
            self.log("in the world")
        if self.state == "playing":
            if now - self.last_pname >= PNAME_EVERY:
                self.last_pname = now
                self.send("pname", self.name)
            if now - self.last_pos >= POS_EVERY and self.host_pos:
                self.last_pos = now
                self.send("pos", *self.position(now, count))
        self.flush()

    def position(self, now, count):
        """A slow walk on a circle around the host, bots spread around it."""
        t = now - self.started
        speed = 150.0                                   # cm/s, a walk
        w = speed / self.radius
        a = w * t + 2 * math.pi * self.index / max(1, count)
        hx, hy, hz = self.host_pos
        x, y = hx + self.radius * math.cos(a), hy + self.radius * math.sin(a)
        yaw = (math.degrees(a) + 90.0) % 360.0         # facing along the circle
        clock = f"{t:.3f}"
        # pos|clock|x|y|z|yaw|boat|rel x4|fwd|right|up|flags|ladder (peers.lua)
        return [clock, f"{x:.1f}", f"{y:.1f}", f"{hz:.1f}", f"{yaw:.1f}",
                "", "", "", "", "", f"{speed:.0f}", "0", "0", "G", "0"]


def main(argv=None):
    sys.path.insert(0, str(ROOT / "coopnet"))
    import limits
    ap = argparse.ArgumentParser(description="Headless guests for a session hosted on the LAN.")
    ap.add_argument("--host", default="127.0.0.1:47020", help="ip:port of the LAN host (default %(default)s)")
    ap.add_argument("count", type=int, nargs="?", default=1, help=f"bots to start, 1..{limits.MAX_PLAYERS - 1} (default %(default)s)")
    ap.add_argument("--name", default="Bot", help="name prefix (default %(default)s)")
    ap.add_argument("--mods", help="mods.txt to report as the bots' mod list (default: the game's, found through Steam)")
    ap.add_argument("--radius", type=float, default=400.0, help="circle around the host, cm (default %(default)s)")
    ap.add_argument("--stagger", type=float, default=2.0, help="seconds between bot starts (default %(default)s)")
    ap.add_argument("--seconds", type=float, default=0, help="leave after this long (0 = until Ctrl+C)")
    ap.add_argument("--keep", action="store_true", help="keep the temp folder (logs, received saves)")
    args = ap.parse_args(argv)
    if not 1 <= args.count <= limits.MAX_PLAYERS - 1:
        ap.error(f"count must be 1..{limits.MAX_PLAYERS - 1}")
    if ":" not in args.host:
        args.host += ":47020"

    base = pathlib.Path(tempfile.mkdtemp(prefix="caretakerz-bots-"))
    start = time.monotonic()

    def log(text):
        print(f"{time.monotonic() - start:7.1f}  {text}", flush=True)

    mods_path = args.mods or find_mods()
    version, mods = mod_version(), read_mods(mods_path)
    if mods_path:
        log(f"mod list from {mods_path}")
    else:
        log("game not found through Steam: no mod list, the host shows a mod warning (--mods <mods.txt>)")
    log(f"CoopSync {version}, {args.count} bot(s) -> {args.host}, files in {base}")
    bots = [Bot(i + 1, args.host, f"{args.name}{i + 1}", mods, version, base, args.radius, log) for i in range(args.count)]
    next_start = time.monotonic()
    try:
        while True:
            now = time.monotonic()
            for b in bots:
                if b.state == "start" and now >= next_start:
                    b.start()
                    next_start = now + args.stagger
            for b in bots:
                if b.state != "start":
                    b.tick(now, len(bots))
            if all(b.state == "gone" for b in bots):
                log("no bot left")
                break
            if args.seconds and now - start >= args.seconds:
                log("time is up, leaving")
                break
            time.sleep(0.02)
    except KeyboardInterrupt:
        log("leaving")
    for b in bots:
        b.stop()
    time.sleep(1.0)     # coopnet sends !bye on the leave line
    for b in bots:
        b.kill()
    if args.keep:
        log(f"kept {base}")
    else:
        shutil.rmtree(base, ignore_errors=True)


if __name__ == "__main__":
    main()
