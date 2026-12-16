"""notice.lua: a short note in the world when a player joins or leaves.

The widget is replaced by notice.ui (show/hide record what would be shown);
lobby.lua's part runs through the real lobby with test_lobby's stubs.
"""
from conftest import table
from test_lobby import _host_in_world, _lobby

UI = r'''
SHOWN, HIDDEN, FAIL, BUSY = {}, 0, false, false
local notice = require("notice")
notice.init(testlog or function() end, function() return nil end)
notice.ui = {
    show = function(text) if FAIL then error("no widget") end SHOWN[#SHOWN + 1] = text return true end,
    hide = function() HIDDEN = HIDDEN + 1 end,
    busy = function() return BUSY end,
}
'''


def _notice(game):
    game.run("LOG = {} function testlog(fmt, ...) LOG[#LOG + 1] = string.format(fmt, ...) end")
    game.run(UI)
    return game.require("notice")


def _shown(game):
    return table(game.eval("SHOWN"))


def test_nothing_before_this_game_settled_in_its_world(game):
    n = _notice(game)
    n.tick(0, False)
    n.joined("Anna")                       # a guest arriving hears of everyone already there
    n.tick(1, True)
    assert _shown(game) == []
    n.joined("Bo")
    n.tick(2, True)
    assert _shown(game) == ["Bo joined the game"]


def test_one_note_at_a_time_each_for_a_few_seconds(game):
    n = _notice(game)
    n.tick(0, True)
    n.joined("Anna")
    n.left("Bo")
    n.tick(1, True)
    n.tick(3, True)
    assert _shown(game) == ["Anna joined the game"]
    n.tick(5.1, True)                      # 4 s up: hidden, then the next
    assert game.eval("HIDDEN") == 1
    n.tick(5.2, True)
    assert _shown(game) == ["Anna joined the game", "Bo left the game"]


def test_leaving_the_world_drops_what_waits(game):
    n = _notice(game)
    n.tick(0, True)
    n.joined("Anna")
    n.joined("Bo")
    n.tick(1, True)
    n.tick(2, False)                       # world left: the shown one goes, the rest too
    n.tick(3, True)
    n.tick(10, True)
    assert _shown(game) == ["Anna joined the game"]


def test_a_widget_that_fails_stops_the_notes_with_one_line(game):
    n = _notice(game)
    game.run("FAIL = true")
    n.tick(0, True)
    n.joined("Anna")
    n.tick(1, True)
    n.joined("Bo")
    n.tick(2, True)
    log = table(game.eval("LOG"))
    assert sum("notice: cannot be shown" in l for l in log) == 1
    game.run("FAIL = false")
    n.joined("Cia")
    n.tick(3, True)
    assert _shown(game) == []


def test_host_shows_who_came_and_went(game):
    lobby, net = _host_in_world(game)
    n = _notice(game)
    n.tick(0, True)
    game.write_in("steam|0|peer|2|a\n2>hello|1|x||Anna|@WIRE@\n")
    game.run("pump() pump()")
    n.tick(1, True)
    assert _shown(game) == []             # connected, still waiting for the world
    game.write_in("2>ready|2\n")
    game.run("pump()")
    n.tick(1.5, True)
    game.write_in("2>pname|2|Anna\n")      # the name again every 30 s: no new note
    game.run("pump()")
    game.write_in("steam|0|peerleft|2|bye\n")
    game.run("pump() pump()")
    n.tick(6, True)
    n.tick(6.1, True)
    n.tick(20, True)
    assert _shown(game) == ["Anna joined the game", "Anna left the game"]


def test_a_player_who_leaves_before_the_world_came_gets_no_note(game):
    lobby, net = _host_in_world(game)
    n = _notice(game)
    n.tick(0, True)
    game.write_in("steam|0|peer|2|a\n2>hello|1|x||Anna|@WIRE@\n")
    game.run("pump() pump()")
    game.write_in("steam|0|peerleft|2|bye\n")
    game.run("pump() pump()")
    for t in (1, 6, 12):
        n.tick(t, True)
    assert _shown(game) == []


