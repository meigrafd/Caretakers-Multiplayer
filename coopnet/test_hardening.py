"""What a line or a datagram from elsewhere must not be able to do (audit 2026-12-15)."""
import os
import time

import pytest

import coopnet
import ring
import rudp
from test_rudp import _pair


def test_a_carriage_return_does_not_start_a_new_line():
    # A guest's field that the host's mod sends on: with bytes.splitlines the
    # part behind the return ran as the host's own command.
    data = b"5swn|7|k|/Game/Tpl|\rsave|0|delete|MyWorld|x\nsteam|3|friends\n\n"
    assert coopnet.game_lines(data) == [b"5swn|7|k|/Game/Tpl|\rsave|0|delete|MyWorld|x", b"steam|3|friends"]


def test_a_local_command_without_its_fields_does_not_end_coopnet(tmp_path):
    d = tmp_path / "io"
    d.mkdir()
    b = coopnet.Bridge(str(d), coopnet.UdpLink(47161), str(tmp_path / "save"))
    try:
        (d / "out.log").write_bytes(b"steam|1\nsave|2\nsteam|3|status\nsave|4|rename\n")
        b.step()
        assert b.control([]) == [] and b.save_command([]) == []
        assert b.bad_lines <= 2                 # those that lack a field; none raised out of step
    finally:
        b.link.sock.close()


def test_a_frame_far_ahead_is_not_kept(monkeypatch):
    net, a, b = _pair(monkeypatch, delay=0.002)
    for seq in (1, rudp.WINDOW - 1, rudp.WINDOW, 5000):
        net.queue.append((0.0, 0, "B", "X", b"Re.%d.0|x" % seq))
    b.receive()
    assert sorted(b.channels["X"].held) == [1, rudp.WINDOW - 1]


def test_a_piece_longer_than_any_sender_makes_gets_no_channel(monkeypatch):
    net, a, b = _pair(monkeypatch, delay=0.002)
    net.queue.append((0.0, 0, "B", "X", b"Re.3.0|" + b"x" * (rudp.PIECE + 1)))
    assert b.receive() == []
    assert "X" not in b.channels


def test_strangers_holding_a_frame_do_not_keep_a_joiner_out(monkeypatch):
    net, a, b = _pair(monkeypatch, delay=0.002)
    for i in range(rudp.ADDRESSES_MAX):
        net.queue.append((0.0, 0, "B", "S%d" % i, b"Re.1.0|x"))
    b.receive()
    assert len(b.channels) == rudp.ADDRESSES_MAX
    a.send_to("B", b"hello")
    net.now += 0.01
    assert [f for _, f in b.receive()] == [b"hello"]


@pytest.mark.skipif(os.name != "nt", reason="the shared memory is Windows only")
def test_the_wait_keeps_its_two_milliseconds():
    # A plain wait with a limit of 2 ms took 15.4 ms: the system's clock tick.
    mem = ring.Shared("coopnet-test-wait-%d" % os.getpid(), create=True)
    try:
        if not mem._timer:
            pytest.skip("no high resolution timer on this Windows")
        took = []
        for _ in range(50):
            t0 = time.perf_counter()
            mem.wait(2)
            took.append(time.perf_counter() - t0)
        took.sort()
        assert 0.0015 < took[len(took) // 2] < 0.008
        mem.wake()
        t0 = time.perf_counter()
        assert mem.wait(500)
        assert time.perf_counter() - t0 < 0.1
    finally:
        mem.close()
