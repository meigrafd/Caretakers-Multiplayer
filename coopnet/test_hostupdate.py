"""CoopSync from the host (hostupdate.py): what is packed, what is taken, the
exchange of the files, and the whole way between two coopnets."""
import hashlib
import io
import os
import pathlib
import re
import time
import zipfile

import pytest

import coopnet
import hostupdate
import session
import transfer
import update
import wire
from test_bridge import _in, _lua, _run, _session

LOADER = b"UE4SS"


def _sha(data):
    return hashlib.sha256(data).hexdigest()


def _install(root, build, version, extra=None, ini=True):
    """A mod folder as the installer leaves it, with what a player's has besides."""
    mod = root / "ue4ss" / "Mods" / "CoopSync"
    files = {"Scripts/main.lua": b"-- main " + build.encode(), "Scripts/buildid.lua": b'return "%s"\n' % build.encode(),
             "coopnet/coopnet.exe": b"exe " + build.encode() * 2000, "coopnet/lib/x.pyd": b"lib",
             "dlls/main.dll": b"dll " + build.encode(), "enabled.txt": b""}
    files.update(extra or {})
    for name, data in files.items():
        p = mod / name
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_bytes(data)
    (root / "ue4ss" / "UE4SS.dll").write_bytes(LOADER)
    (mod / "files.txt").write_text(hostupdate.write_list(build, version, _sha(LOADER), {n: _sha(d) for n, d in files.items()}),
                                   encoding="utf-8")
    if ini:
        (mod / "update.ini").write_text(f"[update]\nversion={version}\nenabled=1\n", encoding="utf-8")
    (mod / "coopnet" / "webhook.txt").write_text("secret of " + build, encoding="utf-8")
    (mod / "io" / "main").mkdir(parents=True)
    (mod / "io" / "main" / "state.json").write_text("{}", encoding="utf-8")
    (mod / "coopsync_main.log").write_text("log", encoding="utf-8")
    return mod


def _wait(u, word, seconds=10):
    end, seen = time.monotonic() + seconds, []
    while time.monotonic() < end:
        seen += [e.decode("utf-8") for e in u.take_events()]
        for e in seen:
            if e.startswith(f"selfupd|0|{word}"):
                return e
        time.sleep(0.005)
    raise AssertionError(f"no {word}: {seen}")


def _package(mod):
    _, _, files, _ = hostupdate.check_own(mod, None)
    return hostupdate.pack(mod, files)


def _tree(mod):
    return {p.relative_to(mod).as_posix(): p.read_bytes() for p in mod.rglob("*") if p.is_file()}


# --- frozen --------------------------------------------------------------------

def test_the_form_every_build_must_keep():
    """Two different builds talk here. A change that breaks this test locks
    every player of an older build out of updating from a host: do not adapt
    the test, add a new way (hostupdate.OFFER) beside this one."""
    assert (hostupdate.OFFER, hostupdate.STAGE, hostupdate.LIST) == ("1", "coopsync.zip", "files.txt")
    data = b"x" * 1000
    src = transfer.Chunks(None, hostupdate.STAGE, data)
    assert re.fullmatch("[0-9a-f]{8}", src.tid)
    sha1 = hashlib.sha1(data).hexdigest()
    assert src.line(1) == b"file|" + src.tid.encode() + b"|1|2|" + sha1.encode() + b"|coopsync.zip|" + b"eHh4" * 73 + b"eA=="
    # A build with other chunk sizes must be readable too: the count is the sender's.
    assert transfer.parse(b"file|aa|0|1|d|coopsync.zip|eA==") == ("aa", 0, 1)
    text = "build abc123\nversion 0.3.36\nue4ss " + "e" * 64 + "\nsomething new\n" + "a" * 64 + " Scripts/main.lua\n"
    assert hostupdate.read_list(text) == ("abc123", "0.3.36", "e" * 64, {"Scripts/main.lua": "a" * 64})


def test_lines_between_builds_are_never_coded():
    """The codec may change between builds: hello, the refusal with the offer
    and the answer to it go as plain text."""
    for kind in (b"hello|", b"welcome|", b"refused|", b"cupd|"):
        assert kind in session.NO_ZIP
    # A shipped dictionary is never changed (wire.py).
    assert hashlib.sha256(wire.ZDICTS[1]).hexdigest()[:16] == "1eeff4bafc3b238f"


# --- host ----------------------------------------------------------------------

def test_the_package_has_the_listed_files_and_nothing_private(tmp_path):
    mod = _install(tmp_path, "hostbuild", "0.3.36")
    names = zipfile.ZipFile(io.BytesIO(_package(mod))).namelist()
    assert sorted(names) == ["Scripts/buildid.lua", "Scripts/main.lua", "coopnet/coopnet.exe", "coopnet/lib/x.pyd",
                             "dlls/main.dll", "enabled.txt", "files.txt"]


