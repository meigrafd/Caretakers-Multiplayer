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
-- The payload capsule (the rocket's top) is a fifth such flag, bHasTop. The
-- capsule a player fabricates on the booster is no actor that stays: the
-- rocket takes the fabricated one out at once and shows its own top
-- (OnCapsuleActorSpawned_Event: DestroyActor, SetRocketTopVisible(true)). That
-- ran in the builder's game alone, the other games only lost their copy of
-- the blueprint: "a cargo capsule I built on the rocket is not there for
-- another player" (report 20261219-222626). It has no toggle: a receiver
-- calls the game's SetRocketTopVisible with the value, which sets the flag,
-- shows or hides the top's parts, their collision and its interactions. The
-- game hides it again itself when its booster comes back (OnLanding_Event),
-- in every game; said too, for a game whose rocket did not fly.
--
-- Console: the host's rocket is the one that counts. The host sends whether
-- it counts down and how far its flight is (rkst) when that changes, and to a
-- guest that has just come (on its "ready"). A guest's own press (a countdown
-- started or stopped) is read from its own rocket and sent to the host
-- (rkact), which makes the same call on its rocket; a guest whose rocket
-- still differs from the host's after a while is brought to it with the same
-- calls, once per state of the host. So every game counts down and launches
-- its own rocket: the launch, the flight and the booster's return are the
-- game's own in each (DoLaunchPlayback, a level sequence).
--
-- The state is the state component's (IsCounting, HasLaunched...). The
-- rocket's own LaunchState is a constant: 11 before, during and after a
-- countdown at the host (report 20261218-222208), never set in the game's
-- program. Read as "launched" (>= 9) it made the host refuse every guest's
-- launch without a word (the guest's countdown was stopped 5 s later, three
-- times that evening) and kept a guest from following the host's countdown,
-- so no guest saw the host's rocket leave.
--
-- The reward platform the launch brings (BP_Rocket_Reward_Base_C, a floating module
-- actor) is the host's. A guest's own is taken out, so that no second one lies
-- elsewhere. That was done on 2026-12-20 and the host's came with the host's save
-- only: no guest saw any platform (user 2027-01-02, report 20270102-010517). Now it
-- and its crates go to the others as things placed by the host (placed.lua), and the
-- host says where it drifts (rkpos).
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
-- Guest: a countdown that had no more than this left at the last look ran
-- out; it was not stopped by hand (two looks are POLL_EVERY apart, the rest
-- is room for a slow frame). One stopped by hand that late is not told: the
-- host's rocket launches and this one follows it.
local RUN_OUT = 1.5
-- What the state component says of the flight, as bits on the wire (first = 1).
local PHASES = { "HasLaunched", "HasLanding", "HasLanded", "HasCatching" }
local LAUNCHED = 1
-- Added to the bits on the wire. A build before 0.3.35's rocket fix sent the
-- rocket's LaunchState there, which is 11 in every state (report
-- 20261218-222208: "launch state 11, countdown true" and "... false"): below
-- NEW, it is no word about the flight.
local NEW = 64
-- Guest: the calls that launch its rocket when the host's has launched and
-- its own countdown did not do it, one per QUIET s: { function, on the rocket
-- itself }. RequestLaunched is the state component's own (what its countdown
-- ends in, by its name: not seen live); DoLaunchPlayback is the rocket's
-- (content, the launch sequence, MarkLaunched), read in the game's program.
local LAUNCH_STEPS = { { "RequestLaunched", false }, { "DoLaunchPlayback", true } }
-- Guest: looks (POLL_EVERY apart) for its own queued reward after its launch.
local REWARD_TRIES = 4
local function trunc(v) return v >= 0 and math.floor(v) or math.ceil(v) end
local ROUNDS = { trunc, math.floor, function(v) return trunc(v + (v >= 0 and 0.5 or -0.5)) end }

