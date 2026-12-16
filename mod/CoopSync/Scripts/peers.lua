-- The other players, up to seven of them. Each is shown as a puppet: the
-- player character mesh on a SkeletalMeshActor placed at the positions that
-- player sends. It has no controller, so no game systems react to it.
--
-- A player is known by its slot (net.lua: the host is 1, guests 2..MAX_PLAYERS), the
-- msg.from of everything it sends. Until 0.2.29 there was one "other player"
-- and all of this lived in main.lua as single variables; every piece of state
-- is now kept per player in M.list[slot].
local M = {}

local UEHelpers = require("UEHelpers")
local anim = require("anim")
local boat = require("boat")
local native = require("native")
local log = require("log")
local json = require("json")
local store = require("store")
local alive = require("alive")
local MAX_PLAYERS = require("maxplayers")

local marks = require("marks")
local localPC, realTime, console

-- slot -> player. Fields other modules may read: id, name, puppet (may be nil
-- or no longer valid: use M.puppet(id)), target (last position received).
M.list = {}
-- lobby's record of a slot (the colour), set by main.lua.
M.infoOf = function() end
-- Called with (id, player) when a player goes (left, timed out, session over),
-- before its puppet is destroyed: modules drop what they keep per player.
local leaveListeners = {}
-- Called with (id, player, actor) when a player's puppet has been made.
local puppetListeners = {}

local PUPPET_MESH = "/Game/Characters/Mechanical_Light_01_A/SKM_PlayerCharacter.SKM_PlayerCharacter"
-- The pawn location is the capsule centre and the mesh faces +Y.
local PUPPET_Z_OFFSET, PUPPET_YAW_OFFSET = -102, -90

-- Each puppet as a player character of its own (upstream 0.2.39, Not The Last
-- Caretaker's way): the game's own anim blueprint moves its legs, upper body and
-- montages. The old mesh puppets come back with an empty file io/old_puppet.txt
-- in the mod folder (read once, at start), e.g. if seven characters cost too many
-- frames. The character stands where the other player's character stood (the
-- capsule centre), the mesh puppet's actor at the feet, facing +Y.
local PP = {
    on = (function()
        -- Until 0.3.30 gammal_docka.txt.
        local f = io.open(store.renamed("ue4ss/Mods/CoopSync/io/gammal_docka.txt", "ue4ss/Mods/CoopSync/io/old_puppet.txt"), "r")
        if f then f:close() return false end
        return true
    end)(),
    class = "/Game/Blueprints/BP_FirstPersonCharacter_New.BP_FirstPersonCharacter_New_C",
    -- Taken off the spawned character: it must not be saved, stream the world
    -- around itself, be seen by the AI or lay its post process over the view.
    strip = {
        "/Script/Voyage.VoyagePersistentActorComponent", "/Script/Engine.WorldPartitionStreamingSourceComponent",
        "/Script/AIModule.AIPerceptionStimuliSourceComponent", "/Script/Engine.PostProcessComponent",
    },
    STREAM = "/Script/Engine.WorldPartitionStreamingSourceComponent",
    RETRY = 5,              -- s between two spawns for one player
    -- Characters spawned per tick for all players together (and left in
    -- this tick): a join into a full session made up to seven in one tick.
    SPAWNS_PER_TICK = 1, spawnsLeft = 1,
    CHECK = 1,              -- s between two checks whether a character broke
}
anim.pawnMode = PP.on
M.pawnMode = PP.on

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
-- interpolated a little behind (like boat.lua and npc.lua). Placed per
-- tick, halfway toward the newest position, it jumped 15 times a second and
-- trailed behind.
-- How far behind, and by which clock: rt.lua, one per player for everything that
-- player moves. It grew out of this file (0.12 ran out, and over Steam between two
-- homes players "teleported from place to place", player report 2026-11-22).
local RT = require("rt")
local MAX_EXTRAPOLATE = 0.2
-- The legs follow the puppet's shown movement (sample to sample, in the frame
-- it is placed in), smoothed over VEL_TAU; a jump (respawn, new world) is not
-- movement.
local VEL_TAU, VEL_MAX = 0.08, 3000
-- With seven puppets the animation is the larger cost per frame (placing is
-- skipped for a puppet that has not moved). One further away than FAR_CM from
-- the own player is animated FAR_ANIM_HZ times a second: at that distance the
-- steps cannot be told apart.
local FAR_CM, FAR_ANIM_HZ = 6000, 10
-- A puppet that is far (FAR_CM) and was not drawn in the last LOD_SEEN s (the
-- tick asks the engine, WasRecentlyRendered) is placed LOD_HZ times a second
-- instead of every frame: it is behind the camera or a wall, and nobody sees
-- it step. Near or drawn puppets stay every frame (a cap judders at 120 Hz),
-- and so does one on a deck (it moves with the boat). M.lod = false turns it off.
local LOD_HZ, LOD_SEEN = 10, 0.2
M.lod = true
-- The attachment to a deck is checked when the boat (or its actor) changes,
-- and else every ATTACH_RECHECK s: it was 6-8 game calls per puppet per tick.
local ATTACH_RECHECK = 1

local function frozen() return Coop and Coop.freezePuppet end

local function valid(a)
    return a ~= nil and a:IsValid()
end

local function newPlayer(id)
    return {
        id = id, name = nil, puppet = nil, target = nil, marker = nil,
        posBuf = {}, seq = nil, run = nil, delay = RT.BASE,
        -- Gaps over 0.1 s, for the log: in the arrival times (transport) and in
        -- the sender's stamps (the sender itself was late).
        posGap = { at = 0, n = 0, recvMax = 0, sendMax = 0, lastRecv = nil, lastSt = nil },
        speed = 0, lastTarget = nil, lastTargetT = nil, animState = nil, lastSpeedLog = 0,
        -- What the puppet is attached to (boat key or false), decided in the
        -- tick; a pose equal to the last one placed (placed, while placedValid)
        -- is not placed again.
        on = false, placed = { x = 0, y = 0, z = 0, yaw = 0 }, placedValid = false,
        -- The per-frame tables are the player's own, filled in place (P4): a
        -- sample, the previous shown place and the velocity were new tables
        -- each frame.
        sampleOut = {}, velPrev = { x = 0, y = 0, z = 0, t = 0, boat = false }, velPrevValid = false,
        velWorld = { x = 0, y = 0, z = 0 }, vel = nil, velOut = { fwd = 0, right = 0, up = 0 },
        lastAnimAt = -100, far = false,
        -- The sender's world place from its last pos (far is worked out from
        -- it, no game call), whether the puppet was drawn lately (far ones
        -- only), when it was last placed at the LOD rate.
        wx = nil, wy = nil, wz = nil, hidden = false, lodAt = -100,
        -- Kept from the adoption (P3): the puppet's root and mesh, and the
        -- deck address it was last checked against and when next.
        root = nil, skc = nil, attAddr = nil, attCheckAt = 0,
        -- The player character puppet (PP): when it was last spawned, checked.
        spawnedAt = -100, brokenAt = -100,
        anim = anim.newState(),
    }
end

function M.init(logFn, localPCFn, realTimeFn, consoleFn, ioName)
    log, localPC, realTime, console = log.of(logFn), localPCFn, realTimeFn, consoleFn
    store.init(ioName, logFn)
