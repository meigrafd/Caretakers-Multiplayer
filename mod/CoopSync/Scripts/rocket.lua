-- The Exodus rocket (BP_Rocket_Functional_C): its three fuel hatches (methane,
-- oxygen, electricity), its door and its console (launch state, countdown).
-- Nothing synced them: a hatch a guest opened stayed shut in every other game,
-- so a cable the guest plugged into the rocket was refused by the host
-- (TryEstablishConnection false, user 2026-12-14), and the console of each
-- game ran on its own.
--
-- Hatches and door: every game reads the four flags (bIsFuelHatch_0x_Open,
-- bIsDoorOpen) every POLL_EVERY s and sends a change (rkhatch, through the
-- host to everyone). A receiver runs the game's own toggle (animation and
-- sound) and keeps quiet about that flag for QUIET s, so its change is not
-- sent back; one whose toggle did not take is set with the timeline setters.
-- Two players toggling one hatch at once: the host settles it, as doors.lua
-- does (its own state once more, with "c", which every game takes).
--
-- Console: the host's rocket is the one that counts. The host sends its
-- launch state and whether it counts down (rkst) when they change, and to a
-- guest that has just come (on its "ready"). A guest's own press (a countdown
-- started or stopped, the rocket started) is read from its own rocket and
-- sent to the host (rkact), which makes the same call on its rocket; a guest
-- whose rocket still differs from the host's after a while is brought to it
-- with the same calls, once per state of the host.
--
-- Rockets are matched by object path (a level actor, the same in every game).
local M = {}

local log = require("log")
local native = require("native")
local rocketEntry = native.heldFields("a")
local slots = require("slots")

