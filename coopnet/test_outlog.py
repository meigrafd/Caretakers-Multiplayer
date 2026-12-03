"""coopnet's side of out.log: rotation by net.lua (P30) and the loop
cadence (P29)."""
import itertools
import os

import pytest

import coopnet

_ports = itertools.count(47300)


def _bridge(d, tmp_path):
    d.mkdir(exist_ok=True)
    return coopnet.Bridge(str(d), coopnet.UdpLink(next(_ports)), str(tmp_path / "save"))


def _close(*bridges):
    for b in bridges:
        if b.out_file:
            b.out_file.close()
        b.link.sock.close()


def _append(path, text):
    with open(path, "ab") as f:
        f.write(text.encode("utf-8"))


# --- P30: rotation ------------------------------------------------------------

def test_lines_follow_the_mod_to_the_next_out_file(tmp_path):
    d = tmp_path / "io"
    b = _bridge(d, tmp_path)
    _append(d / "out.log", "door|1|a\ndoor|2|b\n")
    assert b.read_lua() == [b"door|1|a", b"door|2|b"]
    # net.lua: the new file and out.cur first, then the marker in the old one.
    _append(d / "out.1.log", "door|4|d\n")
    (d / "out.cur").write_text("1")
    _append(d / "out.log", "door|3|c\nrotate|0|1\n")
    assert b.read_lua() == [b"door|3|c"]
    assert b.read_lua() == [b"door|4|d"]
    assert b.out_path.endswith("out.1.log")
    assert not (d / "out.log").exists()
    _append(d / "out.1.log", "door|5|e\n")
    assert b.read_lua() == [b"door|5|e"]
    _close(b)


def test_marker_cut_in_two_reads(tmp_path):
    d = tmp_path / "io"
    b = _bridge(d, tmp_path)
    _append(d / "out.1.log", "")
    _append(d / "out.log", "door|1|a\nrota")
    assert b.read_lua() == [b"door|1|a"]
    _append(d / "out.log", "te|0|1\n")
    _append(d / "out.1.log", "door|2|b\n")
    assert b.read_lua() == []
    assert b.read_lua() == [b"door|2|b"]
    _close(b)


def test_marker_before_the_new_file_waits_for_it(tmp_path):
    d = tmp_path / "io"
    b = _bridge(d, tmp_path)
    _append(d / "out.log", "door|1|a\nrotate|0|1\n")
    assert b.read_lua() == [b"door|1|a"]
    assert b.read_lua() == [] and b.out_pending == 1
    _append(d / "out.1.log", "door|2|b\n")
    assert b.read_lua() == [b"door|2|b"]
    _close(b)


def test_game_line_named_rotate_is_not_a_marker(tmp_path):
    d = tmp_path / "io"
    b = _bridge(d, tmp_path)
    _append(d / "out.log", "rotate|7|1\n@*|rotate|0|1\ndoor|2|x\n")
    assert b.read_lua() == [b"rotate|7|1", b"@*|rotate|0|1", b"door|2|x"]
    assert b.out_pending is None
    _close(b)


def test_start_reads_the_current_file_from_its_end(tmp_path):
    d = tmp_path / "io"
    d.mkdir()
    (d / "out.cur").write_text("3")
    _append(d / "out.3.log", "door|1|old\n" * 1000)
    _append(d / "out.log", "stale\n")
    _append(d / "out.2.log", "stale\n")
    b = _bridge(d, tmp_path)
    assert b.out_path.endswith("out.3.log")
    assert b.read_lua() == []                       # nothing replayed
    assert not (d / "out.log").exists() and not (d / "out.2.log").exists()
    _append(d / "out.3.log", "door|2|new\n")
    assert b.read_lua() == [b"door|2|new"]
    _close(b)


def test_start_without_out_cur_keeps_out_log_and_skips_its_content(tmp_path):
    d = tmp_path / "io"
    d.mkdir()
    _append(d / "out.log", "door|1|old\n")
    b = _bridge(d, tmp_path)
    assert b.read_lua() == []
    _append(d / "out.log", "door|2|new\n")
    assert b.read_lua() == [b"door|2|new"]
    _close(b)


def test_out_cur_naming_a_missing_file_creates_it(tmp_path):
    d = tmp_path / "io"
    d.mkdir()
    (d / "out.cur").write_text("5")
    b = _bridge(d, tmp_path)
    assert (d / "out.5.log").exists()
    _append(d / "out.5.log", "door|1|x\n")
    assert b.read_lua() == [b"door|1|x"]
    _close(b)


# --- P29: cadence ---------------------------------------------------------------

def test_idle_bridge_is_not_busy(tmp_path):
    b = _bridge(tmp_path / "io", tmp_path)
    b.mouse_down = lambda: False
    b.step()        # its first lines for the mod (reporter) count as traffic
    assert not b.busy(coopnet.time.monotonic() + coopnet.ACTIVE_HOLD + 0.01)
    _close(b)


def test_a_line_from_lua_keeps_it_busy_for_a_while(tmp_path):
    d = tmp_path / "io"
    b = _bridge(d, tmp_path)
    _append(d / "out.log", "steam|1|whoami\n")
    b.step()
    now = coopnet.time.monotonic()
    assert b.busy(now)
    assert not b.busy(now + coopnet.ACTIVE_HOLD + 0.01)
    _close(b)


def test_transfers_and_sessions_keep_it_busy(tmp_path):
    b = _bridge(tmp_path / "io", tmp_path)
    later = coopnet.time.monotonic() + 10
    b.outgoing.append(object())
    assert b.busy(later)
    b.outgoing.clear()
    b.rx.pending["x"] = object()
    assert b.busy(later)
    b.rx.pending.clear()
    b.session.host_addr = ("127.0.0.1", 1)
    assert b.busy(later)
    b.session.host_addr = None
    b.session.peers = {"a": object()}
    assert b.busy(later)
    b.session.peers = {}
    assert not b.busy(later)
    _close(b)


@pytest.mark.parametrize("busy", [True, False])
def test_main_loop_sleep_follows_busy(busy):
    assert (coopnet.BUSY_SLEEP if busy else coopnet.IDLE_SLEEP) in (0.002, 0.02)
    assert coopnet.BUSY_SLEEP < coopnet.IDLE_SLEEP <= 0.02


@pytest.mark.pacing
def test_paced_lines_go_ahead_of_a_file_without_holding_it_up(tmp_path):
    import transfer
    from test_session import _table
    b = _bridge(tmp_path / "io", tmp_path)
    host, guests, lua, pump = _table(2)
    b.session = host
    chunks = []

    class Game:
        def send_to(self, addr, data, reliable=True):
            chunks.append(addr)
            return 1

    b.game = Game()
    save = tmp_path / "w.sav"
    save.write_bytes(b"x" * 5000)
    b.outgoing.append(coopnet.Outgoing(transfer.chunks(str(save), "Client.sav"), "Client.sav", "G0", 2))
    t = coopnet.time.monotonic()
    host.last_flush[("G0", True)] = t
    host.from_lua(b"@2|worldname|5|W")
    host.flush(now=t)
    assert host.outbox.get(("G0", True))           # paced: waiting
    b.pump_files(coopnet.time.monotonic(), [])
    assert not host.outbox.get(("G0", True))
    assert chunks and set(chunks) == {"G0"}
    inbox = guests[0].link.inbox
    assert any(b"worldname|5|W" in (d if d[:1] != b"\x02" else __import__("wire").decode(d)) for _, d in inbox)
    _close(b)
