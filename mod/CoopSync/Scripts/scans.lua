-- What a player scanned, for everyone (user 2026-12-18: a mission asks to
-- scan parts; a guest scanned the electro triode and the others had to scan
-- it again). Each game keeps its own list of scanned items
-- (PlayerState.PlayerGameProgress.Scanned) and each game's quest logic reads
-- only that list. prog.lua shares what a scan puts into the build menu, which
-- is not what a mission asks: read in the game's program (2026-12-18),
-- BP_QuestLogic_ScanObject is done when HasItemBeenScanned(player, Item) is
-- true. 16 of the 18 scan missions are of that kind.
-- The scanner tells when a scan is complete (BP_Equipment_ScanTool_C:
-- OnScanCompleted; it has marked the item and told the quest logic by then,
-- and still holds ScanItem and ScanObject). Heard through the DLL
-- (native.onCall), nothing is polled. The others mark the item as scanned
-- (MarkItemScanned, without the note), and their own quest logic finishes the
-- task.
-- Two missions need more than the mark, and their running logic is given it:
--  - "Build from scan" has no item: it is done once anything was scanned, and
--    looks at the list only when it starts (InitialScanCompleted). Set here.
--  - "Scan sweethearts" wants 10 different creatures (NumScanRequired): the
--    logic counts the persistent ids of what was scanned. The scanner's id
--    goes along and is added to the others' count, so the players count
--    together. The ids are each game's own: the same creature scanned by two
--    players may count twice.
-- A guest joins with the host's list (it is in the world's save), and the
-- host takes every guest's scan as it happens, so nothing is asked at a join.
-- The count of a mission that needs several is not in the save: a player
-- joining later counts from there, and the quest is finished for that player
-- with the others' (quests.lua, questdone).
local M = {}

local CFG = {
    TOOL_PATH = "/Game/Blueprints/Equipment/BP_Equipment_ScanTool.BP_Equipment_ScanTool_C",
    TOOL_FN = "OnScanCompleted",
    HOOK_EVERY = 5,     -- s between tries to hook it: the class loads with the first scanner
    LOGIC_CLASS = "BP_QuestLogic_ScanObject_C",
    GAME_LIB = "/Script/Voyage.Default__VoyageGameplayBlueprintFunctionLibrary",
    MISC_LIB = "/Script/Voyage.Default__VoyageMiscBlueprintFunctionLibrary",
    PERSISTENT = "/Script/Voyage.VoyagePersistentActorComponent",
}
M.CFG = CFG

local log = require("log")
local net, localPC
local hook = { done = false, tryAt = -100, heard = false }
local hookedAt     -- the function's address it was hooked at (kept over worlds)

local function pathOf(obj)
    return obj:GetFullName():match("%S+%s+(%S+)")
end

local function valid(o) return o ~= nil and o:IsValid() end

-- The persistent id of the actor a scanned component belongs to, as the
-- game's quest logic takes it; nil for anything else.
local function persistentId(obj)
    if not valid(obj) then return nil end
    local owner = obj:GetOwner()
    if not valid(owner) then return nil end
    local comp = owner:GetComponentByClass(StaticFindObject(CFG.PERSISTENT))
    if not valid(comp) then return nil end
    return math.tointeger(StaticFindObject(CFG.MISC_LIB):GetVoyagePersistentId(comp))
end

-- A scan completed in this game, told by the DLL at the next pump.
local function heard(tool)
    if not hook.heard then
        hook.heard = true
        log.debug("scans: %s heard (first this world)", CFG.TOOL_FN)
    end
    local pc = localPC()
    local owner = tool:GetOwnerController()
    if not (valid(pc) and valid(owner) and owner:GetAddress() == pc:GetAddress()) then return end
    local item = tool.ScanItem
    if not valid(item) then return end
    local path = pathOf(item)
    local okI, id = pcall(persistentId, tool.ScanObject)
    if not okI then
        log.debug("scans: no id of what was scanned (%s)", tostring(id))
        id = nil
    end
    log("scan: %s scanned here (object %s), sent", path, tostring(id or "-"))
    net.send("scan", path, tostring(id or 0))
