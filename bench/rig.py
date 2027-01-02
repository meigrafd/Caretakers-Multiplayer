"""Test rig: two or more real copies of the game on one PC, driven from the command line.

A bot (bots.py) is a stand-in without a game. Here every player is the real game with the
mod as installed, and a person, a script or an AI tells each one what to do:

    py -3.13 bench\\rig.py start Slot3          host and one guest, in a COPY of that world
    py -3.13 bench\\rig.py guest state          where it is, what it has, whom it sees
    py -3.13 bench\\rig.py guest near radius=8  the things around it, with their keys
    py -3.13 bench\\rig.py guest use at=<key>   turns to it and presses the use key
    py -3.13 bench\\rig.py compare radius=20    what differs between the two games
    py -3.13 bench\\rig.py stop                 closes the copies, tidies up

Every answer is JSON on stdout; exit code 0: done, 1: refused, failed or different.
`rig.py commands` lists all commands, bench/README.md explains them, bench/RIG-AI.md is for an
AI that is to use them. From Python:

    import rig
    rig.Game("guest").do("walk", at="100,200,300")

Windows only, and not while you play: all copies share your saves.
"""
import json
import os
import pathlib
import re
import shutil
import subprocess
import sys
import time

import bots

HERE = pathlib.Path(__file__).resolve().parent
# What start() changed and stop() undoes, and the copies of the saves. Never in the repo.
WORK = HERE / ".rig"
SESSION = WORK / "session.json"
KEEP_BACKUPS = 3
WIN64 = pathlib.Path("steamapps", "common", "Voyage", "Voyage", "Binaries", "Win64")
EXE = "VoyageSteam-Win64-Shipping.exe"
APP_ID = "1783560"
WORLD = "RigTest"       # the copy the rig plays in
MAX_GUESTS = 7

# command -> what it takes, and what it does. rig.lua has the other half.
COMMANDS = {
    "state": ("", "the player: place, view, health, inventory, what is under the crosshair, the other players"),
    "near": ("radius class at limit", "saved objects within radius m (10), nearest first; class: part of the name"),
    "usable": ("radius limit", "parts the use key works on within radius m (5)"),
    "sockets": ("radius free fits limit", "cable sockets within radius m (10); fits=<socket>: only those that go with it"),
    "cables": ("radius limit", "cables within radius m (30) and where their ends sit"),
    "goto": ("at side yaw", "teleport, waits until the ground there is loaded; at=<key>: beside it, side=90, 180 or 270: another side"),
    "walk": ("at within", "on foot in a straight line, to within m (0.6)"),
    "look": ("at yaw pitch", "turn to a place, a key or an angle"),
    "use": ("at part index hold", "the use key on what is under the crosshair; at=<key>: turn there first"),
    "give": ("item count", "put an item into the inventory"),
    "build": ("item at yaw on finish", "build for free, where the blueprint is blue; on=<key>: only if it would stand on that; finish=false: only the blueprint"),
    "dismantle": ("key tool", "take apart as the dismantle tool does; tool=petrol: as the petrol one"),
    "cable": ("a b kind", "lay a cable from socket a to socket b; kind: Electric, Data, Water, Petrol, Oxygen"),
    "unplug": ("key end", "take end a or b of a cable out"),
    "plug": ("key socket", "put a cable's loose end into a socket"),
    "chat": ("text", "say something to the others"),
    "save": ("", "host: save the world"),
    "lua": ("file", "run a Lua file in the game; what it returns is the answer"),
    "log": ("grep lines", "the last lines (40) of this game's mod log; grep: a regular expression"),
}
OWN_NUMBER = re.compile(r"^p.*_C_21474\d{5}$")
# Only start() uses these.
INNER = {"host": "world", "join": "address"}


class RigError(Exception):
    """Said to the user as it is; exit code 1."""


def win64():
    for lib in bots.steam_libraries():
        if (lib / WIN64 / EXE).is_file():
            return lib / WIN64
    raise RigError("The Last Caretaker was not found in any Steam library")


def mod_dir():
    return win64() / "ue4ss" / "Mods" / "CoopSync"


def io_name(who):
    """host, guest, guest2 ... -> the copy's io folder. Anything else is taken as the name
    of an io folder (main: the game you started yourself)."""
    if who == "host":
        return "righost"
    m = re.fullmatch(r"guest(\d?)", who)
    return f"rigguest{m[1] or 1}" if m else who


def lua_text(s):
    """s as a Lua string, whatever is in it."""
    return '"' + "".join(f"\\{b:03d}" for b in s.encode("utf-8")) + '"'


