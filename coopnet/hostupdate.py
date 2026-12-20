"""CoopSync from the host: a guest of another build gets the host's own copy of
the mod over the session's link instead of fetching the installer.

The two sides are different builds by definition, so what they say to each
other never changes again (FROZEN, checked literally in test_hostupdate.py):
the lines of the mod (`refused` with the offer behind it, `cupd`; see
Scripts/hostupdate.lua), the chunk lines (transfer.py), the name of the
package and the form of files.txt.

files.txt is written by package.py: the build, the version, the checksum of
the UE4SS.dll that main.dll was linked against, and one checksum per file of
the mod. Only files named there are ever sent, and only while each one is
still the file that was built: webhook.txt, io, reports, logs and update.ini
cannot get into a package, and neither can a changed script under the id of an
unchanged build.

The guest's side writes nothing before its player said yes (selfupd|want).
The package is unpacked next to the mods and checked whole; the files are
only exchanged after the game has closed, each old one is moved into a backup
first, and anything that goes wrong puts all of them back.
"""
import hashlib
import io
import os
import pathlib
import re
import shutil
import subprocess
import threading
import time
import zipfile

import log
import transfer

OFFER = "1"                         # FROZEN: this way of updating
STAGE = "coopsync.zip"              # FROZEN: the package's name in its chunk lines
LIST = "files.txt"                  # FROZEN: name and form, see read_list
WORK = ".coop-update"               # in the Mods folder: the package, unpacked
BACKUP = ".coop-backup"             # as for the host's other mods (modpack.py)
BACKUP_PREFIX = "CoopSync-"
# One backup is enough to go back by hand, the second covers an update that
# was taken twice in a row; each is the size of the mod (24 MB).
BACKUPS_KEPT = 2
MAX_PACKED = 64 << 20
MAX_UNPACKED = 256 << 20
MAX_CHUNKS = MAX_PACKED // transfer.RAW_CHUNK + 1
# Windows lets go of the game's DLL a moment after the process has ended, a
# crash window that inherited it only when it is closed.
MOVE_TRIES = 40
MOVE_WAIT = 0.25
AFTER = "after_update.txt"          # in io: what the next start is told
RESTART_URL = "steam://rungameid/1783560"
# Steam counts every process the game started, and theirs, as the game, and
# does not start it a second time while one is left. The coopnet that waited
# to start it again was one of them: Steam said "already running" however
# long it waited (guest, 2026-12-19; the processes counted are in Steam's
# logs/gameprocess_log.txt). So the one that waits is started by the Windows
# shell, outside the game's processes (start_game), and waits until Steam
# itself says the game has ended, then RESTART_WAIT more.
APP_ID = 1783560
RESTART_WAIT = 2.0
STEAM_WAIT = 120.0                  # a crash window left open can hold it that long
NO_WORD_WAIT = 10.0                 # Steam's word cannot be read
MARK = "startgame.txt"              # in io: for the coopnet the shell starts, which gets no arguments
MARK_AGE = 60                       # s; older, coopnet.exe was started by hand
SHELL_WAIT = 10.0

# Where a file of the mod may lie. Everything else in a package is refused,
# whatever its files.txt says.
ALLOWED = re.compile(r"(?:Scripts/[A-Za-z0-9_]+\.lua|coopnet/(?:[A-Za-z0-9_.\-]+/)*[A-Za-z0-9_.\-]+|dlls/main\.dll|enabled\.txt)")
PRIVATE = {"webhook.txt"}
# Folders that belong to the mod alone: a file of the old build that the new
# one does not have goes into the backup too (a removed module would be
# loaded again by a script of the same name).
OWN_DIRS = ("Scripts", "coopnet", "dlls")


class Refused(ValueError):
    """A package that may not be sent or taken; the reason names no path."""


def sha256_bytes(data):
    return hashlib.sha256(data).hexdigest()


