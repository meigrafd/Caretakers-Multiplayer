-- Door sync: every player may open and close doors. Local changes to a
-- BP_DoorBase_C are sent as door state and position; received ones are replayed
-- through the same functions. Doors are matched by object path, which is the
-- same in every game because all load the same save.
--
-- With up to eight players a line also arrives from another guest (through
-- the host), and there is no common order for two players changing one door
-- at the same moment: each applied its own change first and the other's
-- after. The host settles it: when two different players' states for one door
-- cross, the host says once more what the door ended as in its game
-- (doorstate with "c" as fifth field), and every game takes that.
local M = {}

local DOOR = "/Game/Blueprints/Modules/Utility/Door/BP_DoorBase.BP_DoorBase_C"
-- Two states for one door from different players this close together may
-- have crossed on the way (the host then repeats the outcome).
local CROSS_SECONDS = 1
-- A door somebody else moved this recently is theirs to move: this game's own
-- positions for it wait (see M.flush).
local DRIVE_SECONDS = 0.5
local MISSING_RETRY = 3

local dlog = require("dbg").log
local net, log
local applying = false
local pendingPos = {}
local lastSentPos = {}
local missing = {}
-- path -> the state last set here or received (as text): what every other
-- game has as far as this one knows. Setting it again is not news.
local lastState = {}
-- path -> when lastState last changed here (os.clock). drift.lua leaves out,
-- for a guest that came later, what the host changed before it came: that
-- guest has the door from the save and no entry for it.
local stateAt = {}
-- Host only: path -> { from = slot, at = time } of the last state change.
local writer = {}
-- Host only: path -> when the host last said what a door ended as ("c").
local settledAt = {}
-- path -> { from = slot, at = time }: whose positions are being followed.
local driver = {}
local ownSentAt = {}        -- path -> when this game last sent a position
-- State and position received for a door that is not loaded here, applied
-- when it has come (M.flush). Dropped, the door stayed wrong in this game
-- and, on the host, in the save every later guest loads.
local wanted = {}           -- path -> { state = text, pos = number }
local lastRetry = -100
local leaveHooked = false

local function pathOf(door)
    return door:GetFullName():match("%S+%s+(%S+)")
end

local function findDoor(path)
    local door = StaticFindObject(path)
    if door and door:IsValid() then return door end
    if not missing[path] then
        missing[path] = true
        dlog("dörr saknas här: %s", path)
    end
    return nil
end

local hooked, lastTry = false, 0

function M.init(netModule, logFn)
    net, log = netModule, logFn
    if not leaveHooked and M.peers then
        leaveHooked = true
        -- The slot goes to the next player to join: nothing of the one who
        -- left may count as the new one's.
        M.peers.onLeave(function(slot)
            for path, d in pairs(driver) do if d.from == slot then driver[path] = nil end end
            for path, w in pairs(writer) do if w.from == slot then writer[path] = nil end end
        end)
    end
end

-- The door blueprint is only loaded with the world, so hooking is retried.
local function ensureHooks()
    if hooked or os.time() - lastTry < 5 then return end
    lastTry = os.time()
    local cls = StaticFindObject(DOOR)
    if not (cls and cls:IsValid()) then return end
    hooked = true
    local okState = pcall(RegisterHook, DOOR .. ":SetDoorState", function(self, newState)
        if applying then return end
        local door = self:get()
        local path, state = pathOf(door), newState:get()
        local text = tostring(state)
        wanted[path] = nil
        -- The state every game already has (this game's own door logic going
        -- on from a received change): with seven receivers each of them sent
        -- it on to everyone again.
        if lastState[path] == text then return end
        lastState[path] = text
        stateAt[path] = os.clock()
        if net.isHost() then writer[path] = { from = net.HOST, at = os.clock() } end
        net.send("doorstate", path, state)
    end)
    local okPos = pcall(RegisterHook, DOOR .. ":SetDoorPosition", function(self, position, forced)
        if applying then return end
        local path = pathOf(self:get())
        -- A position kept for this door from before it was loaded here is
        -- older than what the player does with it now.
        local w = wanted[path]
        if w then
            w.pos = nil
            if w.state == nil then wanted[path] = nil end
        end
        pendingPos[path] = position:get()
    end)
    if okState and okPos then
        dlog("dörrsynk: hookar state=%s pos=%s", tostring(okState), tostring(okPos))
    else
        log("dörrsynk: hookar state=%s pos=%s", tostring(okState), tostring(okPos))
    end
end

local function apply(door, kind, value)
    applying = true
    local ok, err = pcall(function()
        if kind == "doorstate" then
            door:SetDoorState(tonumber(value))
        else
            door:SetDoorPosition(value, true)
        end
    end)
    applying = false
    if not ok then log("dörrfel %s: %s", kind, tostring(err)) end
