"""coopnet on the shared memory of the mod's DLL (ring.py): found by the name in
<io>/ring, each way moved over after its marker line, a coopnet started after
the game, a game that names a new memory, and a full ring."""
import itertools
import os
import time

import pytest

import coopnet
import ring

pytestmark = pytest.mark.skipif(os.name != "nt", reason="named shared memory is Windows' (and wine's)")

_ports = itertools.count(47400)
_names = itertools.count(1)


class Game:
    """The DLL's side: makes the memory and names it, as net.lua does."""

    def __init__(self, d, writes=False):
        self.name = f"CoopSync.test{os.getpid()}.{next(_names)}"
        self.mem = ring.Shared(self.name, create=True)
        self.mem.set_word(ring.W_GAME_WRITES, 1 if writes else 0)
        self.mem.set_word(ring.W_MAGIC, ring.MAGIC)
        (d / "ring").write_text(self.name)

    def recv(self):
        return self.mem.to_game.read().splitlines()


def _bridge(d, tmp_path):
    d.mkdir(exist_ok=True)
    return coopnet.Bridge(str(d), coopnet.UdpLink(next(_ports)), str(tmp_path / "save"))


def _close(b, *games):
    if b.out_file:
        b.out_file.close()
    if b.in_file:
        b.in_file.close()
    b.leave_ring()
    b.link.sock.close()
    for g in games:
        g.mem.close()


def _append(path, data):
    with open(path, "ab") as f:
        f.write(data)


def _in_log(d):
    return (d / "in.log").read_bytes().splitlines()


def test_no_name_no_memory_files_as_before(tmp_path):
    d = tmp_path / "io"
    b = _bridge(d, tmp_path)
    assert b.ring is None
    b.to_lua([b"steam|0|slot|1|8"])
    assert _in_log(d) == [b"steam|0|slot|1|8"]
    _close(b)


def test_a_stale_name_is_no_memory(tmp_path):
    d = tmp_path / "io"
    d.mkdir()
    (d / "ring").write_text("CoopSync.1.gone")
    b = _bridge(d, tmp_path)
    assert b.ring is None
    _close(b)


def test_coopnet_writes_to_the_ring_after_its_marker(tmp_path):
    d = tmp_path / "io"
    d.mkdir()
    game = Game(d)
    b = _bridge(d, tmp_path)
    assert b.ring is not None and b.ring_out and not b.ring_in
    assert _in_log(d) == [ring.MARKER]
    assert game.mem.word(ring.W_PEER_READS) == 1 and game.mem.word(ring.W_PEER_WRITES) == 1
    b.to_lua([b"steam|0|slot|1|8", b"2>door|1|a"])
    assert game.recv() == [b"steam|0|slot|1|8", b"2>door|1|a"]
    assert _in_log(d) == [ring.MARKER]
    _close(b, game)


def test_the_mods_lines_come_from_the_ring_after_its_marker(tmp_path):
    d = tmp_path / "io"
    d.mkdir()
    game = Game(d)
    b = _bridge(d, tmp_path)
    _append(d / "out.log", b"door|1|a\nring|0|on\n")
    game.mem.to_peer.write(b"door|2|b\n")
    assert b.read_lua() == [b"door|1|a"]
    assert b.ring_in
    _append(d / "out.log", b"door|9|never\n")
    assert b.read_lua() == [b"door|2|b"]
    game.mem.to_peer.write(b"door|3|c\ndoor|4|")
    assert b.read_lua() == [b"door|3|c"]
    game.mem.to_peer.write(b"d\n")
    assert b.read_lua() == [b"door|4|d"]
    _close(b, game)


def test_a_coopnet_started_after_the_game_reads_the_ring_at_once(tmp_path):
    d = tmp_path / "io"
    d.mkdir()
    game = Game(d, writes=True)
    game.mem.to_peer.write(b"door|1|old\n")
    b = _bridge(d, tmp_path)
    assert b.ring_in
    game.mem.to_peer.write(b"door|2|new\n")
    assert b.read_lua() == [b"door|2|new"]
    _close(b, game)


def test_the_memory_is_found_when_the_mod_names_it_later(tmp_path):
    d = tmp_path / "io"
    b = _bridge(d, tmp_path)
    assert b.ring is None
    game = Game(d)
    now = time.monotonic()
    b.ring_try_at = now + coopnet.RING_TRY
    b.try_ring(now)
    assert b.ring is None          # not before RING_TRY
    b.try_ring(now + coopnet.RING_TRY)
    assert b.ring is not None and _in_log(d)[-1] == ring.MARKER
    _close(b, game)


def test_a_game_started_again_names_a_new_memory(tmp_path):
    d = tmp_path / "io"
    d.mkdir()
    old = Game(d)
    b = _bridge(d, tmp_path)
    new = Game(d)
    now = time.monotonic() + coopnet.RING_CHECK + 0.01
    b.try_ring(now)
    assert b.ring is not None and b.ring.name == new.name
    assert _in_log(d)[-1] == ring.MARKER
    _close(b, old, new)


def test_lines_wait_for_room_in_the_ring_in_order(tmp_path, monkeypatch):
    d = tmp_path / "io"
    d.mkdir()
    game = Game(d)
    b = _bridge(d, tmp_path)
    big = b"x" * (ring.RING_BYTES // 2)
    b.to_lua([big, big, b"door|1|a"])
    assert len(b.ring_wait) == 2 and b.busy(time.monotonic())
    got = game.mem.to_game.read()
    b.mouse_down = lambda: False
    b.step()
    got += game.mem.to_game.read()
    assert got.splitlines() == [big, big, b"door|1|a"]
    assert not b.ring_wait
    _close(b, game)


def test_the_loop_wakes_when_the_game_writes(tmp_path):
    d = tmp_path / "io"
    d.mkdir()
    game = Game(d)
    b = _bridge(d, tmp_path)
    game.mem.wake()
    t0 = time.monotonic()
    b.sleep(1.0)
    assert time.monotonic() - t0 < 0.5
    _close(b, game)


def test_split_lines_keeps_lines_whole():
    assert ring.split_lines(b"aa\nbbbbbb\ncc\n", 5) == [b"aa\n", b"bbbbbb\n", b"cc\n"]
    assert ring.split_lines(b"a\nb\nc\n", 4) == [b"a\nb\n", b"c\n"]
    assert ring.split_lines(b"", 4) == []