def sha256_file(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for block in iter(lambda: f.read(1 << 20), b""):
            h.update(block)
    return h.hexdigest()


def allowed(name):
    parts = name.split("/")
    return (bool(ALLOWED.fullmatch(name)) and ".." not in parts and "." not in parts
            and parts[-1].lower() not in PRIVATE)


def write_list(build, version, loader_sha, files):
    """The text of files.txt. files: {path below the mod folder: sha256}."""
    bad = [n for n in files if not allowed(n)]
    if bad:
        raise Refused(f"not a file of the mod: {bad[0]}")
    lines = [f"build {build}", f"version {version}", f"ue4ss {loader_sha}"]
    lines += [f"{sha} {name}" for name, sha in sorted(files.items())]
    return "\n".join(lines) + "\n"


def read_list(text):
    """(build, version, loader_sha, {path: sha256}) of a files.txt. A line
    with another first word is passed over: a later build may add one."""
    head, files = {}, {}
    for line in text.splitlines():
        word, _, rest = line.strip().partition(" ")
        if re.fullmatch(r"[0-9a-f]{64}", word):
            if not allowed(rest):
                raise Refused("the list names a file that is not the mod's")
            files[rest] = word
        elif word in ("build", "version", "ue4ss"):
            head[word] = rest.strip()
    if not (re.fullmatch(r"[A-Za-z0-9]+", head.get("build", "")) and head.get("version") and head.get("ue4ss") and files):
        raise Refused("the list of files is not complete")
    return head["build"], head["version"], head["ue4ss"], files


def loader_path(mod_dir):
    """UE4SS.dll lies next to the Mods folder."""
    return pathlib.Path(mod_dir).parent.parent / "UE4SS.dll"


def check_own(mod_dir, build):
    """The installed copy as files.txt has it, or Refused."""
    mod = pathlib.Path(mod_dir)
    try:
        text = (mod / LIST).read_text(encoding="utf-8")
    except OSError:
        raise Refused("this copy has no list of its files") from None
    own, version, _, files = read_list(text)
    if build and own != build:
        raise Refused(f"the list is of build {own}, the game runs {build}")
    total = 0
    for name, sha in files.items():
        path = mod / name
        try:
            if sha256_file(path) != sha:
                raise Refused(f"{name} was changed after the build")
            total += path.stat().st_size
        except OSError:
            raise Refused(f"{name} is missing") from None
    return own, version, files, total


def pack(mod_dir, files):
    """The package: files.txt and every file it names, read once and checked
    again as it is packed."""
    mod = pathlib.Path(mod_dir)
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr(LIST, (mod / LIST).read_bytes())
        for name, sha in sorted(files.items()):
            data = (mod / name).read_bytes()
            if sha256_bytes(data) != sha:
                raise Refused(f"{name} was changed after the build")
            z.writestr(name, data)
    data = out.getvalue()
    if len(data) > MAX_PACKED:
        raise Refused("the package is too large")
    return data


def unpack(zip_path, mod_dir, work, build):
    """Checks a received package whole and unpacks it into work/new. Returns
    its version. Nothing of the installed mod is touched."""
    new = pathlib.Path(work) / "new"
    shutil.rmtree(new, ignore_errors=True)
    with zipfile.ZipFile(zip_path) as z:
        infos = {i.filename: i for i in z.infolist()}
        if len(infos) != len(z.infolist()):
            raise Refused("a file is in the package twice")
        if sum(i.file_size for i in infos.values()) > MAX_UNPACKED:
            raise Refused("the package unpacks too large")
        if LIST not in infos:
            raise Refused("the package has no list of its files")
        text = z.read(LIST)
        own, version, loader, files = read_list(text.decode("utf-8"))
        if own != build:
            raise Refused(f"the package is build {own}, the host offered {build}")
        if set(infos) - {LIST} != set(files):
            raise Refused("the package and its list differ")
        for need in ("Scripts/main.lua", "coopnet/coopnet.exe", "dlls/main.dll", "enabled.txt"):
            if need not in files:
                raise Refused(f"{need} is not in the package")
        try:
            here = sha256_file(loader_path(mod_dir))
        except OSError:
            raise Refused("UE4SS.dll was not found") from None
        if here != loader:
            # main.dll only loads into the UE4SS it was linked against, and
            # that one comes with the installer.
            raise Refused("it needs another UE4SS, please use the installer")
        for name, sha in files.items():
            data = z.read(name)
            if sha256_bytes(data) != sha:
                raise Refused(f"{name} is broken")
            dest = new.joinpath(*name.split("/"))
            dest.parent.mkdir(parents=True, exist_ok=True)
            dest.write_bytes(data)
        (new / LIST).write_bytes(text)
    return version


def _move(src, dst, sleep):
    dst.parent.mkdir(parents=True, exist_ok=True)
    for i in range(MOVE_TRIES):
        try:
            os.replace(src, dst)
            return
        except PermissionError:
            if i == MOVE_TRIES - 1:
                raise
            sleep(MOVE_WAIT)


def exchange(mod_dir, work, backup, sleep=time.sleep):
    """The unpacked package in the place of the installed mod. The running
    coopnet.exe can be moved, not overwritten, so every old file is moved
    into the backup. On any error every file goes back where it was."""
    mod, new, backup = pathlib.Path(mod_dir), pathlib.Path(work) / "new", pathlib.Path(backup)
    _, _, _, files = read_list((new / LIST).read_text(encoding="utf-8"))
    incoming = list(files) + [LIST]
    old = [n for n in incoming if (mod / n).exists()]
    for top in OWN_DIRS:
        for p in (mod / top).rglob("*"):
            name = p.relative_to(mod).as_posix()
            if p.is_file() and name not in files and p.name.lower() not in PRIVATE:
                old.append(name)
    done = []           # (from, to), in order
    try:
        for name in old:
            _move(mod / name, backup / name, sleep)
            done.append((mod / name, backup / name))
        for name in incoming:
            _move(new / name, mod / name, sleep)
            done.append((new / name, mod / name))
    except OSError:
        for src, dst in reversed(done):
            _move(dst, src, sleep)
        raise


def set_ini_version(mod_dir, version):
    """update.ini tells the GitHub updater what is installed (update.py); a
    copy without one (Nexus) stays without."""
    path = pathlib.Path(mod_dir) / "update.ini"
    try:
        text = path.read_text(encoding="utf-8")
    except OSError:
        return
    path.write_text(re.sub(r"(?m)^(\s*version\s*=).*$", lambda m: m.group(1) + version, text), encoding="utf-8")


def prune_backups(mods_dir):
    root = pathlib.Path(mods_dir) / BACKUP
    old = sorted(p for p in root.glob(BACKUP_PREFIX + "*") if p.is_dir()) if root.is_dir() else []
    for p in old[:-BACKUPS_KEPT]:
        shutil.rmtree(p, ignore_errors=True)


def start_game_again(mod_dir):
    """The new coopnet.exe sees to it that the game is started once this one
    has ended (start_game, wait_and_start)."""
    exe = pathlib.Path(mod_dir) / "coopnet" / "coopnet.exe"
    flags = 0x00000008 | 0x00000200     # DETACHED_PROCESS | CREATE_NEW_PROCESS_GROUP
    subprocess.Popen([str(exe), "--startgame", str(os.getpid())], creationflags=flags, close_fds=True,
                     cwd=str(exe.parent))


def steam_running():
    """Whether Steam counts the game as running; None when it does not say."""
    try:
        import winreg
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, rf"Software\Valve\Steam\Apps\{APP_ID}") as k:
            return winreg.QueryValueEx(k, "Running")[0] != 0
    except (ImportError, OSError):
        return None


