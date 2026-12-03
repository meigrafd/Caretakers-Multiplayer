"""net.lua's read side after a hitch (P10, P4): latest-wins coalescing of
full-state stream lines, fences that keep a pose before its rest, and the
capped read that leaves the rest of in.log for the next call."""
from conftest import table


def _net(game):
    net = game.require("net")
    net.init("main")
    return net


def _msgs(net):
    return [(m["from"], table(m)) for m in table(net.receive())]


def _kinds(got):
    return [(f, m[0], m[1]) for f, m in got]


def test_a_burst_keeps_the_newest_per_thing_in_wire_order(game):
    net = _net(game)
    lines = []
    for i in range(1, 11):
        lines.append("2>pos|%d|%d.0|1|2|3|0" % (i, i))
        lines.append("3>npc|%d|shark1||1|2|3|0|0|%d.0|50|0" % (100 + i, i))
        lines.append("2>prop|%d|id7|1|2|3|0|0|0||%d.0|1" % (200 + i, i))
    game.write_in("\n".join(lines) + "\n")
    got = _kinds(_msgs(net))
    pos = [s for f, k, s in got if k == "pos"]
    npc = [s for f, k, s in got if k == "npc"]
    prop = [s for f, k, s in got if k == "prop"]
    assert pos == ["7", "8", "9", "10"]
    assert npc == ["108", "109", "110"]
    assert prop == ["210"]
    # Wire order is kept among what survives.
    assert [k for f, k, s in got][-3:] == ["pos", "npc", "prop"]
    assert net.coalesced == 30 - 8


def test_the_newest_by_counter_wins_not_the_last_to_arrive(game):
    # The last pose of a stream goes reliably and may overtake the unreliable
    # one before it: the reliable (newer) one is kept.
    net = _net(game)
    filler = "".join("2>door|%d|d%d|open\n" % (50 + i, i) for i in range(8))
    game.write_in(filler + "2>veh|20|car1|1|2|3|0|0|0|1\n2>veh|19|car1|9|9|9|0|0|0|1\n")
    got = _kinds(_msgs(net))
    assert [s for f, k, s in got if k == "veh"] == ["20"]


def test_fences_keep_the_pose_before_a_rest(game):
    net = _net(game)
    filler = "".join("2>door|%d|d%d|open\n" % (i, i) for i in range(1, 9))
    game.write_in(filler
                  + "2>prop|100|id7|1|2|3|0|0|0||1.0|0\n2>prop|101|id7|1|2|4|0|0|0||1.1|0\n"
                  + "2>rest|102|id7\n"
                  + "2>prop|103|id7|5|5|5|0|0|0||1.2|1\n2>prop|104|id7|5|5|6|0|0|0||1.3|1\n"
                  + "2>doorpos|105|door1|0.1\n2>doorpos|106|door1|0.2\n2>doorstate|107|door1|open\n"
                  + "2>doorpos|108|door1|0.3\n")
    got = _kinds(_msgs(net))
    assert [(k, s) for f, k, s in got if k in ("prop", "rest", "doorpos", "doorstate")] == [
        ("prop", "101"), ("rest", "102"), ("prop", "104"),
        ("doorpos", "106"), ("doorstate", "107"), ("doorpos", "108")]


def test_carried_and_not_carried_poses_are_kept_apart(game):
    net = _net(game)
    filler = "".join("2>door|%d|d%d|open\n" % (i, i) for i in range(1, 9))
    game.write_in(filler + "2>prop|100|id7|1|2|3|0|0|0||1.0|1\n2>prop|101|id7|1|2|3|0|0|0||1.1|0\n"
                  + "2>prop|102|id7|1|2|3|0|0|0||1.2|0\n")
    got = _kinds(_msgs(net))
    assert [s for f, k, s in got if k == "prop"] == ["100", "102"]


def test_npc_line_with_its_class_is_never_dropped(game):
    net = _net(game)
    lines = ["1>npc|%d|shark1||1|2|3|0|0|%d.0|50|0" % (i, i) for i in range(1, 8)]
    lines.insert(1, "1>npc|50|shark1|/Game/BP_Shark.BP_Shark_C|1|2|3|0|0|1.5|50|0")
    game.write_in("\n".join(lines) + "\n")
    got = _kinds(_msgs(net))
    # The class line survives coalescing (net.lua's guard may still drop it
    # as older than one already admitted; here it is the newest).
    assert "50" in [s for f, k, s in got if k == "npc"]