end

function M.onLeave(fn) leaveListeners[#leaveListeners + 1] = fn end
function M.onPuppet(fn) puppetListeners[#puppetListeners + 1] = fn end

-- A player of the session (lobby.lua says who is in: the host hears it from
-- coopnet, a guest from the host's roster). Only these have puppets: a late
-- position from a player that has left must not bring it back.
function M.ensure(id)
    id = tonumber(id)
    if not id or id < 1 or id > MAX_PLAYERS then return nil end
    local p = M.list[id]
    if not p then
        p = newPlayer(id)
        M.list[id] = p
        log("player %d: new", id)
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

-- Does that player swim or dive (the gait it sends, anim.lua)? nil: not known.
function M.swims(id)
    local p = M.list[tonumber(id) or -1]
    local w = p and p.anim and p.anim.want
    if not (w and w.flags) then return nil end
    return w.flags:find("[WD]") ~= nil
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

-- The other players, for the senders' distance tiers (tiers.lua): the ones a
-- stream line goes to. Filled into `out` (reused by the caller: this runs every
-- stream lane run). Read by minDist2 from their last pos (wx, wy, wz): no game
-- call per object and player.
function M.watchers(out)
    out = out or {}
    local n = 0
    for _, p in pairs(M.list) do
        n = n + 1
        out[n] = p
    end
    for i = #out, n + 1, -1 do out[i] = nil end
    return out
end

-- The squared distance (cm^2) from x, y, z to the nearest of those players.
-- One whose place is not known yet (joining, loading, a new world) counts as
-- right there (0): what it is about to see goes at the full rate. Nobody
-- else in the session: math.huge.
function M.minDist2(ws, x, y, z)
    local best = math.huge
    if not (x and y and z) then return 0 end
    for i = 1, #ws do
        local p = ws[i]
        if not p.wx then return 0 end
        local dx, dy, dz = p.wx - x, p.wy - y, p.wz - z
        local d2 = dx * dx + dy * dy + dz * dz
        if d2 < best then best = d2 end
    end
    return best
end

-- As minDist2 over every other player, with no list to fill: for a sender
-- that asks about one place (its own body, one boat).
function M.nearest2(x, y, z)
    if not (x and y and z) then return 0 end
    local best = math.huge
    for _, p in pairs(M.list) do
        if not p.wx then return 0 end
        local dx, dy, dz = p.wx - x, p.wy - y, p.wz - z
        local d2 = dx * dx + dy * dy + dz * dz
        if d2 < best then best = d2 end
    end
    return best
end

-- This game's own body, as main.lua last read it for its pos line (no game
-- call here). The receivers' interpolation delay (interp.lua) asks how far an
-- object is from this player: the sender's tier is never coarser than this
-- player's own distance gives, since the sender counts this player too.
local selfPos = {}

function M.setSelf(x, y, z)
    selfPos.x, selfPos.y, selfPos.z = x, y, z
end

-- Squared distance (cm^2) from x, y, z to this player; math.huge while unknown
-- (no pos read yet in this world): then nothing is taken for near.
function M.selfDist2(x, y, z)
    if not (selfPos.x and x and y and z) then return math.huge end
    local dx, dy, dz = selfPos.x - x, selfPos.y - y, selfPos.z - z
    return dx * dx + dy * dy + dz * dz
end

-- From this game's own body to the nearest other player, squared; 0 (full
-- rate) while the own place is not known.
function M.selfNearest2()
    if not selfPos.x then return 0 end
    return M.nearest2(selfPos.x, selfPos.y, selfPos.z)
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
    if p.tag and p.tag:IsValid() then
        pcall(function() p.tag:K2_SetText(FText(markerName(p))) end)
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
        if g.n > 0 then log.debug("puppet %d: %d gaps over 0.1 s, longest arrival %.0f ms, longest send %.0f ms, jitter %.0f ms", p.id, g.n, g.recvMax * 1000, g.sendMax * 1000, RT.jitter(p.id) * 1000) end
        g.at, g.n, g.recvMax, g.sendMax = r, 0, 0, 0
    end
end

local function addPosSample(p, t)
    local buf = p.posBuf
    -- The other game started anew and its clock with it: a montage waiting for a
    -- moment of the old clock plays as it came.
    if #buf > 0 and t.st < buf[#buf].st - 1 then
        p.posGap.lastRecv = nil
        if p.anim then p.anim.actionSt = nil end
    end
    notePosGap(p, t.st)
    if #buf > 0 and buf[#buf].boat ~= t.boat then
        buf = {}
        p.posBuf = buf
    end
    RT.keep(buf, t, 30)
end

local function wrapYaw(a) return (a + 180) % 360 - 180 end

-- The sample is written into the player's own table (P4), never a buffer
-- entry handed out: those are recycled and kept as targets.
local function sampleInto(o, x, y, z, yaw, boatKey, a)
    o.x, o.y, o.z, o.yaw, o.boat, o.a, o.ex = x, y, z, yaw, boatKey, a, false
    return o
end

-- Past the newest position the puppet goes on, slowing (EX.TAU), so a late
-- position after a sharp turn puts it back only a little, and that difference
-- fades over EX.CORR_TAU (upstream 0.2.38). Straight on for up to 0.2 s, it
-- could go 60 cm past at 300 cm/s and step back in one frame.
local EX = { TAU = 0.05, CORR_TAU = 0.12, CORR_MAX = 100 }

-- s: this frame's sample (the player's own table), t: the frame's time.
local function smoothSample(p, s, t)
    local x = p.ex
    if not x then
        x = { was = false, corr = false, cx = 0, cy = 0, cz = 0, ct = 0, cboat = false, shown = false, sx = 0, sy = 0, sz = 0, sboat = false }
        p.ex = x
    end
    local sb = s.boat or false
    if x.was and not s.ex and x.shown and x.sboat == sb then
        local dx, dy, dz = x.sx - s.x, x.sy - s.y, x.sz - s.z
        if dx * dx + dy * dy + dz * dz < EX.CORR_MAX * EX.CORR_MAX then
            x.corr, x.cx, x.cy, x.cz, x.ct, x.cboat = true, dx, dy, dz, t, sb
        end
    end
    x.was = s.ex
    if x.corr then
        local f = math.exp(-(t - x.ct) / EX.CORR_TAU)
        if f < 0.02 or x.cboat ~= sb then
            x.corr = false
        else
            s.x, s.y, s.z = s.x + x.cx * f, s.y + x.cy * f, s.z + x.cz * f
        end
    end
    x.shown, x.sx, x.sy, x.sz, x.sboat = true, s.x, s.y, s.z, sb
    return s
end

local function copySample(o, t)
    if not t then return nil end
    return sampleInto(o, t.x, t.y, t.z, t.yaw, t.boat, t.a)
end

