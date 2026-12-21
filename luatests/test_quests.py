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
    assert any("not found here" in l for l in game.eval('logs').values())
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


# Queststart: a quest that becomes active in one game is sent and started in
# the others, where it is not running or finished yet.

START = '''
-- Quest starts here (handleStart calls BeginQuest): record each call.
started = {}
function SUB:CanAcceptQuest() return true end
function SUB:BeginQuest(_, quest, state) started[#started + 1] = quest.name return nil end
function nStart() return #started end
'''

STARTTHROWS = '''
THROW = {}
local sq = SUB.BeginQuest
function SUB:BeginQuest(...) if THROW.start then THROW.start = nil error("not now") end return sq(self, ...) end
'''


def test_a_quest_that_becomes_active_here_is_sent(game):
    game.run(SETUP)
    game.run(POLL)
    game.run(START)
    game.run('addQuest("Q") STATE.Q = { status = 1, tasks = {} } poll(10)')
    assert game.eval('nSent("queststart")') == 0          # Available is not active
    game.run('STATE.Q.status = 4 poll(20)')               # Available -> InProgress
    assert list(game.eval('sent').values()) == ["queststart|Q"]
    game.run('poll(30)')                                  # same state: nothing more
    assert game.eval('nSent("queststart")') == 1


def test_a_new_quest_seen_active_is_sent(game):
    game.run(SETUP)
    game.run(POLL)
    game.run(START)
    game.run('addQuest("Q") poll(10)')                    # first read without Q
    game.run('STATE.Q = { status = 3, tasks = {} } poll(20)')   # new here, Starting
    assert game.eval('nSent("queststart")') == 1


def test_a_quest_started_by_another_player_is_started_here_once(game):
    game.run(SETUP)
    game.run(POLL)
    game.run(START)
    game.run('addQuest("Q") STATE.Q = { status = 1, tasks = {} } poll(10)')
    game.run('msg("queststart", 2, "Q")')
    assert list(game.eval('started').values()) == ["Q"]
    game.run('msg("queststart", 3, "Q")')                # started on another's word already
    assert game.eval('nStart()') == 1
    game.run('STATE.Q.status = 4 poll(20)')               # now active here: not sent back
    assert game.eval('nSent("queststart")') == 0


def test_a_quest_running_or_finished_here_is_not_started_again(game):
    game.run(SETUP)
    game.run(POLL)
    game.run(START)
    game.run('addQuest("Q1") addQuest("Q2") STATE.Q1 = { status = 4, tasks = {} } STATE.Q2 = { status = 6, tasks = {} } poll(10)')
    game.run('msg("queststart", 2, "Q1") msg("queststart", 3, "Q2")')
    assert game.eval('nStart()') == 0


def test_a_queststart_before_the_first_read_is_handled_after_it(game):
    game.run(SETUP)
    game.run(POLL)
    game.run(START)
    game.run('addQuest("Q") addQuest("R") msg("queststart", 2, "Q") msg("queststart", 3, "R")')
    assert game.eval('nStart()') == 0                    # kept until the first read
    game.run('STATE.Q = { status = 1, tasks = {} } poll(10)')   # Q known, R absent
    assert sorted(game.eval('started').values()) == ["Q", "R"]


def test_a_start_whose_call_threw_is_tried_again(game):
    game.run(SETUP)
    game.run(POLL)
    game.run(START)
    game.run(STARTTHROWS)
    game.run('addQuest("Q") STATE.Q = { status = 1, tasks = {} } poll(10)')
    game.run('THROW.start = true msg("queststart", 2, "Q")')
    assert game.eval('nStart()') == 0
    assert any("not now" in l for l in game.eval('logs').values())
    game.run('msg("queststart", 3, "Q")')                # threw: not marked, tried again
    assert list(game.eval('started').values()) == ["Q"]