def test_unlisted_kinds_and_coopnet_lines_are_never_dropped(game):
    net = _net(game)
    lines = ["2>wfx|%d|flame|1" % i for i in range(1, 6)]
    lines += ["2>pos|%d|%d.0|1|2|3|0" % (10 + i, i) for i in range(1, 6)]
    lines += ["steam|0|peer|4", "steam|0|me|1|x"]
    game.write_in("\n".join(lines) + "\n")
    got = _kinds(_msgs(net))
    assert len([1 for f, k, s in got if k == "wfx"]) == 5
    assert len([1 for f, k, s in got if f is None]) == 2


def test_a_new_game_of_the_sender_is_not_coalesced_with_the_old(game):
    # hello: the sender's counter started over; its old lines are not "newer".
    net = _net(game)
    lines = ["2>pos|%d|%d.0|1|2|3|0" % (900 + i, i) for i in range(1, 6)]
    lines.append("2>hello|1|name")
    lines += ["2>pos|%d|%d.0|1|2|3|0" % (1 + i, i) for i in range(1, 6)]
    game.write_in("\n".join(lines) + "\n")
    got = _kinds(_msgs(net))
    assert [s for f, k, s in got if k == "pos"][-4:] == ["3", "4", "5", "6"]


def test_a_long_host_burst_wider_than_the_restart_gap_is_still_coalesced(game):
    # A 6 s stall at 8 players: the host's counter (every line it sends, to
    # every slot) moves some 300 a second, so one stream's lines span far
    # more than RESTART_GAP without any restart.
    net = _net(game)
    lines = []
    for i in range(1, 37):
        seq = i * 50
        lines.append("1>pos|%d|%d.0|1|2|3|0" % (seq, i))
        lines.append("1>npc|%d|shark1||1|2|3|0|0|%d.0|50|0" % (seq + 1, i))
    game.write_in("\n".join(lines) + "\n")
    got = _kinds(_msgs(net))
    assert [s for f, k, s in got if k == "pos"] == [str(i * 50) for i in range(33, 37)]
    assert [s for f, k, s in got if k == "npc"] == [str(i * 50 + 1) for i in range(34, 37)]
    assert net.coalesced == 72 - 7


def test_a_counter_restart_inside_a_read_keeps_the_whole_stream(game):
    # A hot reload without hello: the counter falls back; which is newest is
    # not known, so nothing of that stream is coalesced.
    net = _net(game)
    lines = ["2>pos|%d|%d.0|1|2|3|0" % (5000 + i, i) for i in range(1, 6)]
    lines += ["2>pos|%d|%d.0|1|2|3|0" % (i, i) for i in range(1, 6)]
    game.write_in("\n".join(lines) + "\n")
    got = _kinds(_msgs(net))
    assert len([1 for f, k, s in got if k == "pos"]) == 10
    assert net.coalesced == 0


def test_steady_reads_are_unchanged(game):
    # Two players' ordinary traffic: a few lines per read, nothing dropped.
    net = _net(game)
    game.write_in("2>pos|1|1.0|1|2|3|0\n2>pos|2|1.03|1|2|3|0\n3>prop|5|id1|1|2|3|0|0|0||1.0|1\n")
    got = _msgs(net)
    assert got == [
        (2, ["pos", "1", "1.0", "1", "2", "3", "0"]),
        (2, ["pos", "2", "1.03", "1", "2", "3", "0"]),
        (3, ["prop", "5", "id1", "1", "2", "3", "0", "0", "0", "", "1.0", "1"]),
    ]
    assert net.coalesced == 0


def test_capped_read_leaves_the_rest_for_the_next_call(game):
    net = _net(game)
    net.MAX_READ = 64
    net.COALESCE_MIN = 10 ** 9
    game.write_in("".join("2>door|%d|d%d|open\n" % (i, i) for i in range(1, 21)))
    seen = []
    for _ in range(40):
        seen += [m[1] for f, m in _msgs(net)]
    assert seen == [str(i) for i in range(1, 21)]


def test_a_line_longer_than_the_cap_is_still_read(game):
    net = _net(game)
    net.MAX_READ = 32
    long = "x" * 200
    game.write_in("2>note|1|%s\n2>door|2|d|open\n" % long)
    first = _msgs(net)
    assert first and first[0][1][2] == long
    # What came after it in that read is handled with it; nothing is lost.
    rest = _msgs(net) + _msgs(net)
    assert [m[1] for f, m in first + rest] == ["1", "2"]


def test_rotate_at_the_end_of_a_capped_file_still_switches(game):
    net = _net(game)
    net.MAX_READ = 48
    game.write_in("".join("2>door|%d|d|open\n" % i for i in range(1, 6)) + "rotate|0|1\n")
    game.write_in("2>door|9|d|open\n", name="in.1.log")
    seen = []
    for _ in range(10):
        seen += [m[1] for f, m in _msgs(net)]
    assert seen == ["1", "2", "3", "4", "5", "9"]