-- The reward platform. AGAIN: s after which the host says its place unmoved too;
-- MOVED, TURNED: cm and degrees worth telling; NEAR: cm, the game's own (IsCameraNear);
-- NEVER: s on a copy's sink timer, the host's is the one that sinks.
-- own: host, save id -> entry; follow: guest, shared name -> entry.
local RW = { CLASS = "BP_Rocket_Reward_Base_C", AGAIN = 5, MOVED = 1, TURNED = 0.05, NEAR = 2000, NEVER = 1e9, own = {}, follow = {} }
local rewardEntry = native.heldFields("a")

local CFG = {
    -- Guest: take its own queued reward platform out when the host's rocket
    -- launched too (see dropOwnReward).
    OWN_REWARD_OUT = true,
}
M.CFG = CFG

-- Index on the wire -> flag, the game's toggle, the timeline setter. One
-- with "set" has no toggle: the game's function takes the value itself. A
-- game that does not know an index leaves it alone, so a new last one needs
-- no new message.
local PARTS = {
    { flag = "bIsFuelHatch_01_Open", toggle = "ToggleFuelHatch_01", time = "SetFuelHatchTime_01", name = "fuel hatch 1" },
    { flag = "bIsFuelHatch_02_Open", toggle = "ToggleFuelHatch_02", time = "SetFuelHatchTime_02", name = "fuel hatch 2" },
    { flag = "bIsFuelHatch_03_Open", toggle = "ToggleFuelHatch_03", time = "SetFuelHatchTime_03", name = "fuel hatch 3" },
    { flag = "bIsDoorOpen", toggle = "ToggleDoor", time = "SetDoorTimeline", name = "door" },
    { flag = "bHasTop", set = "SetRocketTopVisible", name = "payload capsule", on = "put on", off = "taken off" },
}
local function word(p, v) return v and (p.on or "opened") or (p.off or "closed") end
-- A time past the end of a timeline: the timeline stops at its end.
local TIME_OPEN = 100

local net, now
local isHost = false
local rockets = {}      -- path -> entry (loaded here)
local known = {}        -- path -> { [i] = bool }: the hatches as last sent or received
local wanted = {}       -- path -> { [i] = bool }: received while the rocket was not here
local wantedSamples = {}    -- path -> { [asset] = { on, from } }: the samples received, for the next look
local met = {}          -- path -> true: this rocket was here before in this world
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

local function launched(st) return st & LAUNCHED ~= 0 end

local function flag(c, fn)
    local ok, v = pcall(function() return c[fn](c) end)
    return ok and v == true
end

-- The console as the state component tells it; nil when unreadable.
--   cnt: the countdown runs; st: PHASES as bits; rem: s left of the countdown;
--   ready: the game would take a launch (for the log).
local function readConsole(a)
    local ok, s = pcall(function()
        local c = stateComp(a)
        if not c then return nil end
        local cnt = c:IsCounting()
        if type(cnt) ~= "boolean" then return nil end
        local st = 0
        for i, fn in ipairs(PHASES) do if flag(c, fn) then st = st | (1 << (i - 1)) end end
        local okR, rem = pcall(function() return c:GetCountdownRemaining() end)
        return { cnt = cnt, st = st, rem = okR and tonumber(rem) or nil, ready = flag(c, "IsReadyToLaunch") }
    end)
    if ok then return s end
    return nil
end

