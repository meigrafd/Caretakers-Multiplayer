"""net.lua: buffered out.log (P28), its rotation (P30), sendSure and the
stale-line guard for state streams that coopnet sends unreliable (P1)."""
from conftest import table


def _net(game):
    net = game.require("net")
    net.init("main")
    return net


def _raw_out(game, name="out.log"):
    p = game.io / name
    return p.read_text(encoding="utf-8").splitlines() if p.exists() else []


def _msgs(net):
    return [(m["from"], table(m)) for m in table(net.receive())]


# --- P28: buffered writes ---------------------------------------------------

def test_lines_wait_in_the_buffer_until_a_flush(game):
    net = _net(game)
    net.send("door", "a")
    assert _raw_out(game) == []
    net.flush()
    assert _raw_out(game) == ["door|1|a"]


def test_a_line_long_after_the_first_flushes_both(game):
    net = _net(game)
    net.send("door", "a")
    game.clock += 0.001
    net.send("door", "b")
    assert _raw_out(game) == []
    game.clock += 0.01
    net.send("door", "c")
    assert _raw_out(game) == ["door|1|a", "door|2|b", "door|3|c"]


def test_lines_for_coopnet_go_at_once(game):
    net = _net(game)
    net.send("door", "a")
    net.send("steam", "host", 8, "0.5-mp8")
    assert _raw_out(game) == ["door|1|a", "steam|2|host|8|0.5-mp8"]


def test_receive_sends_what_waits(game):
    net = _net(game)
    net.send("pos", 1.5, 2)
    net.receive()
    assert _raw_out(game) == ["pos|1|1.5|2"]


def test_a_nil_between_fields_is_an_empty_field_and_texts_are_kept(game):
    # Upstream 0.2.43: stopping at the first nil lost every field after it.
    # Trailing nils are still left out (receivers test those fields for nil).
    net = _net(game)
    game.run('local net = require("net") net.send("prop", "id", 1.25, 3, nil, "x")')
    game.run('local net = require("net") net.send("flag", true, false, 1e20, -0.5)')
    game.run('local net = require("net") net.send("short", "a", nil, nil)')
    game.run('local net = require("net") net.send("gap", nil, "b")')
    assert game.out_lines() == ["prop|1|id|1.25|3||x", "flag|2|true|false|1e+20|-0.5", "short|3|a", "gap|4||b"]


def test_sure_line_is_marked_for_coopnet(game):
    net = _net(game)
    net.sendSure("zap", "-", "-", "")
    net.send("zap", "m", "p", "1,2")
    assert game.out_lines() == ["@*R|zap|1|-|-|", "zap|2|m|p|1,2"]


def test_garbage_per_line_is_small(game):
    net = _net(game)
    per_line = game.eval('''(function()
        local net = require("net")
        for i = 1, 200 do net.send("pos", 1.5, 2.5, 3.5, "id12", i) end
        collectgarbage("collect") collectgarbage("stop")
        local before = collectgarbage("count")
        for i = 1, 1000 do net.send("pos", 1.5, 2.5, 3.5, "id12", i) end
        local kb = collectgarbage("count") - before
        collectgarbage("restart")
        return kb * 1024 / 1000
    end)()''')
    assert per_line < 200


# --- P30: out.log rotation --------------------------------------------------

def test_out_log_moves_on_past_its_size(game):
    net = _net(game)
    net.OUT_ROTATE = 60
    for i in range(6):
        net.send("door", "x" * 10)
    net.flush()
    old = _raw_out(game)
    assert old[-1] == "rotate|0|1"
    assert (game.io / "out.cur").read_text() == "1"
    new = _raw_out(game, "out.1.log")
    # Every line once, in order, across the two files.
    seqs = [l.split("|")[1] for l in old[:-1] + new]
    assert seqs == [str(i) for i in range(1, 7)]
    assert len(old) - 1 + len(new) == 6


def test_reload_resumes_the_current_out_file(game):
    net = _net(game)
    net.OUT_ROTATE = 60
    for i in range(5):
        net.send("door", "y" * 10)
    net.flush()
    size = (game.io / "out.1.log").stat().st_size
    # A hot reload: a new Lua state, the same files.
    g2 = type(game)(game.root)
    g2.clock = game.clock
    net2 = g2.require("net")
    net2.init("main")
    net2.send("door", "after")
    net2.flush()
    assert _raw_out(game, "out.1.log")[-1] == "door|1|after"
    assert (game.io / "out.1.log").stat().st_size > size


# --- P1: stale state lines ----------------------------------------------------

def test_older_state_line_of_the_same_thing_is_dropped(game):
    net = _net(game)
    game.write_in("3>npc|10|k1|c|1\n3>npc|9|k1|c|0\n3>npc|9|k2|c|0\n3>npc|10|k1|c|1\n")
    assert [m[1][1] + m[1][2] for m in _msgs(net)] == ["10k1", "9k2"]


