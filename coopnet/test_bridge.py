import os
import random
import time

import coopnet


class LossyLink(coopnet.UdpLink):
    """Drops datagrams on their way out, whatever they carry."""

    def __init__(self, listen, peer, loss):
        super().__init__(listen, peer)
        rng = random.Random(listen)
        self.loss = (lambda data: rng.random() < loss) if loss else None


def _pair(tmp_path, loss=0.0):
    """Two bridges; a is the game the other one points at (the host)."""
    a_dir, b_dir = tmp_path / "a", tmp_path / "b"
    a_dir.mkdir()
    b_dir.mkdir()
    a = coopnet.Bridge(str(a_dir), LossyLink(47101, "127.0.0.1:47102", loss), str(tmp_path / "save_a"))
    b = coopnet.Bridge(str(b_dir), LossyLink(47102, "127.0.0.1:47101", loss), str(tmp_path / "save_b"))
    return a, b


def _run(a, b, until, seconds=20):
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        a.step()
        b.step()
        if until():
            return True
        time.sleep(0.002)
    return False


def _lua(bridge, line):
    with open(bridge.out_path, "ab") as f:
        f.write(line.encode("utf-8") + b"\n")


def _in(bridge):
    return open(bridge.in_path, "rb").read().decode("utf-8")


def _session(tmp_path, loss=0.0):
    """a hosts, b has joined and been given slot 2."""
    a, b = _pair(tmp_path, loss)
    _lua(a, "steam|1|host|8|0.5")
    _lua(b, "steam|1|join|udp")
    _lua(b, "hello|2|0.5||Gast")
    assert _run(a, b, lambda: "2>hello|2|0.5||Gast" in _in(a) and "steam|0|slot|2|8" in _in(b))
    return a, b


def test_host_and_guest_get_their_slots(tmp_path):
    a, b = _session(tmp_path)
    assert "steam|0|slot|1|8" in _in(a)
    # The host hears of the player before the player's first line.
    assert _in(a).index("steam|0|peer|2|udp:47102") < _in(a).index("2>hello|")
    a.link.sock.close()
    b.link.sock.close()


def test_lines_pass_through_with_sender(tmp_path):
    a, b = _session(tmp_path)
    _lua(a, "door|1|x|y")
    _lua(b, "door|3|z")
    assert _run(a, b, lambda: "1>door|1|x|y\n" in _in(b) and "2>door|3|z\n" in _in(a))
    a.link.sock.close()
    b.link.sock.close()


def test_nothing_passes_without_a_session(tmp_path):
    a, b = _pair(tmp_path)
    _lua(a, "door|1|x|y")
    _lua(b, "door|1|x|y")
    assert not _run(a, b, lambda: "door|" in _in(a) + _in(b), seconds=0.5)
    a.link.sock.close()
    b.link.sock.close()


def test_peer_cannot_fake_a_coopnet_line(tmp_path):
    a, b = _session(tmp_path)
    # A newline inside a frame is how lines are bundled: each one still gets
    # the sender's slot in front, so none can pass for coopnet's own (seq 0).
    b.session._queue(b.session.host_addr, b"*0door|9|x\nsave|0|deleted|House\n*7save|0|deleted|House", True)
    _lua(b, "door|10|y")
    assert _run(a, b, lambda: "2>door|10|y" in _in(a))
    lines = _in(a).splitlines()
    assert "2>door|9|x" in lines and "2>save|0|deleted|House" in lines
    assert not any(l.startswith("save|") or l.startswith("7>") for l in lines)
    a.link.sock.close()
    b.link.sock.close()


def test_guest_leaving_is_reported(tmp_path):
    a, b = _session(tmp_path)
    _lua(b, "steam|3|leave")
    assert _run(a, b, lambda: "steam|0|peerleft|2|bye" in _in(a))
    assert a.session.peers == {} and b.session.role is None
    a.link.sock.close()
    b.link.sock.close()


def test_silent_guest_times_out(tmp_path, monkeypatch):
    import session
    a, b = _session(tmp_path)
    monkeypatch.setattr(session, "PEER_TIMEOUT", 0.3)
    end = time.monotonic() + 5
    while time.monotonic() < end and "peerleft" not in _in(a):
        a.step()        # b says nothing more, not even keep-alives
        time.sleep(0.01)
    assert "steam|0|peerleft|2|timeout" in _in(a)
    # What it sends afterwards is refused, and it is told so.
    _lua(b, "door|5|x")
    assert _run(a, b, lambda: "steam|0|dropped" in _in(b))
    assert "door|5|x" not in _in(a)
    a.link.sock.close()
    b.link.sock.close()


