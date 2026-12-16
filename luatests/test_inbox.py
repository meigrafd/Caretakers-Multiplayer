"""inbox.lua (audit #58): the guest's loading buffer and the tick's backlog,
moved out of main.lua so they run here. What a guest keeps while its world
loads (not the streams sent again anyway; only the newest pose per sender
and object, behind what ended a movement), the order it is replayed in, the
lines of a player who left (gone from both, not those of a later player in
the slot), the frame/tick split with the save cut, and the tick's budget.

main.lua decides when each is called; that wiring stays a text check
(test_drift, test_latency, test_crumb)."""
import pytest

from conftest import table

SETUP = '''
logs = {}
net = require("net")
net.HOST = 1
inbox = require("inbox")
inbox.init(function(fmt, ...) logs[#logs + 1] = string.format(fmt, ...) end)
inbox.worldLeft()
n = 0
function m(kind, from, obj, extra)
    n = n + 1
    return { kind, tostring(n), obj, extra, from = from, tag = kind .. (obj and (":" .. obj) or "") .. "@" .. tostring(from) .. "#" .. n }
end
function keep(kind, from, obj, extra) inbox.keepEarly(m(kind, from, obj, extra)) end
-- What the tick gets now, as tags.
function tags(list)
    local out = {}
    for _, x in ipairs(list) do out[#out + 1] = x.tag end
    return out
end
function replay() inbox.release() return tags(inbox.take({})) end
'''


def _start(game):
    game.run(SETUP)


def _replay(game):
    return table(game.eval('replay()'))


def test_streams_sent_again_are_not_kept_the_rest_in_order(game):
    _start(game)
    game.run('keep("pos", 2) keep("drop", 2, "a") keep("boat", 3) keep("bp", 3, "k") keep("fx", 2) keep("gone", 4, "b")')
    assert _replay(game) == ["drop:a@2#2", "bp:k@3#4", "gone:b@4#6"]


def test_only_the_newest_pose_stays_behind_what_ended_the_movement(game):
    _start(game)
    # prop, prop, letgo: the first pose is blanked, the second stays before the letgo.
    game.run('keep("prop", 2, "c") keep("prop", 2, "c") keep("letgo", 2, "c")')
    assert _replay(game) == ["prop:c@2#2", "letgo:c@2#3"]


def test_a_carry_after_the_end_does_not_take_the_pose_its_rest_stands_on(game):
    _start(game)
    game.run('keep("prop", 2, "c") keep("rest", 2, "c") keep("prop", 2, "c") keep("prop", 2, "c")')
    assert _replay(game) == ["prop:c@2#1", "rest:c@2#2", "prop:c@2#4"]


def test_poses_of_different_senders_and_objects_are_kept_apart(game):
    _start(game)
    game.run('keep("prop", 2, "c") keep("prop", 3, "c") keep("veh", 2, "c") keep("prop", 2, "d") keep("prop", 3, "c")')
    assert _replay(game) == ["prop:c@2#1", "veh:c@2#3", "prop:d@2#4", "prop:c@3#5"]


def test_a_full_buffer_drops_later_lines_and_says_so_once(game):
    _start(game)
    game.run('inbox.EARLY_MAX = 3')
    for i in range(6):
        game.run(f'keep("drop", 2, "x{i}")')
    assert game.eval('inbox.release()') == 3
    assert len([l for l in table(game.eval('logs')) if "full" in l]) == 1
    game.run('inbox.EARLY_MAX = 20000')


def test_release_counts_what_early_held_and_empties_it(game):
    _start(game)
    game.run('keep("prop", 2, "c") keep("prop", 2, "c")')
    assert game.eval('inbox.release()') == 2              # the blanked entry too
    assert game.eval('inbox.release()') == 0
    assert game.eval('#inbox.take({})') == 1


def test_a_player_who_left_takes_its_waiting_lines_with_it(game):
    _start(game)
    game.run('keep("drop", 4, "a") keep("drop", 2, "b") keep("prop", 4, "c")')
    game.run('keep("onback", 1, "crate", "4") keep("onback", 1, "crate2", "2")')
    # And in the backlog (a line the frame hook left for the tick).
    game.run('inbox.split({ m("bp", 4, "k"), m("bp", 3, "k") })')
    game.run('inbox.dropFrom(4)')
    assert _replay(game) == ["bp:k@3#7", "drop:b@2#2", "onback:crate2@1#5"]


