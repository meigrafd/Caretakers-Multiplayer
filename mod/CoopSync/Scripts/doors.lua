-- Door sync: every player may open and close doors. Every BP_DoorBase_C is polled
-- (wanted state and position), since a door dragged by hand does not always go
-- through a hookable function. A changed wanted state is sent as open/closed, a
-- moving position as the position; the receiver glides toward it instead of
-- jumping, and stays quiet for a while afterwards so the change is not echoed.
-- Doors are matched by object path, the same in every game (same save).
-- Model: Not The Last Caretaker (upstream 0.2.32).
--
-- With up to eight players a line also arrives from another guest (through
-- the host), and there is no common order for two players changing one door
-- at the same moment. The host settles states: when two different players'
-- states for one door cross, the host says once more what the door ended as
-- in its game (doorstate with "c" as fifth field), and every game takes that.
-- Two players dragging one door at once: every game follows the lower slot.
local M = {}

local DOOR = "/Game/Blueprints/Modules/Utility/Door/BP_DoorBase.BP_DoorBase_C"
local QUIET = 0.6
local POS_EPS = 0.004
local POS_EVERY = 0.06
local PER_TICK = 40
-- Two states for one door from different players this close together may
-- have crossed on the way (the host then repeats the outcome).
local CROSS_SECONDS = 1
-- A door somebody else moved this recently is theirs to move.
local DRIVE_SECONDS = 0.5
local MISSING_RETRY = 3

local dlog = require("dbg").log
local net, log
local doors, order, scanAt, cursor = {}, {}, -100, 1
local missing = {}
-- path -> the state last sent or received ("2" open, "0" closed): what every
-- other game has as far as this one knows. drift.lua folds it (M.ledger).
local lastState = {}
-- path -> when lastState last changed here (os.clock). drift.lua leaves out,
-- for a guest that came later, what the host changed before it came.
local stateAt = {}
-- Host only: path -> { from = slot, at = time } of the last state change.
local writer = {}
-- Host only: path -> when the host last said what a door ended as ("c").
local settledAt = {}
-- path -> { from = slot, at = time }: whose positions are being followed.
local driver = {}
local ownSentAt = {}        -- path -> when this game last sent a position
-- State and position received for a door that is not loaded here, applied
-- when it has come. Dropped, the door stayed wrong in this game and, on the
-- host, in the save every later guest loads.
local wanted = {}           -- path -> { state = text, pos = number }
local lastRetry = -100
local leaveHooked = false

local function now() return os.clock() end

local function pathOf(door)
    return door:GetFullName():match("%S+%s+(%S+)")
end

-- DoorStateDesired: 0 closed, 1 opening, 2 open, 3 closing.
local function wantOpen(door)
    local d = door.DoorStateDesired
    if d == 1 or d == 2 then return 1 elseif d == 0 or d == 3 then return 0 end
    return nil
end

local function entry(a, path)
    return { a = a, path = path, want = wantOpen(a), last = a.DoorPosition, quiet = 0, next = 0 }
end