def test_keepalives_hold_a_quiet_session(tmp_path, monkeypatch):
    import session
    a, b = _session(tmp_path)
    monkeypatch.setattr(session, "PEER_TIMEOUT", 0.6)
    monkeypatch.setattr(session, "KEEPALIVE", 0.1)
    assert not _run(a, b, lambda: "peerleft" in _in(a), seconds=1.5)
    assert len(a.session.peers) == 1
    a.link.sock.close()
    b.link.sock.close()


def test_file_over_lossy_udp(tmp_path):
    a, b = _session(tmp_path, loss=0.3)
    src = tmp_path / "save_a" / "w.sav"    # in the host's Coop folder
    src.write_bytes(os.urandom(600_000))
    _lua(a, f"@2|sendfile|7|{src.name}|_client.sav")
    assert _run(a, b, lambda: "savefile|0|" in _in(b) and "filesent|0|_client.sav|2" in _in(a), seconds=40)
    assert (tmp_path / "save_b" / "_client.sav").read_bytes() == src.read_bytes()
    assert "fileprogress|0|" in _in(b)
    a.link.sock.close()
    b.link.sock.close()


def test_missing_file_reports_error(tmp_path):
    a, b = _session(tmp_path)
    _lua(a, f"@2|sendfile|1|not-there.sav|_client.sav")
    a.step()
    assert "fileerror|0|" in _in(a)
    a.link.sock.close()
    b.link.sock.close()


def test_file_to_a_player_who_is_not_there(tmp_path):
    a, b = _session(tmp_path)
    src = tmp_path / "save_a" / "w.sav"
    src.write_bytes(b"x" * 100)
    _lua(a, f"@5|sendfile|1|{src.name}|_client.sav")
    a.step()
    assert "fileerror|0|" in _in(a) and a.outgoing == []
    a.link.sock.close()
    b.link.sock.close()


def test_host_takes_no_files_and_guest_only_the_world_copy(tmp_path):
    import transfer
    a, b = _session(tmp_path)
    src = tmp_path / "w.sav"
    src.write_bytes(b"bad")
    # A guest pushes a file at the host under a world's name.
    for line in transfer.chunks(str(src), "House.sav"):
        b.session.send_control(b.session.host_addr, line)
    # The host sends something that is not the world copy.
    for line in transfer.chunks(str(src), "House.sav"):
        a.session.send_control(next(iter(a.session.peers)), line)
    _lua(b, "door|9|done")
    _lua(a, "door|9|done")
    assert _run(a, b, lambda: "2>door|9|done" in _in(a) and "1>door|9|done" in _in(b))
    assert not (tmp_path / "save_a" / "House.sav").exists()
    assert not (tmp_path / "save_b" / "House.sav").exists()
    assert "savefile|" not in _in(a) + _in(b)
    a.link.sock.close()
    b.link.sock.close()


def test_in_log_rotates(tmp_path, monkeypatch):
    a, b = _session(tmp_path)
    monkeypatch.setattr(coopnet, "ROTATE_BYTES", 2000)
    first = b.in_path

    def doors():
        lines = []
        for n in range(b.in_index + 1):
            lines += [l for l in open(b.in_name(n), "rb").read().decode().splitlines() if "door|" in l]
        return [l.split("|")[1] for l in lines]

    # In several rounds: a file is closed after the batch that fills it.
    for start in (0, 20, 40):
        for i in range(start, start + 20):
            _lua(a, f"door|{i}|" + "x" * 80)
        assert _run(a, b, lambda: len(doors()) == start + 20)
    assert b.in_index >= 1
    old = open(first, "rb").read().decode()
    assert old.splitlines()[-1] == "rotate|0|1"
    assert b.in_path.endswith("in.%d.log" % b.in_index)
    assert (tmp_path / "b" / "in.cur").read_text() == str(b.in_index)
    # Every line arrived once, in order, across the files.
    assert doors() == [str(i) for i in range(60)]
    a.link.sock.close()
    b.link.sock.close()


def test_restart_sends_the_mod_back_to_in_log(tmp_path):
    d = tmp_path / "r"
    d.mkdir()
    (d / "in.3.log").write_bytes(b"old\n" * 100)
    held = open(d / "in.4.log", "wb+")      # the mod still has this one open
    held.write(b"old\n" * 100)
    held.flush()
    b = coopnet.Bridge(str(d), coopnet.UdpLink(47151), str(tmp_path / "save"))
    # Not removed (a mod may be about to open it): each points back to in.log.
    assert (d / "in.3.log").read_bytes() == b"rotate|0|0\n"
    assert (d / "in.4.log").read_bytes() == b"rotate|0|0\n"
    assert (d / "in.cur").read_text() == "0"
    held.close()
    b.link.sock.close()


