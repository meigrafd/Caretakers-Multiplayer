-- Mission tasks that count inside their own logic. Every game runs the quest
-- logic for its own player, and some of it keeps its progress in the running
-- logic object, fed by an event that fires only where the thing happened: a
-- part recycled, a consumable used, an item that came out of a fabricator.
-- The task then stays open for everyone else, and the game's CompleteTask
-- does nothing to a logic task (quests.lua). All 67 quest logic classes were
-- read in the game's program on 2026-12-18; these are the ones whose progress
-- is a number or a flag in the object (CLASSES below: the event's handler and
-- what it changes). scans.lua does the same for the scan missions.
-- The handler is heard through the DLL (native.onCall, after the call, the
-- logic object handed out only then). What it holds afterwards goes to the
-- others with the quest's name and the logic's key (the key of the quest
-- object's BlueprintLogicInstances, made from the quest's own data and so the
-- same in every game). They raise their own object to it: the larger of two
-- counts, a flag once set stays set. Never added up: a game whose own
-- machine also told its logic has counted the same thing already.
-- Not covered, because nothing in the logic object can be set for them: tasks
-- that look at the player's own body or pockets (an item in the inventory,
-- standing by a heater, a cable to the player) and those read from the
-- player's progress in the save (samples, committees, humans sent). Such a
-- step has to be done whole by one player; it then counts for all like any
-- other (quests.lua: every step done by one player or another ends the
-- quest for everyone), and questopen.lua tells the others that it did.
local M = {}

local CFG = {
    DIR = "/Game/Data/Assets/Quests/Logic/",
    HOOK_EVERY = 10,    -- s between tries to hook what is not loaded yet
    PENDING_EVERY = 10, -- s between tries to tell a logic that was not running here
    USE_MAX = 100,      -- most uses of one consumable told to a logic at once
}
M.CFG = CFG

-- class -> { fn = the event's handler, count = { fields }, flag = { fields },
-- uses = true: the map UsedItems (item -> times used), raised by calling the
-- handler as the game does }.
local CLASSES = {
    BP_QuestLogic_IsFabricating_C = { fn = "OnFabricationFinished", count = { "FinishCount" } },
    BP_QuestLogic_IsFabricatingFromCategory_C = { fn = "OnFabricationFinished", count = { "FinishCount" } },
    BP_QuestLogic_Craft_C = { fn = "FabricatorProgressChanged", count = { "TotalFabricated" } },
    BP_QuestLogic_Recycle_C = { fn = "OnQuestEvent_Event", count = { "TotalRecycled" } },
    BP_QuestLogic_RecycleItem_C = { fn = "OnQuestEvent_Event", count = { "TotalRecycled" } },
    BP_QuestLogic_UseConsumable_C = { fn = "OnItemUsed", uses = true },
    BP_QuestLogic_LazarusRackState_C = { fn = "OnPodEjected_Event", flag = { "HumanGrown" } },
    BP_QuestLogic_SampleSent_C = { fn = "RocketCollector_OnSampleSent", flag = { "HasSampleBeenSent" } },
    BP_QuestLogic_RocketItemsCollected_C = { fn = "OnRocketCollector_ItemsCollected", flag = { "AllItemsFound", "HasCollectedAllItems" } },
}
M.CLASSES = CLASSES

local log = require("log")
local net, localPC
local hook = { tryAt = -100, left = nil, warned = false, cost = false }
local hookedAt = {}     -- class -> the handler's address it was hooked at (kept over worlds)
local lastSaid = {}     -- logic address -> its state as last sent or taken (text)
local pending = {}      -- "quest|key" -> { quest, key, cls, state, from }: not running here yet
local pendingAt = -100

local function valid(o) return o ~= nil and o:IsValid() end
local function pathOf(obj) return obj:GetFullName():match("%S+%s+(%S+)") end
local function classOf(l) return l:GetClass():GetFName():ToString() end

