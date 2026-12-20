-- Extendable ladders (BP_Ladder_Extendable_C and _Wall_C): one player extending a
-- ladder extends it for the others too (user 2026-11-30). Ladders are placed in the
-- level with the same _UAID_ path in every game. The state is polled: Extend() is
-- reached from the interaction, from damage (ExtendWhenDamaged) and from a push, and
-- the receiver calls Extend() itself (bench 2026-11-30: false -> true in 4 s).
--
-- The message is the same from whoever sent it and extending twice does nothing,
-- so it goes to everyone and needs no sender. With up to eight players spread
-- over the map a ladder is often not loaded where the message arrives: it is
-- remembered and extended when the ladder is first seen here (on the host this
-- also puts it into the save every later guest loads).
local M = {}

local CLASS = "BP_Ladder_Extendable_C"
local CHECK_EVERY = 1
local LIST_EVERY = 15

local log = require("log")
local net
local ladders = {}          -- path -> last seen IsExtended
local lastCheck, lastList = -100, -100
-- path -> true: extended somewhere, as sent from here or heard from another
-- game. A ladder in it that shows up here retracted is extended.
local extended = {}
-- The first listing of a world is what the save holds (the same in every
-- game); a ladder first seen later and already extended may have been
-- extended by this player.
local listed = false

local function pathOf(l)
    return l:GetFullName():match("%S+%s+(%S+)")
end

local function relist(t)
    lastList = t
    for _, l in ipairs(FindAllOf(CLASS) or {}) do
        pcall(function()
            if not l:IsValid() then return end
            local p = pathOf(l)
            if not (p and not p:find("Default__", 1, true) and ladders[p] == nil) then return end
            local full = l.IsExtended == true
            local now = full or l.IsExtending == true
            if extended[p] and not now then
                -- Extended in another game while it was not loaded here.
                local ok, err = pcall(function() l:Extend() end)
                if ok then
                    log.debug("ladder dropped by another player while missing here: %s %s", p:match("[^.]+$"), "ok")
                else
                    log.warn("ladder dropped by another player while missing here: %s %s", p:match("[^.]+$"), tostring(err))
                end
                now = true
            elseif not listed then
                -- As the save has it; one caught mid-way is sent by the poll.
                if full then extended[p] = true end
                now = full
            elseif now and not extended[p] then
                -- A ladder that came into the world and was extended before the
                -- next listing never showed the change from retracted that the
                -- poll sends on. Sent once; a game that has it extended already
                -- does nothing with it.
                extended[p] = true
                net.send("ladder", p)
                log.debug("ladder already dropped when reported here, sent: %s", p:match("[^.]+$"))
            end
            ladders[p] = now
        end)
    end
    listed = true
end

function M.init(netModule, logFn)
    net, log = netModule, log.of(logFn)
end

function M.tick(t)
    if t - lastList >= LIST_EVERY then relist(t) end
    if t - lastCheck < CHECK_EVERY then return end
    lastCheck = t
    for p, was in pairs(ladders) do
        local l = StaticFindObject(p)
        if l and l:IsValid() then
            local now = l.IsExtended == true or l.IsExtending == true
            if now and not was then
                extended[p] = true
                net.send("ladder", p)
                log.debug("ladder dropped here, sent: %s", p:match("[^.]+$"))
            end
            ladders[p] = now
        else
            ladders[p] = nil
        end
    end
end

function M.handle(msg)
    if msg[1] ~= "ladder" then return false end
    local p = msg[3]
    if not p or p == "" then return true end
    local known = extended[p]
    extended[p] = true
    local l = StaticFindObject(p)
    if not (l and l:IsValid()) then
        -- Kept in "extended": relist extends it when it has loaded.
        if not known then log.debug("ladder missing here, dropped when it arrives: %s", tostring(p)) end
        return true
    end
    ladders[p] = true
    if l.IsExtended or l.IsExtending then return true end
    local ok, err = pcall(function() l:Extend() end)
    if ok then
        log.debug("ladder dropped by player %s: %s %s", tostring(msg.from), p:match("[^.]+$"), "ok")
    else
        log("ladder dropped by player %s: %s %s", tostring(msg.from), p:match("[^.]+$"), tostring(err))
    end
    return true
end

-- gameev.lua: the game's own call for what this module looks at was heard.
function M.soon() lastCheck = -100 end

function M.reset()
    ladders, lastCheck, lastList = {}, -100, -100
    extended, listed = {}, false
end

return M