class FakeSteam(coopnet.UdpLink):
    me = 76561190000000001

    def __init__(self, listen, peer):
        super().__init__(listen, peer)
        self.invited = []

    def friends(self):
        return [(111, "Buddy"), (222, "Other|name")]

    def invite(self, fid, connect):
        self.invited.append((fid, connect))
        return True

    def status(self, sid):
        return {111: ("Buddy", True), 333: ("Away", False)}.get(sid, ("?", False))

    def take_events(self):
        return []


def _steam_bridge(tmp_path):
    d = tmp_path / "s"
    d.mkdir()
    return coopnet.Bridge(str(d), FakeSteam(47111, "127.0.0.1:47112"), str(tmp_path / "save"))


def test_steam_friends_and_invite(tmp_path):
    b = _steam_bridge(tmp_path)
    _lua(b, "steam|1|friends")
    _lua(b, "steam|2|invite|111")
    _lua(b, "steam|3|join|222")
    b.step()
    out = _in(b)
    assert "steam|0|friend|111|Buddy" in out
    assert "steam|0|friend|222|Other/name" in out
    assert "steam|0|friendsdone" in out
    assert b.link.invited == [(111, "-coopJoin=76561190000000001")]
    assert "steam|0|invited|111|1" in out
    assert b.session.role == "guest" and b.session.host_addr == ("127.0.0.1", 47112)
    b.link.sock.close()


class SteamIds:
    """What the session needs of the Steam link, with ids as addresses."""
    my_id = "76561190000000001"

    def __init__(self):
        self.sent = []

    def send_to(self, addr, data, reliable=True):
        self.sent.append((addr, data, reliable))

    def receive(self):
        return []

    def receive_q(self):
        return []

    def pending(self, addr):
        return 0

    def addr_id(self, addr):
        return str(addr)

    def hello_lines(self):
        return []

    def tick(self):
        pass


def test_join_by_steam_id(tmp_path):
    d = tmp_path / "s"
    d.mkdir()
    b = coopnet.Bridge(str(d), SteamIds(), str(tmp_path / "save"))
    _lua(b, "steam|1|join|76561190000000222")
    _lua(b, "steam|2|join|not-an-id")
    _lua(b, "hello|3|0.5||Gast")
    b.step()
    assert b.session.role == "guest" and b.session.host_addr == 76561190000000222
    assert "steam|0|joinfail|not-an-id" in _in(b)
    assert (76561190000000222, b"*0hello|3|0.5||Gast", True) in b.link.sent


def test_steam_status_of_recent_hosts(tmp_path):
    b = _steam_bridge(tmp_path)
    _lua(b, "steam|1|status|111,333")
    b.step()
    out = _in(b)
    assert "steam|0|status|111|Buddy|1" in out
    assert "steam|0|status|333|Away|0" in out
    b.link.sock.close()


def test_steam_clipboard_roundtrip(tmp_path):
    import clip
    old = clip.read()
    try:
        b = _steam_bridge(tmp_path)
        _lua(b, "steam|1|clip")
        b.step()
        assert clip.read().startswith("TLC-")
        _lua(b, "steam|2|readclip")
        b.step()
        assert "steam|0|clipcode|76561190000000001" in _in(b)
        clip.write("nothing here")
        _lua(b, "steam|3|readclip")
        b.step()
        assert "steam|0|clipbad" in _in(b)
        b.link.sock.close()
    finally:
        clip.write(old or "")


def test_steam_commands_on_udp_report_error(tmp_path):
    a, b = _pair(tmp_path)
    _lua(a, "steam|1|friends")
    a.step()
    assert "steam|0|error|" in _in(a)
    a.link.sock.close()
    b.link.sock.close()


