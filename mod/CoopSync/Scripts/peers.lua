-- The other players, up to seven of them. Each is shown as a puppet: the
-- player character mesh on a SkeletalMeshActor placed at the positions that
-- player sends. It has no controller, so no game systems react to it.
--
-- A player is known by its slot (net.lua: the host is 1, guests 2..8), the
-- msg.from of everything it sends. Until 0.2.29 there was one "other player"
-- and all of this lived in main.lua as single variables; every piece of state
-- is now kept per player in M.list[slot].
local M = {}

local UEHelpers = require("UEHelpers")
local anim = require("anim")
local boat = require("boat")

local log, localPC, realTime, console
local PUPPET_FILE

-- slot -> player. Fields other modules may read: id, name, puppet (may be nil
-- or no longer valid: use M.puppet(id)), target (last position received).
M.list = {}
-- Called with (id, player) when a player goes (left, timed out, session over),
-- before its puppet is destroyed: modules drop what they keep per player.
local leaveListeners = {}
-- Called with (id, player, actor) when a player's puppet has been made.
local puppetListeners = {}

local PUPPET_MESH = "/Game/Characters/Mechanical_Light_01_A/SKM_PlayerCharacter.SKM_PlayerCharacter"
-- The pawn location is the capsule centre and the mesh faces +Y.
local PUPPET_Z_OFFSET, PUPPET_YAW_OFFSET = -102, -90

-- Locomotion fallback: the game's own sequences for the player skeleton
-- (SK_Mannequin), picked by how fast the other player moves. Speeds in cm/s.
-- Only used until the first gait state has arrived (anim.lua).
local ANIMS = {
    idle = "/Game/Characters/Mannequins/Animations/Manny/MM_Idle.MM_Idle",
    walk = "/Game/Animations/UTA/AnimSeq_Traversal_Movement_Walk_Forward.AnimSeq_Traversal_Movement_Walk_Forward",
    run = "/Game/Animations/UTA/AnimSeq_Traversal_Movement_Run_Forward1.AnimSeq_Traversal_Movement_Run_Forward1",
    sprint = "/Game/Animations/UTA/AnimSeq_Traversal_Movement_Sprint.AnimSeq_Traversal_Movement_Sprint",
}
local ANIM_SPEED = { walk = 160, run = 380, sprint = 600 }

-- Positions carry the sender's time and the puppet is placed every frame,
-- interpolated PUPPET_DELAY behind (like boat.lua and npc.lua). Placed per
-- tick, halfway toward the newest position, it jumped 15 times a second and
-- trailed behind.
-- 0.12 ran out when a position arrived 0.10-0.13 s after the last one (seen
-- in the docka log line) and the guest's puppet stopped for a moment.
-- Over Steam between two homes the arrival times vary more than on one computer, and
-- players "teleported from place to place" (player report 2026-11-22): the delay grows
-- with the jitter seen in the last seconds (how much later than the quickest a position
-- arrived), from PUPPET_DELAY up to PUPPET_DELAY_MAX.
local PUPPET_DELAY = 0.16
local PUPPET_DELAY_MAX = 0.5
-- Per 1/30 s of the sender's clock: the peak fades over a few seconds. By time,
-- not per position: a still player sends 4 a second (gate.lua), and counted
-- per position a peak stayed seven times as long.
local JITTER_DECAY = 0.98
local MAX_EXTRAPOLATE = 0.2
-- How far behind the receiver's clock a puppet is shown (offset + delay),
-- eased toward its target: set at once, a grown delay put the puppet back
-- in one jump. Up at most 10 % of real time (it slows down), down 5 %.
local LAG_UP, LAG_DOWN = 0.10, 0.05
-- The legs follow the puppet's shown movement (sample to sample, in the frame
-- it is placed in), smoothed over VEL_TAU; a jump (respawn, new world) is not
-- movement.
local VEL_TAU, VEL_MAX = 0.08, 3000
-- With seven puppets the animation is the larger cost per frame (placing is
-- skipped for a puppet that has not moved). One further away than FAR_CM from
-- the own player is animated FAR_ANIM_HZ times a second: at that distance the
-- steps cannot be told apart.
local FAR_CM, FAR_ANIM_HZ = 6000, 10

local function frozen() return Coop and Coop.freezePuppet end

local function valid(a)
    return a ~= nil and a:IsValid()
end

