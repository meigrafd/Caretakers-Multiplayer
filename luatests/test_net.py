import pathlib
import re

import pytest

from conftest import table


def _net(game):
    net = game.require("net")
    net.init("main")
    return net


def _msgs(net):
    return [(m["from"], table(m)) for m in table(net.receive())]


def test_send_goes_to_everyone_without_prefix(game):
    net = _net(game)
    net.send("door", "a", 1.5, True)
    net.send("door", "b")
    assert game.out_lines() == ["door|1|a|1.5|true", "door|2|b"]


def test_send_to_host_and_to_one_player(game):
    net = _net(game)
    net.sendHost("ask", "x")
    net.sendTo(3, "reply", "y")
    net.sendTo("4", "reply", "z")
    assert game.out_lines() == ["@1|ask|1|x", "@3|reply|2|y", "@4|reply|3|z"]


def test_bad_slots_send_nothing(game):
    net = _net(game)
    for bad in (0, 9, 2.5, "x", None):
        assert net.sendTo(bad, "reply", "y") is False
    assert game.out_lines() == []


def test_host_does_not_write_to_itself(game):
    net = _net(game)
    game.write_in("steam|0|slot|1|8\n")
    net.receive()
    assert net.me == 1 and net.isHost()
    net.sendHost("ask", "x")
    net.sendTo(1, "reply", "y")
    assert game.out_lines() == []
    net.sendTo(2, "reply", "z")
    assert game.out_lines() == ["@2|reply|1|z"]


def test_slot_and_limit_come_from_coopnet(game):
    net = _net(game)
    assert net.me is None
    game.write_in("steam|0|slot|5|6\n")
    net.receive()
    assert (net.me, net.max) == (5, 6) and not net.isHost()
    net.reset()
    assert net.me is None


def test_sender_slot_is_kept_and_fields_stay_in_place(game):
    net = _net(game)
    game.write_in("3>pos|17|0.5|1|2|3|90\nsteam|0|me|123|TLC-x\n8>door|4||open|\n")
    got = _msgs(net)
    assert got == [
        (3, ["pos", "17", "0.5", "1", "2", "3", "90"]),
        (None, ["steam", "0", "me", "123", "TLC-x"]),
        (8, ["door", "4", "", "open", ""]),
    ]


def test_player_cannot_speak_as_coopnet(game):
    net = _net(game)
    game.write_in(
        "2>savefile|5|C:/x.sav\n"
        "2>steam|5|clipcode|76561190000000001\n"
        "2>save|5|deleted|Huset\n"
        "2>mouse|5|1\n"
        "2>rotate|5|3\n"
        "2>door|0|open\n"          # sequence 0 is coopnet's own
        "2>door|6|open\n"
        "2>key|5|65\n"
        "8>key|6|99999999999\n"
        "8>key|3|8\n"
    )
    assert _msgs(net) == [(2, ["door", "6", "open"])]


def test_own_coopnet_key_still_arrives(game):
    # The report box takes the own coopnet's typed keys (key|0|<cp>, no prefix).
    net = _net(game)
    game.write_in("2>key|5|65\nkey|0|104\n")
    assert _msgs(net) == [(None, ["key", "0", "104"])]


def test_every_kind_coopnet_says_itself_is_local_only():
    # coopnet writes its own word to the game as "<kind>|0|...". Each such kind
    # must be in LOCAL_ONLY, or another player could send it as that word
    # (key was missing: a guest could type into this player's report box).
    # typing goes the other way (the game to coopnet), so a subset is enough.
    from test_protocol import table_kinds
    root = pathlib.Path(__file__).resolve().parent.parent
    said = set()
    for f in (root / "coopnet").glob("*.py"):
        if f.name.startswith("test_") or f.name == "conftest.py":
            continue
        said |= set(re.findall(r"[\"']([a-z]+)\|0\|", f.read_text(encoding="utf-8")))
    assert {"steam", "save", "key"} <= said
    code = (root / "mod" / "CoopSync" / "Scripts" / "net.lua").read_text(encoding="utf-8")
    assert said - table_kinds("net.lua", code, "LOCAL_ONLY") == set()