local function puppetSample(p)
    local buf = p.posBuf
    local n = #buf
    local o = p.sampleOut
    -- p.renderT: the moment of the other player's clock shown this frame
    -- (anim.lua plays a stamped montage by it).
    p.renderT = nil
    -- The frame's time, not the clock at the call: a frame is drawn for its own
    -- time, and the sender stamps with its frame's (upstream 0.2.37).
    local t = (boat.frameNow and boat.frameNow() or realTime())
    local lag = n > 0 and RT.lag(p.id, t)
    if not lag then return copySample(o, p.target) end
    p.delay = RT.delay(p.id)
    local renderT = t - lag
    p.renderT = renderT
    for i = n - 1, 1, -1 do
        local a, b = buf[i], buf[i + 1]
        if a.st <= renderT and renderT <= b.st then
            local k = (renderT - a.st) / math.max(b.st - a.st, 0.001)
            return smoothSample(p, sampleInto(o, a.x + (b.x - a.x) * k, a.y + (b.y - a.y) * k, a.z + (b.z - a.z) * k,
                a.yaw + wrapYaw(b.yaw - a.yaw) * k, b.boat, a.a), t)
        end
    end
    local last = buf[n]
    if n >= 2 and renderT > last.st then
        local prev = buf[n - 1]
        local ahead = math.min(renderT - last.st, MAX_EXTRAPOLATE)
        local k = EX.TAU * (1 - math.exp(-ahead / EX.TAU)) / math.max(last.st - prev.st, 0.001)
        sampleInto(o, last.x + (last.x - prev.x) * k, last.y + (last.y - prev.y) * k, last.z + (last.z - prev.z) * k,
            last.yaw, last.boat, last.a)
        o.ex = true
        return smoothSample(p, o, t)
    end
    return smoothSample(p, copySample(o, renderT < buf[1].st and buf[1] or last), t)
end

-- Set by main: is this player sitting in a vehicle (not the boat)?
M.seated = function() return false end
-- Set by main: the vehicle this player sits in, or nil (anim.lua's seat pose).
M.seatOf = function() return nil end

local function animatePuppet(p, dt)
    if PP.on then
        local seated = M.seated(p.id)
        return anim.applyPawn(p.anim, p.puppet, p.vel, p.delay, seated, p.renderT, p.skc, seated and M.seatOf(p.id) or nil)
    end
    local skc = p.skc or p.puppet.SkeletalMeshComponent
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
        log.debug("puppet %d: speed %.0f cm/s, %s", p.id, p.speed, tostring(p.animState))
    end
end

-- A copy of the boat's map/HUD marker on the puppet, so the other player can
-- be found through walls.
local LOCATOR_CLASS = "/Script/Voyage.VoyageLocatorComponent"
local MARKER_INDICATOR = "/Game/Data/Indicator/DA_Indicator_Basic.DA_Indicator_Basic"
local MARKER_RANGE = 30000
-- F6 (main.lua): every other player's dot with name and distance, however
-- far (the radius of the whole sea), until F6 again.
local MARKER_RANGE_ALL = 10000000
M.showAll = false

-- The marker's reach and texts as M.showAll says.
local function markerMode(comp)
    local c = comp.properties.Config
    c.VisibilityRange = { X = 0, Y = M.showAll and MARKER_RANGE_ALL or MARKER_RANGE }
    -- EVoyageLocatorStateFlag: 0 always, 1 never.
    c.ShowInHud, c.ShowIconInHud, c.ShowNameInHud, c.ShowDistanceInHud = 0, 0, 0, 0
    c.ShowInMap, c.ShowIconInMap, c.ShowNameInMap = 0, 0, 0
end
-- The boat's locator, by path once found: every puppet searched all locators
-- of the world and read each one's name (P6). Forgotten with the world.
local markerSrcPath
local function markerSource()
    local src = markerSrcPath and StaticFindObject(markerSrcPath)
    if src and src:IsValid() then return src end
    markerSrcPath = nil
    local ok, locs = pcall(native.all, "VoyageLocatorComponent", 0x10)
    for _, l in ipairs((ok and locs) or {}) do
        local okN, name = pcall(function() return l.properties.Name:ToString() end)
        if okN and name == "Mainboat" then
            local owner = l:GetOwner()
            if owner and owner:IsValid() then
                pcall(function() markerSrcPath = l:GetFullName():match("%S+%s+(%S+)") end)
                return l
            end
        end
    end
end

-- F6: every player's dot everywhere, with name and distance, or back to
-- the dot within MARKER_RANGE. Returns the new state.
function M.toggleShowAll()
    M.showAll = not M.showAll
    local n = 0
    for _, p in pairs(M.list) do
        if p.marker and p.marker:IsValid() then
            local ok, err = pcall(markerMode, p.marker)
            if ok then n = n + 1 else log.error("marker %d: could not switch the mode: %s", p.id, tostring(err)) end
        end
    end
    log("markers: all players %s (%d markers)", M.showAll and "on" or "off", n)
    return M.showAll
end

local function addMarker(p, actor)
    local src = markerSource()
    if not src then log("marker: finds no template") return end
    local comp = actor:AddComponentByClass(StaticFindObject(LOCATOR_CLASS), false,
        { Translation = { X = 0, Y = 0, Z = PP.on and 190 + PUPPET_Z_OFFSET or 190 }, Rotation = { X = 0, Y = 0, Z = 0, W = 1 }, Scale3D = { X = 1, Y = 1, Z = 1 } }, false)
    comp.properties = src.properties
    -- One locator per player: with the same name and hash key for all, the
    -- second player's dot replaced the first one's.
    comp.properties.Name = "Kompis" .. p.id
    comp.properties.Group = "Kompis"
    comp.properties.DisplayName = FText(markerName(p))
    comp.LocationAsset = src.LocationAsset
    -- Without this the locator takes its properties from LocationAsset, the
    -- boat's: a second "Mainboat" in group Player, and ours (Kompis<id>, its
    -- name, the dot) unused. The F6 diagnosis showed bOverrideProperties=false
    -- on both, and a search for group Kompis found none (2026-12-04).
    local okO, errO = pcall(function() comp.bOverrideProperties = true end)
    if not okO then log.error("marker: could not set bOverrideProperties: %s", tostring(errO)) end
    -- The game's plain dot with the friend's name, shown through walls up to
    -- 300 m, instead of the boat's own icon (user's choice 2026-11-18).
    local okI, errI = pcall(function()
        local ind = StaticFindObject(MARKER_INDICATOR)
        if not (ind and ind:IsValid()) then ind = LoadAsset(MARKER_INDICATOR) end
        if ind and ind:IsValid() then comp.OverrideIndicator = ind end
        local q = comp.properties
        q.bUseConfigAsset = false
        local c = q.Config
        -- EVoyageLocatorStateFlag: 0 always, 1 never (1 hid the dot at first).
        -- Type 0 as the boat's, not 1 (Player): since Update 7.0 every HUD
        -- locator widget excludes type 1 (TypeExcludeFilters [1] or [1,6],
        -- read in the game 2026-12-04), so the dots never showed.
        c.Type = 0
        c.ShowGroupInHud, c.ShowGroupInMap = 1, 1
        markerMode(comp)
    end)
    if not okI then log.error("marker: could not set the dot: %s", tostring(errI)) end
    comp:SetHashKey("CoopKompis" .. p.id)
    comp:BPRegisterLocator()
    p.marker = comp
    log.debug("marker on puppet %d", p.id)
end