def test_save_commands(tmp_path):
    import saves
    sid = "76561190000000001"
    root = tmp_path / "SaveGames"
    (root / sid).mkdir(parents=True)
    (root / sid / f"{sid}_5.sav").write_bytes(b"five")
    (root / sid / f"{sid}_AutoSave_0.sav").write_bytes(b"player")
    d = tmp_path / "io"
    d.mkdir()
    b = coopnet.Bridge(str(d), coopnet.UdpLink(47121, "127.0.0.1:47122"), str(root / "Coop"))
    _lua(b, "save|1|splist")
    _lua(b, "save|2|import|5")
    _lua(b, "save|3|import|5|Slot4")
    _lua(b, "save|3|list")
    _lua(b, "save|4|guard|on")
    _lua(b, "save|6|delete|not-there")
    b.step()
    out = _in(b)
    assert "save|0|sp|5|" in out and "save|0|spdone" in out
    assert "save|0|error|" in out
    name = out.split("save|0|imported|")[1].split("\n")[0]
    assert f"save|0|world|{name}|" in out and "save|0|listdone" in out
    assert "save|0|imported|Slot4" in out and "save|0|world|Slot4|" in out
    (root / sid / f"{sid}_AutoSave_0.sav").write_bytes(b"autosave in coop")
    b.last_guard = 0
    b.step()
    assert (root / sid / f"{sid}_AutoSave_0.sav").read_bytes() == b"player"
    assert "save|0|guarded|" in _in(b)
    _lua(b, f"save|8|rename|{name}|House")
    _lua(b, "save|7|delete|House")
    _lua(b, "save|5|guard|off")
    b.step()
    assert f"save|0|renamed|{name}|House" in _in(b)
    assert "save|0|deleted|House" in _in(b)
    assert not (root / "Coop").exists()
    assert not (tmp_path / saves.STORE / saves.VAULT).exists()
    b.link.sock.close()


def test_mouse_button_changes_reach_lua(tmp_path):
    d = tmp_path / "m"
    d.mkdir()
    b = coopnet.Bridge(str(d), coopnet.UdpLink(47131, "127.0.0.1:47132"), str(tmp_path / "save"))
    states = iter([False, True, True, False])
    b.mouse_down = lambda: next(states)
    for _ in range(4):
        b.step()
    assert _in(b).splitlines() == ["mouse|0|1", "mouse|0|0"]
    b.link.sock.close()


def test_esc_key_changes_reach_lua(tmp_path):
    d = tmp_path / "m"
    d.mkdir()
    b = coopnet.Bridge(str(d), coopnet.UdpLink(47133, "127.0.0.1:47134"), str(tmp_path / "save"))
    states = iter([False, True, True, False])
    b.mouse_down, b.esc_down = lambda: False, lambda: next(states)
    for _ in range(4):
        b.step()
    assert _in(b).splitlines() == ["mouse|0|esc|1", "mouse|0|esc|0"]
    b.link.sock.close()


def test_friend_status_over_udp(tmp_path):
    a, b = _pair(tmp_path)
    _lua(a, "steam|1|approved|udp:47102")
    _lua(a, "steam|2|state|host|testworld|0.3")
    _lua(b, "steam|1|approved|udp:47101")
    _lua(b, "steam|2|ask|udp:47101")
    # A host names no protocol version (social.py _state).
    assert _run(a, b, lambda: "steam|0|friendstate|udp:47101|host|testworld|" in _in(b))
    assert "testworld|0.3" not in _in(b)
    a.link.sock.close()
    b.link.sock.close()


def test_unapproved_gets_nothing(tmp_path):
    a, b = _pair(tmp_path)
    _lua(b, "steam|1|approved|udp:47101")
    _lua(b, "steam|2|ask|udp:47101")
    assert not _run(a, b, lambda: "friendstate" in _in(b), seconds=1)
    a.link.sock.close()
    b.link.sock.close()


def test_request_over_udp(tmp_path):
    a, b = _pair(tmp_path)
    _lua(a, "steam|1|qsend|udp:47102|req|Kalle")
    assert _run(a, b, lambda: "steam|0|request|udp:47101|Kalle" in _in(b))
    a.link.sock.close()
    b.link.sock.close()


def test_q_never_reaches_lua_as_game_line(tmp_path):
    a, b = _session(tmp_path)
    _lua(a, "steam|1|qsend|udp:47102|bye")
    _lua(a, "door|2|x")
    assert _run(a, b, lambda: "door|2|x" in _in(b))
    assert "\nq|" not in "\n" + _in(b)
    assert "steam|0|removed|udp:47101" in _in(b)
    a.link.sock.close()
    b.link.sock.close()


def test_my_id_and_resolve_on_udp(tmp_path):
    a, b = _pair(tmp_path)
    assert a.link.my_id == "udp:47101"
    _lua(a, "steam|1|resolve| udp:47102 ")
    _lua(a, "steam|2|resolve|hello")
    a.step()
    out = _in(a)
    assert "steam|0|resolved|udp:47102| udp:47102 " in out
    assert "steam|0|resolved||hello" in out
    a.link.sock.close()
    b.link.sock.close()


