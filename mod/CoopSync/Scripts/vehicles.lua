-- Vehicles other than the boat: forklift, gyrocopter, jet ski and any other
-- VoyageVehiclePawn (the crane too if it is one). The one who handles owns
-- (arkiv.md pattern 4): whoever drives a vehicle owns it, its physics run in
-- their game and the position is sent (veh) every frame while driving and
-- until it comes to rest. The other games turn their copy's physics off and
-- place it where the owner's is, 0.1 s late and eased. A vehicle nobody has
-- driven is left to each game.
--
-- With up to eight players a veh line says who sent it (msg.from), and the
-- owner of a vehicle is a player slot. Every game decides alike whose lines
-- to follow (M.handle): the owner's; a player who sits down in it takes it
-- from an owner who does not; of two who sit in it at once the lower slot.
-- Lines from anyone else are dropped: a late line of the one who drove before
-- must not take the vehicle back from the one who drives now.
local M = {}

local VEHICLE_CLASS = "/Script/Voyage.VoyageVehiclePawn"
local BOAT_CLASS = "/Script/Voyage.VoyageBoatPawn"
local DRONE_CLASS = "/Script/Voyage.VoyageVehicleCameraDronePawn"
local PERSIST_CLASS = "/Script/Voyage.VoyagePersistentActorComponent"
local SCAN_EVERY = 5
-- Under main.lua's stream lane (0.04 s): at 0.05 a tick 48 ms after the
-- last send was skipped and the rate halved.
local SEND_EVERY = 0.04
local REST_SPEED = 5        -- cm/s
local REST_SECONDS = 2
-- The clock and the delay every stream of a sender shares.
local rt = require("rt")
-- A driver sends 20 times a second. Silent this long it has gone (crashed:
-- the host hears of that only after 20 s) and the seat is free again.
local SEAT_TIMEOUT = 3
-- A copy that has reached the owner's last place is not placed every frame;
-- it is put there again this often in case the actor was made anew.
local SETTLED_RECHECK = 2
local PHYSICS_RECHECK = 2

local log = require("log")
local net, localPC, now, boat
local vehicles = {}         -- key -> path
local owner = {}            -- key -> "me" | slot of the player who owns it
local sent = {}             -- key -> { t, l, still }
-- key -> { from = slot, buf = { {st, l, r} }, offset, settled }: the samples of
-- the owner (one sender, one clock); made anew when the owner changes.
local remote = {}
-- key -> address of the copy whose physics this game turned off. Per actor:
-- a copy made anew (streamed out and in) simulates again.
local physicsOff = {}
local physicsChecked = {}   -- key -> when the copy was last checked for simulating again
local lastScan = -100
local driving               -- key of the vehicle this player drives
-- key -> { id = slot, at = time }: the owner sits in it, by its last veh.
local peerDrives = {}
-- key -> address of the copy marked taken (IsPossessed, no interaction).
local taken = {}
-- slot -> time of that player's last veh saying it sits in a vehicle.
local seatedAt = {}
local leaveHooked = false
-- The sender's distance tiers (M.sendOwned) and the receivers' delay (M.frame).
local tiers = require("tiers")
local interp = require("interp")
local laneRun = 0           -- stream lane runs seen (sendOwned)
local watchers = {}         -- peers.watchers() of this run, reused

-- Is a vehicle at l within the first tier of this player (interp.lua)?
local function nearMe(l)
    return M.peers and M.peers.selfDist2 and tiers.near(M.peers.selfDist2(l.X, l.Y, l.Z)) or false
end

local function pathOf(obj)
    return obj:GetFullName():match("%S+%s+(%S+)")
end

local function keyOf(a)
    local pc = a:GetComponentByClass(StaticFindObject(PERSIST_CLASS))
    local id = pc and pc:IsValid() and pc.PersistentUniqueId
    if id and id ~= 0 then return "v" .. tostring(id) end
end

local function isA(a, className)
    local cls = StaticFindObject(className)
    return cls ~= nil and cls:IsValid() and a:IsA(cls)
end