class Game:
    """One running copy of the game."""

    def __init__(self, who, mod=None):
        self.who, self.io_name = who, io_name(who)
        self.mod = pathlib.Path(mod) if mod else mod_dir()
        self.io = self.mod / "io" / self.io_name
        self.log_path = self.mod / f"coopsync_{self.io_name}.log"

    def do(self, command, timeout=60, **args):
        """Runs a command in the game and returns its answer; RigError when it failed."""
        takes = COMMANDS[command][0] if command in COMMANDS else INNER.get(command)
        if takes is None:
            raise RigError(f"no such command: {command} (rig.py commands lists them)")
        wrong = set(args) - set(takes.split())
        if wrong:
            raise RigError(f"{command} does not take {', '.join(sorted(wrong))}; it takes: {takes or 'nothing'}")
        if command == "log":
            return self.log(**args)
        if command == "lua":
            file = pathlib.Path(args.get("file") or "")
            if not file.is_file():
                raise RigError(f"no such file: {file}")
            args = {"code": file.read_text(encoding="utf-8"), "file": file.name}
        return self._send(command, args, timeout)

    def _send(self, command, args, timeout):
        if not self.io.is_dir():
            raise RigError(f"{self.who}: no such game ({self.io} is missing)")
        cmd, reply, no = self.io / "cmd.lua", self.io / "reply.txt", time.time_ns()
        if cmd.exists():
            self.check_alive()
            raise RigError(f"{self.who}: a command is still waiting, or the game is not running ({cmd})")
        reply.unlink(missing_ok=True)
        new = self.io / "cmd.lua.new"
        text = json.dumps({**args, "timeout": timeout})
        new.write_text((HERE / "rig.lua").read_text(encoding="utf-8")
                       + f"\nRIG.run({lua_text(str(no))}, {lua_text(command)}, {lua_text(text)})\n", encoding="utf-8")
        new.replace(cmd)
        # A little longer than the game waits, so its own word comes first.
        end, look = time.monotonic() + timeout + 3, time.monotonic() + 1
        while time.monotonic() < end:
            answer = self._answer(reply, str(no))
            if not answer and time.monotonic() > look:
                self.check_alive()
                look = time.monotonic() + 1
            if answer:
                if answer["ok"]:
                    return answer.get("value")
                raise RigError(f"{self.who}: {command}: {answer.get('value')}")
            time.sleep(0.05)
        taken = not cmd.exists()
        cmd.unlink(missing_ok=True)
        raise RigError(f"{self.who}: {command}: no answer in {timeout} s" + ("" if taken else ", the game did not take it (not running, or loading)"))

    def check_alive(self):
        """RigError with what the game's crash report says when this copy is gone. Knows only
        the copies launch() started."""
        try:
            pid, since = (self.io / "rig.pid").read_text(), (self.io / "rig.pid").stat().st_mtime
        except OSError:
            return
        if f'"{pid}"' in subprocess.run(["tasklist", "/FI", f"PID eq {pid}", "/FO", "CSV", "/NH"], capture_output=True, text=True, errors="replace").stdout:
            return
        why = "no crash report"
        for f in (saved_dir() / "Crashes").glob("*/CrashContext.runtime-xml"):
            text = f.read_text(encoding="utf-8", errors="replace")
            said = re.search(r"<ErrorMessage>([^<]*)", text)
            if f.stat().st_mtime >= since and f"-coopIo={self.io_name} " in text and said:
                why = f"crashed: {said[1]} ({f.parent})"
        (self.io / "cmd.lua").unlink(missing_ok=True)
        raise RigError(f"{self.who}: the game is gone, {why}. Start again with: rig.py start")

    def _answer(self, reply, no):
        try:
            text = reply.read_text(encoding="utf-8", errors="replace")
        except OSError:
            return None     # not there yet, or just being renamed
        for line in text.splitlines():
            if line.startswith("RIG "):
                answer = json.loads(line[4:])
                # The late answer of a command given up on is not this one's.
                return answer if answer["id"] == no else None
        # Without an answer of rig.lua: it did not load, or the game ran out of time.
        if "\nDONE" in "\n" + text:
            return {"ok": False, "value": text.strip()}
        return None

    def log(self, grep=None, lines=40):
        try:
            text = self.log_path.read_text(encoding="utf-8", errors="replace")
        except OSError as e:
            raise RigError(f"{self.who}: no log: {e}") from e
        try:
            found = [s for s in text.splitlines() if not grep or re.search(str(grep), s)]
        except re.error as e:
            raise RigError(f"grep: {e}") from e
        return found[-int(lines):]

    def wait_log(self, pattern, seconds):
        end = time.monotonic() + seconds
        while time.monotonic() < end:
            if self.log_path.exists() and self.log(pattern):
                return
            self.check_alive()
            time.sleep(0.5)
        raise RigError(f"{self.who}: no '{pattern}' in {self.log_path.name} after {seconds} s")