-- AVoyageRocketActor's subclasses; only BP_Rocket_Functional_C has the
-- hatches and the state component (the dummies are scenery).
local CLASS = "VoyageRocketActor"
-- Rockets are level actors, loaded with their station: looked for as often
-- as doors.lua looks for doors.
local SCAN_EVERY = 5
-- Hatch and door are opened by hand; half a second keeps the copies' swing
-- close to the player's (the game's own toggle takes about a second).
local POLL_EVERY = 0.5
-- After a received toggle the flag may change only when its timeline ends.
local QUIET = 3
-- Host: a guest's word against the host's own change of this age is a crossing.
-- Two hops and a poll.
local CROSS = 2
-- Guest: after its own console press it waits this long for the host's answer
-- (the host's poll and two hops) before it is brought to the host's state.
local HOLD = 3
-- Guest: how long its rocket may differ from the host's before it is brought
-- there (a countdown started at the host shows here a poll later).
local GRACE = 1.5
-- EVoyageRocketState: Launched = 9 (8 the launch sequence, 0 none).
local LAUNCHED = 9

-- Index on the wire -> flag, the game's toggle, the timeline setter.
local PARTS = {
    { flag = "bIsFuelHatch_01_Open", toggle = "ToggleFuelHatch_01", time = "SetFuelHatchTime_01", name = "fuel hatch 1" },
    { flag = "bIsFuelHatch_02_Open", toggle = "ToggleFuelHatch_02", time = "SetFuelHatchTime_02", name = "fuel hatch 2" },
    { flag = "bIsFuelHatch_03_Open", toggle = "ToggleFuelHatch_03", time = "SetFuelHatchTime_03", name = "fuel hatch 3" },
    { flag = "bIsDoorOpen", toggle = "ToggleDoor", time = "SetDoorTimeline", name = "door" },
}
-- A time past the end of a timeline: the timeline stops at its end.
local TIME_OPEN = 100

local net, now
local isHost = false
local rockets = {}      -- path -> entry (loaded here)
local known = {}        -- path -> { [i] = bool }: the hatches as last sent or received
local wanted = {}       -- path -> { [i] = bool }: received while the rocket was not here
local hostSt = {}       -- guest: path -> { ls, cnt, at }: the host's console state
local hostLast = {}     -- host: path -> { ls, cnt }: what it last said
local scanAt, pollAt = -100, -100

local function pathOf(o) return o:GetFullName():match("%S+%s+(%S+)") end

local function stateComp(a)
    local c = a.VoyageRocketState
    if c and c:IsValid() then return c end
    return nil
end

local function readPart(a, i)
    local ok, v = pcall(function() return a[PARTS[i].flag] end)
    if ok and type(v) == "boolean" then return v end
    return nil
end

-- Launch state and whether the countdown runs; nil when unreadable.
local function readConsole(a)
    local ok, ls, cnt = pcall(function()
        local c = stateComp(a)
        if not c then return nil, nil end
        return tonumber(a.LaunchState), c:IsCounting() == true
    end)
    if ok then return ls, cnt end
    return nil, nil
end

local function bitsOf(a, path)
    local out = {}
    for i = 1, #PARTS do
        local v = a and readPart(a, i)
        if v == nil then v = (known[path] or {})[i] end
        out[i] = v and "1" or "0"
    end
    return table.concat(out)
end

local function remember(path, i, v)
    local k = known[path] or {}
    known[path] = k
    k[i] = v
end

local function entry(a, path)
    -- The rocket is a hold (native.heldFields): kept between 5 s scans and read
    -- every 0.5 s, while sailing away streams its station out and the game
    -- frees it; r.a is nil then, not freed memory.
    return rocketEntry({ a = a, path = path, wire = {}, pend = {}, pendUntil = {}, sentAt = {},
        holdUntil = -100, mirrorUntil = -100 })
end

-- Set without the toggle: flag, timeline, interactions. For a toggle that did
-- not take (the game refused it here).
local function force(r, i, v)
    local p = PARTS[i]
    local ok, err = pcall(function()
        r.a[p.flag] = v
        r.a[p.time](r.a, v and TIME_OPEN or 0)
        r.a:SetupInteractiveState()
    end)
    log.debug("rocket %s: %s set %s without the toggle: %s", r.path, p.name, v and "open" or "closed", ok and "ok" or tostring(err))
end

-- The game's own toggle toward v; the flag is not sent for QUIET s.
local function apply(r, i, v, t, from)
    r.wire[i] = v
    local cur = readPart(r.a, i)
    if cur == v then r.pend[i] = nil return end
    r.pend[i], r.pendUntil[i] = v, t + QUIET
    local p = PARTS[i]
    local ok, err = pcall(function() r.a[p.toggle](r.a) end)
    if ok then
        log.debug("rocket %s: %s %s by player %s", r.path, p.name, v and "opened" or "closed", tostring(from))
    else
        log.warn("rocket %s: %s toggle failed: %s", r.path, p.name, tostring(err))
        force(r, i, v)
        r.pend[i] = nil
    end
end

local function pollParts(r, t)
    for i = 1, #PARTS do
        local cur = readPart(r.a, i)
        if cur ~= nil then
            local pend = r.pend[i]
            if pend ~= nil then
                if cur == pend then
                    r.pend[i] = nil
                elseif t >= r.pendUntil[i] then
                    force(r, i, pend)
                    r.pend[i] = nil
                    -- What it is now, said or not: sent back, two games that
                    -- both refuse would toggle each other for ever.
                    r.wire[i] = readPart(r.a, i)
                end
            elseif r.wire[i] == nil then
                r.wire[i] = cur
            elseif cur ~= r.wire[i] then
                r.wire[i], r.sentAt[i] = cur, t
                remember(r.path, i, cur)
                net.send("rkhatch", r.path, i, cur and 1 or 0)
                log.debug("rocket %s: %s %s here, sent", r.path, PARTS[i].name, cur and "opened" or "closed")
            end
        end
    end
end

-- Host: its console state to everyone when it changes.
local function pollHostConsole(r)
    local ls, cnt = readConsole(r.a)
    if ls == nil then return end
    local last = hostLast[r.path]
    if last and last.ls == ls and last.cnt == cnt then return end
    hostLast[r.path] = { ls = ls, cnt = cnt }
    -- The first read is no change: a guest gets it with its snapshot.
    if not last then return end
    net.send("rkst", r.path, ls, cnt and 1 or 0)
    log.debug("rocket %s: launch state %d, countdown %s", r.path, ls, tostring(cnt))
end

-- One call on the state component, kept quiet for QUIET s.
local function call(r, fn, t, why)
    local ok, err = pcall(function() stateComp(r.a)[fn](stateComp(r.a)) end)
    r.mirrorUntil = t + QUIET
    log("rocket %s: %s (%s): %s", r.path, fn, why, ok and "ok" or tostring(err))
end

-- Guest: its own presses to the host, and its rocket brought to the host's.
local function pollGuestConsole(r, t)
    local ls, cnt = readConsole(r.a)
    if ls == nil then return end
    local pls, pcnt = r.ls, r.cnt
    r.ls, r.cnt = ls, cnt
    if pls == nil then return end
    local h = hostSt[r.path]
    if t >= r.mirrorUntil then
        local act
        if cnt and not pcnt then
            act = "launch"
        elseif pcnt and not cnt and ls < LAUNCHED then
            act = "abort"
        elseif pls == 0 and ls ~= 0 and not cnt then
            act = "start"
        end
        -- Already the host's state: nothing to ask for.
        if act and h and ((act == "launch" and h.cnt) or (act == "abort" and not h.cnt) or (act == "start" and h.ls ~= 0)) then
            act = nil
        end
        if act then
            net.sendHost("rkact", r.path, act)
            r.holdUntil, r.diffSince = t + HOLD, nil
            log.debug("rocket %s: %s pressed here, asked the host", r.path, act)
        end
    end
    if not h or t < r.holdUntil or t < r.mirrorUntil then return end
    local fn, why
    if h.cnt and not cnt and ls < LAUNCHED then
        fn, why = "RequestLaunchSequence", "countdown at the host"
    elseif not h.cnt and cnt then
        fn, why = "AbortLaunchSequence", "no countdown at the host"
    elseif h.ls ~= 0 and ls == 0 then
        fn, why = "MarkStarted", "started at the host"
    elseif h.ls == 0 and ls >= LAUNCHED then
        fn, why = "ResetState", "reset at the host"
    end
    if not fn then r.diffSince = nil return end
    r.diffSince = r.diffSince or t
    -- Once per state of the host: a call the game does not take is not repeated.
    if t - r.diffSince < GRACE or h.done == fn then return end
    h.done = fn
    call(r, fn, t, why)
end

local function rescan(t)
    scanAt = t
    if not slots.take("rocket") then scanAt = t - SCAN_EVERY + 0.1 return end
    local ok, found = pcall(native.all, CLASS, 0x30)
    local seen = {}
    for _, a in ipairs((ok and found) or {}) do
        pcall(function()
            if not a:IsValid() or not stateComp(a) then return end
            local path = pathOf(a)
            seen[path] = true
            local r = rockets[path]
            if r and r.a and r.a:GetAddress() == a:GetAddress() then return end
            r = entry(a, path)
            rockets[path] = r
            local w = wanted[path]
            wanted[path] = nil
            for i, v in pairs(w or {}) do apply(r, i, v, t, "earlier") end
            log.debug("rocket here: %s", path)
        end)
    end
    for path in pairs(rockets) do if not seen[path] then rockets[path] = nil end end
end

function M.init(netModule, logFn, nowFn, host)
    net, log, now, isHost = netModule, log.of(logFn), nowFn or os.clock, host == true
end

function M.tick()
    local t = now()
    if t - pollAt < POLL_EVERY then return end
    pollAt = t
    if t - scanAt >= SCAN_EVERY then rescan(t) end
    for path, r in pairs(rockets) do
        local ok, err = pcall(function()
            if not r.a then rockets[path] = nil return end
            pollParts(r, t)
            if isHost then pollHostConsole(r) else pollGuestConsole(r, t) end
        end)
        if not ok then rockets[path] = nil log.error("rocket error %s: %s", path, tostring(err)) end
    end
end

-- The rocket by path: the one kept, else looked up (a message for one not
-- scanned yet). nil when it is not loaded here.
local function find(path)
    local r = rockets[path]
    if r and r.a then return r end
    local a = StaticFindObject(path)
    if not (a and a:IsValid() and stateComp(a)) then return nil end
    r = entry(a, path)
    rockets[path] = r
    return r
end

local function handleHatch(msg)
    local path, i, v, settle = msg[3], tonumber(msg[4]), msg[5] == "1", msg[6] == "c"
    if not (path and i and PARTS[i]) then return end
    local t = now()
    local r = rockets[path]
    -- Host: its own change of this hatch just now and the guest's other word
    -- crossed it. The host's counts, once more to everyone.
    if isHost and not settle and r and r.sentAt[i] and t - r.sentAt[i] < CROSS and r.wire[i] ~= v then
        net.send("rkhatch", path, i, r.wire[i] and 1 or 0, "c")
        log.debug("rocket %s: %s crossed with player %s, kept", path, PARTS[i].name, tostring(msg.from))
        return
    end
    remember(path, i, v)
    r = find(path)
    if not r then
        local w = wanted[path] or {}
        w[i] = v
        wanted[path] = w
        return
    end
    apply(r, i, v, t, msg.from)
end

local function handleState(msg)
    if isHost or msg.from ~= net.HOST then return end
    local path, ls, cnt = msg[3], tonumber(msg[4]), msg[5] == "1"
    if not path then return end
    if ls then hostSt[path] = { ls = ls, cnt = cnt } end
    -- The host's snapshot for a guest that has just come: the hatches too.
    local bits = msg[7] == "s" and msg[6] or nil
    if not bits then return end
    local t = now()
    local r = find(path)
    for i = 1, #PARTS do
        local ch = bits:sub(i, i)
        if ch == "0" or ch == "1" then
            remember(path, i, ch == "1")
            if r then
                apply(r, i, ch == "1", t, msg.from)
            else
                local w = wanted[path] or {}
                w[i] = ch == "1"
                wanted[path] = w
            end
        end
    end
    log.debug("rocket %s: host's state %s, launch state %s", path, bits, tostring(ls))
end

-- Host: a guest's console press, made here too when this rocket is not
-- there yet. The answer is the host's state after it.
local function handleAct(msg)
    if not isHost then return end
    local path, act, from = msg[3], msg[4], msg.from
    local r = path and find(path)
    if not r then log.warn("rocket %s: %s from player %s, not here", tostring(path), tostring(act), tostring(from)) return end
    local ls, cnt = readConsole(r.a)
    if ls == nil then return end
    local t = now()
    if act == "launch" and not cnt and ls < LAUNCHED then
        call(r, "RequestLaunchSequence", t, "player " .. tostring(from))
    elseif act == "abort" and cnt then
        call(r, "AbortLaunchSequence", t, "player " .. tostring(from))
    elseif act == "start" and ls == 0 then
        call(r, "MarkStarted", t, "player " .. tostring(from))
    end
    ls, cnt = readConsole(r.a)
    if ls == nil then return end
    -- Everyone hears a change with the next poll; the one who asked now,
    -- also when nothing changed (it is brought back to the host's state).
    if from then net.sendTo(from, "rkst", path, ls, cnt and 1 or 0) end
end

-- Host: every rocket it knows to a guest whose world has settled.
local function snapshot(slot)
    local paths = {}
    for path in pairs(rockets) do paths[path] = true end
    for path in pairs(known) do paths[path] = true end
    for path in pairs(paths) do
        local r = rockets[path]
        local a = r and r.a and r.a or nil
        local ls, cnt
        if a then ls, cnt = readConsole(a) end
        local last = hostLast[path]
        if ls == nil and last then ls, cnt = last.ls, last.cnt end
        -- Console state not read yet (rocket never loaded here): the hatches
        -- alone, an empty state is no word about the console.
        net.sendTo(slot, "rkst", path, ls, ls ~= nil and (cnt and 1 or 0) or nil, bitsOf(a, path), "s")
    end
end

function M.handle(msg)
    local kind = msg[1]
    if kind == "rkhatch" then handleHatch(msg) return true end
    if kind == "rkst" then handleState(msg) return true end
    if kind == "rkact" then handleAct(msg) return true end
    if kind == "ready" then
        -- A guest's world has settled (power.lua answers it; not consumed here).
        if isHost and msg.from and msg.from ~= net.HOST then
            local ok, err = pcall(snapshot, msg.from)
            if not ok then log.error("rocket snapshot error: %s", tostring(err)) end
        end
        return false
    end
    return false
end

-- A new world in the same game run.
function M.reset()
    rockets, known, wanted, hostSt, hostLast = {}, {}, {}, {}, {}
    scanAt, pollAt = -100, -100
end

-- For the tests.
M.PARTS = PARTS

return M