def test_a_quest_that_ended_and_starts_again_here_is_sent_again(game):
    game.run(SETUP)
    game.run(POLL)
    game.run(START)
    game.run('addQuest("Q") STATE.Q = { status = 1, tasks = {} } poll(10)')
    game.run('msg("queststart", 2, "Q")')                # started on another player's word
    game.run('STATE.Q.status = 4 poll(20)')
    assert game.eval('nSent("queststart")') == 0
    game.run('STATE.Q.status = 7 poll(30)')              # Failed here: forgets the mark
    game.run('STATE.Q.status = 4 poll(40)')              # InProgress again
    assert game.eval('nSent("queststart")') == 1


def test_switched_off_a_queststart_is_only_logged(game):
    """The switch (quests.lua CFG.START): off, the other games only log it."""
    game.run(SETUP)
    game.run(START)
    game.run('quests.CFG.START = false addQuest("Q") msg("queststart", 3, "Q")')
    assert game.eval("#started") == 0
    assert any("quest Q: became active for player 3, not started here" in l for l in game.eval("logs").values())


# A quest begun here on another player's word that does not start: after
# CFG.START_WAIT seconds it is said in the log (log.warn) and forgotten, so
# the player's own start is sent later. quests.lua measures with os.clock().

CLOCKED = '''
-- The clock handleStart and the poll read: tests move it by hand.
CLOCK = 100
os.clock = function() return CLOCK end
'''


def _begun_on_another_word(game, name="Q"):
    """SETUP + poll state: the first poll shows Q Available, then a
    queststart message from another player begins it here."""
    game.run(SETUP)
    game.run(POLL)
    game.run(START)
    game.run(CLOCKED)
    game.run(f'addQuest("{name}") STATE.{name} = {{ status = 1, tasks = {{}} }} poll(10)')


def test_a_quest_begun_here_that_does_not_start_is_said_and_forgotten(game):
    _begun_on_another_word(game)
    game.run('msg("queststart", 2, "Q")')
    assert list(game.eval('started').values()) == ["Q"]   # BeginQuest called once
    game.run('poll(20)')                                  # START_WAIT (10 s) not yet passed
    assert not any("did not start" in l for l in game.eval('logs').values())
    game.run('CLOCK = CLOCK + 10 poll(30)')               # waited long enough, Q still Available
    assert any("quest Q: begun here on another player's word, but it did not start" in l
               for l in game.eval('logs').values())
    game.run('STATE.Q.status = 4 poll(40)')               # the player's own start
    assert game.eval('nSent("queststart")') == 1          # forgotten: the start is sent


def test_a_quest_begun_here_that_runs_is_not_reported(game):
    _begun_on_another_word(game)
    game.run('msg("queststart", 2, "Q")')
    assert game.eval('nStart()') == 1
    game.run('STATE.Q.status = 3 poll(20)')               # Starting: it is running here
    game.run('CLOCK = CLOCK + 20 poll(30) poll(40)')      # long past START_WAIT
    assert not any("did not start" in l for l in game.eval('logs').values())
    assert game.eval('nSent("queststart")') == 0          # begun on the other's word: not sent back


def test_the_log_says_who_got_the_quest_and_whether_the_game_lets_this_player_accept_it(game):
    _begun_on_another_word(game)
    game.run('msg("queststart", 3, "Q")')                 # SUB:CanAcceptQuest returns true (START)
    assert any("quest Q: got by player 3, begun here: the game lets this player accept it" in l
               for l in game.eval('logs').values())
    game.run('addQuest("R") STATE.R = { status = 1, tasks = {} } poll(20)')
    game.run('SUB.CanAcceptQuest = function() return false end')
    game.run('msg("queststart", 4, "R")')
    assert any("quest R: got by player 4, begun here: the game would not let this player accept it" in l
               for l in game.eval('logs').values())
    assert sorted(game.eval('started').values()) == ["Q", "R"]   # begun either way