def test_a_new_player_in_the_slot_keeps_its_lines(game):
    _start(game)
    game.run('keep("drop", 4, "old") inbox.dropFrom(4) keep("drop", 4, "new") keep("prop", 4, "c")')
    assert _replay(game) == ["drop:new@4#2", "prop:c@4#3"]


def test_a_dropped_pose_does_not_blank_a_later_one(game):
    # early is blanked in place: the index kept for a pose stays right.
    _start(game)
    game.run('keep("prop", 4, "c") keep("prop", 2, "c") inbox.dropFrom(4) keep("prop", 2, "c")')
    assert _replay(game) == ["prop:c@2#3"]


def test_the_frame_hook_takes_only_its_kinds_and_nothing_after_a_save_cut(game):
    _start(game)
    fast = table(game.eval('tags(inbox.split({ m("pos", 2), m("drop", 2, "a"), m("prop", 2, "c"), m("savecut", 1), m("pos", 3) }))'))
    assert fast == ["pos@2#1", "prop:c@2#3"]
    # The tick: what waited first, in wire order, then what it reads now.
    got = table(game.eval('tags(inbox.take({ m("pos", 2) }))'))
    assert got == ["drop:a@2#2", "savecut@1#4", "pos@3#5", "pos@2#6"]
    # Until the cut is handled the frame hook keeps leaving everything.
    assert table(game.eval('tags(inbox.split({ m("pos", 2) }))')) == []
    game.run('inbox.handled("savecut")')
    assert table(game.eval('tags(inbox.split({ m("pos", 2) }))')) == ["pos@2#8"]


def test_lines_over_the_budget_go_back_ahead_of_what_waits(game):
    _start(game)
    game.run('inbox.split({ m("drop", 2, "late") })')
    game.run('batch = inbox.take({ m("drop", 2, "a"), m("drop", 2, "b"), m("drop", 2, "c") })')
    assert table(game.eval('tags(batch)')) == ["drop:late@2#1", "drop:a@2#2", "drop:b@2#3", "drop:c@2#4"]
    game.run('inbox.split({ m("drop", 3, "frame") })')     # came meanwhile
    game.run('inbox.putBack(batch, 3)')
    assert game.eval('inbox.backlogEmpty()') is False
    assert table(game.eval('tags(inbox.take({}))')) == ["drop:b@2#3", "drop:c@2#4", "drop:frame@3#5"]
    assert game.eval('inbox.backlogEmpty()') is True


def test_the_save_cut_drops_what_was_kept(game):
    _start(game)
    game.run('keep("drop", 2, "a") keep("prop", 2, "c") keep("prop", 2, "c")')
    assert game.eval('inbox.saveCut()') == 2
    assert _replay(game) == []


def test_a_new_world_forgets_the_buffer_and_the_cut(game):
    _start(game)
    game.run('keep("drop", 2, "a") inbox.split({ m("savecut", 1) }) inbox.take({}) inbox.worldLeft()')
    assert _replay(game) == []
    assert table(game.eval('tags(inbox.split({ m("pos", 2) }))')) == ["pos@2#3"]


@pytest.mark.parametrize("line,want", [
    ('{ "pos" }', True), ('{ "sum" }', True), ('{ "zap", "1", "x" }', True), ('{ "zap", "1", "H" }', False),
    ('{ "fx" }', False), ('{ "drop" }', False),
])
def test_counted_kinds(game, line, want):
    _start(game)
    assert game.eval(f'inbox.counted({line})') is want


def test_a_leavers_word_on_a_world_object_stays(game):
    # A switch flipped just before leaving: this game's store has the word,
    # so the world must get it too (the comparison would see nothing to mend).
    _start(game)
    game.run('keep("switch", 4, "iS", "1") keep("drop", 4, "a") keep("doorstate", 4, "/Game/D", "2")')
    game.run('inbox.split({ m("paint", 4, "boat"), m("bp", 4, "k") })')
    game.run('inbox.dropFrom(4)')
    assert _replay(game) == ["paint:boat@4#4", "switch:iS@4#1", "doorstate:/Game/D@4#3"]
