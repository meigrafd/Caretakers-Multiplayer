"""Bug reports: the logs of the last session are copied when the game closes
(the next start overwrites UE4SS.log), and a report is packed, cleaned of
personal details and posted to a Discord webhook.

For development a host can keep the reports itself: report_dir.txt in the
CoopSync folder names a folder. Its own reports are saved there, and its
guests send theirs to it as a file (session.REPORT_CAP) instead of to Discord."""
import glob
import hashlib
import io
import json
import os
import re
import shutil
import sys
import threading
import time
import urllib.request

import tls
import uuid
import zipfile
import log

TAIL = 3_000_000
# The start of a session (versions, world, who joined) was cut from long logs:
# the host's report of 2026-11-29 began an hour in. Kept along with the end.
HEAD = 200_000
TEXT_EXT = (".log", ".txt", ".xml", ".runtime-xml", ".json", ".ini")
MIN_GAP = 60
KEEP_CRASHES = 2
AGENT = "CaretakersMultiplayer (https://github.com/meigrafd/Caretakers-Multiplayer)"
# A profile folder's name up to the next path separator, spaces included
# (C:\Users\First Last\...). It stops at a quote, at a character no Windows
# file name has, and before the drive of a second path in the same line.
NAME = r"(?:(?![A-Za-z]:[\\/])[^\\/\r\n\"'<>|:*?])+"
USER_RE = re.compile(r"[A-Za-z]:[\\/]+users[\\/]+" + NAME, re.I)
# The same without a drive: \Users\<name> and ..\..\Users\<name>.
USER_REL_RE = re.compile(r"(?<![A-Za-z0-9_])[\\/]+users[\\/]+" + NAME, re.I)
# Under Proton the Linux home shows up as Z:\home\<name> or /home/<name>.
HOME_RE = re.compile(r"(?:[A-Za-z]:)?[\\/]+(?:var[\\/]+)?home[\\/]+" + NAME, re.I)
SID_RE = re.compile(r"7656119\d{10}")
CRASH_ID_RE = re.compile(r"<(MachineId|LoginId|EpicAccountId|UserName|ComputerName|MachineName|UserDescription)>[^<]*</\1>")
LOCAL_FILE = "report_dir.txt"
# The file name a report has in a folder and on its way to the host.
FILE_RE = re.compile(r"report-[\w-]{1,40}-\w{1,20}\.zip")
IP_RE = re.compile(r"(?<![\d.])(?!0\.0\.0\.0|127\.)(?:\d{1,3}\.){3}\d{1,3}(?![\d.])")


class Paths:
    def __init__(self, io_dir, localappdata):
        io_dir = os.path.abspath(io_dir)
        self.io_name = os.path.basename(io_dir)
        self.io_dir = io_dir
        self.mod_dir = os.path.dirname(os.path.dirname(io_dir))
        self.ue4ss_dir = os.path.dirname(os.path.dirname(self.mod_dir))
        self.ue4ss_log = os.path.join(self.ue4ss_dir, "UE4SS.log")
        self.coopsync_log = os.path.join(self.mod_dir, f"coopsync_{self.io_name}.log")
        self.coopnet_log = os.path.join(io_dir, "coopnet.log")
        # Each start moves the last run's log here (main.lua, coopnet.py).
        self.coopsync_prev = os.path.join(self.mod_dir, f"coopsync_{self.io_name}.prev.log")
        self.coopnet_prev = os.path.join(io_dir, "coopnet.prev.log")
        # Crash crumbs (crumb.lua): unbuffered, so after a hard crash they hold
        # what the buffered coopsync log lost. Rotated at each start like the log.
        self.crumb_log = os.path.join(self.mod_dir, f"coopsync_{self.io_name}.crumb.log")
        self.crumb_prev = os.path.join(self.mod_dir, f"coopsync_{self.io_name}.crumb.prev.log")
        self.crashes = os.path.join(localappdata, "Voyage", "Saved", "Crashes")
        reports = os.path.join(self.mod_dir, "reports", self.io_name)
        self.last_dir = os.path.join(reports, "last")
        self.now_dir = os.path.join(reports, "now")


def crashed(exit_code, crash_dir, ue4ss_dump):
    return bool(crash_dir or ue4ss_dump) or exit_code not in (None, 0)


