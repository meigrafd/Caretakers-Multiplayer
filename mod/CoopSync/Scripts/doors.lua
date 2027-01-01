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
-- A door somebody else moved this recently is theirs to move.
local DRIVE_SECONDS = 0.5

local log = require("log")
local net
local doors, order, scanAt, cursor = {}, {}, -100, 1
local missing = {}
-- path -> the state last sent or received ("2" open, "0" closed): what every
-- other game has as far as this one knows. drift.lua folds it (M.ledger).
local lastState = {}
-- path -> when lastState last changed here (os.clock). drift.lua leaves out,
-- for a guest that came later, what the host changed before it came.
local stateAt = {}
-- path -> { from = slot, at = time }: whose positions are being followed.
local driver = {}
local ownSentAt = {}        -- path -> when this game last sent a position
-- State and position received for a door that is not loaded here, applied
-- when it has come. Dropped, the door stayed wrong in this game and, on the
-- host, in the save every later guest loads.
local wanted = {}           -- path -> { state = text, pos = number }
local leaveHooked = false

local function now() return os.clock() end

local function rawPathOf(door)
    return door:GetFullName():match("%S+%s+(%S+)")
end

-- A door on a boat lies in a level instance whose number grows with every
-- world loaded in the same game run, so its path differed from game to game:
-- "door missing here: ...TestBoat_LevelInstance_3..." in every game of a
-- session, the state never came, and each game looked the path up again
-- every 3 s for the rest of the session at 14-19 ms a time (370 lookups at
-- the host, reports 20261214). On the wire and in every table here the
-- number is left out, as power.lua does for the boat's sockets.
local function pathOf(door)
    return (rawPathOf(door):gsub("_LevelInstance_%d+%.", "_LevelInstance_#."))
end

-- DoorStateDesired: 0 closed, 1 opening, 2 open, 3 closing.
local function wantOpen(door)
    local d = door.DoorStateDesired
    if d == 1 or d == 2 then return 1 elseif d == 0 or d == 3 then return 0 end
    return nil
end

-- Doors and elevators are kept as holds (native.hold); `.a` takes the actor
-- out at each use (native.held), nil once the game freed it. A door streamed
-- out while sailing, or an elevator of a station left behind, was asked
-- IsValid up to 5 s later, every tick: on freed memory that is an access
-- violation past every pcall (the crashes of 2026-12-18 were such a read).
local native = require("native")
local HELD = { __index = function(t, key) if key == "a" then return native.held(t.k) end end }
local function heldEntry(a, t)
    t.k = native.hold(a)
    return setmetatable(t, HELD)
end

local function entry(a, path)
    return heldEntry(a, { path = path, want = wantOpen(a), last = a.DoorPosition, quiet = 0, next = 0 })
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
            if d and d.a and d.a:GetAddress() == a:GetAddress() then return end
            doors[path] = entry(a, path)
            missing[path] = nil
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

-- A door with a motor: it has a module and uses power (ElectricityConsumption,
-- one entry per door state; every door of the game read live 2026-12-17 has
-- one, the hand-pushed single doors too). Without power such a door stands
-- where it is in every game; a hand moves it, and its positions are sent
-- (doorpos). Only a door with no motor at all is put at its end by a state.
local function hasMotor(door)
    local ok, yes = pcall(function()
        local m = door.ModuleComponent
        if not (m and m:IsValid()) then return false end
        local n = 0
        door.ElectricityConsumption:ForEach(function() n = n + 1 end)
        return n > 0
    end)
    return ok and yes
end
M.hasMotor = hasMotor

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

-- Moved by a hand, not by its motor: grabbed here (Grabbing), or left
-- standing where a hand or a push put it (EVoyageDoorState Paused, 4; the
-- unpowered doors stand so). A powered door opening by its motor (Opening 1,
-- Closing 3, and its end as Open 2 / Closed 0) has its state sent only, and
-- each game's motor runs it: its positions went out too, the other games set
-- them over their own motor's (SetDoorPosition, forced) and the door's sound
-- started and stopped with every one (user 2026-12-17: the harbour gate a
-- guest opened sounded switched on and off and on at the host; read live:
-- BP_HarborGate_C, a BP_DoorBase_C with power, DoorSpeed 20).
local DOOR_PAUSED = 4
local function handMoved(door)
    local ok, yes = pcall(function() return door.Grabbing == true or door.DoorState == DOOR_PAUSED end)
    return ok and yes
end
M.handMoved = handMoved