@pytest.mark.parametrize("name", ["coopnet/webhook.txt", "coopnet/WebHook.TXT", "io/main/state.json", "update.ini",
                                  "Scripts/../../x.lua", "coopnet/../../../x", "C:/x", "/x", "Scripts/sub/x.lua", "dlls/other.dll"])
def test_a_list_never_names_anything_else(name):
    with pytest.raises(hostupdate.Refused):
        hostupdate.write_list("b", "1", "e" * 64, {name: "a" * 64})
    with pytest.raises(hostupdate.Refused):
        hostupdate.read_list(f"build b\nversion 1\nue4ss {'e' * 64}\n{'a' * 64} {name}\n")


def test_a_changed_copy_is_not_offered(tmp_path):
    mod = _install(tmp_path, "hostbuild", "0.3.36")
    u = hostupdate.HostUpdate(str(mod), str(mod / "io" / "main"))
    u.command(["info", "hostbuild"])
    assert _wait(u, "info").split("|")[3:5] == ["0.3.36", "hostbuild"]
    u.command(["info", "another"])
    assert "the list is of build" in _wait(u, "none")
    (mod / "Scripts" / "main.lua").write_bytes(b"-- edited")
    u.command(["info", "hostbuild"])
    assert "Scripts/main.lua was changed" in _wait(u, "none")


def test_without_the_updater_nothing_is_offered_or_taken(tmp_path):
    mod = _install(tmp_path, "hostbuild", "0.3.36", ini=False)
    u = hostupdate.HostUpdate(str(mod), str(mod / "io" / "main"), enabled=False)
    u.command(["can"])
    u.command(["info", "hostbuild"])
    u.command(["want", "x"])
    assert [e.split(b"|")[2] for e in u.take_events()] == [b"can", b"none", b"error"]
    assert u.rx is None


# --- guest ---------------------------------------------------------------------

def _guest(tmp_path, data, build="hostbuild"):
    """A guest's coopnet that said yes and got data as the package."""
    mod = _install(tmp_path, "guestbuild", "0.3.35", {"Scripts/old_module.lua": b"-- gone in the new build"})
    u = hostupdate.HostUpdate(str(mod), str(mod / "io" / "main"))
    u.command(["want", build])
    for line in transfer.Chunks(None, hostupdate.STAGE, data):
        u.take_chunk(line, transfer.parse(line))
    return mod, u


def _host_package(tmp_path, **kw):
    return _package(_install(tmp_path / "host", "hostbuild", "0.3.36", **kw))


def _repack(data, change):
    files = {i.filename: zipfile.ZipFile(io.BytesIO(data)).read(i) for i in zipfile.ZipFile(io.BytesIO(data)).infolist()}
    change(files)
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w") as z:
        for n, d in files.items():
            z.writestr(n, d)
    return out.getvalue()


def test_the_files_are_exchanged_after_the_game_and_only_then(tmp_path):
    mod, u = _guest(tmp_path / "guest", _host_package(tmp_path))
    before = _tree(mod)
    assert _wait(u, "ready") == "selfupd|0|ready|0.3.36"
    assert _tree(mod) == before
    started = []
    # The game closed without the player's way through the question: nothing.
    assert u.install(restart=started.append) is False and _tree(mod) == before
    u.command(["install", "76561190000000001"])
    _wait(u, "armed")
    u.left()                                    # quitting the game leaves the session
    assert u.install(restart=started.append) is True and started == [str(mod)]
    after = _tree(mod)
    assert after["Scripts/buildid.lua"] == b'return "hostbuild"\n' and after["dlls/main.dll"] == b"dll hostbuild"
    assert "Scripts/old_module.lua" not in after        # a module the new build does not have
    # The player's own stays: the webhook, the logs, io.
    assert after["coopnet/webhook.txt"] == b"secret of guestbuild"
    assert after["io/main/state.json"] == b"{}" and after["coopsync_main.log"] == b"log"
    # The GitHub updater goes by update.ini: the rest of it is kept.
    assert after["update.ini"].split() == [b"[update]", b"version=0.3.36", b"enabled=1"]
    how, at, peer, version = after["io/main/after_update.txt"].decode().strip().split("|")
    assert (how, peer, version) == ("ok", "76561190000000001", "0.3.36") and abs(int(at) - time.time()) < 60
    backup = next((mod.parent / ".coop-backup").iterdir())
    assert (backup / "Scripts" / "main.lua").read_bytes() == b"-- main guestbuild"
    assert (backup / "Scripts" / "old_module.lua").exists() and not (backup / "coopnet" / "webhook.txt").exists()
    assert not (mod.parent / ".coop-update").exists()
    hostupdate.check_own(mod, "hostbuild")              # and it can be offered on


