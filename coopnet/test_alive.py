"""game_gone: the game is watched through the handle coopnet holds, not a
tasklist subprocess every 3 s (it held the loop up 75-130 ms)."""
import argparse
import subprocess
import sys

import pytest

import coopnet

pytestmark = pytest.mark.skipif(sys.platform != "win32", reason="Windows process handles")


def _child():
    return subprocess.Popen([sys.executable, "-c", "import time; time.sleep(60)"])


def _no_tasklist():
    raise AssertionError("tasklist with a handle at hand")


def test_handle_tells_when_the_game_ends(monkeypatch):
    monkeypatch.setattr(coopnet, "game_running", _no_tasklist)
    p = _child()
    try:
        game = coopnet.open_game(p.pid)
        assert game
        args = argparse.Namespace(gamepid=None, watchgame=True)
        assert coopnet.game_gone(args, game) is False
        p.kill()
        p.wait(10)
        assert coopnet.game_gone(args, game) is True
        assert coopnet.game_exit_code(game) == p.returncode & 0xFFFFFFFF
    finally:
        p.kill()


def test_handle_without_synchronize_reads_the_exit_code(monkeypatch):
    import ctypes
    monkeypatch.setattr(coopnet, "game_running", _no_tasklist)
    p = _child()
    try:
        k = ctypes.windll.kernel32
        k.OpenProcess.restype = ctypes.c_void_p
        game = k.OpenProcess(0x1000, False, p.pid)     # no SYNCHRONIZE: the wait fails
        assert game
        args = argparse.Namespace(gamepid=None, watchgame=True)
        assert coopnet.game_gone(args, game) is False
        p.kill()
        p.wait(10)
        assert coopnet.game_gone(args, game) is True
    finally:
        p.kill()


def test_without_a_handle_tasklist_decides(monkeypatch):
    args = argparse.Namespace(gamepid=None, watchgame=True)
    monkeypatch.setattr(coopnet, "game_running", lambda: True)
    assert coopnet.game_gone(args, None) is False
    monkeypatch.setattr(coopnet, "game_running", lambda: False)
    assert coopnet.game_gone(args, None) is True
    # A handle that cannot tell (both calls fail) falls back the same way.
    assert coopnet.game_gone(args, 0x7FFFFFF0) is True
    monkeypatch.setattr(coopnet, "game_running", lambda: True)
    assert coopnet.game_gone(args, 0x7FFFFFF0) is False


def test_gamepid_path_is_unchanged(monkeypatch):
    monkeypatch.setattr(coopnet, "game_running", _no_tasklist)
    p = _child()
    try:
        args = argparse.Namespace(gamepid=p.pid, watchgame=False)
        assert coopnet.game_gone(args, None) is False
        p.kill()
        p.wait(10)
        assert coopnet.game_gone(args, None) is True
    finally:
        p.kill()


def test_the_game_of_the_shared_memory_is_watched_not_the_first_found(monkeypatch):
    """Two games on one PC: tasklist found the other one (2026-12-19)."""
    other, own = _child(), _child()
    try:
        monkeypatch.setattr(coopnet, "game_running", _no_tasklist)
        args = argparse.Namespace(gamepid=None, watchgame=True)
        game = coopnet.open_game(other.pid)
        assert coopnet.own_game(args, game, None, "CoopSync.x") == (game, None)
        game, watched = coopnet.own_game(args, game, None, f"CoopSync.{own.pid}.main")
        assert watched == own.pid
        assert coopnet.own_game(args, game, watched, f"CoopSync.{own.pid}.main") == (game, watched)
        assert coopnet.game_gone(args, game) is False
        own.kill()
        own.wait()
        assert coopnet.game_gone(args, game) is True
        # A memory left by a game that is gone changes nothing.
        assert coopnet.own_game(args, 5, None, "CoopSync.999999996.main") == (5, None)
        assert coopnet.own_game(argparse.Namespace(gamepid=1, watchgame=False), 5, None, f"CoopSync.{other.pid}.m") == (5, None)
    finally:
        for p in (other, own):
            p.kill()
            p.wait()


def test_neither_watches_nothing(monkeypatch):
    monkeypatch.setattr(coopnet, "game_running", _no_tasklist)
    assert coopnet.game_gone(argparse.Namespace(gamepid=None, watchgame=False), None) is False
