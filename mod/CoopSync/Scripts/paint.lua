-- Paint on the boats. A boat's paint is an inventory (VoyagePaintInventoryComponent)
-- with one slot per part (deck, tower, hull, flag) holding a paint item; putting
-- an item in a slot with AddToSlot repaints the part at once (tested
-- 2026-11-18). Each game polls its boats and sends a changed set of slots; the
-- other puts the same items in the same slots. On first sight the host sends
-- its paint, so the guest's boat starts out like the host's.
--
-- Up to eight players: a change goes to every other player and is applied
-- whoever sent it (nothing here is kept per player). A guest that has just
-- come in is sent the host's paint alone (askers), not everyone once more.
local M = {}
local log = require("log")
local net, now, isHost

local CLS = "/Script/Voyage.VoyagePaintInventoryComponent"
local POLL_SECONDS = 1
local lastPoll = -100
local seen = {}          -- boat key -> slot state last seen or applied
local waiting = {}       -- boat key -> state received before the boat was here
local askers = {}        -- host: slot -> true, guests that said "ready" and get every boat's paint

local function pathOf(o) return o:GetFullName():match("%S+%s+(%S+)") end

local function invOf(actor)
    local inv = actor:GetComponentByClass(StaticFindObject(CLS))
    if inv and inv:IsValid() then return inv end
end

local function slots(inv)
    local out = {}
    for _, i in ipairs(inv:GetAllPaintSlotIndices() or {}) do
        out[#out + 1] = type(i) == "number" and i or i:get()
    end
    table.sort(out)
    return out
end

local function stateOf(inv)
    local parts = {}
    for _, i in ipairs(slots(inv)) do
        local it = inv:GetPaintInSlot(i)
        parts[#parts + 1] = i .. "=" .. ((it and it:IsValid()) and pathOf(it) or "-")
    end
    return table.concat(parts, ";")
end

local function loadItem(path)
    local it = StaticFindObject(path)
    if it and it:IsValid() then return it end
    local ok, loaded = pcall(LoadAsset, path)
    if ok and loaded and loaded:IsValid() then return loaded end
end

local function apply(key, inv, st)
    for slot, path in st:gmatch("(%d+)=([^;]+)") do
        local i = tonumber(slot)
        local cur = inv:GetPaintInSlot(i)
        local curPath = (cur and cur:IsValid()) and pathOf(cur) or "-"
        if curPath ~= path then
            if inv:IsSlotOccupied(i) then inv:RemoveSlot(i, 1, true) end
            local added = 0
            if path ~= "-" then
                local item = loadItem(path)
                if item then added = inv:AddToSlot(item, i, { ItemCount = 1 }, true) end
            end
            -- A slot that could not be painted is a failure; the rest is sync detail.
            local failed = path ~= "-" and type(added) == "number" and added < 1
            if failed or log.debugOn then
                (failed and log.warn or log.debug)("paint %s: slot %d %s -> %s%s", key, i, curPath:match("[^.]+$"), path:match("[^.]+$"),
                    failed and " (failed)" or "")
            end
        end
    end
    seen[key] = stateOf(inv)
end

local listening = false

function M.init(netModule, logFn, nowFn, hostFn)
    net, log, now, isHost = netModule, log.of(logFn), nowFn, hostFn
    -- init runs again for every session; the listener is added once. A slot
    -- is given to the next player: an answer still owed must not go to it.
    if not listening and M.peers then
        listening = true
        M.peers.onLeave(function(id) askers[id] = nil end)
    end
end

function M.tick()
    if now() - lastPoll < POLL_SECONDS then return end
    lastPoll = now()
    local boat = require("boat")
    -- Answered in this poll; dropped only once it ran through without error.
    local asked = {}
    for slot in pairs(askers) do asked[slot] = true end
    for key, b in pairs(boat.list()) do
        if key:sub(1, 2) == "id" and b:IsValid() then
            local inv = invOf(b)
            if inv then
                if waiting[key] then
                    apply(key, inv, waiting[key])
                    waiting[key] = nil
                end
                local st = stateOf(inv)
                if seen[key] == nil then
                    seen[key] = st
                    if isHost() then net.send("paint", key, st) end
                elseif st ~= seen[key] then
                    seen[key] = st
                    net.send("paint", key, st)
                    if log.debugOn then log.debug("color %s: changed here, sent (%s)", key, (st:gsub("/Game/Data/Assets/Items/Paints/", ""))) end
                end
                -- The paint as it is here, to each guest that has just come in.
                for slot in pairs(asked) do net.sendTo(slot, "paint", key, st) end
            end
        end
    end
    for slot in pairs(asked) do askers[slot] = nil end
end

function M.handle(msg)
    if msg[1] == "ready" then
        -- Every game hears a guest's "ready"; only the host answers, and only
        -- to the one that asked (the next poll sends it every boat). Not
        -- consumed: power.lua answers it too.
        if isHost() then
            if msg.from then askers[msg.from] = true else M.resend() end
        end
        return false
    end
    if msg[1] ~= "paint" then return false end
    local key, st = msg[3], msg[4] or ""
    local b = require("boat").find(key)
    local inv = b and invOf(b)
    if inv then apply(key, inv, st) else waiting[key] = st end
    return true
end

-- Every guest gets the host's paint again (all boats, to everyone).
function M.resend()
    for key in pairs(seen) do seen[key] = nil end
end

function M.reset()
    seen, waiting, askers, lastPoll = {}, {}, {}, -100
end

return M