end

-- Doors that were not here when their state came.
local function retryWanted(t)
    if t - lastRetry < MISSING_RETRY then return end
    lastRetry = t
    for path, w in pairs(wanted) do
        local door = StaticFindObject(path)
        if door and door:IsValid() then
            wanted[path], missing[path] = nil, nil
            if w.state then apply(door, "doorstate", w.state) end
            if w.pos then apply(door, "doorpos", w.pos) end
            dlog("dörr kom till här, läget satt: %s", path)
        end
    end
end

-- Positions change every frame while a door is dragged; send at most once per
-- tick and only when it actually moved.
function M.flush()
    ensureHooks()
    local t = os.clock()
    for path, pos in pairs(pendingPos) do
        local d = driver[path]
        if d and t - d.at < DRIVE_SECONDS then
            -- Somebody else is moving this door. What this game's own door
            -- does with their positions is not sent back (seven receivers
            -- each started a stream of their own and the door shook); it
            -- waits, and goes out afterwards if this game moved the door
            -- after their last position.
        else
            local last = lastSentPos[path]
            if not last or math.abs(last - pos) > 0.002 then
                net.send("doorpos", path, string.format("%.4f", pos))
                lastSentPos[path] = pos
                ownSentAt[path] = t
            end
            pendingPos[path] = nil
        end
    end
    if next(wanted) ~= nil then retryWanted(t) end
end

local function handleState(msg)
    local path, state = msg[3], msg[4]
    if not (path and tonumber(state)) then return end
    local t = os.clock()
    local from = msg.from or 0
    -- The host's word on two changes that crossed. Only the host may say it,
    -- and a game that already has that state leaves its door alone.
    local settle = msg[5] == "c" and from == net.HOST
    local before = lastState[path]
    if settle and before == state then return end
    lastState[path] = state
    stateAt[path] = t
    local door = findDoor(path)
    if door then
        apply(door, "doorstate", state)
    else
        local w = wanted[path] or {}
        w.state = state
        wanted[path] = w
    end
    if net.isHost() then
        -- This game handles the lines in the order the other guests get them,
        -- so what the door is now is what it ends as for all but the two who
        -- changed it at once. Said once more, they end the same too.
        local w = writer[path]
        local crossed = w ~= nil and w.from ~= from and t - w.at < CROSS_SECONDS
        -- A state that comes right after the host's word may have been sent
        -- before that word arrived, and the word then set its sender back:
        -- it is said again, whoever sent this one.
        local afterWord = t - (settledAt[path] or -100) < CROSS_SECONDS
        if (crossed or afterWord) and before ~= nil and before ~= state then
            net.send("doorstate", path, state, "c")
            settledAt[path] = t
            dlog("dörr: ändrad av spelare %d och %d tätt inpå varandra, läget %s gäller: %s", w and w.from or from, from, state, path)
        end
        writer[path] = { from = from, at = t }
    end
end

local function handlePos(msg)
    local path, pos = msg[3], tonumber(msg[4])
    if not (path and pos) then return end
    local t = os.clock()
    local from = msg.from or 0
    -- Two players dragging one door at once: every game follows the lower
    -- slot. This game's own stream counts like any other player's.
    local own = ownSentAt[path]
    if own and t - own < DRIVE_SECONDS and net.me and net.me < from then return end
    local d = driver[path]
    if d and d.from ~= from and d.from < from and t - d.at < DRIVE_SECONDS then return end
    if d then d.from, d.at = from, t else driver[path] = { from = from, at = t } end
    ownSentAt[path] = nil
    -- Whatever this game's own door did before this position is older than it.
    pendingPos[path] = nil
    -- Where the door now is: a move back here to the place this game sent
    -- last was taken for no move at all.
    lastSentPos[path] = pos
    local door = findDoor(path)
    if door then
        apply(door, "doorpos", pos)
    else
        local w = wanted[path] or {}
        w.pos = pos
        wanted[path] = w
    end
end

function M.handle(msg)
    local kind = msg[1]
    if kind == "doorstate" then
        handleState(msg)
        return true
    elseif kind == "doorpos" then
        handlePos(msg)
        return true
    end
    return false
end

-- A new world in the same game run; the hooks stay registered.
function M.reset()
    applying, pendingPos, lastSentPos, missing = false, {}, {}, {}
    lastState, writer, driver, ownSentAt, wanted, lastRetry = {}, {}, {}, {}, {}, -100
    settledAt, stateAt = {}, {}
end

-- For drift.lua: the doors' states as this game knows them and when each was
-- last set. Read only.
function M.ledger() return lastState, stateAt end

return M