def _note(mod_dir, text):
    try:
        with open(pathlib.Path(mod_dir) / "io" / "startgame.log", "a", encoding="utf-8") as f:
            f.write(time.strftime("%H:%M:%S ") + text + "\n")
    except OSError:
        pass


def _by_shell(exe):
    subprocess.Popen(["explorer.exe", str(exe)], close_fds=True)


def start_game(pid, exe, shell=_by_shell, sleep=time.sleep, start=None):
    """coopnet.exe --startgame, started by the coopnet that is about to end
    (also by that of an older build, which knows nothing of this): hands over
    to a coopnet outside the game's processes."""
    from update import under_wine
    start = start or wait_and_start
    mod_dir = pathlib.Path(exe).parent.parent
    if not os.environ.get("COOPSYNC_STARTGAME") and not under_wine():
        mark = mod_dir / "io" / MARK
        try:
            (mod_dir / "io" / "startgame.log").unlink(missing_ok=True)
            mark.write_text(f"{int(time.time())}|{pid}\n", encoding="utf-8")
            shell(exe)
            for _ in range(int(SHELL_WAIT / 0.1)):
                if not mark.exists():
                    return
                sleep(0.1)
            mark.unlink(missing_ok=True)
            _note(mod_dir, "the Windows shell did not start coopnet, waiting here")
        except OSError as e:
            _note(mod_dir, f"not handed to the Windows shell: {e}")
            try:
                mark.unlink(missing_ok=True)
            except OSError:
                pass
    start(pid, mod_dir)