local function scan()
    lastScan = now()
    local fresh = {}
    local boatCls, droneCls = StaticFindObject(BOAT_CLASS), StaticFindObject(DRONE_CLASS)
    local ok, found = pcall(FindObjects, 0, "VoyageVehiclePawn", "", 0, 0x10, false)
    for _, a in ipairs((ok and found) or {}) do
        pcall(function()
            if not a:IsValid() then return end
            local p = pathOf(a)
            if p:find("Default__", 1, true) or p:find("_GEN_VARIABLE", 1, true) then return end
            if boatCls and boatCls:IsValid() and a:IsA(boatCls) then return end
            if droneCls and droneCls:IsValid() and a:IsA(droneCls) then return end
            local key = keyOf(a)
            if key then
                if not vehicles[key] then log.debug("vehicle: %s (%s)", key, a:GetClass():GetFName():ToString()) end
                fresh[key] = p
            end
        end)
    end
    vehicles = fresh
end

-- The actor found by a vehicle's path, kept (P19): a StaticFindObject per
-- followed vehicle per frame. Checked with IsValid on each use and looked up
-- by path again every HANDLE_RECHECK s, when not valid, and when the path
-- changed (the list is rebuilt).
local HANDLE_RECHECK = 1
local handles = {}          -- key -> { path, a, at }

local function actorOf(key)
    local p = vehicles[key]
    if not p then return nil end
    local h = handles[key]
    if h and h.path == p and now() - h.at < HANDLE_RECHECK and h.a:IsValid() then return h.a end
    local a = StaticFindObject(p)
    if a and a:IsValid() then
        if not h then
            h = {}
            handles[key] = h
        end
        h.path, h.a, h.at = p, a, now()
        return a
    end
    handles[key] = nil
end

local function setPhysics(key, a, on)
    local root = a.RootComponent
    if not (root and root:IsValid()) then return end
    if on then
        if physicsOff[key] then
            pcall(function() root:SetSimulatePhysics(true) end)
            pcall(function() root:WakeAllRigidBodies() end)
            physicsOff[key] = nil
        end
        return
    end
    local addr = a:GetAddress()
    local t = now()
    if physicsOff[key] ~= addr then
        local okS, sim = pcall(function() return root:IsSimulatingPhysics(FName("None")) end)
        if okS and sim then pcall(function() root:SetSimulatePhysics(false) end) end
        physicsOff[key], physicsChecked[key] = addr, t
    elseif t - (physicsChecked[key] or 0) >= PHYSICS_RECHECK then
        -- Simulating again although this game follows the owner: the copy
        -- would fall away from where it is placed every frame.
        physicsChecked[key] = t
        local okS, sim = pcall(function() return root:IsSimulatingPhysics(FName("None")) end)
        if okS and sim then pcall(function() root:SetSimulatePhysics(false) end) end
    end
end

-- One pilot: the copy of a vehicle another player sits in is marked taken
-- here, so this player cannot get into the same seat (user 2026-12-01).
-- IsPossessed alone did not stop the second player (user 2026-12-01): the
-- copy's own interaction (enter) is switched off as well.
-- Remembered per actor: the first line of a ride may come before the vehicle
-- is known here, and a copy made anew has to be marked again.
local function markTaken(key, a, drives, who)
    if drives then
        local addr = a:GetAddress()
        if taken[key] == addr then return end
        taken[key] = addr
    else
        if not taken[key] then return end
        taken[key] = nil
    end
    pcall(function() a.IsPossessed = drives end)
    local okI, errI = pcall(function() a.InteractiveObject:SetInteractiveState(not drives) end)
    log("vehicle %s: player %s %s, copy occupied %s, entry %s", key, tostring(who), drives and "gets in" or "got out", tostring(a.IsPossessed),
        okI and (drives and "off" or "on") or tostring(errI))
end

local function f1(v) return string.format("%.1f", v or 0) end