def test_senders_are_kept_apart(game):
    net = _net(game)
    game.write_in("3>boat|50|b1|1\n4>boat|20|b1|1\n")
    assert len(_msgs(net)) == 2


def test_one_stream_per_sender_kinds_stay_bounded(game):
    net = _net(game)
    # The guard itself: the read-side coalescing (P10, test_net_coalesce.py)
    # would leave one dron line of the 299 here.
    net.COALESCE_MIN = 10 ** 9
    # dron's third field is a coordinate, anim's a speed: one key per sender.
    game.write_in("".join("2>dron|%d|%d.5|0|0|0|0|0\n" % (i, i) for i in range(1, 300)))
    game.write_in("2>dron|5|1|0|0|0|0|0\n2>anim|400|350|0|0|-|0\n2>anim|399|0|0|0|-|0\n")
    got = _msgs(net)
    assert len(got) == 299 + 1
    assert net.streamKeys(2) == 2


def test_prop_sent_before_its_rest_is_dropped(game):
    net = _net(game)
    game.write_in("2>prop|100|id7|1|2|3\n2>rest|102|id7\n2>prop|101|id7|1|2|4\n")
    assert [m[1][0] for m in _msgs(net)] == ["prop", "rest"]


CARRY = "2>prop|%d|id7|1|2|3|0|0|0||5.000|1\n"     # field 12: in the hand


def test_late_rest_does_not_end_a_new_carry(game):
    net = _net(game)
    # rest (reliable, resent) arrives after the props of the next carry.
    game.write_in("2>prop|100|id7|1\n" + CARRY % 120 + "2>rest|110|id7\n2>letgo|111|id7|0|0|0|\n" + CARRY % 121)
    assert [m[1][0] + m[1][1] for m in _msgs(net)] == ["prop100", "prop120", "prop121"]


def test_late_rest_after_a_watch_pose_still_counts(game):
    net = _net(game)
    # A pose without the hand mark (a watch) is no new carry.
    game.write_in("2>prop|100|id7|1\n2>prop|120|id7|2\n2>rest|110|id7\n")
    assert [m[1][0] for m in _msgs(net)] == ["prop", "prop", "rest"]


def test_weld_is_never_dropped(game):
    net = _net(game)
    # The game welds a crate still in the hand: the carry goes on after it.
    game.write_in(CARRY % 100 + CARRY % 105 + "2>weld|101|id7|p/x|Hull\n" + CARRY % 103 + CARRY % 106)
    assert [m[1][0] + m[1][1] for m in _msgs(net)] == ["prop100", "prop105", "weld101", "prop106"]


def test_closer_from_another_sender_does_not_drop_props(game):
    net = _net(game)
    game.write_in("1>rest|500|id7\n2>prop|100|id7|1\n")
    assert len(_msgs(net)) == 2


def test_late_zap_end_does_not_hide_a_new_shot(game):
    net = _net(game)
    game.write_in("2>zap|200|m|p|1,2\n2>zap|202|m|p|1,3\n2>zap|201|-|-|\n")
    assert [m[1][1] for m in _msgs(net)] == ["200", "202"]


def test_npcs_list_closes_and_keeps(game):
    net = _net(game)
    game.write_in("1>npc|10|a|c|1\n1>npc|11|b|c|1\n1>npc|20|c|c|1\n1>npcs|15|a\n1>npc|12|b|c|2\n")
    got = _msgs(net)
    lists = [m[1] for m in got if m[1][0] == "npcs"]
    # b was left off the list after its last line: a late b line stays out.
    # c came after the list was made: the list keeps it.
    assert lists == [["npcs", "15", "a,c"]]
    assert [m[1][2] for m in got if m[1][0] == "npc"] == ["a", "b", "c"]


def test_restarted_sender_is_heard_again(game):
    net = _net(game)
    game.write_in("2>veh|5000|v1|1\n2>veh|3|v1|2\n")
    assert len(_msgs(net)) == 2


def test_a_reliable_line_held_up_for_long_is_no_restart(game):
    # An old boat line right after it was shown as the newest.
    net = _net(game)
    game.write_in("2>veh|5000|v1|1\n2>switch|3900|k|1\n2>veh|4999|v1|2\n")
    assert [m[1][0] for m in _msgs(net)] == ["veh", "switch"]


def test_new_player_in_a_slot_starts_fresh(game):
    net = _net(game)
    game.write_in("3>veh|500|v1|1\n")
    assert len(_msgs(net)) == 1
    game.write_in("steam|0|peerleft|3|bye\nsteam|0|peer|3|x\n3>veh|4|v1|1\n")
    assert [m[1][0] for m in _msgs(net)] == ["steam", "steam", "veh"]


def test_quiet_sender_is_forgotten(game):
    net = _net(game)
    game.write_in("3>veh|500|v1|1\n")
    _msgs(net)
    game.clock += 5
    game.write_in("3>veh|4|v1|1\n")
    assert len(_msgs(net)) == 1