def handed_over(exe):
    """Started without arguments: the process id to wait for when start_game
    asked for it a moment ago, else None. The note is read once."""
    mark = pathlib.Path(exe).parent.parent / "io" / MARK
    try:
        at, pid = mark.read_text(encoding="utf-8").strip().split("|")
        mark.unlink()
        return int(pid) if 0 <= time.time() - int(at) <= MARK_AGE else None
    except (OSError, ValueError):
        return None


def wait_for_steam(running=steam_running, sleep=time.sleep):
    """Until Steam says the game has ended; how that went, for the log."""
    for n in range(int(STEAM_WAIT / 0.5)):
        r = running()
        if r is None:
            sleep(NO_WORD_WAIT)
            return "Steam does not say whether the game runs"
        if not r:
            return f"Steam let go of the game after {n * 0.5:.1f} s"
        sleep(0.5)
    return f"Steam still counts the game as running after {STEAM_WAIT:.0f} s"


def wait_and_start(pid, mod_dir, opener=None, sleep=time.sleep, running=steam_running, game_there=None):
    import ctypes
    from ctypes import wintypes
    k = ctypes.WinDLL("kernel32", use_last_error=True)
    k.OpenProcess.restype = wintypes.HANDLE
    k.OpenProcess.argtypes = (wintypes.DWORD, wintypes.BOOL, wintypes.DWORD)
    k.WaitForSingleObject.argtypes = (wintypes.HANDLE, wintypes.DWORD)
    k.CloseHandle.argtypes = (wintypes.HANDLE,)
    h = k.OpenProcess(0x00100000, False, pid)       # SYNCHRONIZE
    if h:
        k.WaitForSingleObject(h, 60000)
        k.CloseHandle(h)
    # The test bench starts its copies without Steam: the command to use there.
    bench = os.environ.get("COOPSYNC_STARTGAME")
    if bench:
        sleep(RESTART_WAIT)
        subprocess.Popen(bench, close_fds=True)
        return
    _note(mod_dir, wait_for_steam(running, sleep))
    sleep(RESTART_WAIT)
    # The player was quicker.
    if game_there is not None and game_there():
        _note(mod_dir, "the game runs already, not started")
        return
    _note(mod_dir, "asking Steam for the game")
    (opener or os.startfile)(RESTART_URL)


