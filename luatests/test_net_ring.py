"""net.lua on the DLL's shared memory (native/): each way moves from its file
to the ring once its reader reads there, after a marker line, without losing
or reordering a line. Without the DLL everything stays on the files."""
import pytest

from conftest import table


class FakeDll:
    """CoopNativeOpen/Send/Recv/Peer/Writes as the DLL gives them to Lua."""

    def __init__(self, game, room=1 << 20):
        self.sent, self.to_game, self.peer, self.writes, self.room = [], [], 0, False, room
        self.opened = []
        g = game.lua.globals()
        g.CoopNativeOpen = self.open
        g.CoopNativeSend = self.send
        g.CoopNativeRecv = self.recv
        g.CoopNativePeer = lambda: self.peer
        g.CoopNativeWrites = self.write_flag

    def open(self, tag):
        self.opened.append(tag)
        return "CoopSync.1234." + tag

    def send(self, text):
        if not isinstance(text, str) or len(text) > self.room:
            return False
        self.sent.append(text)
        return True

    def recv(self):
        if not self.to_game:
            return None
        text = "".join(self.to_game)
        self.to_game.clear()
        return text

    def write_flag(self):
        self.writes = True
        return True

    def lines(self):
        return "".join(self.sent).splitlines()


def _net(game):
    net = game.require("net")
    net.init("main")
    return net


def _kinds(net):
    return [m[1] + ("<" + str(m["from"]) if m["from"] else "") for m in table(net.receive())]


def _later(game, net):
    game.clock += net.RING_CHECK + 0.01


def test_without_the_dll_everything_stays_on_the_files(game):
    (game.io / "ring").write_text("CoopSync.1.main")
    net = _net(game)
    net.send("door", "a")
    assert game.out_lines() == ["door|1|a"]
    assert not (game.io / "ring").exists()
    assert net.ringState() is None


def test_the_memory_is_named_for_coopnet(game):
    dll = FakeDll(game)
    net = _net(game)
    assert dll.opened == ["main"]
    assert (game.io / "ring").read_text() == "CoopSync.1234.main"
    assert net.ringState() is None


def test_the_memory_is_named_once_the_folder_is_there(game):
    """The first start after an install: coopnet makes the folder later."""
    import shutil
    shutil.rmtree(game.io)
    dll = FakeDll(game)
    net = _net(game)
    assert dll.opened == ["main"]
    game.io.mkdir()
    net.flush()                             # looked at once, then every RING_CHECK
    _later(game, net)
    net.flush()
    assert (game.io / "ring").read_text() == "CoopSync.1234.main"
    (game.io / "ring").unlink()             # named once, not at every look
    _later(game, net)
    net.flush()
    assert not (game.io / "ring").exists()


def test_lines_move_to_the_ring_after_the_marker_once_coopnet_reads_it(game):
    dll = FakeDll(game)
    net = _net(game)
    net.send("door", "a")
    assert game.out_lines() == ["door|1|a"]
    dll.peer = 1
    net.send("door", "b")
    _later(game, net)
    net.flush()
    # The line written before the switch is in the file, before the marker.
    assert game.out_lines() == ["door|1|a", "door|2|b", "ring|0|on"]
    assert dll.writes and net.ringState() == "out"
    net.send("door", "c")
    net.sendTo(3, "reply", "d")
    net.flush()
    assert dll.lines() == ["door|3|c", "@3|reply|4|d"]
    assert game.out_lines() == ["door|1|a", "door|2|b", "ring|0|on"]


def test_the_switch_waits_for_the_next_look(game):
    dll = FakeDll(game)
    net = _net(game)
    net.flush()
    dll.peer = 1
    net.flush()
    assert net.ringState() is None
    _later(game, net)
    net.flush()
    assert net.ringState() == "out"


def test_an_old_coopnet_that_never_reads_the_ring_keeps_the_files(game):
    dll = FakeDll(game)
    net = _net(game)
    for i in range(5):
        _later(game, net)
        net.send("door", str(i))
        net.flush()
    assert len(game.out_lines()) == 5 and dll.sent == []


def test_coopnets_lines_come_from_the_ring_after_its_marker(game):
    dll = FakeDll(game)
    net = _net(game)
    game.write_in("steam|0|slot|2|8\n1>door|5|a\nring|0|on\n")
    dll.to_game.append("1>door|6|b\n")
    assert _kinds(net) == ["steam", "door<1"]
    assert net.ringState() == "in"
    game.write_in("1>door|7|never\n")
    assert _kinds(net) == ["door<1"]
    dll.to_game.append("1>door|8|c\nsteam|0|peer|3\n")
    assert _kinds(net) == ["door<1", "steam"]