TRIG = '''
TRIGS = {}
HOOKS = {}
function addTrig(name, on, remain)
    local a = { n = name, Triggered = on, RemainTriggered = remain }
    function a:IsValid() return true end
    function a:GetFName() return { ToString = function() return self.n end } end
    TRIGS[#TRIGS + 1] = a
    return a
end
FindAllOf = function(cls) if cls == "BP_PersistentOverlapTrigger_Actor_C" then return TRIGS end end
StaticFindObject = function(p) return { IsValid = function() return true end, GetAddress = function() return 7 end } end
package.loaded.native = { hooks = function() return true end,
    onCall = function(path, fn) local n = path:match(":(.+)$") HOOKS[n] = (HOOKS[n] or 0) + 1 _G["on" .. n] = fn return true end }
function read() end
clock = 0
function tick(t) clock = t quests.hookTriggers(t) end
'''


def test_the_trigger_functions_are_hooked_once_through_the_dll(game):
    game.run(SETUP + TRIG)
    game.run('tick(1) tick(10) quests.reset() tick(20)')
    assert dict(game.eval("HOOKS").items()) == {"CheckTrigger": 1, "RunBlueprintLogic": 1, "OnPersistentActorPostLoad": 1, "ReceiveBeginPlay": 1}


def test_a_trigger_that_stays_on_is_sent_when_it_turns_on_here(game):
    game.run(SETUP + TRIG)
    game.run('room = addTrig("Room2", false, true) bay = addTrig("Bay2", false, false) old = addTrig("Old", true, true) tick(1)')
    game.run('onOnPersistentActorPostLoad(old) onCheckTrigger(old) onCheckTrigger(room)')
    assert game.eval('nSent("questtrig")') == 0            # on from its save; Room2 still off
    game.run('room.Triggered = true bay.Triggered = true onCheckTrigger(room) onCheckTrigger(bay) onRunBlueprintLogic(room)')
    assert list(game.eval('sent').values()) == ["questtrig|Room2"]


def test_no_trigger_is_kept_or_read_between_calls(game):
    game.run(SETUP + TRIG)
    game.run('room = addTrig("Room2", false, true) tick(1)')
    game.run('setmetatable(room, { __index = function() error("read outside a call") end })')
    game.run('for i = 1, 200 do tick(1 + i) end')        # ticks alone touch no trigger
    assert game.eval('nSent("questtrig")') == 0


def test_a_trigger_from_another_player_is_set_here_and_not_sent_back(game):
    game.run(SETUP + TRIG)
    game.run('room = addTrig("Room2", false, true) tick(1)')
    game.run('msg("questtrig", 2, "Room2")')
    assert game.eval('room.Triggered') is True
    game.run('onCheckTrigger(room)')
    assert game.eval('nSent("questtrig")') == 0


def test_a_trigger_not_loaded_yet_is_set_when_it_loads(game):
    game.run(SETUP + TRIG)
    game.run('addTrig("Other", false, true) tick(1)')
    game.run('msg("questtrig", 2, "Room3")')
    game.run('late = addTrig("Room3", false, true) onOnPersistentActorPostLoad(late)')
    assert game.eval('late.Triggered') is True
    assert game.eval('nSent("questtrig")') == 0


# questskills.lua: what a mission's finished steps give of skills follows the
# mission's state (report 20261221-202550).

def test_every_missions_state_is_told_when_first_read_and_at_each_change(game):
    game.run(SETUP)
    game.run(POLL)
    game.run('told = {} package.loaded.questskills = { note = function(name, s) told[#told + 1] = name .. " " .. s end }')
    game.run('addQuest("Q") addQuest("R") STATE.Q = { status = 4, tasks = {} } STATE.R = { status = 6, tasks = { [0] = 1 } } poll(10)')
    assert sorted(game.eval('told').values()) == ["Q InProgress", "R Completed 0=1"]
    game.run('poll(20)')
    assert game.eval('#told') == 2
    # A step completed here on another player's word.
    game.run('msg("questtask", 2, "Q", "1") STATE.Q.tasks[1] = 1 poll(30)')
    assert list(game.eval('told').values())[2:] == ["Q InProgress 1=1"]
    # questskills.lua asks which steps are done.
    assert game.eval('quests.taskDone("Q", 1)') is True and game.eval('quests.taskDone("Q", 0)') is False
