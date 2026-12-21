-- Creatures with their own actor (the shark: BP_NPC_Shark_C under
-- BP_SimpleAIController_C) follow the host. The host sends position and
-- heading of its active NPCs 20 times a second and their list every 2 s. The
-- guest stops its NPC spawners, turns off the AI and movement of its copies
-- and moves them to the host's positions every frame; one it lacks is
-- summoned, one the host does not have is hidden. Saved NPCs have the same
-- save id in both games.
--
-- Hits: the guest's hits on its copy are sent (npchit) and the host deals
-- them to its NPC; the host sends each NPC's health, and one dead at the
-- host stays as a wreck at the guest where the host's fell (the loot drops once, at the host, and
-- drops.lua sends it).
--
-- The one who fights owns (arkiv.md pattern 4) is built but off (HANDOVER):
-- the host hands an NPC to the guest when the guest is near it and nearer
-- than the host (npcown), and the owner's game runs its AI. Tried on the
-- bench 2026-11-16: the guest's summoned copy has no health at all (0 of 0,
-- not settable with AddOrUpdateAttribute*/Init) and with its AI on it fell
-- through the world. It needs copies made like the game's spawner makes them.
--
-- Up to eight players: every guest mirrors the host's NPCs the same way. A
-- hit says who dealt it (msg.from), an NPC hunts one player at a time (the
-- host picks among all the puppets) and its bite goes to that player only.
-- An owner is a slot (net.lua), the host's when nothing else is said.
local M = {}

local PERSIST_CLASS = "/Script/Voyage.VoyagePersistentActorComponent"
local NPC_CLASS = "VoyageNPCBaseCharacter"
local SCAN_SECONDS, LIST_SECONDS = 2, 2
-- A tamed copy whose key the host's list has left for this long (two lists
-- missed and a second) is let go: hidden, no longer a copy of anything.
local COPY_GRACE = 2 * LIST_SECONDS + 1

local log = require("log")
local native = require("native")
local net, localPC, now, console, isHost

-- The frame's time (boat.frameNow, upstream 0.2.37), or this module's clock
-- where boat.lua is not loaded or set up (offline tests). A field, not a local: the
-- chunk is at Lua's limit of 200.
function M.frameNow()
    local b = package.loaded.boat
    return b and b.frameNow and b.frameNow() or now()
end
function M.prevFrameNow()
    local b = package.loaded.boat
    return b and b.prevFrameNow and b.prevFrameNow() or now()
end
local npcs, lastScan, lastList = {}, -100, -100      -- key -> actor (active ones)
local remote = {}            -- host key -> { buf, class, t }
local hostList, hostListAt = nil, nil
local copies = {}            -- host key -> local actor path (summoned)
local copyOf = {}            -- local address of a summoned copy -> the host key it was made for
local tamed, hidden = {}, {} -- local address -> true (tamed: when it was last wanted, now())
local pending                -- { key, className, before, t }
local owner = {}             -- key -> slot of the game that runs its AI; the host when missing
local lastSwitch = {}        -- key -> time of the last hand-over
local healthSeen = {}        -- key -> { h, at } own health read for sending
local deadKeys = {}          -- key -> true once dead at the owner
local untame                 -- defined below tame
local huntTarget             -- set in the hunt part; read by the distance tiers (sendAll)
local damageType             -- defined in the hit part
-- The npc line (P12): the class path was 68 of its 152 bytes and never
-- changes, and an NPC lying still sent the same line every tick. Now the
-- class rides along every LIST_SECONDS (a receiver makes its copy from it),
-- and a line goes out when the NPC moved, turned or its health changed, at
-- least once a second (gate.lua).
local gate = require("gate")
local slots = require("slots")
local classOf = {}           -- key -> class path, read once per key
local classSentAt = {}       -- key -> when a line last carried it
local npcGates = {}          -- key -> gate.lua state, with .last = the pose last sent
local NPC_MOVE, NPC_TURN, NPC_KEEPALIVE, NPC_TRAIL = 2, 0.5, 1.0, 2
-- The receivers' delay follows the gaps between moving samples (interp.lua).
local interp = require("interp")
-- The clock and the delay every stream of a sender shares.
local rt = require("rt")

-- Did the NPC move between two received samples (whole cm, tenth degrees)?
-- Half a step as the bound: 0.3 - 0.2 is 0.0999... in floating point.
local function movedSince(a, b)
    if not (a and b and a.x and b.x and a.y and b.y and a.z and b.z) then return false end
    return math.abs(a.x - b.x) >= 0.5 or math.abs(a.y - b.y) >= 0.5 or math.abs(a.z - b.z) >= 0.5
        or math.abs(a.yaw - b.yaw) >= 0.05 or math.abs(a.pitch - b.pitch) >= 0.5 or math.abs(a.roll - b.roll) >= 0.5
end

local function pathOf(o) return o:GetFullName():match("%S+%s+(%S+)") end

local function f1(v) return string.format("%.1f", v or 0) end

local function keyOf(a)
    local pc = a:GetComponentByClass(StaticFindObject(PERSIST_CLASS))
    if pc and pc:IsValid() then
        local id = pc.PersistentUniqueId
        if id and id ~= 0 then return "id" .. tostring(id) end
    end
    return "p" .. pathOf(a)
end

-- `hidden` is kept by address, and the game gives the address of an actor it
-- has freed to one it makes later. A mark left behind by a hidden creature
-- that is gone (a guest's own sharks are hidden and unload within a minute,
-- every few minutes while sailing) then took the new creature for a hidden
-- one: the scan passed it over for as long as it lived, so it was never
-- hidden, never sent, and swam and bit in this game alone (user 2026-12-20,
-- report 20261220-225754: of three ram sharks a guest's game made at
-- 22:39:00 two were hidden within a second and the third never named; it
-- lived 18 minutes there, went after that guest and was killed by them, and
-- the host knew of none). A mark counts for the actor it was made for only:
-- the same full name, and through the DLL the hold made then still alive (a
-- weak pointer: an address in use again by another object answers gone).
function M.hiddenHere(addr, full)
    local h = hidden[addr]
    if not h then return false end
    local same = h.name == full
    if same and h.k and native.holdOn then same = native.held(h.k) ~= nil end
    if same then return true end
    hidden[addr] = nil
    native.unhold(h.k)
    if log.debugOn then
        log.debug("npc: the address of the hidden %s, which is gone, is %s's now: not taken for hidden",
            tostring(h.name):match("[^.:]+$") or "?", tostring(full):match("[^.:]+$") or "?")
    end
    return false
end
-- The marks of hidden creatures that are gone, let go with their holds
-- (once per scan, one call into the DLL each; without the DLL nothing can be
-- asked of an actor that may be freed, and M.hiddenHere tells by the name).
function M.hiddenGone()
    if not native.holdOn then return end
    for addr, h in pairs(hidden) do
        if h.k and not native.held(h.k) then hidden[addr] = nil end
    end
end

-- Active = ticking and possessed; the level also holds idle templates.
local function scan()
    if now() - lastScan < SCAN_SECONDS then return end
    -- At most one heavy scan per tick (slots.lua); refused, the last list
    -- stays for a tick or two.
    if not slots.take("npc") then return end
    lastScan = now()
    local ok, found = pcall(native.all, NPC_CLASS, 0x10)
    if ok and found then M.removeFarDead(found) end
    M.hiddenGone()
    -- Held (native.heldMap): the list is read every stream tick and kept for
    -- 2 s or more; a creature freed meanwhile (killed, its cell streamed out
    -- while sailing) reads nil instead of an access violation in IsValid.
    local fresh = native.heldMap()
    for _, a in ipairs((ok and found) or {}) do
        pcall(function()
            if not a:IsValid() then return end
            local full = a:GetFullName()
            if full:find("Default__", 1, true) then return end
            local addr = a:GetAddress()
            local active = tamed[addr] or (a:IsActorTickEnabled() and a.Controller and a.Controller:IsValid())
            local ck = copyOf[addr]
            if ck and M.owned[ck] and isHost then return end      -- a leader's copy of another player's companion: not its own
            if active and not M.hiddenHere(addr, full) then fresh[M.ownKey[addr] or keyOf(a)] = a end
        end)
    end
    for key in pairs(fresh) do
        if not npcs[key] then
            pcall(function()
                local cls = fresh[key]:GetClass()
                classOf[key] = classOf[key] or pathOf(cls)
                if log.debugOn then log.debug("npc: %s (%s) active", key, cls:GetFName():ToString()) end
            end)
        end
    end
    -- Gone here: the next one with this key starts over (class, gate).
    for key in pairs(npcGates) do
        if not fresh[key] and not (owner[key] and owner[key] ~= M.boss()) then
            npcGates[key], classOf[key], classSentAt[key], M.isBall[key], M.dataOf[key] = nil, nil, nil, nil, nil
            M.isCompanion[key] = nil
        end
    end
    npcs = fresh
end

local HEALTH_ATTR = 8          -- EVoyageAttributeType Health (death.lua)
local HEALTH_EVERY = 0.5

-- nil for an NPC without a health system (summoned copies: 0 of 0).
local function healthOf(a)
    local h, m = {}, {}
    if not a:GetHealth(h, m) or not ((tonumber(m.MaxHealth) or 0) > 0) then return nil end
    return tonumber(h.Health)
end

-- The game that runs this game's creatures: the leader of its zone (zone.lua),
-- the host unless this player is far from it. A field: the chunk is near
-- Lua's limit of locals.
function M.boss()
    local z = package.loaded.zone
    return z and z.leader() or net.HOST