def _newest(paths, since):
    fresh = [p for p in paths if os.path.getmtime(p) >= since]
    return max(fresh, key=os.path.getmtime) if fresh else None


def snapshot(paths, dest, since, exit_code=None, names=()):
    shutil.rmtree(dest, ignore_errors=True)
    os.makedirs(dest, exist_ok=True)
    for src in (paths.ue4ss_log, paths.coopsync_log, paths.coopnet_log, paths.crumb_log):
        try:
            shutil.copy2(src, dest)
        except OSError:
            pass
    crash = _newest(glob.glob(os.path.join(paths.crashes, "UECC-*")), since) if os.path.isdir(paths.crashes) else None
    if crash:
        shutil.copytree(crash, os.path.join(dest, "crash"), dirs_exist_ok=True)
    dump = _newest(glob.glob(os.path.join(paths.ue4ss_dir, "crash_*.dmp")), since)
    if dump:
        shutil.copy2(dump, dest)
    info = {"time": time.time(), "since": since, "exit_code": exit_code,
            "crashed": crashed(exit_code, crash, dump),
            "crash_dir": os.path.basename(crash) if crash else None, "sent": False,
            "names": list(names)}
    with open(os.path.join(dest, "info.json"), "w", encoding="utf-8") as f:
        json.dump(info, f)
    return info


def add_previous(paths, dest):
    """The last run goes along as prev/ until it has reached Discord once: a player
    who restarted after the problem sent a report without it (report 2026-12-05)."""
    try:
        with open(os.path.join(paths.last_dir, "info.json"), encoding="utf-8") as f:
            info = json.load(f)
    except (OSError, ValueError):
        return None
    if info.get("uploaded"):
        return None
    shutil.copytree(paths.last_dir, os.path.join(dest, "prev"), dirs_exist_ok=True)
    return info


def prune(paths, keep=KEEP_CRASHES):
    """Each crash leaves a UE4SS dump (~60 MB) and a crash folder of the game's;
    only the newest are kept, the reports never read older ones."""
    dumps = glob.glob(os.path.join(paths.ue4ss_dir, "crash_*.dmp"))
    dirs = glob.glob(os.path.join(paths.crashes, "UECC-*")) if os.path.isdir(paths.crashes) else []
    removed = 0
    for group in (dumps, dirs):
        for old in sorted(group, key=os.path.getmtime, reverse=True)[keep:]:
            try:
                shutil.rmtree(old) if os.path.isdir(old) else os.remove(old)
                removed += 1
            except OSError:
                pass
    return removed


def recover_unsaved(paths):
    """The last run ended without a snapshot (power cut, coopnet killed): its
    logs, moved aside at this start, become last. UE4SS.log is gone by then."""
    prev = [p for p in (paths.coopsync_prev, paths.coopnet_prev, paths.crumb_prev) if os.path.exists(p)]
    if not prev:
        return None
    # No snapshot at all: the first start after updating from a version
    # without reports, not a crash.
    try:
        with open(os.path.join(paths.last_dir, "info.json"), encoding="utf-8") as f:
            saved_at = json.load(f).get("time", 0)
    except (OSError, ValueError):
        return None
    # coopnet writes its last lines just after the snapshot.
    newest = max(os.path.getmtime(p) for p in prev)
    if newest <= saved_at + 30:
        return None
    shutil.rmtree(paths.last_dir, ignore_errors=True)
    os.makedirs(paths.last_dir, exist_ok=True)
    for p in prev:
        shutil.copy2(p, paths.last_dir)
    info = {"time": time.time(), "since": None, "exit_code": None, "crashed": True,
            "crash_dir": None, "sent": False, "partial": True}
    with open(os.path.join(paths.last_dir, "info.json"), "w", encoding="utf-8") as f:
        json.dump(info, f)
    return info


def steamapps_of(paths):
    """<SteamLibrary>/steamapps above .../common/Voyage/Voyage/Binaries/Win64/ue4ss."""
    d = paths.ue4ss_dir
    for _ in range(6):
        d = os.path.dirname(d)
    return d


