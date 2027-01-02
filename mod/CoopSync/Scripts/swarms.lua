-- Swarm creatures (crawling robots, slime, hatchlings, night swarms):
-- particles inside the world's BP_SwarmHandler_C, not actors, so npc.lua never
-- saw them and each game had its own (tested 2026-11-17: killing one left it
-- alive for the other).
-- The host owns them like the floating loot: every half second it lists the
-- particles around both players and sends new ones (swn: template, place,
-- speed, rotation, sleeping) and gone ones (swd). The guest makes a copy of
-- each. The guest's spawners are stopped, so a new particle of its own was
-- caused by the guest (a squid hatching when touched): it goes to the host
-- (swg), which makes the real one and answers with its key (swa).
-- A copy the guest killed is sent back (swk) and the host kills its own. The
-- guest's kills are read from the handler's OnParticleDeath_Event: a copy whose
-- Instigator is this player's controller. Until 2026-11-21 every copy near the
-- guest that vanished while KillCounters rose was taken for a kill; the counter
-- rises 0.2 for any death (night swarm dying by itself too), and the host's
-- creatures died in batches with no hit: monsters "died of one hit" from 2an.
-- The particles move by themselves in each game and cannot be moved from
-- Lua, and the guest's copies died or wandered off on their own (night
-- swarm: 90 at the host, 27 at the guest). So the host's simulation decides:
-- it sends where its particles are twice a second (swp) and the guest kills a
-- copy that is more than DRIFT off, or makes it again when it is missing.
-- KillParticle from the mod drops no loot.
-- SpawnParticle only works for a template the handler has registered (the
-- game does it when something spawns that kind); until then a copy waits.
--
-- Up to eight players: the host lists the particles around every player and
-- every guest gets them all (swn, swd, swp go to everyone). A guest makes a
-- copy only of what lies within its own spheres, which are around every
-- player too; the rest it remembers and makes when it comes within reach.
-- What a guest asks of the host (swg, swk, swe) goes to the host alone, and
-- the answer to a swg (swa) to the guest that asked: the key in it is that
-- guest's own and means another particle in every other game.
local M = {}
-- Host: keys sent asleep (slime on a ceiling). The guests got the sleeping
-- flag only with swn, so a copy stayed asleep there for good after the
-- host's woke, and never went for the guest (players' report 2026-12-10).
-- Once awake such a key's swp entry carries ",w"; the guest makes its copy
-- again awake. An older guest's pattern reads past it.
M.slept = {}
-- The game that runs this game's swarms: the leader of its zone (zone.lua),
-- the host unless this player is far from it; and whether a player is in this
-- game's zone. Fields: the chunk is near Lua's limit of locals.
function M.boss()
    local z = package.loaded.zone
    return z and z.leader() or 1    -- net is a local further down: the host is slot 1
end
function M.mate(slot)
    local z = package.loaded.zone
    return not z or z.mate(slot)
end

local SCAN_SECONDS = 0.5
local RADIUS = 8000           -- host: sent around each player
local GUEST_RADIUS = 9000     -- guest: copies looked for around each player
local BASELINE_SECONDS = 20   -- the guest's own particles at load are removed
local PENDING_SECONDS = 30    -- a copy waiting for its template gives up
-- A copy is made again only when far off, and not often: fast hatchlings
-- drifted 4 m in half a second, were remade all the time (flicker) and lost
-- their target each time (2026-11-17). Both games draw them to the nearest
-- player (the puppet has an attractor), so they mostly agree anyway.
local DRIFT = 1500            -- cm a copy may be off before it is made again
local REMAKE_GAP = 5          -- seconds between remakes of one copy
local POS_BATCH = 40
-- swp goes unreliable (coopnet session.STATE_KINDS) only up to its
-- UNRELIABLE_MAX of 1000 B; 40 far-out particles came to about 1.2 KB and the
-- line went reliable, held and resent like an event while the link was full.
local POS_BATCH_BYTES = 900
local POS_PER_SCAN = 100
-- A particle at the same place (whole cm) as in its last swp goes out again
-- only after POS_REFRESH s: one at rest was sent every scan all the same, 75 %
-- of the swp lines (2026-12-03). A guest's copy that drifted is still put
-- right within that (its remakes are REMAKE_GAP apart anyway).
local POS_REFRESH = 5
local CAUSED_RADIUS = 1000    -- a guest's own new particle this near it was its doing
-- Two guests near the same thing may each get a particle of their own for it,
-- and each sent as its doing became one more real creature at the host. The
-- host takes two of a kind SAME_RADIUS apart within SAME_SECONDS from two
-- guests as one. The guests do not sort it out among themselves: a guest
-- cannot know whether the other game has a particle for it at all, and one
-- held back here for a nearer guest that had none existed in no game.
local SAME_RADIUS, SAME_SECONDS = 500, 1.5
-- A copy is made only this near one of the players: inside the spheres the
-- guest's scan looks in (GUEST_RADIUS), with room for the players moving
-- until the next scan. A copy outside them lost its link at the next scan,
-- lived on unseen and was made again every REMAKE_GAP s.
local REACH = GUEST_RADIUS - 500
-- A guest that has just joined gets the particles already sent to the others,
-- this many a scan (reading a particle costs, see POS_PER_SCAN).
local SNAPSHOT_PER_SCAN = 60
-- A stopped spawner still refills when one of its creatures dies (not on
-- tick): the guest's refill counted as its doing, the host made a real one
-- each time, and robots kept coming at a nest for minutes (tested 2026-11-17).
-- A new particle this near a spawner is the spawner's, never forwarded.
local SPAWNER_RADIUS = 1500
-- Kinds that multiply by themselves: the guest's copies multiplied too, their
-- young went to the host as the guest's doing and came back as copies, and
-- the slime grew from 45 to 236 in minutes (2026-11-17). Never forwarded.
local function breeds(path) return path and path:find("Growth", 1, true) ~= nil end
-- The night swarm's spawner follows the player, so the guest's stopped one
-- refilled right around the guest, out of reach of the spawner-place check:
-- each refill went to the host as the guest's doing and became one more real
-- creature, without end (2026-11-18). Only the host's own spawner makes them.
local function hostOnly(path) return breeds(path) or (path and path:find("Night", 1, true) ~= nil) end