-- The logic's progress as text: "Field=3,Flag=1" or "path=2,path=1" for uses.
local function stateOf(l, spec)
    local out = {}
    for _, f in ipairs(spec.count or {}) do out[#out + 1] = f .. "=" .. math.tointeger(l[f]) end
    for _, f in ipairs(spec.flag or {}) do out[#out + 1] = f .. "=" .. (l[f] and 1 or 0) end
    if spec.uses then
        l.UsedItems:ForEach(function(k, v)
            local item = k:get()
            if valid(item) then out[#out + 1] = pathOf(item) .. "=" .. math.tointeger(v:get()) end
        end)
        table.sort(out)
    end
    return table.concat(out, ",")
end

local function parse(text)
    local t = {}
    for k, v in (text or ""):gmatch("([^,=]+)=(%-?%d+)") do t[k] = tonumber(v) end
    return t
end

-- Every running logic of this player's quests: fn(quest name, key, logic);
-- stops when fn returns true.
local function eachLogic(fn)
    local sub = FindFirstOf("VoyageQuestSubsystem")
    if not valid(sub) then return end
    local stop = false
    sub.QuestObjects:ForEach(function(qk, qv)
        if stop then return end
        local qo = qv:get()
        if not valid(qo) then return end
        local quest = qk:get().PrimaryAssetName:ToString()
        qo.BlueprintLogicInstances:ForEach(function(lk, lv)
            if stop then return end
            local l = lv:get()
            if valid(l) and fn(quest, lk:get():ToString(), l) then stop = true end
        end)
    end)
end

-- A handler ran here (told by the DLL at the next pump): what the logic holds
-- now is sent, once per change. Craft's handler runs with every step of the
-- fabricator and the recyclers' with every quest event: the state is read
-- first, and the quest is looked up only when it changed.
local function heard(cls, spec)
    return function(l)
        local state = stateOf(l, spec)
        local addr = l:GetAddress()
        if lastSaid[addr] == state then return end
        local first = lastSaid[addr] == nil
        lastSaid[addr] = state
        -- Nothing counted yet: nothing to tell.
        if first and not state:find("=[1-9]") then return end
        local quest, key
        eachLogic(function(q, k, o)
            if o:GetAddress() == addr then quest, key = q, k return true end
        end)
        if not quest then
            log.debug("quest logic: %s changed (%s), not one of this player's running quests", cls, state)
            return
        end
        log("quest logic: %s of %s now %s, sent", cls, quest, state)
        net.send("qlogic", quest, key, cls, state)
    end
end

-- Hooked once a class is loaded (with the first quest that uses it); again
-- only when it was loaded anew at another place.
function M.hook(t)
    if hook.left == 0 or t - hook.tryAt < CFG.HOOK_EVERY then return end
    hook.tryAt = t
    local native = package.loaded.native or require("native")
    if not native.hooks() then
        hook.left = 0
        if not hook.warned then
            hook.warned = true
            log.warn("quest logic: not heard without the DLL's hooks, counts not shared")
        end
        return
    end
    local c0, left = os.clock(), 0
    for cls, spec in pairs(CLASSES) do
        if not spec.done then
            local path = CFG.DIR .. cls:sub(1, -3) .. "." .. cls .. ":" .. spec.fn
            local f = StaticFindObject(path)
            if valid(f) then
                local addr = f:GetAddress()
                if hookedAt[cls] == addr or native.onCall(path, heard(cls, spec)) then
                    hookedAt[cls] = addr
                    spec.done = true
                    log.debug("quest logic: %s heard through the DLL (%s)", cls, spec.fn)
                end
            end
            if not spec.done then left = left + 1 end
        end
    end
    hook.left = left
    -- Once per world, for the reports: what a round of lookups costs.
    if not hook.cost then
        hook.cost = true
        log.debug("quest logic: %d classes looked up in %.2f ms, %d not loaded yet", left, (os.clock() - c0) * 1000, left)
    end
end

-- Another player's state into this game's logic. Returns what changed, "" for
-- nothing, nil when the logic is not running here.
local function apply(p)
    local spec = CLASSES[p.cls]
    local found, changed = false, {}
    eachLogic(function(q, k, l)
        if q ~= p.quest or k ~= p.key then return false end
        if classOf(l) ~= p.cls then return false end
        found = true
        local want = parse(p.state)
        for _, f in ipairs(spec.count or {}) do
            local have = math.tointeger(l[f]) or 0
            if (want[f] or 0) > have then
                l[f] = want[f]
                changed[#changed + 1] = string.format("%s %d -> %d", f, have, want[f])
            end
        end
        for _, f in ipairs(spec.flag or {}) do
            if want[f] == 1 and not l[f] then
                l[f] = true
                changed[#changed + 1] = f
            end
        end
        if spec.uses then
            local have = parse(stateOf(l, spec))
            local pc = localPC()
            for path, n in pairs(want) do
                local item = StaticFindObject(path)
                local more = math.min(n - (have[path] or 0), CFG.USE_MAX)
                if valid(item) and more > 0 then
                    -- As the game does it: the handler counts one use (it does
                    -- not look at the player it is given).
                    for _ = 1, more do l:OnItemUsed(pc, item) end
                    changed[#changed + 1] = string.format("%s +%d", path:match("[^%.]+$") or path, more)
                end
            end
        end
        -- What it holds now is known to the others: not sent back.
        lastSaid[l:GetAddress()] = stateOf(l, spec)
        return true
    end)
    if not found then return nil end
    return table.concat(changed, ", ")
end

local function take(p)
    local ok, res = pcall(apply, p)
    local id = p.quest .. "|" .. p.key
    if not ok then
        pending[id] = nil
        log.error("quest logic: %s of %s from player %s: %s", p.cls, p.quest, tostring(p.from or "?"), tostring(res))
        return
    end
    if res == nil then
        -- The quest is not running here yet (it is begun on the same
        -- player's word, quests.lua): tried again for as long as it waits.
        if not pending[id] then
            log.debug("quest logic: %s of %s from player %s is not running here yet", p.cls, p.quest, tostring(p.from or "?"))
        end
        pending[id] = p
        return
    end
    pending[id] = nil
    if res ~= "" then
        log("quest logic: %s of %s told by player %s: %s", p.cls, p.quest, tostring(p.from or "?"), res)
    end
end

function M.handle(msg)
    if msg[1] ~= "qlogic" then return false end
    local p = { quest = msg[3], key = msg[4], cls = msg[5], state = msg[6] or "", from = msg.from }
    if not (p.quest and p.key and CLASSES[p.cls or ""]) then return true end
    take(p)
    return true
end

function M.tick(t)
    local ok, err = pcall(M.hook, t)
    if not ok then log.error("quest logic: %s", tostring(err)) end
    if next(pending) == nil or t - pendingAt < CFG.PENDING_EVERY then return end
    pendingAt = t
    local list = {}
    for _, p in pairs(pending) do list[#list + 1] = p end
    for _, p in ipairs(list) do take(p) end
end

function M.init(netModule, logFn, localPCFn)
    net, log, localPC = netModule, log.of(logFn), localPCFn
end

function M.reset()
    for _, spec in pairs(CLASSES) do spec.done = nil end
    hook.tryAt, hook.left, hook.cost = -100, nil, false
    lastSaid, pending, pendingAt = {}, {}, -100
end

return M