def test_a_file_that_is_held_puts_everything_back(tmp_path, monkeypatch):
    mod, u = _guest(tmp_path / "guest", _host_package(tmp_path))
    _wait(u, "ready")
    u.command(["install", "lan:1.2.3.4:47020"])
    before = _tree(mod)
    real = os.replace

    def held(src, dst):
        if pathlib.Path(src).name == "main.dll" and ".coop-update" not in str(src) and ".coop-backup" not in str(src):
            raise PermissionError(13, "in use", str(src))
        real(src, dst)
    monkeypatch.setattr(hostupdate.os, "replace", held)
    naps, started = [], []
    assert u.install(restart=started.append, sleep=naps.append) is True
    assert len(naps) == hostupdate.MOVE_TRIES - 1       # the game lets go of its DLL late
    after = _tree(mod)
    note = after.pop("io/main/after_update.txt").decode().strip().split("|")
    assert after == before
    assert note[0] == "failed" and note[2:] == ["lan:1.2.3.4:47020", "in use"]
    assert started == [str(mod)]


@pytest.mark.parametrize("change,why", [
    (lambda f: f.update({"Scripts/main.lua": b"other"}), "Scripts/main.lua is broken"),
    (lambda f: f.update({"Scripts/more.lua": b"x"}), "the package and its list differ"),
    (lambda f: f.update({"../evil.lua": b"x"}), "the package and its list differ"),
    (lambda f: f.pop("dlls/main.dll"), "the package and its list differ"),
    (lambda f: f.pop("files.txt"), "no list"),
    (lambda f: f.update({"files.txt": f["files.txt"].replace(b"build hostbuild", b"build someother")}), "the host offered"),
    (lambda f: f.update({"files.txt": re.sub(rb"ue4ss \w+", b"ue4ss " + b"0" * 64, f["files.txt"])}), "please use the installer"),
])
def test_a_package_that_is_not_right_is_refused_whole(tmp_path, change, why):
    mod, u = _guest(tmp_path / "guest", _repack(_host_package(tmp_path), change))
    before = _tree(mod)
    assert why in _wait(u, "error")
    u.command(["install", "x"])
    assert u.install(restart=None) is False and _tree(mod) == before


def test_garbage_instead_of_a_package(tmp_path):
    mod, u = _guest(tmp_path, b"no zip at all")
    _wait(u, "error")
    assert u.staged is None


def test_a_package_without_end_is_not_collected(tmp_path):
    mod = _install(tmp_path, "guestbuild", "0.3.35")
    u = hostupdate.HostUpdate(str(mod), str(mod / "io" / "main"))
    u.command(["want", "hostbuild"])
    line = b"file|aa|0|%d|d|coopsync.zip|eA==" % (hostupdate.MAX_CHUNKS + 1)
    assert u.take_chunk(line, transfer.parse(line)) is None
    assert "too large" in _wait(u, "error") and u.rx is None


def test_a_cancelled_update_says_nothing_more(tmp_path):
    mod, u = _guest(tmp_path / "guest", _host_package(tmp_path))
    u.command(["cancel"])
    time.sleep(0.3)
    u.command(["install", "x"])
    assert u.install(restart=None) is False
    assert not any(e.startswith(b"selfupd|0|ready") for e in u.take_events())


def test_two_old_copies_are_kept(tmp_path):
    root = tmp_path / ".coop-backup"
    for n in ("CoopSync-20260101-000000", "CoopSync-20260102-000000", "CoopSync-20260103-000000", "20260101-000000"):
        (root / n).mkdir(parents=True)
    hostupdate.prune_backups(tmp_path)
    assert sorted(p.name for p in root.iterdir()) == ["20260101-000000", "CoopSync-20260102-000000", "CoopSync-20260103-000000"]


# --- the whole way -------------------------------------------------------------