local function rescan()
    scanAt = now()
    local cls = StaticFindObject(DOOR)
    if not (cls and cls:IsValid()) then return end
    local seen = {}
    for _, a in ipairs(FindAllOf("BP_DoorBase_C") or {}) do
        pcall(function()
            if not a:IsValid() or a:GetFullName():find("Default__", 1, true) then return end
            local path = pathOf(a)
            seen[path] = true
            local d = doors[path]
            if d and d.a:IsValid() and d.a:GetAddress() == a:GetAddress() then return end
            doors[path] = entry(a, path)
        end)
    end
    order = {}
    for path in pairs(doors) do
        if seen[path] then order[#order + 1] = path else doors[path] = nil end
    end
end

local function hasPower(door)
    local ok, on = pcall(function()
        local m = door.ModuleComponent
        return m and m:IsValid() and m:HasPower()
    end)
    return ok and on
end

local function glide(d, t)
    local p = d.a.DoorPosition
    -- Grabbed here in the meantime: the local hand wins.
    if d.lastSet and math.abs(p - d.lastSet) > 0.2 then
        d.target, d.lastSet = nil, nil
        d.last, d.quiet = p, t + QUIET
        return
    end
    local diff = d.target - p
    if math.abs(diff) < POS_EPS then
        if p ~= d.target then d.a:SetDoorPosition(d.target, true) end
        d.target, d.lastSet = nil, nil
    else
        local n = p + diff * 0.45
        if math.abs(d.target - n) < 0.01 then n = d.target end
        d.a:SetDoorPosition(n, true)
        d.lastSet = n
    end
    d.last, d.quiet = d.a.DoorPosition, t + QUIET
end

local function poll(d, t)
    local w = wantOpen(d.a)
    if w ~= nil and w ~= d.want then
        d.want = w
        local text = w == 1 and "2" or "0"
        -- Within the quiet time the change is the one just received (this
        -- game's door going on from it): every other game has it already.
        if t >= d.quiet and lastState[d.path] ~= text then
            lastState[d.path], stateAt[d.path] = text, t
            wanted[d.path] = nil
            if net.isHost() then writer[d.path] = { from = net.HOST, at = t } end
            net.send("doorstate", d.path, text)
        end
    end
    local p = d.a.DoorPosition
    if not d.last then d.last = p return end
    if math.abs(p - d.last) > POS_EPS or (p ~= d.last and (p <= 0 or p >= 1)) then
        local dr = driver[d.path]
        if t < d.quiet or (dr and t - dr.at < DRIVE_SECONDS) then
            -- Somebody else is moving this door: what it does with their
            -- positions is not sent back (seven receivers each started a
            -- stream of their own and the door shook).
            d.last = p
        elseif t >= d.next then
            d.last, d.next = p, t + POS_EVERY
            ownSentAt[d.path] = t
            -- A position kept from before the door was loaded is older than this.
            local wt = wanted[d.path]
            if wt then wt.pos = nil if wt.state == nil then wanted[d.path] = nil end end
            net.send("doorpos", d.path, string.format("%.4f", p))
        end
    end
end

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

-- Elevators (MovingPlatform_C). Their buttons are plain switches synced by
-- power.lua, so each game runs the ride itself (bench 2026-12-05: Up on the host
-- moved both). Pressed a little apart in time, Stop leaves them at different
-- heights. Every game sends where its own elevator stopped (liftpos), and
-- within one stop (LIFT_SECONDS: the spread of the stops and two network
-- hops) the lowest slot that sent one counts in every game, as for doors
-- dragged by two (handlePos); every game moves its own there once it has
-- stopped too. A game that has the elevator not loaded keeps the height
-- (liftWant) and puts it there when it loads: the host too, for its save
-- (audit #56; before, only the host sent, only for elevators it had loaded,
-- and a height for one not loaded here was dropped).
local lifts, liftScan, liftAt = {}, -100, 0
-- path -> { from = slot, at = time }: whose stop counts for the current one.
-- path -> { d = distance, from = slot }: for an elevator not loaded here.
local liftOwn, liftWant = {}, {}
local LIFT_SECONDS = 3

-- Stopped is read from the distance, not the component's State (0 at an end,
-- 1 moving, 3 stopped half-way on the bench 2026-12-05).
local function liftPlace(l)
    local d, who = l.want, l.wantFrom
    l.want, l.wantFrom = nil, nil
    if math.abs(l.a.PlatformDistance - d) < 5 then return end
    local from = l.a.PlatformDistance
    l.a.PlatformDistance = d
    l.a.MovingPlatformComponent:UpdatePlatformLocation()
    l.d = l.a.PlatformDistance
    dlog("hiss %s: stannade på %.0f här, %.0f hos spelare %s, flyttad", l.name, from, d, tostring(who))
end

-- Whose stop counts: a stop of `from` within LIFT_SECONDS of a lower slot's is not.
local function liftTakes(path, from, t)
    local o = liftOwn[path]
    if o and t - o.at < LIFT_SECONDS and o.from < from then return false end
    liftOwn[path] = { from = from, at = t }
    return true
end

local function liftTick(t)
    if t - liftAt < 0.25 then return end
    liftAt = t
    if t - liftScan > 5 then
        liftScan = t
        local seen = {}
        for _, a in ipairs(FindAllOf("MovingPlatform_C") or {}) do
            pcall(function()
                if not a:IsValid() or a:GetFullName():find("Default__", 1, true) then return end
                local path = pathOf(a)
                seen[path] = true
                local l = lifts[path]
                if not (l and l.a:IsValid() and l.a:GetAddress() == a:GetAddress()) then
                    local w = liftWant[path]
                    liftWant[path] = nil
                    lifts[path] = { a = a, name = a:GetFName():ToString(), d = a.PlatformDistance, moving = false,
                        want = (w and w.d) or (l and l.want), wantFrom = (w and w.from) or (l and l.wantFrom) }
                end
            end)
        end
        for path, l in pairs(lifts) do
            if not seen[path] then
                -- A height not put there yet waits for the elevator to load again.
                if l.want then liftWant[path] = { d = l.want, from = l.wantFrom } end
                lifts[path] = nil
            end
        end
    end
    for path, l in pairs(lifts) do
        local ok, err = pcall(function()
            if not l.a:IsValid() then lifts[path] = nil return end
            local d = l.a.PlatformDistance
            local moving = l.d ~= nil and math.abs(d - l.d) > 0.5
            -- A new ride: what was said about the last stop is over.
            if moving and not l.moving then liftOwn[path], l.want, l.wantFrom = nil, nil, nil end
            -- This game's own stop: sent, unless a lower slot's stop came
            -- first (its height is put here below). A height put here by
            -- liftPlace is no stop: l.d follows it, nothing moves.
            if l.moving and not moving and net.me and liftTakes(path, net.me, t) then
                l.want, l.wantFrom = nil, nil
                net.send("liftpos", path, string.format("%.1f", d))
            elseif not moving and l.want then
                liftPlace(l)
                d = l.d
            end
            l.d, l.moving = d, moving
        end)
        if not ok then lifts[path] = nil log("hissfel %s: %s", path, tostring(err)) end
    end
end

local function setState(d, text, t)
    local open = text == "1" or text == "2"
    d.want = open and 1 or 0
    d.quiet = t + QUIET
    if d.target then return end
    d.a:SetDoorState(open and 2 or 0)
    if not hasPower(d.a) then d.a:SetDoorPosition(open and 1.0 or 0.0, true) end
    d.last = d.a.DoorPosition
end

local function setTarget(d, pos, t)
    d.target, d.lastSet = pos, nil
    d.quiet = t + QUIET
end

local function findDoor(path)
    local d = doors[path]
    if d and d.a:IsValid() then return d end
    local a = StaticFindObject(path)
    if a and a:IsValid() then
        d = entry(a, path)
        doors[path] = d
        order[#order + 1] = path
        missing[path] = nil
        return d
    end
    if not missing[path] then
        missing[path] = true
        dlog("dörr saknas här: %s", path)
    end
    return nil
end

-- Doors that were not here when their state came.
local function retryWanted(t)
    if t - lastRetry < MISSING_RETRY then return end
    lastRetry = t
    for path, w in pairs(wanted) do
        local a = StaticFindObject(path)
        if a and a:IsValid() then
            wanted[path] = nil
            local d = findDoor(path)
            pcall(function()
                if w.state then setState(d, w.state, t) end
                if w.pos then setTarget(d, w.pos, t) end
            end)
            dlog("dörr kom till här, läget satt: %s", path)
        end
    end
end

function M.flush()
    local t = now()
    liftTick(t)
    if next(wanted) ~= nil then retryWanted(t) end
    if t - scanAt > 5 then rescan() end
    local n = #order
    if n == 0 then return end
    for _, d in pairs(doors) do
        if d.target then
            local ok, err = pcall(glide, d, t)
            if not ok then d.target = nil log("dörrfel glid %s: %s", d.path, tostring(err)) end
        end
    end
    for _ = 1, math.min(n, PER_TICK) do
        if cursor > n then cursor = 1 end
        local d = doors[order[cursor]]
        cursor = cursor + 1
        if d and not d.target then
            local ok = pcall(function()
                if d.a:IsValid() then poll(d, t) end
            end)
            if not ok then doors[d.path] = nil end
        end
    end
end

local function handleLift(msg)
    local path, d, from = msg[3], tonumber(msg[4]), msg.from
    if not (path and d and from) then return end
    if not liftTakes(path, from, now()) then return end
    local l = lifts[path]
    if not (l and l.a:IsValid()) then
        local a = StaticFindObject(path)
        if not (a and a:IsValid()) then
            -- Not loaded here: put there when it loads (liftTick's scan).
            lifts[path], liftWant[path] = nil, { d = d, from = from }
            return
        end
        l = { a = a, name = a:GetFName():ToString(), d = a.PlatformDistance, moving = false }
        lifts[path] = l
    end
    l.want, l.wantFrom = d, from
    local ok, err = pcall(function()
        if not l.moving then liftPlace(l) end
    end)
    if not ok then log("hissfel %s: %s", path, tostring(err)) end
end

local function handleState(msg)
    local path, v = msg[3], tonumber(msg[4])
    if not (path and v) then return end
    -- Older versions sent the raw state; 1 and 2 both mean open.
    local state = (v == 1 or v == 2) and "2" or "0"
    local t = now()
    local from = msg.from or 0
    -- The host's word on two changes that crossed. Only the host may say it,
    -- and a game that already has that state leaves its door alone.
    local settle = msg[5] == "c" and from == net.HOST
    local before = lastState[path]
    if settle and before == state then return end
    lastState[path], stateAt[path] = state, t
    local d = findDoor(path)
    if d then
        local ok, err = pcall(setState, d, state, t)
        if not ok then log("dörrfel doorstate: %s", tostring(err)) end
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
    if not (path and pos) or pos < 0 or pos > 1 then return end
    local t = now()
    local from = msg.from or 0
    -- Two players dragging one door at once: every game follows the lower
    -- slot. This game's own stream counts like any other player's.
    local own = ownSentAt[path]
    if own and t - own < DRIVE_SECONDS and net.me and net.me < from then return end
    local dr = driver[path]
    if dr and dr.from ~= from and dr.from < from and t - dr.at < DRIVE_SECONDS then return end
    if dr then dr.from, dr.at = from, t else driver[path] = { from = from, at = t } end
    ownSentAt[path] = nil
    local d = findDoor(path)
    if d then
        setTarget(d, pos, t)
    else
        local w = wanted[path] or {}
        w.pos = pos
        wanted[path] = w
    end
end

function M.handle(msg)
    local kind = msg[1]
    if kind == "liftpos" then handleLift(msg) return true end
    if kind == "doorstate" then handleState(msg) return true end
    if kind == "doorpos" then handlePos(msg) return true end
    return false
end

-- A new world in the same game run.
function M.reset()
    doors, order, scanAt, cursor, missing = {}, {}, -100, 1, {}
    lifts, liftScan, liftAt, liftOwn, liftWant = {}, -100, 0, {}, {}
    lastState, writer, driver, ownSentAt, wanted, lastRetry = {}, {}, {}, {}, {}, -100
    settledAt, stateAt = {}, {}
end

-- For drift.lua: the doors' states as this game knows them and when each was
-- last set. Read only.
function M.ledger() return lastState, stateAt end

return M