local function send(key, a)
    local l, r = a:K2_GetActorLocation(), a:K2_GetActorRotation()
    local t = now()
    local s = sent[key]
    if s and t - s.t < SEND_EVERY then return end
    local still = 0
    if s then
        local d = math.sqrt((l.X - s.l.X) ^ 2 + (l.Y - s.l.Y) ^ 2 + (l.Z - s.l.Z) ^ 2)
        if d / math.max(t - s.t, 0.001) < REST_SPEED then still = s.still + (t - s.t) end
    end
    local drv = driving == key and "1" or "0"
    sent[key] = { t = t, l = { X = l.X, Y = l.Y, Z = l.Z }, still = still, drv = drv }
    M.lines = M.lines + 1
    -- veh goes unreliable, and the copies have no physics of their own: the
    -- line after which nothing more is sent (the vehicle has come to rest,
    -- M.tick) and the first one after the driver got out go reliably, or a
    -- lost or congested end left a copy frozen in an in-between pose.
    local ends = (still >= REST_SECONDS and (not s or s.still < REST_SECONDS)) or (s and s.drv == "1" and drv == "0")
    local fn = ends and net.sendSure or net.send
    fn("veh", key, f1(l.X), f1(l.Y), f1(l.Z), f1(RotP(r)), f1(r.Yaw), f1(r.Roll), drv,
        string.format("%.3f", t))
end

-- Condition: the gyro was "all broken" in one game only (user 2026-12-01). A vehicle's
-- condition is its module's durability. The owner (driver) sends every change (repairs
-- by the other player reach the owner through repair.lua); the other game repairs up
-- with Repair or, lower, takes ApplyDamage (bench 2026-12-02: 10 damage took 20 off the
-- gyro) and repairs any overshoot. The game then cuts the gyro's petrol to 0.8 per
-- durability, as it did in the driver's game.
local DUR_EVERY, DUR_STEP = 1, 0.5
local durSeen, durSet, durAt = {}, {}, -100

local function moduleOf(a)
    local m = a:GetComponentByClass(StaticFindObject("/Script/Voyage.VoyageModuleComponent"))
    if m and m:IsValid() then return m end
end

local function sendDurability()
    if now() - durAt < DUR_EVERY then return end
    durAt = now()
    for key in pairs(vehicles) do
        local a = actorOf(key)
        local m = a and moduleOf(a)
        if m then
            local d = m:GetDurability()
            local last = durSeen[key]
            durSeen[key] = d
            local echo = durSet[key] and math.abs(d - durSet[key]) < DUR_STEP
            if last and math.abs(d - last) >= DUR_STEP and not echo and owner[key] == "me" then
                durSet[key] = nil
                net.send("vdur", key, f1(d))
            end
        end
    end
end

local function setDurability(key, want)
    local a = actorOf(key)
    local m = a and moduleOf(a)
    if not (m and want) then return end
    local cur = m:GetDurability()
    if cur > want + DUR_STEP then
        StaticFindObject("/Script/Engine.Default__GameplayStatics"):ApplyDamage(a, cur - want, nil, nil, nil)
        cur = m:GetDurability()
    end
    if cur < want - DUR_STEP then m:Repair(want - cur) end
    durSet[key] = want
    durSeen[key] = m:GetDurability()
    log.debug("vehicle %s: condition %.1f from the other, here now %.1f", key, want, durSeen[key])
end

local function wrap(a) return (a + 180) % 360 - 180 end

local function lerp(a, b, k) return a + (b - a) * k end