local function newPlayer(id)
    return {
        id = id, name = nil, puppet = nil, target = nil, marker = nil,
        posBuf = {}, posOffset = nil, posRelaxedAt = nil, lastPosSeq = 0,
        jitterPeak = 0, playLag = nil, playLagAt = nil, delay = PUPPET_DELAY,
        -- Gaps over 0.1 s, for the log: in the arrival times (transport) and in
        -- the sender's stamps (the sender itself was late).
        posGap = { at = 0, n = 0, recvMax = 0, sendMax = 0, lastRecv = nil, lastSt = nil },
        speed = 0, lastTarget = nil, lastTargetT = nil, animState = nil, lastSpeedLog = 0,
        -- What the puppet is attached to (boat key or false), decided in the
        -- tick; a pose equal to the last one placed is not placed again.
        on = false, placed = nil,
        velPrev = nil, velWorld = { x = 0, y = 0, z = 0 }, vel = nil,
        lastAnimAt = -100, far = false,
        anim = anim.newState(),
    }
end

function M.init(logFn, localPCFn, realTimeFn, consoleFn, ioName)
    log, localPC, realTime, console = logFn, localPCFn, realTimeFn, consoleFn
    PUPPET_FILE = "ue4ss/Mods/CoopSync/io/" .. ioName .. "/puppet.txt"
end