class HostUpdate:
    """Both sides for one coopnet. Hashing, packing and unpacking run in a
    thread: 24 MB would hold up everyone's game lines for about a second."""

    def __init__(self, mod_dir, io_dir, enabled=True):
        self.mod_dir, self.io_dir = mod_dir, io_dir
        # Without a mod folder (run from the sources, the bench's UDP link)
        # and without the updater (the Nexus copy) there is nothing to do.
        self.enabled = bool(mod_dir) and enabled
        self.lock = threading.Lock()
        self.events = []
        self.files = None           # host: {path: sha}, once checked
        self.package = None         # host: transfer.Chunks, shared by all guests
        self.packing = False
        self.waiting = []           # host: slots that asked
        self.rx = None              # guest: after the yes
        self.build = None           # guest: the build the host offered
        self.staged = None          # guest: version of the checked package
        self.peer = None            # guest: whom to join after the restart
        self.generation = 0         # a thread of a cancelled update says nothing
        if self.enabled:
            self.mods_dir = os.path.dirname(os.path.abspath(mod_dir))
            self.work = os.path.join(self.mods_dir, WORK)
            shutil.rmtree(self.work, ignore_errors=True)

    def emit(self, line):
        with self.lock:
            self.events.append(line.replace("\n", " ").encode("utf-8"))

    def take_events(self):
        with self.lock:
            out, self.events = self.events, []
        return out

    def _thread(self, fn):
        threading.Thread(target=fn, daemon=True).start()

    @staticmethod
    def _why(e):
        # An OSError's text names the path, and with it the Windows user.
        text = str(e) if isinstance(e, Refused) else (getattr(e, "strerror", None) or type(e).__name__)
        return " ".join(text.replace("|", "/").split())[:120]

    @property
    def busy(self):
        return self.packing or self.rx is not None

    # --- from the mod -----------------------------------------------------

    def command(self, args, slot=None):
        """selfupd|<seq>|<cmd>|...; the host's `send` has the guest's slot in
        front (`@<n>|`)."""
        cmd = args[0] if args else ""
        if cmd == "can":
            self.emit(f"selfupd|0|can|{1 if self.enabled else 0}")
        elif cmd == "info":
            self._info(args[1] if len(args) > 1 else "")
        elif cmd == "send" and slot:
            self._ask(slot)
        elif cmd == "want":
            self._want(args[1] if len(args) > 1 else "")
        elif cmd == "install":
            if self.staged:
                self.peer = args[1] if len(args) > 1 else ""
                self.emit("selfupd|0|armed")
            else:
                self.emit("selfupd|0|error|nothing to install")
        elif cmd == "cancel":
            self.cancel()

    # --- host -------------------------------------------------------------

    def _info(self, build):
        """Can this copy be offered? Asked when the game starts to host."""
        if not self.enabled:
            self.emit("selfupd|0|none|not from an installer")
            return

        def work():
            try:
                own, version, files, total = check_own(self.mod_dir, build)
            except (OSError, ValueError) as e:
                log.info(f"this copy is not offered to guests: {self._why(e)}")
                self.emit(f"selfupd|0|none|{self._why(e)}")
                return
            self.files = files
            self.emit(f"selfupd|0|info|{version}|{own}|{total}")
        self._thread(work)

    def _ask(self, slot):
        if self.files is None:
            self.emit(f"selfupd|0|senderror|{slot}|no package here")
            return
        if slot not in self.waiting:
            self.waiting.append(slot)
        if self.package is not None or self.packing:
            return
        self.packing = True

        def work():
            try:
                data = pack(self.mod_dir, self.files)
                self.package = transfer.Chunks(None, STAGE, data)
                log.info(f"packed this copy for guests: {len(data)} bytes")
            except (OSError, ValueError) as e:
                self.files = None
                log.error(f"this copy could not be packed: {self._why(e)}")
                for s in list(self.waiting):
                    self.emit(f"selfupd|0|senderror|{s}|{self._why(e)}")
                self.waiting = []
            finally:
                self.packing = False
        self._thread(work)

    def take_ready(self):
        """Host: [(slot, package)] to send now."""
        if self.package is None or not self.waiting:
            return []
        out, self.waiting = [(s, self.package) for s in self.waiting], []
        return out

    # --- guest ------------------------------------------------------------

    def _want(self, build):
        if not self.enabled:
            self.emit("selfupd|0|error|this copy was not installed by the installer")
            return
        self.cancel()
        self.build = build
        try:
            os.makedirs(self.work, exist_ok=True)
        except OSError as e:
            self.emit(f"selfupd|0|error|{self._why(e)}")
            return
        self.rx = transfer.Receiver(self.work)
        log.info(f"the host's CoopSync {build} accepted")
        self.emit("selfupd|0|wanted")

    def cancel(self):
        self.generation += 1
        self.rx = self.build = self.staged = self.peer = None

    def left(self):
        """The session ended. An update the game quits for is kept: leaving
        the session is part of quitting."""
        self.waiting = []
        if self.peer is None:
            self.cancel()

    def take_chunk(self, pkt, parsed):
        """A chunk of the package, only after the yes; returns (done, total)
        for the progress or None."""
        tid, _, n = parsed
        if self.rx is None:
            return None
        if n > MAX_CHUNKS:
            self.cancel()
            self.emit("selfupd|0|error|the package is too large")
            return None
        try:
            path = self.rx.feed(pkt)
        except transfer.Failed as e:
            self.cancel()
            self.emit(f"selfupd|0|error|{self._why(Refused(str(e)))}")
            return None
        except (ValueError, KeyError, IndexError) as e:
            log.warn(f"broken chunk of the update ignored: {e}")
            return None
        if path:
            self.rx = None
            self._check(path)
            return None
        return self.rx.progress(tid)

    def _check(self, path):
        self.emit("selfupd|0|received")
        mine, build = self.generation, self.build

        def work():
            try:
                version = unpack(path, self.mod_dir, self.work, build)
            except (OSError, ValueError, RuntimeError, zipfile.BadZipFile) as e:
                log.error(f"the host's CoopSync was not taken: {self._why(e)}")
                if mine == self.generation:
                    self.emit(f"selfupd|0|error|{self._why(e)}")
                return
            if mine != self.generation:
                return
            self.staged = version
            log.info(f"the host's CoopSync {version} ({build}) is checked and ready")
            self.emit(f"selfupd|0|ready|{version}")
        self._thread(work)

    def install(self, restart=start_game_again, sleep=time.sleep):
        """After the game has closed: the exchange, a note for the next start
        and the game again. True when there was something to do. Only an
        update the game quit for (selfupd|install)."""
        if not self.staged or self.peer is None:
            return False
        version, backup = self.staged, os.path.join(
            self.mods_dir, BACKUP, BACKUP_PREFIX + time.strftime("%Y%m%d-%H%M%S"))
        try:
            exchange(self.mod_dir, self.work, backup, sleep)
            set_ini_version(self.mod_dir, version)
            result = f"ok|{int(time.time())}|{self.peer}|{version}"
            log.info(f"CoopSync {version} installed from the host, the old one is in {backup}")
        except (OSError, ValueError) as e:
            result = f"failed|{int(time.time())}|{self.peer}|{self._why(e)}"
            log.error(f"the host's CoopSync could not be installed, the old one is back: {e}")
        try:
            with open(os.path.join(self.io_dir, AFTER), "w", encoding="utf-8", newline="\n") as f:
                f.write(result + "\n")
        except OSError as e:
            log.error(f"the next start is not told of the update: {e}")
        shutil.rmtree(self.work, ignore_errors=True)
        prune_backups(self.mods_dir)
        self.staged = self.peer = None
        try:
            restart(self.mod_dir)
        except OSError as e:
            log.error(f"could not start the game again: {e}")
        return True