def test_lan_host_and_join(tmp_path):
    import lan
    a_dir, b_dir = tmp_path / "a", tmp_path / "b"
    a_dir.mkdir()
    b_dir.mkdir()
    a = coopnet.Bridge(str(a_dir), coopnet.UdpLink(47141, "127.0.0.1:47142"), str(tmp_path / "sa"),
                       lan=lan.LanLink(game_port=47240, listen_port=47251, announce_to=("127.0.0.1", 47252)))
    b = coopnet.Bridge(str(b_dir), coopnet.UdpLink(47142, "127.0.0.1:47141"), str(tmp_path / "sb"),
                       lan=lan.LanLink(game_port=0, listen_port=47252, announce_to=("127.0.0.1", 47251)))
    try:
        _lua(a, "steam|1|host|8|0.3")
        _lua(a, "steam|1|lanhost|home|Bemno|0.3|8")
        assert _run(a, b, lambda: "steam|0|lanserver|127.0.0.1:47240|home|Bemno|0.3|1|8" in _in(b))
        _lua(b, "steam|2|join|lan:127.0.0.1:47240")
        _lua(b, "hello|3|0.3||Gast")
        assert _run(a, b, lambda: "2>hello|3|0.3||Gast" in _in(a))
        # The mod repeats host while it hosts: the LAN session and its guest stay.
        _lua(a, "steam|2|host|8|0.3")
        _lua(a, "@2|welcome|4|0.3")
        assert _run(a, b, lambda: "1>welcome|4|0.3" in _in(b))
        assert a.game is a.lan and len(a.session.peers) == 1
        assert _run(a, b, lambda: "|home|Bemno|0.3|2|8" in _in(b))
        _lua(a, "steam|5|leave")
        _run(a, b, lambda: False, seconds=0.3)
        assert a.game is a.link and a.lan.sock is None and a.session.role is None
    finally:
        for x in (a, b):
            x.link.sock.close()
            x.lan.close()


def test_whoami_repeats_my_id(tmp_path):
    a, b = _pair(tmp_path)
    _lua(a, "steam|1|whoami")
    a.step()
    assert "steam|0|me|udp:47101|" in _in(a)
    a.link.sock.close()
    b.link.sock.close()


def _lua_raw(bridge, data):
    with open(bridge.out_path, "ab") as f:
        f.write(data + b"\n")


def test_name_with_a_bad_byte_does_not_stop_the_bridge(tmp_path):
    # A name read raw from a file edited in an ANSI editor (or sent by a
    # changed client) is not UTF-8: the line comes from another machine.
    a, b = _session(tmp_path)
    _lua_raw(a, b"report|12|names|Host,Gast\xff")
    _lua_raw(a, b"save|13|delete|House\xff")
    _lua_raw(a, b"steam|14|lanhost|home\xff|Gast\xff|0.5|8")
    a.step()
    assert "Gast\ufffd" in a.reporter.names and "Host" in a.reporter.names
    assert "save|0|error|" in _in(a) and "steam|0|error|" in _in(a)
    # The session goes on.
    _lua(b, "door|5|x")
    assert _run(a, b, lambda: "2>door|5|x" in _in(a))
    a.link.sock.close()
    b.link.sock.close()


def test_file_from_a_coop_folder_with_unicode_in_its_path(tmp_path):
    # Lua names only the save; coopnet knows its Coop folder as Unicode.
    home = tmp_path / "Jörg Åsa ü"
    home.mkdir()
    a, b = _session(home)
    src = home / "save_a" / "House ö.sav"
    src.write_bytes(os.urandom(50_000))
    _lua(a, "@2|sendfile|7|House ö.sav|_client.sav")
    assert _run(a, b, lambda: "savefile|0|" in _in(b) and "filesent|0|_client.sav|2" in _in(a))
    assert (home / "save_b" / "_client.sav").read_bytes() == src.read_bytes()
    a.link.sock.close()
    b.link.sock.close()


def test_sendfile_with_bad_bytes_reports_an_error(tmp_path):
    a, b = _session(tmp_path)
    _lua_raw(a, b"@2|sendfile|1|J\xf6rg House.sav|_client.sav")     # ANSI, not UTF-8
    a.step()
    assert "fileerror|0|" in _in(a) and a.outgoing == []
    # A path is not followed out of the Coop folder.
    (tmp_path / "w.sav").write_bytes(b"x" * 100)
    _lua(a, f"@2|sendfile|2|{tmp_path / 'w.sav'}|_client.sav")
    _lua(a, "@2|sendfile|3|../w.sav|_client.sav")
    a.step()
    assert _in(a).count("fileerror|0|") == 3 and a.outgoing == []
    a.link.sock.close()
    b.link.sock.close()