def environment(paths, steamapps=None):
    """The game's Steam build and the UE4SS version, for the report header."""
    acf = os.path.join(steamapps or steamapps_of(paths), "appmanifest_1783560.acf")
    try:
        with open(acf, encoding="utf-8", errors="replace") as f:
            m = re.search(r'"buildid"\s+"(\d+)"', f.read())
        build = m.group(1) if m else "?"
    except OSError:
        build = "?"
    try:
        with open(paths.ue4ss_log, encoding="utf-8", errors="replace") as f:
            m = re.search(r"UE4SS - (v[\w.\-]+)", f.read(4000))
        ue4ss = m.group(1) if m else "?"
    except OSError:
        ue4ss = "?"
    return f"build={build} ue4ss={ue4ss}"


def platform():
    """os=windows build=N, or os=linux wine=X under Proton (Wine's ntdll exports wine_get_version)."""
    import ctypes
    try:
        get = ctypes.WinDLL("ntdll").wine_get_version
    except (OSError, AttributeError):
        win = getattr(sys, "getwindowsversion", None)
        return f"os=windows build={win().build}" if win else "os=?"
    get.restype = ctypes.c_char_p
    return f"os=linux wine={get().decode('ascii', 'replace')}"


def gamepads():
    """pads=N: XInput controllers plugged in (a controller can keep the game's menus
    from taking the mouse and keyboard; player report 2026-12-02)."""
    import ctypes
    try:
        xi = ctypes.WinDLL("xinput1_4")
    except OSError:
        return "pads=?"
    state = ctypes.create_string_buffer(16)
    return f"pads={sum(1 for i in range(4) if xi.XInputGetState(i, state) == 0)}"


def own_names():
    """This computer's account and machine name, as (value, tag): many use
    their real name for them (user 2026-12-08), so they go from a report
    wherever they stand, not only in a profile path. Under 3 letters they
    would hit ordinary words and are left."""
    out = []
    for key, tag in (("USERNAME", "<user>"), ("COMPUTERNAME", "<pc>")):
        v = (os.environ.get(key) or "").strip()
        if len(v) >= 3:
            out.append((v, tag))
    home = os.path.basename((os.environ.get("USERPROFILE") or "").rstrip("\\/"))
    if len(home) >= 3 and all(home.lower() != v.lower() for v, _ in out):
        out.append((home, "<user>"))
    return out


def scrub(text, names, own=None):
    text = USER_RE.sub("<user>", text)
    text = USER_REL_RE.sub("<user>", text)
    text = HOME_RE.sub("<home>", text)
    text = SID_RE.sub(lambda m: "sid-" + hashlib.sha256(m.group().encode()).hexdigest()[:8], text)
    text = CRASH_ID_RE.sub(r"<\1></\1>", text)
    text = IP_RE.sub("<ip>", text)
    for i, name in enumerate(names):
        if len(name) >= 3:
            text = text.replace(name, f"<player{i + 1}>")
    for value, tag in (own_names() if own is None else own):
        text = re.sub(r"(?<![A-Za-z0-9])" + re.escape(value) + r"(?![A-Za-z0-9])", tag, text, flags=re.I)
    return text


def build_zip(src_dir, names, extra=()):
    """The report as a zip of the text files, each scrubbed, and the names of
    the other files, which stay on this computer: a minidump holds the profile
    path and more (ASCII and UTF-16) that scrub() never sees. extra: more
    (name, bytes) for the zip, already clean."""
    texts, kept = [], []
    for root, _, files in os.walk(src_dir):
        for name in sorted(files):
            path = os.path.join(root, name)
            arc = os.path.relpath(path, src_dir).replace(os.sep, "/")
            if name.lower().endswith(TEXT_EXT):
                size = os.path.getsize(path)
                with open(path, "rb") as f:
                    if size <= TAIL:
                        data = f.read()
                    else:
                        head = f.read(HEAD)
                        f.seek(size - (TAIL - HEAD))
                        data = head + f"\n[... {size - TAIL} bytes left out ...]\n".encode() + f.read()
                texts.append((arc, scrub(data.decode("utf-8", "replace"), names).encode("utf-8")))
            else:
                kept.append(arc)
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        for arc, data in list(texts) + list(extra):
            z.writestr(arc, data)
    return buf.getvalue(), sorted(kept)


