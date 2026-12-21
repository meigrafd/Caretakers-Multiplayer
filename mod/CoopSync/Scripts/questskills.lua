-- Skills a mission gives are every player's. A mission step is a chain the
-- game runs in each game for its own player (BP_QuestLogic_And: its parts in
-- order, the step done when the last one is), and giving skills is a part of
-- it (BP_QuestLogic_UnlockSkill). A step one game finishes is completed in
-- the others on its word (quests.lua, CompleteTask), and that ends their own
-- chain where it stands: what came after in it never runs there.
-- "First Roots" (DA_Quest_CU5_Eden_Crafting, report 20261221-202550): the
-- step "build an Eden farming tile" ends with the skills for seven Eden
-- parts. The host's chain got there first, its word completed the step for
-- both guests in the same second, and they kept two Eden parts in the build
-- menu where the host had eight. The step before went well only because
-- its skill comes two seconds before its end. With shared skills (host
-- setting) prog.lua hands the host's skills on and nothing shows; these
-- players have their own.
-- So the skills follow the mission's state, not the chain: what a step
-- gives is held by every player for whom the step is done, however it came
-- to be done (here, on another's word, or in the host's save a guest
-- loaded). Looked at when a mission's state is first read in a world and
-- whenever it changes (quests.lua), and again when a guest's own skills
-- have been put in place (prog.lua). No message of its own.
-- Read off the game's own data: every object of a skill-giving class, and
-- from it upwards (GetOuter) to its mission; the step is the one whose logic
-- that chain ends in. In the running game a mission's logic hangs under the
-- mission as it does in its file, and the copies a running mission works
-- with hang under its quest object (the game's own object list, Update 8).
-- Of all missions only this one gives skills so far (all packages read
-- 2026-12-21).
local M = {}

local CFG = {
    -- Mission logic that gives skills: class -> its list of skills.
    GIVES = { BP_QuestLogic_UnlockSkill_C = "Skills" },
    -- Logic that is done only when each of its parts is: once its step is
    -- done, all that stands in it has run. Under anything else (a branch,
    -- an "or") a part may never have run, and nothing is given for it.
    ALL_OF = { BP_QuestLogic_And_C = true, BP_QuestLogic_Sequential_C = true },
    QUEST = "VoyageQuest",
    -- The mission's start logic has run in the game that began it.
    STARTED = { InProgress = true, Ready = true, Completed = true },
}
M.CFG = CFG

local log = require("log")
-- Mission name -> { start = { paths }, finish = { paths }, tasks = { [index] =
-- { optional = bool, paths } } }: plain text, no object is kept. planFor: the
-- missions known when it was made (one that comes later may not have been
-- loaded then).
local plan, planFor
local state = {}    -- mission name -> its state as last told ("InProgress 0=1,1=1")
local todo = {}     -- mission name -> true: to be looked at
-- What is looked at next is what the world came with: given without the
-- game's notes, as the skills of a loaded world are (prog.lua).
local loaded = true

local function valid(o) return o ~= nil and o:IsValid() end
local function pathOf(obj) return obj:GetFullName():match("%S+%s+(%S+)") end
local function classOf(o) return o:GetClass():GetFName():ToString() end

local function listOf(arr, fn)
    arr:ForEach(function(i, e)
        local v = e:get()
        if valid(v) then fn(i, v) end
    end)
end

-- One skill-giving object into the plan; false when it is not part of a
-- mission's step (the class's own default, a running copy, a part of logic
-- that need not have run).
local function place(p, l, field)
    if not valid(l) then return false end
    local top, quest = l, nil
    local o = l:GetOuter()
    while valid(o) do
        local c = classOf(o)
        if c == CFG.QUEST then quest = o break end
        if not CFG.ALL_OF[c] then return false end
        top, o = o, o:GetOuter()
    end
    if not quest then return false end
    local skills = {}
    listOf(l[field], function(_, s) skills[#skills + 1] = pathOf(s) end)
    if #skills == 0 then return false end
    local at = top:GetAddress()
    local into
    quest.TasksArray:ForEach(function(i, t)
        local task = t:get()
        local c = task.CustomTaskLogic
        if valid(c) and c:GetAddress() == at then into = { "tasks", i - 1, task.bOptional == true } end
    end)
    if not into then
        listOf(quest.OnStartCustomLogic, function(_, c) if c:GetAddress() == at then into = { "start" } end end)
    end
    if not into then
        listOf(quest.OnEndCustomLogic, function(_, c) if c:GetAddress() == at then into = { "finish" } end end)
    end
    if not into then return false end
    local name = quest:GetFName():ToString()
    local e = p[name] or { start = {}, finish = {}, tasks = {} }
    p[name] = e
    local list = e[into[1]]
    if into[2] then
        list[into[2]] = list[into[2]] or { optional = into[3] }
        list = list[into[2]]
    end
    for _, s in ipairs(skills) do list[#list + 1] = s end
    return true
end

local function build()
    local c0 = os.clock()
    local p, found, placed = {}, 0, 0
    for cls, field in pairs(CFG.GIVES) do
        -- Listed as the skills and the missions are (prog.lua, quests.lua).
        for _, l in ipairs(FindObjects(0, cls, "", 0, 0, false) or {}) do
            found = found + 1
            local ok, res = pcall(place, p, l, field)
            if not ok then log.error("mission skills: a %s could not be read: %s", cls, tostring(res)) end
            if ok and res then placed = placed + 1 end
        end
    end
    plan, planFor = p, {}
    for name in pairs(state) do planFor[name] = true end
    if log.debugOn then
        local names = {}
        for name in pairs(p) do names[#names + 1] = name end
        table.sort(names)
        log.debug("mission skills: %d skill-giving parts of mission logic, %d of them in a mission's step, read in %.1f ms: %s",
            found, placed, (os.clock() - c0) * 1000, #names > 0 and table.concat(names, ", ") or "none")
    end
end

-- The skills the mission's finished parts give, each once; nil for a mission
-- that gives none.
local function due(name, text)
    local e = plan[name]
    if not e then return nil end
    local status = (text or ""):match("^%S+")
    local done = status == "Completed"
    local paths, seen = {}, {}
    local function add(list)
        for _, p in ipairs(list) do
            if not seen[p] then seen[p] = true paths[#paths + 1] = p end
        end
    end
    if CFG.STARTED[status] then add(e.start) end
    if done then add(e.finish) end
    for idx, list in pairs(e.tasks) do
        local okT, is = pcall(function() return require("quests").taskDone(name, idx) end)
        -- A finished mission the game no longer answers for: its steps that
        -- had to be done were.
        if not okT or is == nil then is = done and not list.optional end
        if is then add(list) end
    end
    table.sort(paths)
    return paths
end

-- quests.lua: a mission's state as first read in this world, or as changed.
function M.note(name, text)
    state[name] = text
    todo[name] = true
end

-- prog.lua: the player's skills were replaced by the ones kept for this
-- world (a guest with skills of its own): every mission is looked at again.
function M.again()
    for name in pairs(state) do todo[name] = true end
    loaded = true
end

function M.tick()
    if next(todo) == nil then return end
    local prog = require("prog")
    if not prog.settled() then return end
    local stale = plan == nil
    for name in pairs(todo) do
        if not stale and not planFor[name] then stale = true end
    end
    if stale then
        local okB, errB = pcall(build)
        if not okB then
            -- Not asked for again at every tick: only when a mission comes
            -- that was not known now.
            plan, planFor = plan or {}, {}
            for name in pairs(state) do planFor[name] = true end
            log.error("mission skills: the missions could not be read: %s", tostring(errB))
        end
    end
    local left = {}
    for name in pairs(todo) do
        local okD, paths = pcall(due, name, state[name])
        if not okD then
            log.error("mission skills: %s: %s", name, tostring(paths))
        elseif paths and #paths > 0 then
            local okG, given = pcall(prog.giveMission, name, paths, loaded)
            if not okG then
                log.error("mission skills: %s: %s", name, tostring(given))
            elseif given == nil then
                left[name] = true   -- no player to give them to yet
            end
        end
    end
    todo = left
    if next(left) == nil then loaded = false end
end

function M.init(logFn)
    log = log.of(logFn)
end

function M.reset()
    plan, planFor, state, todo, loaded = nil, nil, {}, {}, true
end

return M
