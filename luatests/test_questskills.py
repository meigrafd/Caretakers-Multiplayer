"""questskills.lua: the skills a mission's steps give are every player's.
"First Roots" (report 20261221-202550): the step "build an Eden farming tile"
ends with the skills for seven Eden parts; the host's word completed the step
for the guests before their own game got there, and they kept two Eden parts
in the build menu where the host had eight."""

SCENE = r'''
logs, given = {}, {}
local nextAddr = 0
local function obj(cls, name, outer, extra)
    local o = extra or {}
    nextAddr = nextAddr + 1
    local addr = nextAddr
    o.IsValid = function() return true end
    o.GetAddress = function() return addr end
    o.GetFName = function() return { ToString = function() return name end } end
    o.GetFullName = function() return cls .. " /Game/X/" .. name .. "." .. name end
    o.GetClass = function() return { GetFName = function() return { ToString = function() return cls end } end } end
    o.GetOuter = function() return outer or NONE end
    return o
end
NONE = { IsValid = function() return false end }
local function arr(list)
    return { ForEach = function(_, fn) for i, v in ipairs(list) do fn(i, { get = function() return v end }) end end }
end
function skill(name) return obj("VoyageSkill", name) end
S = {}
for _, n in ipairs({ "Frame", "Steel", "Farm", "Tile", "Corner", "Stair", "Bonus", "Last", "Either" }) do S[n] = skill(n) end
GIVERS = {}
function giver(outer, names)
    local list = {}
    for _, n in ipairs(names) do list[#list + 1] = S[n] end
    local g = obj("BP_QuestLogic_UnlockSkill_C", "BP_QuestLogic_UnlockSkill_C", outer, { Skills = arr(list) })
    GIVERS[#GIVERS + 1] = g
    return g
end
function logic(cls, outer) return obj(cls, cls, outer) end
-- The mission as the game's data has it: a start chain, and one chain per step.
function mission(name)
    local q = obj("VoyageQuest", name, obj("Package", "/Game/X/" .. name))
    local start = logic("BP_QuestLogic_And_C", q)
    giver(start, { "Frame", "Steel" })
    local t0 = logic("BP_QuestLogic_And_C", q)              -- sail there: gives nothing
    local t1 = logic("BP_QuestLogic_And_C", q)              -- build the frame
    giver(t1, { "Farm" })
    local t2 = logic("BP_QuestLogic_And_C", q)              -- build the tile
    giver(t2, { "Farm" })
    giver(t2, { "Tile", "Corner", "Farm", "Stair" })
    local t3 = logic("BP_QuestLogic_And_C", q)              -- may be left out
    giver(t3, { "Bonus" })
    local finish = logic("BP_QuestLogic_And_C", q)
    giver(finish, { "Last" })
    local function task(l, optional) return { CustomTaskLogic = l, bOptional = optional or false } end
    q.TasksArray = arr({ task(t0), task(t1), task(t2), task(t3, true) })
    q.OnStartCustomLogic, q.OnEndCustomLogic = arr({ start }), arr({ finish })
    return q, t2
end
FOUND = 0
function FindObjects(_, cls)
    FOUND = FOUND + 1
    if cls == "BP_QuestLogic_UnlockSkill_C" then return GIVERS end
end
-- quests.lua and prog.lua as this module sees them.
DONE, SETTLED, PLAYER = {}, true, true
package.loaded.quests = { taskDone = function(name, idx)
    if DONE[name] == nil then return nil end        -- the game no longer answers for it
    return DONE[name][idx] == true
end }
package.loaded.prog = {
    settled = function() return SETTLED end,
    giveMission = function(quest, paths, quiet)
        if not PLAYER then return nil end
        local names = {}
        for _, p in ipairs(paths) do names[#names + 1] = p:match("[^%.]+$") end
        given[#given + 1] = quest .. (quiet and " quietly: " or ": ") .. table.concat(names, ",")
        return #paths
    end,
}
qs = require("questskills")
qs.init(function(fmt, ...) logs[#logs + 1] = string.format(fmt, ...) end)
'''


def _given(game):
    return list(game.eval('given').values())


def test_a_step_done_on_anothers_word_gives_its_skills_as_in_play(game):
    game.run(SCENE)
    game.run('mission("Roots") DONE.Roots = { [0] = true, [1] = true }')
    game.run('qs.note("Roots", "InProgress 0=1,1=1") qs.tick()')
    # What the world came with: the start's and the first step's, without notes.
    assert _given(game) == ["Roots quietly: Farm,Frame,Steel"]
    # The step is completed here (quests.lua, on the host's word): all its chain gives.
    game.run('DONE.Roots[2] = true qs.note("Roots", "InProgress 0=1,1=1,2=1") qs.tick()')
    assert _given(game)[1] == "Roots: Corner,Farm,Frame,Stair,Steel,Tile"
    game.run('qs.tick() qs.tick()')                         # nothing changed: nothing asked
    assert len(_given(game)) == 2


