-- Loot floating in the water (crates, tyres, trash: dynamic mesh actors showing
-- a DA_ItemLoot item) is spawned at random by BP_OceanTrashArea in each game.
-- The host owns it: the guest's areas are stopped (MaxToSpawnActive 0) and
-- loot the guest spawns anyway is removed; new loot in the host's game is sent
-- as a drop, which the guest recreates and links by id like any dropped item.
-- Loot from the shared save has the same save id in both games.
-- With several guests nothing changes: only the host sends from here (world
-- loot as a drop, the sacks' places), to every guest, and each guest removes
-- what its own game spawns. A guest that joins later has the loot made before
-- that in the save it is sent, so nothing is sent again for it.
--
-- Since 2026-11-16 the same goes for every loose item the game makes on its
-- own away from the players: an egg sack or crate bursting, a recycler on
-- land. Each game burst its own and the loot was there twice, appearing out
-- of nowhere in the other game. The host's is sent; the guest's is removed.
local M = {}

local PERSIST_CLASS = "/Script/Voyage.VoyagePersistentActorComponent"
local SCAN_SECONDS = 2
local LOAD_GRACE = 60          -- loot already there or streaming in counts as the save's
local OWN_DROP_RADIUS = 500    -- drops.lua handles what a player drops
local GUEST_GRACE = 5          -- a copy of the host's loot gets linked within this

local log = require("log")
local native = require("native")
local net, localPC, now, props, isHost
local worldSince, lastScan, lastAreas = nil, -100, -100
local part = require("parts").new("ocean")   -- time per part of the tick
local known = {}               -- save id -> true: loot seen before
local suspects = {}            -- guest: save id -> first seen
local stoppedAreas = {}

-- Night water egg sacks rise from the deep on their own buoyancy. The guest's
-- copies lost it and fell kilometres under the sea while the host's floated up
-- (bench 2026-12-01), so 2an saw almost none. The host sends the place of the
-- sacks it sent once a second; the guest's copy has no physics and follows.
local SACK_SECONDS, SACK_MOVE = 1, 20
local sentSacks = {}           -- host: wire id -> { path, h = DLL handle or nil }
local sackSent = {}            -- host: wire id -> last place sent
local sackFollow = {}          -- guest: wire id -> { comp, from, to, t0, span }
-- The sack's root is a hold: it bursts or is taken between ocean turns.
local followEntry = require("native").heldFields("comp")
local lastSacks = -100

local function f1(v) return string.format("%.1f", v or 0) end

-- Every loose item in the world is gone through: the class is looked up once
-- per scan, not per item (scans took up to 107 ms in new areas, 2026-11-21).
-- FindObjects takes 2 ms for 1700 items, the calls on each item 27 ms, every
-- 2 s a stall (2026-11-24). What an item is, is kept by address and looked at
-- again after 20-40 s, spread so the items do not all come due at once; an
-- item without loot yet is looked at again soon.
local itemCache = {}           -- address -> { untilT, id, item, sack } or { untilT, none = true }
-- The actor and its item are holds (native.heldFields): kept 20-40 s, the
-- item is handed on to the callers, and an address taken by a new actor
-- meanwhile must not get the old one's id (the old hold answers nil).
local itemEntry = native.heldFields("a", "item")
local RECHECK, RECHECK_SPREAD, RECHECK_EMPTY = 20, 20, 4
-- After loading every item is new: 1900 checks a scan took 20-38 ms for the
-- first minute. The rest wait for the next scans.
local MAX_CHECKS = 300

local function loot()
    local c0 = os.clock()
    local ok, found = pcall(native.all, "VoyageDynamicMeshActor", 0x10)
    local c1, checked = os.clock(), 0
    local list = {}
    local persistCls = StaticFindObject(PERSIST_CLASS)
    if not (persistCls and persistCls:IsValid()) then return list end
    local t, cache = now(), {}
    for _, a in ipairs((ok and found) or {}) do
        pcall(function()
            local addr = a:GetAddress()
            local c = itemCache[addr]
            if c and not c.none and not (c.a and c.item) then c = nil end
            -- Over the cap an expired entry is used once more; a new one waits.
            if not (c and c.untilT > t) and checked >= MAX_CHECKS then
                if not c then return end
            elseif not (c and c.untilT > t) then
                checked = checked + 1
                c = { untilT = t + RECHECK_EMPTY * (1 + math.random()), none = true }
                if a:IsValid() then
                    local it = a.CurrentVisualizeItem
                    local pc = it and it:IsValid() and a:GetComponentByClass(persistCls)
                    local id = pc and pc:IsValid() and pc.PersistentUniqueId
                    if id and id ~= 0 then
                        -- From the save or made this session (upstream 0.2.54): an
                        -- item the save has stored carries the zone it was stored in,
                        -- one made this session has none (LastStoredZoneId None). One
                        -- placed in the level (_UAID_) is part of the map in every game.
                        local okZ, zone = pcall(function() return pc.LastStoredZoneId:ToString() end)
                        local placed = a:GetFName():ToString():find("_UAID_", 1, true) ~= nil
                        c = itemEntry { untilT = t + RECHECK + math.random() * RECHECK_SPREAD, id = tostring(id), item = it, a = a,
                            sack = a:GetClass():GetFName():ToString():find("Eggsack", 1, true) ~= nil,
                            saved = placed or (okZ and zone ~= "None" and zone ~= "") }
                    end
                end
            end
            cache[addr] = c
            if not c.none then list[#list + 1] = { actor = a, id = c.id, item = c.item, sack = c.sack, saved = c.saved } end
        end)
    end
    itemCache = cache
    local c2 = os.clock()
    if (c2 - c0) * 1000 > 15 then
        log.debug("ocean: pass %.0f ms (search %.0f, %d of %d checked, memory %.0f MB)", (c2 - c0) * 1000, (c1 - c0) * 1000,
            checked, #((ok and found) or {}), collectgarbage("count") / 1024)
    end
    return list
end

local function nearOwnPawn(a)
    local ok, near = pcall(function()
        local p, l = localPC().Pawn:K2_GetActorLocation(), a:K2_GetActorLocation()
        return (p.X - l.X) ^ 2 + (p.Y - l.Y) ^ 2 + (p.Z - l.Z) ^ 2 < OWN_DROP_RADIUS ^ 2
    end)
    return ok and near
end

-- A copy made for another player's drop is linked to that player's id.
local function isLinked(id) return props.isCopy(id) end

local function stopAreas()
    local ok, found = pcall(native.all, "VoyageOceanTrashArea", 0x10)
    for _, a in ipairs((ok and found) or {}) do
        pcall(function()
            if a:IsValid() and a.MaxToSpawnActive ~= 0 then
                local name = a:GetFName():ToString()
                if not stoppedAreas[name] then log.debug("ocean: stopping own debris area %s (max %d)", name, a.MaxToSpawnActive) end
                -- Its own number, for a guest alone far from the host (alone.lua).
                stoppedAreas[name] = stoppedAreas[name] or a.MaxToSpawnActive
                a.MaxToSpawnActive = 0
            end
        end)
    end
end

-- A game that comes to lead a zone (zone.lua): its stopped areas spawn again.
local function resumeAreas()
    local ok, found = pcall(native.all, "VoyageOceanTrashArea", 0x10)
    for _, a in ipairs((ok and found) or {}) do
        pcall(function()
            local name = a:GetFName():ToString()
            local max = stoppedAreas[name]
            if a:IsValid() and type(max) == "number" and a.MaxToSpawnActive == 0 then
                a.MaxToSpawnActive = max
                stoppedAreas[name] = nil
                log.debug("sea: starting own trash area %s again (max %d)", name, max)
            end
        end)
    end
end

-- A copy of the guest's drop shows up a moment before drops.lua links it; sent
-- as new loot in that moment, the guest's grinder scraps came back to it and
-- lay there (2026-11-24). New loot is sent once it has stayed unlinked a while.
local HOST_GRACE = 4

-- Loot in another zone is that zone's leader's to send: the host's game
-- also loads the world around a far leader, and sent what it found there as
-- new (user 2026-12-08).
local function ownsHere(actor)
    local z = package.loaded.zone
    if not (z and z.ownsAt) then return true end
    local ok, mine = pcall(function() return z.ownsAt(actor:K2_GetActorLocation()) end)
    return not ok or mine
end

-- A leader stops the areas that lie in another zone and lets them go again
-- once they are its own.
local function zoneAreas()
    local ok, found = pcall(native.all, "VoyageOceanTrashArea", 0x10)
    for _, a in ipairs((ok and found) or {}) do
        pcall(function()
            if not a:IsValid() then return end
            local name = a:GetFName():ToString()
            if not ownsHere(a) then
                if a.MaxToSpawnActive ~= 0 then
                    stoppedAreas[name] = stoppedAreas[name] or a.MaxToSpawnActive
                    a.MaxToSpawnActive = 0
                    log.debug("ocean: trash area %s lies in another zone, stopped", name)
                end
            elseif type(stoppedAreas[name]) == "number" and a.MaxToSpawnActive == 0 then
                a.MaxToSpawnActive = stoppedAreas[name]
                stoppedAreas[name] = nil
                log.debug("sea: starting own trash area %s again (max %d)", name, a.MaxToSpawnActive)
            end
        end)
    end
end

-- Loot from the save streams in whenever a player comes near (world
-- partition), long after the load grace: it was sent as new (792 items on
-- arriving at one place, upstream bench 2026-12-11), and the others, which
-- streamed in the same items from the same save, got copies on top and
-- removed their own. What the save has stored (x.saved) is never new.
local function hostScan(baseline)
    local sent = 0
    for _, x in ipairs(loot()) do
        if x.saved and not known[x.id] then known[x.id] = true suspects[x.id] = nil end
        if not known[x.id] and not baseline and not isLinked(x.id) and not props.sentDrops[x.id] then
            suspects[x.id] = suspects[x.id] or now()
        end
        if not known[x.id] and (baseline or isLinked(x.id) or props.sentDrops[x.id] or now() - suspects[x.id] >= HOST_GRACE) then
            known[x.id] = true
            suspects[x.id] = nil
            if not baseline and not isLinked(x.id) and not props.sentDrops[x.id] and not nearOwnPawn(x.actor) and ownsHere(x.actor) then
                local l, r = x.actor:K2_GetActorLocation(), x.actor:K2_GetActorRotation()
                props.markOwn(x.id)
                if props.worldIds then props.worldIds[x.id] = true end
                if x.sack then
                    sentSacks[props.wire(x.id)] = { path = x.actor:GetFullName():match("%S+%s+(%S+)"), h = native.keep(x.actor) }
                end
                net.send("drop", props.wire(x.id), x.item:GetFullName():match("%S+%s+(%S+)"), f1(l.X), f1(l.Y), f1(l.Z),
                    f1(RotP(r)), f1(r.Yaw), f1(r.Roll), 1, "w")
                sent = sent + 1
                if log.debugOn then log.debug("world: new item %s (id %s) sent", x.item:GetFName():ToString(), x.id) end
            end
        end
    end
    return sent
end

-- Egg sacks: both games hand out the same new save ids, so a guest's own sack
-- could carry the id of a host's sack elsewhere and was kept as the host's
-- (2026-11-17). Here only sacks from the save and the mod's copies stay.
local sackPaths = {}           -- guest: path -> true for sacks present at load

-- Errors in the sack paths are folded (faults.lua): thrown away, a sack that
-- never followed left nothing in the log (audit #70).
local function sackFault(key, err) require("faults").fold(key, "egg sack error", err) end

local function guestSacks(baseline, items)
    for _, x in ipairs(items) do
        local okG, errG = pcall(function()
            if not x.sack then return end
            local path = x.actor:GetFullName():match("%S+%s+(%S+)")
            if baseline or x.saved then sackPaths[path] = true return end
            if sackPaths[path] or props.claimedPaths[path] then return end
            suspects[path] = suspects[path] or now()
            if now() - suspects[path] > GUEST_GRACE then
                suspects[path] = nil
                sackPaths[path] = true
                -- Removed here: the scan below goes through the same list.
                known[x.id] = true
                props.suppressGone(x.id)
                log.debug("world: own egg sac (id %s) is not the host's, removed", x.id)
                require("persist").destroy(x.actor)
            end
        end)
        if not okG then sackFault("egg-sack-guest", errG) end
    end
end

local function guestScan(baseline)
    local items = loot()
    local okG, errG = pcall(guestSacks, baseline, items)
    if not okG then sackFault("egg-sack-guest", errG) end
    for _, x in ipairs(items) do
        if not known[x.id] then
            if baseline or x.saved or isLinked(x.id) or props.sentDrops[x.id] or nearOwnPawn(x.actor) then
                known[x.id] = true
            else
                suspects[x.id] = suspects[x.id] or now()
                if now() - suspects[x.id] > GUEST_GRACE then
                    known[x.id] = true
                    suspects[x.id] = nil
                    props.suppressGone(x.id)
                    if log.debugOn then log.debug("world: own item %s (id %s) does not exist on host, removed", x.item:GetFName():ToString(), x.id) end
                    pcall(function() require("persist").destroy(x.actor) end)
                end
            end
        end
    end
end

local function sendSacks()
    if now() - lastSacks < SACK_SECONDS then return end
    lastSacks = now()
    local parts = {}
    for id, e in pairs(sentSacks) do
        -- By handle: a sack gone with its area was looked up by path once
        -- more, 25 ms for a path not found, 200 times an evening (2026-12-14).
        local a
        if e.h then a = native.get(e.h) else a = StaticFindObject(e.path) end
        if not (a and a:IsValid()) then
            native.release(e.h)
            sentSacks[id], sackSent[id] = nil, nil
        else
            local l = a:K2_GetActorLocation()
            local was = sackSent[id]
            if not was or (l.X - was.X) ^ 2 + (l.Y - was.Y) ^ 2 + (l.Z - was.Z) ^ 2 > SACK_MOVE ^ 2 then
                sackSent[id] = { X = l.X, Y = l.Y, Z = l.Z }
                parts[#parts + 1] = string.format("%s:%s:%s:%s", id, f1(l.X), f1(l.Y), f1(l.Z))
            end
        end
    end
    if #parts > 0 then net.send("sackp", table.concat(parts, ";")) end
end

local function receiveSacks(msg)
    for id, x, y, z in (msg[3] or ""):gmatch("([^:;]+):([%d%.%-]+):([%d%.%-]+):([%d%.%-]+)") do
        local okR, errR = pcall(function()
            local to = { X = tonumber(x), Y = tonumber(y), Z = tonumber(z) }
            local f = sackFollow[id]
            if not (f and f.comp) then
                local pc = props.findById(id)
                local owner = pc and pc:GetOwner()
                local root = owner and owner:IsValid() and owner.RootComponent
                if not (root and root:IsValid()) then return end
                root:SetSimulatePhysics(false)
                root:K2_SetWorldLocation(to, false, {}, true)
                sackFollow[id] = followEntry({ comp = root, from = to, to = to, t0 = now(), span = SACK_SECONDS })
                log.debug("egg sac %s follows host", id)
                return
            end
            local t = now()
            local k = math.min(1, (t - f.t0) / f.span)
            f.from = { X = f.from.X + (f.to.X - f.from.X) * k, Y = f.from.Y + (f.to.Y - f.from.Y) * k, Z = f.from.Z + (f.to.Z - f.from.Z) * k }
            f.to, f.t0 = to, t
        end)
        if not okR then sackFault("egg-sack", errR) end
    end
end

local function followSacks()
    local t = now()
    for id, f in pairs(sackFollow) do
        local ok = pcall(function()
            local c = f.comp
            if not c then sackFollow[id] = nil return end
            local k = math.min(1, (t - f.t0) / f.span)
            c:K2_SetWorldLocation({ X = f.from.X + (f.to.X - f.from.X) * k, Y = f.from.Y + (f.to.Y - f.from.Y) * k,
                Z = f.from.Z + (f.to.Z - f.from.Z) * k }, false, {}, true)
        end)
        if not ok then sackFollow[id] = nil end
    end
end

-- The host's word only: a guest also gets what other guests send.
function M.handle(msg)
    if msg[1] ~= "sackp" then return false end
    local z = package.loaded.zone
    if not isHost and msg.from == (z and z.leader() or net.HOST) then
        local okR, errR = pcall(receiveSacks, msg)
        if not okR then sackFault("egg-sack", errR) end
    end
    return true
end

function M.init(netModule, logFn, localPCFn, nowFn, propsModule, host)
    net, log, localPC, now, props, isHost = netModule, log.of(logFn), localPCFn, nowFn, propsModule, host
end

-- zone.lua: this game leads its zone (sends the loot made here, as the
-- host) or follows another game. A game that comes to lead lets its areas
-- spawn again. Then everything starts over as in a new world: what lies
-- about now counts as there already (LOAD_GRACE).
function M.setRole(leader)
    if leader == isHost then return end
    if leader then pcall(resumeAreas) end
    isHost = leader
    M.reset()
    if leader then log("ocean: leading the zone, own loot") else log("ocean: following another player") end
end

function M.reset()
    worldSince, lastScan, lastAreas, known, suspects, stoppedAreas, sackPaths, itemCache = nil, -100, -100, {}, {}, {}, {}, {}
    for _, e in pairs(sentSacks) do native.release(e.h) end
    sentSacks, sackSent, sackFollow, lastSacks = {}, {}, {}, -100
end

function M.tick()
    part.log()
    worldSince = worldSince or now()
    if isHost then
        local okS, errS = pcall(sendSacks)
        if not okS then sackFault("egg-sack-send", errS) end
    else
        followSacks()
    end
    -- The areas and the loot, each a walk of its own every SCAN_SECONDS, never in
    -- the same tick: together they were the host's most frequent long ones.
    if now() - lastAreas >= SCAN_SECONDS then
        lastAreas = now()
        local okA, errA = part("areas", isHost and zoneAreas or stopAreas)
        if not okA then require("faults").fold("sea-areas", "sea error", errA) end
        return
    end
    if now() - lastScan < SCAN_SECONDS then return end
    lastScan = now()
    local baseline = now() - worldSince < LOAD_GRACE
    local okL, errL = part("items", function() if isHost then hostScan(baseline) else guestScan(baseline) end end)
    if not okL then error(errL, 0) end
end

return M
