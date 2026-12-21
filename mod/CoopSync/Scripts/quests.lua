-- Each player's quest state lives in their own PlayerState.PlayerGameProgress.Quests
-- .QuestState (quest id -> VoyageQuestData) and the world save carries the host's, so
-- a friend joining later gets every quest the host finished (bench 2026-12-05). A quest
-- the guest finished stayed in the guest's game only and came back unfinished from the
-- host's next save: players saw quests start over (issue #3, 2026-12-05). A finished
-- quest is now sent and the other game completes it too (CompleteQuest). The log
-- records every change of status and task progress for the bug reports.
-- A step done by the guest before the host counted only in the guest's game, and
-- the host could then never finish the quest (issue #4 point 6, 2026-12-05): each
-- task one game completes is sent. CompleteTask does nothing to the quests' own logic
-- tasks (type 18, e.g. BP_QuestLogic_LazarusRackState: true, no change; bench
-- 2026-12-05), so each game keeps the tasks the other finished, and once every task is
-- done in one game or the other the quest is completed in both (CompleteQuest).
-- A quest one player got (a terminal, a find) was theirs alone: the others
-- did not have it, and could only watch it be finished (user 2026-12-12). A
-- quest that becomes active in one game is now sent (queststart) and begun in
-- the others where it is not running or finished yet, with BeginQuest. Tried
-- alone in a test world on 2026-12-12 (bench/probe_queststart.lua): BeginQuest
-- put a quest the game lets the player accept (CanAcceptQuest) into the
-- player's state as Starting. StartQuest with an empty state, with the state
-- Starting or InProgress, and StartQuestByName without the prerequisite check
-- did nothing, on quests whose prerequisites were not met. The case from the
-- session: one player got the clearances at a terminal and with them "Seeds
-- of the Future"; whether BeginQuest gives it to a player without them is not
-- known, so a quest that does not show up here is said in the log.
local M = {}

local POLL_SECONDS = 3
local CFG = {
    START = true,    -- begin a quest another player got
    START_WAIT = 10, -- s after which a quest begun here must show in the player's state
    TRIG_CLASS = "BP_PersistentOverlapTrigger_Actor_C",
    TRIG_PATH = "/Game/Data/Assets/Quests/Logic/BP_PersistentOverlapTrigger_Actor.BP_PersistentOverlapTrigger_Actor_C",
    -- The trigger's functions the DLL tells of (native.onCall). Load: its saved
    -- state is in, nothing to send. Check: it looked at what is in it and may
    -- have turned on.
    TRIG_LOAD_FNS = { "OnPersistentActorPostLoad", "ReceiveBeginPlay" },
    TRIG_CHECK_FNS = { "CheckTrigger", "RunBlueprintLogic" },
    TRIG_HOOK_EVERY = 5, -- s between tries to hook them until the class is loaded
}
M.CFG = CFG
local STATUS = { [0] = "None", "Available", "Unavailable", "Starting", "InProgress", "Ready", "Completed", "Failed", "Aborted" }

local log = require("log")
local net, localPC
local applied = {}          -- quest name -> true: completed here on the other's word
local appliedTask = {}      -- "quest#task" -> true: task completed here on the other's word
local otherTasks = {}       -- quest name -> { [task index] = true } done in the other game
local started = {}          -- quest name -> when it was begun here on the other's word
local toStart = {}          -- quest name -> true: asked for before the first read
local lastPoll = -100
local known                 -- quest name -> "status tasks", nil until the first read

local function read()
    local pc = localPC()
    local ps = pc and pc.PlayerState
    if not (ps and ps:IsValid()) then return nil end
    local out = {}
    ps.PlayerGameProgress.Quests.QuestState:ForEach(function(k, v)
        local name = k:get().PrimaryAssetName:ToString()
        local d = v:get()
        local tasks = {}
        d.TaskProgress:ForEach(function(i, n) tasks[#tasks + 1] = i:get() .. "=" .. n:get() end)
        table.sort(tasks)
        local st = d.Status
        out[name] = (STATUS[st] or tostring(st)) .. (#tasks > 0 and (" " .. table.concat(tasks, ",")) or "")
    end)
    return out
end

function M.init(netModule, logFn, localPCFn)
    net, log, localPC = netModule, log.of(logFn), localPCFn
end

-- name -> a hold (native.hold): a quest asset no longer used is freed by the
-- game's collector, and IsValid on that memory is a crash.
local questCache = {}
local function questAsset(name)
    local c = require("native").held(questCache[name])
    if c then return c end
    for _, q in ipairs(FindObjects(0, "VoyageQuest", "", 0, 0, false) or {}) do
        local ok, hit = pcall(function()
            return q:IsValid() and q:GetFName():ToString() == name and not q:GetFullName():find("Default__", 1, true)
        end)
        if ok and hit then questCache[name] = require("native").hold(q) return q end
    end
end

local function taskDone(name, idx)
    local quest = questAsset(name)
    local sub = FindFirstOf("VoyageQuestSubsystem")
    if not (quest and sub and sub:IsValid()) then return nil end
    local qo = sub:GetQuestObject(localPC(), quest)
    if not (qo and qo:IsValid()) then return nil end
    return qo:IsTaskCompleted(idx)
end
M.taskDone = taskDone

-- questskills.lua: what a mission's finished steps give of skills follows
-- its state, as first read in a world and at every change.
local function told(name, s)
    local ok, err = pcall(function() require("questskills").note(name, s) end)
    if not ok then log.error("quest %s: its skills are not looked at: %s", name, tostring(err)) end
end

local function tasksOf(s)
    local out = {}
    for i, n in (s or ""):gmatch("(%d+)=(%d+)") do out[tonumber(i)] = tonumber(n) end
    return out
end

-- Every task that is not optional done here or in the other game: the quest is done.
-- A completion on another player's word: the exp it gives is not this
-- player's gain (prog.lua counts the one who did it).
local function mirrored(fn) return require("prog").mirrored(fn) end

local function unionDone(name)
    local theirs = otherTasks[name]
    if not theirs or applied[name] then return end
    if known and known[name] and known[name]:sub(1, 9) == "Completed" then return end
    local quest = questAsset(name)
    local sub = FindFirstOf("VoyageQuestSubsystem")
    if not (quest and sub and sub:IsValid()) then return end
    local qo = sub:GetQuestObject(localPC(), quest)
    if not (qo and qo:IsValid()) then return end
    local need, missing = 0, 0
    quest.TasksArray:ForEach(function(i, t)
        if t:get().bOptional then return end
        need = need + 1
        if not (theirs[i - 1] or qo:IsTaskCompleted(i - 1)) then missing = missing + 1 end
    end)
    if need == 0 or missing > 0 then return end
    applied[name] = true
    -- A call that throws leaves no mark: a later word tries it again.
    local okC, res = pcall(mirrored, function() return sub:CompleteQuest(localPC(), quest, false) end)
    if not okC then applied[name] = nil error(res, 0) end
    log("quest %s: every task done by one of the players, completed here: %s", name, tostring(res))
    net.send("questdone", name)
end

-- The game's own texts for a mission and one of its steps, for questopen's
-- list; nil for what cannot be read.
local function textsOf(name, idx)
    local quest = questAsset(name)
    if not quest then return nil, nil end
    local okN, title = pcall(function() return quest.Name:ToString() end)
    local task
    pcall(function()
        quest.TasksArray:ForEach(function(i, t)
            if i - 1 == idx then task = t:get().Description:ToString() end
        end)
    end)
    return okN and title ~= "" and title or nil, task ~= "" and task or nil
end

local function handleTask(name, idx, from)
    otherTasks[name] = otherTasks[name] or {}
    otherTasks[name][idx] = true
    local key = name .. "#" .. idx
    local was = appliedTask[key]
    local ok, res = pcall(function()
        if taskDone(name, idx) then return "already done" end
        local quest = questAsset(name)
        local sub = FindFirstOf("VoyageQuestSubsystem")
        if not (quest and sub and sub:IsValid()) then return "not found here" end
        appliedTask[key] = true
        local r = tostring(mirrored(function() return sub:CompleteTask(localPC(), quest, idx) end))
        -- The game did not take it (a step run by the mission's own logic):
        -- it stays open in this player's list, and the player is told.
        if taskDone(name, idx) == false then
            local okQ, errQ = pcall(function() require("questopen").note(name, idx, from, textsOf(name, idx)) end)
            if not okQ then log.error("quest %s: open step not noted: %s", name, tostring(errQ)) end
            r = r .. ", still open here"
        end
        return r
    end)
    -- The call threw: not marked, or the poll would not send this task when
    -- the player completes it here himself.
    if not ok then appliedTask[key] = was end
    log("quest %s: task %d done by another player, completed here: %s", name, idx, ok and res or tostring(res))
    local okU, errU = pcall(unionDone, name)
    if not okU then log.error("quest %s: %s", name, tostring(errU)) end
end

-- Running: a quest in one of these is not started again.
local ACTIVE = { Starting = true, InProgress = true, Ready = true }
local function statusOf(s) return s and s:match("^%S+") end

-- Another player's quest became active: it is started here unless it runs
-- here already or was finished here (a quest that starts over is each
-- game's own matter).
local function handleStart(name, from)
    if not CFG.START then
        log("quest %s: became active for player %s, not started here", name, tostring(from or "?"))
        return
    end
    -- Before the first read nothing is known about it: asked again then.
    if not known then toStart[name] = true return end
    local status = statusOf(known[name])
    if ACTIVE[status] or status == "Completed" or started[name] then return end
    started[name] = os.clock()
    local ok, res = pcall(function()
        local quest = questAsset(name)
        local sub = FindFirstOf("VoyageQuestSubsystem")
        if not (quest and sub and sub:IsValid()) then error("not found here", 0) end
        -- For the log only: the quest is begun either way.
        local okC, can = pcall(function() return sub:CanAcceptQuest(localPC(), quest, true) end)
        sub:BeginQuest(localPC(), quest)
        return (okC and can == true) and "the game lets this player accept it" or "the game would not let this player accept it"
    end)
    -- The call threw: not marked, a later queststart tries it again.
    if not ok then started[name] = nil end
    log("quest %s: got by player %s, begun here: %s", name, tostring(from or "?"), ok and res or tostring(res))
end

-- Quest triggers. A task of the game's own logic (type 18) waits on a trigger
-- in the world: BP_QuestLogic_OverlapTrigger reads the Triggered flag of a
-- BP_PersistentOverlapTrigger_Actor_C (DA_..._QuestReference_SharkQuestRoom2
-- -> Shark_Room_2, read live 2026-12-17). Each game checks its overlaps alone,
-- and one player entering the tower room at Omega finished "Bring 2 Talon ship
-- sharks to bay 2 and get into the locked tower" in that player's game only:
-- the host's trigger stayed off, its task open, and questtask did nothing there
-- (CompleteTask leaves logic tasks alone). A trigger that stays triggered once
-- set (RemainTriggered) and turns on in one game is now sent (questtrig) and set
-- in the others, so each game's own quest logic finishes the task. Triggers
-- that go off again (the bays' shark counters) follow what is in them, which
-- the creature sync shows everywhere.
-- Heard through the DLL, not looked at: the game tells of each call of the
-- trigger's functions (native.onCall, after the call, the actor handed out
-- only while it lives). The first version kept the triggers FindAllOf found
-- for a minute and read their flags every 3 s; one unloaded in between (the
-- boat sailing on, a save) was read anyway, and the game crashed twice in the
-- mod's tick (2026-12-18 00:23:49 and 00:33:11, access violation in UE4SS'
-- property lookup on a freed object). Nothing here keeps a trigger past the
-- call that names it.
local trig = { seen = {}, set = {}, pending = {}, tryAt = -100, heard = {} }
local hookedAt = {}   -- function name -> the address it was hooked at (kept over worlds)

local function trigName(a) return a:GetFName():ToString() end

local function setTrig(a, name, from)
    local ok, err = pcall(function()
        if a.Triggered then return end
        a.Triggered = true
    end)
    trig.set[name], trig.seen[name], trig.pending[name] = true, true, nil
    log("quest trigger %s: triggered by player %s, set here: %s", name, tostring(from or "?"), ok and "ok" or tostring(err))
end

-- One call of a trigger's function, told by the DLL at the next pump.
local function heard(fnName, isLoad)
    return function(a)
        if not trig.heard[fnName] then
            trig.heard[fnName] = true
            log.debug("quest triggers: %s heard (first this world)", fnName)
        end
        local name = trigName(a)
        local on, remain = a.Triggered, a.RemainTriggered
        if trig.pending[name] then
            if on then trig.pending[name] = nil else setTrig(a, name, trig.pending[name]) end
            return
        end
        if not (on and remain) or trig.seen[name] then return end
        trig.seen[name] = true
        -- On from its save (the world has it for everyone), or set here on
        -- another player's word: not sent.
        if isLoad or trig.set[name] then return end
        log("quest trigger %s: triggered here, sent", name)
        net.send("questtrig", name)
    end
end

-- Hooked once the class is loaded; again only when it was loaded anew at
-- another place (a hook at the same function twice would tell each call twice).
function M.hookTriggers(t)
    if trig.hooked or t - trig.tryAt < CFG.TRIG_HOOK_EVERY then return end
    trig.tryAt = t
    local native = package.loaded.native or require("native")
    if not native.hooks() then
        trig.hooked = true
        log.warn("quest triggers: not heard without the DLL's hooks, not shared")
        return
    end
    local all = true
    local function hook(list, isLoad)
        for _, fnName in ipairs(list) do
            local path = CFG.TRIG_PATH .. ":" .. fnName
            local f = StaticFindObject(path)
            if f and f:IsValid() then
                local addr = f:GetAddress()
                if hookedAt[fnName] ~= addr then
                    if native.onCall(path, heard(fnName, isLoad)) then hookedAt[fnName] = addr else all = false end
                end
            else
                all = false
            end
        end
    end
    hook(CFG.TRIG_LOAD_FNS, true)
    hook(CFG.TRIG_CHECK_FNS, false)
    if all then
        trig.hooked = true
        log.debug("quest triggers: heard through the DLL (%s, %s)", table.concat(CFG.TRIG_LOAD_FNS, ", "), table.concat(CFG.TRIG_CHECK_FNS, ", "))
    end
end

-- Another player's trigger: looked for now and set at once, or set when the
-- DLL tells that it loaded here.
local function handleTrig(name, from)
    if not name or name == "" then return end
    for _, a in ipairs(FindAllOf(CFG.TRIG_CLASS) or {}) do
        local ok, n = pcall(function() return a:IsValid() and trigName(a) end)
        if ok and n == name then setTrig(a, name, from) return end
    end
    trig.pending[name] = from or true
    log("quest trigger %s: triggered by player %s, not loaded here, set when it loads", name, tostring(from or "?"))
end

function M.handle(msg)
    if msg[1] == "questtrig" then
        handleTrig(msg[3], msg.from)
        return true
    end
    if msg[1] == "questtask" then
        handleTask(msg[3], tonumber(msg[4]), msg.from)
        return true
    end
    if msg[1] == "queststart" then
        handleStart(msg[3], msg.from)
        return true
    end
    if msg[1] ~= "questdone" then return false end
    local name = msg[3]
    if known and known[name] and known[name]:sub(1, 9) == "Completed" then return true end
    -- Completed here already (on this or another player's word, or by the
    -- union of the tasks): with N players up to N-1 questdone come for one
    -- quest, and each called CompleteQuest again (audit #67). known is only
    -- read every POLL_SECONDS.
    if applied[name] then return true end
    local ok, res = pcall(function()
        local quest = questAsset(name)
        local sub = FindFirstOf("VoyageQuestSubsystem")
        if not (quest and sub and sub:IsValid()) then return "not found here" end
        -- Not before: a quest not here yet is completed by a later questdone.
        applied[name] = true
        return tostring(mirrored(function() return sub:CompleteQuest(localPC(), quest, false) end))
    end)
    -- The call threw: not marked, a later questdone tries it again.
    if not ok then applied[name] = nil end
    log("quest %s: finished by another player, completed here: %s", name, ok and res or tostring(res))
    return true
end

function M.tick(t)
    if t - lastPoll < POLL_SECONDS then return end
    lastPoll = t
    local ok, now = pcall(read)
    if not ok then
        if known ~= false then log.error("quests: could not be read (%s)", tostring(now)) end
        known = false
        return
    end
    if not now then return end
    local okT, errT = pcall(M.hookTriggers, t)
    if not okT then log.error("quest triggers: %s", tostring(errT)) end
    if not known then
        local list, n = {}, 0
        for name, s in pairs(now) do n = n + 1 list[#list + 1] = name .. " " .. s told(name, s) end
        table.sort(list)
        log("quests: %d in the world: %s", n, table.concat(list, "; "))
        known = now
        for name in pairs(toStart) do
            local okS, errS = pcall(handleStart, name)
            if not okS then log.error("quest %s: %s", name, tostring(errS)) end
        end
        toStart = {}
        return
    end
    for name, s in pairs(now) do
        if known[name] ~= s then
            log("quest %s: %s -> %s", name, known[name] or "new", s)
            told(name, s)
            local active, was = ACTIVE[statusOf(s)], ACTIVE[statusOf(known[name])]
            -- Became active here, and not on another player's word.
            if active and not was and not started[name] then net.send("queststart", name) end
            if not active then started[name] = nil end
            if s:sub(1, 9) == "Completed" then pcall(function() require("questopen").finished(name) end) end
            if s:sub(1, 9) == "Completed" and not applied[name] then
                net.send("questdone", name)
            elseif known[name] then
                local before = tasksOf(known[name])
                for idx, n in pairs(tasksOf(s)) do
                    local key = name .. "#" .. idx
                    if n > (before[idx] or 0) then
                        local okT, done = pcall(taskDone, name, idx)
                        if okT and done then
                            -- Done here too: no longer an open step of another player's.
                            pcall(function() require("questopen").closed(name, idx) end)
                            if not appliedTask[key] then
                                appliedTask[key] = true
                                net.send("questtask", name, idx)
                            end
                        end
                    end
                end
                if otherTasks[name] then pcall(unionDone, name) end
            end
        end
    end
    for name, s in pairs(known) do
        if now[name] == nil then log("quest %s: %s -> gone", name, s) end
    end
    -- Begun here on another player's word and not running after a while: the
    -- game did not take it. Forgotten, so the player's own start is sent.
    for name, at in pairs(started) do
        if os.clock() - at >= CFG.START_WAIT and not ACTIVE[statusOf(now[name])] then
            started[name] = nil
            log.warn("quest %s: begun here on another player's word, but it did not start (%s)", name, now[name] or "not in the player's state")
        end
    end
    known = now
end

function M.reset()
    known, lastPoll, applied, appliedTask, questCache, otherTasks = nil, -100, {}, {}, {}, {}
    started, toStart = {}, {}
    trig = { seen = {}, set = {}, pending = {}, tryAt = -100, heard = {} }
end

return M