def test_a_step_not_done_gives_nothing_and_a_mission_not_begun_neither(game):
    game.run(SCENE)
    game.run('mission("Roots") DONE.Roots = {}')
    game.run('qs.note("Roots", "Starting") qs.tick()')
    assert _given(game) == []
    game.run('qs.note("Roots", "InProgress") qs.tick()')
    assert _given(game) == ["Roots: Frame,Steel"]


def test_a_finished_mission_gives_what_its_needed_steps_and_its_end_give(game):
    game.run(SCENE)
    game.run('mission("Roots")')                            # the game no longer answers for its steps
    game.run('qs.note("Roots", "Completed 0=1,1=1,2=1") qs.tick()')
    # Not Bonus: that step could be left out.
    assert _given(game) == ["Roots quietly: Corner,Farm,Frame,Last,Stair,Steel,Tile"]


def test_it_waits_until_the_players_own_skills_are_in_place(game):
    game.run(SCENE)
    game.run('mission("Roots") DONE.Roots = { [1] = true } SETTLED = false')
    game.run('qs.note("Roots", "InProgress 1=1") qs.tick() qs.tick()')
    assert _given(game) == [] and game.eval('FOUND') == 0
    game.run('SETTLED = true qs.tick()')
    assert _given(game) == ["Roots quietly: Farm,Frame,Steel"]
    # prog.lua replaced the skills by the kept ones: every mission again, quietly.
    game.run('qs.again() qs.tick()')
    assert _given(game)[1] == "Roots quietly: Farm,Frame,Steel"


def test_without_a_player_it_is_asked_again(game):
    game.run(SCENE)
    game.run('mission("Roots") DONE.Roots = {} PLAYER = false')
    game.run('qs.note("Roots", "InProgress") qs.tick()')
    assert _given(game) == []
    game.run('PLAYER = true qs.tick()')
    assert _given(game) == ["Roots quietly: Frame,Steel"]


def test_only_what_must_have_run_is_given(game):
    game.run(SCENE)
    game.run('q, t2 = mission("Roots") DONE.Roots = { [2] = true }')
    # Under a branch one side never runs; a running copy belongs to no mission.
    game.run('giver(logic("BP_QuestLogic_Branch_C", t2), { "Either" })')
    game.run('giver(logic("BP_QuestLogic_And_C", logic("VoyageQuestObject")), { "Either" })')
    game.run('giver(logic("Package"), { "Either" })')        # the class's own default object
    # A chain inside the chain counts.
    game.run('giver(logic("BP_QuestLogic_Sequential_C", t2), { "Bonus" })')
    game.run('qs.note("Roots", "InProgress 2=1") qs.tick()')
    assert _given(game) == ["Roots quietly: Bonus,Corner,Farm,Frame,Stair,Steel,Tile"]


def test_the_missions_are_read_once_and_again_for_one_that_comes_later(game):
    game.run(SCENE)
    game.run('mission("Roots") DONE.Roots = {}')
    game.run('qs.note("Roots", "InProgress") qs.note("Other", "InProgress") qs.tick()')
    game.run('qs.note("Roots", "InProgress 0=1") qs.note("Other", "Completed") qs.tick()')
    assert game.eval('FOUND') == 1
    game.run('mission("Late") DONE.Late = {} qs.note("Late", "InProgress") qs.tick()')
    assert game.eval('FOUND') == 2
    assert _given(game)[-1] == "Late: Frame,Steel"
    # The next world starts anew.
    game.run('qs.reset() qs.note("Roots", "InProgress") qs.tick()')
    assert game.eval('FOUND') == 3 and _given(game)[-1] == "Roots quietly: Frame,Steel"


def test_a_part_that_cannot_be_read_is_said_and_the_rest_given(game):
    game.run(SCENE)
    game.run('q = mission("Roots") DONE.Roots = {}')
    game.run('GIVERS[#GIVERS + 1] = { IsValid = function() return true end, GetOuter = function() error("gone") end }')
    game.run('qs.note("Roots", "InProgress") qs.tick()')
    assert _given(game) == ["Roots quietly: Frame,Steel"]
    assert len([l for l in game.eval('logs').values() if "could not be read" in l]) == 1