def load_local_dir(mod_dir):
    """The folder report_dir.txt in the CoopSync folder names, made if need be;
    None without the file (every player's normal case)."""
    try:
        with open(os.path.join(mod_dir, LOCAL_FILE), encoding="utf-8-sig") as f:
            path = f.read().strip().strip('"')
    except (OSError, ValueError):
        return None
    if not path:
        return None
    try:
        os.makedirs(path, exist_ok=True)
    except OSError as e:
        log.error(f"the report folder of {LOCAL_FILE} cannot be made: {e}")
        return None
    return path


def save_local(folder, name, data):
    final = os.path.join(folder, name)
    tmp = final + ".part"
    with open(tmp, "wb") as f:
        f.write(data)
    os.replace(tmp, final)
    return final


def load_webhook():
    path = os.path.join(os.path.dirname(os.path.abspath(__file__)), "webhook.txt")
    try:
        with open(path, encoding="utf-8") as f:
            return f.read().strip() or None
    except OSError:
        return os.environ.get("COOPNET_WEBHOOK") or None


def http_post(url, body, content_type):
    req = urllib.request.Request(url, data=body, method="POST",
                                 headers={"Content-Type": content_type, "User-Agent": AGENT})
    with urllib.request.urlopen(req, timeout=30, context=tls.context()) as r:
        r.read()


def multipart(payload, filename, data):
    boundary = uuid.uuid4().hex
    head = (f'--{boundary}\r\nContent-Disposition: form-data; name="payload_json"\r\n'
            f'Content-Type: application/json\r\n\r\n{json.dumps(payload)}\r\n'
            f'--{boundary}\r\nContent-Disposition: form-data; name="files[0]"; filename="{filename}"\r\n'
            'Content-Type: application/zip\r\n\r\n').encode("utf-8")
    return head + data + f"\r\n--{boundary}--\r\n".encode(), f"multipart/form-data; boundary={boundary}"


def _thread(fn):
    t = threading.Thread(target=fn, daemon=True)
    t.start()
    return t