def test_a_marker_without_the_dll_changes_nothing(game):
    net = _net(game)
    game.write_in("ring|0|on\n1>door|5|a\n")
    assert _kinds(net) == ["door<1"]
    assert net.ringState() is None


def test_a_marker_from_another_player_is_dropped(game):
    dll = FakeDll(game)
    net = _net(game)
    game.write_in("2>ring|0|on\n2>ring|4|on\n")
    assert _kinds(net) == []
    assert net.ringState() is None


def test_a_lua_reload_while_coopnet_writes_to_the_ring_reads_from_it_at_once(game):
    dll = FakeDll(game)
    dll.peer = 3
    net = _net(game)
    assert net.ringState() == "in"
    dll.to_game.append("1>door|9|a\n")
    assert _kinds(net) == ["door<1"]
    net.send("door", "x")
    net.flush()
    assert net.ringState() == "both"
    assert dll.lines() == ["door|1|x"]


def test_lines_wait_while_the_ring_is_full_and_keep_their_order(game):
    dll = FakeDll(game)
    dll.peer = 1
    net = _net(game)
    net.flush()
    dll.room = 0
    net.send("door", "a")
    net.send("door", "b")
    net.flush()
    assert dll.sent == []
    dll.room = 1 << 20
    net.send("door", "c")
    net.flush()
    assert dll.lines() == ["door|1|a", "door|2|b", "door|3|c"]


def test_lines_go_in_pieces_and_a_line_too_long_for_the_ring_is_dropped(game):
    dll = FakeDll(game)
    dll.peer = 1
    net = _net(game)
    net.flush()
    net.RING_PIECE = 30
    net.RING_BYTES = 100
    dll.room = 100
    net.send("door", "a" * 10)
    net.send("door", "b" * 200)
    net.send("door", "c" * 10)
    net.send("door", "d" * 10)
    net.flush()
    assert dll.lines() == ["door|1|" + "a" * 10, "door|3|" + "c" * 10, "door|4|" + "d" * 10]
    assert all(len(p) <= 30 for p in dll.sent)
    assert net.ringDropped == 1


def test_past_the_wait_limit_the_oldest_lines_go(game):
    dll = FakeDll(game)
    dll.peer = 1
    net = _net(game)
    net.flush()
    net.RING_WAIT_MAX = 40
    dll.room = 0
    for i in range(6):
        net.send("door", str(i) * 5)
    net.flush()
    dll.room = 1 << 20
    net.flush()
    got = dll.lines()
    assert got and got[-1] == "door|6|" + "5" * 5 and len(got) < 6
    assert net.ringDropped == 6 - len(got)


def test_one_receive_takes_at_most_max_read_from_the_ring(game):
    dll = FakeDll(game)
    dll.peer = 3
    net = _net(game)
    net.MAX_READ = 40
    dll.to_game.append("".join(f"1>door|{i}|xxxxxxxxxx\n" for i in range(1, 11)))
    first = _kinds(net)
    assert 1 <= len(first) <= 3
    rest = []
    for _ in range(10):
        rest += _kinds(net)
    assert len(first) + len(rest) == 10


def test_a_line_cut_in_two_in_the_ring_waits_for_its_end(game):
    dll = FakeDll(game)
    dll.peer = 3
    net = _net(game)
    dll.to_game.append("1>door|1|a\n1>door|2|")
    assert _kinds(net) == ["door<1"]
    dll.to_game.append("b\n")
    assert _kinds(net) == ["door<1"]


def test_a_marker_missed_by_a_stale_offset_still_moves_the_reader(game):
    # The last run's in.log held only the marker; this run's coopnet empties
    # it and writes the marker again: the same 10 bytes, so the offset taken
    # at init is already at the end and the marker is never read.
    game.write_in("ring|0|on\n")
    dll = FakeDll(game)
    net = _net(game)
    (game.io / "in.log").write_bytes(b"ring|0|on\n")
    dll.peer = 3
    dll.to_game.append("steam|0|mouse|1\n")
    _later(game, net)
    assert _kinds(net) == ["steam"]
    assert net.ringState() == "both" or net.ringState() == "in"


def test_the_file_is_read_to_its_end_before_the_flag_counts(game):
    dll = FakeDll(game)
    net = _net(game)
    game.write_in("1>door|1|a\nring|0|on\n")
    dll.peer = 3
    dll.to_game.append("1>door|2|b\n")
    _later(game, net)
    assert _kinds(net) == ["door<1"]
    assert _kinds(net) == ["door<1"]