local log = require("log")
local native = require("native")
local net, localPC, now, isHost, puppetFn
local lastScan, startedAt = -100, nil
local known = {}              -- host: key -> true (sent to every guest, or adopted from one)
local joiners = {}            -- host: slot -> { key -> true }: a new guest and what it has been sent
local adopted = {}            -- host: the last particles made for guests { tpl, loc, t, key, from }
local eggHitAt = {}           -- host: sack path -> { t, from } of the last hit a guest sent
-- Sack path -> true once a full destroy from another game was done here. A
-- field: the chunk is near Lua's limit of 200 locals.
M.fullDone = {}
local copies = {}             -- guest: host key -> local key
local hostOf = {}             -- guest: local key -> host key
local pending = {}            -- guest: host key -> { tpl, loc, vel, rot, sleeping, t }
local sentOwn = {}            -- guest: local key -> time sent to the host
local myKills = {}            -- guest: host keys of copies this player killed, to send
local selfKilling = false     -- guest: the mod's own KillParticle is running
local deathHooked = false
local templates = {}          -- path -> template object (loaded)
local meta = {}               -- guest: host key -> particle as sent (to remake it)
local killedAt = {}           -- guest: host key -> time the guest killed it
local remadeAt = {}           -- guest: host key -> time its copy was last remade
local spawnersStopped = {}
-- GetParticle on a key that is gone reads a freed slot, and UE4SS crashed
-- converting its weak pointers (0x18): a copy made in a part of the world not
-- loaded here is destroyed at once (bDestroyOnUnload), and the next swp read
-- it (LAN guest, new world, 2026-11-17). Killed or unloaded copies stayed in
-- copies until the next scan, and swp, swd and swa read or killed them in
-- between (audit #42). So the guest's handlers only note what the host said,
-- and guestScan reads, moves and kills, on the keys it has just found alive.
-- The host's swk handler does the same with hostScan.
local wanted = {}             -- guest: host key -> position from the host's swp
local retire = {}             -- guest: local key -> true: a particle to remove (swd, swa)
local kills = {}              -- host: key -> slot of the guest that killed it (swk)
local spawnerPlaces = {}      -- guest: locations of the stopped spawners

-- The handler placed in the world. FindFirstOf gave the class default object
-- (no particles) while the world's had 85 around the host (2026-11-17).
local handlerPath
local handlerTry = -100
local function handler()
    local h = handlerPath and StaticFindObject(handlerPath)
    if h and h:IsValid() then return h end
    handlerPath = nil
    -- Not there (yet): the search walks every object, and every swarm message
    -- asks for the handler.
    if now() - handlerTry < 2 then return nil end
    handlerTry = now()
    for _, x in ipairs(FindObjects(0, "VoyageSwarmHandler", "", 0, 0, false) or {}) do
        local ok, path = pcall(function() return x:GetFullName():match("%S+%s+(%S+)") end)
        if ok and path and path:find(":PersistentLevel.", 1, true) and not path:find("Default__", 1, true) then
            handlerPath = path
            log.debug("swarm: handler %s", path)
            return x
        end
    end
end

local function pathOf(o) return o:GetFullName():match("%S+%s+(%S+)") end

local function f1(v) return string.format("%.1f", v or 0) end
local function f4(v) return string.format("%.4f", v or 0) end

local function myPlace()
    local ok, l = pcall(function() return localPC().Pawn:K2_GetActorLocation() end)
    if ok then return l end
end

-- This player and every other one. The host and the guests must look around
-- the same players: what the host sends from around a player a guest does not
-- look around is never seen by that guest's scan.
local function centres()
    local list = {}
    local l = myPlace()
    if l then list[#list + 1] = l end
    if M.peers then
        M.peers.each(function(slot, actor)
            if not M.mate(slot) then return end
            pcall(function() list[#list + 1] = actor:K2_GetActorLocation() end)
        end)
    elseif puppetFn then
        pcall(function()
            local p = puppetFn()
            if p and p:IsValid() then list[#list + 1] = p:K2_GetActorLocation() end
        end)
    end
    return list
end

-- Guest: is a place near enough to a player for a copy to be made there? The
-- players' places are read at most ten times a second: swn and swp come in bursts.
-- Only around the own player and the puppets near it (P17): far from here the
-- world is not loaded, a copy made there is destroyed at once
-- (bDestroyOnUnload) and was made again every REMAKE_GAP s, for every
-- particle around every far player.
local reach, reachAt = nil, -100
local function withinReach(loc)
    if not reach or now() - reachAt > 0.1 then
        reach, reachAt = {}, now()
        local me = myPlace()
        if me then
            reach[1] = { X = me.X, Y = me.Y, Z = me.Z }
            local far = (2 * REACH) ^ 2
            if M.peers then
                M.peers.each(function(slot, actor)
                    if not M.mate(slot) then return end
                    pcall(function()
                        local c = actor:K2_GetActorLocation()
                        if (c.X - me.X) ^ 2 + (c.Y - me.Y) ^ 2 + (c.Z - me.Z) ^ 2 <= far then
                            reach[#reach + 1] = { X = c.X, Y = c.Y, Z = c.Z }
                        end
                    end)
                end)
            end
        else
            for i, c in ipairs(centres()) do reach[i] = { X = c.X, Y = c.Y, Z = c.Z } end
        end
    end
    for _, c in ipairs(reach) do
        if (c.X - loc.X) ^ 2 + (c.Y - loc.Y) ^ 2 + (c.Z - loc.Z) ^ 2 <= REACH ^ 2 then return true end
    end
    return false
end

-- places: vectors, or areas { v = vector, r = radius } (M.areas). With
-- lists, lists[i] gets the keys found around places[i]. Only a Lua table is
-- asked for v and r: a game vector (the guest's centres) is UE4SS userdata,
-- whose unknown fields may raise, and the sphere query was then never made.
local function keysAround(h, places, radius, lists)
    local set = {}
    for i, c in ipairs(places) do
        local out = {}
        local v, r = c, radius
        if type(c) == "table" and c.v then v, r = c.v, c.r or radius end
        pcall(function() h:GetParticlesInSphere(v, r, out, true) end)
        local list = lists and {}
        for _, k in ipairs(out) do
            local kk = k
            pcall(function() kk = k:get() end)
            set[kk] = true
            if list then list[#list + 1] = kk end
        end
        if lists then lists[i] = list end
    end
    return set
end

M.keysAround = keysAround   -- for the offline tests

-- Host: players closer than MERGE_CM share one sphere, a little larger, that
-- holds both of theirs: a crew together asked the handler once per player
-- for the same particles (P17).
local MERGE_CM = 2000
function M.areas(list, radius)
    local areas = {}
    for _, c in ipairs(list) do
        local hit = false
        for _, a in ipairs(areas) do
            local d = math.sqrt((a.v.X - c.X) ^ 2 + (a.v.Y - c.Y) ^ 2 + (a.v.Z - c.Z) ^ 2)
            if d < MERGE_CM then
                a.r = math.max(a.r, radius + d)
                hit = true
                break
            end
        end
        if not hit then areas[#areas + 1] = { v = { X = c.X, Y = c.Y, Z = c.Z }, r = radius } end
    end
    return areas
end

-- Host: which particles' places to read this scan (POS_PER_SCAN at most).
-- Every area gets its share, its least recently read first and of those the
-- nearest to its centre: with one global turn, the particles of eight areas
-- were each read every 3.6 s instead of 0.5 s, the near ones as rarely as
-- the far. readAt: key -> scan it was last read in; lastPos: key -> place.
local readAt, lastPos, scanNo = {}, {}, 0
-- key -> { e = the entry last sent in a swp, at = when }
local sentPos = {}
function M.posTurns(areas, lists, perScan, scan)
    local picked, done, orders = {}, {}, {}
    local quota = math.max(1, math.floor(perScan / math.max(1, #lists)))
    for i, list in ipairs(lists) do
        local c = areas[i].v
        local function d2(k)
            local p = lastPos[k]
            if not p then return -1 end
            return (p.X - c.X) ^ 2 + (p.Y - c.Y) ^ 2 + (p.Z - c.Z) ^ 2
        end
        local order = {}
        for _, k in ipairs(list) do if not done[k] then order[#order + 1] = k end end
        local dist = {}
        for _, k in ipairs(order) do dist[k] = d2(k) end
        table.sort(order, function(a, b)
            local ra, rb = readAt[a] or -1, readAt[b] or -1
            if ra ~= rb then return ra < rb end
            if dist[a] ~= dist[b] then return dist[a] < dist[b] end
            return a < b
        end)
        for j = 1, math.min(quota, #order) do
            local k = order[j]
            done[k] = true
            picked[#picked + 1] = k
            readAt[k] = scan
        end
        orders[i] = order
    end
    -- What a small area left of its share goes to the others, in the same order.
    for _, order in ipairs(orders) do
        for j = quota + 1, #order do
            if #picked >= perScan then return picked end
            local k = order[j]
            if not done[k] then
                done[k] = true
                picked[#picked + 1] = k
                readAt[k] = scan
            end
        end
    end
    return picked
end

local function particleFields(h, k)
    local p = h:GetParticle(k)
    local t = p.SwarmTemplate
    if not (t and t:IsValid()) then return nil end
    local l, v, r = p.Location, p.Velocity, p.Rotation
    return { pathOf(t), f1(l.X), f1(l.Y), f1(l.Z), f1(v.X), f1(v.Y), f1(v.Z), f4(r.X), f4(r.Y), f4(r.Z), f4(r.W or 1),
        p.bSleeping and "1" or "0" }
end

local function parseParticle(msg, at)
    local n = function(i, d) return tonumber(msg[at + i]) or d end
    return { tpl = msg[at], t = now(),
        loc = { X = n(1, 0), Y = n(2, 0), Z = n(3, 0) },
        vel = { X = n(4, 0), Y = n(5, 0), Z = n(6, 0) },
        rot = { X = n(7, 0), Y = n(8, 0), Z = n(9, 0), W = n(10, 1) },
        sleeping = msg[at + 11] == "1" }
end

local function template(path)
    -- Held (native.hold): a template of a level streamed out is freed.
    local t = native.held(templates[path])
    if t then return t end
    t = StaticFindObject(path)
    if t and t:IsValid() then templates[path] = native.hold(t) return t end
end

local function spawn(h, p)
    local tpl = template(p.tpl)
    if not tpl then return nil end
    local ok, k = pcall(function()
        return h:SpawnParticle({ SwarmTemplate = tpl, Location = p.loc, Velocity = p.vel, Rotation = p.rot,
            SelectedVolumeID = -1, bDestroyOnUnload = true, bSleeping = p.sleeping })
    end)
    if ok and k and k ~= 0 then return k end
end

-- May particles be killed in this scan? KillParticle writes the key into a list
-- without checking its size (game file, 5d318b0). The handler makes the list as
-- long as its active particles at the start of its tick, and never shorter
-- again. Before the first such tick there is none: a guest whose world had no
-- particle yet crashed as it joined, when the copies made a moment before were
-- removed again (user 2026-12-15). So: only while there are no more active ones
-- than a scan of an earlier frame saw (the handler has ticked with that many
-- since; not by the clock, two of the mod's ticks can fall into one long
-- frame). Else the next scan does it.
M.room = { max = 0 }
function M.canKill(h)
    local r = M.room
    local ok, n, f = pcall(function()
        return #h.ActiveParticles, StaticFindObject("/Script/Engine.Default__KismetSystemLibrary"):GetFrameCount()
    end)
    if not ok or type(n) ~= "number" or type(f) ~= "number" then
        if not r.told then r.told = true log.error("swarm: the active creatures cannot be counted, none is removed: %s", tostring(n)) end
        return false
    end
    -- Two frames on: whether the handler ticks before or after the mod.
    if r.seen and f >= r.at + 2 then r.max, r.seen = math.max(r.max, r.seen), nil end
    if n > r.max and not r.seen then r.seen, r.at = n, f end
    return n > 0 and n <= r.max
end

-- Host ---------------------------------------------------------------------

local function hostScan(h)
    local areas, lists = M.areas(centres(), RADIUS), {}
    local near = keysAround(h, areas, RADIUS, lists)
    -- The guests' kills (swk), here where the key was just found alive. The
    -- other guests are told: their copies must go too.
    local may = M.canKill(h)
    -- Copies of the leader before this game came to lead (M.setRole).
    for k in pairs(M.leftover) do
        if near[k] and may then pcall(function() h:KillParticle(k) end) end
        near[k] = nil
    end
    if may then M.leftover = {} end
    for k, from in pairs(may and kills or {}) do
        if known[k] and near[k] then
            known[k], readAt[k], lastPos[k], sentPos[k], near[k] = nil, nil, nil, nil, nil
            M.slept[k] = nil
            pcall(function() h:KillParticle(k) end)
            net.send("swd", tostring(k))
            log.debug("swarm: animal %d killed by player %s", k, tostring(from))
        elseif log.debugOn then
            log.debug("swarm: kill of animal %s by player %s not done: %s", tostring(k), tostring(from),
                not known[k] and "not known here" or "not near anyone")
        end
    end
    if may then kills = {} end
    -- A particle's fields read once per scan, however many joiners get it:
    -- with several joining at once each read them all again (P6).
    local memo = {}
    local function fieldsOf(k)
        local m = memo[k]
        if m == nil then
            local ok, fields = pcall(particleFields, h, k)
            m = (ok and fields) or false
            memo[k] = m
        end
        return m or nil
    end
    -- Marked as sent only once its fields could be read: a failed read is
    -- tried again in the next scan, not lost for good.
    for k in pairs(near) do
        if not known[k] then
            local fields = fieldsOf(k)
            if fields then
                known[k] = true
                if fields[12] == "1" then M.slept[k] = true end
                for _, sent in pairs(joiners) do sent[k] = true end
                net.send("swn", tostring(k), table.unpack(fields))
            end
        end
    end
    for k in pairs(known) do
        if not near[k] then
            known[k], M.slept[k] = nil, nil
            readAt[k], lastPos[k], sentPos[k] = nil, nil, nil
            net.send("swd", tostring(k))
        end
    end
    -- known is what has been sent to the guests that were there: a guest that
    -- joined since gets those particles now, and only that guest. Read here,
    -- from the keys this scan found alive (GetParticle on a dead key, see wanted).
    for slot, sent in pairs(joiners) do
        local count, more = 0, false
        for k in pairs(near) do
            if not sent[k] then
                if count >= SNAPSHOT_PER_SCAN then more = true break end
                local fields = fieldsOf(k)
                if fields then
                    sent[k] = true
                    count = count + 1
                    if fields[12] == "1" then M.slept[k] = true end
                    net.sendTo(slot, "swn", tostring(k), table.unpack(fields))
                elseif known[k] then
                    -- The others have it: this joiner is kept until it has too.
                    more = true
                end
            end
        end
        if not more then joiners[slot] = nil end
    end
    -- Reading every particle each scan made 30-40 ms stalls among large swarms
    -- (2026-11-24): over POS_PER_SCAN they take turns, per area (M.posTurns).
    scanNo = scanNo + 1
    local batch, bytes = {}, 0
    for _, k in ipairs(M.posTurns(areas, lists, POS_PER_SCAN, scanNo)) do
        if near[k] then pcall(function()
            local q = h:GetParticle(k)
            local l = q.Location
            lastPos[k] = { X = l.X, Y = l.Y, Z = l.Z }
            local e = string.format("%d=%.0f,%.0f,%.0f", k, l.X, l.Y, l.Z)
            -- Sent asleep and awake now: ",w" (M.slept).
            if M.slept[k] and not q.bSleeping then e = e .. ",w" end
            local was = sentPos[k]
            if was and was.e == e and now() - was.at < POS_REFRESH then return end
            sentPos[k] = { e = e, at = now() }
            if #batch > 0 and bytes + #e + 1 > POS_BATCH_BYTES then
                net.send("swp", table.concat(batch, ";"))
                batch, bytes = {}, 0
            end
            batch[#batch + 1] = e
            bytes = bytes + #e + 1
        end) end
        if #batch >= POS_BATCH then net.send("swp", table.concat(batch, ";")) batch, bytes = {}, 0 end
    end
    if #batch > 0 then net.send("swp", table.concat(batch, ";")) end
end

-- Guest --------------------------------------------------------------------

-- The guest's swarm spawners stop making particles: whatever appears after
-- that was caused by the guest and becomes the host's.
local SPAWNER_CLASSES = { "VoyageSwarmSpawnerActor", "BP_Night_Swarm_Spawner_C", "LogicAction_BugSpawner_C" }
local function stopSpawners()
    for _, cls in ipairs(SPAWNER_CLASSES) do
        for _, s in ipairs(native.all(cls, 0x10) or {}) do
            pcall(function()
                if not s:IsValid() then return end
                local p = pathOf(s)
                if spawnersStopped[p] then return end
                spawnersStopped[p] = true
                s:SetActorTickEnabled(false)
                local l = s:K2_GetActorLocation()
                spawnerPlaces[#spawnerPlaces + 1] = { X = l.X, Y = l.Y, Z = l.Z }
            end)
        end
    end
end

-- A game that comes to lead a zone (zone.lua): its stopped spawners run again.
local function resumeSpawners()
    local n = 0
    for p in pairs(spawnersStopped) do
        pcall(function()
            local s = StaticFindObject(p)
            if s and s:IsValid() then s:SetActorTickEnabled(true) n = n + 1 end
        end)
    end
    spawnersStopped, spawnerPlaces, M.sackSeen = {}, {}, {}
    if n > 0 then log("swarm: %d own spawners running again", n) end
end

-- The mod removing a copy fires the death event too; it is never a kill.
local function killLocal(h, k)
    selfKilling = true
    pcall(function() h:KillParticle(k) end)
    selfKilling = false
end

-- The place of an egg sack hit or burst here: what hatches there is the
-- sack's, like a stopped spawner's (nearSpawner). The host's sack hatches its
-- own, which come as copies. Sent as this player's doing, every creature of a
-- sack was there twice, and each one killed was filled up by the sack and went
-- out again (user 2026-12-15).
M.sackSeen = {}
function M.sackPlace(egg, path)
    if isHost or M.sackSeen[path] then return end
    local l = egg:K2_GetActorLocation()
    M.sackSeen[path] = true
    spawnerPlaces[#spawnerPlaces + 1] = { X = l.X, Y = l.Y, Z = l.Z, sack = true }
end

-- A copy that died with nobody named as the killer. The game writes the
-- instigator of every hit over the last one's, also an empty one, so a creature
-- this player shot could die nameless: the host was not told, its creature
-- lived, and the copy was made again a moment later (user 2026-12-15; loot of
-- the dead ones lay 3 m from the shooter). Such a death is this player's when
-- one of its shots went off just before (SHOT_BEFORE: the bolt's flight;
-- SHOT_AFTER: the shot is seen by the ammunition, read once a tick) and the
-- creature was where the player aims (AIM_CM beside the line, or AIM_SLOPE of
-- the distance). Any other nameless death stays the host's to decide: copies
-- also die by themselves.
M.KILL = { SHOT_BEFORE = 1.5, SHOT_AFTER = 0.5, AIM_CM = 300, AIM_SLOPE = 0.17, LINES = 20, PER = 10 }
M.nameless, M.diedAt = {}, {}
M.lines = { at = -100, n = 0 }
local function offAim(l)
    local pc = localPC()
    local c, r = pc.PlayerCameraManager:GetCameraLocation(), pc:GetControlRotation()
    local yaw, pitch = math.rad(r.Yaw), math.rad(r.Pitch)
    local fx, fy, fz = math.cos(pitch) * math.cos(yaw), math.cos(pitch) * math.sin(yaw), math.sin(pitch)
    local x, y, z = l.X - c.X, l.Y - c.Y, l.Z - c.Z
    local along = x * fx + y * fy + z * fz
    return along, math.sqrt(math.max(0, x * x + y * y + z * z - along * along))
end
-- The nameless deaths since the last scan; before copies are made again.
function M.judgeDeaths()
    local shots = package.loaded.shots
    local K = M.KILL
    for _, e in ipairs(M.nameless) do
        local since = shots and shots.lastAt and e.t - shots.lastAt
        local mine = since and e.along and since <= K.SHOT_BEFORE and since >= -K.SHOT_AFTER
            and e.along > 0 and e.off <= math.max(K.AIM_CM, e.along * K.AIM_SLOPE) or false
        if mine then myKills[#myKills + 1] = e.hk else M.diedAt[e.hk] = e.t end
        -- At most LINES in PER seconds: a swarm dies in bunches.
        if now() - M.lines.at > K.PER then M.lines = { at = now(), n = 0 } end
        M.lines.n = M.lines.n + 1
        if M.lines.n <= K.LINES then
            log.debug("swarm: copy %s died, killer not named, %s, my last shot %s: %s", e.hk,
                e.along and string.format("%.1f m ahead and %.1f m beside my aim", e.along / 100, e.off / 100) or "place unknown",
                since and string.format("%.1f s before", since) or "never", mine and "my kill" or "left to the host")
        end
    end
    M.nameless = {}
    for hk, t in pairs(M.diedAt) do if now() - t > 30 then M.diedAt[hk] = nil end end
end

-- Did this player kill it? The instigator itself, or what owns it (a thrown
-- or fired thing owned by the own pawn or controller), up to OWNER_STEPS up.
local OWNER_STEPS = 3
local function byMe(o, pc)
    if not pc then return false end
    local mine = { [pc:GetAddress()] = true }
    if pc.Pawn and pc.Pawn:IsValid() then mine[pc.Pawn:GetAddress()] = true end
    for _ = 0, OWNER_STEPS do
        if not (o and o:IsValid()) then return false end
        if mine[o:GetAddress()] then return true end
        local ok, up = pcall(function() return o:GetOwner() end)
        o = ok and up or nil
    end
    return false
end

local function onDeath(ctx, key)
    if isHost or selfKilling then return end
    local k = key:get()
    local hk = hostOf[k]
    if not hk then return end
    local mine, who = false, "-"
    pcall(function()
        local o = ctx:get():GetParticle(k).Instigator:Get()
        if o and o:IsValid() then
            who = o:GetFName():ToString()
            mine = byMe(o, localPC())
        end
    end)
    if who == "-" then
        local e = { hk = hk, t = now() }
        pcall(function() e.along, e.off = offAim(ctx:get():GetParticle(k).Location) end)
        M.nameless[#M.nameless + 1] = e
    else
        -- Killed by someone else here (another creature, a trap): the host's
        -- animal lives on and the copy is made again; noted so that shows in
        -- the log. At most LINES in PER seconds, not 20 a session: the deaths
        -- after the twentieth were not logged at all (2026-12-16).
        if not mine then M.diedAt[hk] = now() end
        local K = M.KILL
        if now() - M.lines.at > K.PER then M.lines = { at = now(), n = 0 } end
        M.lines.n = M.lines.n + 1
        if M.lines.n <= K.LINES then
            log.debug("swarm: copy %s died, damaged by %s%s", hk, who, mine and " (me)" or ", left to the host")
        end
    end
    if mine then myKills[#myKills + 1] = hk end
end

local function hookDeath()
    if deathHooked then return end
    deathHooked = true
    local ok, err = pcall(RegisterHook, "/Game/Blueprints/AI/Swarm/BP_SwarmHandler.BP_SwarmHandler_C:OnParticleDeath_Event",
        function(ctx, _, key) pcall(onDeath, ctx, key) end)
    if ok then log.debug("swarm: death hook ok") else log.error("swarm: death hook %s", tostring(err)) end
end

-- Egg sacks hatch into the swarm when hit. The guest's hatchlings were taken for
-- its stopped spawner's and removed, and the host's sack was never hit: 2an saw
-- the creatures for a frame and nothing came (user 2026-11-21). The guest's hit
-- goes to the host's sack (same level path), whose hatchlings come back as copies.
-- Only BP_EggSack01 has its own functions; every other sack (01_Child, 02, 02_Child,
-- 02_Tiny, 03, 04 ...) inherits them, so one hook covers all. Hooking 02 and
-- 02_Child failed every session ("no UFunction", dump 2026-12-05, build 27024100).
local EGG_CLASSES = { "BP_EggSack01" }
-- eggTries: class -> failed RegisterHook calls; given up after EGG_TRIES, so
-- the error is not logged every 5 s.
local eggHooked, eggHits, eggTry, eggTries, EGG_TRIES = {}, {}, -100, {}, 3

-- A hit by another creature's controller lands on the sack in every game:
-- sent by each guest, the host's sack took it once per guest. Only a
-- controller that is not this player's is left out; whatever else hit the
-- sack is sent as before.
local function byAnotherController(instigator)
    local other = false
    pcall(function()
        local o = instigator and instigator:get()
        if not (o and o:IsValid()) then return end
        local cls = StaticFindObject("/Script/Engine.Controller")
        if not (cls and cls:IsValid() and o:IsA(cls)) then return end
        other = o:GetAddress() ~= localPC():GetAddress()
    end)
    return other
end
-- Did this player hit it (its controller or its pawn as the instigator)?
local function byMe(instigator)
    local mine = false
    pcall(function()
        local o = instigator and instigator:get()
        if not (o and o:IsValid()) then return end
        local pc = localPC()
        mine = o:GetAddress() == pc:GetAddress() or (pc.Pawn and o:GetAddress() == pc.Pawn:GetAddress()) or false
    end)
    return mine
end
local function hookEggs()
    if #eggHooked == #EGG_CLASSES or now() - eggTry < 5 then return end
    eggTry = now()
    for _, n in ipairs(EGG_CLASSES) do
        local target = string.format("/Game/Blueprints/AI/Characters/%s.%s_C:ReceiveAnyDamage", n, n)
        local fn = StaticFindObject(target)
        if not eggHooked[n] and fn and fn:IsValid() then
            local ok, err = pcall(RegisterHook, target, function(ctx, dmg, _, instigator)
                pcall(function()
                    local path = pathOf(ctx:get())
                    M.sackPlace(ctx:get(), path)
                    if byAnotherController(instigator) then return end
                    local mine = byMe(instigator)
                    for _, e in ipairs(eggHits) do
                        if e[1] == path then e[3] = e[3] or mine return end
                    end
                    eggHits[#eggHits + 1] = { path, dmg:get(), mine }
                end)
            end)
            -- Marked only when it took (or after the last try): a failed
            -- hook is tried again 5 s later.
            eggTries[n] = (eggTries[n] or 0) + (ok and 0 or 1)
            if ok or eggTries[n] >= EGG_TRIES then
                eggHooked[n] = true
                eggHooked[#eggHooked + 1] = n
            end
            if ok then log.debug("swarm: egg hook %s ok", n) else log.error("swarm: egg hook %s %s", n, tostring(err)) end
        elseif not eggHooked[n] and StaticFindObject(string.format("/Game/Blueprints/AI/Characters/%s.%s_C", n, n)) then
            eggHooked[n] = true
            eggHooked[#eggHooked + 1] = n
        end
    end
end

-- A sack burst in the host's game stood whole at the guest (Not The Last Caretaker
-- syncs the sack's state; we only forwarded hits). The host hooks DestroyEgg and sends
-- the sack; the guest bursts its own, whose hatchlings the guest removes as before.
-- The hook stays for the rest of the game run: in a later session as a guest it
-- fires too and sends nothing (audit #69).
local burstHooked, burstTry = false, -100
local function hookBurst()
    if burstHooked or now() - burstTry < 5 then return end
    burstTry = now()
    local target = "/Game/Blueprints/AI/Characters/BP_EggSack01.BP_EggSack01_C:DestroyEgg"
    local fn = StaticFindObject(target)
    if not (fn and fn:IsValid()) then return end
    burstHooked = true
    local ok, err = pcall(RegisterHook, target, function(ctx, full)
        pcall(function()
            local egg = ctx:get()
            -- Fully destroyed, the actor is gone (renamed) by now: "borta" in props.lua takes it away.
            if not (egg and egg:IsValid()) or not egg:GetFName():ToString():find("EggSack", 1, true) then return end
            if not isHost then return end
            local okF, f = pcall(function() return full:get() end)
            net.send("swed", pathOf(egg), (okF and f) and "1" or "0")
            log.debug("swarm: egg sack %s %s, sent to the guests", pathOf(egg):match("[^.]+$"),
                (okF and f) and "fully destroyed" or "burst")
        end)
    end)
    if ok then log.debug("swarm: burst hook %s", "ok") else log.error("swarm: burst hook %s", tostring(err)) end
end

local function nearSpawner(x, y, z)
    for _, c in ipairs(spawnerPlaces) do
        if (c.X - x) ^ 2 + (c.Y - y) ^ 2 + (c.Z - z) ^ 2 <= SPAWNER_RADIUS ^ 2 then return true, c.sack end
    end
    return false
end

local lastStop = -100
local function guestScan(h)
    -- FindObjects walks every object: the spawners are looked for now and then.
    if now() - lastStop > 10 then lastStop = now() pcall(stopSpawners) end
    local tries = 0
    for hk, p in pairs(pending) do
        tries = tries + 1
        if tries > 10 then break end
        -- Out of reach by now: left to swp, which makes it when it is near a player.
        -- Made meanwhile (the same key comes twice to a guest that just
        -- joined: sent to everyone during its load, and in its snapshot): a
        -- second copy would be one nothing ever removes.
        local k = not copies[hk] and withinReach(p.loc) and spawn(h, p)
        if copies[hk] then
            pending[hk] = nil
        elseif k then
            pending[hk], copies[hk], hostOf[k] = nil, k, hk
        elseif now() - p.t > PENDING_SECONDS then
            pending[hk] = nil
            log.error("swarm: could not create copy of %s (template %s not registered here)", hk, p.tpl)
        end
    end
    local me = myPlace()
    local around = keysAround(h, centres(), GUEST_RADIUS)
    local may = M.canKill(h)
    -- What the host's lines took away (swd, a duplicate swa): killed here,
    -- where the key was just found alive. A key that is a copy again by now
    -- (handed out anew) stays.
    for k in pairs(retire) do
        if not hostOf[k] then
            if around[k] and may then killLocal(h, k) end
            around[k] = nil
        end
    end
    if may then retire = {} end
    hookDeath()
    hookEggs()
    for _, e in ipairs(eggHits) do
        -- The last field: "1" this player's own hit, "0" something else hit the sack here.
        net.sendTo(M.boss(), "swe", e[1], string.format("%.1f", e[2] or 0), e[3] and "1" or "0")
        log.debug("swarm: hit egg sac %s (%.1f), to host", e[1]:match("[^.]+$"), e[2] or 0)
    end
    eggHits = {}
    M.judgeDeaths()
    for _, hk in ipairs(myKills) do
        local k = copies[hk]
        if k then hostOf[k] = nil end
        copies[hk], meta[hk], killedAt[hk] = nil, nil, now()
        net.sendTo(M.boss(), "swk", hk)
    end
    myKills = {}
    -- Copies that vanished without a kill are made again from the host's
    -- positions (swp).
    for hk, k in pairs(copies) do
        if not around[k] then copies[hk], hostOf[k] = nil, nil end
    end
    -- An own particle the host took (swa): what it is, read now that it is
    -- seen alive (meta false until then).
    for hk, m in pairs(meta) do
        local k = m == false and copies[hk]
        if k and around[k] then
            pcall(function()
                local q = h:GetParticle(k)
                meta[hk] = { tpl = pathOf(q.SwarmTemplate), vel = { X = 0, Y = 0, Z = 0 },
                    rot = { X = q.Rotation.X, Y = q.Rotation.Y, Z = q.Rotation.Z, W = q.Rotation.W }, sleeping = q.bSleeping, t = now() }
            end)
        end
    end
    -- Own particles: at load the game's (removed); later the guest's doing
    -- (sent to the host once, adopted when it answers).
    local baseline = now() - startedAt < BASELINE_SECONDS
    local hatched = 0
    for k in pairs(around) do
        if not hostOf[k] and not sentOwn[k] then
            local ok, fields = pcall(particleFields, h, k)
            local caused = false
            if not baseline and ok and fields and not hostOnly(fields[1]) and me then
                local x, y, z = tonumber(fields[2]), tonumber(fields[3]), tonumber(fields[4])
                local d = math.sqrt((x - me.X) ^ 2 + (y - me.Y) ^ 2 + (z - me.Z) ^ 2)
                -- Another guest nearer to it does not matter: the host sorts
                -- out one thing sent by two guests (SAME_RADIUS).
                local spawners, sack = nearSpawner(x, y, z)
                caused = d <= CAUSED_RADIUS and not spawners
                    or package.loaded.thrown ~= nil and package.loaded.thrown.swarmAt(x, y, z)
                if sack then hatched = hatched + 1 end
            end
            if caused then
                sentOwn[k] = now()
                net.sendTo(M.boss(), "swg", tostring(k), table.unpack(fields))
                log.debug("swarm: own animal %s (%s) to host", tostring(k), tostring(fields[1]):match("([^/.]+)$"))
            elseif may then
                killLocal(h, k)
            end
        end
    end
    if hatched > 0 then log.debug("swarm: %d own animals of an egg sack removed, the host's come as copies", hatched) end
    for k, t in pairs(sentOwn) do
        if hostOf[k] then
            sentOwn[k] = nil
        elseif now() - t > 10 then
            -- No answer: the particle goes. Forgotten only, a late answer was
            -- ignored, the host's creature came as a copy (swn) beside this
            -- one, and this one was sent again as one more real creature.
            if around[k] and may then killLocal(h, k) end
            if may or not around[k] then sentOwn[k] = nil end
        end
    end
    -- The host's positions (swp), last of all: nothing above reads a key this
    -- kills. A copy too far off, or missing, is made again.
    local remade = 0
    for hk, want in pairs(wanted) do
        if remade >= 20 then break end
        wanted[hk] = nil
        local p = meta[hk]
        if p and not pending[hk] and not (killedAt[hk] and now() - killedAt[hk] < 3) then
            local k = copies[hk]
            local off = math.huge
            if k and not around[k] then
                -- Not seen alive by this scan: left alone until one has.
                off = 0
            elseif k then
                pcall(function()
                    local l = h:GetParticle(k).Location
                    off = math.sqrt((l.X - want.X) ^ 2 + (l.Y - want.Y) ^ 2 + (l.Z - want.Z) ^ 2)
                end)
            end
            -- Only within reach of this game's spheres (see REACH): the
            -- particles around a player far from here are not made here.
            -- Woken at the host while the copy here was made asleep: made
            -- again awake (M.slept).
            local wake = want.awake and p.sleeping and k and around[k]
            if (may or not k) and (wake or (off > DRIFT and now() - (remadeAt[hk] or -100) > REMAKE_GAP)) and withinReach(want) then
                remadeAt[hk] = now()
                if want.awake and p.sleeping then
                    p.sleeping = false
                    log.debug("swarm: copy %s woke at the host, made again awake", hk)
                end
                if k then
                    killLocal(h, k)
                    copies[hk], hostOf[k] = nil, nil
                end
                p.loc = want
                local nk = spawn(h, p)
                if nk then
                    copies[hk], hostOf[nk] = nk, hk
                    remade = remade + 1
                    local died = M.diedAt[hk]
                    if died then
                        M.diedAt[hk] = nil
                        log.debug("swarm: copy %s made again, it died here %.1f s ago and lives at the host", hk, now() - died)
                    end
                end
            end
        end
    end
end

local leaveHooked = false

-- puppetFunction (any one puppet) is only used when main.lua has not set M.peers.
function M.init(netModule, logFn, localPCFn, nowFn, host, puppetFunction)
    net, log, localPC, now, isHost, puppetFn = netModule, log.of(logFn), localPCFn, nowFn, host, puppetFunction
    -- init runs again for every session; the listener is added once. The slot
    -- of a player that left goes to the next one to join.
    if M.peers and not leaveHooked then
        leaveHooked = true
        M.peers.onLeave(function(slot)
            joiners[slot] = nil
            for _, e in ipairs(adopted) do if e.from == slot then e.from = nil end end
            for _, e in pairs(eggHitAt) do if e.from == slot then e.from = nil end end
        end)
    end
end

-- zone.lua: this game leads its zone (runs the swarms for the players in it,
-- as the host) or follows leaderSlot's game. A follower's copies of the old
-- leader's creatures go; a game that comes to lead lets its spawners run, and
-- its own creatures are its own from now on. Then
-- everything starts over as in a new world.
function M.setRole(leader, leaderSlot)
    if leader == isHost and leaderSlot == M.leaderSlot then return end
    M.leaderSlot = leaderSlot
    if leader == isHost and leader then return end
    -- A follower's copies of the old leader's creatures go, also when it
    -- comes to lead itself: kept, they were nobody's any more, stood still
    -- in the handler and showed as glowing streaks (user 2026-12-08).
    -- By the next scan, which has them alive: a follower's takes them for its
    -- own from loading, a leader's has them in leftover. Not here: a copy made
    -- a moment ago is not in the handler's lists yet (M.canKill).
    local old = {}
    if not isHost and leader then for k in pairs(hostOf) do old[k] = true end end
    if leader then pcall(resumeSpawners) end
    isHost = leader
    M.reset()
    M.leftover = old
    if leader then log("swarm: leading the zone, own creatures") else log("swarm: following player %s", tostring(leaderSlot)) end
end

-- A player came into the zone this game leads: it gets the creatures here.
function M.joined(slot)
    if isHost then joiners[slot] = {} end
end

M.leftover = {}
function M.reset()
    M.fullDone, M.leftover, M.room = {}, {}, { max = 0 }
    lastScan, startedAt, known, copies, hostOf, pending = -100, nil, {}, {}, {}, {}
    M.slept = {}
    sentOwn, myKills, spawnersStopped, handlerPath = {}, {}, {}, nil
    eggHits = {}
    spawnerPlaces, M.sackSeen, M.nameless, M.diedAt = {}, {}, {}, {}
    meta, killedAt, remadeAt, wanted, retire, kills = {}, {}, {}, {}, {}, {}
    joiners, adopted, eggHitAt, reach, handlerTry = {}, {}, {}, nil, -100
    readAt, lastPos, scanNo, sentPos = {}, {}, 0, {}
end

function M.tick()
    if now() - lastScan < SCAN_SECONDS then return end
    lastScan = now()
    startedAt = startedAt or now()
    local h = handler()
    if not h then return end
    if isHost then hookBurst() hostScan(h) else guestScan(h) end
end

-- A guest also gets what other guests send: swn, swd, swp, swa and swed are
-- the host's word and count only from the host. The host takes swg, swk and swe
-- from the guest in msg.from.
function M.handle(msg)
    local kind = msg[1]
    if kind == "ready" then
        -- A guest's world has settled (power.lua sends and answers this): it
        -- gets the particles the others already have, from the next scans on.
        if isHost and msg.from and M.mate(msg.from) then joiners[msg.from] = {} end
        return false
    elseif kind == "swn" then
        if isHost or msg.from ~= M.boss() then return true end
        local hk = msg[3]
        if copies[hk] then return true end
        local p = parseParticle(msg, 4)
        meta[hk] = p
        -- The host lists the particles around every player; one out of reach of
        -- this game's spheres is only remembered (swp makes it when it is near).
        if not withinReach(p.loc) then return true end
        local h = handler()
        local k = h and spawn(h, p)
        -- pending is cleared too: the key may have waited from an earlier swn.
        if k then copies[hk], hostOf[k], pending[hk] = k, hk, nil else pending[hk] = p end
        return true
    elseif kind == "swd" then
        if isHost or msg.from ~= M.boss() then return true end
        local hk = msg[3]
        pending[hk], meta[hk], wanted[hk] = nil, nil, nil
        local k = copies[hk]
        if k then
            copies[hk], hostOf[k] = nil, nil
            retire[k] = true
        end
        return true
    elseif kind == "swp" then
        if isHost or msg.from ~= M.boss() then return true end
        -- Only noted: guestScan moves the copies (see wanted).
        for hk, x, y, z, w in (msg[3] or ""):gmatch("(%d+)=([%-%d]+),([%-%d]+),([%-%d]+)(,?w?)") do
            wanted[hk] = { X = tonumber(x), Y = tonumber(y), Z = tonumber(z), awake = w == ",w" }
        end
        return true
    elseif kind == "swg" then
        -- A guest caused this one: made here for real, answered with its key.
        if not isHost then return true end
        if hostOnly(msg[4]) then return true end
        local p = parseParticle(msg, 4)
        -- Another guest sent the same kind at the same place a moment ago: one
        -- thing seen in two games. This guest is given the key already made.
        local t = now()
        for i = #adopted, 1, -1 do
            if t - adopted[i].t > SAME_SECONDS then table.remove(adopted, i) end
        end
        for _, e in ipairs(adopted) do
            if e.from ~= msg.from and e.tpl == p.tpl and known[e.key]
                and (e.loc.X - p.loc.X) ^ 2 + (e.loc.Y - p.loc.Y) ^ 2 + (e.loc.Z - p.loc.Z) ^ 2 <= SAME_RADIUS ^ 2 then
                net.sendTo(msg.from, "swa", msg[3], tostring(e.key))
                log.debug("swarm: animal %s from player %s is the same as %d", msg[3], tostring(msg.from), e.key)
                return true
            end
        end
        local h = handler()
        local k = h and spawn(h, p)
        if k then
            known[k] = true
            for _, sent in pairs(joiners) do sent[k] = true end
            adopted[#adopted + 1] = { tpl = p.tpl, loc = p.loc, t = t, key = k, from = msg.from }
            -- The answer to the asker alone: the key in it is that game's own.
            -- Every other guest gets the new creature as a swn; the asker gets
            -- that line too, after the answer, and drops it (it has the key by then).
            net.sendTo(msg.from, "swa", msg[3], tostring(k))
            net.send("swn", tostring(k), table.unpack(msg, 4, 15))
        else
            log.error("swarm: animal %s from player %s could not be created here (%s)", msg[3], tostring(msg.from), tostring(msg[4]))
        end
        return true
    elseif kind == "swa" then
        if isHost or msg.from ~= M.boss() then return true end
        local k, hk = tonumber(msg[3]), msg[4]
        -- Only for a particle this game asked about: the key is a local one.
        if not (k and hk and sentOwn[k]) then return true end
        sentOwn[k] = nil
        if copies[hk] and copies[hk] ~= k then
            -- The host took it for one it already had, and its copy stands
            -- here: the own particle goes, in the next scan.
            retire[k] = true
            return true
        end
        pending[hk] = nil
        copies[hk], hostOf[k] = k, hk
        -- What it is is read by the next scan that sees it alive.
        meta[hk] = false
        return true
    elseif kind == "swe" then
        if not isHost then return true end
        -- The same sack from two guests at the same moment is one hit that
        -- landed in both their games: taken once. Not when either guest says
        -- the hit was its own (msg[5] "1", or no field): two players hitting
        -- one sack are two hits.
        local own = msg[5] ~= "0"
        local was = eggHitAt[msg[3]]
        if was and not own and not was.own and was.from ~= msg.from and now() - was.t < 0.3 then return true end
        for path, e in pairs(eggHitAt) do
            if now() - e.t > 1 then eggHitAt[path] = nil end
        end
        eggHitAt[msg[3]] = { t = now(), from = msg.from, own = own }
        local egg = StaticFindObject(msg[3])
        if egg and egg:IsValid() then
            local pc = localPC()
            local ok, err = pcall(function() egg:ReceiveAnyDamage(tonumber(msg[4]) or 1, nil, pc, pc.Pawn) end)
            local report = ok and log.debug or log.error
            report("swarm: player %s hit egg sac %s: %s", tostring(msg.from), msg[3]:match("[^.]+$"), ok and "ok" or tostring(err))
        else
            log.warn("swarm: egg sac %s does not exist here", tostring(msg[3]))
        end
        return true
    elseif kind == "swed" then
        -- From the game that runs this game's swarms. The session's host also
        -- takes it from a player leading a zone of its own: its sack stood
        -- whole in the world it saves and came back after save and load
        -- (upstream 0.2.54).
        local z = package.loaded.zone
        local farLeader = net.me == net.HOST and msg.from ~= net.HOST and z ~= nil and z.leaderOf(msg.from) == msg.from
        if not farLeader and (isHost or msg.from ~= M.boss()) then return true end
        local egg = StaticFindObject(msg[3])
        if not (egg and egg:IsValid()) then
            log.debug("swarm: burst egg sack %s is not here", tostring(msg[3]))
            -- From a far zone: kept until the sack's area is loaded here (pending.lua).
            if farLeader then require("pending").add("swed", msg[3], msg[4] == "1" and "1" or "0") end
            return true
        end
        -- Burst is not gone: the sack grows again (EggRegenerationTimer) until it is
        -- fully destroyed. A full destroy that came after the burst was dropped
        -- here as "already destroyed", the host's sack grew back and was saved
        -- whole (user 2026-12-14: destroyed sacks back after load; one sack
        -- burst twice 27 s apart at the host on 2026-12-13).
        local full = msg[4] == "1"
        -- Before it bursts: its hatchlings are looked at by the next scan.
        pcall(M.sackPlace, egg, msg[3])
        local okD, done = pcall(function() return egg.EggSackInfo.bDestroyed end)
        if okD and done and (not full or M.fullDone[msg[3]]) then return true end
        if full then M.fullDone[msg[3]] = true end
        local ok, err = pcall(function() egg:DestroyEgg(full) end)
        log.debug("swarm: egg sack %s %s at player %s: %s", msg[3]:match("[^.]+$"), full and "fully destroyed" or "burst",
            tostring(msg.from), ok and "done here" or tostring(err))
        return true
    elseif kind == "swk" then
        if not isHost then return true end
        local k = tonumber(msg[3])
        -- Only one the host still has (a second guest's kill of the same copy,
        -- or a late one, would hit a key that is free or another creature's by
        -- now). Killed by hostScan, which finds it alive first (see wanted).
        if k and known[k] then kills[k] = msg.from end
        return true
    end
    return false
end


-- pending.lua: a sack burst or destroyed in a far zone, now that it may be
-- loaded here. True when done (or nothing is left to do).
require("pending").register("swed", function(path, full)
    local egg = StaticFindObject(path)
    if not (egg and egg:IsValid()) then return false end
    full = full == "1"
    local okD, done = pcall(function() return egg.EggSackInfo.bDestroyed end)
    if okD and done and not full then return true end
    egg:DestroyEgg(full)
    if full then M.fullDone[path] = true end
    log("swarm: egg sack %s %s in a far zone, done here now that it is loaded", path:match("[^.]+$"), full and "destroyed" or "burst")
    return true
end)

return M
