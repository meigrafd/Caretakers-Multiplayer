"""quests.lua: a finished quest and its tasks between the games. With N
players every game that completed the union of the tasks sent questdone, and
each questdone called CompleteQuest again (audit #67): a questtask and
questdone from slots 3 to 8 made 7 calls in one game. A quest completed here
(on any word) is completed once."""

SETUP = '''
calls = { quest = {}, task = {} }
sent = {}
logs = {}
-- Quest assets by name; each with its task list (optional flags).
QUESTS = {}
function addQuest(name, optional)
    local q = { name = name, tasks = optional or { false, false } }
    function q:IsValid() return true end
    function q:GetFName() return { ToString = function() return self.name end } end
    function q:GetFullName() return "VoyageQuest /Game/Q/" .. self.name .. "." .. self.name end
    q.TasksArray = { ForEach = function(_, fn)
        for i, opt in ipairs(q.tasks) do fn(i, { get = function() return { bOptional = opt } end }) end
    end }
    QUESTS[#QUESTS + 1] = q
    return q
end
FindObjects = function(_, cls) if cls == "VoyageQuest" then return QUESTS end return {} end
-- Tasks done in this game: quest name -> { [index] = true }.
DONE = {}
SUB = {}
function SUB:IsValid() return true end
function SUB:GetQuestObject(_, quest)
    local qo = { quest = quest }
    function qo:IsValid() return true end
    function qo:IsTaskCompleted(i) return (DONE[quest.name] or {})[i] == true end
    return qo
end
function SUB:CompleteQuest(_, quest) calls.quest[#calls.quest + 1] = quest.name return true end
function SUB:CompleteTask(_, quest, i)
    calls.task[#calls.task + 1] = quest.name .. "#" .. i
    -- A logic task (type 18) is not changed by CompleteTask (quests.lua).
    if LOGIC_TASKS then return true end
    DONE[quest.name] = DONE[quest.name] or {}
    DONE[quest.name][i] = true
    return true
end
FindFirstOf = function(cls) if cls == "VoyageQuestSubsystem" then return SUB end end
PC = {}
NET = { send = function(...) sent[#sent + 1] = table.concat({ ... }, "|") end }
quests = require("quests")
quests.init(NET, function(fmt, ...) logs[#logs + 1] = string.format(fmt, ...) end, function() return PC end)
function msg(kind, from, ...)
    local m = { kind, "1", ... }
    m.from = from
    quests.handle(m)
end
function nQuest() return #calls.quest end
function nSent(kind) local n = 0 for _, l in ipairs(sent) do if l:sub(1, #kind + 1) == kind .. "|" then n = n + 1 end end return n end
'''


def _setup(game):
    game.run(SETUP)
    game.run('addQuest("Q") DONE.Q = { [0] = true }')     # task 0 done here


def test_questtask_and_questdone_from_six_players_complete_once(game):
    _setup(game)
    game.run('msg("questtask", 2, "Q", "1")')            # the last task: the union is complete
    assert game.eval('nQuest()') == 1 and game.eval('nSent("questdone")') == 1
    game.run('for slot = 3, 8 do msg("questdone", slot, "Q") end')
    assert game.eval('nQuest()') == 1
    assert game.eval('nSent("questdone")') == 1


def test_two_players_questdone_before_the_task(game):
    _setup(game)
    game.run('msg("questdone", 2, "Q") msg("questtask", 2, "Q", "1")')
    assert game.eval('nQuest()') == 1
    assert game.eval('calls.task[1]') == "Q#1"


def test_a_second_questdone_changes_nothing(game):
    _setup(game)
    game.run('msg("questdone", 2, "Q") msg("questdone", 2, "Q")')
    assert game.eval('nQuest()') == 1


def test_a_quest_not_here_is_completed_when_it_comes(game):
    _setup(game)
    game.run('msg("questdone", 2, "Later")')
    assert game.eval('nQuest()') == 0
    assert any("finns inte här" in l for l in game.eval('logs').values())
    game.run('addQuest("Later") msg("questdone", 3, "Later")')
    assert game.eval('nQuest()') == 1


def test_after_reset_a_quest_is_completed_again(game):
    _setup(game)
    game.run('msg("questdone", 2, "Q") quests.reset() msg("questdone", 2, "Q")')
    assert game.eval('nQuest()') == 2


# Audit #68: several senders, and the poll's own words.