local function describe(s)
    local out = {}
    for i, fn in ipairs(PHASES) do if s.st & (1 << (i - 1)) ~= 0 then out[#out + 1] = fn:sub(4):lower() end end
    return string.format("countdown %s%s, %s, ready %s", tostring(s.cnt),
        s.cnt and s.rem and string.format(" (%.0f s left)", s.rem) or "", #out > 0 and table.concat(out, "+") or "on the pad", tostring(s.ready))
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
        if p.set then r.a[p.set](r.a, v) else r.a[p.time](r.a, v and TIME_OPEN or 0) end
        r.a:SetupInteractiveState()
    end)
    log.debug("rocket %s: %s set (%s) by its flag: %s", r.path, p.name, word(p, v), ok and "ok" or tostring(err))
end

-- The game's own toggle toward v; the flag is not sent for QUIET s.
local function apply(r, i, v, t, from)
    r.wire[i] = v
    local cur = readPart(r.a, i)
    if cur == v then r.pend[i] = nil return end
    r.pend[i], r.pendUntil[i] = v, t + QUIET
    local p = PARTS[i]
    local ok, err = pcall(function()
        if p.set then r.a[p.set](r.a, v) else r.a[p.toggle](r.a) end
    end)
    if ok then
        log.debug("rocket %s: %s %s by player %s", r.path, p.name, word(p, v), tostring(from))
    else
        log.warn("rocket %s: %s %s failed: %s", r.path, p.name, p.set or "toggle", tostring(err))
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
                log.debug("rocket %s: %s %s here, sent", r.path, PARTS[i].name, word(PARTS[i], cur))
            end
        end
    end
end

-- Host: its console state to everyone when it changes.
local function pollHostConsole(r)
    local s = readConsole(r.a)
    if not s then return end
    local last = hostLast[r.path]
    if last and last.st == s.st and last.cnt == s.cnt then return end
    hostLast[r.path] = { st = s.st, cnt = s.cnt }
    -- The first read is no change: a guest gets it with its snapshot.
    if not last then return end
    net.send("rkst", r.path, NEW + s.st, s.cnt and 1 or 0, "-", "c")
    log("rocket %s: %s", r.path, describe(s))
end

-- One call on the state component (or the rocket itself), kept quiet for QUIET s.
local function call(r, fn, t, why, onActor)
    local ok, err = pcall(function()
        local o = onActor and r.a or stateComp(r.a)
        o[fn](o)
    end)
    r.mirrorUntil = t + QUIET
    log("rocket %s: %s (%s): %s", r.path, fn, why, ok and "ok" or tostring(err))
end

-- Guest: the reward its own launch queued is taken out again. The rocket of
-- every game collects what is in it and queues a reward platform (QueueReward:
-- a scheduled action "RocketReward-<x>-<y>" that spawns it at a random place
-- nearby); the host's is the one of the shared world. Only when the host's
-- rocket launched as well: a guest alone at the station keeps its own.
local function dropOwnReward(r)
    local ok, res = pcall(function()
        local loc = native.first("VoyageLocatorSubsystem")
        if not (loc and loc:IsValid()) then return "no locator subsystem" end
        local l = r.a:K2_GetActorLocation()
        local tried = {}
        -- The game writes the place as whole numbers; how it rounds is not
        -- known, so each way is asked for.
        for _, round in ipairs(ROUNDS) do
            local id = string.format("RocketReward-%d-%d", round(l.X), round(l.Y))
            if not tried[id] then
                tried[id] = true
                tried[#tried + 1] = id
                if loc:HasScheduledAction(id) == true then
                    loc:RemoveScheduledAction(id)
                    return "taken out (" .. id .. "), still there: " .. tostring(loc:HasScheduledAction(id))
                end
            end
        end
        return nil, table.concat(tried, ", ")
    end)
    if ok and res then
        log("rocket %s: this game's own reward %s; the host's is the one that counts", r.path, res)
        return true
    end
    return false, ok and "none queued" or tostring(res)
end

-- The host's word that its rocket launched may come after this game's own
-- launch: both countdowns end in the same second. Decided in the poll that
-- saw the own launch, the reward was "kept" and the word came in the same
-- second (guest's log 2026-12-19, 23:41:47): five minutes later that guest
-- had a platform of its own in the sea, 260 m from the host's, and steered
-- for it ("we stand right next to the capsule, for him it is still far
-- away"). So it is kept only as long as the host has not launched: the
-- queued reward waits some minutes before the game makes the platform, and
-- whenever the host's word comes in that time it is taken out.
local function rewardStep(r, s, h)
    if not r.rewardTries or not launched(s.st) then return end
    if not (h and h.launchAt) then
        if not r.rewardWaits then
            r.rewardWaits = true
            log("rocket %s: launched here and not at the host: this game's own reward stays unless the host's launches too", r.path)
        end
        return
    end
    r.rewardWaits = nil
    local done, why = dropOwnReward(r)
    r.rewardTries = r.rewardTries + 1
    if done then
        r.rewardTries = nil
    elseif r.rewardTries >= REWARD_TRIES then
        log("rocket %s: this game's own reward not found (%s)", r.path, tostring(why))
        r.rewardTries = nil
    end
end

-- Guest: its own presses to the host, and its rocket brought to the host's.
local function pollGuestConsole(r, t)
    local s = readConsole(r.a)
    if not s then return end
    local p = r.last
    r.last = s
    if not p then return end
    local h = hostSt[r.path]
    if s.st ~= p.st or s.cnt ~= p.cnt then log("rocket %s: here %s", r.path, describe(s)) end
    if launched(s.st) and not launched(p.st) and CFG.OWN_REWARD_OUT then r.rewardTries, r.rewardWaits = 0, nil end
    rewardStep(r, s, h)
    if t >= r.mirrorUntil then
        local act
        if s.cnt and not p.cnt then
            act = "launch"
        elseif p.cnt and not s.cnt and not launched(s.st) and (p.rem == nil or p.rem > RUN_OUT) then
            act = "abort"
        end
        -- Already the host's state: nothing to ask for.
        if act and h and ((act == "launch" and h.cnt) or (act == "abort" and not h.cnt)) then
            act = nil
        end
        if act then
            net.sendHost("rkact", r.path, act)
            r.holdUntil, r.diffSince = t + HOLD, nil
            log("rocket %s: %s pressed here, asked the host", r.path, act)
        end
    end
    if not h or t < r.holdUntil or t < r.mirrorUntil then return end
    local hostUp = h.st ~= nil and launched(h.st)
    local fn, why, onActor
    if h.cnt and not s.cnt and not launched(s.st) then
        fn, why = "RequestLaunchSequence", "countdown at the host"
    elseif not h.cnt and s.cnt and not hostUp then
        fn, why = "AbortLaunchSequence", "no countdown at the host"
    elseif hostUp and h.launchAt and not launched(s.st) and not s.cnt then
        -- The countdown here ran out without a launch, or never ran: first
        -- the state component's own launch, then the rocket's playback itself.
        local step = LAUNCH_STEPS[(h.tried or 0) + 1]
        if step then fn, why, onActor = step[1], "launched at the host", step[2] end
    end
    if not fn then r.diffSince = nil return end
    r.diffSince = r.diffSince or t
    -- Once per state of the host: a call the game does not take is not repeated.
    if t - r.diffSince < GRACE or h.done == fn then return end
    h.done = fn
    if why == "launched at the host" then h.tried = (h.tried or 0) + 1 end
    call(r, fn, t, why, onActor)
end

-- The reward platform (the top of this file). Its crates: the game makes them when
-- this player's camera is within NEAR of it in the water, so at the host alone. With
-- another player that near they are made here by the game's own functions.
-- shortcut: a platform so far from the host that its game unloaded it gives no crates
-- until the host comes nearer.
local function otherNear(a)
    local l, hit = a:K2_GetActorLocation(), false
    require("peers").each(function(_, doll)
        local p = doll:K2_GetActorLocation()
        if (p.X - l.X) ^ 2 + (p.Y - l.Y) ^ 2 < RW.NEAR ^ 2 then hit = true end
    end)
    return hit
end

local function rewardCrates(e, a)
    if e.fill then
        -- A moment after the crates, as the game does (SpawnItemType puts them in).
        e.fill = nil
        local items = {}
        a.Items:ForEach(function(k) items[#items + 1] = k:get() end)
        for _, item in ipairs(items) do if item:IsValid() then a:SpawnItemType(item) end end
    elseif not a.SpawnedItems then
        if a.BP_BuoyancyComponent:IsInWaterBody() and otherNear(a) then
            a.SpawnedItems, e.fill = true, true
            a:SpawnBoxes()
            log("rocket reward platform %s: another player is at it, %d crate(s) made", e.id, #a.RewardBoxes)
        end
        return
    end
    local placed = require("placed")
    for i = 1, #a.RewardBoxes do
        local b = a.RewardBoxes[i]
        if b and b:IsValid() then
            local name = b:GetFName():ToString()
            if not e.crates[name] and placed.fromSave(b) == false then e.crates[name] = placed.take(b) end
        end
    end
end

-- Host: the platforms loaded here. One made this session goes to the others with its
-- record (placed.lua), like a thing a player placed; one of the save they have.
local function findRewards()
    for _, a in ipairs(native.all(RW.CLASS, 0x30) or {}) do
        local pc = a:IsValid() and a.PersistentComponent
        local id = pc and pc:IsValid() and tostring(pc.PersistentUniqueId)
        if id and id ~= "0" then
            local e = RW.own[id]
            if not e then
                e = rewardEntry({ id = id, crates = {}, at = -100 })
                RW.own[id] = e
                local l = a:K2_GetActorLocation()
                log("rocket reward platform %s here at %.0f %.0f %.0f", id, l.X, l.Y, l.Z)
            end
            e.a = a
            local placed = require("placed")
            if not e.taken and placed.fromSave(a) == false then e.taken = placed.take(a) end
            rewardCrates(e, a)
        end
    end
end

-- Host: where they are, when one moved, and now and then for who has come.
local function sendRewards(t)
    for id, e in pairs(RW.own) do
        local a = e.a
        if a then
            local l, r = a:K2_GetActorLocation(), a:K2_GetActorRotation()
            local w = e.sent
            if not w or t - e.at >= RW.AGAIN or math.abs(l.X - w[1]) + math.abs(l.Y - w[2]) + math.abs(l.Z - w[3]) > RW.MOVED
                or math.abs(r.Pitch - w[4]) + math.abs(r.Yaw - w[5]) + math.abs(r.Roll - w[6]) > RW.TURNED then
                e.sent, e.at = { l.X, l.Y, l.Z, r.Pitch, r.Yaw, r.Roll }, t
                net.send("rkpos", require("props").wire(id), string.format("%.1f", l.X), string.format("%.1f", l.Y),
                    string.format("%.1f", l.Z), string.format("%.2f", r.Pitch), string.format("%.2f", r.Yaw), string.format("%.2f", r.Roll))
            end
        end
    end
end

-- Where a followed platform is drawn at t: the way from one word of the host to the next.
local function rewardAt(f, t)
    local k = math.min(1, (t - f.t0) / POLL_EVERY)
    local out = {}
    for i = 1, 6 do
        local d = f.to[i] - f.from[i]
        if i > 3 then d = (d + 180) % 360 - 180 end
        out[i] = f.from[i] + d * k
    end
    return out, k
end

-- Guest: its own platform (the copy, or the save's) follows the host's without physics:
-- two games let it drift apart. The crates and the sinking are the host's to make.
local function handleReward(msg)
    if isHost or msg.from ~= net.HOST then return end
    local wire, to = msg[3], {}
    for i = 1, 6 do to[i] = tonumber(msg[3 + i]) end
    if not wire or #to ~= 6 then return end
    local t, f = now(), RW.follow[wire]
    if f and f.a then
        f.from, f.to, f.t0, f.still = rewardAt(f, t), to, t, nil
        return
    end
    RW.follow[wire] = nil
    local pc = require("props").findById(wire)
    local a = pc and pc:IsValid() and pc:GetOwner()
    if not (a and a:IsValid() and a:GetClass():GetFName():ToString() == RW.CLASS) then return end
    a.SpawnedItems, a.SinkTimer = true, RW.NEVER
    a.RootComponent:SetSimulatePhysics(false)
    RW.follow[wire] = rewardEntry({ a = a, from = to, to = to, t0 = t })
    log("rocket reward platform %s follows the host's", wire)
end

-- Every frame (main.lua), not with the tick: a player stands on it.
function M.frame()
    if next(RW.follow) == nil then return end
    local t = now()
    for wire, f in pairs(RW.follow) do
        local a = not f.still and f.a
        if a then
            local p, k = rewardAt(f, t)
            f.still = k >= 1
            -- Not as a teleport: what stands on it is carried along.
            a:K2_SetActorLocationAndRotation({ X = p[1], Y = p[2], Z = p[3] }, { Pitch = p[4], Yaw = p[5], Roll = p[6] }, false, {}, false)
        elseif not f.still then
            RW.follow[wire] = nil
        end
    end
end

-- The samples in it for the committees (CommitteeDataAssetContainer): each game has a list
-- of its own and sends off what is in that one. Said when a player put one in or took one
-- out; a launch empties it in every game.
local function samplesOf(a)
    local out, list = {}, a.CommitteeDataAssetContainer.DataAssets
    for i = 1, #list do
        local d = list[i]
        if d and d:IsValid() then out[pathOf(d)] = true end
    end
    return out
end

local function setSample(r, asset, on, from)
    local d = StaticFindObject(asset)
    if not (d and d:IsValid()) then pcall(LoadAsset, asset) d = StaticFindObject(asset) end
    if not (d and d:IsValid()) then log.error("rocket %s: no sample %s here", r.path, asset) return end
    local c = r.a.CommitteeDataAssetContainer
    if on then c:AddDataAsset(d) else c:RemoveDataAsset(d) end
    r.samples = samplesOf(r.a)
    log.debug("rocket %s: sample %s %s by player %s: %s", r.path, asset:match("([^.]+)$"), on and "put in" or "taken out",
        tostring(from), (r.samples[asset] == true) == on and "ok" or "not taken by the game")
end

local function pollSamples(r)
    if flag(stateComp(r.a), "HasLaunched") then r.samples = nil return end
    local was, have = r.samples, samplesOf(r.a)
    r.samples = have
    for asset in pairs(was and have or {}) do if not was[asset] then net.send("rksample", r.path, asset, 1) end end
    for asset in pairs(was or {}) do if not have[asset] then net.send("rksample", r.path, asset, 0) end end
    for asset, v in pairs(wantedSamples[r.path] or {}) do setSample(r, asset, v.on, v.from) end
    wantedSamples[r.path] = nil
end

local function rescan(t)
    scanAt = t
    if not slots.take("rocket") then scanAt = t - SCAN_EVERY + 0.1 return end
    if isHost then
        local okR, errR = pcall(findRewards)
        if not okR then require("faults").fold("rocket-reward", "rocket reward error", errR) end
    end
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
            -- Launched before this guest came: the reward is queued in the world it was sent,
            -- and its game made a second one, 800 m from the host's (test rig 2027-01-02).
            if not isHost and not met[path] then dropOwnReward(r) end
            met[path] = true
            pollParts(r, t)
            pollSamples(r)
            if isHost then pollHostConsole(r) else pollGuestConsole(r, t) end
        end)
        if not ok then rockets[path] = nil log.error("rocket error %s: %s", path, tostring(err)) end
    end
    if isHost then
        local okR, errR = pcall(sendRewards, t)
        if not okR then require("faults").fold("rocket-reward", "rocket reward error", errR) end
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
    if ls then
        -- An older host sends the rocket's LaunchState here (always 11): no
        -- word about its flight.
        local st = ls >= NEW and ls - NEW or nil
        local prev = hostSt[path]
        local h = { st = st, cnt = cnt }
        -- Launched at the host while this game listened: only then is the
        -- launch made here too (not for a rocket that flew before this
        -- player came).
        if st and launched(st) then
            if prev and prev.st and not launched(prev.st) then
                h.launchAt = now()
                log("rocket %s: launched at the host", path)
            elseif prev then
                h.launchAt, h.tried = prev.launchAt, prev.tried
            end
        end
        hostSt[path] = h
    end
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
-- there yet. The answer is the host's state after it. Whether the rocket may
-- start is the game's to say (RequestLaunchSequence): the guest's own game
-- took the press already.
local function handleAct(msg)
    if not isHost then return end
    local path, act, from = msg[3], msg[4], msg.from
    local r = path and find(path)
    if not r then log.warn("rocket %s: %s from player %s, not here", tostring(path), tostring(act), tostring(from)) return end
    local s = readConsole(r.a)
    if not s then log.warn("rocket %s: %s from player %s, console not readable", path, tostring(act), tostring(from)) return end
    local t = now()
    if act == "launch" and not s.cnt then
        call(r, "RequestLaunchSequence", t, "player " .. tostring(from))
    elseif act == "abort" and s.cnt then
        call(r, "AbortLaunchSequence", t, "player " .. tostring(from))
    else
        log("rocket %s: %s from player %s, nothing to do here (%s)", path, tostring(act), tostring(from), describe(s))
    end
    s = readConsole(r.a)
    if not s then return end
    log("rocket %s: after %s from player %s: %s", path, tostring(act), tostring(from), describe(s))
    -- Everyone hears a change with the next poll; the one who asked now,
    -- also when nothing changed (it is brought back to the host's state).
    if from then net.sendTo(from, "rkst", path, NEW + s.st, s.cnt and 1 or 0, "-", "c") end
end

-- Host: every rocket it knows to a guest whose world has settled.
local function snapshot(slot)
    local paths = {}
    for path in pairs(rockets) do paths[path] = true end
    for path in pairs(known) do paths[path] = true end
    for path in pairs(paths) do
        local r = rockets[path]
        local a = r and r.a and r.a or nil
        local s
        if a then s = readConsole(a) end
        local last = hostLast[path]
        local st, cnt = s and s.st or (last and last.st), s and s.cnt
        if not s and last then cnt = last.cnt end
        -- Console state not read yet (rocket never loaded here): the hatches
        -- alone, an empty state is no word about the console.
        net.sendTo(slot, "rkst", path, st and NEW + st or nil, st ~= nil and (cnt and 1 or 0) or nil, bitsOf(a, path), "s")
        for asset in pairs(r and r.samples or {}) do net.sendTo(slot, "rksample", path, asset, 1) end
    end
end

function M.handle(msg)
    local kind = msg[1]
    if kind == "rkhatch" then handleHatch(msg) return true end
    if kind == "rksample" then
        if msg[3] and msg[4] then
            local w = wantedSamples[msg[3]] or {}
            wantedSamples[msg[3]] = w
            w[msg[4]] = { on = msg[5] == "1", from = msg.from }
        end
        return true
    end
    if kind == "rkst" then handleState(msg) return true end
    if kind == "rkact" then handleAct(msg) return true end
    if kind == "rkpos" then handleReward(msg) return true end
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
-- gameev.lua: the game's own call for what this module looks at was heard.
function M.soon() pollAt = -100 end

function M.reset()
    rockets, known, wanted, hostSt, hostLast, RW.own, RW.follow = {}, {}, {}, {}, {}, {}, {}
    wantedSamples, met = {}, {}
    scanAt, pollAt = -100, -100
end

-- For the tests.
M.PARTS = PARTS

return M