function M.onLeave(fn) leaveListeners[#leaveListeners + 1] = fn end
function M.onPuppet(fn) puppetListeners[#puppetListeners + 1] = fn end

-- A player of the session (lobby.lua says who is in: the host hears it from
-- coopnet, a guest from the host's roster). Only these have puppets: a late
-- position from a player that has left must not bring it back.
function M.ensure(id)
    id = tonumber(id)
    if not id or id < 1 or id > 8 then return nil end
    local p = M.list[id]
    if not p then
        p = newPlayer(id)
        M.list[id] = p
        log("spelare %d: ny", id)
    end
    return p
end

-- The player in a slot, or nil when nobody is there.
function M.find(id) return M.list[tonumber(id) or -1] end
M.get = M.find

function M.count()
    local n = 0
    for _ in pairs(M.list) do n = n + 1 end
    return n
end

-- Slots in order, so every game goes through the players the same way.
function M.ids()
    local ids = {}
    for id in pairs(M.list) do ids[#ids + 1] = id end
    table.sort(ids)
    return ids
end

-- A player's puppet when it stands in the world, else nil.
function M.puppet(id)
    local p = M.list[tonumber(id) or -1]
    if p and valid(p.puppet) then return p.puppet end
    return nil
end

-- Every puppet standing in the world: fn(id, actor, player).
function M.each(fn)
    for _, id in ipairs(M.ids()) do
        local p = M.list[id]
        if valid(p.puppet) then fn(id, p.puppet, p) end
    end
end

-- { id = actor } of the puppets standing in the world.
function M.puppets()
    local out = {}
    for id, p in pairs(M.list) do
        if valid(p.puppet) then out[id] = p.puppet end
    end
    return out
end

-- Any one puppet (the lowest slot): what "the other player" was while there
-- was only one. For code that only needs to know whether someone is there.
function M.any()
    for _, id in ipairs(M.ids()) do
        local p = M.list[id]
        if valid(p.puppet) then return p.puppet, id end
    end
    return nil
end

-- The puppet nearest to a world location: actor, id, distance (cm).
function M.nearest(loc)
    local best, bestId, bestD
    if not loc then return nil end
    for id, p in pairs(M.list) do
        if valid(p.puppet) then
            local l = p.puppet:K2_GetActorLocation()
            local d = math.sqrt((l.X - loc.X) ^ 2 + (l.Y - loc.Y) ^ 2 + (l.Z - loc.Z) ^ 2)
            if not bestD or d < bestD or (d == bestD and id < bestId) then best, bestId, bestD = p.puppet, id, d end
        end
    end
    return best, bestId, bestD
end

-- Whose puppet an actor is (by address), or nil.
function M.idOf(actor)
    if not valid(actor) then return nil end
    local addr = actor:GetAddress()
    for id, p in pairs(M.list) do
        if valid(p.puppet) and p.puppet:GetAddress() == addr then return id end
    end
    return nil
end

function M.name(id)
    local p = M.list[tonumber(id) or -1]
    return p and p.name or nil
end

local function markerName(p)
    return p.name or ("Player " .. tostring(p.id))
end

function M.setName(id, name)
    local p = M.get(id)
    if not p or not name or name == "" or p.name == name then return end
    p.name = name
    -- The dot on a puppet already standing takes the new name.
    if p.marker and p.marker:IsValid() then
        pcall(function() p.marker.properties.DisplayName = FText(markerName(p)) end)
    end
end

-- Has the host's position arrived (the guest's loading view waits for it)?
function M.hostSeen()
    local h = M.list[1]
    return h ~= nil and h.target ~= nil
end

local function animAsset(name)
    local path = ANIMS[name]
    local a = StaticFindObject(path)
    if a and a:IsValid() then return a end
    local ok, loaded = pcall(LoadAsset, path)
    if ok and loaded and loaded:IsValid() then return loaded end
end

local function stateFor(v)
    if v < 40 then return "idle" end
    if v < 270 then return "walk" end
    if v < 500 then return "run" end
    return "sprint"
end

local function trackSpeed(p, t)
    -- Switching between world and boat coordinates is not movement.
    if p.lastTarget and p.lastTarget.boat ~= t.boat then p.lastTarget = nil end
    if p.lastTarget and p.lastTargetT and t.st > p.lastTargetT then
        local dx, dy = t.x - p.lastTarget.x, t.y - p.lastTarget.y
        local v = math.sqrt(dx * dx + dy * dy) / (t.st - p.lastTargetT)
        if v < 3000 then p.speed = p.speed * 0.85 + v * 0.15 end
    end
    p.lastTarget, p.lastTargetT = t, t.st
end

local function notePosGap(p, st)
    local r = realTime()
    local g = p.posGap
    if g.lastRecv then
        local dr, ds = r - g.lastRecv, st - g.lastSt
        -- A still sender's planned gaps (one line per 0.25 s, gate.lua) are no
        -- gaps: counted is a send gap past that, or arriving 0.1 s later than sent.
        if ds > 0.3 or dr - math.max(ds, 0) > 0.1 then g.n = g.n + 1 end
        g.recvMax, g.sendMax = math.max(g.recvMax, dr), math.max(g.sendMax, ds)
    end
    g.lastRecv, g.lastSt = r, st
    if r - g.at >= 5 then
        if g.n > 0 then log("docka %d: %d luckor över 0,1 s, längsta ankomst %.0f ms, längsta avsändning %.0f ms, jitter %.0f ms", p.id, g.n, g.recvMax * 1000, g.sendMax * 1000, p.jitterPeak * 1000) end
        g.at, g.n, g.recvMax, g.sendMax = r, 0, 0, 0
    end
end

local function addPosSample(p, t)
    local buf = p.posBuf
    -- The other game loaded a world and its clock started over.
    if #buf > 0 and t.st < buf[#buf].st - 1 then
        buf = {}
        p.posBuf, p.posOffset, p.jitterPeak, p.playLag = buf, nil, 0, nil
        p.posGap.lastRecv = nil
        -- A montage waiting for a moment of the old clock plays as it came.
        if p.anim then p.anim.actionSt = nil end
    end
    local prevSt = p.posGap.lastSt
    notePosGap(p, t.st)
    local off = realTime() - t.st
    -- The smallest offset is the one with the least delay; a much larger one
    -- means the other game restarted and its clock with it.
    if not p.posOffset or off < p.posOffset or off - p.posOffset > 1 then p.posOffset = off end
    t.off = off
    local decay = JITTER_DECAY
    if prevSt then decay = math.min(1, JITTER_DECAY ^ math.max(0, (t.st - prevSt) * 30)) end
    p.jitterPeak = math.max(p.jitterPeak * decay, off - p.posOffset)
    -- Positions go unreliable: one arriving after a newer one is dropped. Appended in
    -- arrival order, it put the puppet back and forth.
    if #buf > 0 and t.st <= buf[#buf].st and buf[#buf].boat == t.boat then return end
    if #buf > 0 and buf[#buf].boat ~= t.boat then
        buf = {}
        p.posBuf = buf
    end
    buf[#buf + 1] = t
    if #buf > 30 then table.remove(buf, 1) end
end

local function wrapYaw(a) return (a + 180) % 360 - 180 end

local function puppetSample(p)
    local buf = p.posBuf
    local n = #buf
    -- p.renderT: the moment of the other player's clock shown this frame
    -- (anim.lua plays a stamped montage by it).
    p.renderT = nil
    if n == 0 or not p.posOffset then return p.target end
    local t = realTime()
    p.posOffset = boat.relaxOffset(p.posOffset, buf, t - (p.posRelaxedAt or t))
    p.posRelaxedAt = t
    local delay = math.min(PUPPET_DELAY_MAX, math.max(PUPPET_DELAY, p.jitterPeak + 0.06))
    local want = p.posOffset + delay
    local dt = p.playLagAt and math.max(0, t - p.playLagAt) or 0
    p.playLagAt = t
    if not p.playLag or math.abs(want - p.playLag) > 1 then
        p.playLag = want
    elseif want > p.playLag then
        p.playLag = p.playLag + math.min(want - p.playLag, LAG_UP * dt)
    else
        p.playLag = p.playLag - math.min(p.playLag - want, LAG_DOWN * dt)
    end
    p.delay = p.playLag - p.posOffset
    local renderT = t - p.playLag
    p.renderT = renderT
    for i = n - 1, 1, -1 do
        local a, b = buf[i], buf[i + 1]
        if a.st <= renderT and renderT <= b.st then
            local k = (renderT - a.st) / math.max(b.st - a.st, 0.001)
            return { x = a.x + (b.x - a.x) * k, y = a.y + (b.y - a.y) * k, z = a.z + (b.z - a.z) * k,
                yaw = a.yaw + wrapYaw(b.yaw - a.yaw) * k, boat = b.boat, a = a.a }
        end
    end
    local last = buf[n]
    if n >= 2 and renderT > last.st then
        local prev = buf[n - 1]
        local k = math.min(renderT - last.st, MAX_EXTRAPOLATE) / math.max(last.st - prev.st, 0.001)
        return { x = last.x + (last.x - prev.x) * k, y = last.y + (last.y - prev.y) * k, z = last.z + (last.z - prev.z) * k,
            yaw = last.yaw, boat = last.boat, a = last.a }
    end
    return renderT < buf[1].st and buf[1] or last
end

-- Set by main: is this player sitting in a vehicle (not the boat)?
M.seated = function() return false end

local function animatePuppet(p, dt)
    local skc = p.puppet.SkeletalMeshComponent
    if anim.apply(p.anim, skc, p.vel, p.delay, dt, M.seated(p.id), p.renderT) then return end
    local want = stateFor(p.speed)
    if want ~= p.animState then
        local a = animAsset(want)
        if a then
            skc:PlayAnimation(a, true)
            p.animState = want
        end
    end
    local ref = ANIM_SPEED[p.animState]
    if ref then pcall(function() skc:SetPlayRate(math.max(0.6, math.min(1.6, p.speed / ref))) end) end
    if os.time() - p.lastSpeedLog >= 5 and p.speed > 40 then
        p.lastSpeedLog = os.time()
        log("docka %d: fart %.0f cm/s, %s", p.id, p.speed, tostring(p.animState))
    end
end

-- A copy of the boat's map/HUD marker on the puppet, so the other player can
-- be found through walls.
local LOCATOR_CLASS = "/Script/Voyage.VoyageLocatorComponent"
local MARKER_INDICATOR = "/Game/Data/Indicator/DA_Indicator_Basic.DA_Indicator_Basic"
local MARKER_RANGE = 30000
local function addMarker(p, actor)
    local ok, locs = pcall(FindObjects, 0, "VoyageLocatorComponent", "", 0, 0x10, false)
    local src
    for _, l in ipairs((ok and locs) or {}) do
        local okN, name = pcall(function() return l.properties.Name:ToString() end)
        if okN and name == "Mainboat" then
            local owner = l:GetOwner()
            if owner and owner:IsValid() then src = l break end
        end
    end
    if not src then log("markör: hittar ingen förlaga") return end
    local comp = actor:AddComponentByClass(StaticFindObject(LOCATOR_CLASS), false,
        { Translation = { X = 0, Y = 0, Z = 190 }, Rotation = { X = 0, Y = 0, Z = 0, W = 1 }, Scale3D = { X = 1, Y = 1, Z = 1 } }, false)
    comp.properties = src.properties
    -- One locator per player: with the same name and hash key for all, the
    -- second player's dot replaced the first one's.
    comp.properties.Name = "Kompis" .. p.id
    comp.properties.Group = "Kompis"
    comp.properties.DisplayName = FText(markerName(p))
    comp.LocationAsset = src.LocationAsset
    -- The game's plain dot with the friend's name, shown through walls up to
    -- 300 m, instead of the boat's own icon (user's choice 2026-11-18).
    local okI, errI = pcall(function()
        local ind = StaticFindObject(MARKER_INDICATOR)
        if not (ind and ind:IsValid()) then ind = LoadAsset(MARKER_INDICATOR) end
        if ind and ind:IsValid() then comp.OverrideIndicator = ind end
        local q = comp.properties
        q.bUseConfigAsset = false
        local c = q.Config
        c.VisibilityRange = { X = 0, Y = MARKER_RANGE }
        -- EVoyageLocatorStateFlag: 0 always, 1 never (1 hid the dot at first).
        c.Type = 1   -- EVoyageLocatorType::Player
        c.ShowInHud, c.ShowIconInHud, c.ShowNameInHud, c.ShowDistanceInHud = 0, 0, 0, 0
        c.ShowInMap, c.ShowIconInMap, c.ShowNameInMap = 0, 0, 0
        c.ShowGroupInHud, c.ShowGroupInMap = 1, 1
    end)
    if not okI then log("markör: pricken gick inte att sätta: %s", tostring(errI)) end
    comp:SetHashKey("CoopKompis" .. p.id)
    comp:BPRegisterLocator()
    p.marker = comp
    log("markör på docka %d", p.id)
end

-- Players must not walk or spawn into each other (tested 2026-11-17): a
-- player-sized capsule on the puppet, query only and answering nothing but
-- Pawn, so the local player's movement is blocked and pushed out while the
-- boat, crates and the E trace pass through it. The actor stands at its feet.
local function addBlocker(actor)
    local cap = actor:AddComponentByClass(StaticFindObject("/Script/Engine.CapsuleComponent"), false,
        { Translation = { X = 0, Y = 0, Z = 90 }, Rotation = { X = 0, Y = 0, Z = 0, W = 1 }, Scale3D = { X = 1, Y = 1, Z = 1 } }, false)
    cap:SetCapsuleSize(34, 90, true)
    cap:SetCollisionObjectType(2)
    cap:SetCollisionResponseToAllChannels(0)
    cap:SetCollisionResponseToChannel(2, 2)
    cap:SetGenerateOverlapEvents(false)
    cap:SetCollisionEnabled(1)
    log("dockans kapsel: blockerar gubbar")
end

-- Swarm creatures go for the nearest player (tested 2026-11-17): the puppet
-- gets a swarm attractor like the player's, so in each game the creatures are
-- drawn to whichever is nearer. Damage only lands in a player's own game.
local function addSwarmAttractor(actor)
    local cls = StaticFindObject("/Script/Voyage.VoyageSwarmAttractorComponent")
    local src = localPC().Pawn:GetComponentByClass(cls)
    if not (src and src:IsValid()) then return end
    local dst = actor:AddComponentByClass(cls, false,
        { Translation = { X = 0, Y = 0, Z = 90 }, Rotation = { X = 0, Y = 0, Z = 0, W = 1 }, Scale3D = { X = 1, Y = 1, Z = 1 } }, false)
    for _, f in ipairs({ "Enabled", "Multiplier", "UseWeaponAbilityAgainst", "AttractorTypes", "AttractorTypeOverrides" }) do
        pcall(function() dst[f] = src[f] end)
    end
    -- The attractor alone is never a target: the particles pick a spawner
    -- volume, and the handler makes a target dummy only for an actor that has
    -- one (the player, batteries; bench 2026-11-17).
    local volCls = StaticFindObject("/Script/Voyage.VoyageSpawnerVolume")
    local srcVol = localPC().Pawn:GetComponentByClass(volCls)
    local vol = actor:AddComponentByClass(volCls, false,
        { Translation = { X = 0, Y = 0, Z = 90 }, Rotation = { X = 0, Y = 0, Z = 0, W = 1 }, Scale3D = { X = 1, Y = 1, Z = 1 } }, false)
    if srcVol and srcVol:IsValid() then
        pcall(function() vol.Radius = srcVol.Radius vol.bEnabled = srcVol.bEnabled end)
    end
    log("dockan lockar svärmdjur")
end

-- The summoned puppet is the SkeletalMeshActor without a mesh. It is found by
-- searching after the summon; a NotifyOnNewObject callback would enter Lua for
-- every such actor streamed in during loading, which has crashed UE4SS.
-- One puppet is made at a time: "summon" gives no handle on what it made, so
-- two players' puppets asked for together could not be told apart.
local summon            -- { id, at }: whose puppet is being made, and since when
local SUMMON_RETRY, SUMMON_GIVE_UP = 5, 20

local function savePuppetNames()
    local f = io.open(PUPPET_FILE, "w")
    if not f then return end
    for _, p in pairs(M.list) do
        if valid(p.puppet) then f:write(p.puppet:GetFullName():match("%S+%s+(%S+)") or "", "\n") end
    end
    f:close()
end

local function adoptPuppet(p)
    local ok, found = pcall(FindObjects, 0, "SkeletalMeshActor", "", 0, 0, true)
    local candidates = (ok and found) or {}
    for i = #candidates, 1, -1 do
        local actor = candidates[i]
        local okM, meshless = pcall(function()
            if not actor:IsValid() then return false end
            local m = actor.SkeletalMeshComponent:GetSkinnedAsset()
            return not (m and m:IsValid())
        end)
        if okM and meshless then
            local skc = actor.SkeletalMeshComponent
            skc:SetSkeletalMeshAsset(StaticFindObject(PUPPET_MESH))
            pcall(function() skc:SetCollisionEnabled(0) end)
            local okS, errS = pcall(addSwarmAttractor, actor)
            if not okS then log("dockans svärmlockare: %s", tostring(errS)) end
            local okC, errC = pcall(addBlocker, actor)
            if not okC then
                log("dockans kapsel: %s", tostring(errC))
                actor:SetActorEnableCollision(false)
            end
            p.puppet, p.animState, p.on, p.placed, p.velPrev, p.marker = actor, nil, false, nil, nil, nil
            anim.reset(p.anim)
            local okK, errK = pcall(addMarker, p, actor)
            if not okK then log("markör-fel: %s", tostring(errK)) end
            log("docka %d skapad: %s", p.id, actor:GetFullName())
            savePuppetNames()
            for _, fn in ipairs(puppetListeners) do
                local okL, errL = pcall(fn, p.id, p, actor)
                if not okL then log("docka %d: lyssnare: %s", p.id, tostring(errL)) end
            end
            return true
        end
    end
    return false
end

-- A hot reload starts a fresh Lua state, so the previous puppets are found by
-- the names saved when they were adopted and removed.
function M.removeOld()
    local f = io.open(PUPPET_FILE, "r")
    if not f then return end
    local paths = {}
    for line in f:lines() do if line ~= "" then paths[#paths + 1] = line end end
    f:close()
    os.remove(PUPPET_FILE)
    for _, path in ipairs(paths) do
        local old = StaticFindObject(path)
        if old and old:IsValid() then
            old:K2_DestroyActor()
            log("gammal docka borttagen: %s", path)
        end
    end
end

local function trackPuppetVel(p, s)
    local t = realTime()
    local q = p.velPrev
    if q and q.boat == (s.boat or false) then
        local dt = t - q.t
        if dt < 0.002 then return end
        local vx, vy, vz = (s.x - q.x) / dt, (s.y - q.y) / dt, (s.z - q.z) / dt
        if vx * vx + vy * vy > VEL_MAX * VEL_MAX then
            p.velWorld = { x = 0, y = 0, z = 0 }
        else
            local k = 1 - math.exp(-dt / VEL_TAU)
            local w = p.velWorld
            p.velWorld = { x = w.x + (vx - w.x) * k, y = w.y + (vy - w.y) * k, z = w.z + (vz - w.z) * k }
        end
    else
        p.velWorld = { x = 0, y = 0, z = 0 }
    end
    p.velPrev = { x = s.x, y = s.y, z = s.z, t = t, boat = s.boat or false }
    local r = math.rad(s.yaw)
    local c, sn = math.cos(r), math.sin(r)
    local w = p.velWorld
    p.vel = { fwd = w.x * c + w.y * sn, right = -w.x * sn + w.y * c, up = w.z }
end

-- Every frame (boat.lua's frame hook) and every tick: the puppet where the
-- interpolated sample says, in the boat's frame when it is attached to one.
local function placePuppet(p)
    if not valid(p.puppet) then return end
    local s = puppetSample(p)
    if not s or (s.boat or false) ~= p.on then return end
    trackPuppetVel(p, s)
    if s.a then anim.stamped(p.anim, s.a) end
    -- A player standing on a bobbing boat sends positions that wobble by
    -- hundredths of a centimetre; placing (about 85 µs) is skipped for those.
    local q = p.placed
    if q and math.abs(q.x - s.x) < 0.3 and math.abs(q.y - s.y) < 0.3 and math.abs(q.z - s.z) < 0.3
        and math.abs(wrapYaw(q.yaw - s.yaw)) < 0.3 then return end
    p.placed = s
    local rot = Rot(0, s.yaw + PUPPET_YAW_OFFSET, 0)
    local loc = { X = s.x, Y = s.y, Z = s.z + PUPPET_Z_OFFSET }
    if s.boat then
        -- Placed in the world from the boat's pose (the attachment stays): the
        -- relative setter has a hit result out parameter that leaks in UE4SS.
        local b = boat.find(s.boat)
        if not b then return end
        local kml = UEHelpers.GetKismetMathLibrary()
        loc = kml:TransformLocation(b:GetTransform(), loc)
        rot = kml:ComposeRotators(rot, b:K2_GetActorRotation())
    end
    boat.moveActor(p.puppet, loc, rot)
end

local function animateFrame(p, force)
    if not valid(p.puppet) then return end
    local t = realTime()
    if p.far and not force and t - p.lastAnimAt < 1 / FAR_ANIM_HZ then return end
    local dt = math.min(0.25, t - p.lastAnimAt)
    p.lastAnimAt = t
    local okA, errA = pcall(animatePuppet, p, dt)
    if not okA then log("anim-fel (docka %d): %s", p.id, tostring(errA)) end
end

local function updatePuppet(p, ownLoc)
    if not p.target then return end
    if not valid(p.puppet) then
        p.puppet = nil
        local now = os.time()
        if summon and summon.id == p.id then
            if adoptPuppet(p) then
                summon = nil
            elseif now - summon.at >= SUMMON_RETRY then
                -- A summon sent while the world is still loading is lost, so retry.
                summon.at = now
                console("summon SkeletalMeshActor")
            end
        elseif not summon or not M.list[summon.id] or not M.list[summon.id].target or now - summon.first >= SUMMON_GIVE_UP then
            summon = { id = p.id, at = now, first = now }
            console("summon SkeletalMeshActor")
        end
        return
    end
    -- On a boat the puppet is attached to it and placed in the boat's frame,
    -- so it moves with the boat every frame and only deck movement animates.
    local deck = p.target.boat and boat.find(p.target.boat)
    local root = p.puppet.RootComponent
    local parent = root:GetAttachParent()
    local attachedTo = parent and parent:IsValid() and parent:GetOwner()
    if deck then
        if not (attachedTo and attachedTo:IsValid() and attachedTo:GetAddress() == deck:GetAddress()) then
            p.puppet:K2_AttachToActor(deck, FName("None"), 1, 1, 1, false)
            log("docka %d fäst på båten %s", p.id, p.target.boat)
        end
    elseif attachedTo and attachedTo:IsValid() then
        p.puppet:K2_DetachFromActor(1, 1, 1)
        log("docka %d lossad från båten", p.id)
    end
    local on = deck and p.target.boat or false
    if on ~= p.on then p.on, p.placed = on, nil end
    if ownLoc then
        local l = p.puppet:K2_GetActorLocation()
        local dx, dy, dz = l.X - ownLoc.X, l.Y - ownLoc.Y, l.Z - ownLoc.Z
        p.far = dx * dx + dy * dy + dz * dz > FAR_CM * FAR_CM
    end
    placePuppet(p)
    if realTime() - p.lastAnimAt > 0.2 then animateFrame(p, true) end
end

-- The mod loop (20 a second): puppets are made, fastened to the boat their
-- player stands on, and placed if the frame hook is not running.
function M.tick()
    if frozen() then return end
    local ownLoc
    pcall(function()
        local pawn = localPC().Pawn
        if valid(pawn) then ownLoc = pawn:K2_GetActorLocation() end
    end)
    for _, id in ipairs(M.ids()) do
        local p = M.list[id]
        local ok, err = pcall(updatePuppet, p, ownLoc)
        if not ok then log("docka %d: %s", id, tostring(err)) end
    end
end

-- Every rendered frame.
function M.frame()
    if frozen() then return end
    for _, p in pairs(M.list) do
        if p.puppet then
            placePuppet(p)
            animateFrame(p)
        end
    end
end

-- boat.find for onPos, kept FIND_MEMO s: it is 3 game calls, and with seven
-- players the pos lines asked it some 600 times a second. Only whether the
-- boat is here is used from it, nothing is called on it. A boat swapped
-- in boat.lua's table (another world, a rescan) is looked up again.
local FIND_MEMO = 0.05
local findMemo = {}         -- key -> { b, raw, at }
local function findBoat(key)
    local t = realTime()
    local m = findMemo[key]
    if m and t - m.at < FIND_MEMO and t >= m.at and boat.raw(key) == m.raw then return m.b end
    local b = boat.find(key)
    if not m then
        m = {}
        findMemo[key] = m
    end
    m.b, m.raw, m.at = b, boat.raw(key), t
    return b
end

-- A "pos" message: the sender's place, 30 a second while moving, 4 a second
-- while still (gate.lua).
--   msg[3] sender's clock; 4-7 world x y z yaw; 8 boat key and 9-12 the place
--   in that boat's frame; 13-17 the gait (anim.fields).
function M.onPos(msg)
    local p = M.get(msg.from)
    if not p then return end
    local s = tonumber(msg[2])
    if not (s and (s > p.lastPosSeq or s < p.lastPosSeq - 50)) then return end
    p.lastPosSeq = s
    local st = tonumber(msg[3])
    local t = { x = tonumber(msg[4]), y = tonumber(msg[5]), z = tonumber(msg[6]), yaw = tonumber(msg[7]) }
    local rel = { x = tonumber(msg[9]), y = tonumber(msg[10]), z = tonumber(msg[11]), yaw = tonumber(msg[12]) }
    if msg[8] and msg[8] ~= "" and rel.x and rel.y and rel.z and rel.yaw and findBoat(msg[8]) then
        rel.boat = msg[8]
        t = rel
    end
    if not (st and t.x and t.y and t.z and t.yaw) then return end
    t.st = st
    if msg[16] and msg[16] ~= "" then
        t.a = { fwd = tonumber(msg[13]) or 0, right = tonumber(msg[14]) or 0, up = tonumber(msg[15]) or 0,
            flags = msg[16], ladder = tonumber(msg[17]) or 0 }
    end
    p.target = t
    addPosSample(p, t)
    trackSpeed(p, t)
end

-- Where a player is: its puppet's location, or nil.
function M.location(id)
    local a = M.puppet(id)
    return a and a:K2_GetActorLocation() or nil
end

local function destroyPuppet(p)
    if valid(p.puppet) then
        pcall(function() p.puppet:K2_DestroyActor() end)
    end
    p.puppet, p.marker = nil, nil
end

-- A player has gone: its puppet is taken away and its slot is free again.
function M.remove(id)
    id = tonumber(id)
    local p = id and M.list[id]
    if not p then return end
    for _, fn in ipairs(leaveListeners) do
        local ok, err = pcall(fn, id, p)
        if not ok then log("spelare %d: lämna-lyssnare: %s", id, tostring(err)) end
    end
    destroyPuppet(p)
    M.list[id] = nil
    if summon and summon.id == id then summon = nil end
    log("spelare %d: borta", id)
    savePuppetNames()
end

-- The session is over: everyone goes.
function M.clear()
    for _, id in ipairs(M.ids()) do M.remove(id) end
    summon = nil
end

-- Left a world (title screen): the puppets went with it, and every game's
-- clock starts over with the next world, so the old stamps mean nothing. The
-- players themselves stay (their names, their slots).
function M.worldLeft()
    findMemo = {}
    for _, p in pairs(M.list) do
        p.puppet, p.marker, p.target = nil, nil, nil
        p.posBuf, p.posOffset, p.posRelaxedAt, p.jitterPeak, p.playLag, p.playLagAt = {}, nil, nil, 0, nil, nil
        p.posGap.lastRecv, p.posGap.lastSt = nil, nil
        p.lastTarget, p.lastTargetT, p.speed = nil, nil, 0
        p.on, p.placed, p.velPrev, p.vel, p.animState = false, nil, nil, nil, nil
        anim.reset(p.anim)
    end
    summon = nil
end

return M