def test_only_slots_one_to_eight_count_as_senders(game):
    net = _net(game)
    game.write_in("9>door|1|x\n0>door|2|x\n12>door|3|x\n")
    # Not a sender prefix: the whole text is the first field, which no handler knows.
    assert [f for f, _ in _msgs(net)] == [None, None, None]


@pytest.mark.parametrize("most", [3, 9])
def test_sender_slots_follow_maxplayers(game, most):
    # The limit comes from maxplayers.lua alone: the last slot is a sender,
    # the one after it is none, and nothing can be sent to it.
    game.run("package.loaded.net = nil package.loaded.maxplayers = %d" % most)
    net = _net(game)
    game.write_in("%d>door|1|x\n" % most + ("%d>door|2|x\n" % (most + 1) if most < 9 else ""))
    assert [f for f, _ in _msgs(net)] == ([most, None] if most < 9 else [most])
    assert net.sendTo(most, "x") is not False
    assert net.sendTo(most + 1, "x") is False


def test_half_written_line_waits_for_its_end(game):
    net = _net(game)
    game.write_in("2>door|1|a\n2>door|2|")
    assert _msgs(net) == [(2, ["door", "1", "a"])]
    assert _msgs(net) == []
    game.write_in("b\n")
    assert _msgs(net) == [(2, ["door", "2", "b"])]


def test_rotation_moves_on_to_the_next_file_and_removes_the_old(game):
    net = _net(game)
    game.write_in("2>door|1|a\n")
    assert len(_msgs(net)) == 1
    (game.io / "in.1.log").write_bytes(b"")
    game.write_in("2>door|2|b\nrotate|0|1\n")
    game.write_in("2>door|3|c\n", "in.1.log")
    assert _msgs(net) == [(2, ["door", "2", "b"])]
    assert not (game.io / "in.log").exists()
    assert _msgs(net) == [(2, ["door", "3", "c"])]
    game.write_in("2>door|4|d\n", "in.1.log")
    assert _msgs(net) == [(2, ["door", "4", "d"])]


def test_restarted_coopnet_sends_the_mod_back_to_in_log(game):
    net = _net(game)
    (game.io / "in.1.log").write_bytes(b"")
    game.write_in("rotate|0|1\n")
    net.receive()
    game.write_in("2>door|1|old\n" * 50, "in.1.log")
    assert len(_msgs(net)) == 50
    # coopnet starts over: the rotated file is cut down to the way back.
    (game.io / "in.1.log").write_bytes(b"rotate|0|0\n")
    (game.io / "in.log").write_bytes(b"steam|0|me|1|\n")
    assert _msgs(net) == []
    assert _msgs(net) == [(None, ["steam", "0", "me", "1", ""])]


def test_hot_reload_starts_at_the_current_file_and_skips_what_is_there(game):
    (game.io / "in.cur").write_text("2")
    game.write_in("2>door|1|old\n", "in.2.log")
    net = _net(game)
    assert _msgs(net) == []
    game.write_in("2>door|2|new\n", "in.2.log")
    assert _msgs(net) == [(2, ["door", "2", "new"])]


def test_rotated_file_gone_falls_back_to_in_log(game):
    (game.io / "in.cur").write_text("3")
    net = _net(game)                     # starts on in.3.log, which is not there
    game.write_in("2>door|1|x\n")
    assert _msgs(net) == [(2, ["door", "1", "x"])]


def test_quiet_mode_lets_only_presence_through(game):
    net = _net(game)
    net.quietUntil = game.clock + 10
    net.send("drop", "x")
    net.sendHost("ask", "x")
    net.send("pos", "1")
    assert game.out_lines() == ["pos|1|1"]