end

-- Hooked once the class is loaded; again only when it was loaded anew at
-- another place (a hook at the same function twice would tell each scan twice).
function M.tick(t)
    if hook.done or t - hook.tryAt < CFG.HOOK_EVERY then return end
    hook.tryAt = t
    local native = package.loaded.native or require("native")
    if not native.hooks() then
        hook.done = true
        log.warn("scans: not heard without the DLL's hooks, not shared")
        return
    end
    local path = CFG.TOOL_PATH .. ":" .. CFG.TOOL_FN
    local f = StaticFindObject(path)
    if not valid(f) then return end
    local addr = f:GetAddress()
    if hookedAt ~= addr then
        if not native.onCall(path, heard) then return end
        hookedAt = addr
    end
    hook.done = true
    log.debug("scans: heard through the DLL (%s)", CFG.TOOL_FN)
end

-- The running scan logic of this player's quests gets what the mark alone
-- does not give it. Returns what was done, for the log.
local function tellLogic(path, id)
    local sub = FindFirstOf("VoyageQuestSubsystem")
    if not valid(sub) then return "no quest system" end
    local done = {}
    sub.QuestObjects:ForEach(function(_, qv)
        local qo = qv:get()
        if not valid(qo) then return end
        qo.BlueprintLogicInstances:ForEach(function(_, lv)
            local l = lv:get()
            if not valid(l) or l:GetClass():GetFName():ToString() ~= CFG.LOGIC_CLASS then return end
            if l.IsInitialScanQuest and not l.InitialScanCompleted then
                l.InitialScanCompleted = true
                done[#done + 1] = "first scan"
            end
            local need = l.NumScanRequired
            if not (id and need > 1) then return end
            local item = l.Item
            if not valid(item) or pathOf(item) ~= path then return end
            local ids, have = l.ScannedPersistentIDs, false
            ids:ForEach(function(_, e) if e:get() == id then have = true end end)
            if have then return end
            local n = ids:GetArrayNum()
            ids[n + 1] = id
            done[#done + 1] = string.format("%d of %d", n + 1, need)
        end)
    end)
    return #done > 0 and table.concat(done, ", ") or nil
end

local function handleScan(path, id, from)
    if not path or path == "" then return end
    local item = StaticFindObject(path)
    local lib = StaticFindObject(CFG.GAME_LIB)
    local pc = localPC()
    if not (valid(item) and valid(lib) and valid(pc)) then
        log.warn("scan: %s scanned by player %s, not found here", path, tostring(from or "?"))
        return
    end
    local marked = "already scanned here"
    if not lib:HasItemBeenScanned(pc, item) then
        -- On another player's word: whatever exp the game gives for it is
        -- not this player's gain (prog.lua counts the one who scanned).
        require("prog").mirrored(function() lib:MarkItemScanned(pc, item, false) end)
        marked = "marked as scanned here"
    end
    local okL, told = pcall(tellLogic, path, id)
    if not okL then log.error("scan: quest logic not told (%s)", tostring(told)) told = nil end
    log("scan: %s scanned by player %s, %s%s", path, tostring(from or "?"), marked, told and (", quest logic: " .. told) or "")
end

function M.handle(msg)
    if msg[1] ~= "scan" then return false end
    local id = math.tointeger(tonumber(msg[4]))
    if id == 0 then id = nil end
    local ok, err = pcall(handleScan, msg[3], id, msg.from)
    if not ok then log.error("scan: %s", tostring(err)) end
    return true
end

function M.init(netModule, logFn, localPCFn)
    net, log, localPC = netModule, log.of(logFn), localPCFn
end

function M.reset()
    hook.done, hook.tryAt, hook.heard = false, -100, false
end

return M