-- The player's name above the head, turned to the own camera (M.frame). The
-- dots (addMarker, F6) were never seen in the players' games (user
-- 2026-12-10); this is the engine's plain text in the world, seen like the
-- puppet itself, not through walls. marks.lua gives it the player's colour,
-- and shows an arrow instead where the character cannot be seen.
local TEXT_CLASS = "/Script/Engine.TextRenderComponent"
PP.TAG_Z, PP.TAG_SIZE = 215, 16
local function addNameTag(p, actor)
    local cls = StaticFindObject(TEXT_CLASS)
    if not (cls and cls:IsValid()) then return end
    local z = PP.on and PP.TAG_Z + PUPPET_Z_OFFSET or PP.TAG_Z
    local tag = actor:AddComponentByClass(cls, false,
        { Translation = { X = 0, Y = 0, Z = z }, Rotation = { X = 0, Y = 0, Z = 0, W = 1 }, Scale3D = { X = 1, Y = 1, Z = 1 } }, false)
    tag:SetHorizontalAlignment(1)   -- EHorizTextAligment: centre
    tag:SetVerticalAlignment(2)     -- EVerticalTextAligment: bottom on the anchor
    tag:SetWorldSize(PP.TAG_SIZE)
    p.tagSize, p.tagSizedAt = PP.TAG_SIZE, nil
    pcall(function() tag:SetTextRenderColor({ R = 255, G = 236, B = 170, A = 255 }) end)
    pcall(function() tag:SetCollisionEnabled(0) end)
    pcall(function() tag:SetCastShadow(false) end)
    tag:K2_SetText(FText(markerName(p)))
    p.tag, p.tagColour, p.tagShown, p.lookedAt = tag, nil, nil, nil
    log.debug("name tag on puppet %d", p.id)
end

-- Each tag turned to face the own camera; only where the world setter's hit
-- result does not leak (UE4SS 4, boat.noLeak). Without, it keeps the
-- puppet's facing.
local TAG_ROT = {}
-- Hard to read from afar (user 2026-12-10): the text grows with the
-- distance from the camera, so it keeps about the size it has at TAG_NEAR,
-- up to TAG_MAX. Measured every TAG_EVERY s per tag, set only on a change
-- of over a tenth.
PP.TAG_NEAR, PP.TAG_MAX, PP.TAG_EVERY = 600, 600, 0.2
function PP.tagSize(dist)
    return math.max(PP.TAG_SIZE, math.min(PP.TAG_MAX, PP.TAG_SIZE * dist / PP.TAG_NEAR))
end
local function sizeTag(p, tag, cam, t)
    if t - (p.tagSizedAt or -1e9) < PP.TAG_EVERY and t >= (p.tagSizedAt or -1e9) then return end
    p.tagSizedAt = t
    local l = tag:K2_GetComponentLocation()
    local dx, dy, dz = l.X - cam.X, l.Y - cam.Y, l.Z - cam.Z
    local size = PP.tagSize(math.sqrt(dx * dx + dy * dy + dz * dz))
    local was = p.tagSize or PP.TAG_SIZE
    if math.abs(size - was) > was * 0.1 then
        tag:SetWorldSize(size)
        p.tagSize = size
    end
end
function PP.turnTags()
    if not boat.noLeak then return end
    local pc = localPC()
    local cr = pc and pc:GetControlRotation()
    if not cr then return end
    local rot = RotInto(TAG_ROT, 0, cr.Yaw + 180, 0)
    local okC, cam = pcall(function() return pc.PlayerCameraManager:GetCameraLocation() end)
    local t = realTime()
    for _, p in pairs(M.list) do
        local tag = p.tag
        if tag and valid(p.puppet) and tag:IsValid() then
            tag:K2_SetWorldRotation(rot, false, {}, true)
            if okC and cam then pcall(sizeTag, p, tag, cam, t) end
        end
    end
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
    log.debug("puppet capsule: blocks NPCs")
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
    log.debug("puppet lures swarm creatures")
end

-- The summoned puppet is the SkeletalMeshActor without a mesh. It is found by
-- searching after the summon; a NotifyOnNewObject callback would enter Lua for
-- every such actor streamed in during loading, which has crashed UE4SS.
-- One puppet is made at a time: "summon" gives no handle on what it made, so
-- two players' puppets asked for together could not be told apart.
local summon            -- { id, at, first, scanAt }: whose puppet is being made, since when, last search
local SUMMON_RETRY, SUMMON_GIVE_UP = 5, 20
-- The search for the summoned actor walks every SkeletalMeshActor. Right
-- after the summon (it is made inside the console call), then at most once
-- a second while it has not turned up: every tick before, up to 20 s for a
-- summon lost while the world loaded (P6).
local SUMMON_SCAN = 1

