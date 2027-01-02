-- Boats: one game is the authority for each boat and sends its state 20 times a
-- second. The driver is the authority; with nobody driving it is the host. The
-- other games keep their own physics running and only steer the velocity toward
-- the received state, so the boat moves smoothly between updates and anyone
-- standing on it is carried along. Pitch, roll and height stay with the local
-- buoyancy. Large errors are teleported.
--
-- Up to eight players: the authority of a boat is a slot (net.lua), kept with
-- a round number that goes up by one each time a game takes the boat. Every
-- state carries its sender's round, so all games agree on who moves the boat
-- whatever order the messages are handled in (see adopt below).
local M = {}
local UEHelpers = require("UEHelpers")
-- Crash crumbs (crumb.lua) for the frame hook. A field, not a local: this
-- chunk is at Lua's limit of 200 locals.
M.crumb = require("crumb")
local log = require("log")
local native = require("native")

-- This file's settings, in one table: each one a local, the chunk would
-- pass Lua's limit of 200 locals.
local CFG = {}
CFG.BOAT_CLASS = "/Script/Voyage.VoyageBoatPawn"
CFG.PERSIST_CLASS = "/Script/Voyage.VoyagePersistentActorComponent"

local net, localPC, now, isHost
-- key -> actor, held (native.heldMap): kept 5 s between scans, and a boat's
-- cell streamed out frees it without the game destroying it first.
local boats, lastScan = native.heldMap(), -100
local remote = {}                     -- key -> received state
local rest = {}     -- key -> average height and tilt while not held (mooring hold)
local hold = {}     -- key -> held z/pitch/roll, and x/y/yaw once settled
-- Whoever drove a boat last keeps sending its state after leaving the helm,
-- since only that game has the throttle set; another takes over by driving.
-- key -> { id = slot, epoch = round }; no entry: the host, round 0 (before
-- anyone has driven, the host's boat is the one that counts).
local owner = {}
-- More per boat, in one table (the file is near Lua's 200 locals):
--   forced[key]: true while this game moves a boat it took because its owner
--     went away (left, or fell silent): its throttle is not a driver's (forcedTake).
--   quiet[key]: seconds of this game's own ticks without a state from the owner.
--   corrected[key/slot]: when a player sending as owner was last told the round.
--   SILENT: seconds without a state (longer than a hitch) after which the
--     owner counts as gone.
local own = { forced = {}, quiet = {}, corrected = {}, tickAt = nil, hooked = false, SILENT = 4 }

-- The own slot. A guest is in a world only after the host let it in, so it has
-- one; 9 (no slot, loses every tie) only keeps the comparisons defined, also
-- for a module that asks M.peerControls before init.
local function me()
    return (net and net.me) or (isHost and 1) or 9
end
-- Before anyone has driven or taken it: the game of the zone the boat lies
-- in (zone.authorityAt), else the host. In a far zone the host's game, which
-- now loads the world there too, moved the guest's boat from afar and the
-- guest lagged on it (user 2026-12-08). Asked every frame: kept DEFAULT_EVERY s.
-- One the host's game runs (own.HR) is the host's whatever the zone: a friend back from
-- 300 m off still led a zone of their own for a moment, and had the boat under the host.
own.DEFAULT_EVERY = 1
own.defaults = {}       -- key -> { id, t }
function own.defaultOwner(key)
    if own.runs[key] or own.said[key] and (own.quiet[key] or 0) < own.HR.WAIT then return 1 end
    local d = own.defaults[key]
    local t = os.clock()
    if d and t - d.t < own.DEFAULT_EVERY then return d.id end
    local id = 1   -- net.HOST
    local z = package.loaded.zone
    local b = boats[key]
    if z and z.authorityAt and b then
        local ok, s = pcall(function() return b:IsValid() and z.authorityAt(b:K2_GetActorLocation()) or nil end)
        if ok and s then id = s end
    end
    own.defaults[key] = { id = id, t = t }
    return id
end
local function ownerId(key)
    local o = owner[key]
    return o and o.id or own.defaultOwner(key)
end
local function epochOf(key)
    local o = owner[key]
    return o and o.epoch or 0
end
-- This game took the boat itself (drove it, or claimed it); the host's
-- ownership of a boat nobody has taken does not count.
local function iOwn(key)
    local o = owner[key]
    return o ~= nil and o.id == me()
end
local described = {}
local lastPawnClass

local function boatClass()
    local c = StaticFindObject(CFG.BOAT_CLASS)
    if c and c:IsValid() then return c end
end

local function keyOf(actor)
    local pc = actor:GetComponentByClass(StaticFindObject(CFG.PERSIST_CLASS))
    if pc and pc:IsValid() then
        local id = pc.PersistentUniqueId
        if id and id ~= 0 then return "id" .. tostring(id) end
    end
    return "p" .. (actor:GetFullName():match("%S+%s+(%S+)") or "?")
end

-- The root is a plain scene component; the hull that floats is one of the
-- primitive components simulating physics.
local bodies, bodySearch = native.heldMap(), {}   -- actor address -> hull, held
-- The bone name "None" of the physics calls, built once: FName("None") is a
-- call into UE4SS, and the follower made one per call, several a frame.
function own.none()
    local n = own.NONE
    if n == nil then
        n = FName("None")
        own.NONE = n
    end
    return n
end
function own.simulates(b) return b:IsSimulatingPhysics(own.none()) end
local function body(actor)
    local key = actor:GetAddress()
    local b = bodies[key]
    if b then
        local ok, sim = pcall(own.simulates, b)
        if ok and sim then return b end
    end
    bodies[key] = nil
    if bodySearch[key] and now() - bodySearch[key] < 2 then return nil end
    bodySearch[key] = now()
    local comps = actor:K2_GetComponentsByClass(StaticFindObject("/Script/Engine.PrimitiveComponent"))
    for _, e in ipairs(comps or {}) do
        -- UE4SS 4 hands the array's elements wrapped; unwrapped, the hull was
        -- never found and its physics never turned off (2026-11-18).
        local c = e.get and e:get() or e
        local ok, sim = pcall(function() return c:IsSimulatingPhysics(FName("None")) end)
        if ok and sim then
            bodies[key] = c
            log.debug("boat %s: body %s simulates physics", actor:GetFName():ToString(), c:GetFName():ToString())
            return c
        end
    end
end
M.body = body

-- A teleport keeps a simulating hull's speed; whatever moves the boat by hand
-- stills the hull too (no effect on the barge, whose hull does not simulate).
CFG.ZERO = { X = 0, Y = 0, Z = 0 }
-- For a boat whose hull simulates physics (the barge does not: its movement
-- component moves it): the mod places it every frame, so its own physics is
-- off while it follows or lies moored, and back on, still, when this game
-- moves it.
local hulls = {}          -- key -> path of the hull whose physics the mod turned off
-- The anchors are bodies of their own on a cable from the boat's anchor
-- modules. While the boat follows (hull placed by the mod, physics off) they
-- were left behind and fell 280 m under the boat; whoever took over got a
-- hull tied to them and the boat lurched (2026-11-18). The follower holds each
-- anchor, physics off, under its spool (a pendulum's middle, measured with
-- the anchors up), dropped or not, and lets go when this game moves the boat.
CFG.ANCHOR_IN_ROOT = { Translation = { X = 58, Y = 188, Z = -62 }, Rotation = { X = 0, Y = 0, Z = 0, W = 1 },
    Scale3D = { X = 1, Y = 1, Z = 1 } }
local anchorParts = {}      -- key -> { { anchor = path, root = path } }

local function findAnchors(key, actor)
    local list, seen = {}, {}
    local hull = actor.RootComponent
    for i = 0, hull:GetNumChildrenComponents() - 1 do
        pcall(function()
            local o = hull:GetChildComponent(i):GetOwner()
            if not (o and o:IsValid()) or seen[o:GetAddress()] or not o:GetFName():ToString():find("Anchor_C", 1, true) then return end
            seen[o:GetAddress()] = true
            local part = {}
            for _, e in ipairs(o:K2_GetComponentsByClass(StaticFindObject("/Script/Engine.SceneComponent")) or {}) do
                local okG, c = pcall(function() return e:get() end)
                if not okG then c = e end
                local n = c:GetFName():ToString()
                if n == "Anchor" then part.anchor = c:GetFullName():match("%S+%s+(%S+)")
                elseif n == "Root" then part.root = c:GetFullName():match("%S+%s+(%S+)")
                elseif c:GetClass():GetFName():ToString() == "VoyageCableComponent" then part.cable = c:GetFullName():match("%S+%s+(%S+)") end
            end
            part.module = o:GetFullName():match("%S+%s+(%S+)")
            if part.anchor and part.root then
                list[#list + 1] = part
                list.h = list.h or native.hold(o)
            end
        end)
    end
    anchorParts[key], list.at, list.boat = list, now(), actor:GetAddress()
    log.debug("boat %s: %d anchors", key, #list)
    return list
end
-- The anchors of the boat as it is here now. Away from a boat for a while the game unloads it,
-- and what is loaded again lies under another path (..._LevelInstance_<n>): the kept ones were
-- found no more, an anchor was not told or followed from then on, and each miss is a search of
-- 25 to 60 ms. The unloaded ones also stay in memory for up to a minute and read as they last
-- were: both players away from the anchored boat and back, then the anchors wound up, the host
-- went on telling the old ones' "down", and the guest's game let its own fall again.
own.ANCHORS_AGAIN = 5       -- s until a boat without any is looked at again (it may be loading)
function own.anchorList(key, actor)
    local list = anchorParts[key]
    if list and (list.boat ~= actor:GetAddress() or list.h and not native.held(list.h)
        or #list == 0 and now() - (list.at or 0) >= own.ANCHORS_AGAIN) then
        if list.h then
            native.unhold(list.h)
            own.modCache[key] = nil
        end
        list = nil
    end
    return list or findAnchors(key, actor)
end

-- And whether it could be read: while the boat is being loaded its modules are
-- not given out yet, and that went to the others as an anchor wound up.
-- A module that is not given out is asked nothing: the lookup gives nil, and
-- reading on wrote a pcall error line each session (host's log 2026-12-20,
-- 01:21:52: the boat streamed in through an open portal). One that is given
-- out as a dead object reads as a null value all the way down, without an
-- error, and counted as an anchor wound up.
local function anchorDown(part)
    local m = part.module and StaticFindObject(part.module)
    if not (m and m:IsValid()) then return false, false end
    local ok, down = pcall(function() return m.VoyageAnchor.AnchorDropped or m.AnchorDropped end)
    return ok and down == true, ok
end

-- Each anchor module's own state, by the module's actor name (the same in both
-- games): one dropped at its module leaves the boat's AnchorsDropped false, and
-- the other game never followed it; a boat stuck after mooring had one down that
-- only the host's game knew of (player report 29/11).
local function moduleAnchors(key, actor)
    local out = {}
    for _, part in ipairs(own.anchorList(key, actor)) do
        if part.module then
            local down, known = anchorDown(part)
            if known then out[#out + 1] = part.module:match("[^%.]+$") .. "=" .. (down and 1 or 0) end
        end
    end
    return table.concat(out, ",")
end

-- Read at most every MODULES_REFRESH s (own.modCache): a StaticFindObject per
-- anchor module with every state line, 20 a second, for a list that changes
-- when someone winds an anchor. The receiver follows a module anchor only once
-- it has kept its state ANCHOR_STEADY (1 s), so half a second late is never seen.
own.MODULES_REFRESH = 0.5
own.modCache = {}           -- key -> { s, t }
local function modulesOrEmpty(key, actor)
    local c = own.modCache[key]
    if c and now() - c.t < own.MODULES_REFRESH and now() >= c.t then return c.s end
    local ok, list = pcall(moduleAnchors, key, actor)
    list = ok and list or ""
    own.modCache[key] = { s = list, t = now() }
    return list
end

-- The game that moves the boat. Raised anchors hang with physics under their spool,
-- as in singleplayer and as up to 0.2.6. Only while the mod holds the boat at the
-- quay (hull physics off, the hull placed by the mod) are they frozen and fastened
-- to the spool: hanging then, one fell 1.6 km on its cable (2026-11-19). From 19/11
-- to 21/11 they stayed frozen after the hold too, standing in the world or stiff on
-- the boat, and the boat hardly moved whatever the engines did (user 2026-11-21;
-- 0.2.6's boat.lua with the rest of the mod moved it).
local function stowRaisedAnchors(key, actor, moored)
    local kml = StaticFindObject("/Script/Engine.Default__KismetMathLibrary")
    for _, part in ipairs(own.anchorList(key, actor)) do
        if not part.held and part.module and not anchorDown(part) then
            local a, r = StaticFindObject(part.anchor), StaticFindObject(part.root)
            if a and a:IsValid() and r and r:IsValid() then
                local sim = a:IsSimulatingPhysics(FName("None"))
                local pa = a:GetAttachParent()
                local fastened = pa and pa:IsValid() and pa:GetAddress() == r:GetAddress()
                if moored and (sim or not fastened) then
                    a:SetSimulatePhysics(false)
                    a:K2_SetWorldTransform(kml:ComposeTransforms(CFG.ANCHOR_IN_ROOT, r:K2_GetComponentToWorld()), false, {}, true)
                    a:K2_AttachToComponent(r, FName("None"), 1, 1, 1, false)
                    local cable = part.cable and StaticFindObject(part.cable)
                    if cable and cable:IsValid() then pcall(function() cable:Reset() end) end
                    log.debug("boat %s: moored, raised anchor attached to the winch", key)
                elseif not moored and not sim then
                    if fastened then a:K2_DetachFromComponent(1, 1, 1, false) end
                    a:K2_SetWorldTransform(kml:ComposeTransforms(CFG.ANCHOR_IN_ROOT, r:K2_GetComponentToWorld()), false, {}, true)
                    local cable = part.cable and StaticFindObject(part.cable)
                    if cable and cable:IsValid() then pcall(function() cable:Reset() end) end
                    a:SetSimulatePhysics(true)
                    a:SetPhysicsLinearVelocity({ X = 0, Y = 0, Z = 0 }, false, FName("None"))
                    a:SetPhysicsAngularVelocityInDegrees({ X = 0, Y = 0, Z = 0 }, false, FName("None"))
                    log.debug("boat %s: raised anchor hangs free under the winch again", key)
                end
            end
        elseif not part.held and part.module then
            local a, r = StaticFindObject(part.anchor), StaticFindObject(part.root)
            local pa = a and a:IsValid() and a:GetAttachParent()
            if pa and pa:IsValid() and r and r:IsValid() and pa:GetAddress() == r:GetAddress() then
                a:K2_DetachFromComponent(1, 1, 1, false)
                a:SetSimulatePhysics(true)
                log.debug("boat %s: anchor dropped, detached from the winch", key)
            end
        end
    end
end

-- The follower's hold ran in full on every frame, placed or skipped: per
-- anchor three lookups by path, the physics question, the spool's transform,
-- a compose and a set, about a dozen game calls, on a boat that had not moved
-- (reports 2026-12-14: 0.6-0.9 ms a frame at the guests with nothing placed).
-- What each part needs:
--   every frame: the cable's reset. A dropped anchor's cable is paid out, and
--     with its anchor held under the spool it hangs in a heap unless reset;
--     reset only on some frames it would flicker between the two.
--   when the hull was placed (moved): the anchor under its spool again. It is
--     a body of its own in the world and does not come along.
--   every ANCHOR_CHECK s: whether the game gave the anchor physics back, and
--     the anchor under its spool (the follower's hull keeps its physics and
--     drifts up to 1 cm before it is put back, see follow). 0.1 s: an anchor
--     that got physics falls 5 cm in that time (g/2 * t^2) before it is held
--     again, not through the world. One found simulating is asked every frame
--     for ANCHOR_HOT s after: while the game winds an anchor (about 12 s) it
--     may hand physics back more than once, and the anchor must not bob.
--   every ANCHOR_RESOLVE s: the objects by their paths. Between, the objects
--     are kept and asked IsValid before each use; an address used again by
--     another object after a module was taken off is found out by then.
CFG.ANCHOR_CHECK, CFG.ANCHOR_HOT, CFG.ANCHOR_RESOLVE = 0.1, 1, 2
own.anchorsAt, own.anchorsHot = {}, {}      -- key -> last check; key -> every frame until
function own.anchorObjects(part, t)
    if not part.objAt or t - part.objAt >= CFG.ANCHOR_RESOLVE or t < part.objAt then
        part.objAt = t
        if part.held or part.free then pcall(own.winchOff, part) end     -- also one built anew
        part.ao, part.ro = StaticFindObject(part.anchor), StaticFindObject(part.root)
        part.mo = part.module and StaticFindObject(part.module) or nil
        part.co = part.cable and StaticFindObject(part.cable) or nil
    end
    return part.ao, part.ro, part.co
end
function own.physicsOff(a) a:SetSimulatePhysics(false) end
-- The winch of a held anchor. The game pulls the hull to where the anchor lies (AnchorLockLocation,
-- by AnchorStrength and the way to it), also with the anchor up when the anchor is without physics,
-- as it is here; and that place stays where the boat last lay at anchor. While the hull is moved by
-- the mod that hardly shows, but when the game that sails the boat hangs for over a second, this one
-- lets go of the hull, and the winch had it at once: 25 to 61 m/s astern in five hangs of 3 s, the
-- more the farther it had sailed, leaning up to 42 degrees and once right over. So the winch pulls
-- nothing while the anchor is held; let go, it has its strength again and the anchor's own place.
own.strength = {}           -- the anchor module's path -> its own strength
function own.winchOff(part)
    local m = part.module and StaticFindObject(part.module)
    if not (m and m:IsValid()) then return end
    local s = m.AnchorStrength
    if type(s) == "number" and s ~= 0 then own.strength[part.module], m.AnchorStrength = s, 0 end
end
function own.winchOn(part, l)
    local s = own.strength[part.module or ""]
    local m = s and StaticFindObject(part.module)
    if not (m and m:IsValid()) then return end
    m.AnchorLockLocation = { X = l.X, Y = l.Y, Z = l.Z }
    m.AnchorStrength = s
    own.strength[part.module] = nil
end
function own.resetCable(c) c:Reset() end
function own.underSpool(r)
    local kml = StaticFindObject("/Script/Engine.Default__KismetMathLibrary")
    return kml:ComposeTransforms(CFG.ANCHOR_IN_ROOT, r:K2_GetComponentToWorld())
end

-- A dropped anchor is the game's own in every game, not only in the one that moves the
-- boat: it falls on its chain, takes hold on the bottom and is wound up by the game, its winch
-- pulling nothing where the boat is followed. Held under the spool like a raised one, the game
-- took it for lying there and it had hold in the air beside the winch: nobody but the one who
-- moved the boat saw the chain go down, and whoever took the boat over lay at an anchor that
-- stood in the air (also the host
-- after a stall of 6 s, whose own anchors had lain on the bottom before).
--   ANCHOR_WOUND: a raised anchor's chain is 100 cm long; longer, the game still winds.
--   ANCHOR_WIND: held under the spool after that long, wound or not (105 m took 11 s).
--   ANCHOR_LOOK: how often a dropped one is looked at: standing in the air beside the winch
--     (within ANCHOR_BESIDE) it is let fall again; more than ANCHOR_AWAY to the side (the boat
--     was put elsewhere) it is dropped anew where the boat is now.
CFG.ANCHOR_WOUND, CFG.ANCHOR_WIND, CFG.ANCHOR_LOOK, CFG.ANCHOR_BESIDE, CFG.ANCHOR_AWAY = 105, 60, 1, 300, 30000
function own.letFall(part, a, r, m, cable)
    local sim = a:IsSimulatingPhysics(own.none())
    local p, q = a:K2_GetComponentLocation(), r:K2_GetComponentLocation()
    local side2 = (p.X - q.X) ^ 2 + (p.Y - q.Y) ^ 2
    local away = side2 > CFG.ANCHOR_AWAY ^ 2
    if not away and (sim or side2 + (p.Z - q.Z) ^ 2 > CFG.ANCHOR_BESIDE ^ 2) then return end
    if away then
        a:K2_SetWorldTransform(own.underSpool(r), false, {}, true)
        if cable and cable:IsValid() then pcall(own.resetCable, cable) end
    end
    a:SetSimulatePhysics(true)
    a:SetPhysicsLinearVelocity(CFG.ZERO, false, FName("None"))
    a:SetPhysicsAngularVelocityInDegrees(CFG.ZERO, false, FName("None"))
    m.AnchorSimulating = true       -- the game looks for the bottom again
    log.debug("anchor %s: %s, let fall", tostring(part.module):match("[^%.]+$"), away and "far from the boat" or "in the air beside its winch")
end
-- Whether this anchor is the game's own now.
function own.anchorFree(part, a, r, cable, t)
    local m = part.mo
    if not (m and m:IsValid()) then return part.free end
    local ok, down, too, len = pcall(function() return m.VoyageAnchor.AnchorDropped, m.AnchorDropped, m.CurrentLength end)
    if not ok or type(down) ~= "boolean" then return part.free end
    if down or too == true then
        part.windAt = nil
        if not part.free or not part.lookAt or t - part.lookAt >= CFG.ANCHOR_LOOK or t < part.lookAt then
            part.lookAt = t
            pcall(own.letFall, part, a, r, m, cable)
        end
        return true
    end
    -- One held already stays held; one the game winds is held when it is up.
    if part.held or type(len) ~= "number" or len <= CFG.ANCHOR_WOUND then return nil end
    part.windAt = part.windAt or t
    return t - part.windAt < CFG.ANCHOR_WIND or nil
end

-- moved: the hull was placed this frame.
local function holdAnchors(key, actor, moved)
    local list = own.anchorList(key, actor)
    local t = now()
    local at = own.anchorsAt[key]
    local check = not at or t - at >= CFG.ANCHOR_CHECK or t < at or t < (own.anchorsHot[key] or 0)
    if check then own.anchorsAt[key] = t end
    local kml = (moved or check) and StaticFindObject("/Script/Engine.Default__KismetMathLibrary")
    for _, part in ipairs(list) do
        local a, r, cable = own.anchorObjects(part, t)
        local valid = a and a:IsValid() and r and r:IsValid()
        if valid and (check or not (part.held or part.free)) then
            local was = part.free
            part.free = own.anchorFree(part, a, r, cable, t)
            if part.free then
                part.held = nil
                if not was then pcall(own.winchOff, part) end
            else
                part.windAt, part.lookAt = nil, nil
            end
        end
        if not part.free and (moved or check or not part.held) then
            if valid then
                -- The game's DropAnchors/LiftAnchors gives the anchor physics again; left on,
                -- a held anchor fell through the world on its cable (bench 2026-11-30).
                if not part.held then
                    pcall(own.physicsOff, a)
                    part.held = true
                    pcall(own.winchOff, part)
                elseif check and a:IsSimulatingPhysics(own.none()) then
                    pcall(own.physicsOff, a)
                    own.anchorsHot[key] = t + CFG.ANCHOR_HOT
                end
                kml = kml or StaticFindObject("/Script/Engine.Default__KismetMathLibrary")
                local at = kml:ComposeTransforms(CFG.ANCHOR_IN_ROOT, r:K2_GetComponentToWorld())
                local tf = own.drivenTf and own.drivenTf(key)
                if tf then at = kml:ComposeTransforms(kml:MakeRelativeTransform(at, actor:GetTransform()), tf) end
                a:K2_SetWorldTransform(at, false, {}, true)
            else
                anchorParts[key] = nil
            end
        end
        -- The cable's particles live in the world and trailed metres
        -- astern of the placed boat; reset, they run straight to the anchor.
        if not part.free and cable and cable:IsValid() then pcall(own.resetCable, cable) end
    end
end

-- Each anchor is put under its spool before it gets physics back: once they lay
-- 1.4 km down and 400 m off on their cables, and the boat that took over was
-- pulled all the way back to where it started (2026-11-19).
local function releaseAnchors(key)
    local kml = StaticFindObject("/Script/Engine.Default__KismetMathLibrary")
    -- Only held anchors: this runs every tick in the game that moves the boat, and
    -- putting every anchor under the spool each tick shoved the hull (2026-11-19).
    for _, part in ipairs(anchorParts[key] or {}) do
        local a = (part.held or part.free or own.strength[part.module or ""]) and StaticFindObject(part.anchor)
        -- A dropped one lies where this game let it fall to: only its winch holds the
        -- boat again, there where it is now.
        local isDown = a and a:IsValid() and not part.held and (part.free or anchorDown(part))
        if isDown then
            pcall(function() own.winchOn(part, own.underSpool(StaticFindObject(part.root)).Translation) end)
        elseif a and a:IsValid() then
            pcall(function()
                local r = StaticFindObject(part.root)
                a:K2_SetWorldTransform(kml:ComposeTransforms(CFG.ANCHOR_IN_ROOT, r:K2_GetComponentToWorld()), false, {}, true)
                local cable = part.cable and StaticFindObject(part.cable)
                if cable and cable:IsValid() then cable:Reset() end
            end)
            pcall(function() own.winchOn(part, a:K2_GetComponentLocation()) end)
            -- Only a dropped anchor gets physics: a raised one is kept still under its
            -- spool by the game, and given physics it fell 1.6 km on its cable while the
            -- boat lay moored (bench 2026-11-19, AnchorSimulating true, AnchorDropped false).
            if anchorDown(part) then
                pcall(function()
                    a:SetSimulatePhysics(true)
                    a:SetPhysicsLinearVelocity({ X = 0, Y = 0, Z = 0 }, false, FName("None"))
                    a:SetPhysicsAngularVelocityInDegrees({ X = 0, Y = 0, Z = 0 }, false, FName("None"))
                    StaticFindObject(part.module).AnchorSimulating = true
                end)
            end
        end
        part.held, part.free, part.windAt, part.lookAt = nil, nil, nil, nil
    end
end

-- The follower keeps its hull's physics and only has its speed zeroed, so taking
-- over is no sudden switch. Turning it off (18/11-19/11) made the boat that took over
-- throw itself about and sink; compared on the bench 2026-11-19 (skrovpa.lua, PA=0
-- turns the old way back on).
M.keepHullPhysics = true
-- For a test in the running game, off unless turned on there: the followed
-- hull without physics while its boat sails, as it is while it lies moored in
-- the other game (follow, s.held). Passengers walk jerkily on a sailing boat
-- and get up its stairs badly (user 2026-12-18). What is known: the follower
-- puts the hull before the character's movement ticks, and the engine carries
-- a character along with a base that simulates physics only after physics
-- (UCharacterMovementComponent::MaybeUpdateBasedMovement), so the walk of
-- each frame is swept against a boat that is one step ahead of the character,
-- 17 cm at 10 m/s and 60 frames a second. With a base that does not simulate
-- the engine carries first and walks then. Not known: whether that is what
-- the players feel, and whether taking the wheel from this state still
-- throws the boat about as it did in November (above).
M.followKinematic = false

-- The barge flew off after the mooring was released (user 2026-12-13): its
-- hull and all its parts simulated physics with gravity off, so the jolt of
-- the release sent it up at 0.8 m/s and nothing brought it down (47 m, not
-- in the water). Who turned gravity off is not known: the mod never does. A
-- hull this game moves gets it back, with a warning saying when it was found
-- off.
CFG.GRAVITY_CHECK = 1         -- s between checks of a boat this game moves
-- The check walked every primitive component of each boat this game moves,
-- every second (three game calls a component). In the report the hull and all
-- its parts had gravity off together, so between full walks only the hull is
-- asked (probe): off there, everything is walked at once. A full walk still
-- every GRAVITY_FULL s, and whenever no hull simulates, for a part that lost
-- gravity alone: at the report's 0.8 m/s that is 8 m, where the report's
-- barge was at 47 m before anyone saw it.
CFG.GRAVITY_FULL = 10
local gravityAt = {}
own.gravityFull = {}          -- key -> when all parts were last walked
function own.gravityOn(b) return b:IsGravityEnabled() end
function M.ensureGravity(key, actor, why, probe)
    if probe then
        local t = now()
        local full = own.gravityFull[key]
        local b = body(actor)
        if b and full and t - full < CFG.GRAVITY_FULL and t >= full then
            local okG, on = pcall(own.gravityOn, b)
            if okG and on then return end
        end
        own.gravityFull[key] = t
    end
    local turned, seen = 0, 0
    local ok, err = pcall(function()
        for _, e in ipairs(actor:K2_GetComponentsByClass(StaticFindObject("/Script/Engine.PrimitiveComponent")) or {}) do
            local c = e.get and e:get() or e
            if c and c:IsValid() and c:IsSimulatingPhysics(FName("None")) then
                seen = seen + 1
                if not c:IsGravityEnabled() then
                    c:SetEnableGravity(true)
                    turned = turned + 1
                end
            end
        end
    end)
    if not ok then log.error("boat %s: gravity check: %s", key, tostring(err)) return end
    if turned > 0 then
        log.warn("boat %s: gravity was off on %d of %d simulating parts (%s), turned on", key, turned, seen, why)
    end
end

-- keepAnchors: the follower, which holds its anchors under the spools itself.
local function setHullPhysics(key, actor, on, force, keepAnchors)
    if on then
        if not keepAnchors then releaseAnchors(key) end
        local path = hulls[key]
        if not path then return end
        hulls[key] = nil
        local b = StaticFindObject(path)
        if b and b:IsValid() then
            pcall(function()
                b:SetSimulatePhysics(true)
                b:SetPhysicsLinearVelocity({ X = 0, Y = 0, Z = 0 }, false, FName("None"))
                b:SetPhysicsAngularVelocityInDegrees({ X = 0, Y = 0, Z = 0 }, false, FName("None"))
            end)
            log.debug("boat %s: hull physics on", key)
            M.ensureGravity(key, actor, "the mooring was released")
        end
        return
    end
    if hulls[key] or (M.keepHullPhysics and not force) then return end
    local b = body(actor)
    if not b then return end
    local ok = pcall(function() b:SetSimulatePhysics(false) end)
    if ok then
        hulls[key] = b:GetFullName():match("%S+%s+(%S+)")
        log.debug("boat %s: hull physics off", key)
    end
end
M.setHullPhysics = setHullPhysics
function M.anchorParts(key) return anchorParts[key] or {} end

-- b: the hull the caller has just asked body() for (the follower, every frame).
local function stillBody(actor, spinOnly, b)
    b = b or body(actor)
    if not b then return end
    pcall(function()
        if not spinOnly then b:SetPhysicsLinearVelocity(CFG.ZERO, false, own.none()) end
        b:SetPhysicsAngularVelocityInDegrees(CFG.ZERO, false, own.none())
    end)
end

-- A follower's hull is not put in its place every frame: it is given the speed that takes
-- it there, and the physics moves it, as in the game that steers. Placed, it said 0 cm/s to
-- everything that goes by the speed of what it is on, while it went 1400: what was thrown or
-- let go of lost the boat's speed (thrown to the bow at 50 km/h a box fell 0.3 m before the
-- hand, to the stern it flew twice as fast), a thing in the hand hung back, a wall met in a
-- jump threw the player aside, and the stairs pushed him down, for the hull was put 23 cm
-- further between the character's own walk and the engine's carrying it along.
--   The speed set in this frame is used by the next one's step. So the hull's place at the end
-- of this frame is reckoned from where it is and what it was given last (own.ahead): all that
-- is placed on the boat goes by that (M.poseNow), and what lies between it and the playback is
-- taken up at the rate K (1/s).
--   FAR, TURN: cm, degrees off from which it is put there as before. LONGEST: s, no step of the
-- physics is longer (MaxPhysicsDeltaTime). MOST: cm/s, faster is no sailing. STEP: s over which
-- the playback's speed is taken. COM: s between two looks at the centre of mass (building moves it).
M.DRIVE = { ON = true, K = 15, FAR = 150, TURN = 10, LONGEST = 1 / 30, MOST = 4000, STEP = 1 / 60, COM = 5 }
own.driven = {}             -- key -> { frame, v, w, p = the pose at the end of that frame }
own.coms = {}               -- key -> { x, y, z, at }: the centre of mass in the hull's axes
own.frameNo = 0             -- counted by the frame hook
-- The three axes of a rotation, as the engine's FRotationMatrix has them.
function own.axes(pitch, yaw, roll)
    local P, Y, R = math.rad(pitch), math.rad(yaw), math.rad(roll)
    local sp, cp, sy, cy, sr, cr = math.sin(P), math.cos(P), math.sin(Y), math.cos(Y), math.sin(R), math.cos(R)
    return { cp * cy, cp * sy, sp, sr * sp * cy - cr * sy, sr * sp * sy + cr * cy, -sr * cp,
        -(cr * sp * cy + sr * sy), cy * sr - cr * sp * sy, cr * cp }
end
function own.anglesOf(a)
    return math.deg(math.asin(math.max(-1, math.min(1, a[3])))), math.deg(math.atan(a[2], a[1])), math.deg(math.atan(-a[6], a[9]))
end
function own.turned(a, w, dt)       -- the axes a turned by w (degrees/s) for dt
    local x, y, z = math.rad(w.X) * dt, math.rad(w.Y) * dt, math.rad(w.Z) * dt
    local th = math.sqrt(x * x + y * y + z * z)
    if th < 1e-9 then return a end
    local s, c = math.sin(th) / th, (1 - math.cos(th)) / (th * th)
    local o = {}
    for i = 1, 7, 3 do
        local X, Y, Z = a[i], a[i + 1], a[i + 2]
        local cx, cy, cz = y * Z - z * Y, z * X - x * Z, x * Y - y * X
        o[i], o[i + 1], o[i + 2] = X + s * cx + c * (y * cz - z * cy), Y + s * cy + c * (z * cx - x * cz), Z + s * cz + c * (x * cy - y * cx)
    end
    return o
end
-- Half the sum of axis x axis: the turning from the axes a to b, for one as small as a frame's.
function own.turnTo(a, b)
    local wx, wy, wz = 0, 0, 0
    for i = 1, 7, 3 do
        wx = wx + a[i + 1] * b[i + 2] - a[i + 2] * b[i + 1]
        wy = wy + a[i + 2] * b[i] - a[i] * b[i + 2]
        wz = wz + a[i] * b[i + 1] - a[i + 1] * b[i]
    end
    return wx, wy, wz
end
-- The i-th coordinate of c (in the hull's axes a) seen from the hull's origin.
function own.along(a, c, i) return a[i] * c[1] + a[i + 3] * c[2] + a[i + 6] * c[3] end
-- Where a hull at q (its axes a) with the centre of mass c is after dt, moving with v, w.
function own.ahead(q, a, c, v, w, dt)
    local e, at = own.turned(a, w, dt), own.along
    local p = { x = q.x + at(a, c, 1) + v.X * dt - at(e, c, 1), y = q.y + at(a, c, 2) + v.Y * dt - at(e, c, 2),
        z = q.z + at(a, c, 3) + v.Z * dt - at(e, c, 3) }
    p.pitch, p.yaw, p.roll = own.anglesOf(e)
    return p, e
end
function own.comOf(key, hull, p)
    local c = own.coms[key]
    if c and now() - c.at < M.DRIVE.COM then return c end
    local w = hull:GetCenterOfMass(own.none())
    local a = own.axes(p.pitch, p.yaw, p.roll)
    local x, y, z = w.X - p.x, w.Y - p.y, w.Z - p.z
    c = { a[1] * x + a[2] * y + a[3] * z, a[4] * x + a[5] * y + a[6] * z, a[7] * x + a[8] * y + a[9] * z, at = now() }
    own.coms[key] = c
    return c
end
-- v, w: cm/s of the centre of mass, degrees/s. False: that fast no boat is.
function own.setSpeed(hull, v, w)
    if v.X * v.X + v.Y * v.Y + v.Z * v.Z > M.DRIVE.MOST * M.DRIVE.MOST then return false end
    hull:SetPhysicsLinearVelocity(v, false, own.none())
    hull:SetPhysicsAngularVelocityInDegrees(w, false, own.none())
    return true
end
-- raw: the pose as played at renderT; p: where it is to be shown now; dt: this frame's, as the
-- physics takes it. False: too far off, it is to be put there.
function own.drive(key, hull, buf, renderT, raw, p, dt, frame)
    local D, d = M.DRIVE, own.driven[key]
    own.driven[key] = nil
    local l, r = hull:K2_GetComponentLocation(), hull:K2_GetComponentRotation()
    local q = { x = l.X, y = l.Y, z = l.Z, pitch = RotP(r) or 0, yaw = r.Yaw or 0, roll = r.Roll or 0 }
    local com, a = own.comOf(key, hull, q), own.axes(q.pitch, q.yaw, q.roll)
    local n, e = q, a
    if d and d.frame == frame - 1 then n, e = own.ahead(q, a, com, d.v, d.w, math.min(dt, D.LONGEST)) end
    local dx, dy, dz = p.x - n.x, p.y - n.y, p.z - n.z
    local function turn(x, y) return math.abs((x - y + 180) % 360 - 180) end
    if dx * dx + dy * dy + dz * dz > D.FAR * D.FAR or turn(p.yaw, n.yaw) > D.TURN or turn(p.pitch, n.pitch) > D.TURN
        or turn(p.roll, n.roll) > D.TURN then return false end
    local v, w = own.playedSpeed(buf, renderT, raw, com)
    -- What is off, at the centre of mass, and in the turning.
    local b, at = own.axes(p.pitch, p.yaw, p.roll), own.along
    local wx, wy, wz = own.turnTo(e, b)
    local k = 90 / math.pi * D.K
    v = { X = v.X + (dx + at(b, com, 1) - at(e, com, 1)) * D.K, Y = v.Y + (dy + at(b, com, 2) - at(e, com, 2)) * D.K,
        Z = v.Z + (dz + at(b, com, 3) - at(e, com, 3)) * D.K }
    w = { X = w.X + wx * k, Y = w.Y + wy * k, Z = w.Z + wz * k }
    if not own.setSpeed(hull, v, w) then return false end
    own.driven[key] = { frame = frame, v = v, w = w, p = n }
    return true
end
-- The place of a driven hull at the end of this frame, or nil.
function own.drivenAt(key)
    local d = own.driven[key]
    return d and d.frame == own.frameNo and d.p or nil
end
function own.drivenTf(key)
    local p = own.drivenAt(key)
    return p and UEHelpers.GetKismetMathLibrary():MakeTransform({ X = p.x, Y = p.y, Z = p.z }, Rot(p.pitch, p.yaw, p.roll), { X = 1, Y = 1, Z = 1 }) or nil
end
-- A boat's place at the end of this frame, as far as it is known.
function own.deckPose(b, key)
    local d = own.drivenAt(key)
    if d then return { X = d.x, Y = d.y, Z = d.z }, Rot(d.pitch, d.yaw, d.roll) end
    return b:K2_GetActorLocation(), b:K2_GetActorRotation()
end

-- How fast boat b sails (cm/s), also one this game only follows: that hull is
-- stilled every frame, and the engine says 0.
function M.speedOf(b)
    local r = remote[keyOf(b)]
    local v = r and r.v and now() - r.t < 1.0 and r.v or b:GetVelocity()
    return { X = v.X, Y = v.Y, Z = v.Z }
end

-- Taking over, the hull gets the speed the other game last sent: the follower's
-- hull is stilled every frame, and the boat stopped dead at each change of
-- owner (user 2026-11-19).
local function inheritMotion(key, actor)
    local r = remote[key]
    local b = body(actor)
    if not (b and r and r.v and now() - r.t < 1.0) then
        stillBody(actor)
        return
    end
    local ok, err = pcall(function()
        b:SetPhysicsLinearVelocity({ X = r.v.X, Y = r.v.Y, Z = r.v.Z }, false, FName("None"))
        b:SetPhysicsAngularVelocityInDegrees({ X = 0, Y = 0, Z = r.v.W }, false, FName("None"))
    end)
    -- A failure is an error line; the speed taken along only a debug one.
    local out = ok and log.debug or log.error
    out("boat %s: carrying speed %.0f cm/s (%.0f %.0f %.0f), rotation %.1f°/s%s", key,
        math.sqrt(r.v.X ^ 2 + r.v.Y ^ 2), r.v.X, r.v.Y, r.v.Z, r.v.W, ok and "" or (": " .. tostring(err)))
end

local function hullSpeed(actor)
    local b = body(actor)
    -- No body yet (taking the boat over a moment after it loaded): a logged error each time.
    if not b then return -1 end
    local ok, v = pcall(function() return b:GetPhysicsLinearVelocity(FName("None")) end)
    if ok and v and v.X then return math.sqrt(v.X ^ 2 + v.Y ^ 2) end
    return -1
end

local function describe(key, actor)
    -- Only for the debug lines below; a boat met with debug off is described
    -- once debug is on.
    if described[key] or not log.debugOn then return end
    described[key] = true
    local okA, anch = pcall(function() return actor.AnchorsDropped end)
    log.debug("boat %s: %s, anchor %s", key, actor:GetFullName(), okA and tostring(anch) or "?")
    local comps = actor:K2_GetComponentsByClass(StaticFindObject("/Script/Engine.PrimitiveComponent"))
    -- Unwrapped, asking every component for its mass and parent crashed UE4SS
    -- in both games (2026-11-18): only the names of the simulating ones.
    local sims = {}
    for _, e in ipairs(comps or {}) do
        local c = e.get and e:get() or e
        local okS, sim = pcall(function() return c:IsSimulatingPhysics(FName("None")) end)
        if okS and sim then sims[#sims + 1] = c:GetFName():ToString() end
    end
    log.debug("  simulates physics: %s", #sims > 0 and table.concat(sims, ", ") or "-")
    log.debug("  %d primitive components, body: %s", #(comps or {}), (body(actor) and body(actor):GetFName():ToString()) or "none")
end

-- Where a boat was in this world when it was last loaded: the game loads it
-- there and nowhere else. This one, or with none by that key any: key, place.
own.seenAt = {}
function own.see(key, a)
    local l = a:K2_GetActorLocation()
    if not own.atOrigin(l) then own.seenAt[key] = { X = l.X, Y = l.Y, Z = l.Z } end
end
function M.lastSeen(key)
    if not own.seenAt[key or ""] then key = next(own.seenAt) end
    return key, key and own.seenAt[key]
end
function M.rescan() lastScan = -100 end

-- A boat another game moves stays loaded here however far it sails. By
-- itself the game keeps what is within 500 m of a player, and the streaming
-- helper (peers.lua) cannot carry a boat over that edge: each tick the game
-- goes over the 100 m zones in a square a little wider than that range and
-- leaves none of them to the next source, also those it found too far, so a
-- strip beside the player is never active. The boat was unloaded there, and
-- what came back had lost 20 of its 63 cables, in every game (rig 2027-01-02).
-- The actor's RuntimeGrid is the game's own say over which range counts:
-- "Weather" is its grid of one 100 km cell, the whole map. All that hangs on
-- the boat goes by the boat's. The mover's own boat is left to the game, as
-- in singleplayer.
CFG.GRID_FAR = "Weather"
own.grid = {}               -- key -> true while it is kept loaded
function own.keepLoaded(key, actor, on)
    if (own.grid[key] or false) == on then return end
    own.grid[key] = on
    local pc = actor:GetComponentByClass(StaticFindObject(CFG.PERSIST_CLASS))
    if not (pc and pc:IsValid()) then return end
    pc.RuntimeGrid = FName(on and CFG.GRID_FAR or "None")
    log("boat %s: %s", key, on and "kept loaded at any distance, another player moves it" or "loaded by distance again, as the game does")
end

local function scan()
    if now() - lastScan < 5 then return end
    lastScan = now()
    local ok, found = pcall(native.all, "VoyageBoatPawn", 0x10)
    local fresh = native.heldMap()
    for _, a in ipairs((ok and found) or {}) do
        local okK, key = pcall(function() if a:IsValid() then return keyOf(a) end end)
        if okK and key then
            if not boats[key] then own.loaded(key) end
            pcall(own.see, key, a)
            pcall(own.keepLoaded, key, a, M.peerControls(key))
            fresh[key] = a
            pcall(describe, key, a)
            pcall(function() require("resync").boatHere(key) end)
        end
    end
    boats = fresh
end

-- What the own pawn is, kept by its address for PAWN_KEEP s: whether it is a
-- boat was asked every frame (carryAirborne: a class lookup, two IsValid, an
-- IsA) and every tick (drivenKey: those, the class name in three calls, and
-- the boat's key in four more), though it changes only with the pawn. Another
-- pawn has another address and is asked at once. An address used again by a
-- new pawn after the old one was collected is why the answer is also bounded
-- in time: 1 s, as boatUnder keeps its answer.
own.PAWN_KEEP = 1
own.pawn = { addr = nil, at = -100 }
function own.pawnInfo(pawn)
    local addr = pawn:GetAddress()
    local c = own.pawn
    local t = now()
    if c.addr ~= addr or t - c.at >= own.PAWN_KEEP or t < c.at then
        c.addr, c.at, c.key, c.cm, c.cyl, c.named = addr, t, nil, nil, nil, false
        c.boat = M.isBoat(pawn)
    end
    return c, addr
end

local function drivenKey()
    local pawn = localPC().Pawn
    if not (pawn and pawn:IsValid()) then return nil end
    local c = own.pawnInfo(pawn)
    if not c.named then
        c.named = true
        local cls = pawn:GetClass():GetFName():ToString()
        if cls ~= lastPawnClass then
            lastPawnClass = cls
            log.debug("own pawn: %s", cls)
        end
    end
    if not c.boat then return nil end
    if not c.key then c.key = keyOf(pawn) end
    return c.key, pawn
end

local function wrap(a)
    return (a + 180) % 360 - 180
end

local function f1(v) return string.format("%.1f", v or 0) end

-- The barge is moved kinematically by the game's boat movement, so it has no
-- physics velocity; it is measured from the movement between sends.
local lastSent = {}
CFG.JOLT_SPEED = 60

local function measure(key, l, r, t)
    local p = lastSent[key]
    -- Two sends in one frame: the same pose, no new speed.
    if p and t == p.t then return p.v, { Z = p.v.W } end
    local v = { X = 0, Y = 0, Z = 0, W = 0 }
    if p and t - p.t > 0.01 and t - p.t < 0.5 then
        local dt = t - p.t
        local k = 0.5
        v.X = p.v.X * (1 - k) + (l.X - p.l.X) / dt * k
        v.Y = p.v.Y * (1 - k) + (l.Y - p.l.Y) / dt * k
        v.Z = p.v.Z * (1 - k) + (l.Z - p.l.Z) / dt * k
        v.W = p.v.W * (1 - k) + wrap(r.Yaw - p.yaw) / dt * k
    end
    lastSent[key] = { t = t, l = { X = l.X, Y = l.Y, Z = l.Z }, yaw = r.Yaw, v = v }
    return v, { Z = v.W }
end

local function control(actor, fn)
    local ok, v = pcall(function() return actor[fn](actor) end)
    return (ok and type(v) == "number") and v or 0
end

-- The first jolt after a quiet spell logs what hangs on and near the hull: the boat
-- bucked for two minutes with no one aboard and gas 0 (player report 2026-11-29),
-- and the log could not say whether welded items or cables to it were behind it.
CFG.JOLT_QUIET = 5
local lastJolt = {}
local function logJoltContext(key, actor, l, held)
    local attached, kinds = {}, {}
    actor:GetAttachedActors(attached, true, false)
    for _, x in ipairs(attached) do
        pcall(function()
            local a = x.get and x:get() or x
            if not a:IsValid() then return end
            local cls = a:GetClass():GetFName():ToString()
            kinds[cls] = (kinds[cls] or 0) + 1
        end)
    end
    local list = {}
    for cls, n in pairs(kinds) do list[#list + 1] = { cls = cls, n = n } end
    table.sort(list, function(a, b) return a.n > b.n end)
    local top = {}
    for i = 1, math.min(5, #list) do top[#top + 1] = list[i].cls .. " " .. list[i].n end
    local okP, power = pcall(require, "power")
    local okC, cables = false, nil
    if okP and power.cablesNear then okC, cables = pcall(power.cablesNear, l, 3000) end
    local okA, anch = pcall(function() return actor.AnchorsDropped end)
    local okM, mods = pcall(moduleAnchors, key, actor)
    log.debug("boat %s: jolt starts, attached to hull %d (%s), %s, hold %s, anchor %s (modules %s), throttle %.2f", key, #attached,
        table.concat(top, ", "), okC and cables or "cables ?", tostring(held ~= nil), okA and tostring(anch) or "?",
        okM and mods or "?", control(actor, "GetThrottleActual"))
    -- A ram shark the players never saw was the likeliest cause of a stop at sea
    -- (user 2026-12-10): the creatures near the hull go with it.
    local okN, npc = pcall(require, "npc")
    local okW, near = false, nil
    if okN and npc.near then okW, near = pcall(npc.near, l, 4000) end
    log.debug("boat %s: creatures within 40 m: %s", key, okW and near or "?")
end

-- Between pull steps the held boat glides from the last pose to the new one, one step
-- behind; put at each step it moved in jerks five times a second. The other game gets
-- the same glided pose: sent the step target, its boat jumped at each step (2026-11-22).
CFG.PULL_STEP = 0.2
local function heldPose(h)
    if not (h.px and h.pt and h.x) then return h.x, h.y, h.yaw end
    local f = math.min(1, (now() - h.pt) / CFG.PULL_STEP)
    return h.px + (h.x - h.px) * f, h.py + (h.y - h.py) * f, h.pyaw + wrap(h.yaw - h.pyaw) * f
end

-- The state line goes out when anything in it but the stamp changed (P16):
-- a moored, held or still boat sent the same 20 lines a second, reliable, to
-- every player. After a change it keeps going out for STATE_TRAIL ticks (the
-- receiver's 0.3 s extrapolation in rawSample and its 0.6 s FIT_WINDOW then
-- see the still poses), at least every STATE_KEEPALIVE s (well under the
-- receivers' 1.0 s "no states" limits and own.SILENT), and the first change
-- after skipped ticks is preceded by the last skipped one (gate.lua).
own.STATE_TRAIL, own.STATE_KEEPALIVE = 8, 0.25
own.gate = require("gate")
own.tiers = require("tiers")
own.gates = {}              -- key -> gate state
own.placeholderLogged = {}
-- "-0.0" and "0.0" say the same: a speed easing to 0 must not count as a change.
function own.z(s)
    if s:find("^%-0%.0*$") then return s:sub(2) end
    return s
end

-- A boat no other player is near (tiers.lua's first tier, 40 m; players
-- aboard are near) is read and sent every FAR_GAP s instead of every tick:
-- half the lines, and half the reads of its place, speed and levers. Not
-- less often: the receivers fit a line through the states of the last 0.6 s
-- and need three of them (FIT_WINDOW), and take a boat for released after
-- 1.0 s without one. FAR_GAP is a little under two ticks so that a late tick
-- does not make it three.
own.FAR_GAP = 0.09
own.thinned = 0

-- When the host came back from 5.5 km away the hull read (0, 0) for one to a few
-- seconds while the boat's level loaded again; sent, the guest's boat, the guest and
-- everything on deck went to the world's origin, and the guest's game crashed (upstream
-- 0.2.55, bench 2026-12-12). A step over 20 m is held back for a second, and for as long
-- as the hull stands at the origin. Not a held boat's pose, nor a state that carries a
-- take-over (force): that one has to arrive.
CFG.JUMP_CM, CFG.JUMP_HOLD, CFG.ORIGIN_CM = 2000, 1, 500
function own.atOrigin(l) return math.abs(l.X) < CFG.ORIGIN_CM and math.abs(l.Y) < CFG.ORIGIN_CM end
function own.jumped(key, prev, l, st)
    if not prev then return own.atOrigin(l) end
    local dx, dy = l.X - prev.l.X, l.Y - prev.l.Y
    if dx * dx + dy * dy <= CFG.JUMP_CM ^ 2 then return false end
    if st - prev.t >= CFG.JUMP_HOLD and not own.atOrigin(l) then return false end
    if not prev.heldBack then
        prev.heldBack = true
        log("boat %s: its place jumped %.0f m in one frame (%.0f %.0f), not sent", key, math.sqrt(dx * dx + dy * dy) / 100, l.X, l.Y)
    end
    return true
end

-- The boat the local player drives, from the tick: looking it up every frame cost several game
-- calls. Not the one the host's game runs (own.HR): that is followed at the wheel too.
local tickMyKey

local function sendState(key, actor, driving, force)
    -- A boat without its save id goes by a name of this game alone: the level's empty placeholder
    -- barge, and every boat for the moment it takes to load. No other game has one of that name;
    -- both guests standing by the boat fetched the whole world again 20 s after the host's game
    -- had loaded it anew (three games, 2026-12-27: resync.lua).
    if key:sub(1, 2) ~= "id" then
        if not own.placeholderLogged[key] then
            own.placeholderLogged[key] = true
            log.debug("boat %s: has no save id yet, the others are not told of it", key)
        end
        return
    end
    local was = lastSent[key]
    if was and not force and M.peers and M.peers.nearest2 and now() - was.t < own.FAR_GAP
        and not own.tiers.near(M.peers.nearest2(was.l.X, was.l.Y, was.l.Z)) then
        own.thinned = own.thinned + 1
        return
    end
    local helm = own.helmNow(key)       -- another player at the wheel of the boat this game runs (own.HR)
    driving = driving or helm ~= nil
    if tickMyKey == key then helm = nil end
    local root = body(actor) or actor.RootComponent
    local l = root:K2_GetComponentLocation()
    local r = root:K2_GetComponentRotation()
    -- A held boat sends its held pose: read here, between the game's own move
    -- and the hold, it carried the waves (and the grinder's knocks) to the
    -- other game, whose boat shook while this one lay still (2026-11-18).
    local h = hold[key]
    if h then
        local x, y, yaw = heldPose(h)
        l = { X = x or l.X, Y = y or l.Y, Z = h.z }
        r = Rot(h.pitch, yaw or r.Yaw, h.roll)
    end
    -- The driven boat once jumped 90° to the left (2026-11-16); a big step in
    -- heading between two sends is logged with its time.
    local prev = lastSent[key]
    if driving and prev and math.abs(wrap(r.Yaw - prev.yaw)) > 15 and now() - prev.t < 0.5 then
        log("boat %s: heading jumped %.1f° in %.0f ms (%.1f -> %.1f), throttle %.3f rudder %.3f", key, wrap(r.Yaw - prev.yaw),
            (now() - prev.t) * 1000, prev.yaw, r.Yaw, control(actor, "GetThrottleActual"), control(actor, "GetSteeringActual"))
    end
    -- Stamped with the frame's time: the pose read here is the last frame's. By the
    -- clock at the call the speed of a boat at 9 m/s swung 60-500 cm/s back and forth
    -- every send and was logged as jolts (player report 2026-12-02, 0.2.30).
    local st = M.frameNow()
    if not h and not force and own.jumped(key, prev, l, st) then return end
    local v, w = measure(key, l, r, st)
    -- tested 2026-11-17: with both players aboard the moored boat it jolts now
    -- and then (the quay jumps for the host). A sudden change of the hull's
    -- speed is logged with its time, to set against the other log lines.
    if prev and prev.v and now() - prev.t < 0.5 then
        local dx, dy, dz = v.X - prev.v.X, v.Y - prev.v.Y, v.Z - prev.v.Z
        local dv = math.sqrt(dx * dx + dy * dy + dz * dz)
        if dv > CFG.JOLT_SPEED then
            -- The context walks the attached actors and the cables: debug only.
            if log.debugOn and now() - (lastJolt[key] or -100) > CFG.JOLT_QUIET then pcall(logJoltContext, key, actor, l, h) end
            lastJolt[key] = now()
            log.debug("boat %s: jolt %.0f cm/s (%.0f %.0f %.0f) in %.0f ms, tilt %.1f/%.1f, throttle %.2f", key, dv, dx, dy, dz,
                (st - prev.t) * 1000, RotP(r) or 0, r.Roll or 0, control(actor, "GetThrottleActual"))
        end
    end
    local okA, anch = pcall(function() return actor.AnchorsDropped end)
    local z = own.z
    local G = own.gate
    local g = own.gates[key]
    if not g then
        g = G.new()
        own.gates[key] = g
    end
    G.put(g, key, z(f1(l.X)), z(f1(l.Y)), z(f1(l.Z)), z(string.format("%.2f", RotP(r) or 0)), z(string.format("%.2f", r.Yaw or 0)),
        z(string.format("%.2f", r.Roll or 0)), z(f1(v.X)), z(f1(v.Y)), z(f1(v.Z)), z(f1(w.Z)), (okA and anch) and 1 or 0, driving and 1 or 0,
        string.format("%.3f", st), z(string.format("%.3f", control(actor, "GetThrottleActual"))),
        z(string.format("%.3f", control(actor, "GetSteeringActual"))), h and 1 or 0, modulesOrEmpty(key, actor),
        -- 21: the round this game owns the boat in; 22: taken from an owner that
        -- went away, so the throttle sent is not a driver's.
        epochOf(key), own.forced[key] and 1 or 0,
        -- 23: the slot of who is at the wheel (0: nobody); 24: the host's game runs this
        -- boat whoever steers (own.HR).
        driving and (helm and helm.slot or me()) or 0, own.runs[key] and 1 or 0)
    -- Everything but the stamp (14th here, field 16 on the wire).
    local c = g.cur
    local k = table.concat(c, "|", 1, 13) .. "|" .. table.concat(c, "|", 15, c.n)
    local changed = k ~= g.k
    g.k = k
    local send, preroll = G.step(g, changed, now(), 0, own.STATE_TRAIL, own.STATE_KEEPALIVE, force)
    G.emit(g, net.send, "boat", send, preroll)
end

local lastFollowLog = 0
CFG.ANCHOR_STEADY = 1
local anchorHeld = {}       -- key -> { state, since }: remote[key] is a new table per message
-- key -> { names = module name -> { state, since, cmdAt }, cur = the names in
-- the sender's list now, list = that list as it came, readAt, dueAt }
local moduleHeld = {}
CFG.MODULE_ANCHOR_RETRY = 15

-- The sender's module anchors, each once it has kept its state ANCHOR_STEADY.
-- Every frame this split the list, matched every part's name and asked each
-- module here for its anchor (a lookup and two reads), for a list its sender
-- reads every MODULES_REFRESH s. The list is split when its text changes (the
-- frame it comes, so `since` is what it was). The anchors here are asked when
-- a change has been kept ANCHOR_STEADY (dueAt: followed as soon as before)
-- and otherwise every MODULES_REFRESH s, for what differs without a new list:
-- a command to try again, an anchor wound here by hand.
local function followModuleAnchors(key, actor, list)
    if not list or list == "" then return end
    local t = now()
    local m = moduleHeld[key]
    if not m then
        m = { names = {}, cur = {} }
        moduleHeld[key] = m
    end
    if m.list ~= list then
        m.list, m.cur = list, {}
        for name, v in list:gmatch("([^,=]+)=(%d)") do
            local want = v == "1"
            local h = m.names[name]
            if not h or h.state ~= want then
                m.names[name] = { state = want, since = t }
                m.dueAt = t + CFG.ANCHOR_STEADY
            end
            m.cur[#m.cur + 1] = name
        end
    end
    local due = m.dueAt and t >= m.dueAt
    if not due and m.readAt and t - m.readAt < own.MODULES_REFRESH and t >= m.readAt then return end
    m.readAt = t
    if due then m.dueAt = nil end
    local byName = {}
    for _, part in ipairs(own.anchorList(key, actor)) do
        if part.module then byName[part.module:match("[^%.]+$")] = part end
    end
    for _, name in ipairs(m.cur) do
        local h = m.names[name]
        local want = h.state
        local part = byName[name]
        -- Winding up takes about 12 s and the anchor reads as down meanwhile: called
        -- on every frame it lifted 606 times in 12 s (player report 30/11).
        -- Kept ANCHOR_STEADY: the same sum as dueAt, so the pass at dueAt sees it.
        -- Wound by this player's hand, it goes to the host's game, which runs the boat.
        if part and own.anchorByHand(key, actor, name, h, own.anchorSays(part), want) then
            log.debug("boat %s: anchor %s is worked here, told player %d", key, name:match("Anchor[%w_]*") or name, ownerId(key))
        elseif part and t >= h.since + CFG.ANCHOR_STEADY and (not h.cmdAt or t - h.cmdAt >= CFG.MODULE_ANCHOR_RETRY)
            and anchorDown(part) ~= want then
            h.cmdAt = t
            local comp = StaticFindObject(part.module).VoyageAnchor
            if want then comp:DropAnchor() else comp:LiftAnchor() end
            -- The boat's own flag goes along with them: that is no player's hand either.
            if anchorHeld[key] then anchorHeld[key].agreed = nil end
            log.debug("boat %s: anchor %s %s as on player %d", key, name:match("Anchor[%w_]*") or name, want and "down" or "up", ownerId(key))
        end
    end
end

-- The follower plays the sender's motion back a little late, between two
-- known states stamped with the sender's clock, so arrival jitter never shows.
-- Clock, delay and the order of the lines: rt.lua, the same for everything
-- that sender moves, so a crate or a player aboard stays with the deck.
local RT = require("rt")

local function lerp(a, b, t) return a + (b - a) * t end
local function lerpAngle(a, b, t) return a + wrap(b - a) * t end

-- Course and position follow a straight line fitted to the last half second of
-- states, so the speed is even from frame to frame; uneven spacing of the
-- sender's states showed as jerks on everything aboard. Height and tilt,
-- which follow the waves, are interpolated.
CFG.FIT_WINDOW, CFG.FIT_SPAN = 0.6, 0.15
local function fitLine(buf, renderT)
    local pts = {}
    for i = #buf, 1, -1 do
        if buf[i].st < renderT - CFG.FIT_WINDOW then break end
        pts[#pts + 1] = buf[i]
    end
    if #pts < 3 then return nil end
    local base = pts[#pts]
    -- A few states close together, read outside their span: a centimetre became metres.
    if pts[1].st - base.st < CFG.FIT_SPAN or renderT < base.st then return nil end
    local n, st, stt = #pts, 0, 0
    local sx, sy, syaw, stx, sty, styaw = 0, 0, 0, 0, 0, 0
    for _, p in ipairs(pts) do
        local t = p.st - base.st
        local yaw = base.yaw + wrap(p.yaw - base.yaw)
        st, stt = st + t, stt + t * t
        sx, sy, syaw = sx + p.x, sy + p.y, syaw + yaw
        stx, sty, styaw = stx + t * p.x, sty + t * p.y, styaw + t * yaw
    end
    local den = n * stt - st * st
    if math.abs(den) < 1e-9 then return nil end
    local function at(s1, s2)
        local slope = (n * s2 - st * s1) / den
        local icpt = (s1 - slope * st) / n
        return icpt + slope * (renderT - base.st), slope
    end
    local x, vx = at(sx, stx)
    local y, vy = at(sy, sty)
    local yaw, vyaw = at(syaw, styaw)
    return x, y, yaw, vx, vy, vyaw      -- and how fast they change, per second
end

-- The frame hook runs a different time into each frame, but a frame is drawn
-- for the frame's own time: played back by the clock at the call, the guest's
-- boat moved with 30 % spread per drawn frame (4 % by the call; game build
-- 27024100, bench 2026-12-06, bat.lua). Playback uses the frame's start in the
-- mod's clock: the game's real time plus the smallest gap between the two.
-- The game's real time falls behind over hitches (about 150 ms per 10 s on the
-- guest); taken up in one step, the boat jumped 60 cm, so the gap glides up.
-- The game counts at most 50 ms of a frame (LONGEST, a little under it): what a
-- longer frame took beyond that is added in the same frame. Many of them in a row
-- lost more than SLEW makes good, and RESET then took it in one step of up to 3 m
-- (found and measured by Bemno, upstream 2026-12-27).
-- One local: the chunk is at Lua's limit of 200.
local FC = { SLEW = 0.05, RESET = 0.3, LONGEST = 0.049 }
function FC.update()
    local last = FC.t
    FC.t = nil
    if not (FC.gs and FC.gs:IsValid()) then FC.gs = StaticFindObject("/Script/Engine.Default__GameplayStatics") end
    local pc = localPC()
    if not (FC.gs and FC.gs:IsValid() and pc and pc:IsValid()) then return end
    local ok, rt = pcall(function() return FC.gs:GetRealTimeSeconds(pc) end)
    if not ok or type(rt) ~= "number" then return end
    local c = now()
    local gap = c - rt
    -- The game's real time starts again with each world; a long hitch is a jump anyway.
    if not FC.off or rt < FC.rt or gap > FC.off + FC.RESET then
        FC.off, FC.winMin, FC.prevMin, FC.winAt, FC.rt = gap, gap, gap, c, rt
    elseif FC.wall and rt - FC.rt >= FC.LONGEST then
        FC.off = math.min(gap, FC.off + math.max(0, (c - FC.wall) - (rt - FC.rt)))
    end
    if rt ~= FC.rt or not FC.wall then FC.wall = c end
    if gap < FC.winMin then FC.winMin = gap end
    if c - FC.winAt > 2 then FC.prevMin, FC.winMin, FC.winAt = FC.winMin, gap, c end
    if gap < FC.off then
        FC.off = gap
    else
        local target = math.min(FC.winMin, FC.prevMin)
        if target > FC.off then FC.off = FC.off + math.min(target - FC.off, FC.SLEW * (rt - FC.rt)) end
    end
    FC.rt = rt
    local okD, dt = pcall(function() return FC.gs:GetWorldDeltaSeconds(pc) end)
    FC.dt = okD and type(dt) == "number" and dt > 0 and dt or nil
    FC.t = rt + FC.off
    FC.prevT, FC.at = last, c
end
function FC.now() return FC.t or now() end
-- For the puppets, NPCs and crates: the frame's time, and the previous frame's
-- for what a pawn shows at the hook (it moves after the hook, in its own tick).
-- Outside the frame hook (menus, loading) the plain clock; nil before init
-- (offline tests): callers then take their own clock.
function M.frameNow()
    if not now then return nil end
    if FC.t and now() - FC.at < 0.1 then return FC.t end
    return now()
end
function M.prevFrameNow()
    if not now then return nil end
    if FC.prevT and now() - FC.at < 0.1 then return FC.prevT end
    return now()
end

-- Past the newest state the boat carries on along its last motion this long.
FC.AHEAD = 0.3
FC.APART = 0.04     -- s: two states closer than that give no motion to go by
FC.course = {}      -- boat key -> where its course put it last (FC.eased)

-- Place and course from the fitted line (even to the cm although the sender's
-- stamps are not), height and tilt on a curve through the states themselves:
-- in straight pieces they bent at every line (docs/realtime-protocol.md).
local function sample(buf, renderT)
    -- For the line as well: it ran on for half a second and then fell back.
    renderT = math.min(renderT, buf[#buf].st + FC.AHEAD)
    local p = M.rawSample(buf, renderT)
    local okF, x, y, yaw, vx, vy, vyaw = pcall(fitLine, buf, renderT)
    if okF and x then p.x, p.y, p.yaw, p.vx, p.vy, p.vyaw = x, y, yaw, vx, vy, vyaw end
    return p
end
M.sample = sample     -- tests

-- While the driver's game hangs its boat stands, but here it runs on along its
-- course for AHEAD, and the next state then lies up to 2 m behind: the boat was
-- thrown back. A place off the course by more than OFF cm is reached gradually
-- (TAU seconds); further than MAX is a real move. From Bemno (upstream 2026-12-27).
-- The course is that of the states since the last gap of more than GAP s; while those are too
-- few for one (the first 0.15 s after the hitch), the one it had before: without it the boat
-- was thrown back after all, by 2.7 m, for every hitch over 0.4 s.
-- Only after such a gap (HUNG s) in what the driver's game told: a boat that stops dead because
-- it hit something has none, and run on its target went 2 m into the quay. And one frame here
-- counts for at most FRAME s of course: a longer one put the target past DRIVE.FAR (3 to 7 m at
-- 50 km/h), and the hull was put forward in steps.
FC.EASE = { OFF = 10, MAX = 600, TAU = 0.6, GAP = 0.25, HUNG = 0.12, FRAME = 0.06 }
function FC.gapped(buf)
    local last = buf[#buf].st
    for i = #buf, 2, -1 do
        if buf[i].st - buf[i - 1].st > FC.EASE.HUNG then return true end
        if buf[i].st < last - CFG.FIT_WINDOW then break end
    end
    return false
end
function FC.eased(e, p, buf, t)
    local last, first = buf[#buf], buf[#buf]
    for i = #buf - 1, 1, -1 do
        if buf[i].st < last.st - CFG.FIT_WINDOW or first.st - buf[i].st > FC.EASE.GAP then break end
        first = buf[i]
    end
    local span = last.st - first.st
    local dt = e and t - e.t
    local vx, vy
    if span > 0.15 then vx, vy = (last.x - first.x) / span, (last.y - first.y) / span
    elseif e then vx, vy = e.vx, e.vy end
    -- No course known: placed as told.
    if not (e and vx) or math.abs(dt) > 1 then
        e = { ex = 0, ey = 0 }
    else
        local on = math.min(dt, FC.EASE.FRAME)
        local dx, dy = e.x + vx * on - p.x, e.y + vy * on - p.y
        local d = math.sqrt(dx * dx + dy * dy)
        local k = math.exp(-math.max(dt, 0) / FC.EASE.TAU)
        e.ex, e.ey = e.ex * k, e.ey * k
        if d > FC.EASE.MAX then e.ex, e.ey = 0, 0 elseif d > FC.EASE.OFF and (dt > on or FC.gapped(buf)) then e.ex, e.ey = e.ex + dx, e.ey + dy end
    end
    e.x, e.y, e.t, e.vx, e.vy = p.x, p.y, t, vx, vy
    p.x, p.y = p.x + e.ex, p.y + e.ey
    return e
end

-- How the hull moves in this playback. p: the pose shown at renderT, as sample() gave it. com:
-- the centre of mass from the hull's origin, in the hull's axes. Returns the speed of the centre
-- of mass (cm/s) and the turning (degrees/s, about the world's axes). Not the speed received: that
-- is the newest, 0.16 to 0.5 s ahead of what is shown, without pitch and roll, and the origin's.
function own.playedSpeed(buf, renderT, p, com)
    local h = M.DRIVE.STEP
    -- Past what is played on (sample): it stands still there.
    if renderT + h > buf[#buf].st + FC.AHEAD then return { X = 0, Y = 0, Z = 0 }, { X = 0, Y = 0, Z = 0 } end
    local q = M.rawSample(buf, renderT + h)
    -- Along the fitted line, not from one fit to the next: a fit that has lost its oldest
    -- state in between is a few mm off, tens of cm/s.
    if p.vx then q.x, q.y, q.yaw = p.x + p.vx * h, p.y + p.vy * h, p.yaw + p.vyaw * h end
    local a, b, at = own.axes(p.pitch, p.yaw, p.roll), own.axes(q.pitch, q.yaw, q.roll), own.along
    local v = { X = (q.x - p.x + at(b, com, 1) - at(a, com, 1)) / h, Y = (q.y - p.y + at(b, com, 2) - at(a, com, 2)) / h,
        Z = (q.z - p.z + at(b, com, 3) - at(a, com, 3)) / h }
    local wx, wy, wz = own.turnTo(a, b)
    local k = 90 / math.pi / h
    return v, { X = wx * k, Y = wy * k, Z = wz * k }
end

function M.rawSample(buf, renderT)
    local n = #buf
    local last = buf[n]
    for i = n - 1, 1, -1 do
        local a, b = buf[i], buf[i + 1]
        if a.st <= renderT and renderT <= b.st then
            local t = (renderT - a.st) / math.max(b.st - a.st, 0.001)
            local o, c = buf[i - 1] or a, buf[i + 2] or b
            local function wave(k) return RT.curve(o.st, o[k], a.st, a[k], b.st, b[k], c.st, c[k], renderT) end
            return { x = lerp(a.x, b.x, t), y = lerp(a.y, b.y, t), z = wave("z"),
                pitch = wave("pitch"), yaw = lerpAngle(a.yaw, b.yaw, t), roll = wave("roll") }
        end
    end
    if n >= 2 and renderT > last.st then
        -- Late packets: carry on along the last motion for a moment.
        local prev = buf[n - 1]
        for i = n - 1, 1, -1 do
            prev = buf[i]
            if last.st - prev.st >= FC.APART then break end
        end
        local t = 1 + math.min(renderT - last.st, FC.AHEAD) / math.max(last.st - prev.st, FC.APART)
        return { x = lerp(prev.x, last.x, t), y = lerp(prev.y, last.y, t), z = lerp(prev.z, last.z, t),
            pitch = last.pitch, yaw = lerpAngle(prev.yaw, last.yaw, t), roll = last.roll }
    end
    -- A copy: the buffer's own entry is not handed out.
    local e = renderT < last.st and buf[1] or last
    return { x = e.x, y = e.y, z = e.z, pitch = e.pitch, yaw = e.yaw, roll = e.roll }
end

-- The game's own boat movement would push the follower's boat every frame
-- against the mod; it is off while another player controls the boat.
local movementOff = {}
-- The follower's boat keeps its own tick (ladders and other systems aboard
-- need it; with it off, nobody but the controller could climb). Instead the
-- boat ticks before the world time actor, whose tick moves it to the received
-- state, so the mod's placement is what each frame ends with.
local orderedBoats = {}
local function setOwnMovement(key, actor, on)
    if orderedBoats[key] then return end
    local ok, found = pcall(FindObjects, 0, "BP_PersistentWorldTime_C", "", 0, 0x10, false)
    local first = ok and found and found[1]
    if not (first and first:IsValid()) then return end
    orderedBoats[key] = true
    local okP, errP = pcall(function() first:AddTickPrerequisiteActor(actor) end)
    pcall(function() actor:SetActorTickEnabled(true) end)
    -- Set up: a debug line; failed: an error line.
    local out = okP and log.debug or log.error
    out("boat %s: ticking ahead of world time (%s)", key, okP and "ok" or tostring(errP))
end

-- The throttle and rudder live in the boat pawn as the driver's accumulated
-- input, with no setter. Taking the helm, the mod holds the boat's own input
-- actions (through Enhanced Input injection) until this game's throttle and
-- rudder have reached the previous driver's.
CFG.CATCHUP_SECONDS, CFG.CATCHUP_TOLERANCE = 6, 0.03
local catchup = {}          -- key -> { throttle, steer, untilT, path }

local function inputSubsystem()
    local ok, found = pcall(FindObjects, 0, "EnhancedInputLocalPlayerSubsystem", "", 0, 0x10, false)
    for _, sub in ipairs((ok and found) or {}) do
        if sub:IsValid() then return sub end
    end
end

local function press(sub, action)
    if action and action:IsValid() then
        sub:InjectInputVectorForAction(action, { X = 1, Y = 0, Z = 0 }, {}, {})
    end
end

local function runCatchup()
    for key, c in pairs(catchup) do
        local a = StaticFindObject(c.path)
        local pawn = localPC().Pawn
        local driving = a and a:IsValid() and pawn and pawn:IsValid() and pawn:GetAddress() == a:GetAddress()
        local thr, st = driving and control(a, "GetThrottleActual"), driving and control(a, "GetSteeringActual")
        local thrDone = driving and math.abs(thr - c.throttle) <= CFG.CATCHUP_TOLERANCE
        local stDone = driving and math.abs(st - c.steer) <= CFG.CATCHUP_TOLERANCE
        if not driving or (thrDone and stDone) or now() > c.untilT then
            log.debug("boat %s: takeover done (%s): throttle %s target %.3f, rudder %s target %.3f", key,
                not driving and "stopped driving" or (thrDone and stDone) and "reached" or "time up",
                thr and string.format("%.3f", thr) or "-", c.throttle, st and string.format("%.3f", st) or "-", c.steer)
            catchup[key] = nil
        else
            local sub = inputSubsystem()
            if not sub then log("boat: no Enhanced Input subsystem found") catchup[key] = nil return end
            if not thrDone then press(sub, thr < c.throttle and a.ThrottleForwardAction or a.ThrottleBackwardAction) end
            if not stDone then press(sub, st < c.steer and a.SteeringRightAction or a.SteeringLeftAction) end
        end
    end
end

-- Diagnosis: how far the boat has moved by itself since the mod last placed
-- it (its own tick runs in between), and how evenly the placed states move.
local drift = { at = 0, n = 0, sum = 0, max = 0, zMax = 0, yawMax = 0, setSum = 0, setMax = 0 }
local lastSet = {}
local function measureDrift(key, root, p)
    local l = root:K2_GetComponentLocation()
    local r = root:K2_GetComponentRotation()
    local t = now()
    local q = lastSet[key]
    if q and t - q.t < 0.2 then
        local d = math.sqrt((l.X - q.x) ^ 2 + (l.Y - q.y) ^ 2)
        drift.n = drift.n + 1
        drift.sum = drift.sum + d
        if d > drift.max then drift.max = d end
        local dz = math.abs(l.Z - q.z)
        if dz > drift.zMax then drift.zMax = dz end
        local dy = math.abs(wrap(r.Yaw - q.yaw))
        if dy > drift.yawMax then drift.yawMax = dy end
        local v = math.sqrt((p.x - q.x) ^ 2 + (p.y - q.y) ^ 2) / math.max(t - q.t, 0.001)
        drift.setSum = drift.setSum + v
        if v > drift.setMax then drift.setMax = v end
    end
    lastSet[key] = { t = t, x = p.x, y = p.y, z = p.z, yaw = p.yaw }
    if t - drift.at >= 5 then
        if drift.n > 0 then
            log.debug("boat drift: %d frames, own displacement avg %.2f max %.2f cm, height max %.2f cm, heading max %.3f degrees; applied speed avg %.0f max %.0f cm/s",
                drift.n, drift.sum / drift.n, drift.max, drift.zMax, drift.yawMax, drift.setSum / drift.n, drift.setMax)
        end
        drift = { at = t, n = 0, sum = 0, max = 0, zMax = 0, yawMax = 0, setSum = 0, setMax = 0 }
    end
end

M.teleport = true

-- Moves an actor without a SweepHitResult out parameter: UE4SS 3.0.1 keeps a
-- registry reference to the hit result table of every such call (about 1-5 KB
-- each, never freed); called every frame, the host's Lua memory grew by
-- 2.7 MB/s. K2_TeleportTo has no out parameter and placed boat, puppet and
-- shark exactly (2026-11-15); if it ever refuses, the old call is used.
local moveStats = { at = 0, n = 0, refused = 0, off = 0 }
-- K2_TeleportTo has no out parameter (UE4SS 3.0.1 leaked one per call) but
-- tests for a free spot: 3.75 ms per move of the loaded barge against 0.5 ms
-- for K2_SetActorLocationAndRotation, which no longer leaks in 4.x (bench
-- 2026-11-17). The guest moved the barge every frame and lost frames.
local noLeak = (function()
    local ok, major = pcall(function() return UE4SS.GetVersion() end)
    return ok and type(major) == "number" and major >= 4
end)()
-- Read only: peers.lua places puppets with the relative setter under the same
-- gate (its hit result parameter leaked in 3.0.1 like this one).
M.noLeak = noLeak

function M.moveActor(a, loc, rot)
    if noLeak then
        -- Through the DLL where it is (native.lua): the same call without the
        -- Lua layer's 20-75 us, for every puppet, copy and vehicle a frame.
        -- false: the DLL does not take it, Lua sets it. nil: the object is
        -- gone, and a Lua call on it would read freed memory.
        if native.set(a, "actor", loc.X, loc.Y, loc.Z, rot.Pitch, rot.Yaw, rot.Roll, true) == false then
            a:K2_SetActorLocationAndRotation(loc, rot, false, {}, true)
        end
        moveStats.n = moveStats.n + 1
        return
    end
    local ok, done = pcall(function() return a:K2_TeleportTo(loc, rot) end)
    local s = moveStats
    s.n = s.n + 1
    if not (ok and done) then
        s.refused = s.refused + 1
        if not s.who then pcall(function() s.who = a:GetClass():GetFName():ToString() end) end
        a:K2_SetActorLocationAndRotation(loc, rot, false, {}, true)
    elseif M.measure then
        local l = a:K2_GetActorLocation()
        local d = math.sqrt((l.X - loc.X) ^ 2 + (l.Y - loc.Y) ^ 2 + (l.Z - loc.Z) ^ 2)
        if d > s.off then s.off = d end
    end
    if now() - s.at >= 10 then
        if s.refused > 0 or s.off > 1 then
            log("move: %d, waves %d (e.g. %s), largest deviation %.1f cm", s.n, s.refused, tostring(s.who), s.off)
        end
        moveStats = { at = now(), n = 0, refused = 0, off = 0 }
    end
end

-- Per-frame measurements for the log (drift, smoothness); each costs game
-- calls every frame, so they are off unless a test turns them on.
M.measure = false
-- Moving the barge with everything on it is the mod's dearest call per frame
-- (about 1 ms), so an unchanged pose is skipped. The limits must stay tiny:
-- with 1 cm / 0.1 degree a bobbing boat moved in visible steps and the guest,
-- standing on it, saw the whole world jump (2026-11-15).
CFG.SKIP_MOVE, CFG.SKIP_ANGLE = 0.02, 0.002
local lastPlaced = {}
-- JUMP_CM: a step this big in one frame is a teleport, not driving: docking,
-- a quest change. Normal sailing is under 10 cm a frame in the reports.
-- jumpAt: when the last one was told (M.onJump). In this table for Lua's
-- 200-local limit.
-- stepMax, turnMax, teleport, capAt (upstream 0.2.49): the follower is put at
-- the pose its playback time has reached, once per frame. When that time leaps
-- - a 360 ms frame, an offset reset - the put jumped 5 m in one frame and the
-- player on deck saw the boat fly (reports 2026-12-08). Such a step is taken in
-- pieces of stepMax cm (and turnMax degrees) and the boat slides over; a real
-- jump of the boat (docking, a quest change) is more than teleport cm and is
-- put at once. capAt: when the last such step was logged.
local placedCount = { placed = 0, skipped = 0, JUMP_CM = 150, jumpAt = 0,
    stepMax = 150, turnMax = 12, teleport = 3000, capAt = 0 }

-- Seen from afar the same step is smaller on screen, and the boat at anchor
-- was placed in 72 % of the frames for steps of a fraction of a millimetre
-- (reports 2026-12-14: 1.6-2.3 ms each time, with 217 actors and 58 cables on
-- the hull). The limits above stay as they are for anyone aboard or near: the
-- finding of 2026-11-15 is theirs. They grow only for a viewer who is
-- SKIP_FAR.FROM cm or more from the hull's origin (40 m, tiers.lua's first
-- tier: the distance under which the sender counts a player as near or
-- aboard), and only as far as the step looks no bigger than the one already
-- accepted on deck. There a turn of SKIP_ANGLE turns the whole view by that
-- angle, so SKIP_ANGLE is the angle on screen that is known not to show
-- (fifty times under the 0.1 degree that did, which leaves room for a zoomed
-- view). From afar a step of d cm shows as d / clear rad and a turn of a
-- degrees as a * HULL / clear, clear being the distance to the nearest part
-- of the hull: the distance to the origin less HULL, the farthest a part is
-- taken to be from the origin (20 m, half of FROM: the 40 m rule already
-- takes the whole deck to lie well inside it). So at 40 m the limits are
-- 0.07 cm and 0.002 degrees, at 100 m 0.28 cm and 0.008, at 300 m 1 cm and
-- 0.028. The error is measured against the last pose placed, not the last
-- one received, so slow drift is still followed, in steps of that size.
-- The viewer is the own pawn (a drone flown is the pawn) where the jump
-- watch read it last frame, at no further game call; without one, the
-- limits for near.
-- OUT: beyond the 500 m the game itself loads, a boat is only there because it
-- is kept (own.keepLoaded), and putting a hull with 480 parts costs 2.7 ms each
-- time, every frame while it sailed (rig 2027-01-02). There one pixel of a
-- 1920 picture, PIXEL degrees, is the limit, and STEP at most: less than a
-- jump (placedCount.JUMP_CM).
CFG.SKIP_FAR = { FROM = 4000, HULL = 2000, OUT = 50000, PIXEL = 0.05, STEP = 100 }
-- Is the own player farther than OUT from the boat at p?
function own.fromAfar(p)
    local l = own.lastPawn.l
    return l ~= nil and (l.X - p.x) ^ 2 + (l.Y - p.y) ^ 2 + (l.Z - p.z) ^ 2 > CFG.SKIP_FAR.OUT ^ 2
end
function own.skipLimits(p)
    local v = own.lastPawn.l
    if not v then return CFG.SKIP_MOVE, CFG.SKIP_ANGLE end
    local F = CFG.SKIP_FAR
    local dx, dy, dz = v.X - p.x, v.Y - p.y, v.Z - p.z
    local d2 = dx * dx + dy * dy + dz * dz
    if not (d2 >= F.FROM * F.FROM) then return CFG.SKIP_MOVE, CFG.SKIP_ANGLE end
    local clear = math.sqrt(d2) - F.HULL
    if d2 > F.OUT * F.OUT then return math.min(F.STEP, clear * math.rad(F.PIXEL)), F.PIXEL * clear / F.HULL, true end
    return math.max(CFG.SKIP_MOVE, clear * math.rad(CFG.SKIP_ANGLE)), math.max(CFG.SKIP_ANGLE, CFG.SKIP_ANGLE * clear / F.HULL), true
end

local function samePose(q, p, move, angle)
    return q and math.abs(q.x - p.x) < move and math.abs(q.y - p.y) < move and math.abs(q.z - p.z) < move
        and math.abs(wrap(q.yaw - p.yaw)) < angle and math.abs(wrap(q.pitch - p.pitch)) < angle
        and math.abs(wrap(q.roll - p.roll)) < angle
end

local placedAt = {}         -- key -> last time the mod put the boat itself (follow or hold)

-- A boat the owner's game shows hundreds of metres away from one step to the
-- next is not followed. Twice on 2026-12-16/17 a guest's game lost the area
-- around the boat (placed far away on joining; thrown 9.4 km climbing onto the
-- whale) and its boat flew off; every game followed, and the boat was gone
-- kilometres away, or wrecked with the host on deck. In all 116 reports the
-- real jumps (docking) are 11.8 m at most and the wrong ones 1.2 to 6 km:
-- WILD_JUMP is 500 m, forty times the largest real one, and more than a boat
-- at 30 m/s covers in 16 s without a pose. The host then takes the boat
-- (forcedTake) and its pose puts the boat back in the owner's game too; a
-- guest holds the boat where it is until the poses are near again. Only from
-- the host does a guest take such a jump, after WILD_HOLD seconds: the host's
-- world is the one that counts. The step is measured against the hull where
-- it is, not the last pose placed: that is old when this game drove meanwhile.
-- A boat that has just loaded (again) is different: it stands where this
-- world last had it, the others have sailed on since, and the owner's place is
-- the right one. Refused, the host's stood 967 m from the guests' for good
-- (rig 2027-01-02).
CFG.WILD_JUMP, CFG.WILD_HOLD = 50000, 10
own.wild = {}               -- key -> { since } while the owner's poses are that far
function own.loaded(key) lastPlaced[key], own.wild[key], own.grid[key], own.settling[key] = nil, nil, nil, now() end
-- It stays where the game loaded it until its cables are in their sockets. The
-- game plugs them in one by one after the load, by place, and holds every body
-- near a waiting one still (the tag DisabledPrimitive, speed zero every frame).
-- Moved before that, the cables never found their sockets: they were gone, and
-- the hull was held for good, in the save too (rig 2027-01-02).
-- SETTLE_MIN: the game sets its mark in a tick after the load. SETTLE_MAX: a
-- save with a cable that finds no socket is held for good; followed anyway,
-- inside the HOP seconds of resync.lua.
CFG.SETTLE_MIN, CFG.SETTLE_MAX = 0.5, 12
own.settling = {}           -- key -> when it was loaded
function own.heldByGame(actor)
    for i = 1, #actor.Tags do
        if actor.Tags[i]:ToString() == "DisabledPrimitive" then return true end
    end
    return false
end
function own.settled(key, actor)
    local d = now() - own.settling[key]
    if d < CFG.SETTLE_MIN then return false end
    local ok, held = pcall(own.heldByGame, actor)
    held = ok and held
    if held and d < CFG.SETTLE_MAX then return false end
    own.settling[key] = nil
    log("boat %s: %s %.1f s after it loaded, followed now", key, held and "still held by the game" or "released by the game", d)
    return true
end
-- Put at the owner's place since it loaded.
function M.followed(key) return lastPlaced[key] ~= nil end
function own.wildJump(key, actor, hull, p, s)
    local was = lastPlaced[key]
    local w = own.wild[key]
    -- Not followed meanwhile (the host took the boat): what was seen is over.
    if w and now() - w.seen > 1 then w, own.wild[key] = nil, nil end
    if w then w.seen = now() end
    local lim2 = CFG.WILD_JUMP * CFG.WILD_JUMP
    if was then
        local dx, dy, dz = p.x - was.x, p.y - was.y, p.z - was.z
        if dx * dx + dy * dy + dz * dz <= lim2 then
            if w then
                own.wild[key] = nil
                log("boat %s: the owner's boat is near this one again after %.1f s, followed again", key, now() - w.since)
            end
            return false
        end
    elseif not w then
        return false
    end
    local root = hull or actor.RootComponent
    local cl = root:K2_GetComponentLocation()
    local ex, ey, ez = p.x - cl.X, p.y - cl.Y, p.z - cl.Z
    local d2 = ex * ex + ey * ey + ez * ez
    if d2 <= lim2 then
        if w then own.wild[key] = nil end
        return false
    end
    local d = math.sqrt(d2) / 100
    if not w then
        w = { since = now(), seen = now() }
        own.wild[key] = w
        log.warn("boat %s: player %s's boat is %.0f m from this one in one step, not followed", key, tostring(s.from), d)
        if isHost and s.from ~= net.HOST then
            local ok, err = pcall(own.forcedTake, key, actor, string.format("player %s's boat jumped %.0f m", tostring(s.from), d))
            if not ok then log.error("boat %s: takeover after a jump: %s", key, tostring(err)) end
        end
    end
    if s.from == net.HOST and now() - w.since > CFG.WILD_HOLD then
        own.wild[key] = nil
        log.warn("boat %s: the host's boat stayed %.0f m away for %.0f s, followed there", key, d, CFG.WILD_HOLD)
        return false
    end
    return true
end

-- What a followed boat costs a frame, in three parts beside the frame's
-- other costs (fr.partNamed, "frame parts ms"): the passengers' games spent
-- 2 to 4 ms a frame in part 2 against 0.4 ms at the helm (report
-- 20261218-212916), and which of this it is was not known.
function own.cost(name, since)
    local c = os.clock()
    local n = own.named and own.named()
    if n then n[name] = (n[name] or 0) + (c - since) end
    return c
end

local function follow(key, actor, s)
    local buf = s.buf
    local lag = RT.lag(s.from, FC.now())
    if not buf or #buf == 0 or not lag then return end
    if own.settling[key] and not own.settled(key, actor) then return end
    local c0 = os.clock()
    placedAt[key] = now()
    setOwnMovement(key, actor, false)
    -- A boat moored in the other game: the hull's physics off here too. With it on,
    -- this copy drifted between frames and was put back half the frames, and the
    -- moored boat shook for this player (2026-11-19).
    if s.held or M.followKinematic then
        setHullPhysics(key, actor, false, true)
    elseif hulls[key] then
        setHullPhysics(key, actor, true, nil, true)
    end
    local renderT = FC.now() - lag
    local p = sample(buf, renderT)
    -- The pose as played, before a late place is reached gradually (FC.eased) and a long step is
    -- cut below: what the hull's speed is taken from.
    local raw = { x = p.x, y = p.y, z = p.z, pitch = p.pitch, yaw = p.yaw, roll = p.roll, vx = p.vx, vy = p.vy, vyaw = p.vyaw }
    FC.course[key] = FC.eased(FC.course[key], p, buf, renderT)
    local q0 = placedCount.prevRaw
    if q0 then
        if renderT == q0.rt then
            placedCount.sameT = (placedCount.sameT or 0) + 1
        elseif p.z == q0.z then
            placedCount.flat = (placedCount.flat or 0) + 1
            if renderT > buf[#buf].st then placedCount.late = (placedCount.late or 0) + 1 end
        end
    end
    placedCount.prevRaw = { rt = renderT, z = p.z }
    placedCount.ahead = math.max(placedCount.ahead or -1e9, renderT - buf[#buf].st)
    -- The hull is asked for once a frame (it was three times: here, at the
    -- placing and in stillBody, each an IsValid and a physics question).
    local hull = body(actor)
    if own.wildJump(key, actor, hull, p, s) then return end
    c0 = own.cost("sample", c0)
    local driven = false
    -- From afar it is placed, now and then: nobody here stands on it.
    local away = own.fromAfar(p)
    if M.DRIVE.ON and not away and hull and FC.dt and not s.held and not M.followKinematic then
        local okD, yes = pcall(own.drive, key, hull, buf, renderT, raw, p, FC.dt, own.frameNo)
        driven = okD and yes
        if not okD and not s.driveErr then s.driveErr = true log("boat %s: driven to its place: %s", key, tostring(yes)) end
    else
        own.driven[key] = nil
    end
    -- An unchanged pose is only skipped while the boat is still where it was
    -- put: a moored, held boat sends the same pose for minutes, and the
    -- follower's own boat drifted off meanwhile (2026-11-18). Asked only when
    -- the pose would be skipped: one that changed is placed either way, and
    -- reading the hull's place and rotation first was two game calls on every
    -- placed frame for nothing.
    local q = lastPlaced[key]
    local limMove, limAngle, far = own.skipLimits(p)
    local same = not driven and samePose(q, p, limMove, limAngle)
    if same then
        local root = hull or actor.RootComponent
        local cl, cr = root:K2_GetComponentLocation(), root:K2_GetComponentRotation()
        if math.abs(cl.X - q.x) > 1 or math.abs(cl.Y - q.y) > 1 or math.abs(cl.Z - q.z) > 1
            or math.abs(wrap((RotP(cr) or 0) - q.pitch)) > 0.1 or math.abs(wrap((cr.Roll or 0) - q.roll)) > 0.1
            or math.abs(wrap((cr.Yaw or 0) - q.yaw)) > 0.1 then
            lastPlaced[key] = nil
            same = false
        end
    end
    if driven then
        lastPlaced[key] = p
        placedCount.placed = placedCount.placed + 1
    elseif not same then
        -- Told before the hull moves: the cables on it are dragged along and
        -- whip for a moment otherwise (user 2026-12-07).
        local was = lastPlaced[key]
        if was and now() - placedCount.jumpAt > 1 then
            local step = math.max(math.abs(was.x - p.x), math.abs(was.y - p.y), math.abs(was.z - p.z))
            if step > placedCount.JUMP_CM then
                placedCount.jumpAt = now()
                log("boat %s: jump of %.0f cm, the cables are held still", key, step)
                if M.onJump then pcall(M.onJump) end
            end
        end
        if was then
            local dx, dy, dz = p.x - was.x, p.y - was.y, p.z - was.z
            local d = math.sqrt(dx * dx + dy * dy + dz * dz)
            if d > placedCount.stepMax and d <= placedCount.teleport then
                local k = placedCount.stepMax / d
                p.x, p.y, p.z = was.x + dx * k, was.y + dy * k, was.z + dz * k
                if now() - placedCount.capAt > 1 then
                    placedCount.capAt = now()
                    log.warn("boat %s: a step of %.0f cm was taken in %d cm, the playback stuttered", key, d, placedCount.stepMax)
                end
            end
            local dyaw = wrap(p.yaw - was.yaw)
            if math.abs(dyaw) > placedCount.turnMax and math.abs(dyaw) <= 120 then
                p.yaw = was.yaw + (dyaw > 0 and placedCount.turnMax or -placedCount.turnMax)
            end
        end
        if M.measure then pcall(measureDrift, key, hull or actor.RootComponent, p) end
        local loc, rot = { X = p.x, Y = p.y, Z = p.z }, Rot(p.pitch, p.yaw, p.roll)
        if hull then
            if native.set(hull, "world", loc.X, loc.Y, loc.Z, rot.Pitch, rot.Yaw, rot.Roll, M.teleport) == false then
                hull:K2_SetWorldLocationAndRotation(loc, rot, false, {}, M.teleport)
            end
            -- The follower's hull has no motion of its own but the playback's:
            -- something pulling it here (a data cable plugged in, 2026-11-18)
            -- built up speed under the teleports, the boat shook and could fly
            -- off once this game took over.
            local okP, done = false, false
            if M.DRIVE.ON and FC.dt and not away then
                okP, done = pcall(function() return own.setSpeed(hull, own.playedSpeed(buf, renderT, raw, own.comOf(key, hull, p))) end)
                if not okP and not s.playErr then s.playErr = true log("boat %s: speed as played: %s", key, tostring(done)) end
            end
            if not (okP and done) then stillBody(actor, nil, hull) end
        else
            M.moveActor(actor, loc, rot)
        end
        lastPlaced[key] = p
        placedCount.placed = placedCount.placed + 1
        local q = placedCount.prev
        if q then
            local m = placedCount
            m.dPos = math.max(m.dPos or 0, math.abs(q.x - p.x), math.abs(q.y - p.y), math.abs(q.z - p.z))
            m.dAng = math.max(m.dAng or 0, math.abs(wrap(q.yaw - p.yaw)), math.abs(wrap(q.pitch - p.pitch)), math.abs(wrap(q.roll - p.roll)))
        end
        placedCount.prev = p
    else
        placedCount.skipped = placedCount.skipped + 1
        -- Skipped only by the wider limits of a far viewer (own.skipLimits).
        if far and not samePose(q, p, CFG.SKIP_MOVE, CFG.SKIP_ANGLE) then placedCount.far = (placedCount.far or 0) + 1 end
    end
    -- Also when the placement is skipped: a still boat at the quay skips every
    -- frame, and an anchor dropped there was never held (bench 2026-11-30).
    -- What of it runs on a skipped frame: see holdAnchors.
    c0 = own.cost("place", c0)
    local okA, errA = pcall(holdAnchors, key, actor, not same)
    own.cost("anchors", c0)
    if not okA and not s.anchorErr then s.anchorErr = true log("boat %s: anchor hold: %s", key, tostring(errA)) end
    if os.time() - lastFollowLog >= 10 then
        lastFollowLog = os.time()
        -- Whether the owner sits at the helm (its states' flag): the one-at-the-
        -- wheel rule goes by it, and a report showed no way to tell (user
        -- 2026-12-17: took the wheel while the guest was said to steer).
        log.debug("boat %s: following player %s (%s), %d poses, clock difference and delay %.3f, throttle %s rudder %s, placed %d skipped %d, largest step %.2f cm %.3f degrees", key, tostring(s.from),
            s.driving and "at the helm" or "not at the helm", #buf, lag,
            tostring(s.throttle), tostring(s.steer), placedCount.placed, placedCount.skipped, placedCount.dPos or 0, placedCount.dAng or 0)
        log.debug("boat %s: same time %d, same height %d (of which after last pose %d), longest before last pose %.3f s, skipped as seen from afar %d", key,
            placedCount.sameT or 0, placedCount.flat or 0, placedCount.late or 0, placedCount.ahead or 0, placedCount.far or 0)
        -- The settings live here too (200-local limit): kept, or every
        -- frame after the first ten seconds failed on a nil jumpAt and the
        -- follower's boat was no longer placed (guest report 2026-12-08).
        placedCount = { placed = 0, skipped = 0, prevRaw = placedCount.prevRaw,
            JUMP_CM = placedCount.JUMP_CM, jumpAt = placedCount.jumpAt,
            stepMax = placedCount.stepMax, turnMax = placedCount.turnMax,
            teleport = placedCount.teleport, capAt = placedCount.capAt }
    end
    -- Only a state the sender has kept for ANCHOR_STEADY: a flag flipping every
    -- second there sent these anchors up and down with it (player report 29/11).
    local h = anchorHeld[key]
    if not h or h.state ~= s.anchors then h = { state = s.anchors, since = now() } anchorHeld[key] = h end
    if now() - h.since >= CFG.ANCHOR_STEADY and (s.anchors ~= s.anchorsSeen or now() - (s.anchorsAt or 0) > 0.5) then
        s.anchorsSeen, s.anchorsAt = s.anchors, now()
        local okA, anch = pcall(function() return actor.AnchorsDropped end)
        if okA and own.anchorByHand(key, actor, "*", h, anch, s.anchors) then
            log.debug("boat %s: the anchors are worked here, told player %d", key, ownerId(key))
        elseif okA and anch ~= s.anchors then
            if s.anchorsLogged ~= s.anchors then log.debug("boat %s: anchor %s", key, s.anchors and "down" or "up") end
            s.anchorsLogged = s.anchors
            if s.anchors then actor:DropAnchors() else actor:LiftAnchors() end
        end
    end
    local okM, errM = pcall(followModuleAnchors, key, actor, s.anchorMods)
    if not okM and not s.modErr then s.modErr = true log("boat %s: module anchor: %s", key, tostring(errM)) end
end

-- Moored, the boat lies still (user 2026-11-18: in singleplayer it hardly
-- moves at the quay; in co-op it rode the waves). The game that moves the boat
-- holds it every frame while a mooring line is plugged at both ends (power.lua
-- sets M.moored), and the game's lines never move it themselves: let free with
-- the height held, they pressed the hull into the quay until it was thrown out
-- (2026-11-19). The user's rules (2026-11-19): one line, the boat stops riding
-- the waves and is pulled in slowly; a second line, it is pulled for 10 s more
-- and then locked; with one let go, the other pulls again. The mod does the
-- pulling, toward the quay ends of the taut lines, with the hull's physics off.
-- The other game follows the held boat as usual.
M.moored = false
-- Test bench (kajmatning.lua): leave the moored boat to the game alone, as in singleplayer.
M.native = false
-- The game moors (user 2026-12-14, docs/mooring-by-the-game.md): in the game
-- that moves the boat, host or guest (zones: a guest may sail without the host),
-- the lines are the game's own and hold the hull on its physics, as in
-- singleplayer. The mod's hold, pull and lock below, the anchor lift while
-- moored and the damage guard made a world the game saved otherwise: the
-- saves of 2026-12-13 loaded with the barge free, lines off their sockets,
-- and the damage the guard had hidden. The other games follow the boat as
-- under way. Off, the hold of 2026-11-19 to 2026-12-13 is back.
M.gameMoors = true
CFG.REST_TAU = 3
-- The game's own lines in singleplayer pull 12.7 m in 90 s (14 cm/s); the user
-- wanted it faster (28 felt the same, 2026-11-19).
CFG.PULL_SPEED = 50
-- With two lines the boat is drawn until it has lain still LOCK_STILL s, then locked
-- (user 2026-11-22: locked once it no longer moves). A fixed 30 s before; sliding 15 m
-- along the quay took 28. TWO_LINE_SECONDS is only the outer limit.
CFG.TWO_LINE_SECONDS = 120
CFG.LOCK_STILL = 3
CFG.RELEASE_GRACE = 2
-- A line pulls until the hull reaches the quay, as in singleplayer, whatever the game
-- has reeled in: it reels slower than the mod pulls, the line went slack after 6 s and
-- the boat stopped askew before any corner reached the quay (2026-11-19).
CFG.PULL_MIN_SPAN = 200
-- power.lua: the mooring lines plugged at both ends (sockets and length), and their paths.
M.mooringLines = ""
M.mooringCables = {}

-- Each line holds only its own boat (the Surface Runner, upstream 0.2.54): with one list
-- for all, a line on the barge held every boat the mod knew, the Runner too wherever
-- it lay, and it could not be driven while the barge was moored. A line belongs to
-- the boat its socket's actor hangs on or lies in the level instance of; failing
-- that, to the boat nearest a line end within ML.reach. In a block of its own: the
-- main chunk is at Lua's limit of 200 locals.
-- A line with a vehicle at one end (a jet ski towed by the barge, a gyro tied to
-- a bollard) holds the vehicle, and one between two boats or two places of one
-- boat ties it to nothing that stands still: such a line moors no boat. The jet
-- ski's line counted as the barge's mooring: under way the boat stayed calmed
-- (angular damping 20, it could not be steered) and guarded, and the throttle
-- did not lift the anchors (user 2026-12-15, read live).
-- Anything that moves by itself counts so, known by the game's own class
-- (Pawn: vehicles, creatures, characters), not by names: a line to the whale
-- made the boat moored, so it was held, calmed and drawn toward the whale,
-- and it could not be driven away with it (user 2026-12-17).
do
local ML = { reach = 4000, owner = {}, by = {}, from = nil, at = 0 }

-- The boat an actor is, hangs on or lies in; "vehicle" when something that
-- moves by itself comes first on the way up (a vehicle standing on the deck
-- hangs on the boat, too).
function ML.isVehicle(a)
    for _, path in ipairs({ "/Script/Voyage.VoyageVehiclePawn", "/Script/Engine.Pawn" }) do
        local ok, is = pcall(function()
            local cls = StaticFindObject(path)
            return cls and cls:IsValid() and a:IsA(cls)
        end)
        if ok and is == true then return true end
    end
    return false
end
function ML.boatOf(owner)
    for _ = 1, 6 do
        if not (owner and owner:IsValid()) then return nil end
        local name = owner:GetFullName()
        for key, b in pairs(boats) do
            if key:sub(1, 2) == "id" and b:IsValid() and (b:GetAddress() == owner:GetAddress()
                or name:find(b:GetFName():ToString() .. "LevelInstance", 1, true)) then
                return key
            end
        end
        if ML.isVehicle(owner) then return "vehicle" end
        owner = owner:GetAttachParentActor()
    end
end

function ML.lineBoat(path)
    local c = StaticFindObject(path)
    if not (c and c:IsValid()) then return nil end
    local held, ends = nil, 0
    for _, conn in ipairs({ c.ConnectorMeshA, c.ConnectorMeshB }) do
        local ok, key = pcall(function()
            local s = c:GetSocket(conn)
            return s and s:IsValid() and ML.boatOf(s:GetOwner())
        end)
        if ok and key then held, ends = key, ends + 1 end
    end
    if held == "vehicle" or ends == 2 then return nil end
    if held then return held end
    local best, bd
    for _, e in ipairs({ c.SphereA:K2_GetComponentLocation(), c.SphereB:K2_GetComponentLocation() }) do
        for key, b in pairs(boats) do
            if key:sub(1, 2) == "id" and b:IsValid() then
                local l = b:K2_GetActorLocation()
                local d = (e.X - l.X) ^ 2 + (e.Y - l.Y) ^ 2
                if d < ML.reach ^ 2 and (not bd or d < bd) then best, bd = key, d end
            end
        end
    end
    return best
end

-- The boat a socket key (power.lua's keys, as in mooringLines) is on: one in
-- the boat's level instance (its modules) or on the boat's own actor.
-- vehicles.lua: which boat tows a vehicle.
function M.boatOfSocket(sock)
    if type(sock) ~= "string" then return nil end
    for key, b in pairs(boats) do
        if key:sub(1, 2) == "id" and b:IsValid() then
            local own = sock:match("^([^#]+)#")
            if own == key or own == "i" .. key:sub(3) or sock:find(b:GetFName():ToString() .. "LevelInstance", 1, true) then return key end
        end
    end
    return nil
end

function M.linesOf(key)
    if ML.from ~= M.mooringCables or now() - ML.at > 1 then
        ML.from, ML.at, ML.by = M.mooringCables, now(), {}
        for _, path in ipairs(M.mooringCables) do
            local o = ML.owner[path]
            if not o or now() - o.at > 5 then
                local ok, k = pcall(ML.lineBoat, path)
                o = { key = ok and k or false, at = now() }
                ML.owner[path] = o
            end
            if o.key then
                ML.by[o.key] = ML.by[o.key] or {}
                table.insert(ML.by[o.key], path)
            end
        end
    end
    return ML.by[key] or {}
end
end

-- Pulled in as in singleplayer (user 2026-11-19): each taut line drags its socket
-- toward its quay end and the boat follows as a rigid body. Where a point of the
-- hull would reach the quay it stops, and the boat turns about it until a second
-- point touches: a corner first, then the boat swings in straight. Traced from the
-- hull's outline (Hull_Hull_Geo, measured 2026-11-19: x -2178..2491, y -791..784 in
-- the boat's frame) at two heights below the bulwark. Before, only the sockets were
-- traced, and a corner went into the quay and was thrown out at release.
CFG.MAX_TURN = 3          -- degrees per second
CFG.QUAY_CLEAR = 60       -- cm kept between hull and quay
CFG.QUAY_BACKOFF = 15     -- cm/s off the quay while a line draws the boat along it
local HULL_POINTS = {}
for _, x in ipairs({ -2170, -1900, -1600, -1300, -950, -600, -250, 100, 450, 800, 1150, 1500, 1850, 2200, 2480 }) do
    HULL_POINTS[#HULL_POINTS + 1] = { x = x, y = 784, nx = 0, ny = 1 }
    HULL_POINTS[#HULL_POINTS + 1] = { x = x, y = -791, nx = 0, ny = -1 }
end
for _, y in ipairs({ -700, -350, 0, 350, 700 }) do
    HULL_POINTS[#HULL_POINTS + 1] = { x = 2491, y = y, nx = 1, ny = 0 }
    HULL_POINTS[#HULL_POINTS + 1] = { x = -2178, y = y, nx = -1, ny = 0 }
end
-- The quay is uneven: at some points it was seen only high up (0..450), and the stern
-- went in between the first sampled points (2026-11-19).
CFG.HULL_HEIGHTS = { -450, -150, 150, 400 }
local traceColor = { R = 0, G = 0, B = 0, A = 0 }

-- The taut lines: { bx, by (socket), vx, vy (its pull) }.
local function tautLines(actor, paths)
    local bl = actor.RootComponent:K2_GetComponentLocation()
    local out = {}
    for _, path in ipairs(paths) do
        local c = StaticFindObject(path)
        if c and c:IsValid() then
            local a, b = c.SphereA:K2_GetComponentLocation(), c.SphereB:K2_GetComponentLocation()
            local boatEnd, quayEnd = a, b
            if (b.X - bl.X) ^ 2 + (b.Y - bl.Y) ^ 2 < (a.X - bl.X) ^ 2 + (a.Y - bl.Y) ^ 2 then boatEnd, quayEnd = b, a end
            local sx, sy = quayEnd.X - boatEnd.X, quayEnd.Y - boatEnd.Y
            local span = math.sqrt(sx * sx + sy * sy)
            if span > CFG.PULL_MIN_SPAN then
                out[#out + 1] = { bx = boatEnd.X, by = boatEnd.Y, vx = sx / span * CFG.PULL_SPEED, vy = sy / span * CFG.PULL_SPEED }
            end
        end
    end
    return out
end

-- Turn (rad/s) the lines give about a point, averaged over the lines.
local function turnAbout(lines, px, py)
    local w = 0
    for _, ln in ipairs(lines) do
        local rx, ry = ln.bx - px, ln.by - py
        local r2 = rx * rx + ry * ry
        if r2 > 100 * 100 then w = w + (rx * ln.vy - ry * ln.vx) / r2 end
    end
    local lim = math.rad(CFG.MAX_TURN)
    return math.max(-lim, math.min(lim, w / #lines))
end

-- The boat's own parts are separate actors in its level instance: the stern face's
-- trace hit the rudder, and the boat could never move astern along the quay (user
-- 2026-11-22, lines put farther aft did not draw it). Things fastened to the boat
-- (the puppet, welded crates) are not the quay either.
local function hitsOwnBoat(actor, o, ownPrefix)
    local isOwn = false
    pcall(function()
        local c = (o.OutHit or o).Component:get()
        if c:GetFullName():find(ownPrefix, 1, true) then isOwn = true return end
        local owner = c:GetOwner()
        local parent = owner and owner:IsValid() and owner:GetAttachParentActor()
        if parent and parent:IsValid() and parent:GetAddress() == actor:GetAddress() then isOwn = true end
    end)
    return isOwn
end

-- Hull points that would reach the quay with this motion (v of the root, w rad/s)
-- over dt; skipNear: a pivot whose neighbours are not tested.
local function blockedPoints(actor, cx, cy, yaw, vx, vy, w, dt, skipNear)
    local ownPrefix = actor:GetFName():ToString() .. "LevelInstance"
    local ksl = StaticFindObject("/Script/Engine.Default__KismetSystemLibrary")
    local kml = StaticFindObject("/Script/Engine.Default__KismetMathLibrary")
    local tf = actor:GetTransform()
    local cs, sn = math.cos(math.rad(yaw)), math.sin(math.rad(yaw))
    local out = {}
    for _, p in ipairs(HULL_POINTS) do
        local wp = kml:TransformLocation(tf, { X = p.x, Y = p.y, Z = 0 })
        local near = skipNear and (wp.X - skipNear.x) ^ 2 + (wp.Y - skipNear.y) ^ 2 < 300 * 300
        local pvx, pvy = vx - w * (wp.Y - cy), vy + w * (wp.X - cx)
        local nx, ny = cs * p.nx - sn * p.ny, sn * p.nx + cs * p.ny
        local sp = math.sqrt(pvx * pvx + pvy * pvy)
        -- Moving clearly outward only: a point sliding along the quay is not stopped by it.
        if not near and sp > 0.01 and pvx * nx + pvy * ny > 0.1 * sp then
            local len = sp * dt + CFG.QUAY_CLEAR
            for _, hz in ipairs(CFG.HULL_HEIGHTS) do
                local from = kml:TransformLocation(tf, { X = p.x, Y = p.y, Z = hz })
                local to = { X = from.X + pvx / sp * len, Y = from.Y + pvy / sp * len, Z = from.Z }
                local o = {}
                local ok, hit = pcall(function()
                    return ksl:LineTraceSingle(actor, from, to, 0, false, {}, 0, o, true, traceColor, traceColor, 0)
                end)
                if ok and hit == true and not hitsOwnBoat(actor, o, ownPrefix) then
                    out[#out + 1] = { x = wp.X, y = wp.Y, px = p.x, py = p.y, nx = nx, ny = ny, o = o }
                    break
                end
            end
        end
    end
    return out
end

-- One step of the pull: returns dx, dy, dyaw (degrees) and what happened.
local function pullStep(actor, h, dt, paths)
    local lines = tautLines(actor, paths)
    if #lines == 0 then return nil, "too short" end
    local cx, cy = h.x, h.y
    local vx, vy = 0, 0
    for _, ln in ipairs(lines) do vx, vy = vx + ln.vx, vy + ln.vy end
    vx, vy = vx / #lines, vy / #lines
    local w = #lines >= 2 and turnAbout(lines, cx, cy) or 0
    local hits = blockedPoints(actor, cx, cy, h.yaw, vx, vy, w, dt)
    if #hits == 0 then return vx * dt, vy * dt, math.deg(w * dt), "pulling" end
    -- Against the quay the hull is only stopped going into it: the pull along the
    -- quay slides the boat on (a line far aft drew it back along the quay, user
    -- 2026-11-19), while the lines turn it about the touching point.
    local p = hits[1]
    local along = vx * -p.ny + vy * p.nx
    local tx, ty = -p.ny * along, p.nx * along
    if math.abs(along) < 2 then tx, ty = 0, 0 end
    local wp = turnAbout(lines, p.x, p.y)
    if math.abs(wp) < math.rad(0.05) then wp = 0 end
    -- Swung in flat against the quay (user 2026-11-22): with the bow on the quay and
    -- the stern line pulling, the boat lay at 45 degrees ("ligger an vid 1150/784"),
    -- since the lines' own turn about the touching point was blocked. Turn about it
    -- the way that brings the far end of the touching side toward the quay, whatever
    -- the lines pull, until that end touches too.
    local farX = p.px > 150 and -2170 or 2480
    local q = StaticFindObject("/Script/Engine.Default__KismetMathLibrary"):TransformLocation(actor:GetTransform(),
        { X = farX, Y = p.py, Z = 0 })
    local rx, ry = q.X - p.x, q.Y - p.y
    local toQuay = -ry * p.nx + rx * p.ny
    -- Only for a point on a side: touching with the bow or stern face, no side lies to the quay yet.
    local bx, by = 0, 0
    if tx ~= 0 or ty ~= 0 then bx, by = tx - p.nx * CFG.QUAY_BACKOFF, ty - p.ny * CFG.QUAY_BACKOFF end
    local wa = math.abs(p.py) > 780 and (toQuay >= 0 and 1 or -1) * math.rad(CFG.MAX_TURN) or 0
    local tries = {
        { wa, tx, ty, "sliding and turning in" },
        { wa, 0, 0, "turning in" },
        { wp, tx, ty, "sliding and turning" },
        { 0, tx, ty, "sliding" },
        { wp, 0, 0, "turning" },
        -- A line put farther along the quay did not move the boat (user 2026-11-22): the
        -- hull lay within QUAY_CLEAR of the quay all along, so sliding was blocked too. It
        -- slides off the quay a little while the line draws it along.
        { 0, bx, by, "sliding out along the quay" },
    }
    for _, t in ipairs(tries) do
        local tw, sx, sy, what = t[1], t[2], t[3], t[4]
        if tw ~= 0 or sx ~= 0 or sy ~= 0 then
            local mvx, mvy = sx - tw * (cy - p.y), sy + tw * (cx - p.x)
            if #blockedPoints(actor, cx, cy, h.yaw, mvx, mvy, tw, dt, p) == 0 then
                return mvx * dt, mvy * dt, math.deg(tw * dt), string.format("%s at %.0f/%.0f", what, p.px, p.py)
            end
        end
    end
    return nil, string.format("resting against the quay at %.0f/%.0f", p.px, p.py)
end

-- After the hold lets go the hull gets physics back; a hull left touching the
-- quay was thrown out (2026-11-19). Its speed is capped for a few seconds.
-- The cap rises from SOFT_SPEED/SOFT_SPIN to the _END values over SOFT_SECONDS, so the
-- boat goes off slowly instead of jumping once the cap ended (user 2026-11-22).
CFG.SOFT_SECONDS, CFG.SOFT_SPEED, CFG.SOFT_SPIN = 8, 30, 3
CFG.SOFT_SPEED_END, CFG.SOFT_SPIN_END = 150, 10
local soft = {}             -- key -> time the cap ends

-- Anchors (user 2026-11-19): up while any mooring line is in and never set again
-- meanwhile, and up when the boat is given throttle. Done in the game that moves
-- the boat; the other mirrors its anchors. Kept up 30 s after the release too until
-- 2026-11-21, against anchors that fell by themselves (the stowed ones, now started
-- again at rest): it lifted every press of the anchor button in that time. The
-- throttle lifts them as it is given, also from a lever that stood forward already,
-- as in the game alone (user 2026-12-11): an anchor dropped under way stays down
-- until the lever is pushed on.
-- ANCHOR_PUSH: how far, when the lever was not at rest (a dip is no push).
CFG.ANCHOR_THROTTLE, CFG.ANCHOR_PUSH, CFG.ANCHOR_RETRY = 0.05, 0.2, 2
-- throttleLow: key -> the lowest throttle since the world loaded, this game took the
-- boat or the anchors were last lifted by it.
local anchorLiftAt, throttleLow = {}, {}

-- Each anchor module has its own state (VoyageAnchor.AnchorDropped): one dropped
-- at the module left the boat's AnchorsDropped false, and the rule never saw it.
-- Moored, an anchor fell again within 2 s after every lift for an hour and the
-- guest's anchors went up and down in step (player report 29/11; not repeated on
-- the bench, where one lift held). After ANCHOR_FIGHT lifts inside ANCHOR_FIGHT_SPAN
-- the rule leaves the anchors alone for ANCHOR_REST seconds.
CFG.ANCHOR_FIGHT, CFG.ANCHOR_FIGHT_SPAN, CFG.ANCHOR_REST = 4, 20, 120
local liftTimes, anchorRestUntil = {}, {}

-- Returns "later" so soon after a lift that the anchors may still show as down.
local function keepAnchorsUp(key, actor, why)
    if now() - (anchorLiftAt[key] or -100) < CFG.ANCHOR_RETRY then return "later" end
    if why == "moored" and now() < (anchorRestUntil[key] or -100) then return end
    local lifted, what = 0, {}
    local ok, down = pcall(function() return actor.AnchorsDropped end)
    if ok and down then
        pcall(function() actor:LiftAnchors() end)
        lifted = lifted + 1
        what[#what + 1] = "the boat"
    end
    for i, part in ipairs(own.anchorList(key, actor)) do
        pcall(function()
            local m = part.module and StaticFindObject(part.module)
            local comp = m and m:IsValid() and m.VoyageAnchor
            if comp and comp:IsValid() and comp.AnchorDropped then
                comp:LiftAnchor()
                lifted = lifted + 1
                what[#what + 1] = "anchor " .. i
            end
        end)
    end
    if lifted > 0 then
        -- Wound up here: the next state says so at once (modulesOrEmpty).
        own.modCache[key] = nil
        anchorLiftAt[key] = now()
        log.debug("boat %s: anchors up (%s, %s)", key, why, table.concat(what, ", "))
        local list = liftTimes[key] or {}
        list[#list + 1] = now()
        while #list > 0 and now() - list[1] > CFG.ANCHOR_FIGHT_SPAN do table.remove(list, 1) end
        liftTimes[key] = list
        if #list >= CFG.ANCHOR_FIGHT then
            anchorRestUntil[key] = now() + CFG.ANCHOR_REST
            liftTimes[key] = {}
            log("boat %s: anchor drops again after each lift, left for %d s", key, CFG.ANCHOR_REST)
        end
    end
end

-- A world saved moored with an anchor down loads that way: the rule above lifted the
-- anchor as soon as the world loaded (issue #4 point 9, bench log 2026-12-05: the anchors
-- came up at load, with the boat moored). Seen within LH.DECIDE s of the boat's first rule
-- pass, the saved anchors stay as they are until the lines are let go.
-- The rule runs only in the game that moves the boat: for a game that took it
-- over, that first pass is the take-over, not the load (audit #53). A take
-- decides from the mooring state at the take instead (LH.taken): moored, an
-- anchor down then is the saved one and stays; not moored, it is lifted once
-- lines are in, as in the game that loaded the world.
-- first: key -> first rule pass; hold: key -> saved anchor kept;
-- taken: key -> moored (true/false) when this game took the boat, until the next pass.
local LH = { DECIDE = 60, first = {}, hold = {}, taken = {} }
function LH.anyDown(key, actor)
    local ok, down = pcall(function() return actor.AnchorsDropped end)
    if ok and down then return true end
    for _, part in ipairs(own.anchorList(key, actor)) do
        if part.module and anchorDown(part) then return true end
    end
    return false
end

local function anchorRules(key, actor)
    local okS, errS = pcall(stowRaisedAnchors, key, actor, hold[key] ~= nil)
    if not okS then log.error("boat %s: anchor stowing: %s", key, tostring(errS)) end
    LH.first[key] = LH.first[key] or now()
    local taken = LH.taken[key]
    if taken ~= nil then
        LH.taken[key], throttleLow[key] = nil, nil
        LH.hold[key] = false
        if taken and #M.linesOf(key) > 0 then
            local okD, down = pcall(LH.anyDown, key, actor)
            LH.hold[key] = okD and down or false
            if LH.hold[key] then log("boat %s: taken over moored with the anchor down, the anchor stays down", key) end
        end
    end
    if #M.linesOf(key) > 0 then
        if LH.hold[key] == nil and now() - LH.first[key] < LH.DECIDE then
            local okD, down = pcall(LH.anyDown, key, actor)
            LH.hold[key] = okD and down or false
            if LH.hold[key] then log("boat %s: loaded moored with the anchor down, the anchor stays down", key) end
        end
        if not LH.hold[key] and not M.gameMoors then keepAnchorsUp(key, actor, "moored") end
    elseif LH.hold[key] then
        LH.hold[key] = false
    end
    local throttle = math.abs(control(actor, "GetThrottleActual"))
    -- Only throttle given in this session: a boat saved with the lever forward had its
    -- anchors lifted as soon as the world loaded (issue #4 point 9, 2026-12-05). The
    -- mod bringing the lever to the last driver's after a take-over is none either.
    local low = math.min(throttleLow[key] or throttle, throttle)
    if catchup[key] then
        low = throttle
    elseif throttle > low + (low < CFG.ANCHOR_THROTTLE and CFG.ANCHOR_THROTTLE or CFG.ANCHOR_PUSH) and #M.linesOf(key) == 0 then
        if keepAnchorsUp(key, actor, "gas") ~= "later" then low = throttle end
    end
    throttleLow[key] = low
end

-- While moored the raised anchors are fastened to their spools with physics off.
-- At release the game gave them physics again while still fastened, and they flew
-- off at 40-100 m/s on their cables: the hull was jerked 5-30 m/s in random
-- directions and rolled to 28 degrees (bench 2026-11-21, 38 jolts, then 2). They
-- are loosened and started again at rest under the spool, once per release.
local restartAnchors = {}   -- key -> true until the first frame after the release
local function restartRaisedAnchors(key)
    local kml = StaticFindObject("/Script/Engine.Default__KismetMathLibrary")
    local n = 0
    for _, part in ipairs(anchorParts[key] or {}) do
        local a, r = StaticFindObject(part.anchor), StaticFindObject(part.root)
        if a and a:IsValid() and r and r:IsValid() and not anchorDown(part) then
            local pa = a:GetAttachParent()
            if pa and pa:IsValid() and pa:GetAddress() == r:GetAddress() then a:K2_DetachFromComponent(1, 1, 1, false) end
            a:SetSimulatePhysics(false)
            a:K2_SetWorldTransform(kml:ComposeTransforms(CFG.ANCHOR_IN_ROOT, r:K2_GetComponentToWorld()), false, {}, true)
            local cable = part.cable and StaticFindObject(part.cable)
            if cable and cable:IsValid() then pcall(function() cable:Reset() end) end
            a:SetSimulatePhysics(true)
            a:SetPhysicsLinearVelocity(CFG.ZERO, false, FName("None"))
            a:SetPhysicsAngularVelocityInDegrees(CFG.ZERO, false, FName("None"))
            n = n + 1
        end
    end
    return n
end

local function softRelease()
    for key, untilT in pairs(soft) do
        local actor = boats[key]
        -- body() is throttled while the hull does not simulate, so right after the
        -- release it came back nil and the cap was dropped at once (2026-11-21).
        local live = actor and actor:IsValid() and now() < untilT
        local b = live and body(actor)
        if not live then
            soft[key] = nil
        elseif restartAnchors[key] and #M.linesOf(key) == 0 then
            restartAnchors[key] = nil
            local okA, nA = pcall(restartRaisedAnchors, key)
            -- Done: a debug line; failed (nA the error): an error line.
            local out = okA and log.debug or log.error
            out("boat %s: raised anchors released and at rest under the winch: %s", key, tostring(nA))
        end
        if b then
            local f = math.max(0, math.min(1, 1 - (untilT - now()) / CFG.SOFT_SECONDS))
            local capV = CFG.SOFT_SPEED + (CFG.SOFT_SPEED_END - CFG.SOFT_SPEED) * f
            local capW = CFG.SOFT_SPIN + (CFG.SOFT_SPIN_END - CFG.SOFT_SPIN) * f
            local v = b:GetPhysicsLinearVelocity(FName("None"))
            local s = math.sqrt(v.X * v.X + v.Y * v.Y + v.Z * v.Z)
            if s > capV then
                local k = capV / s
                b:SetPhysicsLinearVelocity({ X = v.X * k, Y = v.Y * k, Z = v.Z * k }, false, FName("None"))
            end
            local a = b:GetPhysicsAngularVelocityInDegrees(FName("None"))
            local sa = math.sqrt(a.X * a.X + a.Y * a.Y + a.Z * a.Z)
            if sa > capW then
                local k = capW / sa
                b:SetPhysicsAngularVelocityInDegrees({ X = a.X * k, Y = a.Y * k, Z = a.Z * k }, false, FName("None"))
            end
        end
    end
end

-- here: taken over from the other game, which held the boat at exactly this pose;
-- the resting height kept from before is stale then.
local function startHold(key, actor, here)
    local root = actor.RootComponent
    local l = root:K2_GetComponentLocation()
    local s = not here and rest[key]
    local r = root:K2_GetComponentRotation()
    -- Held upright: the average tilt taken while the boat bobbed (during
    -- loading) left it standing askew (2026-11-18).
    local h = { z = s and s.z or l.Z, pitch = 0, roll = 0, x = l.X, y = l.Y, yaw = r.Yaw, lines = 0 }
    hold[key] = h
    setOwnMovement(key, actor, true)
    -- Off while moored, as on 18/11: with it on, the reeling lines built up force
    -- against the hull put back every frame, it knocked on the quay and lost health,
    -- and let go it was thrown off (2026-11-19). Back on at release.
    stillBody(actor)
    setHullPhysics(key, actor, false, true)
    log("boat %s: moored, height %.0f and tilt %.1f/%.1f held (now %.0f, %.1f/%.1f)", key, h.z, h.pitch, h.roll,
        l.Z, RotP(r) or 0, r.Roll or 0)
    return h
end

-- The boat would not leave the hangar with a guest aboard, as against a wall,
-- and went once the guest had swum off (user 2026-12-04); the log could not
-- say what held it. With throttle and hardly any speed for STUCK.seconds the
-- moving game writes once what could: anchors, the quay hold, the speed cap,
-- lines, and what the hull points ahead hit. Reads only.
-- In the own table: boat.lua is at Lua's limit of 200 locals.
own.STUCK = { throttle = 0.5, speed = 30, seconds = 3, since = {}, logged = {} }
function own.hitName(o)
    local name = "?"
    pcall(function()
        local c = (o.OutHit or o).Component:get()
        local owner = c:GetOwner()
        name = (owner and owner:IsValid() and owner:GetFName():ToString() or "-") .. "/" .. c:GetFName():ToString()
    end)
    return name
end
function own.checkStuck(key, actor)
    local S = own.STUCK
    local th = control(actor, "GetThrottleActual")
    local sp = hullSpeed(actor)
    if math.abs(th) < S.throttle or sp < 0 or sp > S.speed then
        if S.logged[key] and sp > S.speed then log.debug("boat %s: moving again (%.0f cm/s)", key, sp) end
        S.since[key], S.logged[key] = nil, nil
        return
    end
    S.since[key] = S.since[key] or now()
    if S.logged[key] or now() - S.since[key] < S.seconds then return end
    S.logged[key] = true
    local okA, anch = pcall(function() return actor.AnchorsDropped end)
    local okM, mods = pcall(moduleAnchors, key, actor)
    local hits = {}
    pcall(function()
        local root = actor.RootComponent
        local l = root:K2_GetComponentLocation()
        local yaw = root:K2_GetComponentRotation().Yaw
        local dir = th >= 0 and 1 or -1
        local vx, vy = math.cos(math.rad(yaw)) * 300 * dir, math.sin(math.rad(yaw)) * 300 * dir
        for _, p in ipairs(blockedPoints(actor, l.X, l.Y, yaw, vx, vy, 0, 1)) do
            hits[#hits + 1] = string.format("%.0f/%.0f %s", p.px, p.py, own.hitName(p.o))
            if #hits >= 4 then break end
        end
    end)
    local h = hold[key]
    log.warn("boat %s: stuck with throttle %.2f, %.0f cm/s for %d s: anchor %s (modules %s), held %s, speed cap %s, lines %d, own physics %s, ahead: %s",
        key, th, sp, S.seconds, okA and tostring(anch) or "?", okM and mods or "?",
        h and (h.forced and "pinned" or "at the quay") or "no", soft[key] and string.format("%.0f s left", soft[key] - now()) or "no",
        #M.linesOf(key), tostring(hulls[key] == nil), #hits > 0 and table.concat(hits, ", ") or "nothing")
end

-- Pause menu "Free the boat" (user 2026-12-08: the barge's bow wedged under a
-- quay railing, no throttle or rudder got it out). The boat this game drives
-- is lifted UNSTUCK.up cm and set UNSTUCK.back cm against its bow, level and
-- at rest, with moveActor, the call the guest moves the barge with every
-- frame. Only the driver's game moves the boat; the others follow its stream.
-- Returns "ok", "nodrive" (not at a boat's helm) or "fail".
-- First the game's own way out (AVoyageVehiclePawn::AttemptToRelocate: a free
-- place within RELOCATE cm, upright), as the game frees a stuck vehicle
-- (stock-take 2026-12-14); the lift and push back only where it did not move
-- the boat.
own.UNSTUCK = { up = 200, back = 500, RELOCATE = 1500, TRIES = 12, MOVED = 50 }
function M.unstuck()
    local okD, key, a = pcall(drivenKey)
    if not (okD and key and a) then return "nodrive" end
    -- At the wheel of the boat the host's game runs: that game frees it.
    if own.steering and own.steering.key == key then
        net.send("helm", key, own.nextHelm(), "free")
        return "ok"
    end
    return own.unstick(key, a)
end
function own.unstick(key, a)
    local okG, moved = pcall(function()
        local U = own.UNSTUCK
        local l0 = a.RootComponent:K2_GetComponentLocation()
        a:AttemptToRelocate(U.RELOCATE, U.TRIES, true)
        local l1 = a.RootComponent:K2_GetComponentLocation()
        local d = math.sqrt((l1.X - l0.X) ^ 2 + (l1.Y - l0.Y) ^ 2 + (l1.Z - l0.Z) ^ 2)
        if d >= U.MOVED then
            log("boat %s: freed from the menu by the game's relocate, %.0f cm", key, d)
            return true
        end
        return false
    end)
    if okG and moved then return "ok" end
    local ok, err = pcall(function()
        local root = a.RootComponent
        local l = root:K2_GetComponentLocation()
        local r = root:K2_GetComponentRotation()
        local yaw = math.rad(r.Yaw)
        local U = own.UNSTUCK
        local loc = { X = l.X - math.cos(yaw) * U.back, Y = l.Y - math.sin(yaw) * U.back, Z = l.Z + U.up }
        M.moveActor(a, loc, { Pitch = 0, Yaw = r.Yaw, Roll = 0 })
        pcall(function()
            root:SetPhysicsLinearVelocity(CFG.ZERO, false, FName("None"))
            root:SetPhysicsAngularVelocityInDegrees(CFG.ZERO, false, FName("None"))
        end)
        log("boat %s: freed from the menu, from %.0f %.0f %.0f (tilt %.1f/%.1f) to %.0f %.0f %.0f",
            key, l.X, l.Y, l.Z, r.Pitch, r.Roll, loc.X, loc.Y, loc.Z)
    end)
    if ok then return "ok" end
    log("boat %s: free: %s", key, tostring(err))
    return "fail"
end

-- Taking the boat without driving it is refused with more throttle than this
-- left in this game's boat (M.claim); a boat the host had to take is pinned
-- instead (forcedTake).
CFG.CLAIM_THROTTLE = 0.05

local function updateHold(key, actor, driving)
    local root = actor.RootComponent
    local l = root:K2_GetComponentLocation()
    if not M.native then
        local okA, errA = pcall(anchorRules, key, actor)
        if not okA then log.error("boat %s: anchor rules: %s", key, tostring(errA)) end
    end
    local okS, errS = pcall(own.checkStuck, key, actor)
    if not okS and not own.STUCK.logged[key] then own.STUCK.logged[key] = true log.warn("boat %s: stuck check: %s", key, tostring(errS)) end
    -- Pinned (forcedTake): held where it lay although no line is in, until
    -- someone sits at this game's helm, a line is plugged, or the throttle is
    -- gone. Then it is an ordinary hold, let go below the usual way.
    local hf = hold[key]
    if hf and hf.forced and not M.native then
        local lined = #M.linesOf(key) > 0
        if driving or lined or math.abs(control(actor, "GetThrottleActual")) <= CFG.CLAIM_THROTTLE then
            hf.forced = nil
            log.debug("boat %s: no longer held after takeover (%s)", key, driving and "someone is driving" or lined and "moored" or "no throttle")
        else
            return
        end
    end
    -- A line moved to another bollard leaves the boat without lines for a moment; let
    -- go and taken again, the hull got physics back each time and was knocked (2026-11-19).
    local lines = M.linesOf(key)
    local moored = #lines > 0
    local h0 = hold[key]
    if h0 and not M.native and not moored then
        h0.zeroSince = h0.zeroSince or now()
        if now() - h0.zeroSince < CFG.RELEASE_GRACE then return end
    elseif h0 then
        h0.zeroSince = nil
    end
    -- Driving does not let go (user 2026-11-21): in singleplayer the boat stays
    -- put while a line is in. Released, the hull got physics against taut lines
    -- and was thrown about (12 m/s, 27 degrees, 1.3 m too deep). Only when every
    -- line is out does the boat go, driven or not.
    if not moored or M.native or M.gameMoors then
        if hold[key] then
            hold[key] = nil
            setHullPhysics(key, actor, true)
            -- The hull search waits 2 s while the hull does not simulate: found only then,
            -- the cap missed the first seconds, when the boat jumped off (2026-11-22).
            bodySearch[actor:GetAddress()] = nil
            stillBody(actor)
            soft[key] = now() + CFG.SOFT_SECONDS
            restartAnchors[key] = true
            log("boat %s: mooring released, waves take the boat again (speed limited %d s)", key, CFG.SOFT_SECONDS)
        end
        local r = root:K2_GetComponentRotation()
        local pitch, roll = RotP(r) or 0, r.Roll or 0
        local s = rest[key]
        if not s then
            rest[key] = { z = l.Z, pitch = pitch, roll = roll, t = now() }
            return
        end
        local k = math.min(1, (now() - s.t) / CFG.REST_TAU)
        s.t = now()
        s.z = s.z + (l.Z - s.z) * k
        s.pitch = s.pitch + wrap(pitch - s.pitch) * k
        s.roll = s.roll + wrap(roll - s.roll) * k
        return
    end
    local h = hold[key] or startHold(key, actor, false)
    -- Taken over at the quay the hull search was still throttled, the hull kept
    -- simulating against the quay and lost health in that game only (2026-11-21).
    if not hulls[key] then setHullPhysics(key, actor, false, true) end
    local count = #lines
    if count ~= h.lines then
        if count >= 2 and h.lines < 2 then h.twoSince = now() end
        if count < 2 then h.twoSince = nil end
        h.lines, h.locked, h.stillSince = count, nil, nil
        log.debug("boat %s: %d mooring lines, %s", key, count,
            count >= 2 and "pulling in until it rests still, then locking" or "pulling in slowly")
    end
    local pulling = count == 1 or (h.twoSince ~= nil and not h.locked and now() - h.twoSince < CFG.TWO_LINE_SECONDS)
    if not pulling then
        if not pulling and h.ux then log.debug("boat %s: locked at the quay (%.0f %.0f)", key, h.x, h.y) end
        h.ux, h.pt = nil, nil
        return
    end
    -- Five steps a second, each tracing up to 80 lines along the hull: at ten the mod
    -- took 12 ms a tick while pulling and the game lagged (user 2026-11-22). holdAll
    -- glides the boat between steps.
    if h.pt and now() - h.pt < CFG.PULL_STEP then return end
    local dt = math.min(now() - (h.pt or now()), 0.4)
    h.pt = now()
    h.px, h.py, h.pyaw = h.x, h.y, h.yaw
    local okP, dx, dy, dyaw, what = pcall(pullStep, actor, h, dt, lines)
    if not okP then
        if not h.pullErr then h.pullErr = true log("boat %s: towing: %s", key, tostring(dx)) end
        return
    end
    if not dx then what = dy end
    local state = what:gsub(" vid .*", "")
    if state ~= h.state then
        h.state = state
        log.debug("boat %s: lines: %s", key, what)
    end
    h.ux = dx ~= nil or nil
    if dx then h.x, h.y, h.yaw = h.x + dx, h.y + dy, h.yaw + dyaw end
    if count >= 2 then
        local moving = dx ~= nil and dt > 0 and (math.sqrt(dx * dx + dy * dy) / dt > 5 or math.abs(dyaw) / dt > 0.2)
        if moving then
            h.stillSince = nil
        else
            h.stillSince = h.stillSince or now()
            if now() - h.stillSince >= CFG.LOCK_STILL then h.locked = true end
        end
    end
end

local function holdAll()
    for key, h in pairs(hold) do
        local actor = boats[key]
        if actor and actor:IsValid() and not M.peerControls(key) then
            local x, y, yaw = heldPose(h)
            placedAt[key] = now()
            M.moveActor(actor, { X = x, Y = y, Z = h.z }, Rot(h.pitch, yaw, h.roll))
            stillBody(actor)
        else
            -- Another game took the moored boat: this one follows, and a follower keeps
            -- its hull's physics (turned on at a later take-over, the boat threw itself about).
            -- Not while still moored: the follower turns it off again for a held boat, and the
            -- second on against the quay shook the boat at each handover (2026-11-22);
            -- follow() turns it on when the other game lets go.
            if actor and actor:IsValid() and #M.linesOf(key) == 0 then
                pcall(setHullPhysics, key, actor, true)
                pcall(stillBody, actor)
            end
            hold[key] = nil
        end
    end
end

-- A boat that starts moving itself after being placed by the mod (taken over
-- from the other game, or let go by the mooring hold) rolled to 60 degrees
-- within 3 s and sank (guest 2026-11-18 09:14, likely the capsizing at the
-- quay 2026-11-17 too). The game moving the boat never lets it lean further
-- than this; in singleplayer it hardly leans at all.
-- At full throttle the bow rides at 10-11 degrees, and a 10 degree limit held
-- it down every frame: the boat shook and climbed into the air (2026-11-18).
-- Only for TILT.WINDOW seconds after the mod last put the boat: a lowered net
-- pitches the boat past 25 degrees in the game's own play, and levelling it every
-- few frames made it buck for minutes, alone in the world (player report 30/11).
-- Past MAX the game's own upright force (AVoyageBoatPawn::AddUprightForce,
-- FORCE times the boat's UprightForce) brings it back, as physics, not a
-- teleport (stock-take 2026-12-14); past HARD, or where the force cannot be
-- given, the boat is set upright as before.
CFG.TILT = { MAX = 25, HARD = 40, FORCE = 4, WINDOW = 15 }
local tiltLog = { at = 0, n = 0, worst = 0, forced = 0 }

local function limitTilt()
    for key, actor in pairs(boats) do
        if not M.native and not hold[key] and key:sub(1, 2) == "id" and actor:IsValid() and not M.peerControls(key)
            and now() - (placedAt[key] or -100) < CFG.TILT.WINDOW then
            local root = actor.RootComponent
            local r = root:K2_GetComponentRotation()
            local pitch, roll = RotP(r) or 0, r.Roll or 0
            if math.abs(pitch) > CFG.TILT.MAX or math.abs(roll) > CFG.TILT.MAX then
                setOwnMovement(key, actor, true)
                local worst = math.max(math.abs(pitch), math.abs(roll))
                tiltLog.n = tiltLog.n + 1
                if worst > tiltLog.worst then tiltLog.worst = worst end
                local pushed = worst <= CFG.TILT.HARD
                    and pcall(function() actor:AddUprightForce(CFG.TILT.FORCE) end)
                if pushed then
                    tiltLog.forced = tiltLog.forced + 1
                else
                    -- Upright, not held at the limit: kept at 25 degrees the boat stayed tipped
                    -- (2026-11-19). Until that day pitch read as 0 here, which levelled it by accident.
                    M.moveActor(actor, root:K2_GetComponentLocation(), Rot(0, r.Yaw or 0, 0))
                    stillBody(actor)
                end
            end
        end
    end
    if tiltLog.n > 0 and now() - tiltLog.at >= 5 then
        log.debug("boat: tilt limit took %d frames (%d by the game's upright force), worst %.1f°",
            tiltLog.n, tiltLog.forced, tiltLog.worst)
        tiltLog = { at = now(), n = 0, worst = 0, forced = 0 }
    end
end

-- Following runs about 60 times a second, extrapolating between the 20 Hz
-- updates, so a kinematic boat glides instead of jumping.
local function followAll()
    for key, s in pairs(remote) do
        local actor = boats[key]
        if key ~= tickMyKey and M.peerControls(key) and now() - s.t <= 1.0 and actor and actor:IsValid() then
            do
                local ok, err = pcall(follow, key, actor, s)
                -- Folded (faults.lua): up to once per state received, per boat (audit #70).
                if not ok then require("faults").fold("boat-follow", "boat follow error", err) remote[key] = nil end
            end
        end
    end
end

-- Following runs once per rendered frame, from the world time actor's tick,
-- and the local player's pawn, its movement and the controller are made to
-- tick after that actor: moved later in the frame, the boat was a frame ahead
-- of the camera and everything on it seemed to lag. A timer loop does not keep
-- step with the frames; it stays as a fallback until the hook has fired.
CFG.FRAME_HOOK = "/Game/Blueprints/BP_PersistentWorldTime.BP_PersistentWorldTime_C:ReceiveTick"
local orderedPawn

local function orderTicks()
    local pc = localPC()
    local pawn = pc and pc.Pawn
    if not (pawn and pawn:IsValid()) then return end
    if orderedPawn == pawn:GetAddress() then return end
    local ok, found = pcall(FindObjects, 0, "BP_PersistentWorldTime_C", "", 0, 0x10, false)
    local first = ok and found and found[1]
    if not (first and first:IsValid()) then return end
    orderedPawn = pawn:GetAddress()
    local done = {}
    for name, fn in pairs({
        pawn = function() pawn:AddTickPrerequisiteActor(first) end,
        -- At the wheel, and while a pawn is swapped, both are missing or stale: the
        -- call threw and put an error into the report log per boat (0.2.44).
        movement = function()
            local mv = pawn.CharacterMovement
            if mv and mv:IsValid() then mv:AddTickPrerequisiteActor(first) end
        end,
        controller = function() pc:AddTickPrerequisiteActor(first) end,
        camera = function()
            local cam = pc.PlayerCameraManager
            if cam and cam:IsValid() then cam:AddTickPrerequisiteActor(first) end
        end,
    }) do
        local okF = pcall(fn)
        done[#done + 1] = name .. (okF and " ok" or " -")
    end
    log.debug("boat: tick order for %s: %s", pawn:GetClass():GetFName():ToString(), table.concat(done, ", "))
end
local lastFrame, frameHookAt = -1, -100
-- Smoothness check: how evenly the saved boat moves from frame to frame
-- (speed per frame compared with the average), logged every 5 s.
local smooth = { n = 0, sum = 0, dev = 0, maxDev = 0, at = 0 }
local lastPos, lastPosT
local function measureFrame(t)
    for key, b in pairs(boats) do
        if key:sub(1, 2) == "id" and b:IsValid() then
            local l = b:K2_GetActorLocation()
            if lastPos and lastPosT and t > lastPosT then
                local v = math.sqrt((l.X - lastPos.X) ^ 2 + (l.Y - lastPos.Y) ^ 2) / (t - lastPosT)
                smooth.n = smooth.n + 1
                smooth.sum = smooth.sum + v
                local avg = smooth.sum / smooth.n
                local d = math.abs(v - avg)
                smooth.dev = smooth.dev + d
                if d > smooth.maxDev then smooth.maxDev = d end
            end
            lastPos, lastPosT = { X = l.X, Y = l.Y }, t
            break
        end
    end
    if t - smooth.at >= 5 then
        if smooth.n > 0 and smooth.sum / smooth.n > 50 then
            log.debug("boat smoothness: %d frames/5 s, speed %.0f cm/s, deviation avg %.0f max %.0f cm/s (%s)",
                smooth.n, smooth.sum / smooth.n, smooth.dev / smooth.n, smooth.maxDev, frameHookAt > 0 and "hook" or "loop")
        end
        smooth = { n = 0, sum = 0, dev = 0, maxDev = 0, at = t }
    end
end

-- Diagnosis of the lag on the follower: frame times, the mod's own time per
-- frame, and how much the local player moves relative to the boat.
local partCost = {}
-- Kept together (the file is at Lua's limit of 200 locals): poseNow's cache
-- (key -> pose) and the frame it belongs to, the checks' own frame times by
-- name, whether the trap ran last frame, boatUnder's cache.
local fr = { poseCache = {}, poseFrame = 0, partNamed = {}, trapWasOn = false,
    under = { addr = nil, boat = false, at = -100 } }
local diag = { at = 0, frames = 0, maxDt = 0, slow = 0, luaMax = 0, luaSum = 0, relMax = 0 }
local lastRel
-- What the own character stands on, for the diagnosis line: "Class/Component",
-- "none" with nothing underfoot, "driving" at a wheel. Set by main.lua's deck
-- check, which reads it in the tick anyway. The line read it for itself, but
-- only with M.measure on, which no game ever has: every diagnosis line of
-- every log said "base -" and "character vs boat max 0.0 cm/frame", two values
-- nobody had measured (host's and guests' logs 2026-12-20).
M.standing = nil
-- The diagnosis line. How far the character moved against the boat is in it
-- only when it was measured (M.measure).
function M.diagText(d, measured, standing, mode)
    return string.format("diagnosis: %d frames, longest %.0f ms, %d over 25 ms, mod %.2f ms avg %.2f max per frame, %sbase %s, %s",
        d.frames, d.maxDt * 1000, d.slow, d.luaSum / d.frames, d.luaMax,
        measured and string.format("character vs boat max %.1f cm/frame, ", d.relMax) or "",
        standing or "not read yet", mode)
end
-- The checks of the frame, timed apart (P20): what each costs per frame shows
-- in the log instead of one sum (fr.partNamed). Set by main: called with each
-- frame's Lua ms.
M.frameCost = nil
local function diagnose(t, dt, luaMs)
    if M.frameCost then pcall(M.frameCost, luaMs) end
    diag.frames = diag.frames + 1
    if dt > diag.maxDt then diag.maxDt = dt end
    if dt > 0.025 then diag.slow = diag.slow + 1 end
    diag.luaSum = diag.luaSum + luaMs
    if luaMs > diag.luaMax then diag.luaMax = luaMs end
    if M.measure then pcall(function()
        local pawn = localPC().Pawn
        for key, b in pairs(boats) do
            if key:sub(1, 2) == "id" and b:IsValid() then
                local rel = UEHelpers.GetKismetMathLibrary():InverseTransformLocation(b:GetTransform(), pawn:K2_GetActorLocation())
                if lastRel then
                    local d = math.sqrt((rel.X - lastRel.X) ^ 2 + (rel.Y - lastRel.Y) ^ 2 + (rel.Z - lastRel.Z) ^ 2)
                    if d > diag.relMax and d < 500 then diag.relMax = d end
                end
                lastRel = { X = rel.X, Y = rel.Y, Z = rel.Z }
                break
            end
        end
    end) end
    if t - diag.at >= 5 then
        if diag.at > 0 then M.fps = diag.frames / (t - diag.at) end
        -- The two lines only with debug output on (log.lua); M.fps above always.
        if diag.frames > 0 and log.debugOn then
            log.debug("%s", M.diagText(diag, M.measure, M.standing, next(remote) and "following" or "steering"))
            -- ms per frame: 0 diagnose, 1 smoothness measure, 2 boat follow (and
            -- hold, release), 3.. callbacks in order added; then the checks by name.
            local p = {}
            for i = 0, #partCost do p[#p + 1] = string.format("%d:%.2f", i, (partCost[i] or 0) * 1000 / diag.frames) end
            for _, name in ipairs({ "trap", "tilt", "air", "sample", "place", "anchors" }) do
                p[#p + 1] = string.format("%s:%.2f", name, (fr.partNamed[name] or 0) * 1000 / diag.frames)
            end
            log.debug("frame parts ms: %s", table.concat(p, " "))
        end
        partCost = {}
        fr.partNamed = {}
        diag = { at = t, frames = 0, maxDt = 0, slow = 0, luaMax = 0, luaSum = 0, relMax = 0 }
    end
end
-- For own.cost (defined before this table).
function own.named() return fr.partNamed end

-- Airborne on a boat (the user 2026-11-22: walking over items on the deck of a moving
-- boat slid the character backwards at the boat's speed). In the air the engine lets
-- go of the base and keeps the base's velocity, but that is zero for the hull the mod
-- places every frame (follower) and for pieces fastened without physics (both games):
-- every jump or step off an item left the character behind, 2.6 m per jump at 5 m/s
-- on the bench. While falling after standing on a boat the mod carries the character
-- with the boat's movement each frame, and the engine's own velocity hand-over is off
-- while based on a boat so it is not counted twice where the hull does move.
CFG.MOVE_WALKING, CFG.MOVE_FALLING = 1, 3
CFG.CARRY_MAX_DIST = 3000
local carry = { key = nil, loc = nil, rot = nil, frames = 0, dist = 0, paused = nil, pin = nil }
local impartFor, impartOn, carryFailed

local function endCarry()
    if carry.frames > 5 then
        log.debug("airborne on the boat: %d frames, cage %.0f cm", carry.frames, carry.dist)
    end
    carry.key, carry.frames, carry.dist, carry.v = nil, 0, 0, nil
end

-- The boat under the character and its key, kept per base (by address) for
-- 1 s (P20): walking the base's owners every frame was 4-10 game calls. A base
-- that turns out to be no boat's is asked again after that time, as is one
-- whose boat is no longer valid.
local function boatUnder(pawn)
    local base = pawn.BasedMovement.MovementBase
    if not (base and base:IsValid()) then return nil end
    local addr = base:GetAddress()
    local c = fr.under
    if c.addr == addr and now() - c.at < 1 then
        if not c.boat then return nil end
        -- Held (native.hold): kept a second, a boat streamed out meanwhile is freed.
        local b = native.held(c.boat)
        if b then return b, c.key end
    end
    local found
    local owner = base:GetOwner()
    for _ = 1, 5 do
        if not (owner and owner:IsValid()) then break end
        if M.isBoat(owner) then found = owner break end
        owner = owner:GetAttachParentActor()
    end
    c.addr, c.boat, c.at = addr, found and native.hold(found) or false, now()
    -- The key beside the boat: asked of the boat every frame it was a class
    -- lookup, a component search and two reads.
    c.key = found and keyOf(found) or nil
    return found, c.key
end

local function setImpart(cm, addr, on)
    if impartFor == addr and impartOn == on then return end
    impartFor, impartOn = addr, on
    cm.bImpartBaseVelocityX, cm.bImpartBaseVelocityY, cm.bImpartBaseVelocityZ = on, on, on
end

-- (The pause menu does nothing to a character on a boat. It was pinned to its spot while the
-- menu was open, without collision: with no deck under it the game had it fall for that long,
-- and out of the hull's dry volume. The world goes on under the menu, and a boat that has its
-- speed carries whoever stands on it.)

-- A guest standing high on the boat was 17 m away and falling a second later,
-- with nothing in any log (user 2026-12-10). A jump of the own player of more than
-- own.JUMP_WATCH cm from one frame to the next is logged, with the movement mode and
-- whether the mod's boat carry moved it in that frame.
own.JUMP_WATCH, own.lastPawn = 500, {}
-- pawn: the own pawn the frame has already read and found valid
-- (carryAirborne), so it is not read and asked a second time; without it the
-- watch reads it itself. The place is kept in one table (lastPawn.l, also
-- own.skipLimits' viewer), not a new one per frame.
function own.watchJump(pawn)
    local lastPawn = own.lastPawn
    local movedBy = own.movedBy
    own.movedBy = nil
    if not pawn then
        pawn = localPC().Pawn
        if not (pawn and pawn:IsValid()) then lastPawn.l = nil return end
    end
    local l = pawn:K2_GetActorLocation()
    local p, t = lastPawn.l, now()
    lastPawn.t = t
    local x, y, z = l.X, l.Y, l.Z
    if not own.inAir then own.stoodZ, own.stoodBoatZ = z, carry.key and carry.loc.Z or nil end
    if not p then lastPawn.l = { X = x, Y = y, Z = z } return end
    local px, py, pz = p.X, p.Y, p.Z
    p.X, p.Y, p.Z = x, y, z
    local d = math.sqrt((x - px) ^ 2 + (y - py) ^ 2 + (z - pz) ^ 2)
    if d < own.JUMP_WATCH then return end
    local okM, mode = pcall(function() return pawn.CharacterMovement.MovementMode end)
    local okB, b, bkey = pcall(boatUnder, pawn)
    log("player: moved %.0f cm in %.2f s (%.0f %.0f %.0f -> %.0f %.0f %.0f), movement mode %s, boat below %s, by the mod: %s",
        d, t - (lastPawn.prevT or t), px, py, pz, x, y, z, okM and tostring(mode) or "?", okB and b and bkey or "none", movedBy or "no")
end

-- How far the own player fell from where it last stood to z, cm; on a boat measured
-- against the boat, which heaves. For a deck that only bounced the player it is 0.
function M.fallHeight(z)
    if not own.stoodZ then return 0 end
    local boatRose = own.stoodBoatZ and carry.key and carry.loc.Z - own.stoodBoatZ or 0
    return math.max(0, own.stoodZ + boatRose - z)
end

-- A character is two bodies: the capsule that walks, and a physical cylinder
-- (CollisionCylinderPhysical) the game draws after it, and it after the cylinder. In a jump the
-- game brakes the cylinder to the body's own speed, which is none against the world for a jump on
-- the spot: at 50 km/h it was up to 3 m astern in every jump, in the walls and things there, and
-- held the body at them. So in the air over a boat under way (CYL_BOAT cm/s; slower, the game does
-- it by itself) it gets the boat's speed there, the body's own, and what closes the gap (CYL_CLOSE
-- a second). Up and down too: set every frame with the speed it had at the take-off, it went on
-- falling in a jump right after a landing, out of the body's feet, and drove the body up.
CFG.CYL_CLOSE, CFG.CYL_BOAT = 10, 100
function own.cylinderOf(pawn, info)         -- kept with the pawn (own.pawnInfo)
    local c = info.cyl
    if c and c:IsValid() then return c end
    local ok, y = pcall(function() return pawn.CollisionCylinderPhysical end)
    c = ok and y and y.IsValid and y:IsValid() and y or nil
    info.cyl = c
    return c
end
function own.flyCylinder(pawn, cyl, b, l)
    local hull = body(b)
    if not hull then return end
    local q = cyl:K2_GetComponentLocation()
    local h, u = hull:GetPhysicsLinearVelocityAtPoint(l, own.none()), pawn:GetVelocity()
    if h.X ^ 2 + h.Y ^ 2 < CFG.CYL_BOAT ^ 2 then return end
    cyl:SetPhysicsLinearVelocity({ X = h.X + u.X + (l.X - q.X) * CFG.CYL_CLOSE, Y = h.Y + u.Y + (l.Y - q.Y) * CFG.CYL_CLOSE,
        Z = h.Z + u.Z + (l.Z - q.Z) * CFG.CYL_CLOSE }, false, own.none())
end

-- A wall met in the air. The game gives the character the wall's own speed there (as far as it
-- goes through the wall), which is right where a jump has the boat's speed in it, as in
-- singleplayer. Here the character is carried by its place and its speed is against the deck:
-- the boat's came on top, and who jumped at a wall facing the stern flew back off it, 7.5 m at
-- 50 km/h; at one facing the bow he stuck to it. So that part is taken off again. The way
-- through the wall is the way the speed has just changed: if that is one the boat goes, and the
-- character now moves that way at most as fast as the boat, it has it from the wall (all of it,
-- or a part of it where they only grazed). Nor does a wall lift: one that leans with the boat
-- gave some speed upwards at each touch.
--   WALL_KICK: cm/s in one frame, more than a player can steer in the air;
--   WALL_LEAST: cm/s of the boat through the wall below which nothing is done;
--   WALL_MORE: so much faster than the wall it may have been thrown.
CFG.WALL_KICK, CFG.WALL_LEAST, CFG.WALL_MORE = 100, 100, 1.3
function own.offWall(pawn, cm, b, l)
    local v, u = cm.Velocity, carry.v
    local x, y, z = v.X, v.Y, v.Z
    carry.v = { x = x, y = y, z = z }
    if not u then return end
    local nx, ny = x - u.x, y - u.y
    local d = math.sqrt(nx * nx + ny * ny)
    if d < CFG.WALL_KICK then return end
    local hull = body(b)
    if not hull then return end
    nx, ny = nx / d, ny / d
    local h = hull:GetPhysicsLinearVelocityAtPoint(l, own.none())
    local wall, speed = h.X * nx + h.Y * ny, x * nx + y * ny
    if wall < CFG.WALL_LEAST or speed <= 0 or speed > CFG.WALL_MORE * wall then return end
    x, y, z = x - speed * nx, y - speed * ny, math.min(z, u.z)
    cm.Velocity = { X = x, Y = y, Z = z }
    carry.v = { x = x, y = y, z = z }
    return true
end

-- Walking on a boat this was about 28 game calls a frame. Whether the pawn is
-- a boat and its movement component are kept with the pawn (own.pawnInfo; the
-- component is asked IsValid every frame and read again when that fails or
-- the pawn's entry is renewed), the boat's key with the boat (boatUnder), and
-- the pawn is handed on to the jump watch (own.framePawn). The boat's place
-- and rotation are still read every walking frame: the frame the character
-- leaves the deck needs the pose of the frame before, and M.poseNow has none
-- for this frame yet (the frame callbacks that fill it run after this), so
-- asking it here would cost five calls where these are two.
local function carryAirborne()
    own.framePawn, own.deckStep, own.inAir = nil, nil, false
    local pawn = localPC().Pawn
    if not (pawn and pawn:IsValid()) then endCarry() return end
    own.framePawn = pawn
    local info, addr = own.pawnInfo(pawn)
    if info.boat then endCarry() return end
    local cm = info.cm
    if not (cm and cm:IsValid()) then
        cm = pawn.CharacterMovement
        if not (cm and cm:IsValid()) then info.cm = nil endCarry() return end
        info.cm = cm
    end
    local mode = cm.MovementMode
    own.inAir = mode == CFG.MOVE_FALLING
    if mode == CFG.MOVE_WALKING then
        local b, bkey = boatUnder(pawn)
        setImpart(cm, addr, b == nil)
        local was, loc, rot = carry.key, carry.loc, carry.rot
        endCarry()
        if b then
            carry.key, carry.loc, carry.rot = bkey, own.deckPose(b, bkey)
            if was == bkey and remote[bkey] then own.deckStep = { loc, rot, carry.loc, carry.rot } end
        end
        return
    end
    if mode ~= CFG.MOVE_FALLING or not carry.key then endCarry() return end
    local b = M.find(carry.key)
    if not b then endCarry() return end
    local kml = UEHelpers.GetKismetMathLibrary()
    local one = { X = 1, Y = 1, Z = 1 }
    local old = kml:MakeTransform(carry.loc, carry.rot, one)
    local l, r = own.deckPose(b, carry.key)
    local p = pawn:K2_GetActorLocation()
    local rel = kml:InverseTransformLocation(old, p)
    if math.abs(rel.X) > CFG.CARRY_MAX_DIST or math.abs(rel.Y) > CFG.CARRY_MAX_DIST then endCarry() return end
    local dest = kml:TransformLocation(kml:MakeTransform(l, r, one), rel)
    if remote[carry.key] then own.deckStep = { carry.loc, carry.rot, l, r } end
    carry.loc, carry.rot = l, r
    own.movedBy = "in the air"
    pawn:K2_SetActorLocation(dest, true, {}, false)
    local okW, errW = pcall(own.offWall, pawn, cm, b, dest)
    if not okW and not own.wallSaid then own.wallSaid = true log.warn("boat: a wall met in the air: %s", tostring(errW)) end
    local cyl = own.cylinderOf(pawn, info)
    if cyl then pcall(own.flyCylinder, pawn, cyl, b, dest) end
    carry.frames = carry.frames + 1
    carry.dist = carry.dist + math.sqrt((dest.X - p.X) ^ 2 + (dest.Y - p.Y) ^ 2)
end

-- The world place l as the camera still sees it. On a boat this game follows the
-- deck has just been placed, the own player and the camera only go along later in
-- the frame: a name drawn for the new place jumped by up to 31 cm from frame to
-- frame at 10 m/s (measured at a guest 2027-01-01; 1 cm at the one who steers).
function M.asCameraSees(l)
    local s = own.deckStep
    if not s then return l end
    local kml, one = UEHelpers.GetKismetMathLibrary(), { X = 1, Y = 1, Z = 1 }
    return kml:TransformLocation(kml:MakeTransform(s[1], s[2], one), kml:InverseTransformLocation(kml:MakeTransform(s[3], s[4], one), l))
end

-- Other modules that move things every frame (npc.lua).
local frameCallbacks = {}
M.watchJump = function() return own.watchJump() end   -- tests
M.carryState = function() return carry end   -- tests
M.offWall = function(...) return own.offWall(...) end   -- tests
-- jumphand.lua: the key of the boat the own player stands on, or is in the air over after standing on it.
function M.deckKey() return carry.key end
M.flyCylinder = function(...) return own.flyCylinder(...) end   -- tests
function M.addFrame(fn) frameCallbacks[#frameCallbacks + 1] = fn end

-- Trap (2026-11-19): the boat this game moves jolted while the guest drove, never
-- while the host did. When its tilt jumps by more than TRAP_DEG in a frame, every
-- actor with collision near the hull is logged, to see what pushed it.
-- Off unless a test turns it on (P20): the jolt was traced to grinder output
-- fastened with full collision (props.lua fastenWithoutWeld, query only since),
-- and it read every own boat's rotation twice per frame. Turned on, it starts
-- from fresh poses (trapLast is cleared), not from ones of long ago.
M.trap = false
CFG.TRAP_DEG, CFG.TRAP_GAP, CFG.TRAP_MAX = 8, 2, 15
local trapLast, trapAt = {}, -100
CFG.KSL = "/Script/Engine.Default__KismetSystemLibrary"

local function trapLog(key, actor, jump)
    trapAt = now()
    -- The search below is only for the debug line.
    if not log.debugOn then return end
    local root = actor.RootComponent
    local c = root:K2_GetComponentLocation()
    local found = {}
    local ok, err = pcall(function()
        StaticFindObject(CFG.KSL):SphereOverlapActors(actor, c, 2500, { 0, 1, 2, 3, 4, 5, 6 }, StaticFindObject("/Script/Engine.Actor"), { actor }, found)
    end)
    if not ok then log.error("trap: the search failed: %s", tostring(err)) return end
    local kml = StaticFindObject("/Script/Engine.Default__KismetMathLibrary")
    local rows = {}
    for _, e in ipairs(found) do
        pcall(function()
            local a = e.get and e:get() or e
            if not (a and a:IsValid()) then return end
            local cls = a:GetClass():GetFName():ToString()
            if cls:find("^BP_Module") or cls:find("^BP_Attachment") then return end
            local att = a:GetAttachParentActor()
            if att and att:IsValid() and att:GetAddress() == actor:GetAddress() then
                local rp = a.RootComponent
                if not (rp and rp:IsValid() and rp:IsSimulatingPhysics(FName("None"))) and not a:GetClass():GetFName():ToString():find("SkeletalMeshActor", 1, true) then return end
            end
            local l = a:K2_GetActorLocation()
            local rel = kml:InverseTransformLocation(actor:GetTransform(), l)
            local sim = false
            pcall(function() sim = a.RootComponent:IsSimulatingPhysics(FName("None")) end)
            rows[#rows + 1] = { d = math.sqrt(rel.X ^ 2 + rel.Y ^ 2 + rel.Z ^ 2),
                s = string.format("%s %.0f/%.0f/%.0f%s", a:GetClass():GetFName():ToString(), rel.X, rel.Y, rel.Z, sim and " physics" or "") }
        end)
    end
    table.sort(rows, function(x, y) return x.d < y.d end)
    local list = {}
    for i = 1, math.min(CFG.TRAP_MAX, #rows) do list[#list + 1] = rows[i].s end
    log.debug("trap: boat %s jumped %.1f° in one frame (%s steers); %d actors nearby: %s", key, jump,
        M.peerControls(key) and ("player " .. tostring(ownerId(key))) or "me", #rows, table.concat(list, "; "))
end

local function trap()
    for key, actor in pairs(boats) do
        if key:sub(1, 2) == "id" and actor:IsValid() and not M.peerControls(key) then
            local r = actor.RootComponent:K2_GetComponentRotation()
            local p, ro = r.pitch or r.Pitch or 0, r.Roll or 0
            local last = trapLast[key]
            if last then
                local jump = math.max(math.abs(wrap(p - last.p)), math.abs(wrap(ro - last.r)))
                if jump > CFG.TRAP_DEG and now() - trapAt > CFG.TRAP_GAP then trapLog(key, actor, jump) end
            end
        else
            trapLast[key] = nil
        end
    end
end

-- After the tilt limit, so its own levelling is not taken for a jolt.
local function trapStore()
    for key, actor in pairs(boats) do
        if key:sub(1, 2) == "id" and actor:IsValid() then
            local r = actor.RootComponent:K2_GetComponentRotation()
            trapLast[key] = { p = r.pitch or r.Pitch or 0, r = r.Roll or 0 }
        end
    end
end

local function onFrame(fromHook)
    if fromHook then frameHookAt = now() elseif now() - frameHookAt < 0.5 then return end
    local t = now()
    if t == lastFrame then return end
    local dt = t - lastFrame
    lastFrame = t
    -- Crash crumbs (crumb.lua): the hook marked on entry, closed at the end
    -- below; a hard crash in between leaves "bildruta: inne" as the last line.
    M.crumb.frameIn()
    pcall(FC.update)
    local c0 = os.clock()
    if M.measure then pcall(measureFrame, t) end
    local c1 = os.clock()
    if next(catchup) then
        local okC, errC = pcall(runCatchup)
        if not okC then log.error("boat setup error: %s", tostring(errC)) catchup = {} end
    end
    -- A new frame for poseNow: the boats are placed below.
    fr.poseFrame = fr.poseFrame + 1
    own.frameNo = fr.poseFrame
    local named = fr.partNamed
    local ok, err = pcall(followAll)
    if next(hold) then
        local okH, errH = pcall(holdAll)
        if not okH then log.error("boat mooring error: %s", tostring(errH)) hold = {} end
    end
    if M.trap ~= fr.trapWasOn then
        fr.trapWasOn = M.trap
        trapLast = {}
    end
    local ct = os.clock()
    if M.trap then
        local okP, errP = pcall(trap)
        if not okP then log.error("trap error: %s", tostring(errP)) end
    end
    local trapMs = os.clock() - ct
    if next(soft) then
        local okS, errS = pcall(softRelease)
        if not okS then log.error("boat release error: %s", tostring(errS)) soft = {} end
    end
    local cl = os.clock()
    local okT, errT = pcall(limitTilt)
    if not okT then log.error("boat tilt error: %s", tostring(errT)) end
    local tiltMs = os.clock() - cl
    ct = os.clock()
    if M.trap then pcall(trapStore) end
    trapMs = trapMs + os.clock() - ct
    local ca = os.clock()
    local okA, errA = pcall(carryAirborne)
    own.lastPawn.prevT = own.lastPawn.t
    -- The pawn carryAirborne found valid this frame; nil after an error there.
    pcall(own.watchJump, okA and own.framePawn or nil)
    own.framePawn = nil
    if not okA then
        if not carryFailed then log.error("boat air error: %s", tostring(errA)) end
        carryFailed = true
        carry.key, carry.frames, carry.dist = nil, 0, 0
    end
    local airMs = os.clock() - ca
    named["trap"] = (named["trap"] or 0) + trapMs
    named["tilt"] = (named["tilt"] or 0) + tiltMs
    named["air"] = (named["air"] or 0) + airMs
    local parts = partCost
    parts[1] = (parts[1] or 0) + (c1 - c0)
    parts[2] = (parts[2] or 0) + (os.clock() - c1) - trapMs - tiltMs - airMs
    for i, fn in ipairs(frameCallbacks) do
        local cf = os.clock()
        local okF, errF = pcall(fn)
        parts[i + 2] = (parts[i + 2] or 0) + (os.clock() - cf)
        -- Folded per callback (faults.lua): a lasting error was a line every frame.
        if not okF then require("faults").fold("frame:" .. i, "frame error", errF) end
    end
    if not ok then log.error("boat loop error: %s", tostring(err)) end
    -- What this frame sent (pos, carried crates, the boat) out to coopnet
    -- now, not when the next line or the next frame comes (net.lua buffers).
    if net and net.flush then net.flush() end
    local cd = os.clock()
    if dt < 1 then diagnose(t, dt, (cd - c0) * 1000) end
    parts[0] = (parts[0] or 0) + (os.clock() - cd)
    -- Closed whatever dt was: diagnose skips the frame after a hitch, and the
    -- crumb file would blame the frame hook for a crash that came after it.
    M.crumb.count("(frames)")
    M.crumb.frameOut()
end

local looping = false
local function startLoop()
    if looping then return end
    looping = true
    LoopInGameThreadWithDelay(16, function() onFrame(false) end)
end

local hooked = false
function M.arm()
    if hooked then return end
    hooked = true
    local ok, err = pcall(RegisterHook, CFG.FRAME_HOOK, function() onFrame(true) end)
    -- Set up: a debug line; failed: an error line.
    local out = ok and log.debug or log.error
    out("boat: frame hook %s", ok and "ok" or tostring(err))
end

-- Throttle and wheel are lever actors (BP_Module_NonPhysicalSwitch_Base_C) in
-- child actor components of BP_Throttle / BP_Steering. Whoever controls the
-- boat sends their values; the follower sets them, so the levers move along
-- and are already right when the follower takes the helm.
-- (The Surface Runner's wheel is a class of its own.)
CFG.CONTROL_CLASSES = { "BP_Throttle_C", "BP_Steering_C", "BP_SteeringTruck_C" }
local lastControls, lastControlSend = {}, 0

local leverLogged = false
-- Which switches are throttle and wheel levers was worked out anew on every
-- call, five times a second in the game that moves a boat and on every tick
-- with a lever value to apply: per switch its parent, the parent's class name
-- and, for a lever, the module's key. The set changes when a module is built
-- or taken off, so the list is kept until the number of switches changes or a
-- kept lever is no longer valid (asked on every call). A switch taken off and
-- another built between two calls leaves the number the same, a module's key
-- changes once it has its saved id, and an address may be used again: the
-- list is also made anew every LEVERS_KEEP s (5 s, as the scan for boats).
CFG.LEVERS_KEEP = 5
-- The lever is held (native.heldFields): kept up to LEVERS_KEEP s.
local leverEntry = native.heldFields("lever")
own.levers = { list = nil, n = -1, at = -100 }
local function controlLevers()
    local list, seen = {}, {}
    local ok, found = pcall(native.all, "VoyageModuleGenericSwitchActor", 0x10)
    local L, t = own.levers, now()
    if L.list and L.n == #((ok and found) or {}) and t - L.at < CFG.LEVERS_KEEP and t >= L.at then
        local alive = true
        for _, c in ipairs(L.list) do
            if not c.lever then alive = false break end
        end
        if alive then return L.list end
    end
    for _, sw in ipairs((ok and found) or {}) do
        local okL, errL = pcall(function()
            if not sw:IsValid() then return end
            local parent = sw:GetParentActor()
            if not (parent and parent:IsValid()) then return end
            local pcls = parent:GetClass():GetFName():ToString()
            if pcls:find("Throttle") or pcls:find("Steering") then seen[#seen + 1] = pcls end
            for _, cls in ipairs(CFG.CONTROL_CLASSES) do
                if pcls == cls then
                    list[#list + 1] = leverEntry({ key = keyOf(parent), lever = sw })
                    list[#list].boat = own.boatAbove(parent)
                end
            end
        end)
        -- Folded (faults.lua): a lever that fails here is one nobody follows (audit #70).
        if not okL then require("faults").fold("boat-levers", "boat lever error", errL) end
    end
    if not leverLogged and log.debugOn then
        leverLogged = true
        log.debug("boat: %d levers total (%s), %d throttle/wheel", #((ok and found) or {}), table.concat(seen, ", "), #list)
    end
    L.list, L.n, L.at = list, #((ok and found) or {}), t
    return list
end

-- The boat a part hangs on, by its key.
function own.boatAbove(part)
    local ok, key = pcall(function()
        local a = part
        for _ = 1, 6 do
            a = a:GetAttachParentActor()
            if not (a and a:IsValid()) then return nil end
            if M.isBoat(a) then return keyOf(a) end
        end
    end)
    return ok and key or nil
end

-- some: another game moves another boat here, so only the levers of this game's own.
local function sendControls(some)
    if now() - lastControlSend < 0.2 then return end
    lastControlSend = now()
    for _, c in ipairs(controlLevers()) do
        if some and (not c.boat or M.peerControls(c.boat)) then goto next end
        local v = c.lever.Value
        if lastControls[c.key] == nil or math.abs(lastControls[c.key] - v) > 0.001 or now() % 2 < 0.2 then
            lastControls[c.key] = v
            net.send("bctl", c.key, string.format("%.4f", v))
        end
        ::next::
    end
end

local wantControls = {}
local function applyControls()
    if not next(wantControls) then return end
    for _, c in ipairs(controlLevers()) do
        local want = wantControls[c.key]
        -- The levers in this player's own hands (own.steering) are not led by the host, which
        -- hears of them a moment later.
        if want and own.steering and (c.boat == nil or c.boat == own.steering.key) then want = nil end
        if want and math.abs(c.lever.Value - want) > 0.001 then
            local ok, err = pcall(function() c.lever:SetValue(want, false) end)
            if not ok then log.error("boat: lever %s: %s", c.key, tostring(err)) end
        end
    end
    wantControls = {}
end

-- Who moves a boat is (round, slot): a game that takes it raises the round by
-- one. Every game adopts the higher round; with the same round the lower slot
-- wins (two players taking the wheel, or handling mooring lines, within one
-- network delay: with "the other took over" both let go and nobody moved the
-- boat). The rule depends on no order: the round comes with every state (frame
-- path) and with bclaim/bhp (tick path), and those are not handled in the
-- order they were sent. Returns true when `id` is the owner afterwards.
local function adopt(key, id, epoch)
    local curId, curEpoch = ownerId(key), epochOf(key)
    if epoch < curEpoch or (epoch == curEpoch and id > curId) then return false end
    if epoch == curEpoch and id == curId then return true end
    owner[key] = { id = id, epoch = epoch }
    if id == curId then return true end
    own.changed[key], own.said[key] = now(), id == net.HOST and own.hostOn() or nil       -- (own.HR)
    -- This game's gate kept its line from before (gate.lua): a stale pose and
    -- round as pre-roll when it takes the boat again.
    own.quiet[key], own.forced[key], own.gates[key] = 0, nil, nil
    -- What was kept of the stream is the previous owner's: its clock, its
    -- anchors. (This game's hold is dropped by holdAll.)
    local r = remote[key]
    if not (r and r.from == id) then
        remote[key], anchorHeld[key], moduleHeld[key] = nil, nil, nil
    end
    log("boat %s: player %d now steers (round %d, previously %s)", key, id, epoch,
        curId == me() and "me" or ("player " .. tostring(curId)))
    if curId == me() and package.loaded.props then pcall(package.loaded.props.helmGone) end
    return true
end

-- This game becomes the owner, one round up. The caller tells the others: the
-- state it sends next carries the round, a bclaim does where no state follows.
local function take(key)
    owner[key] = { id = me(), epoch = epochOf(key) + 1 }
    own.changed[key], own.said[key] = now(), nil       -- (own.HR)
    lastPlaced[key] = nil       -- where it was followed last: after a short change of mover it was set back there
    own.quiet[key], own.forced[key], own.gates[key] = nil, nil, nil
    -- A take-over is no load (anchorRules): `== true` so nil never turns it back into one.
    LH.hold[key], LH.taken[key] = nil, #M.linesOf(key) > 0
    -- Lever values the previous owner sent are not for a boat this game steers.
    wantControls = {}
end

-- A game that sends as the owner with an older round (it just joined, or its
-- world started over) and is not heard by the real owner's states is told the
-- round, at most once a second: the one answer of this file to one player.
function own.correct(slot, key)
    if ownerId(key) ~= me() then return end
    local k = key .. "/" .. tostring(slot)
    if now() - (own.corrected[k] or -100) < 1 then return end
    own.corrected[k] = now()
    net.sendTo(slot, "bclaim", key, epochOf(key))
end

-- A guest's way out of a round that is not of this world: rounds start over
-- with every world, and a line of the old world's owner handled after the
-- change (kept while this game loaded) leaves a round here that the new world
-- does not reach, every state of the real owner refused as older. The host
-- relays every line, so a host that sends as the owner with a lower round
-- while the owner known here has been silent longer than the host's own
-- take-over waits can only mean the round here is stale: the host is believed.
-- Returns true when the host is the owner afterwards.
function own.hostSays(key, from, epoch)
    if isHost or from ~= net.HOST or ownerId(key) == me() then return false end
    if (own.quiet[key] or 0) <= own.SILENT then return false end
    log("boat %s: player %d is silent and host steers in round %d, round %d here applied to a different world",
        key, ownerId(key), epoch, epochOf(key))
    owner[key] = { id = from, epoch = epoch }
    own.quiet[key], own.forced[key], own.gates[key] = 0, nil, nil
    remote[key], anchorHeld[key], moduleHeld[key] = nil, nil, nil
    return true
end

function M.init(netModule, logFn, localPCFn, nowFn, host)
    net, log, localPC, now, isHost = netModule, log.of(logFn), localPCFn, nowFn, host
    -- init runs again for every session; the listener is registered once.
    if not own.hooked and M.peers then
        own.hooked = true
        M.peers.onLeave(function(slot) M.peerLeft(slot) end)
    end
    startLoop()
end

-- Does another game move this boat? Before anyone has driven, the host's boat
-- is the one that counts.
function M.peerControls(key)
    return ownerId(key) ~= me()
end

-- Is a boat this player took (drove or claimed; not the host's by default)
-- loaded here within r cm of at? For the host's streaming around a far guest
-- (peers.streamTick).
function M.takenNear(slot, at, r)
    for key, o in pairs(owner) do
        local b = o.id == slot and M.find(key)
        if b then
            local ok, l = pcall(function() return b:K2_GetActorLocation() end)
            if ok and l and (l.X - at.X) ^ 2 + (l.Y - at.Y) ^ 2 + (l.Z - at.Z) ^ 2 < r * r then return true end
        end
    end
    return false
end

-- The slot of the player whose game moves this boat (the one who drove or
-- took it last; the host before anyone has), or nil without a key.
function M.controller(key)
    if key == nil then return nil end
    return ownerId(key)
end

-- Only saved boats with a root: the level also holds an empty placeholder
-- barge, and attaching the puppet to it crashed the game.
local function usable(key, b)
    if key:sub(1, 2) ~= "id" or not b:IsValid() then return false end
    local ok, root = pcall(function() return b.RootComponent end)
    return ok and root and root:IsValid()
end

function M.list()
    local out = {}
    for key, b in pairs(boats) do
        if usable(key, b) then out[key] = b end
    end
    return out
end

function M.isBoat(actor)
    local bc = boatClass()
    return bc ~= nil and actor ~= nil and actor:IsValid() and actor:IsA(bc)
end
M.keyOf = keyOf
function M.find(key)
    local b = boats[key]
    if b and usable(key, b) then return b end
end

-- A saved boat by key with only its own validity checked (P25): for a key the
-- tick has just found with M.find (the own sender's deck, 30 a second).
function M.get(key)
    local b = key and boats[key]
    if b and key:sub(1, 2) == "id" and b:IsValid() then return b end
end

-- The boat's pose once per rendered frame (P19), shared by everything placed
-- on it (crates, puppets on UE4SS 3): b, its transform, its rotation, and a
-- stamp that changes whenever the boat moved (SKIP_MOVE / SKIP_ANGLE), so a
-- caller can skip placing what did not move relative to an unmoved boat.
-- Read after the frame hook placed the boats (frame callbacks run after it).
-- fresh: read live, not the pose of the last frame. For one-off placements
-- outside the frame path (props' settle and takeOver on the tick): physics
-- moves a boat this game drives after the frame callbacks, and a crate welded
-- or handed to physics from last frame's pose stayed a frame's travel off.
function M.poseNow(key, fresh)
    local c = fr.poseCache[key]
    local raw = boats[key]
    if not fresh and c and c.frame == fr.poseFrame and c.raw == raw then return c.b, c.tf, c.rot, c.stamp end
    local b = M.find(key)
    if not b then
        fr.poseCache[key] = nil
        return nil
    end
    local tf, rot = b:GetTransform(), b:K2_GetActorRotation()
    local l = tf.Translation
    -- One that the physics takes to its place in this frame (own.drive): where it will be then.
    local d = not fresh and own.drivenAt(key)
    if d then
        l, rot = { X = d.x, Y = d.y, Z = d.z }, Rot(d.pitch, d.yaw, d.roll)
        tf = own.drivenTf(key)
    end
    if not c or c.raw ~= raw then
        c = { stamp = 0 }
        fr.poseCache[key] = c
    end
    local x, y, z = l.X, l.Y, l.Z
    local pitch, yaw, roll = RotP(rot) or 0, rot.Yaw or 0, rot.Roll or 0
    if not c.x or math.abs(c.x - x) >= CFG.SKIP_MOVE or math.abs(c.y - y) >= CFG.SKIP_MOVE or math.abs(c.z - z) >= CFG.SKIP_MOVE
        or math.abs(wrap(c.yaw - yaw)) >= CFG.SKIP_ANGLE or math.abs(wrap(c.pitch - pitch)) >= CFG.SKIP_ANGLE
        or math.abs(wrap(c.roll - roll)) >= CFG.SKIP_ANGLE then
        c.stamp = c.stamp + 1
        c.x, c.y, c.z, c.pitch, c.yaw, c.roll = x, y, z, pitch, yaw, roll
    end
    c.frame, c.raw, c.b, c.tf, c.rot = fr.poseFrame, raw, b, tf, rot
    return b, tf, rot, c.stamp
end
-- The table entry alone, no game call: peers.lua's memo of M.find checks that
-- the boat behind a key is still the same object (another world, a rescan).
function M.raw(key) return boats[key] end

-- For bug reports: each boat's tilt, speed, anchors and who moves it.
function M.describe()
    local out = {}
    for key, b in pairs(boats) do
        if usable(key, b) then
            local r, v = b:K2_GetActorRotation(), b:GetVelocity()
            local okA, anch = pcall(function() return b.AnchorsDropped end)
            out[#out + 1] = string.format("%s tilt %.0f/%.0f degrees (pitch/roll), speed %.0f cm/s, anchor %s, %s%s",
                key, RotP(r) or 0, r.Roll, math.sqrt(v.X ^ 2 + v.Y ^ 2 + v.Z ^ 2), okA and tostring(anch) or "?",
                M.peerControls(key) and ("player " .. tostring(M.controller(key) or "?") .. " steering") or "I steer", #M.linesOf(key) > 0 and string.format(", moored with %d lines", #M.linesOf(key)) or "")
        end
    end
    return #out > 0 and table.concat(out, "; ") or "no boat"
end

-- No hull damage while a line is in and for a while after the last is out: the
-- boat knocked on the quay and lost health easily while moored and at the release
-- (user 2026-11-22). Each game guards its own boat; health is not synced.
-- The owner's health counts and is sent (bhp); the other games take it. Each game
-- had its own: the guest's boat, free in the guest's world until it settled, knocked
-- on the quay on its lines and lost health the host's never did (user 2026-11-22).
-- The guard is only against knocks: a sea mine that blew up at the moored boat
-- did no damage (user 2026-12-13). Hits with a cause that is not ground or a
-- boat (a mine, a creature, a projectile) are noted by the hook and let through.
CFG.GUARD = { AFTER = 30, HEALTH_SEND = 2, PASS_SECONDS = 2 }
local guardUntil, guardHealth, healthSent = {}, {}, {}
local guardPass = {}
-- Causes that are knocks, by class name: the quay, rocks, the sea floor, a boat.
local KNOCK_CAUSES = { "StaticWorldActor", "Landscape", "FastGeo", "StaticMeshActor", "Boat_", "Foliage" }
local hitHooked = false
local HIT_HOOK = "/Script/Voyage.VoyageDestructibleObjectComponent:OnTakeAnyDamageHandler"

-- Pure: is a hit by this cause class a knock the guard should keep off?
function M.isKnock(causeClass)
    if not causeClass or causeClass == "" then return true end
    for _, p in ipairs(KNOCK_CAUSES) do
        if causeClass:find(p, 1, true) then return true end
    end
    return false
end

local function boatKeyAt(addr)
    for key, actor in pairs(boats) do
        if key:sub(1, 2) == "id" and actor:IsValid() and actor:GetAddress() == addr then return key end
    end
end

-- Reads the damaged actor, the amount and the cause's class name, all checked
-- for validity first (an unchecked read of a hit's instigator crashed UE4SS,
-- see npc.lua); keeps no UObject past the call.
local function hookHits()
    if hitHooked then return end
    hitHooked = true
    local ok, err = pcall(RegisterHook, HIT_HOOK, function(_, damaged, damage, _, _, causer)
        pcall(function()
            local a = damaged:get()
            local d = damage:get()
            if not (a and a:IsValid() and d and d > 0) then return end
            local key = boatKeyAt(a:GetAddress())
            if not key then return end
            local cls
            pcall(function()
                local c = causer and causer:get()
                if c and c:IsValid() then cls = c:GetClass():GetFName():ToString() end
            end)
            local knock = M.isKnock(cls)
            if not knock then
                local p = guardPass[key]
                guardPass[key] = { amount = (p and now() - p.t < CFG.GUARD.PASS_SECONDS and p.amount or 0) + d, t = now() }
            end
            log.debug("boat %s: hit %.0f by %s (%s)", key, d, cls or "-", knock and "knock" or "counts")
        end)
    end)
    if ok then log.debug("boat: hit hook ok") else log.error("boat: hit hook %s", tostring(err)) end
end

-- Pure: the health the guard keeps after a drop from keep to h, with pass
-- (or nil) the real damage noted since; returns the new keep and what is left
-- of pass.
function M.guardStep(keep, h, pass)
    if h >= keep then return h, pass end
    local through = math.min(keep - h, pass or 0)
    return keep - through, (pass or 0) - through
end

-- The host's setting "no boat damage at rest" (hostset.lua boatsafe, user
-- 2026-12-14) brings the guard back with the game mooring: while a line is in
-- or an anchor is down, and AFTER s past the last line. With the setting the
-- guard keeps off every hit, real ones too (a mine, a creature, a shot; user
-- 2026-12-14). Only the health is put back; the hull's physics are not touched. Off, the guard is as above:
-- only with the mod's own mooring (M.gameMoors false).
-- Pure: should the guard hold now, and does it start the AFTER time?
function M.guardWanted(setting, lines, anchored, gameMoors)
    if lines > 0 and (setting or not gameMoors) then return true, true end
    if setting and anchored then return true, false end
    return false, false
end

-- Anchor state for the guard, read at most every GUARD.ANCHOR_READ s (a
-- StaticFindObject per anchor module): key -> { down, t }.
CFG.GUARD.ANCHOR_READ = 0.5
local guardAnchor = {}
local function anchoredForGuard(key, actor)
    local c = guardAnchor[key]
    if c and now() - c.t < CFG.GUARD.ANCHOR_READ then return c.down end
    local ok, down = pcall(LH.anyDown, key, actor)
    down = ok and down or false
    guardAnchor[key] = { down = down, t = now() }
    return down
end

local hostsetMod
local function boatSafe()
    if not hostsetMod then
        local ok, m = pcall(require, "hostset")
        if not ok then return false end
        hostsetMod = m
    end
    return hostsetMod.get("boatsafe") == true
end

-- The same setting calms the boat at rest (user 2026-12-14: it rocked a lot
-- at anchor and moored): in the game that moves it, the hull's angular
-- damping is raised while a line is in or an anchor is down, and put back as
-- soon as neither is (no AFTER time: the boat leaves as usual). Nothing else
-- of the physics changes: the hull keeps simulating, the game's lines and
-- anchors hold and pull it as in singleplayer, only its rocking and swinging
-- die down faster. Through the engine's own UFunctions on the primitive
-- (Get/SetAngularDamping), no property is written from Lua.
-- ANGULAR: the damping while calm. 4 was too weak, the boat still rocked
-- (user 2026-12-14, log: set 0 -> 4 once at load). CHECK: how often the value
-- is read back and set again should the game have put its own back; the log
-- says so once per boat. SHOW: how often (s) the debug log gives the largest
-- turn rate seen, to judge the value.
CFG.CALM = { ANGULAR = 20, CHECK = 1, SHOW = 10 }
local calm = {}          -- key -> { b = the hull component, ang = its damping before, t, told, rock, shown }
-- The hull is held (native.heldFields): kept while the boat lies calmed.
local calmEntry = native.heldFields("b")

-- Pure: should this game calm the boat now?
function M.calmWanted(setting, lines, anchored, peerControls)
    return setting and not peerControls and (lines > 0 or anchored) or false
end

local function calmCheck(key, c)
    c.t = now()
    local ok, ang = pcall(function() return c.b:GetAngularDamping() end)
    if ok and type(ang) == "number" and ang < CFG.CALM.ANGULAR - 0.01 then
        pcall(function() c.b:SetAngularDamping(CFG.CALM.ANGULAR) end)
        if not c.told then
            c.told = true
            log.info("boat %s: angular damping was %.2f again, set to %.2f", key, ang, CFG.CALM.ANGULAR)
        end
    end
    if log.debugOn then
        local okV, w = pcall(function() return c.b:GetPhysicsAngularVelocityInDegrees(FName("None")) end)
        if okV and w then
            local r = math.sqrt(w.X ^ 2 + w.Y ^ 2 + w.Z ^ 2)
            if r > (c.rock or 0) then c.rock = r end
        end
        if now() - (c.shown or 0) >= CFG.CALM.SHOW then
            log.debug("boat %s: calm, turning at most %.1f deg/s in %d s", key, c.rock or 0, CFG.CALM.SHOW)
            c.rock, c.shown = 0, now()
        end
    end
end

local function calmHull(key, actor, want)
    local c = calm[key]
    if c and not c.b then c, calm[key] = nil, nil end
    if want and not c then
        local b = body(actor)
        if not b then return end
        local ok, ang = pcall(function() return b:GetAngularDamping() end)
        if not (ok and type(ang) == "number") then return end
        if ang < CFG.CALM.ANGULAR then
            pcall(function() b:SetAngularDamping(CFG.CALM.ANGULAR) end)
        end
        calm[key] = calmEntry({ b = b, ang = ang, t = now(), shown = now() })
        log.info("boat %s: calmed at rest (angular damping %.2f -> %.2f)", key, ang, math.max(ang, CFG.CALM.ANGULAR))
    elseif want and now() - c.t >= CFG.CALM.CHECK then
        calmCheck(key, c)
    elseif c and not want then
        calm[key] = nil
        local b = c.b
        if b and c.ang < CFG.CALM.ANGULAR then pcall(function() b:SetAngularDamping(c.ang) end) end
        log.info("boat %s: calm ended (angular damping %.2f)", key, c.ang)
    end
end

-- The hull's condition set, and told. What is only set nobody hears of: its marks of damage
-- stayed as they were, a mended hull was torn and glowing for another player.
function own.setHealth(d, h)
    d:OverrideHealth(h)
    pcall(function() d:TakeDamage(0, true) end)
end

local function guardHull()
    hookHits()
    local setting = boatSafe()
    for key, actor in pairs(boats) do
        if key:sub(1, 2) == "id" and actor:IsValid() then
            local nLines = #M.linesOf(key)
            local anchored = setting and anchoredForGuard(key, actor)
            local held, after = M.guardWanted(setting, nLines, anchored, M.gameMoors)
            local okC, errC = pcall(calmHull, key, actor, M.calmWanted(setting, nLines, anchored, M.peerControls(key)))
            if not okC then log.error("boat %s: calm: %s", key, tostring(errC)) end
            if after then guardUntil[key] = now() + CFG.GUARD.AFTER end
            local on = held or now() < (guardUntil[key] or 0)
            -- The health component is read only on a tick that uses it: when
            -- the health is due to be sent (every HEALTH_SEND s) or the guard
            -- holds. It was a read and an IsValid per boat on every tick.
            local hs = healthSent[key]
            local sendDue = not M.peerControls(key) and (not hs or now() - hs.t > CFG.GUARD.HEALTH_SEND)
            local d = (on or sendDue) and actor.DestructibleObjectComponent or nil
            if d and not d:IsValid() then d = nil end
            if d and sendDue then
                local h = math.floor(d.Health + 0.5)
                if not hs or hs.h ~= h or now() - hs.t > 10 then
                    net.send("bhp", key, tostring(h), epochOf(key))
                    healthSent[key] = { h = h, t = now() }
                end
            end
            if not on then
                guardHealth[key] = nil
            elseif d then
                local h = d.Health
                local keep = guardHealth[key]
                if not keep then
                    guardHealth[key] = h
                    log.debug("boat %s: protected from damage at rest (health %.0f)", key, h)
                else
                    local p = guardPass[key]
                    if p and now() - p.t > CFG.GUARD.PASS_SECONDS then p, guardPass[key] = nil, nil end
                    -- With the setting no damage at all comes through, a mine's
                    -- neither (user 2026-12-14); the old mooring's guard alone
                    -- keeps only knocks off.
                    if setting and p then p, guardPass[key] = nil, nil end
                    local newKeep, left = M.guardStep(keep, h, p and p.amount)
                    if newKeep < keep then
                        log.info("boat %s: damage %.0f let through while moored (health %.0f)", key, keep - newKeep, newKeep)
                    end
                    if p then p.amount = left end
                    guardHealth[key] = newKeep
                    if h < newKeep then own.setHealth(d, newKeep) end
                end
            end
        end
    end
end

-- The host takes a boat whose owner went away (it left, or its game sends
-- nothing any more: a crash or a new world there is not told to anyone), so
-- one game moves the boat again and the others follow it. Until 0.2.29 nobody
-- did, and every game's boat went its own way.
-- The throttle of this game's boat is whatever was left when this game last
-- drove, and there is no setter: with throttle left, the boat is pinned where
-- it lies (a hold without lines, see updateHold) instead of sailing off with
-- nobody aboard in every game. The state says so (field 22), so the next
-- driver does not set its throttle after this one's.
function own.forcedTake(key, actor, why)
    take(key)
    net.send("bclaim", key, epochOf(key))
    if not (actor and actor:IsValid()) then
        -- Pinned when the boat turns up here (M.tick): found later, it was
        -- moved as any own boat, leftover throttle and all.
        own.forced[key] = "pending"
        log.warn("boat %s: %s, I steer now (boat does not exist here)", key, why)
        return
    end
    own.pin(key, actor, why)
end

-- The throttle levers on this boat put to 0 through the game's own lever
-- (SetValue), as a player pulling them back: the boat stops for real and is
-- saved stopped, instead of held in place by the mod with physics off while
-- the throttle stays (stock-take 2026-12-14). The pin below lets go once the
-- throttle has run down (updateHold). Returns how many levers were set.
function own.zeroThrottle(actor)
    local n = 0
    local addr = actor:GetAddress()
    local ok, found = pcall(native.all, "VoyageModuleGenericSwitchActor", 0x10)
    for _, sw in ipairs((ok and found) or {}) do
        pcall(function()
            if not sw:IsValid() then return end
            local parent = sw:GetParentActor()
            if not (parent and parent:IsValid()) or parent:GetClass():GetFName():ToString() ~= "BP_Throttle_C" then return end
            -- The module sits on this boat: its attach chain reaches the boat.
            local a, depth = parent, 0
            while a and a:IsValid() and depth < 6 and a:GetAddress() ~= addr do
                a, depth = a:GetAttachParentActor(), depth + 1
            end
            if not (a and a:IsValid() and a:GetAddress() == addr) then return end
            if math.abs(sw.Value) > 0.001 then
                sw:SetValue(0, false)
                n = n + 1
            end
        end)
    end
    return n
end

-- The second half of forcedTake, with the boat at hand: at once, or on the
-- first tick that has the actor.
function own.pin(key, actor, why)
    own.forced[key] = true
    -- Taken while the boat was not here (pending): the mooring state counts
    -- from when it turned up, with the boat at hand.
    local lined = #M.linesOf(key) > 0
    LH.taken[key] = lined
    local thr = control(actor, "GetThrottleActual")
    if not lined and math.abs(thr) > CFG.CLAIM_THROTTLE then
        local okZ, n = pcall(own.zeroThrottle, actor)
        if okZ and n > 0 then log("boat %s: throttle left by the owner put to 0 on %d lever(s)", key, n) end
    end
    if lined and not M.gameMoors then
        if not hold[key] then startHold(key, actor, true) end
    elseif not lined and math.abs(thr) > CFG.CLAIM_THROTTLE and not M.native then
        local h = hold[key] or startHold(key, actor, true)
        h.forced = true
    else
        setHullPhysics(key, actor, true)
        inheritMotion(key, actor)
        restartRaisedAnchors(key)
    end
    sendState(key, actor, false, true)
    log("boat %s: %s, I steer now (throttle %.3f here%s)", key, why, thr,
        (hold[key] and hold[key].forced) and ", the boat is held in place until someone drives" or "")
end

-- A player left (peers.lua, before its puppet goes). Its slot may be given to
-- the next player to join: nothing kept of its stream may pass for the new
-- one's. Its boats go to the host; the guests hear that from the host (a
-- higher round) and keep the owner they know until then.
function M.peerLeft(slot)
    for key, r in pairs(remote) do
        if r.from == slot then
            remote[key], anchorHeld[key], moduleHeld[key] = nil, nil, nil
        end
    end
    for k in pairs(own.corrected) do
        if k:match("/(%d+)$") == tostring(slot) then own.corrected[k] = nil end
    end
    if not isHost then return end
    for key, h in pairs(own.helm) do        -- at the wheel of a boat this game runs
        if h.slot == slot then
            own.helm[key] = nil
            if boats[key] and not M.peerControls(key) then own.helmLost(key, boats[key], slot) end
        end
    end
    for key, o in pairs(owner) do
        if o.id == slot then
            local actor = boats[key]
            local ok, err = pcall(own.forcedTake, key, actor, string.format("player %d left", slot))
            if not ok then log.error("boat %s: takeover: %s", key, tostring(err)) end
        end
    end
end

-- The boat engines' sound inputs, every ENGINE_EVERY s with the debug log on
-- (user 2026-12-17: the host's 20 % throttle sounded louder at a guest than
-- 100 %). Read live at the host while the guest steered: lever, engine and
-- the sound's Throttle input all 0.198, so the host's game hears it right;
-- the guest's game could not be read from here. The sound (MTS_Sys_Engine_Boat_*)
-- has two inputs, Throttle and EnginePartAmount; per engine: its throttle,
-- both inputs, playing, the sounds playing on that module (a second one would
-- add up) and its cylinders.
CFG.ENGINE_EVERY = 10
own.engineAt = -100
function own.engineDiag()
    if not log.debugOn or now() - own.engineAt < CFG.ENGINE_EVERY then return end
    own.engineAt = now()
    local ok, comps = pcall(native.all, "VoyageModuleEngineComponent", 0x10)
    local rows = {}
    local audioCls = StaticFindObject("/Script/Engine.AudioComponent")
    for _, c in ipairs((ok and comps) or {}) do
        pcall(function()
            if not c:IsValid() or c:GetFullName():find("Default__", 1, true) then return end
            local o = c:GetOwner()
            if not (o and o:IsValid()) then return end
            local thr, parts = "-", "-"
            local snd = c.EngineAudio
            local playing = snd and snd:IsValid() and snd:IsPlaying()
            if snd and snd:IsValid() then
                snd.InstanceParameters:ForEach(function(_, e)
                    local x = e:get()
                    local n = x.ParamName:ToString()
                    if n == "Throttle" then thr = string.format("%.3f", x.FloatParam)
                    elseif n == "EnginePartAmount" then parts = tostring(x.IntParam) .. "/" .. string.format("%.1f", x.FloatParam) end
                end)
            end
            local sounds = 0
            for _, e in ipairs(o:K2_GetComponentsByClass(audioCls) or {}) do
                local ac = e
                pcall(function() ac = e:get() end)
                if ac:IsValid() and ac:IsPlaying() then sounds = sounds + 1 end
            end
            local cyl = "-"
            pcall(function() cyl = tostring(o.ValidCylinders:GetArrayNum()) end)
            rows[#rows + 1] = string.format("%s: throttle %.3f, sound throttle %s parts %s, playing %s, sounds playing %d, cylinders %s",
                o:GetFName():ToString():gsub("^.*LevelInstance", ""), c.Throttle, thr, parts, tostring(playing), sounds, cyl)
        end)
    end
    if #rows > 0 then log.debug("boat engines: %s", table.concat(rows, "; ")) end
end

-- The game drops a boat's anchors when no player's character is within 40 m of
-- it (bKillSwitch, MaxPlayerPawnDistance). In a game whose player is elsewhere
-- they fell again after every lift while another sailed it, and a boat taken
-- over had them down with metres of cable out (found and written by AgentKush,
-- upstream pull request 32). Off while another game moves the boat; its mover
-- keeps the rule, but the others' figures are nobody to it: while one of them is that near
-- the boat is not left (its mover may be ashore, or 200 m off in a gyro).
function own.friendNear(key)
    local was = lastSent[key]
    return was ~= nil and M.peers ~= nil and M.peers.nearest2 ~= nil
        and own.tiers.near(M.peers.nearest2(was.l.X, was.l.Y, was.l.Z))
end
M.killSwitch = {}           -- key -> true while this game's is off
function M.dropWhenLeft(key, actor, follows)
    local off = follows or own.friendNear(key)
    if off and actor.bKillSwitch then
        actor.bKillSwitch = false
        M.killSwitch[key] = true
    elseif not off and M.killSwitch[key] then
        actor.bKillSwitch = true
        M.killSwitch[key] = nil
    end
end

function M.tick()
    scan()
    pcall(orderTicks)
    pcall(own.engineDiag)
    local okG, errG = pcall(guardHull)
    if not okG then log.error("boat damage protection: %s", tostring(errG)) end
    -- A boat this game moves, not held at the quay: gravity on (M.ensureGravity).
    for key, actor in pairs(boats) do
        if key:sub(1, 2) == "id" and not hold[key] and not M.peerControls(key)
            and now() - (gravityAt[key] or -100) >= CFG.GRAVITY_CHECK and actor:IsValid() then
            gravityAt[key] = now()
            M.ensureGravity(key, actor, "found in the check", true)
        end
    end
    local anyPeer, anyOwn = false, false
    -- Only saved boats count; the level also holds an empty placeholder barge.
    for key in pairs(boats) do
        if key:sub(1, 2) == "id" then
            local follows = M.peerControls(key) == true
            if follows then anyPeer = true else anyOwn = true end
            pcall(M.dropWhenLeft, key, boats[key], follows)
        end
    end
    -- Lever values are sent only by a game that moves a saved boat: a guest
    -- whose boat had not streamed in yet sent its own, and through the host
    -- they would reach every other guest.
    -- Errors folded (faults.lua): thrown away, the levers stood still for the
    -- others with nothing in the log (audit #70).
    do
        local okC, errC = true, nil
        if anyPeer then okC, errC = pcall(applyControls) end
        if anyOwn then
            if own.wantHelm then
                local okW, errW = pcall(own.applyHelm)
                if not okW then okC, errC = okW, errW end
            end
            local okS, errS = pcall(sendControls, anyPeer)
            if not okS then okC, errC = okS, errS end
        else
            own.wantHelm = nil      -- its boat is another game's by now
        end
        if not okC then require("faults").fold("boat-lever", "boat lever error", errC) end
    end
    -- Seconds of this game's own time: after a hitch here the owner's states
    -- are still waiting to be read, and it has not been silent.
    local tickDt = math.min(0.1, math.max(0, now() - (own.tickAt or now())))
    own.tickAt = now()
    local myKey, myBoat = drivenKey()
    -- One at the wheel (user 2026-11-21): stepping in while another player
    -- drives steps straight out again. remote holds only the owner's states,
    -- so of two who sit down at once the one who lost the boat (adopt) is the
    -- one who steps out.
    if myKey then
        local who = own.atWheel(myKey)
        if who then
            local ok = pcall(function() myBoat:OnExitVehicle() end)
            log("boat %s: player %s is already driving, getting out (%s)", myKey, tostring(who), ok and "ok" or "error")
            -- Said on screen too: got out without a word, the player took it
            -- for steering not being blocked (user 2026-12-17).
            pcall(function() require("notice").steers(require("lobby").nameOf(who) or ("Player " .. tostring(who))) end)
            myKey, myBoat = nil, nil
        end
    end
    -- The host's game runs the boat this player is at the wheel of: it is told of the
    -- levers, and the boat is followed here like any other the host moves.
    if own.helmTick(myKey, myBoat) then
        if not boats[myKey] then boats[myKey] = myBoat end
        myKey, myBoat = nil, nil
    end
    tickMyKey = myKey
    if myKey and not boats[myKey] then boats[myKey] = myBoat end
    for key, actor in pairs(boats) do
        if actor:IsValid() then
            if isHost then own.runsTick(key, actor) end
            if key == myKey then
                if not iOwn(key) then
                    -- A moored boat stays held (hull physics off) when someone takes the wheel.
                    if not hold[key] then
                        setHullPhysics(key, actor, true)
                        inheritMotion(key, actor)
                        -- Left without physics the raised anchors stood still in the world
                        -- and their cables swung the boat in ever faster circles until the
                        -- game hung (taking over after the other released the lines, 2026-11-21).
                        local n = restartRaisedAnchors(key)
                        if n > 0 then log.debug("boat %s: taken over, %d raised anchors at rest under the winch", key, n) end
                    end
                    log("boat %s: I drive, I steer (throttle %.3f rudder %.3f)", key,
                        control(actor, "GetThrottleActual"), control(actor, "GetSteeringActual"))
                    -- remote[key] is the previous owner's last state. Not after one
                    -- that only took the boat from an owner that went away: its
                    -- throttle is what it had left, not what drove the boat.
                    local r = remote[key]
                    if owner[key] and owner[key].id ~= me() and r and r.throttle and not r.forced then
                        catchup[key] = { throttle = r.throttle, steer = r.steer or 0, untilT = now() + CFG.CATCHUP_SECONDS,
                            path = actor:GetFullName():match("%S+%s+(%S+)") }
                        log.debug("boat %s: setting the previous driver's throttle %.3f rudder %.3f", key, r.throttle, r.steer or 0)
                    end
                    -- Looked up again by path: a UObject kept to a later tick has crashed UE4SS.
                    -- Only for the debug line, so only with debug output on.
                    if log.debugOn then
                        local path = actor:GetFullName():match("%S+%s+(%S+)")
                        ExecuteInGameThreadWithDelay(1500, function()
                            pcall(function()
                                local a = StaticFindObject(path)
                                if a and a:IsValid() then
                                    log.debug("boat %s: 1.5 s after takeover throttle %.3f rudder %.3f, speed %.0f cm/s", key,
                                        control(a, "GetThrottleActual"), control(a, "GetSteeringActual"), hullSpeed(a))
                                end
                            end)
                        end)
                    end
                end
                setOwnMovement(key, actor, true)
                -- The state sent below carries the new round: that is the claim.
                local took = not iOwn(key)
                if took then take(key) end
                own.forced[key] = nil
                if usable(key, actor) then
                    local okH, errH = pcall(updateHold, key, actor, true)
                    if not okH then require("faults").fold("boat-hold", "boat mooring error", errH) end
                end
                sendState(key, actor, true, took)
            elseif own.forced[key] == "pending" and not M.peerControls(key) and usable(key, actor)
                and own.atOrigin((body(actor) or actor.RootComponent):K2_GetComponentLocation()) then
                -- Its level is still streaming in (own.jumped): pinned now, the origin would
                -- go out with the take-over, or be the place it is held at. The others know
                -- of the take-over already (bclaim).
            elseif not M.peerControls(key) then
                -- Taken from an owner that went away while the boat was not
                -- loaded here: pinned now, before the first state goes out.
                if own.forced[key] == "pending" and usable(key, actor) then
                    local okP, errP = pcall(own.pin, key, actor, "the boat is here now")
                    if not okP then log.error("boat %s: takeover: %s", key, tostring(errP)) end
                    -- Not tried again each tick should it fail half-way.
                    if own.forced[key] == "pending" then own.forced[key] = true end
                end
                if not (hold[key] and hold[key].x) then setHullPhysics(key, actor, true) end
                if usable(key, actor) then
                    local okH, errH = pcall(updateHold, key, actor, own.helmNow(key) ~= nil)
                    if not okH then log.error("boat mooring error: %s", tostring(errH)) end
                end
                sendState(key, actor, false)
            else
                if remote[key] and now() - remote[key].t > 1.0 then
                    log("boat %s: no updates, releasing", key)
                    -- Off in follow (held there): follow, which turns it on again, runs no longer.
                    if not remote[key].held then setHullPhysics(key, actor, true, nil, true) end
                    remote[key] = nil
                end
                -- The owner's game went silent without leaving the session: after
                -- OWNER_SILENT seconds (longer than a hitch) the host takes the boat.
                -- Should the owner come back, it adopts the host's higher round.
                -- Counted in every game: a guest uses it to tell a stale owner
                -- from a live one (own.hostSays); only the host takes the boat.
                if usable(key, actor) then
                    local quiet = (own.quiet[key] or 0) + tickDt
                    own.quiet[key] = quiet
                    if isHost and quiet > own.SILENT then
                        local okT, errT = pcall(own.forcedTake, key, actor, string.format("player %d is silent", ownerId(key)))
                        if not okT then log.error("boat %s: takeover: %s", key, tostring(errT)) end
                    elseif isHost then
                        local okB, errB = pcall(own.runs[key] and own.takeToRun or own.handBack, key, actor, tickDt)
                        if not okB then log.error("boat %s: taking back: %s", key, tostring(errB)) end
                    end
                end
            end
        end
    end
end

-- Taking the boat without driving it (power.lua, on handling a mooring line):
-- this game's boat moves itself and the others follow. Not while another
-- player is driving, and not with throttle left in this game's boat (the
-- throttle stays from when this game last drove, and the boat would sail off).
-- Two players handling lines at once both take it in the same round; the
-- lower slot keeps it and the other follows again (adopt).
-- Only a boat within CLAIM_REACH of this game's player: whoever handles a
-- line stands at one end of it, a mooring line is at most 21 m (power.lua,
-- MOOR_MAX_SPAN) and the hull reaches 25 m from its origin, 6 m to spare.
-- A guest 2.3 km away took the parked boat for a line its game had only
-- unloaded (2026-12-16, 23:23). Unknown places (no player yet) decide nothing.
CFG.CLAIM_REACH = 5200
function own.playerFrom(actor)
    local ok, d = pcall(function()
        local pawn = localPC().Pawn
        if not (pawn and pawn:IsValid()) then return nil end
        local p, b = pawn:K2_GetActorLocation(), actor:K2_GetActorLocation()
        return math.sqrt((p.X - b.X) ^ 2 + (p.Y - b.Y) ^ 2 + (p.Z - b.Z) ^ 2)
    end)
    return ok and d or nil
end
function own.claimFar(actor)
    local d = own.playerFrom(actor)
    if d and d > CFG.CLAIM_REACH then return d end
end

-- Why this game may not take the boat now, or nil.
function own.cannotTake(actor, r)
    local far = own.claimFar(actor)
    if far then return string.format("but the boat is %.0f m from me", far / 100) end
    if r and r.driving and now() - r.t < 1.0 then return string.format("player %s is driving", tostring(r.from)) end
    local thr = control(actor, "GetThrottleActual")
    if math.abs(thr) > CFG.CLAIM_THROTTLE then return string.format("throttle %.3f remains here", thr) end
    return nil
end

function M.claim(why)
    for key, actor in pairs(boats) do
        -- (The host's game runs it: that holds it by the lines of all.)
        if key:sub(1, 2) == "id" and actor:IsValid() and M.peerControls(key) and not own.hostRunsIt(key) then
            local not_ = own.cannotTake(actor, remote[key])
            if not_ then
                log("boat %s: %s, %s, not taking over", key, why, not_)
            else
                own.takeNow(key, actor, why)
            end
        end
    end
end

-- The host takes the boat back from a guest that has had it HAND_BACK s
-- without being at the helm (user 2026-12-18): a guest who handled the
-- mooring lines took the boat (M.claim, so the line pulls the boat in the
-- game of the one who set it) and kept it for good, and the host's machines
-- on board then dropped their output frozen at the outlet (drops.lua, a boat
-- this game does not move). 30 s: a guest moving lines did them 3 to 12 s
-- apart (04:06:11 to 04:06:32), and a line he handles after that takes the
-- boat again. Not while the boat sails with throttle (the levers follow the
-- owner's, so the host's throttle is the guest's): a guest who left the
-- helm with the boat under way keeps it.
CFG.HAND_BACK = 30
own.idle = {}               -- key -> { epoch, s }: owner's round and seconds not at the helm
function own.handBack(key, actor, dt)
    local r = remote[key]
    if not (r and now() - r.t < 1.0) or r.driving then own.idle[key] = nil return end
    local i = own.idle[key]
    if not (i and i.epoch == epochOf(key)) then
        i = { epoch = epochOf(key), s = 0 }
        own.idle[key] = i
    end
    i.s = i.s + dt
    if i.s < CFG.HAND_BACK then return end
    i.s = 0
    if own.cannotTake(actor, r) then return end
    own.idle[key] = nil
    own.takeNow(key, actor, string.format("player %s has not been at the helm for %d s", tostring(r.from), CFG.HAND_BACK))
end

function own.takeNow(key, actor, why)
    take(key)
    -- Moored a moment ago (the line list is from before this change): hold it
    -- here at once, hull physics staying off. Turned on and off again a second
    -- later, it shook against the quay at each handover; and pulling the last
    -- line, no hold here meant no release, the anchors stayed fastened from an
    -- earlier hold and flew off with the boat (2026-11-22). Let go, the hold
    -- releases it the usual way.
    if #M.linesOf(key) > 0 and not M.gameMoors then
        if not hold[key] then startHold(key, actor, true) end
    else
        setHullPhysics(key, actor, true)
        inheritMotion(key, actor)
        restartRaisedAnchors(key)
    end
    net.send("bclaim", key, epochOf(key))
    sendState(key, actor, false, true)
    log("boat %s: %s, I steer now", key, why)
end

-- The host's game runs the boat, whoever steers (host setting "hostboat", on by default).
-- Without it the boat is run by the game of whoever is at the wheel, and with every change of
-- driver its place, its speed and what counts on deck move from one game to another.
-- A friend at the wheel has the levers in their own hands at once; the host's game is told
-- where they stand ("helm": key, number, "1", lever=value,...), moves its own levers there
-- and the boat with them, and the friend sees the boat as the host has it, a moment later.
-- Only while the host is near the boat (NEAR cm, until FAR): farther off its game has not
-- got the rocks and quays there, and the driver's game runs the boat as without the setting.
-- The state says which of the two it is (field 24) and who is at the wheel (23).
--   EVERY: the levers are told again after that long without a change. HELM: a friend not
--   heard for so long is not at the wheel. GONE: and after this long the throttle goes to
--   0, nobody has it in hand. WAIT: a friend at the wheel takes the boat over when the host
--   has been silent so long. SETTLE: a boat that has just changed hands is left alone.
own.HR = { NEAR = 15000, FAR = 22000, EVERY = 0.25, HELM = 1, GONE = 4, WAIT = 3, SETTLE = 2 }
own.runs = {}               -- host: key -> true while it runs the boat
own.helm = {}               -- host: key -> { slot, n, t }: the friend at the wheel
own.said = {}               -- guest: key -> true while the host says that it runs the boat
own.changed = {}            -- key -> when the boat last changed hands
own.steering = nil          -- guest: { key, s, at }: at the wheel of a boat the host runs
own.helmNo = 0
function own.nextHelm() own.helmNo = own.helmNo + 1 return own.helmNo end
function own.hostOn()
    local ok, on = pcall(function() return require("hostset").get("hostboat") end)
    return ok and on == true
end

-- Host: does it run this boat now?
function own.runsTick(key, actor)
    local runs = false
    if usable(key, actor) and own.hostOn() then
        local d = own.playerFrom(actor)
        -- No body for a moment (getting into something): as it was.
        if d then runs = d <= (own.runs[key] and own.HR.FAR or own.HR.NEAR) else runs = own.runs[key] == true end
    end
    if runs ~= (own.runs[key] == true) then
        own.runs[key] = runs or nil
        log("boat %s: %s", key, runs and "my game runs it, whoever steers" or "whoever steers runs it (I am too far away, or the setting is off)")
    end
    local h = own.helm[key]
    if h and (now() - h.t > own.HR.GONE or M.peerControls(key)) then
        own.helm[key] = nil
        if not M.peerControls(key) then own.helmLost(key, actor, h.slot) end
    end
end
-- Nobody has the throttle in hand any more: back to 0, as with an owner that is gone.
function own.helmLost(key, actor, slot)
    own.wantHelm = nil
    local ok, n = pcall(own.zeroThrottle, actor)
    log("boat %s: player %s at the wheel is gone, throttle put to 0 on %s lever(s)", key, tostring(slot), ok and tostring(n) or "?")
end
function own.helmNow(key)
    local h = own.helm[key]
    if h and now() - h.t < own.HR.HELM then return h end
end
-- Host: the boat is a guest's and this game is to run it.
function own.takeToRun(key, actor)
    local r = remote[key]
    if not (r and now() - r.t < 0.5) or now() - (own.changed[key] or -100) < own.HR.SETTLE then return end
    if r.driving then own.helm[key] = { slot = r.driver or r.from, n = 0, t = now() } end
    own.takeNow(key, actor, "the host's game runs the boat")
end

-- Guest: the host runs this boat (and has not fallen silent).
function own.hostRunsIt(key)
    return not isHost and own.said[key] == true and ownerId(key) == net.HOST and (own.quiet[key] or 0) < own.HR.WAIT
end
-- Another player at the wheel of the boat this one has just sat down in, or nil.
function own.atWheel(key)
    if not M.peerControls(key) then
        local h = own.helmNow(key)
        return h and tickMyKey ~= key and h.slot or nil
    end
    local r = remote[key]
    if not (r and r.driving and now() - r.t < 1.0) then return nil end
    local who = r.driver or r.from
    if who ~= me() then return who end
end
-- Guest, every tick: at the wheel (key) of a boat the host runs? Then the host is told.
function own.helmTick(key, actor)
    local S = own.steering
    if not (key and own.hostRunsIt(key)) then
        if S then
            own.steering = nil
            net.send("helm", S.key, own.nextHelm(), "0")
            log("boat %s: no longer at the wheel%s", S.key, key and ", the host does not run it any more" or "")
        end
        return false
    end
    if not S or S.key ~= key then
        S = { key = key, at = -100 }
        own.steering, catchup[key] = S, nil
        log("boat %s: I steer, the host's game runs it", key)
    end
    local t = {}
    for _, c in ipairs(controlLevers()) do
        if c.boat == nil or c.boat == key then t[#t + 1] = c.key .. "=" .. string.format("%.3f", c.lever.Value) end
    end
    local s = table.concat(t, ",")
    if s ~= S.s or now() - S.at >= own.HR.EVERY then
        S.s, S.at = s, now()
        net.send("helm", key, own.nextHelm(), "1", s)
    end
    return true
end
-- Host: what a friend at the wheel says.
function own.helmSays(from, key, n, what, levers)
    local actor = key and boats[key]
    if not (isHost and n and actor and actor:IsValid()) or M.peerControls(key) then return end
    local h = own.helm[key]
    local mine = h and h.slot == from
    if mine and n <= h.n then return end
    if what == "free" then
        if mine then h.n = n log("boat %s: player %d frees it: %s", key, from, own.unstick(key, actor)) end
        return
    end
    if what == "0" then
        if mine then own.helm[key] = nil end
        return
    end
    -- One at the wheel: this player, or the friend who was there first (they get out
    -- when the state says who has it, own.atWheel).
    if tickMyKey == key or (not mine and own.helmNow(key)) then return end
    if not mine then log("boat %s: player %d steers, my game runs it", key, from) end
    own.helm[key], own.forced[key] = { slot = from, n = n, t = now() }, nil
    own.wantHelm = own.wantHelm or {}
    for k, v in (levers or ""):gmatch("([^,]+)=(%-?[%d%.]+)") do own.wantHelm[k] = tonumber(v) end
end
function own.applyHelm()
    local want = own.wantHelm
    own.wantHelm = nil
    for _, c in ipairs(controlLevers()) do
        local v = want[c.key]
        if v and math.abs(c.lever.Value - v) > 0.001 then c.lever:SetValue(v, false) end
    end
end

-- An anchor worked by hand in a game that does not move the boat (at the wheel, the button
-- or the winch itself): followed, it went back to how the other game has it, and nobody but
-- the one who moved the boat could work them. h: what is kept of the followed anchor; it
-- was as the other game has it (h.agreed) and is not any more, and a player of this game is
-- there: the other game is told and does it, and the anchor here is left alone meanwhile.
own.HAND = { NEAR = 3500, WAIT = 4 }
function own.anchorSays(part)
    local m = part.module and StaticFindObject(part.module)
    local ok, down = pcall(function() return m.VoyageAnchor.AnchorDropped end)
    if ok and type(down) == "boolean" then return down end
end
function own.anchorByHand(key, actor, name, h, is, want)
    if h.told and now() - h.told < own.HAND.WAIT and is ~= want then return true end
    if is == nil or is == want then h.agreed = is ~= nil or nil return false end
    if not h.agreed then return false end
    h.agreed = nil
    local d = own.playerFrom(actor)
    if not d or d > own.HAND.NEAR then return false end
    h.told = now()
    -- One anchor dropped at its winch and the boat says "dropped" too: told as the boat's,
    -- the other game dropped them all. The boat's own is all of them.
    if name ~= "*" or own.anchorsAll(key, actor, is) then net.send("banch", key, name, is and 1 or 0) end
    return true
end
function own.anchorsAll(key, actor, is)
    for _, part in ipairs(own.anchorList(key, actor)) do
        if part.module and own.anchorSays(part) == not is then return false end
    end
    return true
end
function own.anchorAsked(from, key, name, down)
    local actor = key and boats[key]
    if not (actor and actor:IsValid()) or M.peerControls(key) or not usable(key, actor) then return end
    own.modCache[key] = nil
    if name == "*" then
        if actor.AnchorsDropped ~= down then
            log("boat %s: player %d has the anchors %s", key, from, down and "dropped" or "lifted")
            if down then actor:DropAnchors() else actor:LiftAnchors() end
        end
        return
    end
    for _, part in ipairs(own.anchorList(key, actor)) do
        if part.module and part.module:match("[^%.]+$") == name and own.anchorSays(part) ~= down then
            log("boat %s: player %d has anchor %s %s", key, from, name:match("Anchor[%w_]*") or name, down and "dropped" or "lifted")
            local comp = StaticFindObject(part.module).VoyageAnchor
            if down then comp:DropAnchor() else comp:LiftAnchor() end
        end
    end
end

-- Every kind here goes to every player (net.send), so a guest also gets what
-- another guest sent: msg.from says whose it is, and only the boat's owner is
-- listened to.
function M.handle(msg)
    local kind = msg[1]
    if kind ~= "boat" and kind ~= "bctl" and kind ~= "bhp" and kind ~= "bclaim" and kind ~= "helm" and kind ~= "banch" then return false end
    local from = msg.from
    if not from then return true end
    if kind == "helm" then own.helmSays(from, msg[3], tonumber(msg[4]), msg[5], msg[6]) return true end
    if kind == "banch" then own.anchorAsked(from, msg[3], msg[4], msg[5] == "1") return true end
    if kind == "bctl" then
        -- Only from a player that moves a saved boat, as far as this game knows
        -- (the lever's key is not the boat's): a stale value is sent again
        -- within two seconds, a wrong one moved the levers.
        local moves = false
        for key in pairs(boats) do
            if key:sub(1, 2) == "id" and ownerId(key) == from then moves = true break end
        end
        if not moves then
            for _, o in pairs(owner) do
                if o.id == from then moves = true break end
            end
        end
        if moves then wantControls[msg[3]] = tonumber(msg[4]) end
        return true
    end
    if kind == "bhp" then
        -- 5: the sender's round. Handled on the tick, after states that came
        -- later: health from a game that has lost the boat since is dropped.
        local key, h, e = msg[3], tonumber(msg[4]), tonumber(msg[5])
        if key and e and not adopt(key, from, e) then own.hostSays(key, from, e) end
        local actor = boats[key]
        if h and actor and actor:IsValid() and M.peerControls(key) and from == ownerId(key) and (not e or e == epochOf(key)) then
            pcall(function()
                local d = actor.DestructibleObjectComponent
                if math.abs(d.Health - h) >= 1 then
                    own.setHealth(d, h)
                    if guardHealth[key] then guardHealth[key] = h end
                end
            end)
        end
        return true
    end
    if kind == "bclaim" then
        -- 4: the round the sender owns the boat in. Often handled after the
        -- sender's first state (tick against frame path): then it changes nothing.
        local key, e = msg[3], tonumber(msg[4])
        if key and e and not adopt(key, from, e) and not own.hostSays(key, from, e) then own.correct(from, key) end
        return true
    end
    local key = msg[3]
    local n = {}
    for i = 4, 13 do n[i] = tonumber(msg[i]) end
    if not (key and n[4] and n[5] and n[6] and n[8]) then return true end
    -- Only the owner's states count; the round in the state can make its
    -- sender the owner (taking the wheel sends nothing else).
    local round = tonumber(msg[21]) or 0
    if not adopt(key, from, round) and not own.hostSays(key, from, round) then
        own.correct(from, key)
        return true
    end
    own.quiet[key] = 0
    if from == net.HOST then own.said[key] = msg[24] == "1" or nil end       -- (own.HR)
    -- One stream per sender: after another owner what was kept is not continued.
    local prev = remote[key]
    if prev and prev.from ~= from then prev = nil end
    -- A guest whose world has just settled is handed the states kept meanwhile
    -- through the tick, among the live ones of the frame path: an old one put
    -- the boat back where it was. Told by the line's number, not its stamp: a
    -- stamp that stepped back held the boat still at full speed.
    if not RT.newer(prev, msg) then return true end
    local st = tonumber(msg[16]) or now()
    if not boats[key] then
        if not prev then log.debug("boat %s from player %d, does not exist here yet", key, from) end
        pcall(function() require("resync").boatMissing(key, n[4], n[5], n[6]) end)
    end
    RT.heard(from, st, msg.at or now())
    local buf = (prev and prev.buf) or {}
    RT.keep(buf, { st = st, x = n[4], y = n[5], z = n[6], pitch = n[7] or 0, yaw = n[8], roll = n[9] or 0 }, 30)
    remote[key] = {
        from = from, seq = msg.seq, run = msg.run, st = st, t = now(), buf = buf, throttle = tonumber(msg[17]), steer = tonumber(msg[18]),
        v = (n[10] and n[11] and n[12]) and { X = n[10], Y = n[11], Z = n[12], W = n[13] or 0 } or nil,
        anchors = msg[14] == "1", driving = msg[15] == "1", driver = msg[15] == "1" and tonumber(msg[23]) or nil,
        -- Kept across messages: reset with each one, the follower lifted the
        -- anchors 20 times a second (2026-11-18).
        held = msg[19] == "1",
        anchorMods = msg[20] or "",
        forced = msg[22] == "1",
        anchorsSeen = prev and prev.anchorsSeen, anchorsAt = prev and prev.anchorsAt, anchorsLogged = prev and prev.anchorsLogged,
    }
    return true
end

-- A new world in the same game run (host reload, guest following). Defined
-- last so every per-world table above is in scope: the anchors of the old
-- world were kept after a reload, and the host's boat tick took 140 ms
-- from then on (2026-11-21).
function M.reset()
    own.defaults, FC.course, own.driven, own.coms = {}, {}, {}, {}
    lastPlaced, tickMyKey = {}, nil
    fr.poseCache = {}
    fr.under.addr, fr.under.boat, fr.under.key = nil, false, nil
    -- What is kept by an object's address or as the object itself is of the
    -- old world: the own pawn, the levers, the anchors' checks.
    own.pawn, own.framePawn, own.lastPawn.l = { addr = nil, at = -100 }, nil, nil
    own.levers = { list = nil, n = -1, at = -100 }
    own.anchorsAt, own.anchorsHot, own.gravityFull, own.strength = {}, {}, {}, {}
    movementOff, catchup, orderedBoats, hold, rest, hulls = {}, {}, {}, {}, {}, {}
    boats, lastScan, remote, owner, described, lastPawnClass, bodies, bodySearch, lastSent = native.heldMap(), -100, {}, {}, {}, nil, native.heldMap(), {}, {}
    own.forced, own.quiet, own.corrected, own.tickAt, own.idle = {}, {}, {}, nil, {}
    own.gates, own.modCache, own.seenAt, own.settling, own.grid = {}, {}, {}, {}, {}
    anchorParts, soft, throttleLow, anchorLiftAt, lastSet, trapLast, restartAnchors = {}, {}, {}, {}, {}, {}, {}
    LH.first, LH.hold, LH.taken = {}, {}, {}
    own.runs, own.helm, own.said, own.changed, own.steering, own.wantHelm = {}, {}, {}, {}, nil, nil
    liftTimes, anchorRestUntil, anchorHeld, moduleHeld = {}, {}, {}, {}
    wantControls, lastControls, lastControlSend, orderedPawn, lastRel = {}, {}, 0, nil, nil
    M.standing = nil
    guardUntil, guardHealth, healthSent, guardAnchor, calm = {}, {}, {}, {}, {}
    -- Set only by power.lua's cable pass, again after its first pass in the new
    -- world. Kept, the old world's mooring held a boat no line holds and made a
    -- take-over count as no load (LH.taken).
    M.moored, M.mooringLines, M.mooringCables = false, "", {}
    M.killSwitch = {}
end

return M