def compare(radius=20, within=50, at=None, **more):
    """The saved objects around one place in the host's and the guest's game. within: cm two
    places may differ. Things on a moving boat differ by more."""
    who = str(more.pop("guest", "guest"))
    if set(more) - {"class"}:
        raise RigError("compare takes radius, within, at, class, guest")
    host, guest = Game("host"), Game(who)
    at = at or "{x},{y},{z}".format(**host.do("state")["at"])
    sides = []
    for g in (host, guest):
        # A little wider than asked: what lies on the edge is not missing.
        got = g.do("near", radius=radius * 1.1 + within / 100, limit=0, at=at, **more)["list"]
        sides.append({o["key"]: o for o in got})
    return differences(*sides, tuple(float(v) for v in at.split(",")), radius, within)


def differences(host, guest, centre, radius, within):
    def gap(a, b):
        return sum((a[k] - b[k]) ** 2 for k in "xyz") ** 0.5
    # Pieces without a save id have a number of each game's own in their name: the same
    # one is what has the same class in the same place.
    host, guest = dict(host), dict(guest)
    for k, o in list(host.items()):
        if k not in guest and OWN_NUMBER.search(k):
            twin = next((g for g, p in guest.items() if g not in host and OWN_NUMBER.search(g) and p["class"] == o["class"] and gap(o, p) <= within), None)
            if twin:
                guest[k] = guest.pop(twin)
    middle = dict(zip("xyz", centre))
    def inside(o):
        return gap(o, middle) <= radius * 100
    out = {
        "only_host": [o for k, o in host.items() if k not in guest and inside(o)],
        "only_guest": [o for k, o in guest.items() if k not in host and inside(o)],
        "moved": [{"key": k, "class": o["class"], "cm": round(gap(o, guest[k]), 1), "host": [o[c] for c in "xyz"], "guest": [guest[k][c] for c in "xyz"]}
                  for k, o in host.items() if k in guest and inside(o) and gap(o, guest[k]) > within],
    }
    out["same"] = not any(out.values())
    out["compared"] = sum(inside(o) for o in host.values())
    return out


# The copies -----------------------------------------------------------------------

def powershell(script):
    r = subprocess.run(["powershell", "-NoProfile", "-Command", script], capture_output=True, text=True, encoding="utf-8", errors="replace")
    if r.returncode:
        raise RigError(f"powershell: {r.stderr.strip()}")
    return r.stdout


def processes():
    """[(pid, name, io name of a rig copy or None)] of every running game and coopnet."""
    out = powershell("[Console]::OutputEncoding = [Text.Encoding]::UTF8; "
                     f"@(Get-CimInstance Win32_Process -Filter \"Name='{EXE}' or Name='coopnet.exe'\" | "
                     "Select-Object ProcessId, Name, CommandLine) | ConvertTo-Json -Compress")
    found = json.loads(out) if out.strip() else []
    return [(p["ProcessId"], p["Name"], ours(p["CommandLine"])) for p in (found if isinstance(found, list) else [found])]


def ours(command_line):
    m = re.search(r"-coopIo=(righost|rigguest\d)(?![\w-])", command_line or "")
    return m[1] if m else None


def close_copies():
    """Closes the rig's own copies, guests first. Another game is never touched."""
    for end, force in ((25, []), (10, ["/F"])):
        mine = sorted((p for p in processes() if p[1] == EXE and p[2]), key=lambda p: p[2] == "righost")
        for pid, _, _ in mine:
            subprocess.run(["taskkill", "/PID", str(pid), *force], capture_output=True)
        limit = time.monotonic() + end
        while mine and time.monotonic() < limit:
            if not any(p[1] == EXE and p[2] for p in processes()):
                return
            time.sleep(1)
        if not mine:
            return
    raise RigError("a copy of the game does not close")


def saved_dir():
    return pathlib.Path(os.environ["LOCALAPPDATA"], "Voyage", "Saved")