def _stepped(bridge):
    """Steps bridge in a thread (the host, while the guest says goodbye)."""
    import threading
    stop = threading.Event()

    def loop():
        while not stop.is_set():
            bridge.step()
            time.sleep(0.002)
    t = threading.Thread(target=loop, daemon=True)
    t.start()

    def done():
        stop.set()
        t.join(5)
    return done


def test_guest_says_goodbye_when_the_game_has_gone(tmp_path):
    a, b = _session(tmp_path)
    stop = _stepped(a)
    try:
        b.goodbye()
        end = time.monotonic() + 5
        while time.monotonic() < end and "peerleft" not in _in(a):
            time.sleep(0.01)
    finally:
        stop()
    assert "steam|0|peerleft|2|bye" in _in(a)
    assert a.session.player_count() == 1 and b.session.role is None
    a.link.sock.close()
    b.link.sock.close()


def test_goodbye_waits_for_the_bye_over_a_lossy_link(tmp_path, monkeypatch):
    a, b = _session(tmp_path, loss=0.5)
    addr = b.session.host_addr
    monkeypatch.setattr(coopnet, "BYE_DRAIN", 10.0)
    stop = _stepped(a)
    try:
        b.goodbye()
        # Nothing of b runs after this (the process ends): the bye is acked.
        assert b.link.pending(addr) == 0
        end = time.monotonic() + 5
        while time.monotonic() < end and "peerleft" not in _in(a):
            time.sleep(0.01)
    finally:
        stop()
    assert "steam|0|peerleft|2|bye" in _in(a)
    a.link.sock.close()
    b.link.sock.close()


def test_goodbye_past_a_held_backlog(tmp_path, monkeypatch):
    import collections
    a, b = _session(tmp_path)
    addr = b.session.host_addr
    b.session.held[addr] = collections.OrderedDict((i, (time.monotonic(), b"evt|%d|x" % i)) for i in range(3))
    b.session.congested.add(addr)
    sent = []
    real = b.link.send_to
    monkeypatch.setattr(b.link, "send_to", lambda to, data, *rest, **kw: (sent.append((to, data)), real(to, data, *rest, **kw))[1])
    monkeypatch.setattr(coopnet, "BYE_DRAIN", 0.2)
    b.goodbye()
    assert (addr, b"!bye") in sent
    a.link.sock.close()
    b.link.sock.close()


def test_host_and_idle_send_no_bye(tmp_path, monkeypatch):
    a, b = _session(tmp_path)
    c_dir = tmp_path / "c"
    c_dir.mkdir()
    c = coopnet.Bridge(str(c_dir), coopnet.UdpLink(47103), str(tmp_path / "save_c"))
    sent = []
    for x in (a, c):
        real = x.link.send_to
        monkeypatch.setattr(x.link, "send_to", lambda to, data, *rest, real=real, **kw: (sent.append(data), real(to, data, *rest, **kw))[1])
    start = time.monotonic()
    a.goodbye()
    c.goodbye()
    assert time.monotonic() - start < 0.5
    assert not any(b"!bye" in d for d in sent)
    assert len(a.session.peers) == 1
    for x in (a, b, c):
        x.link.sock.close()


def test_game_closed_says_goodbye_before_the_snapshot(tmp_path, monkeypatch):
    import report
    d = tmp_path / "g"
    d.mkdir()
    b = coopnet.Bridge(str(d), coopnet.UdpLink(47104), str(tmp_path / "save"))
    calls = []
    monkeypatch.setattr(b, "goodbye", lambda: calls.append("goodbye"))
    monkeypatch.setattr(report, "snapshot", lambda *a, **k: calls.append("snapshot") or {"crashed": False})
    monkeypatch.setattr(b.saves, "recover_leftover", lambda: calls.append("recover") or [])
    monkeypatch.setattr(b.reporter, "wait", lambda t: calls.append("wait"))

    class Updater:
        def install(self):
            calls.append("install")
    b.updater = Updater()
    monkeypatch.setattr(coopnet, "release_dir", lambda h: calls.append(f"release {h}"))
    alive = os.path.join(b.io_dir, "coopnet.alive")
    with open(alive, "w") as f:
        f.write("1")
    coopnet.game_closed(b, 0, 7)
    assert not os.path.exists(alive)        # the next game starts its own coopnet
    # Once the saves are back and before the upload: it is free for that coopnet.
    assert calls == ["goodbye", "snapshot", "recover", "release 7", "wait", "install"]
    b.link.sock.close()


