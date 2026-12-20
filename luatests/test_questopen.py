"""questopen.lua: a mission step another player did that the game keeps open
in this player's list is noted with who did it, said once in the world, and
kept for the Multiplayer window (also after a restart). Players took such an
open step for one each of them has to do (user 2026-12-18)."""
from test_quests import SETUP, POLL

OPEN = r'''
STORE, NOTES, ROLE, WORLD = {}, {}, "host", "w1"
store = { getIn = function(k, s) return STORE[k] and STORE[k][s] end,
          setIn = function(k, s, v) STORE[k] = STORE[k] or {} STORE[k][s] = v end }
LOBBY = { role = function() return ROLE end, worldId = function() return WORLD end,
          guestKey = function() return "host_" .. WORLD end,
          nameOf = function(slot) return ({ [2] = "Anna", [3] = "Bo" })[slot] end }
QO = require("questopen")
QO.init(store, LOBBY, { questStep = function(name) NOTES[#NOTES + 1] = name end }, function() end)
function named(q, title, tasks)
    q.Name = { ToString = function() return title end }
    q.TasksArray = { ForEach = function(_, fn)
        for i, text in ipairs(tasks) do
            fn(i, { get = function() return { bOptional = false, Description = { ToString = function() return text end } } end })
        end
    end }
end
'''


def _setup(game, logic=True):
    game.run(SETUP)
    game.run(POLL)
    game.run(OPEN)
    game.run('q = addQuest("Q") named(q, "Star Child", { "Find it", "Recycle it" }) LOGIC_TASKS = %s' % ('true' if logic else 'false'))


def test_a_step_the_game_keeps_open_is_noted_with_who_did_it(game):
    _setup(game)
    game.run('msg("questtask", 2, "Q", "1") QO.tick(29)')
    assert game.eval('#QO.entries()') == 0 and game.eval('#NOTES') == 0      # not before it stayed open 30 s
    game.run('QO.tick(30) QO.tick(60)')
    e = game.eval('QO.entries()[1]')
    assert (e.quest, e.idx, e.by, e.title, e.task, e.state) == ("Q", 1, "Anna", "Star Child", "Recycle it", None)
    assert list(game.eval('NOTES').values()) == ["Anna"]
    assert game.eval('QO.openCount()') == 1
    assert any("still open here" in l for l in game.eval('logs').values())


def test_a_step_the_game_takes_is_not_noted(game):
    _setup(game, logic=False)
    game.run('msg("questtask", 2, "Q", "1")')
    assert game.eval('#QO.entries()') == 0 and game.eval('#NOTES') == 0


def test_the_same_step_from_two_players_is_noted_and_said_once(game):
    _setup(game)
    game.run('msg("questtask", 2, "Q", "1") msg("questtask", 3, "Q", "1") QO.tick(31) msg("questtask", 3, "Q", "1") QO.tick(70)')
    assert game.eval('#QO.entries()') == 1 and game.eval('#NOTES') == 1


def test_done_here_too_and_mission_finished_are_marked_not_removed(game):
    _setup(game)
    game.run('STATE.Q = { status = 4, tasks = {} } poll(10)')
    game.run('msg("questtask", 2, "Q", "0") msg("questtask", 2, "Q", "1") QO.tick(31)')
    assert game.eval('QO.openCount()') == 2
    # The player does one step here too: no longer listed.
    game.run('STATE.Q.tasks[0] = 1 DONE.Q = { [0] = true } poll(20)')
    assert game.eval('#QO.entries()') == 1 and game.eval('QO.entries()[1].idx') == 1 and game.eval('QO.openCount()') == 1
    assert game.eval('nSent("questtask")') == 0              # the others have it already
    game.run('STATE.Q.status = 6 poll(30)')
    assert game.eval('QO.entries()[1].state') == "done"
    assert game.eval('#QO.entries()') == 1                   # kept, to read again


def test_the_list_is_kept_per_world_and_comes_back_after_a_restart(game):
    _setup(game)
    game.run('msg("questtask", 2, "Q", "1") QO.tick(31)')
    game.run('QO.reset()')                                   # a new game run reads the file
    assert game.eval('QO.entries()[1].by') == "Anna"
    game.run('WORLD = "w2" QO.reset()')
    assert game.eval('#QO.entries()') == 0
    game.run('ROLE = "guest" WORLD = "w1" QO.reset()')       # a guest's list is its own
    assert game.eval('#QO.entries()') == 0


def test_newest_first_and_texts_that_cannot_be_read(game):
    _setup(game)
    game.run('r = addQuest("R") msg("questtask", 2, "Q", "0") msg("questtask", 3, "R", "1") QO.tick(31)')
    e = game.eval('QO.entries()[1]')
    assert (e.quest, e.by, e.title, e.task) == ("R", "Bo", None, None)
    assert game.eval('QO.entries()[2].quest') == "Q"


def test_a_step_this_game_completes_itself_a_little_later_is_never_noted(game):
    # Report 20261218-215834: the host began a mission whose first steps were
    # true in the world already; the guests' games completed them 6 s later.
    _setup(game)
    game.run('STATE.Q = { status = 4, tasks = {} } poll(10)')
    game.run('QO.tick(100) msg("questtask", 2, "Q", "0") msg("questtask", 2, "Q", "1") QO.tick(106)')
    game.run('STATE.Q.tasks[0] = 1 DONE.Q = { [0] = true } poll(20) QO.tick(140)')
    es = game.eval('QO.entries()')
    assert len(es) == 1 and es[1].idx == 1                   # only the one that stayed open
    assert list(game.eval('NOTES').values()) == ["Anna"]


def test_a_mission_finished_meanwhile_leaves_no_note(game):
    _setup(game)
    game.run('STATE.Q = { status = 4, tasks = {} } poll(10)')
    game.run('msg("questtask", 2, "Q", "1") STATE.Q.status = 6 poll(20) QO.tick(40)')
    assert game.eval('#QO.entries()') == 0 and game.eval('#NOTES') == 0