def test_guest_names_players_from_the_roster_but_not_itself(game):
    lobby, net = _lobby(game)
    n = _notice(game)
    lobby.join("76561190000000001")
    game.write_in("steam|0|slot|3|8\n1>welcome|1|x||Vard|3|8|@WIRE@\n1>roster|2|1|0|Vard|1|2|5|Anna|2|3|6|Me|3\n")
    game.run("pump()")
    n.tick(0, False)                       # still arriving: those already there say nothing
    n.tick(1, True)
    game.write_in("1>roster|3|1|0|Vard|1|2|9|Bo|4|3|6|Me|3\n")   # Anna gone, Bo in her slot
    game.run("pump()")
    n.tick(1.5, True)
    game.write_in("2>ready|3\n")           # Bo's ready, passed on by the host
    game.run("pump()")
    for t in (2, 6.1, 6.2, 11):
        n.tick(t, True)
    assert _shown(game) == ["Anna left the game", "Bo joined the game"]


def test_every_language_has_the_notes():
    from conftest import SCRIPTS
    src = (SCRIPTS / "text.lua").read_text(encoding="utf-8")
    langs = src.count("joining = ")
    assert src.count("ntc_joined = \"%s") + src.count("ntc_joined = \"") >= langs
    assert src.count("ntc_joined = ") == langs and src.count("ntc_left = ") == langs


def test_a_note_waits_for_the_games_save_notice(game):
    n = _notice(game)
    n.tick(0, True)
    game.run("BUSY = true")                # "Backup created" as the host saves for the joiner
    n.joined("Anna")
    n.tick(1, True)
    n.tick(5, True)
    assert _shown(game) == []
    game.run("BUSY = false")
    n.tick(6, True)
    assert _shown(game) == ["Anna joined the game"]


def test_a_note_cut_short_by_the_game_comes_again_in_full(game):
    n = _notice(game)
    n.tick(0, True)
    n.joined("Anna")
    n.tick(1, True)
    game.run("BUSY = true")
    n.tick(2, True)                        # the game's notice over it: taken away
    assert game.eval("HIDDEN") == 1
    game.run("BUSY = false")
    n.tick(3, True)
    n.tick(6.5, True)                      # 3.5 s since shown again: still up
    assert _shown(game) == ["Anna joined the game", "Anna joined the game"]
    assert game.eval("HIDDEN") == 1


def test_a_notice_that_never_goes_does_not_hold_the_note_for_ever(game):
    n = _notice(game)
    n.tick(0, True)
    game.run("BUSY = true")
    n.joined("Anna")
    for t in (1, 5, 10.9):
        n.tick(t, True)
    assert _shown(game) == []
    n.tick(11.1, True)                     # WAIT_MAX up: shown anyway, and left in place
    n.tick(12, True)
    n.tick(14, True)
    assert _shown(game) == ["Anna joined the game"] and game.eval("HIDDEN") == 0


def test_saved_is_small_short_and_gives_way_to_a_player_note(game):
    n = _notice(game)
    game.run('SMALL = {} local notice = require("notice") notice_ui_show = notice.ui.show '
             'notice.ui.show = function(text, small) SMALL[#SMALL + 1] = small and "s" or "n" return notice_ui_show(text) end')
    n.tick(0, True)
    n.saved()
    n.tick(1, True)
    assert _shown(game) == ["Saved"] and table(game.eval("SMALL")) == ["s"]
    n.tick(3, True)
    assert game.eval("HIDDEN") == 0        # still up after 2 s
    n.tick(3.6, True)                      # 2.5 s: gone
    assert game.eval("HIDDEN") == 1
    n.saved()
    n.tick(5, True)
    n.joined("Bo")
    n.tick(5.5, True)                      # the player note pushes the small one away
    assert _shown(game)[-1] == "Bo joined the game" and table(game.eval("SMALL"))[-1] == "n"


def test_saved_waits_for_the_games_notice_and_not_before_settling(game):
    n = _notice(game)
    n.saved()                              # not in the world yet
    n.tick(0, True)
    assert _shown(game) == []
    game.run("BUSY = true")
    n.saved()
    n.tick(1, True)
    assert _shown(game) == []
    game.run("BUSY = false")
    n.tick(2, True)
    assert _shown(game) == ["Saved"]


def test_a_failure_in_one_world_does_not_stop_the_notes_in_the_next(game):
    # The game's notice can be missing for a moment (no noticeClass yet): off
    # for the rest of that world only, not for the whole process.
    n = _notice(game)
    game.run("FAIL = true")
    n.tick(0, True)
    n.joined("Anna")
    n.tick(1, True)
    assert _shown(game) == []
    game.run("FAIL = false")
    n.reset()
    n.tick(2, True)
    n.joined("Bo")
    n.tick(3, True)
    assert _shown(game) == ["Bo joined the game"]