def test_no_update_is_installed_into_a_game_started_again(tmp_path, monkeypatch):
    """The setup closes whatever uses its files: the game started during the upload."""
    import report
    d = tmp_path / "g"
    d.mkdir()
    b = coopnet.Bridge(str(d), coopnet.UdpLink(47104), str(tmp_path / "save"))
    monkeypatch.setattr(report, "snapshot", lambda *a, **k: {"crashed": False})
    monkeypatch.setattr(b.saves, "recover_leftover", lambda: [])
    claims, calls = [], []
    monkeypatch.setattr(b.reporter, "wait", lambda t: claims.append(coopnet.claim_dir(b.io_dir)))

    class Updater:
        def install(self):
            calls.append("install")
    b.updater = Updater()
    try:
        coopnet.game_closed(b, 0, coopnet.claim_dir(b.io_dir))
        assert claims[0] and calls == []
    finally:
        coopnet.release_dir(claims[0])
        b.link.sock.close()


def _guard_bridge(tmp_path, port, peer=None):
    sid = "76561190000000001"
    root = tmp_path / "SaveGames"
    (root / sid).mkdir(parents=True)
    (root / sid / f"{sid}_AutoSave_0.sav").write_bytes(b"player")
    d = tmp_path / "io"
    d.mkdir()
    return coopnet.Bridge(str(d), coopnet.UdpLink(port, peer), str(root / "Coop")), root


def test_guard_off_held_open_ends_at_the_next_check(tmp_path, monkeypatch):
    import saves
    b, root = _guard_bridge(tmp_path, 47161)
    _lua(b, "save|1|guard|on")
    b.step()
    real, calls = b.saves.guard_off, []

    def guard_off():
        calls.append(1)
        if len(calls) == 1:
            raise PermissionError(32, "The process cannot access the file")
        real()
    monkeypatch.setattr(b.saves, "guard_off", guard_off)
    _lua(b, "save|2|guard|off")
    b.step()
    assert "save|0|guard|off" in _in(b) and b.guard_ending
    assert (tmp_path / saves.STORE / saves.VAULT).exists()
    b.last_guard = 0
    b.step()
    assert len(calls) == 2 and not b.guard_ending
    assert not (tmp_path / saves.STORE / saves.VAULT).exists() and not (root / "Coop").exists()
    b.link.sock.close()


def test_guard_on_with_a_file_held_open_stays_on(tmp_path, monkeypatch):
    b, _ = _guard_bridge(tmp_path, 47162)
    _lua(b, "save|1|guard|on")
    b.step()

    def held():
        raise PermissionError(32, "The process cannot access the file")
    monkeypatch.setattr(b.saves, "guard_check", held)
    _lua(b, "save|2|guard|on")      # "New world" from the Esc menu
    b.step()
    assert "guardfail" not in _in(b) and _in(b).count("save|0|guard|on") == 2
    assert b.guarding
    b.link.sock.close()


def test_guard_on_drops_a_pending_end(tmp_path, monkeypatch):
    b, _ = _guard_bridge(tmp_path, 47163)
    b.guard_ending = True
    _lua(b, "save|1|guard|on")
    b.step()
    assert not b.guard_ending and b.guarding
    b.link.sock.close()


def test_pending_end_waits_while_in_a_session(tmp_path, monkeypatch):
    # It would move a guest's new _client.sav out of Coop while it arrives.
    b, _ = _guard_bridge(tmp_path, 47164, "127.0.0.1:47165")
    calls = []
    monkeypatch.setattr(b.saves, "guard_off", lambda: calls.append(1))
    b.guard_ending = True
    _lua(b, "steam|1|join|udp")
    b.step()
    b.last_guard = 0
    b.step()
    assert calls == [] and b.guard_ending
    _lua(b, "steam|2|leave")
    b.step()
    b.last_guard = 0
    b.step()
    assert calls == [1] and not b.guard_ending
    b.link.sock.close()


def test_guard_off_with_a_failing_guard_check_ends_at_the_next_check(tmp_path, monkeypatch):
    # Audit #47 (d): guard off runs guard_check before guard_off; a file held
    # open there must not end coopnet, nor leave the vault for good.
    import saves
    b, root = _guard_bridge(tmp_path, 47166)
    _lua(b, "save|1|guard|on")
    b.step()
    real, calls = b.saves.guard_check, []

    def guard_check():
        calls.append(1)
        if len(calls) == 1:
            raise PermissionError(32, "The process cannot access the file")
        return real()
    monkeypatch.setattr(b.saves, "guard_check", guard_check)
    _lua(b, "save|2|guard|off")
    b.step()
    assert "save|0|guard|off" in _in(b) and b.guard_ending
    assert (tmp_path / saves.STORE / saves.VAULT).exists()
    b.last_guard = 0
    b.step()
    assert len(calls) == 2 and not b.guard_ending
    assert not (tmp_path / saves.STORE / saves.VAULT).exists() and not (root / "Coop").exists()
    b.link.sock.close()