local function poll(d, t)
    local w = wantOpen(d.a)
    -- Right after a received state was set here (told) a change waits: noted as
    -- seen, a press within those 0.6 s was never sent and the door stayed
    -- different for that player.
    if w ~= nil and w ~= d.want and not (d.told and t < d.told) then
        d.want = w
        local text = w == 1 and "2" or "0"
        -- Within the quiet time the change is the one just received (this
        -- game's door going on from it): every other game has it already.
        if t >= d.quiet and lastState[d.path] ~= text then
            lastState[d.path], stateAt[d.path] = text, t
            wanted[d.path] = nil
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
        elseif not handMoved(d.a) then
            -- Its motor moves it, in every game alike (see handMoved).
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
    net, log = netModule, log.of(logFn)
    if not leaveHooked and M.peers then
        leaveHooked = true
        -- The slot goes to the next player to join: nothing of the one who
        -- left may count as the new one's.
        M.peers.onLeave(function(slot)
            for path, d in pairs(driver) do if d.from == slot then driver[path] = nil end end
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
local cargo = require("liftload")
-- Actor address -> path of the elevators in `lifts`, made anew at each scan:
-- M.liftKey is asked every tick with what the player stands on.
local liftByAddr = {}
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
    l.movedAt = now()
    log.debug("elevator %s: stopped at %.0f here, %.0f at player %s, moved", l.name, from, d, tostring(who))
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
                local path = rawPathOf(a)
                seen[path] = true
                local l = lifts[path]
                if not (l and l.a and l.a:GetAddress() == a:GetAddress()) then
                    local w = liftWant[path]
                    liftWant[path] = nil
                    lifts[path] = heldEntry(a, { name = a:GetFName():ToString(), d = a.PlatformDistance, moving = false,
                        addr = a:GetAddress(),
                        want = (w and w.d) or (l and l.want), wantFrom = (w and w.from) or (l and l.wantFrom) })
                end
            end)
        end
        for path, l in pairs(lifts) do
            if not seen[path] then
                -- A height not put there yet waits for the elevator to load again.
                if l.want then liftWant[path] = { d = l.want, from = l.wantFrom } end
                lifts[path] = nil
                cargo.stop(path)
            end
        end
        liftByAddr = {}
        for path, l in pairs(lifts) do
            if l.addr then liftByAddr[l.addr] = path end
        end
    end
    for path, l in pairs(lifts) do
        local ok, err = pcall(function()
            if not l.a then lifts[path] = nil cargo.stop(path) return end
            local d = l.a.PlatformDistance
            local moving = l.d ~= nil and math.abs(d - l.d) > 0.5
            -- A new ride: what was said about the last stop is over.
            if moving and not l.moving then
                liftOwn[path], l.want, l.wantFrom = nil, nil, nil
                local okC, errC = pcall(cargo.start, path, l.a, l.a.Platform)
                if not okC then log.error("elevator cargo: %s", tostring(errC)) end
            elseif l.moving and not moving then cargo.stop(path) end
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
            if moving then l.movedAt = t end
            l.d, l.moving = d, moving
        end)
        if not ok then lifts[path] = nil log.error("elevator error %s: %s", path, tostring(err)) end
    end
end

-- An elevator as something a player rides (main.lua sends, peers.lua places).
-- Every game runs its own ride, and a player's puppet is shown a little
-- behind what that player sent (rt.lua: 0.07 to 0.4 s, by how evenly the
-- lines come). An elevator goes 4 m a second: the host's puppet rode 1.1 to
-- 2.5 m under the floor the guest stood on beside it, head at the guest's
-- feet, for the whole ride (report 20261218-220107). So a player on an
-- elevator sends the place in the frame of its moving floor, as on a boat's
-- deck, and the puppet is attached to this game's floor: it rides with it,
-- whatever the delay, and whatever the two rides differ by.
-- The frame is the actor's Platform component: it is what moves along the
-- path, unscaled, and the floor, railings and switches hang on it (read in
-- the running game 2026-12-18, upright and sideways elevators alike).
M.LIFT = "lift:"

function M.isLift(key) return type(key) == "string" and key:sub(1, 5) == M.LIFT end

-- owner: the actor of what the player stands on. Its key for the pos line,
-- nil when it is no elevator known here (the scan finds a new one within 5 s).
function M.liftKey(owner)
    local path = liftByAddr[owner:GetAddress()]
    if path and lifts[path] then return M.LIFT .. path end
end

-- The table kept for the elevator behind a key while its actor lives, else
-- nil: a new table when the actor was made anew (peers.lua compares it).
function M.liftRaw(key)
    local l = M.isLift(key) and lifts[key:sub(6)]
    if l and l.a then return l end
end

-- The elevator's actor and its moving floor, or nil when it is not loaded here.
function M.liftOf(key)
    local l = M.liftRaw(key)
    local a = l and l.a
    if not a then return nil end
    local floor = a.Platform
    if not (floor and floor:IsValid()) then return nil end
    return a, floor
end

-- An elevator here within r cm (across, height left out: a shaft is tall)
-- of loc that moved in the last `settle` s, or nil; its name else. Each game
-- runs a ride itself, the heights agree only once all have stopped (liftpos):
-- a player respawned at a friend riding one was put by the friend's height
-- into this game's elevator floor and stuck there (user 2026-12-12).
function M.liftBusyNear(loc, r, settle)
    local t = now()
    for _, l in pairs(lifts) do
        local ok, near = pcall(function()
            if not (l.movedAt and t - l.movedAt < settle and l.a) then return false end
            local a = l.a:K2_GetActorLocation()
            return (a.X - loc.X) ^ 2 + (a.Y - loc.Y) ^ 2 < r * r
        end)
        if ok and near then return l.name end
    end
    return nil
end

local function setState(d, text, t)
    local open = text == "1" or text == "2"
    d.want = open and 1 or 0
    d.quiet = t + QUIET
    d.told = nil
    if d.target then return end
    d.told = t + QUIET
    d.a:SetDoorState(open and 2 or 0)
    -- A door that did not take it: as it is, not a press to be told later.
    d.want = wantOpen(d.a) or d.want
    -- Its state is what the other game wants, not where the door is there: a
    -- motor gate without power wants open and stays shut until power comes
    -- (user 2026-12-17: BP_WarehouseDoor_C, DoorStateDesired 1, DoorState 4,
    -- position 0 at the host; the guests had it put wide open by this line).
    -- The same state here does the same with this game's power.
    if not hasPower(d.a) and not hasMotor(d.a) then d.a:SetDoorPosition(open and 1.0 or 0.0, true) end
    d.last = d.a.DoorPosition
end

local function setTarget(d, pos, t)
    d.target, d.lastSet = pos, nil
    d.quiet = t + QUIET
end

-- A door is known from the list of all doors (rescan, every 5 s). One that
-- is not in it is not loaded here; its state waits in `wanted` and is set
-- when a later list has the door. No lookup by path: one that finds nothing
-- is the dearest call there is, and it was made for every state received and
-- again every 3 s for every door waited for.
local function findDoor(path)
    local d = doors[path]
    if d and d.a then return d end
    if not missing[path] then
        missing[path] = true
        log.debug("door missing here: %s", path)
    end
    return nil
end

-- Doors that were not here when their state came.
local function retryWanted()
    local t = now()
    for path, w in pairs(wanted) do
        local d = findDoor(path)
        if d then
            wanted[path] = nil
            pcall(function()
                if w.state then setState(d, w.state, t) end
                if w.pos then setTarget(d, w.pos, t) end
            end)
            log.debug("door arrived here, state set: %s", path)
        end
    end
end

function M.flush()
    local t = now()
    liftTick(t)
    -- After the list of doors was read again: the only time one can have come.
    if t - scanAt > 5 then
        rescan()
        if next(wanted) ~= nil then retryWanted() end
    end
    local n = #order
    if n == 0 then return end
    for _, d in pairs(doors) do
        if d.target then
            local ok, err = pcall(glide, d, t)
            if not ok then d.target = nil log.error("door error gliding %s: %s", d.path, tostring(err)) end
        end
    end
    for _ = 1, math.min(n, PER_TICK) do
        if cursor > n then cursor = 1 end
        local d = doors[order[cursor]]
        cursor = cursor + 1
        if d and not d.target then
            local ok = pcall(function()
                if d.a then poll(d, t) end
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
    if not (l and l.a) then
        local a = StaticFindObject(path)
        if not (a and a:IsValid()) then
            -- Not loaded here: put there when it loads (liftTick's scan).
            lifts[path], liftWant[path] = nil, { d = d, from = from }
            return
        end
        l = heldEntry(a, { name = a:GetFName():ToString(), d = a.PlatformDistance, moving = false, addr = a:GetAddress() })
        lifts[path] = l
        liftByAddr[l.addr] = path
    end
    l.want, l.wantFrom = d, from
    local ok, err = pcall(function()
        if not l.moving then liftPlace(l) end
    end)
    if not ok then log.error("elevator error %s: %s", path, tostring(err)) end
end

local function handleState(msg)
    local path, v = msg[3], tonumber(msg[4])
    if not (path and v) then return end
    -- Older versions sent the raw state; 1 and 2 both mean open.
    local state = (v == 1 or v == 2) and "2" or "0"
    local t = now()
    lastState[path], stateAt[path] = state, t
    local d = findDoor(path)
    if d then
        local ok, err = pcall(setState, d, state, t)
        if not ok then log.error("door error doorstate: %s", tostring(err)) end
    else
        local w = wanted[path] or {}
        w.state = state
        wanted[path] = w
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
    lifts, liftScan, liftAt, liftOwn, liftWant, liftByAddr = {}, -100, 0, {}, {}, {}
    lastState, driver, ownSentAt, wanted = {}, {}, {}, {}
    stateAt = {}
    cargo.reset()
end

-- The doors' states as this game knows them and when each was last set. Read
-- only. (drift.lua compares doors through net.lua's store by now.)
function M.ledger() return lastState, stateAt end

return M