-- Every frame: copies of vehicles another player owns.
function M.frame()
    local t = now()
    local frameT = boat and boat.frameNow and boat.frameNow() or t
    for key, rem in pairs(remote) do
        -- With several vehicles followed, one standing where its owner left
        -- it is not looked up and placed again every frame.
        if rem.settled and t - rem.settled >= SETTLED_RECHECK then rem.settled = nil end
        local a = not rem.settled and #rem.buf > 0 and owner[key] == rem.from and actorOf(key)
        local lag = a and rt.lag(rem.from, frameT)
        if lag then
            -- With everything else of that sender near this player, later for a
            -- thinned (far) vehicle.
            local show = frameT - lag - (interp.delay(rem.ip, t, nearMe(rem.buf[#rem.buf].l)) - rt.BASE)
            local p0, p1 = rem.buf[1], rem.buf[#rem.buf]
            for i = 1, #rem.buf - 1 do
                if rem.buf[i].st <= show and rem.buf[i + 1].st >= show then p0, p1 = rem.buf[i], rem.buf[i + 1] break end
            end
            local k = (p1.st > p0.st) and math.min(math.max((show - p0.st) / (p1.st - p0.st), 0), 1) or 1
            local loc = { X = lerp(p0.l.X, p1.l.X, k), Y = lerp(p0.l.Y, p1.l.Y, k), Z = lerp(p0.l.Z, p1.l.Z, k) }
            local rot = Rot(RotP(p0.r) + wrap(RotP(p1.r) - RotP(p0.r)) * k, p0.r.Yaw + wrap(p1.r.Yaw - p0.r.Yaw) * k, p0.r.Roll + wrap(p1.r.Roll - p0.r.Roll) * k)
            pcall(boat.moveActor, a, loc, rot)
            if show >= rem.buf[#rem.buf].st then rem.settled = t end
        end
    end
end

-- Does the player in this slot sit in a vehicle (a veh of its own with driving
-- set in the last second)? Without a slot: does anyone.
function M.peerSeated(id)
    local t = now()
    if id ~= nil then
        local at = seatedAt[tonumber(id) or id]
        return at ~= nil and t - at < 1
    end
    for _, at in pairs(seatedAt) do if t - at < 1 then return true end end
    return false
end

-- A player has gone. What it owned is nobody's again: each game lets its
-- copy's physics run as for a vehicle never driven, and the host takes it over
-- and sends where it comes to rest, so all end with it in the same place.
-- (Before this, the copies of a driver who left stayed taken, without
-- interaction and without physics until the world was left.)
local function playerLeft(slot)
    seatedAt[slot] = nil
    for key, who in pairs(owner) do
        if who == slot then
            local a = actorOf(key)
            if a then
                markTaken(key, a, false, slot)
                setPhysics(key, a, true)
            end
            taken[key], physicsOff[key], peerDrives[key], remote[key], sent[key] = nil, nil, nil, nil, nil
            if net.isHost() and a then
                owner[key] = "me"
                log.debug("vehicle %s: player %d has left, host takes over", key, slot)
            else
                owner[key] = nil
                log.debug("vehicle %s: player %d has left, no owner", key, slot)
            end
        end
    end
end

function M.init(netModule, logFn, localPCFn, nowFn, boatModule)
    net, log, localPC, now, boat = netModule, log.of(logFn), localPCFn, nowFn, boatModule
    -- init runs again for every session; the listener is added once.
    if not leaveHooked and M.peers then
        leaveHooked = true
        M.peers.onLeave(playerLeft)
    end
end

function M.reset()
    vehicles, owner, sent, remote, physicsOff, lastScan, driving, peerDrives = {}, {}, {}, {}, {}, -100, nil, {}
    physicsChecked, taken, seatedAt = {}, {}, {}
    durSeen, durSet, durAt = {}, {}, -100
    handles = {}
    laneRun, watchers = 0, {}
end

-- veh lines sent (main.lua's 5 s diagnosis reads and clears it).
M.lines = 0

-- The stream (P13), from main.lua's stream lane every tick instead of on
-- this module's turn in the world rotation: owned vehicles, the one driven
-- and those still moving. Ownership and driving are kept by M.tick.
-- Distance tiers (tiers.lua): an owned vehicle nobody drives that is still
-- moving (coasting, falling, pushed) and far from every other player goes on
-- fewer lane runs; where it is comes from the line last sent (no game call
-- when skipped). Never thinned: the driven one, the first line, a driver
-- change, and the reliable rest line (send decides that by the time since the
-- last line, so it still comes once the vehicle has been still REST_SECONDS).
-- Without the player registry (offline tests) nothing is thinned.
M.thinned = 0               -- veh steps skipped by the tiers (main.lua's diagnosis)

local function onThisRun(key, s, ws)
    if not ws or not s or key == driving then return true end
    local every = tiers.every(M.peers.minDist2(ws, s.l.X, s.l.Y, s.l.Z))
    if tiers.due(laneRun, key, every) then return true end
    M.thinned = M.thinned + 1
    return false
end

function M.sendOwned()
    laneRun = laneRun + 1
    local ws = M.peers and M.peers.watchers and M.peers.watchers(watchers) or nil
    for key, who in pairs(owner) do
        if who == "me" then
            local s = sent[key]
            local drv = key == driving and "1" or "0"
            -- A driver change goes out too: a player who parked (at
            -- rest) and got out sent no line at all, and the copies
            -- stayed taken until SEAT_TIMEOUT.
            local wants = key == driving or not s or s.still < REST_SECONDS or s.drv ~= drv
            -- A driver change is an end line: never thinned.
            if wants and (s and s.drv ~= drv or onThisRun(key, s, ws)) then
                local a = actorOf(key)
                if a then
                    -- Folded (faults.lua): a line failing every tick left the
                    -- others' copy standing and no line in the log (audit #70).
                    local okS, errS = pcall(send, key, a)
                    if not okS then require("faults").fold("vehicle-send", "vehicle send error", errS) end
                end
            end
        end
    end
end

function M.tick()
    if now() - lastScan >= SCAN_EVERY then scan() end
    local pawn = localPC().Pawn
    local mine
    if pawn and pawn:IsValid() then
        -- The boat and the camera drone are vehicle pawns too, and are not
        -- this module's (scan leaves them out): at the helm or flying the
        -- drone a veh went out for them, and the puppet sat as in a vehicle.
        if isA(pawn, VEHICLE_CLASS) and not isA(pawn, BOAT_CLASS) and not isA(pawn, DRONE_CLASS) then mine = keyOf(pawn) end
        if mine and not vehicles[mine] then vehicles[mine] = pathOf(pawn) end
    end
    local t = now()
    if mine ~= driving then
        log("vehicle: %s", mine and ("I drive " .. mine) or ("left " .. tostring(driving)))
        local d = mine and peerDrives[mine]
        if d and t - d.at < 2 then log.warn("vehicle %s: I got stuck, player %d is sitting in it", mine, d.id) end
        -- Left a vehicle whose copy was marked taken when this player got in
        -- anyway: no line of the other pilot is taken while this game owns
        -- it without driving, so the mark is lifted here. If the other still
        -- sits in it, its next line takes the vehicle and marks it again.
        if driving and taken[driving] then
            local a = actorOf(driving)
            if a then markTaken(driving, a, false, "?") else taken[driving] = nil end
        end
        driving = mine
    end
    if mine and owner[mine] ~= "me" then
        owner[mine] = "me"
        remote[mine], peerDrives[mine] = nil, nil
        local a = actorOf(mine)
        if a then setPhysics(mine, a, true) end
        log.debug("vehicle %s: I am driving, I own it", mine)
    end
    local okD, errD = pcall(sendDurability)
    if not okD then log.error("vehicle condition: %s", tostring(errD)) end
    -- A driver that fell silent without leaving its seat (its game crashed or
    -- hangs): the seat is given free. Its next line, if it comes, takes it again.
    for key, d in pairs(peerDrives) do
        if t - d.at > SEAT_TIMEOUT then
            peerDrives[key] = nil
            local a = actorOf(key)
            if a then markTaken(key, a, false, d.id) else taken[key] = nil end
            log("vehicle %s: player %d has been silent for %d s, seat free", key, d.id, SEAT_TIMEOUT)
        end
    end
end

-- Whose lines for a vehicle this game follows. The same rule in every game,
-- so all follow the same player:
--   the owner's own lines always;
--   nobody owns it: whoever sends;
--   this game owns it without driving: only a player who sits in it takes it
--     (a late line of the one who drove before would leave it with nobody);
--   another player owns it: one who sits in it takes it, unless the owner
--     sits in it too and has the lower slot (two got in at the same moment:
--     the lower slot is the pilot everywhere); one who does not sit in it
--     only if the owner is no longer in the session.
local function accepts(key, from, drives, t)
    local cur = owner[key]
    if cur == from or cur == nil then return true end
    if cur == "me" then return drives end
    if drives then
        local d = peerDrives[key]
        local curDrives = d ~= nil and d.id == cur and t - d.at < 1
        return not curDrives or from < cur
    end
    return M.peers ~= nil and M.peers.find(cur) == nil
end

function M.handle(msg)
    if msg[1] == "vdur" then
        local ok, err = pcall(setDurability, msg[3], tonumber(msg[4]))
        if not ok then log.error("vehicle condition: %s", tostring(err)) end
        return true
    end
    if msg[1] ~= "veh" then return false end
    local from = msg.from
    if not from then return true end
    -- A late line of a player who has left (a joining game handles what came
    -- while it loaded only afterwards) must not make it the owner, nor count
    -- it as seated: no leave would come to release the vehicle again.
    if M.peers and not M.peers.find(from) then return true end
    local key = msg[3]
    if not key or key == "" then return true end
    local drives = msg[10] == "1"
    local t = now()
    -- About the sender's own body, whoever owns the vehicle.
    if drives then seatedAt[from] = t end
    -- The driver keeps it. Two players who sat down in the same vehicle at the
    -- same moment both go on driving their own; the others follow the lower slot.
    if key == driving then return true end
    local l = { X = tonumber(msg[4]), Y = tonumber(msg[5]), Z = tonumber(msg[6]) }
    local r = Rot(tonumber(msg[7]) or 0, tonumber(msg[8]) or 0, tonumber(msg[9]) or 0)
    if not (l.X and l.Y and l.Z) then return true end
    if not accepts(key, from, drives, t) then return true end
    if owner[key] ~= from then
        owner[key] = from
        -- Another sender, another clock: its samples start a new buffer.
        sent[key], remote[key], peerDrives[key] = nil, nil, nil
        log.debug("vehicle %s: player %d %s and owns it", key, from, drives and "driving" or "flyttar")
    end
    local a = actorOf(key)
    if a then
        setPhysics(key, a, false)
        markTaken(key, a, drives, from)
    end
    if drives then
        local d = peerDrives[key]
        if d then d.id, d.at = from, t else peerDrives[key] = { id = from, at = t } end
    else
        peerDrives[key] = nil
    end
    local st = tonumber(msg[11]) or t
    local rem = remote[key]
    if not rem then
        rem = { from = from, buf = {}, ip = interp.new(rt.BASE) }
        remote[key] = rem
    end
    local n = #rem.buf
    if not rt.newer(rem, msg) then return true end
    rem.seq, rem.run = msg.seq, msg.run
    rt.heard(from, st, msg.at or t)
    if n > 0 and st <= rem.buf[n].st then
        -- A newer line with an older stamp: that clock was set back.
        n = 0
        interp.reset(rem.ip)
    end
    rt.keep(rem.buf, { st = st, l = l, r = r }, 20)
    -- The gap counts for the delay only inside a run of motion (interp.lua):
    -- the lines of a vehicle coming to rest (REST_SECONDS) are no stream rate.
    -- Near this player the base delay. Tenth degrees on the wire:
    -- half a tenth as the bound, 0.3 - 0.2 is 0.0999... in floating point.
    local p = n > 0 and rem.buf[#rem.buf - 1]
    interp.note(rem.ip, st, p and (math.abs(p.l.X - l.X) >= 1 or math.abs(p.l.Y - l.Y) >= 1 or math.abs(p.l.Z - l.Z) >= 1
        or math.abs(wrap(p.r.Yaw - r.Yaw)) >= 0.05 or math.abs(wrap(RotP(p.r) - RotP(r))) >= 0.05
        or math.abs(wrap(p.r.Roll - r.Roll)) >= 0.05) or false, nearMe(l))
    rem.settled = nil
    return true
end

return M