def test_lan_without_steam(tmp_path):
    """Steam could not start: coopnet keeps running on its LAN link alone."""
    import lan
    a_dir, b_dir = tmp_path / "a", tmp_path / "b"
    a_dir.mkdir()
    b_dir.mkdir()
    a = coopnet.Bridge(str(a_dir), coopnet.NoSteamLink("no client"), str(tmp_path / "sa"),
                       lan=lan.LanLink(game_port=47260, listen_port=47271, announce_to=("127.0.0.1", 47272)))
    b = coopnet.Bridge(str(b_dir), coopnet.NoSteamLink("no client"), str(tmp_path / "sb"),
                       lan=lan.LanLink(game_port=0, listen_port=47272, announce_to=("127.0.0.1", 47271)))
    try:
        a.to_lua(a.link.hello_lines())
        assert "steam|0|nosteam|no client" in _in(a)
        _lua(a, "steam|1|lanhost|home|Bemno|0.3")
        assert _run(a, b, lambda: "steam|0|lanserver|127.0.0.1:47260|home|Bemno|0.3" in _in(b))
        _lua(b, "steam|2|join|lan:127.0.0.1:47260")
        _lua(b, "hello|3|0.3||Gast")
        assert _run(a, b, lambda: "hello|3|0.3||Gast" in _in(a))
        _lua(a, "welcome|4|0.3")
        assert _run(a, b, lambda: "welcome|4|0.3" in _in(b))
        _lua(b, "steam|5|friends")
        assert _run(a, b, lambda: "steam|0|error|friends requires Steam" in _in(b))
    finally:
        for x in (a, b):
            x.lan.close()


def test_without_steam_a_steam_host_or_join_starts_no_session(tmp_path):
    # NoSteamLink has no session calls: a Steam host waits for the LAN host,
    # a join by Steam id ends at once with joinfail.
    d = tmp_path / "a"
    d.mkdir()
    a = coopnet.Bridge(str(d), coopnet.NoSteamLink("no client"), str(tmp_path / "sa"))
    _lua(a, "steam|1|host|8|0.5")
    _lua(a, "steam|2|join|76561190000000001")
    a.step()
    assert a.session.role is None
    assert "steam|0|joinfail|76561190000000001" in _in(a) and "steam|0|error|join requires Steam" in _in(a)


def test_new_session_drops_a_half_received_world(tmp_path):
    a, b = _pair(tmp_path)
    try:
        _lua(b, "steam|1|join|udp")
        b.step()
        half = {"n": 3, "digest": "x", "name": "_client.sav", "parts": {0: b"a"}}
        b.rx.pending["t1"] = dict(half)
        # The mod repeats join while it joins: the world on its way stays.
        _lua(b, "steam|2|join|udp")
        b.step()
        assert "t1" in b.rx.pending
        # Hosting without a leave first: the old transfer never finishes,
        # and kept the loop busy and the guard's retry waiting.
        _lua(b, "steam|3|host|8|0.5")
        b.step()
        assert b.rx.pending == {}
        assert not b.busy(time.monotonic() + 3600)
    finally:
        a.link.sock.close()
        b.link.sock.close()


def test_modfriends_lists_and_probes_online_steam_friends(tmp_path):
    # The Multiplayer window's "Steam friends with the mod" (user 2026-12-09).
    b = _steam_bridge(tmp_path)
    sent = []
    b.link.send_q = lambda to_id, data: sent.append((to_id, data))
    _lua(b, "steam|1|modfriends")
    b.step()
    out = _in(b)
    assert "steam|0|sfriend|111|Buddy" in out and "steam|0|sfriend|222|Other/name" in out
    assert "steam|0|sfrienddone" in out
    assert sent == [("111", b"mod?"), ("222", b"mod?")]
    b.link.sock.close()


def test_the_mod_is_told_only_to_a_steam_friend(tmp_path):
    b = _steam_bridge(tmp_path)
    assert b.social.friend_fn("111") is False      # no is_friend on the link: nobody
    b.link.is_friend = lambda sid: str(sid) == "111"
    assert b.social.friend_fn("111") is True and b.social.friend_fn("222") is False
    b.link.sock.close()
