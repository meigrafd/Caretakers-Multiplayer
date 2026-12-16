-- Read-only look into saves (docs/guest-inventory-in-save.md, step 1): loads
-- saves into objects with LoadGameFromSlot (no travel, the world in play is not
-- touched) and has the DLL write what each holds for the player character:
-- its component blobs and their sizes, and the records hanging on it. Run on
-- request only, from the command channel:
--   require("savedump").run({ "Coop/Slot1", "Coop/Auto-Slot1-..." })
-- Nothing is written to any save.
local M = {}

local log = require("log")
local UEHelpers = require("UEHelpers")

local CFG = {}
CFG.SAVEDUMP_PERSIST = "/Script/Voyage.VoyagePersistentActorComponent"

-- The character's save id, from the pawn in play (the same id in every save of
-- one world, props.lua onPlayerBody).
function M.characterId(pawn)
    local pc = pawn and pawn:IsValid() and pawn:GetComponentByClass(StaticFindObject(CFG.SAVEDUMP_PERSIST))
    local id = pc and pc:IsValid() and pc.PersistentUniqueId
    if id and id ~= 0 then return id end
end

-- The DLL's argument: "<address>|<id>", both as decimal integers.
function M.arg(address, id)
    return string.format("%d|%d", math.tointeger(address) or 0, math.tointeger(id) or 0)
end

-- The DLL writes names as "{n:<index>:<number>}" (it has no name table); the
-- game's FName gives the text. Number n > 0 is the suffix "_<n-1>".
function M.names(text, toName)
    toName = toName or function(index)
        return FName(index):ToString()
    end
    return (text:gsub("{n:(%d+):(%d+)}", function(index, number)
        local ok, s = pcall(toName, tonumber(index))
        if not ok or type(s) ~= "string" then return "#" .. index end
        number = tonumber(number)
        return number > 0 and (s .. "_" .. (number - 1)) or s
    end))
end

-- From the DLL's class counts ("{n:<index>:0}=<count>" lines), the indices
-- of the classes whose name matches one of the Lua patterns, and their text.
function M.pick(counts, patterns, toName)
    local picked, seen = {}, {}
    for index, n in counts:gmatch("{n:(%d+):0}=(%d+)") do
        local text = M.names("{n:" .. index .. ":0}", toName)
        for _, pat in ipairs(patterns) do
            if text:find(pat) and not seen[index] then
                seen[index] = true
                picked[#picked + 1] = { index = index, name = text, count = tonumber(n) }
            end
        end
    end
    table.sort(picked, function(a, b) return a.name < b.name end)
    return picked
end

-- The records of the classes matching patterns, in each slot: where they are
-- saved and what they hang on. E.g. { "Boat", "SUModule", "NPC" }.
function M.records(slots, patterns)
    if not CoopNativeSaveDump then
        log.warn("save dump: the DLL is not loaded")
        return false
    end
    for _, slot in ipairs(slots or {}) do
        local okL, save = pcall(function() return UEHelpers.GetGameplayStatics():LoadGameFromSlot(slot, 0) end)
        if not (okL and save and save:IsValid()) then
            log.warn("save dump %s: could not load (%s)", slot, okL and "no save" or tostring(save))
        else
            local address = save:GetAddress()
            local okC, counts = pcall(CoopNativeSaveDump, M.arg(address, 0) .. "|classes")
            local picked = okC and M.pick(tostring(counts), patterns) or {}
            local list, idx = {}, {}
            for _, p in ipairs(picked) do
                list[#list + 1] = p.name .. "=" .. p.count
                idx[#idx + 1] = p.index
            end
            log("save dump %s classes: %s", slot, #list > 0 and table.concat(list, " ") or "none matched")
            if #idx > 0 then
                local okD, text = pcall(CoopNativeSaveDump, M.arg(address, 0) .. "|c:" .. table.concat(idx, ","))
                log("save dump %s records:\n%s", slot, okD and M.names(tostring(text)) or ("error " .. tostring(text)))
            end
        end
    end
    return true
end

function M.run(slots, pawn)
    if not CoopNativeSaveDump then
        log.warn("save dump: the DLL is not loaded")
        return false
    end
    if not pawn then
        local pc = UEHelpers.GetPlayerController()
        pawn = pc and pc:IsValid() and pc.Pawn
    end
    local id = M.characterId(pawn)
    if not id then
        log.warn("save dump: no character in play, nothing read")
        return false
    end
    for _, slot in ipairs(slots or {}) do
        local okL, save = pcall(function() return UEHelpers.GetGameplayStatics():LoadGameFromSlot(slot, 0) end)
        if not (okL and save and save:IsValid()) then
            log.warn("save dump %s: could not load (%s)", slot, okL and "no save" or tostring(save))
        else
            local okD, text = pcall(CoopNativeSaveDump, M.arg(save:GetAddress(), id))
            if okD then text = M.names(tostring(text)) end
            log("save dump %s (character %s):\n%s", slot, tostring(id), okD and text or ("error " .. tostring(text)))
        end
    end
    return true
end

return M