def worlds(saved):
    """name -> file. Between sessions in CoopWorlds, after a crash still in SaveGames/Coop."""
    return {f.stem: f for d in (saved / "SaveGames" / "Coop", saved / "CoopWorlds") for f in d.glob("*.sav") if f.stem[:1] != "_"}


def of_rig(name):
    """The rig's world, the copy of it each guest keeps (<name>-<world>), its autosaves."""
    return name == WORLD or name.endswith("-" + WORLD) or name.startswith(f"Auto-{WORLD}-")


def back_up(saved, work):
    """The worlds and the singleplayer saves, before a copy of the game touches them."""
    to = work / time.strftime("saves-%Y%m%d-%H%M%S")
    for f in worlds(saved).values():
        (to / "CoopWorlds").mkdir(parents=True, exist_ok=True)
        shutil.copy2(f, to / "CoopWorlds" / f.name)
    for d in (saved / "SaveGames").glob("*"):
        if d.is_dir() and d.name.isdigit():
            shutil.copytree(d, to / "SaveGames" / d.name)
    for old in sorted(work.glob("saves-*"))[:-KEEP_BACKUPS]:
        shutil.rmtree(old)
    return to


def read_session():
    return json.loads(SESSION.read_text(encoding="utf-8")) if SESSION.exists() else None


def write_session(s):
    WORK.mkdir(exist_ok=True)
    SESSION.write_text(json.dumps(s, indent=2), encoding="utf-8")


def prepare(game, mod):
    """A copy's io folder before it starts: no old command, no autosaves (they would push
    out the player's own, which are counted together), debug output on."""
    game.io.mkdir(parents=True, exist_ok=True)
    for n in ("cmd.lua", "cmd.lua.new", "reply.txt", "coopnet.alive"):
        (game.io / n).unlink(missing_ok=True)
    game.log_path.unlink(missing_ok=True)
    (game.io / "state.json").write_text(json.dumps({"version": 1, "playerName": game.io_name, "hostSettings": {"autosaveMinutes": 0, "debugOutput": True}}), encoding="utf-8")


def launch(game, folder):
    prepare(game, folder)
    p = subprocess.Popen([str(folder / EXE), f"-coopIo={game.io_name}", "-windowed", "-ResX=1280", "-ResY=720"], cwd=folder)
    (game.io / "rig.pid").write_text(str(p.pid))
    game.wait_log(r"level: .*-> Empty", 120)
    end = time.monotonic() + 30
    while not (game.io / "coopnet.alive").exists():
        if time.monotonic() > end:
            raise RigError(f"{game.who}: coopnet did not start")
        time.sleep(0.5)


def start(world=None, guests=1, keep=False):
    """Host and guests in a fresh copy of the world; without a world: of the same one again.
    keep: in the copy as last saved (save, then start keep=true = a reload). Never by itself:
    what one test threw about or took apart was taken for a fault of the mod in the next."""
    guests = int(guests)
    if not 0 <= guests <= MAX_GUESTS:
        raise RigError(f"0 to {MAX_GUESTS} guests")
    folder, saved, session = win64(), saved_dir(), read_session()
    close_copies()
    # coopnet ends a moment after its game.
    end = time.monotonic() + 30
    while left := processes():
        if any(p[1] == EXE for p in left) or time.monotonic() > end:
            raise RigError("The Last Caretaker (or its coopnet) is running: close it first, the copies share its saves")
        time.sleep(1)
    have = worlds(saved)
    named = world
    if keep and world:
        raise RigError("keep=true plays on in the copy there is: no world with it")
    if not keep and not world and session:
        world = session.get("world")
    if not world and not (keep and session and WORLD in have):
        raise RigError("which world? " + ", ".join(sorted(have)))
    if world and world not in have:
        raise RigError(f"no world {world}; there are: " + ", ".join(sorted(have)))
    if world == WORLD or (named and WORLD in have and not session):
        raise RigError(f"{WORLD} is the name of the rig's own copy" + ("" if world == WORLD else ", and a world of that name is there already: rename it"))
    # Started again, the copies made before the test are kept: newer ones would push them out.
    backup = back_up(saved, WORK) if named else pathlib.Path(session["backup"])
    app_id = folder / "steam_appid.txt"
    # Written down before anything changes: stop() tidies up after a start that failed too.
    session = session or {"app_id": not app_id.exists()}
    write_session({**session, "backup": str(backup), "world": world or session.get("world")})
    if world:
        shutil.copy2(have[world], have.get(WORLD, saved / "CoopWorlds" / f"{WORLD}.sav"))
    if not app_id.exists():
        # Steam lets a second copy start only with this beside the game.
        app_id.write_text(APP_ID, encoding="ascii")
    host = Game("host")
    if world:
        # What the guests carried in an earlier copy: 790 alloy frames came along into a new one.
        for f in host.io.parent.glob(f"rigguest*/guest_inventory_*{WORLD}*"):
            f.unlink()
    launch(host, folder)
    host.do("host", world=WORLD)
    host.wait_log("world settled", 180)
    for n in range(1, guests + 1):
        guest = Game(f"guest{n}")
        launch(guest, folder)
        guest.do("join", address="127.0.0.1")
        host.wait_log(rf"player {n + 1} ready", 180)
        guest.wait_log("world settled", 180)
    return {"world": WORLD, "copy_of": world, "players": guests + 1, "backup": str(backup)}