class Sender:
    """report|<seq>|send|<id>|<now|last>|<names>|<header>|<text> and
    report|<seq>|dismiss and report|<seq>|names|<a,b> from Lua; answers report|0|sent|failed|disabled."""

    def __init__(self, webhook, paths, session_start, post=http_post, spawn=_thread, clock=time.monotonic, transport=lambda: "?",
                 local_dir=None):
        self.webhook, self.paths, self.session_start = webhook, paths, session_start
        # Where reports are kept instead of posted (load_local_dir), and the
        # question whether this game's host keeps them (set by coopnet): then
        # a report goes there as a file, handed over by take_files().
        self.local_dir = local_dir
        self.to_host = lambda: False
        self.files = []
        self.transport = transport
        self.post, self.spawn, self.clock = post, spawn, clock
        self.events, self.lock = [], threading.Lock()
        # The staging folders (now/, last/) are shared: one build at a time,
        # and the end-of-game snapshot waits for a build in progress.
        # Uploads stay parallel (the lock is released before the post).
        self.build_lock = threading.Lock()
        self.done_ids, self.last_send = set(), None
        self.threads = []
        # Every name seen this session; a "last" report is sent after the
        # other player has left and Lua no longer knows theirs.
        self.names = set()

    def _event(self, line):
        with self.lock:
            self.events.append(line.encode("utf-8"))

    def take_events(self):
        with self.lock:
            out, self.events = self.events, []
        return out

    def enabled(self):
        return bool(self.webhook or self.local_dir or self.to_host())

    def take_files(self):
        """Reports for the host: [(file name, zip bytes)]."""
        with self.lock:
            out, self.files = self.files, []
        return out

    def _info_path(self):
        return os.path.join(self.paths.last_dir, "info.json")

    def _last_info(self):
        try:
            with open(self._info_path(), encoding="utf-8") as f:
                return json.load(f)
        except (OSError, ValueError):
            return None

    def _mark_sent(self, uploaded=False, run=None):
        """run: the time of the last run that was packed; a newer run saved
        meanwhile (the game ended during the upload) stays pending."""
        info = self._last_info()
        if info and (run is None or info.get("time") == run):
            info["sent"] = True
            info["uploaded"] = info.get("uploaded") or uploaded
            with open(self._info_path(), "w", encoding="utf-8") as f:
                json.dump(info, f)

    def save_last(self, exit_code):
        """The session's logs when the game has closed; waits for a report
        that is building from the same folders."""
        with self.build_lock:
            return snapshot(self.paths, self.paths.last_dir, self.session_start, exit_code, sorted(self.names))

    def pending(self):
        info = self._last_info()
        if not info or info.get("sent"):
            return None
        return f"report|0|pending|{1 if info.get('crashed') else 0}|{int(info.get('time', 0))}".encode()

    def wait(self, timeout):
        """Lets a report sent just before the game closed finish uploading."""
        end = time.monotonic() + timeout
        for t in self.threads:
            if t is not None:
                t.join(max(0, end - time.monotonic()))

    def command(self, args):
        if args[:1] == ["dismiss"]:
            self._mark_sent()
            return
        if args[:1] == ["names"] and len(args) > 1:
            self.names.update(n for n in args[1].split(",") if n)
            return
        if args[:1] != ["send"] or len(args) < 6:
            return
        rid, which, names, header, text = args[1], args[2], args[3], args[4], "|".join(args[5:])
        if not re.fullmatch(r"[\w-]{1,40}", rid):
            return
        if not self.enabled():
            self._event("report|0|disabled")
            return
        if rid in self.done_ids:
            return
        # The other game's request comes with the report it belongs to.
        peer = which == "peer"
        now = self.clock()
        if not peer and self.last_send is not None and now - self.last_send < MIN_GAP:
            self._event(f"report|0|failed|{rid}|too soon")
            return
        self.done_ids.add(rid)
        if not peer:
            self.last_send = now
        which = "now" if peer else which
        self.threads = [t for t in self.threads if t is not None and t.is_alive()]
        self.threads.append(self.spawn(lambda: self._send(rid, which, [n for n in names.split(",") if n], header, text)))

    def _send(self, rid, which, names, header, text):
        try:
            with self.build_lock:
                if which == "last" and not os.path.isdir(self.paths.last_dir):
                    which = "now"
                prev, run = None, None
                if which == "last":
                    src, info = self.paths.last_dir, self._last_info() or {}
                    run = info.get("time")
                else:
                    src = self.paths.now_dir
                    info = snapshot(self.paths, src, self.session_start)
                    prev = add_previous(self.paths, src)
                    if prev:
                        run = prev.get("time")
                        info = dict(info, names=info.get("names", []) + prev.get("names", []))
                names = names + [n for n in sorted(self.names) + info.get("names", []) if n not in names]
                role = (re.search(r"role=(\w+)", header) or [None, self.paths.io_name])[1]
                content = (f"**Bug report {rid}** ({which}, crash: {'yes' if info.get('crashed') else 'no'})\n"
                           f"{scrub(header, names)} net={self.transport()} {environment(self.paths)} {platform()} {gamepads()}\n> {scrub(text.strip(), names) or '(no text)'}")
                if prev:
                    content += f"\nPrevious run in prev/ (crash: {'yes' if prev.get('crashed') else 'no'})"
                # The message goes into the zip too: a report kept in a folder has no Discord post.
                data, kept = build_zip(src, names, [("message.txt", content.encode("utf-8"))])
            if kept:
                content += f"\nNot sent (kept on this computer): {', '.join(kept)}"
            name = f"report-{rid}-{role}.zip"
            if self.local_dir:
                where = save_local(self.local_dir, name, data)
                log.info(f"bug report {rid} saved in {where}")
            elif self.to_host():
                with self.lock:
                    self.files.append((name, data))
                log.info(f"bug report {rid} goes to the host")
            else:
                body, ctype = multipart({"content": content[:2000], "allowed_mentions": {"parse": []}}, name, data)
                self.post(self.webhook, body, ctype)
        except Exception as e:  # network, disk, Discord: the player only needs to know it failed
            self.done_ids.discard(rid)
            self.last_send = None
            log.error(f"bug report {rid} failed: {e}")
            detail = re.sub(r"[|\r\n]+", "/", str(e))[:120]
            self._event(f"report|0|failed|{rid}|{detail}")
            return
        if run is not None:
            with self.build_lock:
                self._mark_sent(uploaded=True, run=run)
        log.info(f"bug report {rid} sent ({len(data)} bytes)")
        self._event(f"report|0|sent|{rid}")