end
-- Owners are slots, so that two guests never both read "guest" as "me".
local function ownerSlot(key) return owner[key] or M.boss() end
-- The own slot; the host is always 1, also before coopnet has said so.
local function mySlot() return net.me or (isHost and net.HOST) or nil end
local function iOwn(key) return ownerSlot(key) == mySlot() end
-- The active creatures within radius cm of l, nearest first: "class distance m
-- z m" each (boat.lua's jolt line: did a ram shark stop the boat?).
function M.near(l, radius)
    local rows = {}
    for _, a in pairs(npcs) do
        pcall(function()
            if not a:IsValid() then return end
            local p = a:K2_GetActorLocation()
            local d = math.sqrt((p.X - l.X) ^ 2 + (p.Y - l.Y) ^ 2 + (p.Z - l.Z) ^ 2)
            if d > radius then return end
            local cls = a:GetClass():GetFName():ToString():gsub("^BP_NPC_", ""):gsub("_C$", "")
            rows[#rows + 1] = { d = d, s = string.format("%s %.0f m (z %+.0f m)", cls, d / 100, (p.Z - l.Z) / 100) }
        end)
    end
    table.sort(rows, function(x, y) return x.d < y.d end)
    local out = {}
    for i = 1, math.min(6, #rows) do out[#out + 1] = rows[i].s end
    return #out > 0 and table.concat(out, ", ") or "-"
end
M.testSet = function(t) npcs = t end   -- tests
M.ownerOf = function(key) return ownerSlot(key) end
M.owners = function() return owner end
-- Is this key an npc this game knows (its own, a copy, or one it hears of)?
function M.known(key) return (npcs[key] or copies[key] or remote[key]) ~= nil end
-- For npcfx.lua: the active creatures (key -> actor), and the actor here for a key.
M.actors = function() return npcs end
M.copyFor = function(key)
    local p = copies[key]
    local a = p and StaticFindObject(p)
    if a and a:IsValid() then return a end
    return npcs[key]
end
M.leads = function() return M.boss() == mySlot() end

local localFor               -- defined in the guest part

-- The actor this game shows for a key: the host's own, the guest's copy.
local function actorFor(key)
    if isHost then
        local a = npcs[key]
        if a and a:IsValid() then return a end
        return nil
    end
    return localFor(key)
end
-- A cable end on a creature (power.lua keyOf, resolve) is named by the host's
-- key in every game. A guest's copy is a summoned actor with a save id of its
-- own: a mooring line a guest tied to a dead shark went out on the copy's id,
-- no game had that socket, and the line was removed at the others (22:16:53,
-- "socket i553157013259322763#VoyageModuleSocketView missing here").
function M.hostKeyOf(a) return copyOf[a:GetAddress()] end
function M.shownFor(key)
    if not M.known(key) then return nil end
    local a = actorFor(key)
    return a and a:IsValid() and a or nil
end

local function int(v) return string.format("%d", math.floor((v or 0) + 0.5)) end
-- Health up to a whole point: a creature at 0.3 must not read as dead (0).
local function hp(h) return string.format("%d", math.ceil(h)) end
local function wrapDeg(a) return (a + 180) % 360 - 180 end

-- The ball robots (BP_NPC_Ball_Base_ProcWalk_C: RollerBoi and its kin) roll
-- curled up and unfold to fight. Which form is up to the native
-- AVoyageNPCSimpleBaseCharacter (bLocked: curled; bOverrideLocked: the AI's
-- say over it), run by the owner's AI and physics, both off on a tamed copy:
-- the guests' copy stayed a rolling ball while the host's had unfolded, and
-- the guests could not hurt it (only the unfolded robot takes damage; user
-- 2026-12-14). The owner sends both flags in every npc line ("10": curled,
-- AI not overriding; "" for any other NPC), so a guest who joins later has
-- them with the next keepalive. bBallLocomotion is read once per key (the
-- class does not change). Fields, not locals: the chunk is at Lua's limit.
M.isBall = {}                -- key -> bBallLocomotion (owner side)
function M.lockOf(key, a)
    local b = M.isBall[key]
    if b == nil then
        local ok, v = pcall(function() return a.bBallLocomotion end)
        b = ok and v == true
        M.isBall[key] = b
    end
    if not b then return "" end
    local ok, l, o = pcall(function() return a.bLocked, a.bOverrideLocked end)
    if not ok or type(l) ~= "boolean" then return "" end
    return (l and "1" or "0") .. (o == true and "1" or "0")
end

-- Guest: the owner's flags on the copy. Called from the frame for a placed
-- copy (every frame near, every FAR_EVERY far), written only where they
-- differ: two reads a frame per ball copy. The copy's own native tick may set
-- bLocked back between two frames; that is counted and said once per key
-- (lockFought), the in-game check of whether the frame write wins.
M.lockFought = {}            -- key -> times the copy's bLocked was not what was last written
function M.applyLock(key, r, a)
    local want = r.lock
    local l, o = want:sub(1, 1) == "1", want:sub(2, 2) == "1"
    local ok, cl, co = pcall(function() return a.bLocked, a.bOverrideLocked end)
    if not ok or type(cl) ~= "boolean" then return end
    if r.lockPut and r.lockPut == want and cl ~= l then
        local n = (M.lockFought[key] or 0) + 1
        M.lockFought[key] = n
        if n == 1 then log("npc: %s form set back by the game on this copy (curled %s, owner %s)", key, tostring(cl), want) end
    end
    if co ~= o then pcall(function() a.bOverrideLocked = o end) end
    if cl ~= l then pcall(function() a.bLocked = l end) end
    if r.lockPut ~= want then
        if log.debugOn then log.debug("npc: %s %s on owner, copy follows", key, l and "curled" or "unfolded") end
    end
    r.lockPut = want
end

-- Fields: 3 key, 4 class path or "" (see classOf), 5-7 x y z (cm), 8 yaw,
-- 9 pitch, 10 the sender's clock, 11 health or "", 12 roll, 13 a ball
-- robot's form or "" (M.lockOf), 14 the creature's data asset, with the class
-- only (M.dataPath), 15 a loose body's pose or "" (M.bodyOf), 16 a
-- companion's gait or "" (M.gaitOf).

-- A companion's animation does not read a movement component (it has none
-- that moves it): its anim instance reads the character's own
-- LocomotionVelocity, bOnGround, bSwimming, bWantsPickUp and bPoweredDown
-- (VoyageCompanionAnimInstance.Companion; the game's header). The character
-- writes them in its tick, which a copy does not run (M.stillCompanion), so
-- a copy slid along in its rest pose (user 2026-12-19: "the creature's
-- animation is missing"; read live at the host: its own teddy velocity
-- -0.1 0.1 0, on ground true, Speed 0.3; the copy of a guest's 0 0 0, on
-- ground false, Speed 0). The owner sends them, "vx,vy,vz,flags" (cm/s;
-- flags: 1 on ground, 2 swimming, 4 wants to be picked up, 8 powered
-- down), and the copy gets them. Not bRagdoll: a copy's body has no physics.
-- Whether a creature is a companion is asked once per key.
M.isCompanion = {}           -- key -> bool
M.GAIT_STEP = 10             -- cm/s: a change of speed below that is no news
function M.gaitOf(key, a)
    local is = M.isCompanion[key]
    if is == nil then
        local ok, v = pcall(function()
            local cls = StaticFindObject(M.COMPANION)
            return cls ~= nil and cls:IsValid() and a:IsA(cls)
        end)
        is = ok and v == true
        M.isCompanion[key] = is
    end
    if not is then return nil end
    local ok, g = pcall(function()
        local v = a.LocomotionVelocity
        -- Standing, it reads a few mm/s (-0.1 0.1 0 at the host): that is still.
        local function still(x) return math.abs(x) < M.GAIT_STEP and 0 or x end
        return { vx = still(v.X), vy = still(v.Y), vz = still(v.Z),
            flags = (a.bOnGround and 1 or 0) + (a.bSwimming and 2 or 0) + (a.bWantsPickUp and 4 or 0) + (a.bPoweredDown and 8 or 0) }
    end)
    return ok and g or nil
end
function M.gaitText(g)
    if not g then return "" end
    return string.format("%s,%s,%s,%d", int(g.vx), int(g.vy), int(g.vz), g.flags)
end
function M.gaitRead(s)
    if not s or s == "" then return nil end
    local vx, vy, vz, f = s:match("^(-?%d+),(-?%d+),(-?%d+),(%d+)$")
    if not f then return nil end
    return { vx = tonumber(vx), vy = tonumber(vy), vz = tonumber(vz), flags = tonumber(f) }
end
function M.gaitMoved(g, was)
    if not g ~= not was then return true end
    if not g then return false end
    return g.flags ~= was.flags or math.abs(g.vx - was.vx) >= M.GAIT_STEP or math.abs(g.vy - was.vy) >= M.GAIT_STEP
        or math.abs(g.vz - was.vz) >= M.GAIT_STEP
end
-- On the copy: when the owner's word changed, and every LIST_SECONDS (a copy
-- made anew has none of it).
function M.applyGait(key, r, a)
    local g = r.gait
    if r.gaitPut == r.gaitText and now() - (r.gaitAt or -100) < LIST_SECONDS then return end
    r.gaitPut, r.gaitAt = r.gaitText, now()
    pcall(function()
        a.LocomotionVelocity = { X = g.vx, Y = g.vy, Z = g.vz }
        a.bOnGround, a.bSwimming = g.flags & 1 ~= 0, g.flags & 2 ~= 0
        a.bWantsPickUp, a.bPoweredDown = g.flags & 4 ~= 0, g.flags & 8 ~= 0
    end)
end

-- A living creature whose body swims by physics, loose from its capsule (the
-- whale, BP_NPC_Whale_C): the body's pose goes along, "dx,dy,dz,pitch,yaw,roll"
-- (cm from the actor, degrees). Measured at the host 2026-12-17: the body
-- stays level within 0.2 degrees and bobs 10 cm while the capsule with the
-- platform rocks 3 degrees, and surfacing is a push on the body. The copy's
-- body stays loose too, its physics off, and is put where this pose says
-- (placeCopy). Never attached to the capsule: the game takes such a body's
-- relative place for its world place (at the host they are the same), and a
-- guest climbing onto the whale was thrown 9.4 km, the boat he steered with
-- him (user 2026-12-17, 00:39). Whether a body is loose is looked at every
-- LIST_SECONDS per creature, not every line.
M.looseAt = {}               -- key -> { loose, at }
function M.bodyOf(key, a, l)
    local e = M.looseAt[key]
    if not e or now() - e.at >= LIST_SECONDS then
        local ok, v = pcall(function()
            local m, root = a.Mesh, a.RootComponent
            if not (m and m:IsValid() and root and root:IsValid()) or m:GetAddress() == root:GetAddress() then return false end
            local p = m:GetAttachParent()
            return not (p and p:IsValid()) and m:IsSimulatingPhysics(FName("None")) == true
        end)
        e = { loose = ok and v or false, at = now() }
        M.looseAt[key] = e
    end
    if not e.loose then return nil end
    local ok, b = pcall(function()
        local bl, br = a.Mesh:K2_GetComponentLocation(), a.Mesh:K2_GetComponentRotation()
        return { dx = bl.X - l.X, dy = bl.Y - l.Y, dz = bl.Z - l.Z, pitch = RotP(br) or 0, yaw = br.Yaw or 0, roll = br.Roll or 0 }
    end)
    return ok and b or nil
end
function M.bodyText(b)
    if not b then return "" end
    return string.format("%s,%s,%s,%.1f,%.1f,%.1f", int(b.dx), int(b.dy), int(b.dz), b.pitch, b.yaw, b.roll)
end
function M.bodyRead(s)
    if not s or s == "" then return nil end
    local dx, dy, dz, p, y, r = s:match("^(-?[%d.]+),(-?[%d.]+),(-?[%d.]+),(-?[%d.]+),(-?[%d.]+),(-?[%d.]+)$")
    if not r then return nil end
    return { dx = tonumber(dx), dy = tonumber(dy), dz = tonumber(dz), pitch = tonumber(p), yaw = tonumber(y), roll = tonumber(r) }
end
function M.bodyMoved(b, was)
    if not b ~= not was then return true end
    if not b then return false end
    return math.abs(b.dx - was.dx) >= NPC_MOVE or math.abs(b.dy - was.dy) >= NPC_MOVE or math.abs(b.dz - was.dz) >= NPC_MOVE
        or math.abs(wrapDeg(b.pitch - was.pitch)) >= NPC_TURN or math.abs(wrapDeg(b.yaw - was.yaw)) >= NPC_TURN
        or math.abs(wrapDeg(b.roll - was.roll)) >= NPC_TURN
end
M.dataOf = {}                -- key -> path of its UVoyageNPCData, "" for none
function M.dataPath(key, a)
    local p = M.dataOf[key]
    if not p then
        local ok, v = pcall(function()
            local d = a.NPCComponent.NPCData
            return d and d:IsValid() and pathOf(d) or ""
        end)
        p = ok and v or ""
        M.dataOf[key] = p
    end
    return p
end
local function sendOne(key, a)
    local hs = healthSeen[key]
    if not hs or now() - hs.at >= HEALTH_EVERY then
        local okH, h = pcall(healthOf, a)
        local was = hs and hs.h
        -- A wreck stays dead, whatever its copy here says (a towed one a guest runs).
        hs = { h = deadKeys[key] and 0 or (okH and h or was), at = now() }
        healthSeen[key] = hs
        -- A change of health also goes reliably: the npc line may be lost, and
        -- a death lost with it left a living copy at the others.
        if hs.h and (not was or hp(hs.h) ~= hp(was)) then net.send("npchp", key, hp(hs.h)) end
    end
    -- A dead creature's mesh is a loose ragdoll and the game puts the actor
    -- where the mesh is every frame, so the mesh's pose is what is sent: with
    -- the actor's, a guest's wreck lay 22 m off where the copy had died, and
    -- the actor flickered between the two (upstream bench 2026-12-06).
    -- A towed wreck run by a guest (M.towing): its copy's health may not be 0.
    local src = (((hs.h and hs.h <= 0) or deadKeys[key]) and a.Mesh) or nil
    local l = src and src:K2_GetComponentLocation() or a:K2_GetActorLocation()
    local r = src and src:K2_GetComponentRotation() or a:K2_GetActorRotation()
    if not classOf[key] then classOf[key] = pathOf(a:GetClass()) end
    local g = npcGates[key]
    if not g then
        g = gate.new()
        npcGates[key] = g
    end
    local pitch, yaw, roll = RotP(r) or 0, r.Yaw or 0, r.Roll or 0
    local h = hs.h and hp(hs.h) or ""
    local lk = M.lockOf(key, a)
    local body = not src and M.bodyOf(key, a, l) or nil
    local gait = not src and M.gaitOf(key, a) or nil
    local s = g.last
    local changed = not s or math.abs(l.X - s.x) >= NPC_MOVE or math.abs(l.Y - s.y) >= NPC_MOVE
        or math.abs(l.Z - s.z) >= NPC_MOVE or math.abs(wrapDeg(yaw - s.yaw)) >= NPC_TURN
        or math.abs(wrapDeg(pitch - s.pitch)) >= NPC_TURN or math.abs(wrapDeg(roll - s.roll)) >= NPC_TURN or h ~= s.h
        or lk ~= s.lk or M.bodyMoved(body, s.body) or M.gaitMoved(gait, s.gait)
    -- Pitch and roll to a tenth of a degree like the yaw: in whole degrees the
    -- platform 12 m above the whale's capsule, rocking 3 degrees, moved in
    -- steps of 20 cm and twitched at the guests (user 2026-12-17).
    gate.put(g, key, "", int(l.X), int(l.Y), int(l.Z), string.format("%.1f", yaw), string.format("%.1f", pitch),
        string.format("%.3f", M.frameNow()), h, string.format("%.1f", roll), lk, "", M.bodyText(body), M.gaitText(gait))
    -- NPC_TRAIL more ticks after the last change: npc lines go unreliable, and
    -- with the last moving one lost the copy stood a tick of motion short (25
    -- cm for a shark) until the keepalive.
    -- Thinned by the distance tiers, the gate steps every g.window lane runs
    -- at most (onThisRun): the step before is still the one just before.
    local send, preroll = gate.step(g, changed, now(), 0, NPC_TRAIL, NPC_KEEPALIVE, nil,
        (g.window or 1) * gate.PREROLL_GAP)
    if not send then return end
    if now() - (classSentAt[key] or -100) >= LIST_SECONDS then
        classSentAt[key] = now()
        g.cur[2], g.cur[12] = classOf[key], M.dataPath(key, a)
    end
    s = s or {}
    s.x, s.y, s.z, s.yaw, s.pitch, s.roll, s.h, s.lk = l.X, l.Y, l.Z, yaw, pitch, roll, h, lk
    s.body = body
    s.gait = gait
    g.last = s
    M.lines = M.lines + 1
    gate.emit(g, net.send, "npc", send, preroll)
end

-- Distance tiers (tiers.lua): an NPC far from every other player is stepped
-- on fewer lane runs. Where it is comes from the pose its gate last sent (no
-- game call for an NPC skipped this run); one never sent goes now. Never
-- thinned: an NPC that hunts a player (huntTarget; its bites and turns must
-- reach that player at once). Near anyone it is tier 1 anyway. Without the
-- player registry (offline tests) nothing is thinned.
local tiers = require("tiers")
local laneRun = 0
local watchers = {}
M.thinned = 0                -- NPC steps skipped by the tiers (main.lua's diagnosis)

-- Is this NPC on this lane run? ws: peers.watchers() of this run, or nil.
-- On a run it goes, its gate learns the pre-roll window (sendOne): the step
-- before was up to the larger of the last and this run's `every` back (the
-- tier changes as players move), and a far NPC that starts to move needs its
-- pre-roll as much as a near one (gate.lua's header).
local function onThisRun(key, ws)
    local g = npcGates[key]
    local every = 1
    if ws and not huntTarget[key] and g and g.last then
        every = tiers.every(M.peers.minDist2(ws, g.last.x, g.last.y, g.last.z))
        if not tiers.due(laneRun, key, every) then
            M.thinned = M.thinned + 1
            return false
        end
    end
    if g then
        g.window = math.max(every, g.every or 1)
        g.every = every
    end
    return true
end

-- Is a received sample within the first tier of this player (interp.lua)?
local function nearMe(x, y, z)
    return M.peers and M.peers.selfDist2 and tiers.near(M.peers.selfDist2(x, y, z)) or false
end

local function laneWatchers()
    laneRun = laneRun + 1
    return M.peers and M.peers.watchers and M.peers.watchers(watchers) or nil
end

-- Host ---------------------------------------------------------------------

local function sendAll()
    local ws = laneWatchers()
    for key, a in pairs(npcs) do
        if iOwn(key) and onThisRun(key, ws) then
            pcall(function()
                if not a:IsValid() then return end
                sendOne(key, a)
            end)
        end
    end
    -- Not before the first scan in this world: the stream lane runs before
    -- the world rotation's npc.tick, and an empty list made a settled guest
    -- hide every one of its own NPCs for good.
    if lastScan > -100 and now() - lastList >= LIST_SECONDS then
        lastList = now()
        local keys = {}
        for key in pairs(npcs) do keys[#keys + 1] = key end
        net.send("npcs", table.concat(keys, ","))
    end
end

-- Damage to the guest. The host's AI attacks only what it perceives, and the
-- guest is a puppet it cannot see: given the puppet as target the shark swam
-- to it but never bit (2026-11-15). So the host keeps the puppet as the
-- target of a shark near the guest in the water and bites for it: within the
-- shark's melee range, at most every BITE_COOLDOWN s, it sends the shark's
-- melee damage, and the guest's game takes it through its combat subsystem
-- (its own health, effects and death).
-- Without perceiving the puppet the shark circles 7-9 m from it instead of
-- closing in, so it bites from up to its melee range plus BITE_SLACK.
-- The host's own shark took about 20 health per 5 s from the host; 75 every
-- 1.5 s killed the guest in two bites. To be tuned in play.
-- With several guests the same is done for each puppet and the NPC is turned
-- to one of them: a player who hit it before one who did not, then the
-- nearest. Only that player gets the bite.
local HUNT_RADIUS, WATER_Z, BITE_COOLDOWN, BITE_SLACK, HUNT_EVERY = 3000, 0, 4, 600, 0.5
local LAND_RADIUS = 20000
local lastBite, lastHunt = {}, -100      -- key -> time of its last bite
huntTarget = {}              -- key -> slot of the player it is turned to (declared above sendAll)
-- Another player must be this much nearer before an NPC lets go of the one it
-- is after: two players side by side would have it turn back and forth.
local HUNT_STICK = 300
-- A shark only goes for someone who hit it; left alone it swims off. Hunting
-- for the guest whenever the guest swam near made the shark chase both
-- players all the time (2026-11-18). So the host hunts for the guest only
-- this long after the guest's last hit on that shark.
local PROVOKED_SECONDS = 30
local provokedAt = {}        -- key -> { slot -> time of that player's last hit }
M.peer = nil                 -- still set by main.lua (any one puppet); M.peers is used instead

local function dist(a, b) return math.sqrt((a.X - b.X) ^ 2 + (a.Y - b.Y) ^ 2 + (a.Z - b.Z) ^ 2) end

-- swims: false when the player is known not to swim, nil when not known. Below
-- the sea's level is not in the sea: the halls of a sunken station are dry, and
-- two ball robots in one never went for the guests there (user 2026-12-15).
local function inWater(actor, swims)
    local l = actor:K2_GetActorLocation()
    if l.Z > WATER_Z or swims == false then return nil end
    local pa = actor.RootComponent:GetAttachParent()
    if pa and pa:IsValid() then return nil end     -- on a boat's deck
    return l
end

-- On land too: the rolling enemy (always hostile) and the big flying creatures never
-- went for 2an, since the host's AI perceives only the host (user 2026-11-24/25). A
-- creature already after the host turns to the guest when the guest is nearer, as it
-- would to the nearest player; one the guest hit goes for the guest as the shark does.
local fromHost = {}          -- key -> true: was after the host when turned to the puppet
local function targetOf(c)
    local okT, t = pcall(function() return c.CurrentTarget end)
    if okT and t and t:IsValid() then return t end
end

-- A creature's shots at a guest. They pass through the guest's puppet (it
-- answers no projectile and the game deals it no damage, peers.lua), so none of
-- them ever arrived (reports 2026-12-15: 58 hits on the host, none on a guest).
-- The shots fired while the creature's target is a puppet go to that player,
-- with the weapon's own damage, times the chance to hit that the weapon's
-- spread leaves. Whether the creature can shoot at its target at all is the
-- game's decision.
-- A shot is the ability's own event (OnAbilityActivated, once per shot), heard
-- through the DLL (native.onCall). Until 2026-12-20 the ability's
-- TotalNumActivations was read twice a second and the difference taken for
-- the shots: the game's blueprint has that variable and never writes it (no
-- line of BP_WeaponAbility_Common does), so no shot was ever counted and no
-- creature's shot ever hurt a guest (user 2026-12-20, report 20261220-224416:
-- a ball robot after player 2 fired three shells, ActivateRangedAbilityInternal,
-- SpawnShell and OnAbilityActivated three times each in the host's journal,
-- and nothing was sent; no "shot ... times" line in any log since 0.3.32).
-- Without the DLL's hooks the shots are not heard and the log says so.
M.SHOT = { ABILITIES = { c = "BP_WeaponAbility_Common", s = "BP_WeaponAbility_Special" }, BODY = 50,  -- BODY: cm, a player's half width with some of the height
    FN = "/Game/Blueprints/Weapon/Abilities/BP_WeaponAbility_Common.BP_WeaponAbility_Common_C:OnAbilityActivated",
    -- s between two tries to hook it: the blueprint is in the game once the
    -- first weapon or armed creature is.
    ASK = 5 }
-- key -> { slot (the puppet's player it is after), addr (the creature's),
-- ab (ability address -> tag), n (tag -> shots heard, not dealt yet) }
M.fired = {}
M.firedAt = {}               -- creature address -> key, for the creatures in M.fired
M.shotHook = { on = false, at = -100, said = false }   -- for the mod's life: a hook stays in
function M.listenShots()
    local h = M.shotHook
    if h.on or now() - h.at < M.SHOT.ASK then return end
    h.at = now()
    h.on = native.onCall(M.SHOT.FN, M.onShot) == true
    if h.on then
        log.debug("npc: the creatures' shots are heard")
    elseif not h.said then
        h.said = true
        log.debug("npc: the creatures' shots are not heard yet (no DLL hooks, or no weapon in the world so far): none reaches a guest")
    end
end
-- The game activated a weapon ability (any: a player's weapon as well): one
-- shot of a creature that is after a puppet.
function M.onShot(c)
    if not (c and c:IsValid()) or next(M.firedAt) == nil then return end
    local o = c:GetOwner()
    local key = o and o:IsValid() and M.firedAt[o:GetAddress()]
    local f = key and M.fired[key]
    local tag = f and f.ab[c:GetAddress()]
    if tag then f.n[tag] = (f.n[tag] or 0) + 1 end
end
function M.forgetShots(key, why)
    local f = M.fired[key]
    if not f then return end
    M.fired[key], M.firedAt[f.addr] = nil, nil
    local left = 0
    for _, n in pairs(f.n) do left = left + n end
    if left > 0 then log.debug("npc: %s fired %d times and %s: dealt to nobody", key, left, why) end
end
-- The game adds a random vector of the length `spread` to the direction (game
-- file, 5e2d590): the share of them that stay within BODY at this distance.
function M.hitShare(spread, d)
    local s = spread > 0 and M.SHOT.BODY / (spread * math.max(d, 1)) or 1
    return s >= 1 and 1 or 1 - math.sqrt(1 - s * s)
end
function M.countShots(key, a, targetAddr, dolls, al)
    local p
    for _, q in ipairs(dolls) do if q.addr == targetAddr then p = q break end end
    if not (targetAddr and p) then M.forgetShots(key, "is after no player's puppet any more") return end
    local f, addr = M.fired[key], a:GetAddress()
    if not f or f.slot ~= p.slot or f.addr ~= addr then
        -- After this puppet from now on: its abilities, to tell their shots apart.
        M.forgetShots(key, "turned to another player")
        f = { slot = p.slot, addr = addr, ab = {}, n = {} }
        for tag, field in pairs(M.SHOT.ABILITIES) do
            pcall(function()
                local c = a[field]
                if c and c:IsValid() then f.ab[c:GetAddress()] = tag end
            end)
        end
        if next(f.ab) == nil then return end
        M.fired[key], M.firedAt[addr] = f, key
        M.listenShots()
        return
    end
    for tag, shots in pairs(f.n) do
        f.n[tag] = nil
        pcall(function()
            local c = a[M.SHOT.ABILITIES[tag]]
            if not (c and c:IsValid()) then return end
            local w = c.WeaponData
            local dmg, spread, d = w.Attack.Damage, w.DirectionVariance, dist(al, p.at)
            local sum = dmg * shots * M.hitShare(spread, d)
            log.debug("npc: %s shot %d times at player %d, %.1f m, %.2f damage each, spread %.3f: %.2f sent", key, shots, p.slot,
                d / 100, dmg, spread, sum)
            if sum <= 0 then return end
            net.sendTo(p.slot, "npcbite", key, string.format("%.2f", sum), f1(al.X), f1(al.Y), f1(al.Z), p.slot, tag)
        end)
    end
end

local function hunt()
    if now() - lastHunt < HUNT_EVERY then return end
    lastHunt = now()
    -- Every puppet in the world, in slot order: equally good ones go to the lower slot.
    local dolls = {}
    if M.peers then
        M.peers.each(function(slot, doll)
            -- Only the players of this zone: the others' creatures are run in their leader's game.
            local z = package.loaded.zone
            if z and not z.mate(slot) then return end
            pcall(function()
                dolls[#dolls + 1] = { slot = slot, doll = doll, addr = doll:GetAddress(), at = doll:K2_GetActorLocation(),
                    wet = inWater(doll, M.peers.swims and M.peers.swims(slot)) }
            end)
        end)
    end
    -- No shot is kept for a creature that is gone or dead, or with no puppet left.
    for key in pairs(M.fired) do
        local a, hs = npcs[key], healthSeen[key]
        if #dolls == 0 or not (a and a:IsValid()) or (hs and hs.h and hs.h <= 0) then M.forgetShots(key, "is gone or dead") end
    end
    if #dolls == 0 and next(huntTarget) == nil then return end
    local me = localPC().Pawn
    local meAt = me and me:IsValid() and me:K2_GetActorLocation()
    local ml
    if meAt then
        -- EMovementMode 1: walking.
        local okW, walks = pcall(function() return me.CharacterMovement.MovementMode == 1 end)
        ml = inWater(me, not (okW and walks) and nil)
    end
    for key, a in pairs(npcs) do
        if ownerSlot(key) ~= M.boss() then goto continue end
        pcall(function()
            if not a:IsValid() then return end
            -- A dead one hunts nobody: the laser shark killed at 23:01 was set
            -- on a player again every few seconds (host log 2026-12-14).
            local hs = healthSeen[key]
            if hs and hs.h and hs.h <= 0 then
                huntTarget[key], lastBite[key] = nil, nil
                return
            end
            local al = a:K2_GetActorLocation()
            local c = a.Controller
            -- A ball robot walks, however deep the hall it is in lies.
            M.lockOf(key, a)
            local aquatic = al.Z <= WATER_Z and not M.isBall[key]
            -- The flying creatures keep 80-130 m up and 140 m off (bench 2026-11-27);
            -- neither they nor the rolling enemy have a melee ability.
            local melee = a.EnableMeleeAbility
            local hits = provokedAt[key]
            local target = c and c:IsValid() and targetOf(c)
            local targetAddr = target and target:GetAddress()
            local onHost = meAt and targetAddr and targetAddr == me:GetAddress()
            -- After any puppet: it may turn to a nearer player, as it would from the host.
            local onDoll = false
            if targetAddr then
                for _, p in ipairs(dolls) do
                    if p.addr == targetAddr then onDoll = true break end
                end
            end
            M.countShots(key, a, targetAddr, dolls, al)
            local cur = huntTarget[key]
            local best, bestD, bestProvoked, curP, curD, curProvoked
            for _, p in ipairs(dolls) do
                local dl = aquatic and p.wet or (not aquatic and p.at)
                local d = dl and dist(al, dl)
                if d and d <= (aquatic and HUNT_RADIUS or LAND_RADIUS) then
                    local provoked = hits ~= nil and now() - (hits[p.slot] or -1e9) <= PROVOKED_SECONDS
                    local wanted
                    if aquatic then
                        -- The host in the water and nearer: the shark's own choice stands.
                        wanted = provoked and not (ml and dist(al, ml) < d)
                    else
                        local nearer = not meAt or dist(al, meAt) > d
                        wanted = (provoked or onHost or onDoll) and (nearer or provoked)
                    end
                    if wanted then
                        if p.slot == cur then curP, curD, curProvoked = p, d, provoked end
                        if not best or (provoked and not bestProvoked) or (provoked == bestProvoked and d < bestD) then
                            best, bestD, bestProvoked = p, d, provoked
                        end
                    end
                end
            end
            if best and curP and best.slot ~= cur and curProvoked == bestProvoked and curD <= bestD + HUNT_STICK then
                best, bestD = curP, curD
            end
            if not best then
                if cur then
                    huntTarget[key], lastBite[key] = nil, nil
                    -- Back to the host when it was turned to a puppet: the host's AI
                    -- may not pick its target again by itself.
                    if fromHost[key] and onDoll and meAt then c:SetCurrentTarget(me) end
                    fromHost[key] = nil
                    log.debug("npc: %s leaves player %d", key, cur)
                end
                return
            end
            if not cur and onHost then fromHost[key] = true end
            if c and c:IsValid() then c:SetCurrentTarget(best.doll) end
            if cur ~= best.slot then
                huntTarget[key] = best.slot
                log.debug("npc: %s chases player %d (%.1f m, %s)", key, best.slot, bestD / 100, aquatic and "water" or "land")
            end
            if melee and bestD <= a:GetMeleeAttackRange() + BITE_SLACK and now() - (lastBite[key] or -100) >= BITE_COOLDOWN then
                lastBite[key] = now()
                local dmg = a.MeleeAttack.Damage
                -- To the bitten player only; the slot is in the line as well, so a
                -- bite that went astray hurts nobody else.
                net.sendTo(best.slot, "npcbite", key, f1(dmg), f1(al.X), f1(al.Y), f1(al.Z), best.slot)
                log.debug("npc: %s bites player %d (%.0f) at %.1f m", key, best.slot, dmg, bestD / 100)
            end
        end)
        ::continue::
    end
end

-- Guest --------------------------------------------------------------------

-- Their own numbers by path, for a guest that comes to lead a zone of its own
-- (zone.lua), whose spawners run again. A field: the chunk is at Lua's limit
-- of locals.
M.stoppedSpawners = {}
local function stopSpawners()
    local ok, found = pcall(native.all, "VoyageNPCSpawnerActor", 0x10)
    for _, s in ipairs((ok and found) or {}) do
        pcall(function()
            if s:IsValid() and (s.MaxSpawn ~= 0 or s.ToSpawn ~= 0) then
                local p = pathOf(s)
                local was = M.stoppedSpawners[p] or { s.MaxSpawn, s.ToSpawn }
                M.stoppedSpawners[p] = was
                s.MaxSpawn, s.ToSpawn = 0, 0
                was.at, was.loc = now(), s:K2_GetActorLocation()     -- M.sprang
            end
        end)
    end
end
function M.resumeSpawners()
    local n = 0
    for p, was in pairs(M.stoppedSpawners) do
        pcall(function()
            local s = StaticFindObject(p)
            if s and s:IsValid() and s.MaxSpawn == 0 and s.ToSpawn == 0 then
                s.MaxSpawn, s.ToSpawn = was[1], was[2]
                n = n + 1
            end
        end)
    end
    M.stoppedSpawners = {}
    if n > 0 then log("npc: %d own spawners running again", n) end
end

-- The copy is moved by the mod: no AI, no movement of its own.
-- What a fresh copy gets later: a summoned NPC has no controller and no
-- simulating parts at first, and they come a few frames on. Calmed only at
-- once, half the ram sharks and rolling enemies kept their AI and physics,
-- sank away from where the mod placed them and were gone after 20-25 s: the
-- guest did not see the sharks ramming the host's boat, which stopped at an
-- "invisible wall" (user 2026-12-12). So a copy is calmed again every EVERY
-- s for SECONDS after it was tamed.
M.SETTLE = { SECONDS = 5, EVERY = 1, at = {} }   -- at: address -> { since, next }; mirror runs once a second

-- The controller's state tree is a component with a tick of its own: left on
-- it could have a copy that has its data (M.equip) shoot by itself.
function M.brain(c, on)
    pcall(function()
        local b = c.StateTreeAI
        if b and b:IsValid() then b:SetComponentTickEnabled(on) end
    end)
end

-- AI and physics off; the parts switched off now, nil when nothing was on.
function M.calm(a)
    local parts = {}
    pcall(function()
        local c = a.Controller
        if c and c:IsValid() and c:IsActorTickEnabled() then
            pcall(function() c:StopMovement() end)
            c:SetActorTickEnabled(false)
            M.brain(c, false)
            parts[#parts + 1] = "ai off"
        end
    end)
    pcall(function()
        for _, e in ipairs(a:K2_GetComponentsByClass(StaticFindObject("/Script/Engine.PrimitiveComponent")) or {}) do
            local c = e
            pcall(function() c = e:get() end)
            if c:IsSimulatingPhysics(FName("None")) then
                c:SetSimulatePhysics(false)
                parts[#parts + 1] = "physics off on " .. c:GetFName():ToString()
            end
        end
    end)
    return #parts > 0 and parts or nil
end

-- A copy tamed less than SETTLE.SECONDS ago, calmed again when due.
function M.settle(a, key)
    local S = M.SETTLE
    local addr = a:GetAddress()
    local e = S.at[addr]
    if not e then return end
    local t = now()
    if t - e.since > S.SECONDS then S.at[addr] = nil return end
    if t < e.next then return end
    e.next = t + S.EVERY
    local parts = M.calm(a)
    if parts then log("npc: %s came alive after %.1f s (%s)", key, t - e.since, table.concat(parts, ", ")) end
end

-- A companion (the game's VoyageCompanionCharacter: the teddy a player builds)
-- moves itself in its own tick, not through a movement component: it drives
-- its capsule by physics, falls into a ragdoll when it loses its footing or
-- its power, and its controller teleports it to its leader. A copy has no
-- leader and no battery here (0 where the host's read 0.76), and that tick
-- worked against the mod's placing: the host built two teddies, and each
-- guest's copy powered down after the game's PowerGraceTime (2.5 s, read
-- live; "came alive after 3.1 s", its mesh simulating). From then on one lay
-- at the world's origin, 6844 m from the host's, and the other stayed where
-- its body fell while the boat moved on (user 2026-12-19, 02:03, both
-- guests' logs). So a companion's copy does not tick (the game's template,
-- battery 0 and not ticking, is not powered down either); its mesh animates
-- by its own component.
-- Every companion another game runs, not only a copy made here: a guest plays
-- in the host's save, and the host's teddy in it is that guest's own actor,
-- no copy. Its tick stayed on (the tame line had no "its own tick off"), and
-- at one guest it lay in the water, 13 m from the host's on the boat and
-- drifting on to 36 m in seven minutes, while the other guest had it on the
-- boat (report 20261219-223715).
-- Told by the game's base class, whatever companions the game has.
M.COMPANION = "/Script/Voyage.VoyageCompanionCharacter"
function M.stillCompanion(a, on)
    local ok, done = pcall(function()
        local cls = StaticFindObject(M.COMPANION)
        if not (cls and cls:IsValid() and a:IsA(cls)) then return false end
        a:SetActorTickEnabled(on == true)
        return true
    end)
    return ok and done
end

local function tame(a, key)
    local addr = a:GetAddress()
    if tamed[addr] then return end
    tamed[addr] = now()
    M.SETTLE.at[addr] = { since = now(), next = now() + M.SETTLE.EVERY }
    -- A summoned copy may have a life span (the angel was gone after 61 s,
    -- summoned anew each minute): it lives as long as the host's does.
    if copyOf[addr] then pcall(function() a:SetLifeSpan(0) end) end
    -- A summoned copy appears in front of this player and stayed there, AI
    -- and physics on, until it was placed: the guest saw a rolling enemy on
    -- the boat in open sea that the host did not have there (user
    -- 2026-12-12). Hidden until placeCopy puts it where the host's is.
    if copyOf[addr] then pcall(function() a:SetActorHiddenInGame(true) end) end
    local parts = {}
    pcall(function()
        local c = a.Controller
        if c and c:IsValid() then
            pcall(function() c:StopMovement() end)
            c:SetActorTickEnabled(false)
            M.brain(c, false)
            parts[#parts + 1] = "ai off"
        end
    end)
    pcall(function() a.CharacterMovement:SetComponentTickEnabled(false) parts[#parts + 1] = "movement off" end)
    if M.stillCompanion(a, false) then parts[#parts + 1] = "a companion: its own tick off" end
    -- The rolling enemy (BP_NPC_RollerBoi_ProcWalk_C) moves by physics, not a movement
    -- component: its copy kept simulating against the mod's placing and flickered at
    -- the guest (user 2026-11-24).
    pcall(function()
        local n = 0
        for _, e in ipairs(a:K2_GetComponentsByClass(StaticFindObject("/Script/Engine.PrimitiveComponent")) or {}) do
            local c = e
            pcall(function() c = e:get() end)
            if c:IsSimulatingPhysics(FName("None")) then
                c:SetSimulatePhysics(false)
                n = n + 1
            end
        end
        if n > 0 then parts[#parts + 1] = string.format("physics off on %d parts", n) end
    end)
    -- Moved with K2_TeleportTo (boat.moveActor), which refused the copy near
    -- the sea floor (encroaching world geometry) 10-25 % of the time; the copy
    -- needs no collision with the world (channels 0 WorldStatic, 1 WorldDynamic).
    -- Nor with physics bodies and vehicles (5, 6, 7): moved into the guest's
    -- boat hull every frame it pushed the boat, which shook while the host's
    -- lay still (shark near the boat, 2026-11-18).
    for _, c in ipairs({ a.CapsuleComponent, a.Mesh }) do
        pcall(function()
            for _, ch in ipairs({ 0, 1, 5, 6, 7 }) do c:SetCollisionResponseToChannel(ch, 0) end
        end)
    end
    -- A summoned copy has no NPC component and no health (0 of 0); damage on
    -- it crashed the game (2026-11-16), so nothing may hit it.
    local h, m = {}, {}
    local okH, has = pcall(function() return a:GetHealth(h, m) and (m.MaxHealth or 0) > 0 end)
    if not (okH and has) then
        pcall(function() a:SetActorEnableCollision(false) end)
        parts[#parts + 1] = "lifeless: no collision"
    end
    -- Ended by the game before it was tamed (most lost copies, 2026-12-14).
    pcall(function() if a:IsActorBeingDestroyed() then parts[#parts + 1] = "already being destroyed by the game" end end)
    if log.debugOn then log.debug("npc: %s controlled by host (%s)", key, table.concat(parts, ", ")) end
end

untame = function(a, key)
    local addr = a:GetAddress()
    if not tamed[addr] then return end
    tamed[addr] = nil
    M.SETTLE.at[addr] = nil
    pcall(function()
        local c = a.Controller
        if c and c:IsValid() then c:SetActorTickEnabled(true) M.brain(c, true) end
    end)
    pcall(function() a.CharacterMovement:SetComponentTickEnabled(true) end)
    M.stillCompanion(a, true)
    for _, c in ipairs({ a.CapsuleComponent, a.Mesh }) do
        pcall(function()
            c:SetCollisionResponseToChannel(0, 2)
            c:SetCollisionResponseToChannel(1, 2)
        end)
    end
    log.debug("npc: %s controlled here (ai on)", key)
end

-- quiet: the caller logs its own line.
local function hide(a, key, quiet)
    local addr, full = a:GetAddress(), a:GetFullName()
    if M.hiddenHere(addr, full) then return end
    -- The actor, and whether it was this game's own (a copy is hidden quietly):
    -- an own one is shown again when this game leads its zone (M.setRole).
    -- name: whose mark this is (M.hiddenHere).
    hidden[addr] = { k = native.hold(a), own = not quiet, name = full }
    pcall(function() if a.Controller and a.Controller:IsValid() then a.Controller:SetActorTickEnabled(false) end end)
    pcall(function() a:SetActorTickEnabled(false) end)
    pcall(function() a:SetActorEnableCollision(false) end)
    pcall(function() a:SetActorHiddenInGame(true) end)
    if not quiet then log.debug("npc: own %s does not exist on host, hidden", key) end
end

-- The copy found by its path, kept (P19): StaticFindObject per copy per
-- frame was most of a copy's frame cost. Checked with IsValid each call, and
-- looked up by path again every COPY_RECHECK s and whenever it is not valid,
-- comparing addresses, so an actor made anew in the same place is followed.
local COPY_RECHECK = 1
local copyObj = {}          -- key -> { path, a, addr, at }
-- .a is a hold (native.heldFields): read every frame, and a copy the game
-- frees between two frames must answer nil, not be asked IsValid.
local copyEntry = native.heldFields("a")

-- A weak handle in the DLL on each copy, taken when it is made (native.keep).
-- Copies were lost 34 and 42 times in a quarter of an hour at the guests and
-- summoned anew each time (reports 20261214-235907): looked up by path, the
-- copy was "no longer there" a second to a minute after it was made, and the
-- lookup by address never found a renamed one (no "is now named" line in any
-- report since 2026-12-12). The handle follows the actor whatever its name;
-- when it answers nil the game has really removed the copy, and the log says
-- so with the copy's age, instead of guessing.
M.copyHandle = {}           -- host key -> { h, born, tag }
function M.dropHandle(key)
    local e = M.copyHandle[key]
    M.copyHandle[key] = nil
    if e then
        native.unwatchEnd(e.tag)
        native.release(e.h)
    end
end

-- How a copy is made, and what happens when the game ends it.
--
-- Every loss of a copy fell on the game's garbage collection, every 61 s, for
-- all copies at once, whatever their age (reports 20261214-235907: 23:54:42,
-- 55:43, 56:44, 57:46, 58:47): the game had ended them earlier, most before
-- they were tamed (no controller, nothing simulating at 0.5 s), and the mod
-- learned of it only when the object was freed. Until then it took the ended
-- actor for the copy and placed nothing (M.frame leaves an actor being
-- destroyed alone): the guests did not see the host's creatures for up to a
-- minute each time, 76 times in a quarter of an hour.
--   native: the copy is made by the DLL (native.spawn) where the host's
--     creature is, not summoned in front of the player and moved later.
--   settings: set before the copy begins play. InitialLifeSpan 0: it lives
--     as long as the host's does (SetLifeSpan(0) in tame came half a second
--     after it began play). The AI is left as the game sets it and switched
--     off by tame as before: whether a creature without any controller
--     stays is not known.
--   The DLL tells when a copy ends play (native.watchEnd), with the reason
--     and the calls it happened in: the copy is forgotten at once and made
--     anew after RETRY_FIRST s, twice as long after each end in a row, at
--     most RETRY_MAX s (a copy the game ends at once would be made every
--     tick otherwise; 60 s is how often a lost copy was made anew before).
--     A copy that lived LIVED s starts the row over.
M.COPY = { native = true, settings = "InitialLifeSpan:f32=0", RETRY_FIRST = 2, RETRY_MAX = 60, LIVED = 60 }
M.copyEnds = {}             -- host key -> { n, wait, nextAt }

function M.copyDue(key)
    local b = M.copyEnds[key]
    return not (b and now() < b.nextAt)
end

function M.copyEnded(key, e, reason, text)
    if M.copyHandle[key] ~= e then return end
    if M.wreckEnded(key, text) then
        e.tag = nil
        M.dropHandle(key)
        M.forgetCopy(key)
        M.copyEnds[key] = nil
        return
    end
    local C = M.COPY
    local age = now() - e.born
    local b = M.copyEnds[key] or { n = 0 }
    b.n = age >= C.LIVED and 1 or b.n + 1
    b.wait = math.min(C.RETRY_FIRST * 2 ^ (b.n - 1), C.RETRY_MAX)
    b.nextAt = now() + b.wait
    M.copyEnds[key] = b
    log("npc: the game ended the copy of %s %.1f s after it was made (%s; in: %s); a new one in %.0f s",
        key, age, native.END_REASON[reason] or tostring(reason), text, b.wait)
    e.tag = nil
    M.dropHandle(key)
    M.forgetCopy(key)
end

-- A tamed copy the host no longer lists (its NPC died and the wreck went, or
-- it went inactive or was removed there): placed by nobody, it stood frozen
-- and visible for the rest of the world. Let go after COPY_GRACE: hidden,
-- and its key, when it comes back, gets a new copy (not taken for a wreck).
local function release(a, key)
    local addr = a:GetAddress()
    if now() - tamed[addr] <= COPY_GRACE then return end
    local hostKey = copyOf[addr] or key
    hide(a, key, true)
    tamed[addr], copyOf[addr] = nil, nil
    M.SETTLE.at[addr] = nil
    if copies[hostKey] then copies[hostKey], copyObj[hostKey] = nil, nil end
    M.dropHandle(hostKey)
    deadKeys[hostKey] = nil
    log.debug("npc: copy of %s missing on host for %.0f s, hidden", hostKey, COPY_GRACE)
end

-- The live actor of the key's class at addr, or nil. One FindObjects, only
-- when a copy's path stopped answering (rare).
function M.findByAddr(key, addr)
    local r = remote[key]
    local cls = r and r.class and (r.class:match("%.([^%.]+)$") or r.class)
    if not cls then return nil end
    local ok, found = pcall(FindObjects, 0, cls, "", 0, 0x10, false)
    for _, x in ipairs((ok and found) or {}) do
        if x:GetAddress() == addr and x:IsValid() then return x end
    end
end

localFor = function(key)
    local path = copies[key]
    if path then
        local c = copyObj[key]
        if c and c.path == path and now() - c.at < COPY_RECHECK then
            local ca = c.a
            if ca then return ca end
        end
        local a = StaticFindObject(path)
        if a and a:IsValid() then
            local addr = a:GetAddress()
            if not (c and c.path == path and c.addr == addr and c.a) then
                c = copyEntry({ path = path, a = a, addr = addr })
                copyObj[key] = c
            end
            c.at = now()
            return a
        end
        -- Not under its path any more: the game renames an actor it gives a
        -- save id (BP_NPC_Shark_C_2147478327 -> BP_NPC_Shark_C-5845...). The
        -- copy was lost about once a minute, a new one summoned, and the old one
        -- stayed tamed where it was last placed: the guest saw the shark far
        -- off while the host's swam at the boat (user 2026-12-04). Found again
        -- by its address among the actors of its class, without touching the
        -- old handle (it may be freed).
        local e = M.copyHandle[key]
        local held = e and native.get(e.h)
        if held and held:IsValid() then
            local newPath = pathOf(held)
            copies[key] = newPath
            copyObj[key] = copyEntry({ path = newPath, a = held, addr = held:GetAddress(), at = now() })
            copyOf[held:GetAddress()] = key
            log.debug("npc: copy of %s followed by its handle, now %s (was %s)", key, newPath, path)
            return held
        end
        local found = c and copyOf[c.addr] == key and M.findByAddr(key, c.addr)
        if found then
            local newPath = pathOf(found)
            copies[key] = newPath
            copyObj[key] = copyEntry({ path = newPath, a = found, addr = c.addr, at = now() })
            log.debug("npc: copy of %s is now named %s", key, newPath)
            return found
        end
        if e then
            log("npc: copy of %s was removed by the game %.1f s after it was made (%s)", key, now() - e.born, path)
        else
            log.debug("npc: copy of %s no longer exists (%s)", key, path)
        end
        M.dropHandle(key)
        M.forgetCopy(key)
    end
    local a = npcs[key]
    if a and a:IsValid() then
        -- A summoned copy gets a save id of its own in this game, which can be
        -- the id of another of the host's NPCs (the games hand out new ids in
        -- step, props.lua): the copy made for one key is not the actor of another.
        local made = copyOf[a:GetAddress()]
        if made and made ~= key then return nil end
        return a
    end
end

-- The key has no copy any more: its tables, and what was kept by the old
-- copy's address (a new actor may get that address).
function M.forgetCopy(key)
    copyObj[key], copies[key] = nil, nil
    for addr, k in pairs(copyOf) do
        if k == key then copyOf[addr], tamed[addr], M.SETTLE.at[addr], M.WRECK.at[addr] = nil, nil, nil, nil end
    end
end

-- A fresh copy has no health (0 of 0): that is put in by InitializeNPC with the
-- creature's data, along with the rest (game file, 5e2e7e0); made by the mod a copy had none, so its
-- collision was switched off (tame) and no guest could hurt it: two ball robots
-- took damage from the host only (user 2026-12-15). Before tame: the call may
-- give the copy another AI controller. The function belongs to an interface,
-- which the actor does not list: called by its own path.
M.INIT = "/Script/Voyage.VoyageNPCInterface:InitializeNPC"
function M.initialize(a, path)      -- nil, or why it has no health
    local ok, why = pcall(function()
        if healthOf(a) then return nil end
        if not path then return "the leader sent no data" end
        local d = StaticFindObject(path)
        if not (d and d:IsValid()) then
            pcall(LoadAsset, path)
            d = StaticFindObject(path)
        end
        local fn = StaticFindObject(M.INIT)
        if not (d and d:IsValid()) then return "no data " .. path end
        if not (fn and fn:IsValid()) then return "no InitializeNPC" end
        a:CallFunction(fn, d)
        if not healthOf(a) then return "still none after InitializeNPC" end
        log.debug("npc: set up with %s, health %.0f", path:match("[^.]+$") or path, healthOf(a))
    end)
    if not ok or why then return tostring(why) end
end
function M.equip(key, a)
    local why = M.initialize(a, remote[key] and remote[key].data)
    if why then log.warn("npc: copy of %s has no health, guests cannot hurt it: %s", key, why) end
end

-- The new actor is the key's copy from now on.
function M.adopt(key, a, how)
    copies[key] = pathOf(a)
    copyOf[a:GetAddress()] = key
    M.dropHandle(key)
    local h = native.keep(a)
    if h then
        local e = { h = h, born = now() }
        M.copyHandle[key] = e
        e.tag = native.watchEnd(a, function(reason, text) M.copyEnded(key, e, reason, text) end)
    end
    M.equip(key, a)
    tame(a, key)
    if log.debugOn then log.debug("npc: copy of %s created%s: %s", key, how or "", pathOf(a)) end
end

local function adoptSummon()
    local p = pending
    if not p or now() - p.t < 0.5 then return end
    local ok, found = pcall(FindObjects, 0, p.className, "", 0, 0x10, false)
    for _, a in ipairs((ok and found) or {}) do
        if a:IsValid() and not p.before[a:GetAddress()] then
            pending = nil
            M.adopt(p.key, a)
            return
        end
    end
    if now() - p.t > 5 then log("npc: summon %s gave no actor", p.className) pending = nil end
end

-- A copy of the host's creature r: by the DLL at the creature's place, or
-- summoned as before (adopted half a second later by adoptSummon) when the
-- DLL cannot.
function M.makeCopy(key, r)
    local className = r.class:match("%.([^%.]+)$") or r.class
    local cls = StaticFindObject(r.class)
    if not (cls and cls:IsValid()) then
        pcall(LoadAsset, (r.class:gsub("_C$", "")))
        cls = StaticFindObject(r.class)
    end
    local last = r.buf[#r.buf]
    if M.COPY.native and native.spawnOn and cls and cls:IsValid() and last and last.x and last.y and last.z then
        local okS, a, why = pcall(function()
            return native.spawn(localPC().Pawn, cls, { X = last.x, Y = last.y, Z = last.z },
                { Pitch = last.pitch or 0, Yaw = last.yaw or 0, Roll = last.roll or 0 }, M.COPY.settings)
        end)
        if okS and a and a:IsValid() then
            log.debug("npc: creating copy of host's %s (%s) by the DLL", key, className)
            M.adopt(key, a, why == "settings" and " by the DLL, as the game sets it" or " by the DLL")
            return
        end
        if not M.copyNoted then
            M.copyNoted = true
            log("npc: the DLL made no copy of %s (%s); summoned as before", className, tostring(okS and why or a))
        end
    end
    local before = {}
    local ok, found = pcall(FindObjects, 0, className, "", 0, 0x10, false)
    for _, x in ipairs((ok and found) or {}) do before[x:GetAddress()] = true end
    pending = { key = key, className = className, before = before, t = now() }
    console("summon " .. className)
    log.debug("npc: creating copy of host's %s (%s)", key, className)
end

-- A trap this player set off (user 2026-12-15: laser barriers that let robots
-- out worked for the host only). It does go off here, but the robots it made
-- were this game's own, which the leader does not have, and were hidden within
-- a second (reports: two here at 21:33:25, the host's at 21:33:37 when the host
-- walked through). So the leader is told and makes them for everyone (npcspring).
-- Only what a trap here can have made:
--  * a walking robot: animals come from the world's spawners, which the leader
--    runs, and slip through here before they are stopped;
--  * within NEAR cm: the player has just walked into the trap;
--  * not near a spawner stopped a moment ago: those are the leader's as well;
--  * not in the first SETTLE s as a follower: that is what the save brought.
M.SPRING = { NEAR = 4000, SPAWNER = 3000, JUST = 10, SETTLE = 30, SAME = 800 }
M.followSince = nil
function M.sprang(key, a)
    local S = M.SPRING
    M.lockOf(key, a)
    if not M.isBall[key] or not M.followSince or now() - M.followSince < S.SETTLE then return end
    local l, me = a:K2_GetActorLocation(), localPC().Pawn
    if not (me and me:IsValid()) or dist(l, me:K2_GetActorLocation()) > S.NEAR then return end
    for _, s in pairs(M.stoppedSpawners) do
        if s.loc and now() - s.at < S.JUST and dist(l, s.loc) < S.SPAWNER then return end
    end
    local data = M.dataPath(key, a)
    if data == "" then log.debug("npc: %s came out here, but has no data to tell the leader", key) return end
    net.sendTo(M.boss(), "npcspring", pathOf(a:GetClass()), data, f1(l.X), f1(l.Y), f1(l.Z), f1(a:K2_GetActorRotation().Yaw))
    log.debug("npc: a trap here let %s out, the leader is told", key)
end

-- Leader: a guest's trap let a robot out. Several guests in one room tell of
-- the same robot, each its own: none is made while the one made there lives.
M.sprung = {}                -- { x, y, class, h = native handle, key }
function M.spring(class, data, l, yaw, from)
    for i = #M.sprung, 1, -1 do
        local e = M.sprung[i]
        local a = native.get(e.h)
        local okH, h = pcall(function() return a and a:IsValid() and healthOf(a) end)
        if not (okH and h and h > 0) then
            native.release(e.h)
            table.remove(M.sprung, i)
        elseif e.class == class and math.sqrt((e.x - l.X) ^ 2 + (e.y - l.Y) ^ 2) < M.SPRING.SAME then
            log.debug("npc: player %s's trap: the robot there is out already (%s)", tostring(from), e.key)
            return
        end
    end
    local a, key = M.makeReal(class, data, l, yaw, string.format("player %s's trap", tostring(from)))
    if not a then return end
    M.sprung[#M.sprung + 1] = { x = l.X, y = l.Y, class = class, h = native.keep(a), key = key }
    -- It goes for the one who set it off.
    if from then provokedAt[key] = { [from] = now() } end
    log.debug("npc: player %s's trap let %s out", tostring(from), key)
end

-- Leader: a creature of this game's own for what a guest's game made (a
-- trap's robot, a built companion), set up with its data like the game's
-- own. what: for the log. Returns the actor and its key, or nil.
function M.makeReal(class, data, l, yaw, what)
    local cls = StaticFindObject(class)
    if not (cls and cls:IsValid()) then
        pcall(LoadAsset, (class:gsub("_C$", "")))
        cls = StaticFindObject(class)
    end
    local ok, a, why = pcall(function() return native.spawn(localPC().Pawn, cls, l, { Pitch = 0, Yaw = yaw, Roll = 0 }, "") end)
    if not (ok and a and a:IsValid()) then
        log.warn("npc: %s: nothing made: %s", what, tostring(ok and why or a))
        return nil
    end
    local bad = M.initialize(a, data)
    if bad then
        -- Without its data it has no health and nobody could ever kill it.
        log.warn("npc: %s: it could not be set up (%s), removed", what, bad)
        M.removeActor(a)
        return nil
    end
    return a, keyOf(a)
end

-- A creature a player built from a blueprint (a teddy) is that player's
-- own: the game makes it follow its builder, so it has to live in the
-- builder's game. The creatures here are the leader's: the builder's teddy
-- was one the leader does not have and was hidden within a second ("own
-- id-... does not exist on host, hidden"), the other games made none
-- ("is not a module, not created"), and when its builder led an area alone
-- it was there again until the host came (user 2026-12-19, twice).
-- So a companion of this game's own that the leader does not have is
-- claimed (npcmine): it stays as it is here, this game runs it and sends
-- where it is like a creature handed over to it, and every other game,
-- the leader's too, shows a copy that follows those lines.
-- Told by the game's class for a companion, no list of names. Its key
-- carries the owner's slot: two games give new things the same ids.
-- The host, whose world the save is, says no when it has a companion of
-- that id itself (npcnot): then it is the host's, seen late here.
M.owned, M.ownKey, M.claimed, M.ownSaid = {}, {}, {}, -100   -- key -> slot; actor address -> key; raw key -> false
function M.claimOwn(key, a)
    if M.owned[key] == mySlot() then return true end
    if M.claimed[key] == false then return false end
    -- Claimed, and still under its plain key until the next scan.
    local had = M.ownKey[a:GetAddress()]
    if had and M.owned[had] == mySlot() then return true end
    local ok, data = pcall(function()
        local cls = StaticFindObject(M.COMPANION)
        if not (cls and cls:IsValid() and a:IsA(cls)) then return nil end
        return M.dataPath(key, a)
    end)
    if not (ok and data and data ~= "") then M.claimed[key] = false return false end
    local mine = string.format("o%d_%s", mySlot(), key)
    M.ownKey[a:GetAddress()] = mine
    M.owned[mine], owner[mine], classOf[mine], M.dataOf[mine] = mySlot(), mySlot(), pathOf(a:GetClass()), data
    net.send("npcmine", mine)
    log("npc: %s is a companion made in this game: mine, it stays here and the others get a copy (%s)", key, mine)
    return true
end
-- Said again every LIST_SECONDS, like the leader's list: for who joins later.
function M.sayOwn()
    if now() - M.ownSaid < LIST_SECONDS then return end
    M.ownSaid = now()
    for key, slot in pairs(M.owned) do
        if slot == mySlot() then net.send("npcmine", key) end
    end
end
function M.dropOwned(key, why)
    local slot = M.owned[key]
    M.owned[key], owner[key], remote[key] = nil, nil, nil
    if slot == mySlot() then
        for addr, k in pairs(M.ownKey) do if k == key then M.ownKey[addr] = nil end end
        M.claimed[(key:gsub("^o%d+_", ""))] = false
    else
        local a = localFor(key)
        if a then pcall(M.removeActor, a) end
        M.dropHandle(key)
        M.forgetCopy(key)
    end
    log("npc: companion %s of player %s: %s", key, tostring(slot), why)
end
function M.heardOwn(key, from)
    if from == mySlot() then return end
    if net.me == net.HOST then
        local okH, has = pcall(function()
            local pr, id = package.loaded.props, key:match("^o%d+_id(.+)$")
            local pc = id and pr and pr.findByIdNow and pr.findByIdNow(id)
            local a = pc and pc:IsValid() and pc:GetOwner()
            local cls = StaticFindObject(M.COMPANION)
            return a and a:IsValid() and cls and cls:IsValid() and a:IsA(cls) and not copyOf[a:GetAddress()]
        end)
        if okH and has then
            net.send("npcnot", key)
            log("npc: player %s claims companion %s, which this world has itself: told so", tostring(from), key)
            return
        end
    end
    if M.owned[key] ~= from then
        M.owned[key], owner[key] = from, from
        log("npc: companion %s is player %s's own: shown here as a copy", key, tostring(from))
    end
end
-- Copies of the other players' companions, in every game that is not the
-- owner's. wanted: for a follower's sweep below.
function M.mirrorOwned(wanted)
    for key, slot in pairs(M.owned) do
        if slot ~= mySlot() then
            local r = remote[key]
            local a = localFor(key)
            if a then
                tame(a, key)
                if deadKeys[key] then M.wreckDies(key, a) end
                if tamed[a:GetAddress()] then
                    tamed[a:GetAddress()] = now()
                    pcall(M.settle, a, key)
                end
                wanted[a:GetAddress()] = true
            elseif r and r.class and not pending and M.copyDue(key) then
                M.makeCopy(key, r)
            end
        end
    end
end

local function mirror()
    stopSpawners()
    adoptSummon()
    -- Loaded here, in the tick: followHealth runs in the frame hook, where a
    -- LoadAsset kills the game (inbox.lua, FRAME_KINDS).
    damageType(true)
    local wanted = {}
    if next(M.owned) then
        local okO, errO = pcall(M.mirrorOwned, wanted)
        if not okO then log.error("npc: companions of others: %s", tostring(errO)) end
    end
    if not hostList then return end
    for key in pairs(hostList) do
        local r = remote[key]
        local a = localFor(key)
        if a then
            if iOwn(key) then (deadKeys[key] and M.ownWreck or untame)(a, key) else
                tame(a, key)
                if deadKeys[key] then M.wreckDies(key, a) end
            end
            if tamed[a:GetAddress()] then
                tamed[a:GetAddress()] = now()
                pcall(M.settle, a, key)
            end
            wanted[a:GetAddress()] = true
        elseif r and r.class and not pending and M.copyDue(key) and not M.wreckApart(key, r) then
            -- r.class: a line with the class has come (every LIST_SECONDS).
            M.makeCopy(key, r)
        end
    end
    for key, a in pairs(npcs) do
        if not wanted[a:GetAddress()] then
            local okC, mine = pcall(M.claimOwn, key, a)
            if okC and mine then
                wanted[a:GetAddress()] = true
            elseif tamed[a:GetAddress()] then pcall(release, a, key)
            else
                if not hidden[a:GetAddress()] then
                    local ok, err = pcall(M.sprang, key, a)
                    if not ok then log.error("npc: own creature %s: %s", key, tostring(err)) end
                end
                pcall(hide, a, key)
            end
        end
    end
end

-- Host: who owns each NPC. A guest takes one when near it and nearer than
-- the host by SWITCH_MARGIN; the host takes it back the same way or when that
-- guest is far off. At most one hand-over per NPC every SWITCH_GAP s.
-- With several guests the host decides alone and names the owner by slot: the
-- nearest puppet takes it from the host, and it goes from guest to guest by
-- way of the host.
local HANDOVER = false
local ENGAGE, RELEASE, SWITCH_MARGIN, SWITCH_GAP, OWN_EVERY = 2000, 4000, 300, 5, 0.5
local lastOwn = -100

local function decideOwners()
    if not HANDOVER or now() - lastOwn < OWN_EVERY then return end
    lastOwn = now()
    local me = localPC().Pawn
    if not (M.peers and me and me:IsValid()) then return end
    local ml = me:K2_GetActorLocation()
    for key, a in pairs(npcs) do
        pcall(function()
            if not a:IsValid() or deadKeys[key] then return end
            if now() - (lastSwitch[key] or -100) < SWITCH_GAP then return end
            local al = a:K2_GetActorLocation()
            local dh = dist(al, ml)
            local cur = ownerSlot(key)
            local want, dg = cur, nil
            if cur == net.HOST then
                local _, slot, d = M.peers.nearest(al)
                dg = d
                if slot and d < ENGAGE and d + SWITCH_MARGIN < dh then want = slot end
            else
                local doll = M.peers.puppet(cur)
                dg = doll and dist(al, doll:K2_GetActorLocation()) or math.huge
                if dg > RELEASE or (dh < ENGAGE and dh + SWITCH_MARGIN < dg) then want = net.HOST end
            end
            if want == cur then return end
            owner[key], lastSwitch[key] = want, now()
            -- What the gate kept is from before the hand-over (gate.lua).
            npcGates[key] = nil
            local l, r = al, a:K2_GetActorRotation()
            net.send("npcown", key, want, f1(l.X), f1(l.Y), f1(l.Z), f1(r.Yaw))
            if want ~= net.HOST then tame(a, key) else untame(a, key) end
            -- The positions now come from another game, with another clock.
            remote[key] = nil
            log.debug("npc: %s now owned by %s (that player %.1f m, me %.1f m)", key,
                want ~= net.HOST and ("player " .. want) or "me", (dg or 0) / 100, dh / 100)
        end)
    end
end

-- Towed wrecks (tow.lua): a dead creature hanging on a boat by mooring lines
-- runs in the game that moves the boat. A guest towing a dead shark had a
-- copy of it held where the host's game had it, and the barge swung round it
-- on the line (user 2026-12-17). The leader of the zone (isHost) decides, as
-- it hands creatures over (npcown); dead ones only, which need no AI: the
-- hand-over of living ones stays off (HANDOVER). The new owner's game turns
-- the wreck's ragdoll on and sends its mesh's pose, as the host's game sends
-- a wreck's; the others hold theirs and place it (M.frame, deadKeys). When
-- the line is gone or the boat's mover changes, it goes on to the next or
-- back. AI is never turned on for a wreck (M.ownWreck, not untame).
--
-- Carried wrecks: the same for a dead creature a player carries. Its body is
-- moved by that player's hand and sent like a carried crate (props.lua), and
-- the game that ran the creature moved its own to there and sent that place
-- back as the creature's: the carrier's copy was pulled out of the hand a
-- second later, the two streams drove each other on, and the shark flew off
-- at 8 m/s, 90 m in 14 s, until it lay somewhere else in every game (report
-- 20261219-212202). The leader hands the wreck to the carrier's game while
-- that game's pose stream moves it here (props.streamed), and back when it
-- has come to rest; and no game places a body its own player's hand moves
-- (M.inHand), which holds from the grab on, before the leader's word is here.
M.TOW_EVERY = 0.5
M.towLast = -100
M.towing = {}     -- key -> true: a wreck run here or handed on because a boat tows it or a player carries it
M.HAND_EVERY = 0.1
M.handLast = -100
M.inHand = {}     -- key -> true: its body here is in this player's hand, or watched here to its rest
function M.noteHands()
    if now() - M.handLast < M.HAND_EVERY then return end
    M.handLast = now()
    local pr = package.loaded.props
    local list = pr and pr.movedHere and pr.movedHere()
    if not list then
        if next(M.inHand) ~= nil then M.inHand = {} end
        return
    end
    local set = {}
    for _, addr in ipairs(list) do
        -- A copy is known by the key it was made for; this game's own by its own.
        local key = copyOf[addr]
        if not key then
            for k, a in pairs(npcs) do
                if a:IsValid() and a:GetAddress() == addr then key = k break end
            end
        end
        if key then set[key] = true end
    end
    M.inHand = set
end
function M.deadHere(key)
    if deadKeys[key] then return true end
    local hs = healthSeen[key]
    return hs ~= nil and hs.h ~= nil and hs.h <= 0
end
-- A wreck run here: its ragdoll simulates again and the world blocks it; the
-- AI and movement stay off. Once per tamed actor (tame's mark).
function M.ownWreck(a, key)
    local addr = a:GetAddress()
    if not tamed[addr] then return end
    tamed[addr] = nil
    M.SETTLE.at[addr] = nil
    for _, c in ipairs({ a.CapsuleComponent, a.Mesh }) do
        pcall(function()
            c:SetCollisionResponseToChannel(0, 2)
            c:SetCollisionResponseToChannel(1, 2)
        end)
    end
    local ok, err = pcall(function()
        a.Mesh:SetAllBodiesSimulatePhysics(true)
        a.Mesh:WakeAllRigidBodies()
    end)
    log.debug("npc: %s, a wreck, runs here (ragdoll %s)", key, ok and "on" or tostring(err))
end
function M.decideTowed()
    if now() - M.towLast < M.TOW_EVERY then return end
    M.towLast = now()
    local boat = package.loaded.boat
    if not (boat and boat.controller) then return end
    local want = {}
    for own, bkey in pairs(require("tow").of(boat, now())) do
        if own:sub(1, 1) == "i" then want["id" .. own:sub(2)] = bkey end
    end
    local pr = package.loaded.props
    local carried = pr and pr.streamed and pr.streamed()    -- actor address -> the carrier's slot
    for key, a in pairs(npcs) do
        local bkey = want[key]
        local by = carried and a:IsValid() and carried[a:GetAddress()] or nil
        if (bkey or by or M.towing[key]) and a:IsValid() then
            local cur, target = ownerSlot(key), M.boss()
            -- In a hand before on a line: the hand is what moves it.
            if by and M.deadHere(key) then target = by
            elseif bkey and M.deadHere(key) then target = boat.controller(bkey) or M.boss() end
            if target ~= cur then
                owner[key] = target ~= M.boss() and target or nil
                M.towing[key] = target ~= M.boss() or nil
                npcGates[key], remote[key] = nil, nil
                deadKeys[key] = deadKeys[key] or M.deadHere(key) or nil
                local l, r = a.Mesh:K2_GetComponentLocation(), a:K2_GetActorRotation()
                net.send("npcown", key, target, f1(l.X), f1(l.Y), f1(l.Z), f1(r.Yaw))
                if target == mySlot() then M.ownWreck(a, key) else tame(a, key) end
                log("npc: %s, dead, %s: runs in %s's game", key,
                    by and ("carried by player " .. tostring(by)) or bkey and ("towed by boat " .. bkey) or "no longer towed or carried",
                    target == mySlot() and "this" or ("player " .. tostring(target)))
            end
        end
    end
end

-- Guest: hits on a copy go to the host. The hook only reads the copy's path
-- and the damage; a UObject kept to a later tick has crashed UE4SS.
local DAMAGE_HOOK = "/Script/Voyage.VoyageBaseCharacter:OnTakeAnyDamageHandler"
local damageHooked, dealing = false, false

-- Damage to an NPC without a damage type crashed the game (read 0x118,
-- 2026-11-16), also on a shark with health.
local DAMAGE_TYPE = "/Game/Blueprints/DamageTypes/BP_DamageTypePhysicalForce.BP_DamageTypePhysicalForce_C"
-- mayLoad only from the tick: loading inside the frame hook kills the game.
damageType = function(mayLoad)
    local c = StaticFindObject(DAMAGE_TYPE)
    if not (c and c:IsValid()) and mayLoad then
        pcall(LoadAsset, (DAMAGE_TYPE:gsub("%.[^%.]+$", "")))
        c = StaticFindObject(DAMAGE_TYPE)
    end
    if c and c:IsValid() then return c end
end

-- A copy summoned here, or the same NPC loaded from the save (same key).
local function keyOfCopy(path)
    for key, p in pairs(copies) do if p == path then return key end end
    for key, a in pairs(npcs) do
        local ok, hit = pcall(function() return a:IsValid() and pathOf(a) == path end)
        if ok and hit and hostList and hostList[key] then return key end
    end
end

-- Damage another creature's controller dealt happens in every game: sent by
-- each guest, the host would deal it once per guest. Only a controller that is
-- not this player's is left out; whatever else it is, the hit is sent as before.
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

-- Did this player deal it (its controller or its pawn as the instigator)?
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

-- Ranged attacks (user 2026-12-14): the laser shark shot at a guest's puppet
-- in the host's game, the host saw the beam, the guest took nothing. The
-- shark's AI fires its own weapon ability at the target the host's game has
-- (hunt sets the puppet), so its hits land on the puppet here. Damage to a
-- puppet while one of this game's creatures is after it goes to that player
-- as a bite (npcbite: the amount and where it came from). Who dealt it is not
-- read (the instigator read crashed UE4SS, 2026-12-10): a creature with that
-- puppet as its target is the test.
M.shotQueue = {}             -- slot -> { key, d, l } of hits not yet sent
function M.sendShots()
    for slot, q in pairs(M.shotQueue) do
        net.sendTo(slot, "npcbite", q.key, f1(q.d), f1(q.l.X), f1(q.l.Y), f1(q.l.Z), slot)
        log.debug("npc: %s hit player %d's puppet (%.1f), sent", q.key, slot, q.d)
    end
    M.shotQueue = {}
end
function M.puppetShot(a, d)
    if not M.peers or M.boss() ~= mySlot() then return false end
    local addr = a:GetAddress()
    local slot
    M.peers.each(function(id, doll)
        if not slot and doll:GetAddress() == addr then slot = id end
    end)
    if not slot then return false end
    for key, n in pairs(npcs) do
        if ownerSlot(key) == M.boss() and n:IsValid() then
            local c = n.Controller
            local t = c and c:IsValid() and targetOf(c)
            if t and t:GetAddress() == addr then
                -- A beam hits many times a second: summed, sent with the tick.
                local q = M.shotQueue[slot]
                if not q then q = { key = key, d = 0 } M.shotQueue[slot] = q end
                q.d, q.l = q.d + d, n:K2_GetActorLocation()
                return true
            end
        end
    end
    return true
end

-- Damage to this player, for the bug reports: whether a creature attacked a
-- guest at all (players' report 2026-12-10). Only the amount: reading who
-- dealt it (the instigator's name, without the validity check byMe makes) is
-- the likely cause of both guests' games crashing inside UE4SS at their first
-- hit taken (2026-12-10).
-- Summed, not a line a hit: the cold takes health every frame, 0.25 a second
-- in 60 parts, and each was a line "took 0.0 damage", 60 a second and 91 % of
-- a guest's log (two copies on one PC, 2026-12-20). The sum is written once
-- nothing came for QUIET s: a bite is one hit and stands in the log within
-- that second, as before. While it goes on (the cold lasts until the player
-- is warm or dead, minutes) it is written every LONG s, 6 lines a minute,
-- with the largest single hit, so a bite taken in the cold is still seen.
M.HURT = { QUIET = 1, LONG = 10 }
M.hurt = nil                 -- { sum, n, max, first, last } of what is not written yet
function M.noteHurt(d, t)
    local h = M.hurt
    if not h then h = { sum = 0, n = 0, max = 0, first = t } M.hurt = h end
    h.sum, h.n, h.max, h.last = h.sum + d, h.n + 1, math.max(h.max, d), t
end
function M.sayHurt(t)
    local h = M.hurt
    if not h or (t - h.last < M.HURT.QUIET and t - h.first < M.HURT.LONG) then return end
    M.hurt = nil
    if h.n == 1 then log.debug("player: took %.1f damage", h.sum) return end
    log.debug("player: took %.1f damage in %d hits over %.1f s, largest %.3f", h.sum, h.n, h.last - h.first, h.max)
end

local function hookDamage()
    if damageHooked then return end
    damageHooked = true
    local ok, err = pcall(RegisterHook, DAMAGE_HOOK, function(_, damaged, damage, _, instigator)
        if dealing then return end
        pcall(function()
            local a = damaged:get()
            local d = damage:get()
            if not (a and a:IsValid() and d and d > 0) then return end
            -- Damage to this player is nothing to send: noted for the log
            -- (M.noteHurt) and left, before anything is looked up for it.
            local pawn = localPC().Pawn
            if pawn and pawn:IsValid() and a:GetAddress() == pawn:GetAddress() then
                if log.debugOn then M.noteHurt(d, now()) end
                return
            end
            if M.puppetShot(a, d) then return end
            local key = keyOfCopy(pathOf(a))
            if not key then return end
            if byAnotherController(instigator) then return end
            -- Only the host deals it to the real NPC. The last field says
            -- whether this player did it (see takeHit).
            net.sendTo(M.boss(), "npchit", key, f1(d), byMe(instigator) and "1" or "0")
            log.debug("npc: I hit %s (%.0f), sent", key, d)
        end)
    end)
    if ok then log.debug("npc: hit hook %s", "ok") else log.error("npc: hit hook %s", tostring(err)) end
end

-- Host: a guest's hit, dealt to this game's NPC with that guest's puppet as
-- the one who did it; the NPC then goes for that guest (hunt).
-- The same damage on the same NPC from two guests at the same moment is one
-- event that happened in both their games (something other than a player hit
-- their copies): it is dealt once. Only when neither guest says the hit was
-- its own (own): two guests firing the same weapon at one NPC send the same
-- damage too, and every second shot was lost while the other kept firing.
local SAME_HIT_SECONDS = 0.15
local lastHit = {}           -- key -> { t, dmg, from, own }

local function takeHit(key, dmg, from, own)
    local a = npcs[key]
    if not (a and a:IsValid()) then log.warn("npc: hit on %s which does not exist here", key) return end
    local was = lastHit[key]
    if was and not own and not was.own and was.from ~= from and was.dmg == dmg
        and now() - was.t < SAME_HIT_SECONDS then return end
    lastHit[key] = { t = now(), dmg = dmg, from = from, own = own }
    if from then
        provokedAt[key] = provokedAt[key] or {}
        provokedAt[key][from] = now()
    end
    local doll = M.peers and from and M.peers.puppet(from)
    local dt = damageType(true)
    if not dt then log.warn("npc: damage type missing, hit on %s is not taken", key) return end
    dealing = true
    local ok, err = pcall(function()
        local l = a:K2_GetActorLocation()
        FindFirstOf("VoyageCombatSubsystem"):DoDamage(a, doll or nil, doll or nil, dt, l,
            { X = 0, Y = 0, Z = -1 }, dmg)
    end)
    dealing = false
    -- Dealt: debug, the health read only for it; failed: always logged.
    if ok and not log.debugOn then return end
    local okH, h = pcall(healthOf, a)
    local say = ok and log.debug or log.error
    say("npc: player %s hit %s (%.0f): %s, health now %s", tostring(from), key, dmg, ok and "ok" or tostring(err), okH and tostring(h) or "?")
end

-- A wreck at its owner is a wreck here (user 2026-12-20, reports
-- 20261220-221709 and -222348: a guest could not take a destroyed ball robot
-- nor an angel apart).
-- The game lets the dismantle tool work on a creature that died. A copy only
-- shown dead (OnVisualizeDeath, since 2026-12-14) had not: alive with all its
-- health, and no charge of the tool ever began on it (22:16:29). The one copy
-- the guest's own shots killed after its owner's death (22:22:56) was taken
-- apart half a minute later. So the copy dies here, by the game's own damage,
-- when its owner says dead:
--  * the exp of that death is not this player's gain (prog.mirrored, as for a
--    quest completed on another's word): the owner's game counted the kill;
--  * what the copy drops here is this game's own and goes as every own item
--    the leader does not have (world.lua);
--  * on the tick only, never in the frame hook, where the npc lines are
--    handled: a death spawns and may load (what it drops, its effects), and
--    loading in the frame hook kills the game. At once when the owner's word
--    comes (npchp), and in the mirror pass, once a second, for a copy made
--    later or one that is still alive;
--  * a round is a call into the game, with twice the damage of the round
--    before (a damage resistance takes its share). A copy still alive after
--    TRIES rounds, or one with no health at all, is shown dead as before and
--    the log says that it cannot be taken apart here: a wreck lies there for
--    minutes, and it would be hit for all of them;
--  * a copy the game removes after it died here is made anew (M.makeCopy);
--    that one is only shown dead, or it would die here every few seconds.
-- A copy taken apart here (the DLL tells its end of play, in
-- BP_Actor_Recycler) is told to the game that runs the creature, which
-- removes its wreck (npcscrap): it came back as a fresh copy three seconds
-- later (22:23:37), alive again, and the wreck lay at the host to be taken
-- apart a second time. No copy is made for that key until the leader's list
-- has dropped it, or says that it lives.
M.WRECK = { TRIES = 6, at = {}, key = {} }   -- at: actor address -> { key, n, done, killed, shown }; key: host key -> "apart" | "shown"

-- The game's own death visuals (ragdoll, effect), once: "ok", or what failed.
function M.wreckShown(a, st)
    if st.shown then return st.shown end
    local okV, errV = pcall(function() a:OnVisualizeDeath() end)
    st.shown = okV and "ok" or tostring(errV)
    return st.shown
end

function M.wreckDies(key, a)
    local W, addr = M.WRECK, a:GetAddress()
    local st = W.at[addr]
    -- (An address is given to a new actor once its old one is freed.)
    if not st or st.key ~= key then
        st = { key = key, n = 0 }
        W.at[addr] = st
    end
    if st.done then return end
    -- One the game is destroying right now is left alone (as in M.frame).
    local okB, dying = pcall(function() return a:IsActorBeingDestroyed() end)
    if okB and dying then return end
    local okH, mine = pcall(healthOf, a)
    if okH and mine and mine <= 0 then
        st.done = true
        log.debug("npc: %s died on owner, dead here as well", key)
        return
    end
    local why
    if not (okH and mine) then why = "it has no health here"
    elseif W.key[key] == "shown" then why = "the game removed the copy that had died here"
    else
        st.n = st.n + 1
        local dt, okD, errD = damageType(false), false, "no damage type loaded yet"
        if dt then
            local function deal()
                dealing = true
                local ok, err = pcall(function()
                    FindFirstOf("VoyageCombatSubsystem"):DoDamage(a, nil, nil, dt, a:K2_GetActorLocation(),
                        { X = 0, Y = 0, Z = -1 }, mine * 2 ^ (st.n - 1))
                end)
                dealing = false
                if not ok then error(err, 0) end
            end
            local pg = package.loaded.prog
            okD, errD = pcall(function() if pg and pg.mirrored then pg.mirrored(deal) else deal() end end)
        end
        local okA, after = pcall(healthOf, a)
        if okD and okA and after and after <= 0 then
            st.done, st.killed = true, true
            log.debug("npc: %s died on owner, its copy died here by the game's own damage (%.0f health, round %d)", key, mine, st.n)
            return
        end
        if st.n < W.TRIES then
            -- Looks dead meanwhile.
            M.wreckShown(a, st)
            return
        end
        why = string.format("%s health left after %d rounds%s", okA and after and string.format("%.0f", after) or "?", st.n,
            okD and "" or ", the last one failed: " .. tostring(errD))
    end
    st.done = true
    log.warn("npc: %s died on owner, its copy does not die here (%s): shown dead only (%s), it cannot be taken apart in this game",
        key, why, M.wreckShown(a, st))
end

-- The game ended the copy of key (M.copyEnded). true: a wreck taken apart
-- here, which is told and not made anew.
function M.wreckEnded(key, text)
    local W, st = M.WRECK, nil
    for addr, k in pairs(copyOf) do
        if k == key then st = W.at[addr] or st end
    end
    if not deadKeys[key] then return false end
    if tostring(text):find("BP_Actor_Recycler", 1, true) then
        W.key[key] = "apart"
        net.sendTo(M.boss(), "npcscrap", key)
        log("npc: the wreck of %s was taken apart here: player %s, whose game runs it, is told", key, tostring(M.boss()))
        return true
    end
    if st and st.killed then
        W.key[key] = "shown"
        log("npc: the game removed the copy of %s after it died here: the next one is only shown dead", key)
    end
    return false
end

-- Is key a wreck taken apart here that its leader still lists as dead?
function M.wreckApart(key, r)
    if M.WRECK.key[key] ~= "apart" then return false end
    if r and r.h and r.h > 0 then
        M.WRECK.key[key] = nil
        return false
    end
    return true
end

-- The leader's new list: what was kept for keys no longer in it goes.
function M.wreckList(list)
    local W = M.WRECK
    for key in pairs(W.key) do
        if not list[key] then W.key[key] = nil end
    end
    for addr, st in pairs(W.at) do
        if not list[st.key] then W.at[addr] = nil end
    end
end

-- The game that runs the creature: a follower took its wreck apart. Removed
-- without damage (persist.lua), so nothing drops a second time; the others'
-- copies go when the list no longer has it.
function M.scrapped(key, from)
    if not key or not M.leads() then return end
    local a = npcs[key]
    if not (a and a:IsValid()) or copyOf[a:GetAddress()] then
        log.debug("npc: player %s took the wreck of %s apart, which is not in this world (any more)", tostring(from), key)
        return
    end
    local okH, h = pcall(healthOf, a)
    if not (M.deadHere(key) or (okH and h and h <= 0)) then
        log.warn("npc: player %s took the wreck of %s apart, which lives here (health %s): left", tostring(from), key, okH and tostring(h) or "?")
        return
    end
    npcs[key] = nil
    log("npc: player %s took the wreck of %s apart: removed here (%s)", tostring(from), key, tostring(M.removeActor(a)))
end

-- Follower: health only goes down, by the game's own damage.
local function followHealth(key, a, h)
    if not h then return end
    if h <= 0 then
        -- Not hidden: the host's dead creature stays where it fell (a shot-down
        -- flyer crashed to the deck and lay there) and its place is still sent; hidden
        -- here, the wreck was never seen by 2an (user 2026-11-25, bench 2026-11-27).
        -- It goes when the host's list drops it.
        -- Dead here too (user 2026-12-14: dead at the host, swimming on at a
        -- guest), by the game's own death, on the tick: M.WRECK.
        deadKeys[key] = true
        return
    end
    local okH, mine = pcall(healthOf, a)
    if not (okH and mine and mine > h + 1) then return end
    -- Only looked up, never loaded: this runs in the frame hook (mirror loads it).
    local dt = damageType(false)
    if dt then
        dealing = true
        pcall(function()
            local l = a:K2_GetActorLocation()
            FindFirstOf("VoyageCombatSubsystem"):DoDamage(a, nil, nil, dt, l, { X = 0, Y = 0, Z = -1 }, mine - h)
        end)
        dealing = false
    end
end

local function lerp(a, b, t) return a + (b - a) * t end
local function wrap(a) return (a + 180) % 360 - 180 end

-- Every frame: each copy between the two host states around the render time.
-- A copy far from the local player is placed every FAR_EVERY frames only:
-- finding and moving a character costs about 0.3 ms a frame.
local FAR_DIST, FAR_EVERY = 10000, 4
local frameNo = 0
-- A copy whose pose and velocity are what was last written is not moved
-- again (P19): the host streams idle NPCs too. Limits as boat.lua's skip;
-- every SKIP_FORCE s it is written anyway.
local SKIP_MOVE, SKIP_ANGLE, SKIP_VEL, SKIP_FORCE = 0.02, 0.002, 1, 0.5
-- key -> { a, cm }: the movement component of the actor last placed.
local moverOf = {}

-- A loose body's pose between two lines (M.bodyOf); the newer one alone
-- when the older had none.
function M.bodyLerp(a, b, t)
    if not (a and b) then return b end
    return { dx = lerp(a.dx, b.dx, t), dy = lerp(a.dy, b.dy, t), dz = lerp(a.dz, b.dz, t),
        pitch = a.pitch + wrap(b.pitch - a.pitch) * t, yaw = a.yaw + wrap(b.yaw - a.yaw) * t,
        roll = a.roll + wrap(b.roll - a.roll) * t }
end

local function sameBody(a, b)
    if not (a and b) then return a == b end
    return math.abs(a.dx - b.dx) < SKIP_MOVE and math.abs(a.dy - b.dy) < SKIP_MOVE and math.abs(a.dz - b.dz) < SKIP_MOVE
        and math.abs(wrap(a.pitch - b.pitch)) < SKIP_ANGLE and math.abs(wrap(a.yaw - b.yaw)) < SKIP_ANGLE
        and math.abs(wrap(a.roll - b.roll)) < SKIP_ANGLE
end

local function samePlaced(q, s, t)
    return q and t - q.at < SKIP_FORCE and sameBody(q.body, s.body)
        and math.abs(q.x - s.x) < SKIP_MOVE and math.abs(q.y - s.y) < SKIP_MOVE and math.abs(q.z - s.z) < SKIP_MOVE
        and math.abs(wrap(q.yaw - s.yaw)) < SKIP_ANGLE and math.abs(wrap(q.pitch - (s.pitch or 0))) < SKIP_ANGLE
        and math.abs(wrap(q.roll - (s.roll or 0))) < SKIP_ANGLE
        and math.abs(q.vx - (s.vx or 0)) < SKIP_VEL and math.abs(q.vy - (s.vy or 0)) < SKIP_VEL
        and math.abs(q.vz - (s.vz or 0)) < SKIP_VEL
end

-- A copy whose body the owner sends (M.bodyOf): the game may turn the body's
-- physics on again after the settle time (M.settle). Loose again, it stood
-- still in the water while the platform on the capsule went on moving (user
-- 2026-12-17, rejoined guest). Off at once, looked at every frame for such
-- copies only (one call), said once per key; it stays loose (M.bodyOf).
M.bodyWoke = {}
-- The root (the capsule the platform hangs on) too: woken by the game it
-- would drift between placements and pull on the body (user 2026-12-17:
-- platform and body apart at the guest). Every SHOW_BODY s the debug log
-- gives where the copy's parts are against the owner's pose, to see it.
M.SHOW_BODY = 10
M.bodyShown = {}
-- Not the body's root alone: the skeleton's other bodies (its physics asset)
-- went on simulating at a guest, asleep at an old pose, and put the body back
-- there in one frame of four or five: 54.5 degrees turned and 4 m off, every
-- 10 s the same, while the owner's turned from 9 to -14 (guest's log
-- 2026-12-17, 21:22-21:23); the user saw it flip between across and along.
-- Any body simulating (IsAnySimulatingPhysics) turns them all off, and how
-- often that was needed is counted for the debug line.
M.bodyPhysicsOff = {}        -- key -> frames in which a body of the skeleton simulated
function M.keepBody(key, a, s)
    pcall(function()
        local m = a.Mesh
        if not (m:IsSimulatingPhysics(FName("None")) or m:IsAnySimulatingPhysics()) then return end
        m:SetSimulatePhysics(false)
        pcall(function() m:SetAllBodiesSimulatePhysics(false) end)
        M.bodyPhysicsOff[key] = (M.bodyPhysicsOff[key] or 0) + 1
        if not M.bodyWoke[key] then
            M.bodyWoke[key] = true
            log("npc: %s body simulated again on this copy, physics off", key)
        end
    end)
    pcall(function()
        local r = a.RootComponent
        if not r:IsSimulatingPhysics(FName("None")) then return end
        r:SetSimulatePhysics(false)
        if not M.rootWoke[key] then
            M.rootWoke[key] = true
            log("npc: %s root simulated again on this copy, physics off", key)
        end
    end)
    if not (log.debugOn and s and s.body) or now() - (M.bodyShown[key] or -100) < M.SHOW_BODY then return end
    M.bodyShown[key] = now()
    pcall(function()
        local b, l, r = s.body, a:K2_GetActorLocation(), a:K2_GetActorRotation()
        local ml, mr = a.Mesh:K2_GetComponentLocation(), a.Mesh:K2_GetComponentRotation()
        log.debug("npc: %s body here %.0f %.0f %.0f (owner's %.0f %.0f %.0f) turned %.1f %.1f %.1f (owner's %.1f %.1f %.1f), root turned %.1f %.1f %.1f (owner's %.1f %.1f %.1f), moved by the game in %d frames, physics turned off in %d, body in the world %.0f %.0f %.0f, the game's stored pose %s",
            key, ml.X - l.X, ml.Y - l.Y, ml.Z - l.Z, b.dx, b.dy, b.dz, mr.Pitch, mr.Yaw, mr.Roll, b.pitch, b.yaw, b.roll,
            r.Pitch, r.Yaw, r.Roll, s.pitch or 0, s.yaw or 0, s.roll or 0, M.bodyDrift[key] or 0, M.bodyPhysicsOff[key] or 0,
            ml.X, ml.Y, ml.Z, M.pinnedBody(a))
        M.bodyDrift[key], M.bodyPhysicsOff[key] = 0, 0
    end)
end
M.rootWoke = {}

-- The whale's body where the owner's is (M.bodyOf), loose like there: every
-- frame, also when the capsule is not moved (samePlaced). Set only with a new
-- line, the body was moved by the guest's game in between: 4 m off and 43
-- degrees turned at a guest, and jerked back at each line, so nobody could
-- walk on the whale (user 2026-12-17, 20:58). How far the body went off
-- since the last frame is counted for the debug line (M.keepBody).
M.bodyDrift = {}             -- key -> frames in which the body was not where it was put
M.bodyPut = {}               -- key -> { x, y, z, yaw } where it was put last
function M.placeBody(key, a, s)
    local b = s.body
    pcall(function()
        local m = a.Mesh
        local was = M.bodyPut[key]
        if was then
            local l, r = m:K2_GetComponentLocation(), m:K2_GetComponentRotation()
            if (l.X - was.x) ^ 2 + (l.Y - was.y) ^ 2 + (l.Z - was.z) ^ 2 > 100 or math.abs(wrap((r.Yaw or 0) - was.yaw)) > 1 then
                M.bodyDrift[key] = (M.bodyDrift[key] or 0) + 1
            end
        end
        local x, y, z = s.x + b.dx, s.y + b.dy, s.z + b.dz
        m:K2_SetWorldLocationAndRotation({ X = x, Y = y, Z = z }, Rot(b.pitch, b.yaw, b.roll), false, {}, true)
        M.bodyPut[key] = { x = x, y = y, z = z, yaw = b.yaw }
        M.pinBody(key, a, x, y, z, b)
    end)
end

-- Where the game itself keeps such a body. A creature of this kind stores a
-- pose for its body (MeshRelativeTransform, set in the game's own code, no
-- blueprint touches it) and puts a body that does not simulate back there
-- every frame. The owner's body simulates, so nothing shows there: its
-- stored pose was the place the whale had lain at an hour before, 250 m from
-- where it swam (read in the host's game 2026-12-19). A copy's body does not
-- simulate (M.keepBody), so at the guests it stayed where it was first put:
-- one fixed pose from ten seconds after the join on, in every frame the mod
-- placed it ("moved by the game in" as many frames as were placed), 27 m
-- from the owner's when the boat came alongside. The guest stepped on it
-- there, the mod put it 240 m down where the diving owner's was, the game
-- put it back, each frame, and the player went along: dead at -200 m, and
-- after that "the whale in the middle of our boat" (report
-- 20261219-230025). So the pose goes into that field as well and the game
-- holds the body where the owner's is. Rotation as the engine makes it from
-- a rotator (vehicles.quat); the scale is the game's, left alone.
M.bodyPinSaid = {}           -- key -> true / the error said
function M.pinBody(key, a, x, y, z, b)
    local ok, err = pcall(function()
        local t = a.MeshRelativeTransform
        local q = require("vehicles").quat(b.pitch, b.yaw, b.roll)
        t.Translation = { X = x, Y = y, Z = z }
        t.Rotation = { X = q[1], Y = q[2], Z = q[3], W = q[4] }
    end)
    local said = ok or tostring(err)
    if M.bodyPinSaid[key] == said then return end
    M.bodyPinSaid[key] = said
    if ok then log("npc: %s body: its pose is written into the game's own stored pose as well", key)
    else log.warn("npc: %s body: the game's stored pose could not be written (%s)", key, said) end
end
-- That stored pose, for the debug line: "x y z" or "?".
function M.pinnedBody(a)
    local ok, s = pcall(function()
        local l = a.MeshRelativeTransform.Translation
        return string.format("%.0f %.0f %.0f", l.X, l.Y, l.Z)
    end)
    return ok and s or "?"
end

local function placeCopy(key, r, a, s, t)
    if s.body then
        M.keepBody(key, a, s)
        M.placeBody(key, a, s)
    end
    -- The same actor as last placed (a copy made anew is placed at once).
    local q0 = r.placed
    if q0 and q0.a == a and samePlaced(q0, s, t) then return end
    require("boat").moveActor(a, { X = s.x, Y = s.y, Z = s.z }, Rot(s.pitch or 0, s.yaw, s.roll or 0))
    local b = s.body
    -- Moved with the capsule: put again where the owner's is.
    if b then M.placeBody(key, a, s) end
    -- Placed the first time: shown (tame hid a fresh copy).
    if not (q0 and q0.a == a) then pcall(function() a:SetActorHiddenInGame(false) end) end
    -- The animation reads the movement component's velocity.
    -- Held: a copy at an address used again found the freed movement
    -- component of the one before it.
    local m = moverOf[key]
    local cm = m and m.a == a and native.held(m.cm)
    if not cm then
        cm = a.CharacterMovement
        moverOf[key] = { a = a, cm = native.hold(cm) }
    end
    pcall(function() cm.Velocity = { X = s.vx or 0, Y = s.vy or 0, Z = s.vz or 0 } end)
    local q = r.placed or {}
    q.x, q.y, q.z, q.yaw, q.pitch, q.roll = s.x, s.y, s.z, s.yaw, s.pitch or 0, s.roll or 0
    q.vx, q.vy, q.vz, q.at, q.a = s.vx or 0, s.vy or 0, s.vz or 0, t, a
    q.body = b
    r.placed = q
end

function M.frame()
    frameNo = frameNo + 1
    local here
    for key, r in pairs(remote) do
        if frameNo % 15 == 0 or r.far == nil then
            local last = r.buf[#r.buf]
            pcall(function()
                here = here or localPC().Pawn:K2_GetActorLocation()
                r.far = last and ((last.x - here.X) ^ 2 + (last.y - here.Y) ^ 2) > FAR_DIST ^ 2 or false
            end)
        end
        local skip = r.far and frameNo % FAR_EVERY ~= 0
        local a = not skip and not iOwn(key) and not M.inHand[key]
            and ((M.owned[key] and localFor(key)) or ((isHost or (hostList and hostList[key])) and actorFor(key)))
        local buf = r.buf
        -- One the game is destroying right now is left alone: the game removes
        -- a summoned angel a minute after it appeared, and moved in that frame
        -- it crashed the guest's game (user 2026-12-13).
        if a then
            local okD, dying = pcall(function() return a:IsActorBeingDestroyed() end)
            if okD and dying then a = nil end
        end
        -- A ball robot's form (M.applyLock), not on a wreck.
        if a and r.lock and not deadKeys[key] then M.applyLock(key, r, a) end
        if a and r.gait then M.applyGait(key, r, a) end
        local lag = a and #buf >= 1 and r.from and rt.lag(r.from, M.frameNow())
        if lag then
            pcall(function()
                local t = now()
                -- With everything else of that sender near this player, later
                -- for a thinned (far) NPC.
                local nb = buf[#buf]
                -- The frame's time, not the clock at the call (boat.frameNow, upstream 2026-12-06).
                local renderT = M.frameNow() - lag - (interp.delay(r.ip, t, nearMe(nb.x, nb.y, nb.z)) - rt.BASE)
                local s
                for i = #buf - 1, 1, -1 do
                    local x, y = buf[i], buf[i + 1]
                    if x.st <= renderT and renderT <= y.st then
                        local t = (renderT - x.st) / math.max(y.st - x.st, 0.001)
                        s = { x = lerp(x.x, y.x, t), y = lerp(x.y, y.y, t), z = lerp(x.z, y.z, t),
                            yaw = x.yaw + wrap(y.yaw - x.yaw) * t, pitch = lerp(x.pitch, y.pitch, t),
                            roll = x.roll + wrap(y.roll - x.roll) * t,
                            vx = (y.x - x.x) / math.max(y.st - x.st, 0.001), vy = (y.y - x.y) / math.max(y.st - x.st, 0.001),
                            vz = (y.z - x.z) / math.max(y.st - x.st, 0.001), body = M.bodyLerp(x.body, y.body, t) }
                        break
                    end
                end
                s = s or buf[#buf]
                if deadKeys[key] then
                    -- A wreck's fresh copy is shown too (tame hid it).
                    if r.wreck ~= a then r.wreck = a pcall(function() a:SetActorHiddenInGame(false) end) end
                    a.Mesh:K2_SetWorldLocationAndRotation({ X = s.x, Y = s.y, Z = s.z }, Rot(s.pitch or 0, s.yaw, s.roll or 0), false, {}, true)
                    return
                end
                placeCopy(key, r, a, s, t)
            end)
        end
    end
end

-- A shark is saved where it was and comes back there: one that circled the boat
-- (the host aims it at the guest in the water) was at the boat again at every
-- load (2026-11-23). The host removes sharks near a boat once per load; the
-- guest hides what the host lacks. Looks for 20 s once the boats are found (a
-- shark may turn active a little later), gives up without boats after a minute.
local CLEAR_RADIUS, CLEAR_WINDOW, CLEAR_GIVEUP = 10000, 20, 60
local clearedAt, clearSince
M.boats = nil                -- function returning the boats (set by main.lua)

local function clearNearBoat()
    clearSince = clearSince or now()
    if clearedAt and now() - clearedAt > CLEAR_WINDOW then return end
    if now() - clearSince > CLEAR_GIVEUP and not clearedAt then return end
    local boats = M.boats and M.boats() or {}
    if next(boats) == nil then return end
    clearedAt = clearedAt or now()
    local spots = {}
    for _, b in pairs(boats) do spots[#spots + 1] = b:K2_GetActorLocation() end
    for key, a in pairs(npcs) do
        pcall(function()
            if not a:IsValid() or not a:GetClass():GetFName():ToString():find("Shark", 1, true) then return end
            local l = a:K2_GetActorLocation()
            for _, s in ipairs(spots) do
                local d = dist(l, s)
                if d < CLEAR_RADIUS then
                    log.debug("npc: shark %s %.0f m from boat at loading, removed", key, d / 100)
                    npcs[key] = nil
                    M.removeActor(a)
                    return
                end
            end
        end)
    end
end

-- --------------------------------------------------------------------------

-- A player left: what was kept about that slot goes (the next player to join
-- gets the lowest free slot), and what its puppet was to the NPCs is undone
-- while the puppet still stands.
local function playerLeft(slot)
    for key, who in pairs(M.owned) do
        if who == slot then M.dropOwned(key, "that player left, its copy removed") end
    end
    for _, hits in pairs(provokedAt) do hits[slot] = nil end
    for _, was in pairs(lastHit) do if was.from == slot then was.from = nil end end
    if not isHost then return end
    local doll = M.peers and M.peers.puppet(slot)
    for key, who in pairs(huntTarget) do
        if who == slot then
            huntTarget[key], lastBite[key] = nil, nil
            pcall(function()
                local a = npcs[key]
                local c = a and a:IsValid() and a.Controller
                local t = c and c:IsValid() and targetOf(c)
                local me = localPC().Pawn
                if fromHost[key] and doll and t and t:GetAddress() == doll:GetAddress() and me and me:IsValid() then
                    c:SetCurrentTarget(me)
                end
            end)
            fromHost[key] = nil
            log.debug("npc: %s leaves player %d (gone)", key, slot)
        end
    end
    -- Its NPCs come back to the host, and every guest is told.
    for key, who in pairs(owner) do
        if who == slot then
            owner[key], lastSwitch[key] = nil, now()
            remote[key], npcGates[key] = nil, nil
            pcall(function()
                local a = npcs[key]
                if not (a and a:IsValid()) then return end
                M.towing[key] = nil
                if deadKeys[key] or M.deadHere(key) then M.ownWreck(a, key) else untame(a, key) end
                local l, r = a:K2_GetActorLocation(), a:K2_GetActorRotation()
                net.send("npcown", key, M.boss(), f1(l.X), f1(l.Y), f1(l.Z), f1(r.Yaw))
            end)
        end
    end
end

local leaveHooked = false

-- Killed in a far zone (user 2026-12-14: killed enemies were back after load).
-- A player leading a zone of its own runs that zone's creatures in its game; the
-- session's host, whose world is the one saved, never heard of a death there and
-- saved the creature alive. The host keeps the save ids of those deaths per world
-- (store "npcDead", world -> key -> os.time) and removes such a creature from its
-- world when it finds it, as clearNearBoat removes a shark: no damage, so no
-- second loot (the leader's game dropped it). Kept with no time limit (user
-- 2026-12-14): a place the host comes to only weeks later must not have it
-- back. At most FAR_DEAD_MAX, the oldest goes first; removing one twice does no
-- harm. Fields, not locals: the chunk is at Lua's limit of 200.
M.FAR_DEAD_MAX, M.FAR_DEAD_EVERY = 500, 10
M.farDeadAt = -100
-- Removed through the game's persistent subsystem (DestroyActor), which also
-- notes the removal for the save; K2_DestroyActor alone left creatures the
-- save still had (stock-take 2026-12-14). K2_DestroyActor where the subsystem
-- is not there or refuses.
function M.removeActor(a) return require("persist").destroy(a) end
-- Dead for everyone (user 2026-12-14): every game hears each death (npchp 0 goes
-- to all) and keeps its save id for the session. A creature with that id that
-- still lives in this game is removed too: a guest in another zone, or one
-- whose zone the killer's later comes to, had its own one alive. The host's
-- list (npcDead) also outlasts the session; the guests get the host's world,
-- saved when they join, so they need no list of their own.
M.sessionDead = {}

local function farDeadPlace()
    local st, lobby = package.loaded.store, package.loaded.lobby
    local world = lobby and lobby.world and lobby.world()
    if not (st and world) then return nil end
    return st, world
end

function M.farDead()
    local st, world = farDeadPlace()
    local t = st and st.getIn("npcDead", world)
    return type(t) == "table" and t or {}
end

function M.noteFarDead(key, from)
    if not net or net.me ~= net.HOST or from == net.HOST then return end
    local z = package.loaded.zone
    if not (z and z.leaderOf and z.leaderOf(from) == from) then return end
    local st, world = farDeadPlace()
    if not st then return end
    local t = M.farDead()
    if t[key] then return end
    local n, oldest, oldestKey = 0, nil, nil
    for k, at in pairs(t) do
        if type(at) ~= "number" then t[k] = nil
        else
            n = n + 1
            if not oldest or at < oldest then oldest, oldestKey = at, k end
        end
    end
    if n >= M.FAR_DEAD_MAX and oldestKey then t[oldestKey] = nil end
    t[key] = os.time()
    st.setIn("npcDead", world, t)
    log("npc: %s died in player %s's zone, kept to remove from this world", key, tostring(from))
end

-- props.lua tells the others of every saved thing that is removed here (gone),
-- and they remove what has that save id. A creature has one too, the same in
-- every game, but its end is told by the game that runs it and by no other.
-- This game's stand-in for another game's creature, a copy, one it hid, and
-- its own one that it removes because the creature died elsewhere
-- (M.removeFarDead) went out as a gone all the same: a guest removed its own
-- hidden arch angel 9 s after the angel was shot, and the wreck lying on the
-- deck vanished in the host's and the third player's game (user 2026-12-21,
-- report 20261221-221004, both angels); the same evening a dead shark the
-- game took away in a guest's game took the host's wreck with it (report
-- 20261221-215325, 21:26:41). Asked by props.lua as the game ends the actor:
-- why its end is not told, or nil.
-- quietEnd: address -> full name of one this game removes for itself.
M.NPC_PATH = "/Script/Voyage." .. NPC_CLASS
M.quietEnd = {}
function M.endNotTold(a)
    local cls = StaticFindObject(M.NPC_PATH)
    -- (Marks by address alone: a creature only, never the thing that got a freed one's address.)
    if not (cls and cls:IsValid() and a:IsA(cls)) then return nil end
    local addr, full = a:GetAddress(), a:GetFullName()
    local q = M.quietEnd[addr]
    M.quietEnd[addr] = nil
    if q == full then return "removed here for its death in another game" end
    if copyOf[addr] then return "a copy of another game's creature" end
    if tamed[addr] then return "another game runs it" end
    local h = hidden[addr]
    if h and h.name == full then return "hidden here" end
    return nil
end

function M.removeFarDead(found)
    if not net or now() - M.farDeadAt < M.FAR_DEAD_EVERY then return end
    M.farDeadAt = now()
    -- A new table: the store's own must not take the session's keys.
    local t = {}
    if net.me == net.HOST then for k in pairs(M.farDead()) do t[k] = true end end
    for k in pairs(M.sessionDead) do t[k] = true end
    if next(t) == nil then return end
    for _, a in ipairs(found) do
        pcall(function()
            if not a:IsValid() or a:GetFullName():find("Default__", 1, true) then return end
            local addr = a:GetAddress()
            -- A copy, or this game's own one standing in for a far leader's wreck: left.
            if copyOf[addr] or tamed[addr] then return end
            local key = keyOf(a)
            if not t[key] then return end
            -- Dead here as well: the game's own death (wreck, saved dead), left alone.
            local okH, h = pcall(healthOf, a)
            if okH and h and h <= 0 then return end
            npcs[key] = nil
            M.quietEnd[addr] = a:GetFullName()
            log("npc: %s died in another game, removed from this world (%s)", key, M.removeActor(a))
        end)
    end
end

function M.init(netModule, logFn, localPCFn, nowFn, consoleFn, host)
    net, log, localPC, now, console, isHost = netModule, log.of(logFn), localPCFn, nowFn, consoleFn, host
    -- init runs again for every session; the listener is added once.
    if M.peers and not leaveHooked then
        leaveHooked = true
        M.peers.onLeave(playerLeft)
    end
end

-- zone.lua: this game leads its zone (runs its NPCs for the players in it,
-- as the host) or follows leaderSlot's game. On a change the copies of the
-- old leader's NPCs are hidden; a game that comes to lead shows its own NPCs
-- again and lets its spawners run, one that comes to follow hides its own
-- (mirror) and stops them. Then everything starts over as in a new world.
function M.setRole(leader, leaderSlot)
    if leader == isHost and leaderSlot == M.leaderSlot then return end
    M.leaderSlot = leaderSlot
    if leader == isHost and leader then return end
    for addr, a in pairs(npcs) do
        pcall(function() if tamed[a:GetAddress()] then hide(a, addr, true) end end)
    end
    if leader then
        for _, h in pairs(hidden) do
            if type(h) == "table" and h.own then
                pcall(function()
                    local a = native.held(h.k)
                    if not a then return end
                    a:SetActorHiddenInGame(false)
                    a:SetActorEnableCollision(true)
                    a:SetActorTickEnabled(true)
                    if a.Controller and a.Controller:IsValid() then a.Controller:SetActorTickEnabled(true) end
                end)
            end
        end
        pcall(M.resumeSpawners)
    end
    isHost = leader
    M.reset()
    if leader then log("npc: leading the zone, own creatures") else log("npc: following player %s", tostring(leaderSlot)) end
end

function M.reset()
    npcs, lastScan, lastList, remote, hostList, hostListAt = {}, -100, -100, {}, nil, nil
    copies, copyOf, tamed, hidden, pending = {}, {}, {}, {}, nil
    copyObj, moverOf = {}, {}
    for key in pairs(M.copyHandle) do M.dropHandle(key) end
    M.copyEnds = {}
    M.SETTLE.at = {}
    owner, lastSwitch, healthSeen, deadKeys = {}, {}, {}, {}
    classOf, classSentAt, npcGates = {}, {}, {}
    M.isBall, M.lockFought = {}, {}
    M.dataOf, M.fired, M.firedAt = {}, {}, {}
    for _, e in ipairs(M.sprung) do native.release(e.h) end
    M.sprung, M.followSince = {}, now and now() or nil
    M.owned, M.ownKey, M.claimed, M.ownSaid = {}, {}, {}, -100
    M.isCompanion = {}
    -- The keys are save ids, the same in the next world: who was hunted and who
    -- had hit what must not follow along.
    lastBite, huntTarget, provokedAt, fromHost, lastHit, lastHunt = {}, {}, {}, {}, {}, -100
    M.shotQueue = {}
    if M.hurt then M.sayHurt(math.huge) end
    clearedAt, clearSince = nil, nil
    laneRun, watchers = 0, {}
    M.farDeadAt = -100
    M.sessionDead = {}
    M.towing, M.towLast = {}, -100
    M.inHand, M.handLast = {}, -100
    M.WRECK.at, M.WRECK.key = {}, {}
end

-- npc lines sent (main.lua's 5 s diagnosis reads and clears it).
M.lines = 0

-- The stream (P13): main.lua's stream lane calls this every tick, outside
-- the world modules' turns. Sent on npc's own turn, the rate fell with the
-- length of the round (more players, more module work) and the copies ran
-- past their buffer and jumped. What is owned and where it is comes from
-- the last tick (scan, decideOwners); sendAll checks each actor.
function M.sendStreams()
    if isHost then
        sendAll()
        return
    end
    if next(M.owned) then M.sayOwn() end
    -- Owned here: position and health go to the host and the other guests.
    local ws = laneWatchers()
    for key, who in pairs(owner) do
        if who == mySlot() and (not deadKeys[key] or M.towing[key]) and onThisRun(key, ws) then
            local a = localFor(key)
            if a then pcall(sendOne, key, a) end
        end
    end
end

-- Where the creatures within WHERE_CM of a player are, every WHERE_EVERY s with
-- the debug log on: a shark attacked a guest that did not see it, while the two
-- others did (user 2026-12-15), and no log said where it was in which game. The
-- host: place and whom it is after. A guest: where the host has it, how far its
-- copy here is from that, and whether the copy is shown.
local WHERE_EVERY, WHERE_CM = 5, 10000
M.whereAt = -100
-- What the engine does with a creature's body here (a guest's rows): a guest
-- did not see an angel that stood where the host's was, not hidden, 12 to
-- 19 m from him, and that shot him (user 2026-12-20, report 20261220-232549),
-- and the row could not tell why. Its distance from this player; "mesh N m
-- off" when the body is not where its actor is; "mesh not visible" for the
-- component's own switch; and whether the engine drew the body in the last
-- second ("not drawn" is also what one behind the player or a wall reads).
-- Each part is left out when its read fails.
function M.seenText(a, me)
    local parts = {}
    pcall(function()
        local l = a:K2_GetActorLocation()
        if me then parts[#parts + 1] = string.format("%.0f m from me", dist(me, l) / 100) end
        local m = a.Mesh
        if not (m and m:IsValid()) then parts[#parts + 1] = "no mesh" return end
        pcall(function()
            local off = dist(m:K2_GetComponentLocation(), l)
            if off > 300 then parts[#parts + 1] = string.format("mesh %.1f m off", off / 100) end
        end)
        pcall(function() if m:IsVisible() == false then parts[#parts + 1] = "mesh not visible" end end)
        pcall(function()
            local drawn = m:WasRecentlyRendered(1.0)
            if type(drawn) == "boolean" then parts[#parts + 1] = drawn and "drawn" or "NOT DRAWN" end
        end)
    end)
    return #parts > 0 and (", " .. table.concat(parts, ", ")) or ""
end
function M.where()
    if not log.debugOn or now() - M.whereAt < WHERE_EVERY then return end
    M.whereAt = now()
    local rows = {}
    local pawn = localPC().Pawn
    local spots = { pawn and pawn:IsValid() and pawn:K2_GetActorLocation() or nil }
    local names = {}
    if isHost and M.peers then
        M.peers.each(function(slot, doll)
            pcall(function()
                names[doll:GetAddress()] = slot
                spots[#spots + 1] = doll:K2_GetActorLocation()
            end)
        end)
    end
    local function close(l)
        for _, s in ipairs(spots) do if dist(s, l) <= WHERE_CM then return true end end
    end
    if isHost then
        for key, a in pairs(npcs) do
            pcall(function()
                if not a:IsValid() then return end
                local l = a:K2_GetActorLocation()
                if not close(l) then return end
                local c = a.Controller
                local t = c and c:IsValid() and targetOf(c)
                local addr = t and t:GetAddress()
                local who = addr and (names[addr] and "player " .. names[addr]
                    or (pawn and addr == pawn:GetAddress() and "me" or "something else")) or "nobody"
                rows[#rows + 1] = string.format("%s at %.0f %.0f %.0f after %s%s", key, l.X, l.Y, l.Z, who, a.bHidden and ", hidden" or "")
            end)
        end
    else
        for key in pairs(hostList or {}) do
            pcall(function()
                local r = remote[key]
                local b = r and r.buf[#r.buf]
                local l = b and { X = b.x, Y = b.y, Z = b.z }
                if not (l and close(l)) then return end
                local a = localFor(key)
                rows[#rows + 1] = string.format("%s at %.0f %.0f %.0f, %s%s", key, l.X, l.Y, l.Z,
                    a and string.format("mine %.1f m off%s%s", dist(a:K2_GetActorLocation(), l) / 100, a.bHidden and ", HIDDEN" or "",
                        M.seenText(a, spots[1])) or "NOT HERE",
                    deadKeys[key] and ", dead" or "")
            end)
        end
    end
    if #rows > 0 then
        table.sort(rows)
        log.debug("npc: near the players: %s", table.concat(rows, "; "))
    end
end

local lastMirror = -100
function M.tick()
    if M.hurt then M.sayHurt(now()) end
    scan()
    pcall(M.where)
    local okH, errH = pcall(M.noteHands)
    if not okH then require("faults").fold("npc-hand", "npc hand error", errH) end
    if isHost then
        clearNearBoat()
        local ok, err = pcall(hunt)
        if not ok then log.error("npc chase error: %s", tostring(err)) end
        local okO, errO = pcall(decideOwners)
        if not okO then log.error("npc owner error: %s", tostring(errO)) end
        local okT, errT = pcall(M.decideTowed)
        if not okT then require("faults").fold("npc-tow", "npc tow error", errT) end
        -- The host's creatures' hits on puppets (M.puppetShot).
        if M.peers and native.any(npcs) then hookDamage() end
        if next(M.shotQueue) then M.sendShots() end
        for key, a in pairs(npcs) do
            if ownerSlot(key) ~= M.boss() and a:IsValid() then pcall(function() tame(a, key) end) end
        end
        -- A leader mirrors nothing but the other players' own companions (M.mirrorOwned).
        if next(M.owned) and now() - lastMirror >= 1 then
            lastMirror = now()
            adoptSummon()
            local okM, errM = pcall(M.mirrorOwned, {})
            if not okM then log.error("npc: companions of others: %s", tostring(errM)) end
        end
    else
        if now() - lastMirror >= 1 then
            lastMirror = now()
            mirror()
            hookDamage()
        end
    end
end

-- A guest also gets what other guests send: what the host decides (npcown,
-- npcs, npcbite) counts only from the host, and positions only from the owner.
function M.handle(msg)
    local kind = msg[1]
    if kind == "npcown" then
        if isHost or msg.from ~= M.boss() then return true end
        local key = msg[3]
        local who = tonumber(msg[4]) or net.HOST
        if who ~= ownerSlot(key) then
            -- The positions now come from another game, with another clock;
            -- this game's gate, if it sent before, is from before the hand-over.
            remote[key], npcGates[key] = nil, nil
        end
        owner[key] = who
        local a = localFor(key)
        if a then
            if who == mySlot() and deadKeys[key] then
                -- A towed wreck (M.decideTowed): where it lies, ragdoll on, no AI.
                M.towing[key] = true
                M.ownWreck(a, key)
            elseif who == mySlot() then
                pcall(function()
                    require("boat").moveActor(a, { X = tonumber(msg[5]), Y = tonumber(msg[6]), Z = tonumber(msg[7]) },
                        Rot(0, tonumber(msg[8]) or 0, 0))
                end)
                untame(a, key)
            else
                M.towing[key] = nil
                tame(a, key)
            end
        end
        log.debug("npc: %s now owned by %s", key, who == mySlot() and "me" or (who == net.HOST and "host" or ("player " .. who)))
        return true
    elseif kind == "npc" then
        local key = msg[3]
        -- From the game that runs this NPC only (the host unless handed over):
        -- never from oneself, so an NPC owned here is not moved by anyone.
        if msg.from ~= ownerSlot(key) then return true end
        local st = tonumber(msg[10]) or now()
        local r = remote[key] or { buf = {}, ip = interp.new(rt.BASE) }
        if r.from ~= msg.from then
            -- Another game runs it now: its stamps are of another clock.
            if r.from then interp.reset(r.ip) end
            r.buf, r.from, r.seq = {}, msg.from, nil
        end
        if not rt.newer(r, msg) then return true end
        r.seq, r.run = msg.seq, msg.run
        rt.heard(msg.from, st, msg.at or now())
        local last = r.buf[#r.buf]
        if last and st <= last.st then
            -- A newer line with an older stamp: that clock was set back.
            interp.reset(r.ip)
            last = nil
        end
        remote[key] = r
        -- The class comes every LIST_SECONDS only (sendOne); mirror waits for it.
        if msg[4] and msg[4] ~= "" then r.class = msg[4] end
        if msg[14] and msg[14] ~= "" then r.data = msg[14] end
        -- A ball robot's form (M.lockOf): the newest line's, applied in the frame.
        if msg[13] and msg[13] ~= "" then r.lock = msg[13] end
        r.t = now()
        local e = { st = st, x = tonumber(msg[5]), y = tonumber(msg[6]), z = tonumber(msg[7]),
            yaw = tonumber(msg[8]) or 0, pitch = tonumber(msg[9]) or 0, roll = tonumber(msg[12]) or 0,
            body = M.bodyRead(msg[15]) }
        -- A companion's gait (M.gaitOf): the newest line's, applied in the frame.
        if msg[16] and msg[16] ~= "" and msg[16] ~= r.gaitText then
            local gt = M.gaitRead(msg[16])
            if gt then r.gait, r.gaitText = gt, msg[16] end
        end
        rt.keep(r.buf, e, 20)
        -- The gap to the sample before counts for the delay only inside a run
        -- of motion (interp.lua): a still NPC's keepalive (NPC_KEEPALIVE) and
        -- the gate's pauses are no stream rate. Near this player: base delay.
        interp.note(r.ip, st, movedSince(last, e), nearMe(e.x, e.y, e.z))
        -- The health is in every line (20 a second for each NPC) but read anew
        -- by the sender every HEALTH_EVERY s: the copy's own health is compared
        -- when the value changed and that often, not for every line.
        local h = tonumber(msg[11])
        if h and (h ~= r.h or now() - (r.hAt or -100) >= HEALTH_EVERY) then
            r.h, r.hAt = h, now()
            local a = actorFor(key)
            if a then followHealth(key, a, h) end
        end
        return true
    elseif kind == "npchp" then
        -- The owner's health on a change, reliably (sendOne): handled on the
        -- tick. followHealth only looks the damage type up, never loads it.
        local key, h = msg[3], tonumber(msg[4])
        if key and h and h <= 0 then
            -- Every game: dead for everyone (user 2026-12-14), see removeFarDead.
            if msg.from ~= net.me and key:sub(1, 2) == "id" then M.sessionDead[key] = true end
            M.noteFarDead(key, msg.from)
        end
        if not (key and h) or msg.from ~= ownerSlot(key) then return true end
        local r = remote[key]
        if r then r.h, r.hAt = h, now() end
        local a = actorFor(key)
        if a then
            followHealth(key, a, h)
            -- This kind is handled on the tick (inbox.lua): the copy dies now.
            if h <= 0 and not iOwn(key) then M.wreckDies(key, a) end
        end
        return true
    elseif kind == "npchit" then
        -- msg[5]: "1" the sender's own hit, "0" something else hit its copy.
        -- Without the field it counts as the sender's own (never dropped).
        if isHost then takeHit(msg[3], tonumber(msg[4]) or 0, msg.from, msg[5] ~= "0") end
        return true
    elseif kind == "npcmine" then
        if msg[3] and msg[3]:match("^o(%d+)_") == tostring(msg.from) then M.heardOwn(msg[3], msg.from) end
        return true
    elseif kind == "npcnot" then
        if msg.from == net.HOST and msg[3] and M.owned[msg[3]] then M.dropOwned(msg[3], "the host's world has it itself") end
        return true
    elseif kind == "npcscrap" then
        M.scrapped(msg[3], msg.from)
        return true
    elseif kind == "npcspring" then
        local l = { X = tonumber(msg[5]), Y = tonumber(msg[6]), Z = tonumber(msg[7]) }
        if isHost and msg[3] and msg[4] and l.X and l.Y and l.Z then M.spring(msg[3], msg[4], l, tonumber(msg[8]) or 0, msg.from) end
        return true
    elseif kind == "npcbite" then
        if isHost or msg.from ~= M.boss() then return true end
        -- The bitten player's slot, when the line has it: not me, not my bite.
        local victim = tonumber(msg[8])
        if victim and victim ~= mySlot() then return true end
        local dmg = tonumber(msg[4]) or 0
        local from = { X = tonumber(msg[5]) or 0, Y = tonumber(msg[6]) or 0, Z = tonumber(msg[7]) or 0 }
        local dead = false
        pcall(function()
            dead = localPC().Pawn:GetComponentByClass(StaticFindObject("/Script/Voyage.VoyageSurvivalComponent")):IsDead()
        end)
        if dead then return true end
        local ok, err = pcall(function()
            local pawn = localPC().Pawn
            local l = pawn:K2_GetActorLocation()
            local dx, dy, dz = l.X - from.X, l.Y - from.Y, l.Z - from.Z
            local len = math.max(math.sqrt(dx * dx + dy * dy + dz * dz), 1)
            -- A shot (M.countShots): of the weapon's own kind of damage, as
            -- the same weapon of the copy here has it.
            local kind
            local field = msg[9] and M.SHOT.ABILITIES[msg[9]]
            if field then
                pcall(function()
                    local k = localFor(msg[3])[field].WeaponData.Attack.DamageTypeClass
                    if k and k:IsValid() then kind = k end
                end)
            end
            FindFirstOf("VoyageCombatSubsystem"):DoDamage(pawn, nil, localFor(msg[3]), kind, l,
                { X = dx / len, Y = dy / len, Z = dz / len }, dmg)
        end)
        if ok then log.debug("npc: %s bit me (%.0f): %s", msg[3], dmg, "ok") else log.error("npc: %s bit me (%.0f): %s", msg[3], dmg, tostring(err)) end
        return true
    elseif kind == "npcs" then
        if isHost or msg.from ~= M.boss() then return true end
        local list = {}
        for key in (msg[3] or ""):gmatch("[^,]+") do list[key] = true end
        for key in pairs(remote) do if not list[key] then remote[key] = nil end end
        M.wreckList(list)
        hostList, hostListAt = list, now()
        return true
    end
    return false
end

return M