def stop():
    close_copies()
    session = read_session()
    if not session:
        return {"stopped": True}
    saved = saved_dir()
    end = time.monotonic() + 30
    while processes() and time.monotonic() < end:
        time.sleep(1)       # coopnet puts the worlds back in their place
    if session["app_id"]:
        (win64() / "steam_appid.txt").unlink(missing_ok=True)
    before = {p.stem for p in pathlib.Path(session["backup"], "CoopWorlds").glob("*.sav")}
    for name, f in worlds(saved).items():
        if of_rig(name):
            f.unlink()
    # The game's own backups of them: <world>_<date>_<time>.sav
    for f in (saved / "CoopWorlds" / ".backups").glob("*.sav"):
        if of_rig(re.sub(r"_\d{4}-\d\d-\d\d_[\d_]+$", "", f.stem)):
            f.unlink()
    # The account file names the last game, for Continue on the title screen: as it was.
    # Not when you have played since, then it names another world. The guest's copy is
    # named when a guest was the last to close.
    for old in pathlib.Path(session["backup"], "SaveGames").glob("*/Account.sav"):
        now = saved / "SaveGames" / old.parent.name / old.name
        if now.exists() and any(n in now.read_bytes() for n in (WORLD.encode(), b"_client")):
            shutil.copy2(old, now)
    missing = sorted(n for n in before - set(worlds(saved)) if not of_rig(n))
    SESSION.unlink()
    # Said, not repaired: a world may also be gone because you deleted it since.
    return {"stopped": True, "backup": session["backup"], "worlds_missing_since_start": missing}


# The command line -----------------------------------------------------------------

def value(s):
    """radius=8 -> 8, free=true -> True, at=1,2,3 -> "1,2,3"."""
    try:
        v = json.loads(s)
    except ValueError:
        return s
    return v if isinstance(v, (bool, int, float)) else s


def arguments(words):
    out = {}
    for w in words:
        k, eq, v = w.partition("=")
        if not eq:
            raise RigError(f"write it as name=value: {w}")
        if k == "item":
            # Git Bash takes /Game/... for a path of its own and puts its folder in front.
            v = re.sub(r"^[A-Za-z]:.*?(?=/Game/)", "", v)
        # A key or a text stays as it was typed.
        out[k] = v if k in ("at", "key", "on", "text", "item", "a", "b", "socket", "fits", "class", "part", "file", "grep") else value(v)
    return out


def run(words):
    if not words or words[0] in ("-h", "--help", "help"):
        return __doc__
    what, rest = words[0], words[1:]
    if what == "commands":
        return {k: {"takes": a, "does": d} for k, (a, d) in COMMANDS.items()}
    if what == "start":
        named = [w for w in rest if "=" not in w]
        if len(named) > 1:
            raise RigError("start takes one world")
        args = arguments([w for w in rest if "=" in w])
        if set(args) - {"guests", "keep"}:
            raise RigError("start takes a world, guests=<number> and keep=true")
        return start(named[0] if named else None, **args)
    if what == "stop":
        return stop()
    if what == "compare":
        return compare(**arguments(rest))
    if not rest:
        raise RigError("rig.py <host|guest|guest2...> <command> [name=value ...]; rig.py commands lists them")
    return Game(what).do(rest[0], **arguments(rest[1:]))


def main(words=None):
    try:
        out = run(sys.argv[1:] if words is None else words)
    except RigError as e:
        print(json.dumps({"error": str(e)}, ensure_ascii=False))
        return 1
    print(out if isinstance(out, str) else json.dumps(out, ensure_ascii=False, indent=1))
    return 1 if isinstance(out, dict) and out.get("same") is False else 0


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    sys.exit(main())
