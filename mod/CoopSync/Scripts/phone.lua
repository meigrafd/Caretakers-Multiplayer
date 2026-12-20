-- The boat's phone rings once for all players, and whoever answers takes the
-- call: it stops ringing in the other games (user 2026-11-21). The phone rings
-- by chance (RingChance) and when a log fragment unlocks; each game rolled its
-- own chance and rang at other times. The host's chance rings for all; a
-- guest's chance is off, its fragment rings still go out.
-- IsRinging is polled; OnAnswerPhone tells an answer from a ring that ended.
--
-- Ring, answer and stop mean the same from whoever sent them and are applied
-- by every game (net.send reaches all; another guest's line comes through the
-- host), so nothing here depends on the sender. Exactly one game rolls the
-- chance: the host.
local M = {}

local CLASS = "BP_Module_Boat_Phone_C"
local ANSWER_FN = "/Game/Blueprints/Modules/Utility/BP_Module_Boat_Phone.BP_Module_Boat_Phone_C:OnAnswerPhone"
local POLL, FIND_EVERY, QUIET = 0.25, 5, 1

local log = require("log")
local net, now, isHost
local phonePath, lastFind, lastPoll = nil, -100, -100
local seenRinging, seenCounter
local quietUntil, answeredAt = 0, -100
local hooked, chanceOff = false, false

local function phone()
    local a = phonePath and StaticFindObject(phonePath)
    if a and a:IsValid() then return a end
    phonePath = nil
    if now() - lastFind < FIND_EVERY then return nil end
    lastFind = now()
    for _, x in ipairs(FindObjects(0, CLASS, "", 0, 0x30, false) or {}) do
        if x:IsValid() and not x:GetFullName():find("Default__", 1, true) then
            phonePath = x:GetFullName():match("%S+%s+(%S+)")
            seenRinging, seenCounter = nil, nil
            -- Another phone actor than before has its own chance: a guest
            -- turns that one off as well.
            chanceOff = false
            return x
        end
    end
end

local function hook()
    if hooked then return end
    hooked = true
    local ok, err = pcall(RegisterHook, ANSWER_FN, function() answeredAt = now() end)
    if ok then log.debug("phone: hook on answer ok") else log.error("phone: hook on answer %s", tostring(err)) end
end

local function poll()
    lastPoll = now()
    local a = phone()
    if not a then return end
    hook()
    if not isHost() and not chanceOff then
        a.RingChance = 0
        chanceOff = true
        log.debug("phone: guest random ringing off, host rings for all")
    end
    local ringing, counter = a.IsRinging, a.PlayCounter
    local wasRinging, wasCounter = seenRinging, seenCounter
    seenRinging, seenCounter = ringing, counter
    if wasRinging == nil or now() < quietUntil then return end
    if ringing and not wasRinging then
        net.send("phone", "ring")
        log.debug("phone rings here, sending")
    elseif wasRinging and not ringing then
        if now() - answeredAt < 3 or counter ~= wasCounter then
            net.send("phone", "answer", counter, a.LastRinged)
            log.debug("phone: answered here (call %d), silenced on the others", counter)
        else
            net.send("phone", "stop")
            log.debug("phone stopped ringing here")
        end
    elseif counter ~= wasCounter then
        net.send("phone", "answer", counter, a.LastRinged)
    end
end

function M.init(netModule, logFn, nowFn, isHostFn)
    net, log, now, isHost = netModule, log.of(logFn), nowFn, isHostFn
end

-- gameev.lua: the game's own call for what this module looks at was heard.
function M.soon() lastPoll = -100 end

function M.reset()
    phonePath, lastFind, lastPoll = nil, -100, -100
    seenRinging, seenCounter, quietUntil, answeredAt, chanceOff = nil, nil, 0, -100, false
end

function M.tick()
    if now() - lastPoll >= POLL then poll() end
end

function M.handle(msg)
    if msg[1] ~= "phone" then return false end
    local a = phone()
    if not a then log("phone: %s from player %s, no phone here", tostring(msg[3]), tostring(msg.from)) return true end
    quietUntil = now() + QUIET
    if msg[3] == "ring" then
        if not a.IsRinging then
            local ok, err = pcall(function() a:StartRinging() end)
            if ok then log.debug("phone rings at player %s: rings here too", tostring(msg.from))
            else log("phone rings at player %s: %s", tostring(msg.from), tostring(err)) end
        end
    else
        if a.IsRinging then pcall(function() a:StopRinging() end) end
        if msg[3] == "answer" then
            pcall(function()
                a.PlayCounter = tonumber(msg[4]) or a.PlayCounter
                a.LastRinged = tonumber(msg[5]) or a.LastRinged
            end)
        end
        log.debug("phone: %s at player %s, silent here", msg[3] == "answer" and "besvarad" or "stopped ringing", tostring(msg.from))
    end
    return true
end

return M