def test_from_the_host_to_the_guest_over_the_link(tmp_path):
    a, b = _session(tmp_path)
    try:
        host = _install(tmp_path / "h", "hostbuild", "0.3.36", {"coopnet/big.pyd": os.urandom(300_000)})
        guest = _install(tmp_path / "g", "guestbuild", "0.3.35")
        a.hostupdate = hostupdate.HostUpdate(str(host), str(host / "io" / "main"))
        b.hostupdate = hostupdate.HostUpdate(str(guest), str(guest / "io" / "main"))
        _lua(a, "selfupd|5|info|hostbuild")
        assert _run(a, b, lambda: "selfupd|0|info|0.3.36|hostbuild|" in _in(a), seconds=10)
        # Unasked: acknowledged, nothing taken.
        _lua(a, "@2|selfupd|6|send")
        assert _run(a, b, lambda: "selfupd|0|sent|2" in _in(a), seconds=20)
        assert "selfupd|" not in _in(b) and not (guest.parent / ".coop-update").exists()
        _lua(b, "selfupd|5|want|hostbuild")
        assert _run(a, b, lambda: "selfupd|0|wanted" in _in(b), seconds=5)
        _lua(a, "@2|selfupd|7|send")
        assert _run(a, b, lambda: "selfupd|0|ready|0.3.36" in _in(b), seconds=20)
        assert "selfupd|0|progress|" in _in(b) and "filesent|" not in _in(a) and "savefile|" not in _in(b)
        _lua(b, "selfupd|8|install|udp")
        _lua(b, "steam|9|leave")
        assert _run(a, b, lambda: "selfupd|0|armed" in _in(b), seconds=5)
        b.step()
        assert b.hostupdate.install(restart=lambda m: None) is True
        assert (guest / "Scripts" / "main.lua").read_bytes() == b"-- main hostbuild"
    finally:
        a.link.sock.close()
        b.link.sock.close()


def test_a_guest_cannot_make_anybody_send(tmp_path):
    a, b = _session(tmp_path)
    try:
        _lua(b, "@1|selfupd|5|send")
        _lua(b, "selfupd|6|send")
        assert not _run(a, b, lambda: a.outgoing or b.outgoing, seconds=0.5)
    finally:
        a.link.sock.close()
        b.link.sock.close()


# --- the game again ------------------------------------------------------------

def _mod(tmp_path):
    exe = tmp_path / "CoopSync" / "coopnet" / "coopnet.exe"
    exe.parent.mkdir(parents=True)
    (tmp_path / "CoopSync" / "io").mkdir()
    return exe


@pytest.fixture
def no_bench(monkeypatch):
    monkeypatch.delenv("COOPSYNC_STARTGAME", raising=False)
    monkeypatch.setattr(update, "under_wine", lambda: False)


def test_the_one_that_waits_is_started_by_the_shell(tmp_path, no_bench):
    # A process of the game's own tree keeps Steam saying "already running".
    exe, got, here = _mod(tmp_path), [], []

    def shell(path):
        assert path == exe
        got.append(hostupdate.handed_over(exe))
    hostupdate.start_game(4711, exe, shell=shell, sleep=lambda s: None, start=lambda *a: here.append(a))
    assert got == [4711] and here == []
    assert hostupdate.handed_over(exe) is None          # read once


def test_without_the_shell_it_waits_here(tmp_path, no_bench):
    exe, here = _mod(tmp_path), []

    def broken(path):
        raise OSError("no explorer")
    for shell in (lambda path: None, broken):
        hostupdate.start_game(4711, exe, shell=shell, sleep=lambda s: None, start=lambda *a: here.append(a))
        assert hostupdate.handed_over(exe) is None
    assert here == [(4711, exe.parent.parent)] * 2


def test_coopnet_started_by_hand_starts_no_game(tmp_path):
    exe = _mod(tmp_path)
    assert hostupdate.handed_over(exe) is None
    (exe.parent.parent / "io" / hostupdate.MARK).write_text(f"{int(time.time()) - 3600}|4711\n", encoding="utf-8")
    assert hostupdate.handed_over(exe) is None


def test_steam_is_asked_only_once_it_let_go(tmp_path, no_bench):
    mod, did = _mod(tmp_path).parent.parent, []
    says = iter([True, True, True, False])

    def running():
        did.append("look")
        return next(says)
    hostupdate.wait_and_start(0, mod, opener=did.append, sleep=lambda s: None, running=running)
    assert did == ["look"] * 4 + [hostupdate.RESTART_URL]


def test_no_word_from_steam_waits_a_fixed_time(tmp_path, no_bench):
    mod, naps, did = _mod(tmp_path).parent.parent, [], []
    hostupdate.wait_and_start(0, mod, opener=did.append, sleep=naps.append, running=lambda: None)
    assert sum(naps) >= hostupdate.NO_WORD_WAIT and did == [hostupdate.RESTART_URL]


def test_a_game_the_player_started_is_left_alone(tmp_path, no_bench):
    mod, did = _mod(tmp_path).parent.parent, []
    hostupdate.wait_and_start(0, mod, opener=did.append, sleep=lambda s: None, running=lambda: True, game_there=lambda: True)
    assert did == []