-- In state.json ("puppets", store.lua); written only when the names changed.
local function savePuppetNames()
    local names = json.array()
    for _, p in pairs(M.list) do
        local name = valid(p.puppet) and p.puppet:GetFullName():match("%S+%s+(%S+)")
        if name then names[#names + 1] = name end
    end
    table.sort(names)
    local was = store.get("puppets")
    if type(was) == "table" and table.concat(was, "\n") == table.concat(names, "\n") then return end
    store.set("puppets", names)
end

-- The engine skips the pose of a puppet nobody sees (P3): its mesh only ticks
-- montages while not rendered. The number comes from the enum by name when
-- UE4SS lists it (UE5 put another value in the middle of this enum), else
-- the UE5 index 2; what the property holds afterwards is logged.
local TICK_OPTION = "OnlyTickMontagesWhenNotRendered"
local tickOptionValue
local function animTickOption()
    if tickOptionValue then return tickOptionValue end
    local value = 2
    pcall(function()
        local e = StaticFindObject("/Script/Engine.EVisibilityBasedAnimTickOption")
        if not (e and e:IsValid()) then return end
        e:ForEachName(function(name, v)
            local n = type(name) == "string" and name or name:ToString()
            if n:find(TICK_OPTION, 1, true) then value = v return true end
        end)
    end)
    tickOptionValue = value
    return value
end

local function setAnimTickOption(p, skc)
    local want = animTickOption()
    local ok, err = pcall(function() skc.VisibilityBasedAnimTickOption = want end)
    local okR, got = pcall(function() return skc.VisibilityBasedAnimTickOption end)
    -- Set as wanted: debug; refused: an error, always logged.
    local say = ok and log.debug or log.error
    say("puppet %d: animation out of sync %s (written %d, read %s)", p.id, ok and "ok" or tostring(err), want,
        okR and tostring(got) or "?")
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
            if not okS then log.error("puppet swarm lure: %s", tostring(errS)) end
            local okC, errC = pcall(addBlocker, actor)
            if not okC then
                log("puppet capsule: %s", tostring(errC))
                actor:SetActorEnableCollision(false)
            end
            p.puppet, p.animState, p.on, p.placedValid, p.velPrevValid, p.marker, p.tag = actor, nil, false, false, false, nil, nil
            p.root, p.skc, p.attAddr, p.attRaw, p.hidden = actor.RootComponent, skc, nil, nil, false
            setAnimTickOption(p, skc)
            anim.reset(p.anim)
            local okK, errK = pcall(addMarker, p, actor)
            if not okK then log.error("marker error: %s", tostring(errK)) end
            local okT, errT = pcall(addNameTag, p, actor)
            if not okT then log.error("name tag error: %s", tostring(errT)) end
            if log.debugOn then log.debug("puppet %d created: %s", p.id, actor:GetFullName()) end
            savePuppetNames()
            for _, fn in ipairs(puppetListeners) do
                local okL, errL = pcall(fn, p.id, p, actor)
                if not okL then log.error("puppet %d: listener: %s", p.id, tostring(errL)) end
            end
            return true
        end
    end
    return false
end

-- The character's capsule answers only Pawn, as the mesh puppet's own capsule
-- did: the players block each other, the boat, crates and the E trace pass.
-- Its movement component does not tick (the puppet is placed, the component
-- only holds the velocity the anim blueprint reads).
function PP.spawn(p)
    local cls = StaticFindObject(PP.class)
    local me = localPC().Pawn
    if not (cls and cls:IsValid() and me and me:IsValid()) then return false end
    local l = me:K2_GetActorLocation()
    local a = me:GetWorld():SpawnActor(cls, { X = l.X, Y = l.Y, Z = l.Z + 400 }, { Pitch = 0, Yaw = 0, Roll = 0 })
    if not valid(a) then log.error("puppet %d: the player character could not be made", p.id) return false end
    -- Never in the host's save (stock-take 2026-12-14): the game is told first,
    -- then the parts go. K2_DestroyComponent destroys a component only when given
    -- its owner; given the component itself UE refused ("May not destroy
    -- component"), so until 0.3.32 every puppet kept its save component, its
    -- streaming source and the rest of PP.strip.
    require("persist").keepOut(a)
    for _, path in ipairs(PP.strip) do
        pcall(function()
            local c = a:GetComponentByClass(StaticFindObject(path))
            if c and c:IsValid() then c:K2_DestroyComponent(a) end
        end)
    end
    -- The hidden head, arm and shoe meshes still animated every frame: about
    -- 1.2 ms a frame for one character (upstream bench 2026-12-06).
    local body = a.Mesh:GetAddress()
    for _, e in ipairs(a:K2_GetComponentsByClass(StaticFindObject("/Script/Engine.SkeletalMeshComponent")) or {}) do
        pcall(function()
            local c = e.get and e:get() or e
            if c:GetAddress() ~= body and not c:IsVisible() then c:SetComponentTickEnabled(false) end
        end)
    end
    pcall(function() a.bCanBeDamaged = false end)
    pcall(function() a.SurvivalComponent:SetComponentTickEnabled(false) end)
    pcall(function() a.CharacterMovement:SetComponentTickEnabled(false) end)
    pcall(function() a.CharacterMovement:SetMovementMode(1, 0) end)
    pcall(function()
        local cap = a.RootComponent
        cap:SetCollisionResponseToAllChannels(0)
        cap:SetCollisionResponseToChannel(2, 2)
        cap:SetGenerateOverlapEvents(false)
        a.Mesh:SetCollisionEnabled(0)
    end)
    local skc = a.Mesh
    p.puppet, p.animState, p.on, p.placedValid, p.velPrevValid, p.marker, p.tag = a, nil, false, false, false, nil, nil
    p.root, p.skc, p.attAddr, p.attRaw, p.hidden = a.RootComponent, skc, nil, nil, false
    setAnimTickOption(p, skc)
    anim.reset(p.anim)
    anim.resetPawn(p.anim)
    local okK, errK = pcall(addMarker, p, a)
    if not okK then log.error("marker error: %s", tostring(errK)) end
    local okT, errT = pcall(addNameTag, p, a)
    if not okT then log.error("name tag error: %s", tostring(errT)) end
    log("puppet %d made as a player character: %s", p.id, a:GetFullName())
    savePuppetNames()
    for _, fn in ipairs(puppetListeners) do
        local okL, errL = pcall(fn, p.id, p, a)
        if not okL then log.error("puppet %d: listener: %s", p.id, tostring(errL)) end
    end
    return true
end

-- A puppet made while there was no template for its dot (the main boat's
-- locator, not loaded: the guest's boat lay far off) had no dot for good, and
-- F6 had nothing to show (user 2026-12-08). Tried again every MARKER_RETRY s.
PP.MARKER_RETRY = 10
function PP.markerRetry(t)
    for _, id in ipairs(M.ids()) do
        local p = M.list[id]
        if valid(p.puppet) and not (p.marker and p.marker:IsValid())
            and t - (p.markerTry or -1e9) >= PP.MARKER_RETRY then
            p.markerTry = t
            if markerSource() then
                local ok, err = pcall(addMarker, p, p.puppet)
                if not ok then log.error("marker error: %s", tostring(err)) end
                if p.marker and p.marker:IsValid() and M.showAll then pcall(markerMode, p.marker) end
            end
        end
    end
end

-- Host: the world around a guest that leads a zone of its own (far from the
-- host, zone.lua) is loaded here too. Without it the host's game had nothing
-- there: a boat a guest sailed off with was left in the host's world where it
-- went out of the host's reach, and saved there; after a restart it stood
-- far from where the guest had moored it (user 2026-12-08). Costs the host
-- the memory and CPU of that place while the zone is far.
--
-- A helper actor with a streaming source, kept at the puppet's place, does
-- it (upstream 0.2.51). Until 0.3.30 it was the puppet's own component,
-- switched on and off: a save made while that one was on put the host at the
-- guest's place when the world was loaded again (upstream bench 2026-12-09).
-- The puppet's own is taken off in every game now (PP.strip).
--
-- Only while that guest is at a boat it took (drove or claimed), the one
-- thing it was for: always loading the place around a far guest made every
-- game stutter for half a minute when a third player joined far away, at the
-- Lazarus complex (user 2026-12-12). A boat the guest left there stays where
-- the host's game saw it last, which is where the guest left it. BOAT_NEAR
-- holds while the guest is on or at the boat; BOAT_KEEP, larger, once the
-- loading is on, so it does not flicker at the edge.
PP.STREAM_EVERY, PP.STREAM_RETRY, PP.streamAt = 1, 30, -100
PP.BOAT_NEAR, PP.BOAT_KEEP = 6000, 9000
PP.HELPER = "/Script/Engine.TargetPoint"
function M.streamWanted(id)
    local z = package.loaded.zone
    local net = require("net")
    if not (z ~= nil and id ~= net.HOST and z.leaderOf(id) == id) then return false end
    local p = M.list[id]
    local boat = package.loaded.boat
    if not (p and valid(p.puppet) and boat and boat.takenNear) then return false end
    local ok, near = pcall(function()
        return boat.takenNear(id, p.puppet:K2_GetActorLocation(), alive.of(p.helper) and PP.BOAT_KEEP or PP.BOAT_NEAR)
    end)
    return ok and near == true
end
function PP.dropHelper(p)
    local h = p.helper
    p.helper = nil
    if alive.of(h) then pcall(function() h:K2_DestroyActor() end) end
end
function PP.makeHelper(p, at)
    local h = p.puppet:GetWorld():SpawnActor(StaticFindObject(PP.HELPER), at, { Pitch = 0, Yaw = 0, Roll = 0 })
    p.helper = h
    local c = h:AddComponentByClass(StaticFindObject(PP.STREAM), false,
        { Translation = { X = 0, Y = 0, Z = 0 }, Rotation = { X = 0, Y = 0, Z = 0, W = 1 }, Scale3D = { X = 1, Y = 1, Z = 1 } }, false)
    c:EnableStreamingSource()
end
function M.streamTick(t)
    if not require("net").isHost() or t - PP.streamAt < PP.STREAM_EVERY then return end
    PP.streamAt = t
    for _, id in ipairs(M.ids()) do
        local p = M.list[id]
        local on = alive.of(p.helper)
        local want = valid(p.puppet) and M.streamWanted(id) and t >= (p.streamRetry or 0)
        local ok, err = pcall(function()
            if want and not on then
                PP.makeHelper(p, p.puppet:K2_GetActorLocation())
                log("puppet %d: the world around it is loaded here too (own zone)", id)
            elseif want then
                p.helper:K2_SetActorLocation(p.puppet:K2_GetActorLocation(), false, {}, true)
            elseif on and not (valid(p.puppet) and M.streamWanted(id)) then
                PP.dropHelper(p)
                log("puppet %d: the world around it is no longer loaded here", id)
            end
        end)
        if not ok then
            PP.dropHelper(p)
            p.streamRetry = t + PP.STREAM_RETRY
            log.error("puppet %d: streaming source: %s", id, tostring(err))
        end
    end
end

-- Not The Last Caretaker rebuilds its character puppet when it died, fell into
-- ragdoll or ended up away from where it was placed; the same here.
function PP.broken(a)
    local bad
    pcall(function()
        if not a:IsAlive() then bad = "dead" return end
        if a.Mesh:IsSimulatingPhysics(FName("None")) then bad = "ragdoll" return end
        local m, l = a.Mesh:K2_GetComponentLocation(), a:K2_GetActorLocation()
        if (m.X - l.X) ^ 2 + (m.Y - l.Y) ^ 2 + (m.Z - l.Z) ^ 2 > 450 * 450 then bad = "body far away" end
    end)
    return bad
end

-- The character puppet for a player in the tick: rebuilt when broken, spawned
-- when missing (at most every PP.RETRY s). Whether it stands now.
function PP.update(p)
    local rt = realTime()
    if valid(p.puppet) then
        if rt - p.brokenAt < PP.CHECK and rt >= p.brokenAt then return true end
        p.brokenAt = rt
        local bad = PP.broken(p.puppet)
        if not bad or os.time() - p.spawnedAt < PP.RETRY then return true end
        log("puppet %d: %s, rebuilt", p.id, bad)
        pcall(function() p.puppet:K2_DestroyActor() end)
        anim.resetPawn(p.anim)
    end
    p.puppet = nil
    if os.time() - p.spawnedAt < PP.RETRY or PP.spawnsLeft < 1 then return false end
    PP.spawnsLeft = PP.spawnsLeft - 1
    p.spawnedAt = os.time()
    local ok, res = pcall(PP.spawn, p)
    if not ok then log.error("puppet %d: %s", p.id, tostring(res)) end
    return ok and res == true
end

-- A hot reload starts a fresh Lua state, so the previous puppets are found by
-- the names saved when they were adopted and removed.
function M.removeOld()
    -- Until 0.3.27 in puppet.txt.
    store.migrate("puppet.txt", function(s)
        local names = json.array()
        for line in s:gmatch("[^\r\n]+") do names[#names + 1] = line end
        store.set("puppets", names)
    end)
    local paths = {}
    local saved = store.get("puppets")
    for _, name in ipairs(type(saved) == "table" and saved or {}) do
        if type(name) == "string" and name ~= "" then paths[#paths + 1] = name end
    end
    if #paths == 0 then return end
    store.set("puppets", json.array())
    for _, path in ipairs(paths) do
        local old = StaticFindObject(path)
        if old and old:IsValid() then
            old:K2_DestroyActor()
            log.debug("old puppet removed: %s", path)
        end
    end
end

local function trackPuppetVel(p, s)
    local t = realTime()
    local q = p.velPrev
    local w = p.velWorld
    if p.velPrevValid and q.boat == (s.boat or false) then
        local dt = t - q.t
        if dt < 0.002 then return end
        local vx, vy, vz = (s.x - q.x) / dt, (s.y - q.y) / dt, (s.z - q.z) / dt
        if vx * vx + vy * vy > VEL_MAX * VEL_MAX then
            w.x, w.y, w.z = 0, 0, 0
        else
            local k = 1 - math.exp(-dt / VEL_TAU)
            w.x, w.y, w.z = w.x + (vx - w.x) * k, w.y + (vy - w.y) * k, w.z + (vz - w.z) * k
        end
    else
        w.x, w.y, w.z = 0, 0, 0
    end
    q.x, q.y, q.z, q.t, q.boat = s.x, s.y, s.z, t, s.boat or false
    p.velPrevValid = true
    local r = math.rad(s.yaw)
    local c, sn = math.cos(r), math.sin(r)
    local v = p.velOut
    v.fwd, v.right, v.up = w.x * c + w.y * sn, -w.x * sn + w.y * c, w.z
    p.vel = v
end

-- The location and rotation handed to the move (P4: two new tables per
-- puppet per frame). UE4SS copies them into the call's parameters.
local LOC, ROT = { X = 0, Y = 0, Z = 0 }, {}

-- Every frame (boat.lua's frame hook), and from the tick while the frame
-- path is silent: the puppet where the interpolated sample says, in the
-- boat's frame when it is attached to one. checked: the caller has just seen
-- the puppet valid.
local function placePuppet(p, checked)
    if not checked and not valid(p.puppet) then return end
    local s = puppetSample(p)
    if not s or (s.boat or false) ~= p.on then return end
    trackPuppetVel(p, s)
    if s.a then anim.stamped(p.anim, s.a) end
    -- A player standing on a bobbing boat sends positions that wobble by
    -- hundredths of a centimetre; placing (about 85 µs) is skipped for those.
    local q = p.placed
    if p.placedValid and math.abs(q.x - s.x) < 0.3 and math.abs(q.y - s.y) < 0.3 and math.abs(q.z - s.z) < 0.3
        and math.abs(wrapYaw(q.yaw - s.yaw)) < 0.3 then return end
    q.x, q.y, q.z, q.yaw = s.x, s.y, s.z, s.yaw
    p.placedValid = true
    local rot = RotInto(ROT, 0, s.yaw + (PP.on and 0 or PUPPET_YAW_OFFSET), 0)
    local loc = LOC
    loc.X, loc.Y, loc.Z = s.x, s.y, s.z + (PP.on and 0 or PUPPET_Z_OFFSET)
    if s.boat then
        local root = p.root
        -- Only while the boat behind the key is the one attached to (a Lua
        -- comparison, no game call): a boat actor made anew under the same
        -- key left the puppet unattached until the tick's check, and a
        -- relative place without a parent is a world place near the origin.
        if boat.noLeak and root and boat.raw(s.boat) == p.attRaw then
            -- Attached to the deck (updatePuppet), so the sample, already in
            -- the deck's frame, is the relative place: one call instead of
            -- the boat lookup and four KismetMathLibrary calls per frame (P3).
            -- Its hit result out parameter leaked in UE4SS 3.0.1 only; the
            -- world setter with the same parameter no longer does in 4.x
            -- (boat.lua moveActor, bench 2026-11-17), hence the same gate.
            if not native.set(root, "relative", loc.X, loc.Y, loc.Z, rot.Pitch, rot.Yaw, rot.Roll, true) then
                root:K2_SetRelativeLocationAndRotation(loc, rot, false, {}, true)
            end
            return
        end
        -- UE4SS 3, or a deck not (yet) attached to: placed in the world from
        -- the boat's pose (an attachment stays), and the tick checks the
        -- attachment again at once.
        if boat.noLeak then p.attAddr = nil end
        local b, tf, brot = boat.poseNow(s.boat)
        if not b then return end
        local kml = UEHelpers.GetKismetMathLibrary()
        loc = kml:TransformLocation(tf, loc)
        rot = kml:ComposeRotators(rot, brot)
    end
    boat.moveActor(p.puppet, loc, rot)
end

local function animateFrame(p, force, checked)
    if not checked and not valid(p.puppet) then return end
    local t = realTime()
    if p.far and not force and t - p.lastAnimAt < 1 / FAR_ANIM_HZ then return end
    local dt = math.min(0.25, t - p.lastAnimAt)
    p.lastAnimAt = t
    local okA, errA = pcall(animatePuppet, p, dt)
    -- Folded (faults.lua): a lasting error here was a log line every frame
    -- per puppet, each written to disk at once.
    if not okA then require("faults").fold("anim:" .. p.id, string.format("anim error (puppet %d)", p.id), errA) end
end

-- boat.find for onPos and the tick, kept FIND_MEMO s: it is 3 game calls, and
-- with seven players the pos lines asked it some 600 times a second. Only
-- whether the boat is here is used from it in onPos; the tick attaches the
-- puppet to it. A boat swapped in boat.lua's table (another world, a rescan)
-- is looked up again.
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

-- When M.frame last ran to its end: the tick places a puppet only while the
-- frame path has been silent (P9). Each frame placed it already, and the
-- tick's extra pose (85 µs) was overwritten by the next frame.
local lastFrameAt = -100

local function updatePuppet(p, ownLoc)
    if not p.target then return end
    if PP.on and not PP.update(p) then return end
    if not valid(p.puppet) then
        p.puppet = nil
        local now = os.time()
        local rt = realTime()
        if summon and summon.id == p.id then
            if now - summon.at >= SUMMON_RETRY then
                -- A summon sent while the world is still loading is lost, so retry.
                summon.at, summon.scanAt = now, rt
                console("summon SkeletalMeshActor")
                if adoptPuppet(p) then summon = nil end
            elseif rt - summon.scanAt >= SUMMON_SCAN or rt < summon.scanAt then
                summon.scanAt = rt
                if adoptPuppet(p) then summon = nil end
            end
        elseif not summon or not M.list[summon.id] or not M.list[summon.id].target or now - summon.first >= SUMMON_GIVE_UP then
            summon = { id = p.id, at = now, first = now, scanAt = rt }
            console("summon SkeletalMeshActor")
            if adoptPuppet(p) then summon = nil end
        end
        return
    end
    local t = realTime()
    -- On a boat the puppet is attached to it and placed in the boat's frame,
    -- so it moves with the boat every frame and only deck movement animates.
    local deck = p.target.boat and findBoat(p.target.boat)
    local deckAddr = deck and deck:GetAddress() or false
    -- Checked when the deck changes (another boat, the boat's actor made
    -- anew, onto or off a deck, a new puppet: attAddr nil) and once a
    -- second as a safety net (staggered per slot), not every tick.
    if deckAddr ~= p.attAddr or t >= p.attCheckAt then
        local root = p.root
        if not (root and root:IsValid()) then
            root = p.puppet.RootComponent
            p.root = root
        end
        local parent = root:GetAttachParent()
        local attachedTo = parent and parent:IsValid() and parent:GetOwner()
        if deck then
            if not (attachedTo and attachedTo:IsValid() and attachedTo:GetAddress() == deckAddr) then
                p.puppet:K2_AttachToActor(deck, FName("None"), 1, 1, 1, false)
                log.debug("puppet %d attached to boat %s", p.id, p.target.boat)
            end
        elseif attachedTo and attachedTo:IsValid() then
            p.puppet:K2_DetachFromActor(1, 1, 1)
            log.debug("puppet %d detached from boat", p.id)
        end
        p.attAddr, p.attCheckAt = deckAddr, t + ATTACH_RECHECK + (p.id % MAX_PLAYERS) * 0.05
        -- The boat table's entry for the deck attached to, which placePuppet
        -- compares before it places relative to it.
        p.attRaw = deck and boat.raw(p.target.boat) or nil
    end
    local on = deck and p.target.boat or false
    if on ~= p.on then p.on, p.placedValid = on, false end
    -- Far by the sender's own world place (every pos carries it, on a deck
    -- too), not by a game call per puppet.
    if ownLoc and p.wx then
        local dx, dy, dz = p.wx - ownLoc.X, p.wy - ownLoc.Y, p.wz - ownLoc.Z
        p.far = dx * dx + dy * dy + dz * dz > FAR_CM * FAR_CM
    end
    -- Drawn lately? Asked for far puppets only (one call each per tick).
    if p.far and M.lod then
        local puppet = p.puppet
        local okR, seen = pcall(function() return puppet:WasRecentlyRendered(LOD_SEEN) end)
        if okR then
            p.hidden = not seen
        else
            p.hidden = false
            M.lod = false
            log.warn("puppet %d: cannot query visibility (%s), placed every frame", p.id, tostring(seen))
        end
    else
        p.hidden = false
    end
    -- Placed here only while the frame path has been silent (it stopped, or
    -- threw) or right after onto or off a deck: placed every frame already.
    if t - lastFrameAt > 0.1 or not p.placedValid then placePuppet(p, true) end
    if t - p.lastAnimAt > 0.2 then animateFrame(p, true, true) end
end

-- What a move of a puppet costs (P3, the decision on a native mover): 200
-- calls each, on one puppet, of a read (the baseline), the world setter, the
-- relative setter and the teleport, all to the pose it has; with Lua's heap
-- before and after, so a leaking out parameter shows. Run once when the test
-- bench sets Coop.measurePuppet, 30 s after the first puppet stands.
local benchDone, benchFirstAt = false, nil
local function benchMoves(p)
    local a = p.puppet
    local l, r = a:K2_GetActorLocation(), a:K2_GetActorRotation()
    local root = p.root or a.RootComponent
    local rl, rr = root.RelativeLocation, root.RelativeRotation
    local rel = { X = rl.X, Y = rl.Y, Z = rl.Z }
    local relRot = Rot(RotP(rr) or 0, rr.Yaw, rr.Roll)
    local tests = {
        { "read", function() a:K2_GetActorLocation() end },
        { "the world", function() a:K2_SetActorLocationAndRotation(l, r, false, {}, true) end },
        { "relative", function() root:K2_SetRelativeLocationAndRotation(rel, relRot, false, {}, true) end },
        { "teleport", function() a:K2_TeleportTo(l, r) end },
    }
    local parts = {}
    for _, test in ipairs(tests) do
        local kb0 = collectgarbage("count")
        local c0 = os.clock()
        local ok = true
        for _ = 1, 200 do
            ok = pcall(test[2])
            if not ok then break end
        end
        local us = (os.clock() - c0) * 1e6 / 200
        parts[#parts + 1] = string.format("%s %s", test[1],
            ok and string.format("%.1f µs (memory %+.1f KB)", us, collectgarbage("count") - kb0) or "error")
    end
    log.debug("puppet %d: movement measurement %s", p.id, table.concat(parts, ", "))
end

local function maybeBench()
    if benchDone or not (Coop and Coop.measurePuppet) then return end
    for _, p in pairs(M.list) do
        if p.puppet and p.puppet:IsValid() then
            benchFirstAt = benchFirstAt or realTime()
            if realTime() - benchFirstAt >= 30 then
                benchDone = true
                local ok, err = pcall(benchMoves, p)
                if not ok then log.error("puppet: movement measurement: %s", tostring(err)) end
            end
            return
        end
    end
end

-- The mod loop (20 a second): puppets are made, fastened to the boat their
-- player stands on, and placed if the frame hook is not running.
function M.tick()
    if frozen() then return end
    PP.spawnsLeft = PP.SPAWNS_PER_TICK
    local ownLoc
    pcall(function()
        local pawn = localPC().Pawn
        if valid(pawn) then ownLoc = pawn:K2_GetActorLocation() end
    end)
    for _, id in ipairs(M.ids()) do
        local p = M.list[id]
        local ok, err = pcall(updatePuppet, p, ownLoc)
        if not ok then log.error("puppet %d: %s", id, tostring(err)) end
    end
    local okS, errS = pcall(M.streamTick, os.clock())
    if not okS then log.error("streaming error: %s", tostring(errS)) end
    pcall(PP.markerRetry, os.clock())
    maybeBench()
end

-- One puppet per frame: one validity check for placing and animating (P3).
local function frameOne(p, t)
    local a = p.puppet
    if not (a and a:IsValid()) then return end
    if M.lod and p.far and p.hidden and not p.on then
        if t - p.lodAt < 1 / LOD_HZ then
            -- Behind a wall, but its arrow is on the screen (marks.lua): that
            -- one must not step. The legs nobody sees stay at the low rate.
            if p.markOn then placePuppet(p, true) end
            return
        end
        p.lodAt = t
    end
    placePuppet(p, true)
    animateFrame(p, false, true)
end

-- Every rendered frame. One puppet's error does not stop the others.
function M.frame()
    if frozen() then return end
    local t = realTime()
    for _, p in pairs(M.list) do
        if p.puppet then
            local ok, err = pcall(frameOne, p, t)
            if not ok and t - (p.frameErrAt or -100) >= 5 then
                p.frameErrAt = t
                log.error("puppet %d: frame error: %s", p.id, tostring(err))
            end
        end
    end
    pcall(PP.turnTags)
    local okM, errM = pcall(marks.frame, M.list, localPC(), t, PP.on and 0 or -PUPPET_Z_OFFSET, M.infoOf)
    if not okM and t - (PP.marksErrAt or -100) >= 5 then
        PP.marksErrAt = t
        log.error("markers: %s", tostring(errM))
    end
    lastFrameAt = realTime()
end

-- A "pos" message: the sender's place, 30 a second while moving, 4 a second
-- while still (gate.lua).
--   msg[3] sender's clock; 4-7 world x y z yaw; 8 boat key and 9-12 the place
--   in that boat's frame; 13-17 the gait (anim.fields); 18-19 the aim's pitch
--   and yaw in whole degrees (anim.aim), "" when unread.
function M.onPos(msg)
    local p = M.get(msg.from)
    if not p then return end
    if not RT.newer(p, msg) then return end
    p.seq, p.run = msg.seq, msg.run
    local st = tonumber(msg[3])
    local t = { x = tonumber(msg[4]), y = tonumber(msg[5]), z = tonumber(msg[6]), yaw = tonumber(msg[7]) }
    -- The world place also on a deck: the tick's far test needs no game call.
    if t.x and t.y and t.z then p.wx, p.wy, p.wz = t.x, t.y, t.z end
    local rel = { x = tonumber(msg[9]), y = tonumber(msg[10]), z = tonumber(msg[11]), yaw = tonumber(msg[12]) }
    if msg[8] and msg[8] ~= "" and rel.x and rel.y and rel.z and rel.yaw and findBoat(msg[8]) then
        rel.boat = msg[8]
        t = rel
    end
    if not (st and t.x and t.y and t.z and t.yaw) then return end
    t.st = st
    RT.heard(p.id, st, msg.at or realTime())
    if msg[16] and msg[16] ~= "" then
        t.a = { fwd = tonumber(msg[13]) or 0, right = tonumber(msg[14]) or 0, up = tonumber(msg[15]) or 0,
            flags = msg[16], ladder = tonumber(msg[17]) or 0, aimP = tonumber(msg[18]), aimY = tonumber(msg[19]) }
    end
    p.target = t
    addPosSample(p, t)
    trackSpeed(p, t)
end

-- Where a player is: its puppet's location, or nil.
function M.location(id)
    local a = M.puppet(id)
    if not a then return nil end
    local l = a:K2_GetActorLocation()
    -- At the feet, as the mesh puppet's actor stands: a character stands at its capsule centre.
    if PP.on then return { X = l.X, Y = l.Y, Z = l.Z + PUPPET_Z_OFFSET } end
    return l
end

local function destroyPuppet(p)
    if valid(p.puppet) then
        pcall(function() p.puppet:K2_DestroyActor() end)
    end
    p.puppet, p.marker, p.tag, p.root, p.skc, p.attAddr, p.attRaw = nil, nil, nil, nil, nil, nil, nil
    PP.dropHelper(p)
    anim.resetPawn(p.anim)
end

-- A player has gone: its puppet is taken away and its slot is free again.
function M.remove(id)
    id = tonumber(id)
    local p = id and M.list[id]
    if not p then return end
    for _, fn in ipairs(leaveListeners) do
        local ok, err = pcall(fn, id, p)
        if not ok then log.error("player %d: leave listener: %s", id, tostring(err)) end
    end
    destroyPuppet(p)
    M.list[id] = nil
    RT.forget(id)
    if summon and summon.id == id then summon = nil end
    log("player %d: gone", id)
    savePuppetNames()
end

-- The session is over: everyone goes.
function M.clear()
    for _, id in ipairs(M.ids()) do M.remove(id) end
    marks.drop()
    summon = nil
end

-- Left a world (title screen): the puppets went with it, and every game's
-- clock starts over with the next world, so the old stamps mean nothing. The
-- players themselves stay (their names, their slots).
function M.worldLeft()
    findMemo, markerSrcPath = {}, nil
    marks.worldLeft()
    selfPos.x, selfPos.y, selfPos.z = nil, nil, nil
    RT.reset()
    for _, p in pairs(M.list) do
        p.puppet, p.marker, p.tag, p.target, p.markOn = nil, nil, nil, nil, false
        p.posBuf = {}
        p.posGap.lastRecv, p.posGap.lastSt = nil, nil
        p.lastTarget, p.lastTargetT, p.speed = nil, nil, 0
        p.on, p.placedValid, p.velPrevValid, p.vel, p.animState = false, false, false, nil, nil
        p.root, p.skc, p.attAddr, p.attRaw, p.wx, p.wy, p.wz, p.far, p.hidden = nil, nil, nil, nil, nil, nil, nil, false, false
        anim.reset(p.anim)
        anim.resetPawn(p.anim)
        p.spawnedAt, p.brokenAt, p.ex = -100, -100, nil
    end
    summon = nil
end

return M