def test_tasks_from_two_players_make_the_union_here(game):
    game.run(SETUP)
    game.run('addQuest("Q") LOGIC_TASKS = true')           # nothing done here, nor by CompleteTask
    game.run('msg("questtask", 2, "Q", "0")')
    assert game.eval('nQuest()') == 0
    game.run('msg("questtask", 3, "Q", "1")')
    assert game.eval('nQuest()') == 1 and game.eval('nSent("questdone")') == 1
    assert sorted(game.eval('calls.task').values()) == ["Q#0", "Q#1"]


def test_an_optional_task_is_not_needed(game):
    game.run(SETUP)
    game.run('addQuest("Q", { false, true }) msg("questtask", 4, "Q", "0")')
    assert game.eval('nQuest()') == 1


POLL = '''
-- The player's quest state the poll reads: name -> { status, tasks = { [i] = n } }.
STATE = {}
local function arr(t)
    return { ForEach = function(_, fn) for k, v in pairs(t) do fn({ get = function() return k end }, { get = function() return v end }) end end }
end
PS = { IsValid = function() return true end }
PS.PlayerGameProgress = { Quests = { QuestState = { ForEach = function(_, fn)
    for name, d in pairs(STATE) do
        fn({ get = function() return { PrimaryAssetName = { ToString = function() return name end } } end },
           { get = function() return { Status = d.status, TaskProgress = arr(d.tasks) } end })
    end
end } } }
PC.PlayerState = PS
function poll(t) quests.tick(t) end
'''


def test_the_poll_sends_own_progress_but_not_what_came_from_others(game):
    game.run(SETUP)
    game.run(POLL)
    game.run('addQuest("Q") addQuest("R") STATE.Q = { status = 4, tasks = {} } STATE.R = { status = 4, tasks = {} } poll(10)')
    game.run('STATE.Q.tasks[0] = 1 DONE.Q = { [0] = true } poll(20)')
    assert list(game.eval('sent').values()) == ["questtask|Q|0"]
    game.run('STATE.Q.status = 6 poll(30)')                 # finished here
    assert game.eval('nSent("questdone")') == 1
    # R's task done here on another player's word: not sent back.
    game.run('msg("questtask", 3, "R", "0") STATE.R.tasks[0] = 1 poll(40)')
    assert game.eval('nSent("questtask")') == 1
    game.run('msg("questdone", 3, "R") STATE.R.status = 6 poll(50)')
    assert game.eval('nSent("questdone")') == 1            # R was the other's word


# Review L10: a game call that throws leaves no mark, so it is tried again.

THROWS = '''
THROW = {}
local cq, ct = SUB.CompleteQuest, SUB.CompleteTask
function SUB:CompleteQuest(...) if THROW.quest then THROW.quest = nil error("not now") end return cq(self, ...) end
function SUB:CompleteTask(...) if THROW.task then THROW.task = nil error("not now") end return ct(self, ...) end
'''


def test_a_questdone_whose_call_threw_is_tried_again(game):
    _setup(game)
    game.run(THROWS)
    game.run('THROW.quest = true msg("questdone", 2, "Q")')
    assert game.eval('nQuest()') == 0
    game.run('msg("questdone", 3, "Q")')
    assert game.eval('nQuest()') == 1


def test_a_union_whose_call_threw_is_completed_by_a_later_questdone(game):
    game.run(SETUP)
    game.run(THROWS)
    game.run('addQuest("Q") LOGIC_TASKS = true msg("questtask", 2, "Q", "0")')
    game.run('THROW.quest = true msg("questtask", 3, "Q", "1")')
    assert game.eval('nQuest()') == 0 and game.eval('nSent("questdone")') == 0
    game.run('msg("questdone", 3, "Q")')
    assert game.eval('nQuest()') == 1


def test_a_task_whose_call_threw_is_sent_when_done_here(game):
    game.run(SETUP)
    game.run(POLL)
    game.run(THROWS)
    game.run('addQuest("R") STATE.R = { status = 4, tasks = {} } poll(10)')
    game.run('THROW.task = true msg("questtask", 3, "R", "0")')
    assert game.eval('nSent("questtask")') == 0
    # The player does it himself: the others hear of it.
    game.run('STATE.R.tasks[0] = 1 DONE.R = { [0] = true } poll(20)')
    assert game.eval('nSent("questtask")') == 1