def test_hello_starts_a_sender_over(game):
    net = _net(game)
    game.write_in("3>veh|500|v1|1\n3>hello|1|0.7||G\n3>veh|2|v1|1\n")
    assert [m[1][0] for m in _msgs(net)] == ["veh", "hello", "veh"]


def test_events_and_positions_are_never_dropped(game):
    net = _net(game)
    game.write_in("2>door|10|a\n2>door|9|a\n2>pos|8|1|2|3\n2>pos|7|1|2|3\n2>swp|20|1=2\n2>swp|19|1=2\n")
    assert len(_msgs(net)) == 6


# --- P1: every unreliable kind is reviewed -----------------------------------
# coopnet sends session.STATE_KINDS unreliable. A kind whose sender stops on
# its own needs its last line sent with net.sendSure, or one lost line leaves
# the others with an old state for good. Reviewed per kind; a new kind in
# STATE_KINDS fails here until it is added with how its end is covered.
#   periodic: sent again and again while it lasts, and the receiver ends it
#   by itself (a timeout, a keepalive, a list) when it stops
#   sure: the line that ends the stream goes reliably (file holds sendSure)
STREAM_ENDS = {
    "pos": ("periodic", "peers.lua"),      # every frame; peers.lua times out
    "npc": ("periodic", "npc.lua"),        # all owned NPCs each round; npcs lists end them
    "boat": ("periodic", "boat.lua"),      # each round while the boat is followed
    "dron": ("periodic", "drone.lua"),     # every frame; SILENT_SECONDS at the receiver
    "anim": ("periodic", "anim.lua"),      # KEEPALIVE resend
    "swp": ("periodic", "swarms.lua"),     # every round in full
    "cflow": ("periodic", "power.lua"),    # every FLOW.SECONDS; forced flow expires
    "prop": ("sure", "props.lua"),         # rest/letgo and the sure last pose
    "veh": ("sure", "vehicles.lua"),       # line where it comes to rest, exit line
    "zap": ("sure", "zap.lua"),            # first line of a shot and the off line
    "charge": ("sure", "power.lua"),       # a batch with a level fallen to 0
}


def _repo():
    import pathlib
    return pathlib.Path(__file__).resolve().parent.parent


def _state_kinds():
    import re
    text = (_repo() / "coopnet" / "session.py").read_text(encoding="utf-8")
    m = re.search(r"^STATE_KINDS = frozenset\(\((.*?)\)\)", text, re.M)
    return set(re.findall(r'b"([a-z]+)"', m.group(1)))


def _guard_keys():
    import re
    text = (_repo() / "mod" / "CoopSync" / "Scripts" / "net.lua").read_text(encoding="utf-8")
    m = re.search(r"^local GUARD_KEY = \{(.*?)\}", text, re.M)
    return set(re.findall(r"([a-z]+)\s*=", m.group(1)))


def test_guarded_kinds_are_state_kinds():
    assert _guard_keys() <= _state_kinds()


def test_every_state_kind_is_reviewed_for_its_end():
    assert _state_kinds() == set(STREAM_ENDS)
    scripts = _repo() / "mod" / "CoopSync" / "Scripts"
    for kind, (how, name) in STREAM_ENDS.items():
        text = (scripts / name).read_text(encoding="utf-8")
        assert '"%s"' % kind in text, (kind, name)
        if how == "sure":
            assert "sendSure" in text, (kind, name)


def test_charge_drop_to_zero_and_zap_start_go_reliably():
    scripts = _repo() / "mod" / "CoopSync" / "Scripts"
    power = (scripts / "power.lua").read_text(encoding="utf-8")
    assert "sure and net.sendSure or net.send)(\"charge\"" in power
    zap = (scripts / "zap.lua").read_text(encoding="utf-8")
    assert "wasVisible and net.send or net.sendSure" in zap
    veh = (scripts / "vehicles.lua").read_text(encoding="utf-8")
    assert "ends and net.sendSure or net.send" in veh


def test_batched_state_lines_stay_under_the_unreliable_limit():
    # A swp/charge/cflow batch over session.UNRELIABLE_MAX went reliable: held
    # and resent like an event while a link was full, against P1's point.
    import re
    text = (_repo() / "coopnet" / "session.py").read_text(encoding="utf-8")
    limit = int(re.search(r"^UNRELIABLE_MAX = (\d+)", text, re.M).group(1))
    scripts = _repo() / "mod" / "CoopSync" / "Scripts"
    swarms = (scripts / "swarms.lua").read_text(encoding="utf-8")
    power = (scripts / "power.lua").read_text(encoding="utf-8")
    caps = [
        int(re.search(r"^local POS_BATCH_BYTES = (\d+)", swarms, re.M).group(1)),
        int(re.search(r"^CFG\.CHARGE_BYTES = (\d+)", power, re.M).group(1)),
        int(re.search(r"PART = (\d+)", power).group(1)),
    ]
    # Room for the kind, the sequence and the batch's own header fields.
    for cap in caps:
        assert cap + 60 <= limit, cap
