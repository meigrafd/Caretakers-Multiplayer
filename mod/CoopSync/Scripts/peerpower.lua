-- Charging player to player through a cable into the puppet's chest. The
-- giver takes the power out of its own battery and sends it (pwr); the
-- receiver adds what fits and sends back what did not (pwrback). J/K at the
-- puppet's head were removed (2026-11-24, not wanted).
--
-- Up to eight players: every other player's puppet has a chest socket of its
-- own (bodies[slot]), and a cable joins exactly two players. pwr, pwrpull and
-- pwrback go to the one partner (net.sendTo) and are answered to msg.from;
-- sent to everybody, the same power would be added in every game. pwrlvl and
-- pwrmode go to everyone: a level is kept per sender, and pwrmode names the
-- partner so that a game watching two others can turn its copy of their cable.
local M = {}
local log = require("log")
local native = require("native")
local anim = require("anim")
-- Dead objects answer false without a line in the report log (see alive.lua).
local alive = require("alive")

local STEP = 0.5
local RESERVE = 0.05        -- the giver keeps 5 % of its battery
local ELECTRICITY = 0
-- A level older than this is not balanced against (pwrlvl comes every 2 s): a
-- partner that left, hangs or is loading takes nothing, and what was sent to
-- it was lost while the giver went on down to its reserve.
local LEVEL_FRESH = 6
-- How long power sent to a player may still come back (pwrback).
local GIVEN_SECONDS = 60

local net, localPC, now, puppetFn, peerinv, T, console
-- slot -> { level, max, rate, at }: that player's own battery, as it last said.
local levels = {}
-- "from:to" -> { from, to, mode, till }: a mode two other players set on their
-- cable before its copy was here. Kept apart from the bodies: a newcomer is
-- told the modes when it settles, before it has made the two puppets, and its
-- copy of the cable comes later still (the host's power snapshot).
local spect = {}
local SPECT_SECONDS = 60
-- slot -> { sum, at }: power sent to that player lately; pwrback is taken from
-- it and no further, so a pwrback this game never gave rise to adds nothing.
local given = {}
local lastLevel = -100

-- At the wheel the pawn is the boat and has no module component; the call threw
-- into the log every second and the other player's level stopped updating
-- (0.2.44). Zero rather than nil, so the arithmetic at the call sites stays quiet.
local function battery()
    local pawn = localPC() and localPC().Pawn
    local pm = pawn and pawn:IsValid() and pawn.PlayerModuleComponent
    if not (pm and pm:IsValid()) then return nil, 0, 0 end
    return pm, pm:GetResourceAmount(ELECTRICITY), pm:GetMaxResourceAmount(ELECTRICITY)
end

-- Body socket on the puppet -------------------------------------------------
-- The puppet had nothing to plug a cable into. A hidden small battery sits in
-- the mesh's PowerSocket (where the player's own ElectricSocket is) and its own
-- socket takes the cable; its level follows the other player's battery (as a
-- fraction). Each game charges only its own player: the other game gets the
-- cable plugged into that player's real body (power.lua's "@du"/"@jag" keys),
-- so nothing is sent from here, which would count twice.
-- The battery is made with the game's runtime spawn: a summoned module has no
-- save id when it registers, the module subsystem drops it for good, and the
-- cable's socket search then skips it (ModuleAddressCached 0; disassembly
-- 2026-11-16). A virtual socket in front of it plugged in but moved no power.
local BAT_CLASS = "/Game/Blueprints/Modules/Storage/BP_Module_BatterySmall.BP_Module_BatterySmall_C"
local PERSIST_CLASS = "/Script/Voyage.VoyagePersistentActorComponent"
local MODULE_CLASS = "/Script/Voyage.VoyageModuleComponent"
-- Measured on the body mesh (anim.mesh), not the puppet actor: the character
-- faces the mesh's right vector, and its forward vector is the character's
-- left (tested 2026-11-16: the socket sat on the right and pointed right).
-- With the old mesh puppet the mesh is the actor's root, so that is the
-- actor's frame; a player-character puppet's actor stands at the capsule
-- centre facing ahead, with the mesh at the feet turned against it.
local POWERSOCKET_HEIGHT = 104 -- cm above the mesh's origin (the feet), measured standing (1.6 cm in front)
local SOCKET_FORWARD = 14      -- cm in front of the body; PowerSocket lies inside the chest
local SOCKET_UP = 12           -- cm above PowerSocket
local SOCKET_TILT = 15         -- degrees the socket's face is tilted down
local CHEST_BONE = "PowerSocket"
local function pathOf(a) return a:GetFullName():match("%S+%s+(%S+)") end
-- slot -> that player's chest socket: batPath, puppetAddr, the cable between
-- it and the local body (cablePath, bodyIsA, modeSeen) and the flow shown.
local bodies = {}
local flowLog = { sent = 0, got = 0, at = 0 }
-- Power is decided in 0.5 s steps but moved a little every frame: added or
-- taken 25 units at a time, the game's charge rate swung between -120 and
-- -400 all the time (2026-11-24).
local pending = { inn = 0, out = 0 }
local lastFrame
-- All bodies take their 0.5 s step in the same tick; a body that could not
-- be made is tried again after 5 s (body.lastMake).
local lastStep = -100

local function socketOf(body, bat)
    local s = body.sockComp and StaticFindObject(body.sockComp)
    if s and s:IsValid() then return s end
    for _, c in ipairs(native.all("ModuleSocketComponent", 0) or {}) do
        local ok, hit = pcall(function() return c:GetOwner():GetAddress() == bat:GetAddress() end)
        if ok and hit then body.sockComp = pathOf(c) return c end
    end
end

local function dot(a, b) return a.X * b.X + a.Y * b.Y + a.Z * b.Z end
local function cross(a, b) return { X = a.Y * b.Z - a.Z * b.Y, Y = a.Z * b.X - a.X * b.Z, Z = a.X * b.Y - a.Y * b.X } end
local function comb(x, y, z, cx, cy, cz)
    return { X = x.X * cx + y.X * cy + z.X * cz, Y = x.Y * cx + y.Y * cy + z.Y * cz, Z = x.Z * cx + y.Z * cy + z.Z * cz }
end

local function socketMesh(bat)
    for _, e in ipairs(bat:K2_GetComponentsByClass(StaticFindObject("/Script/Engine.StaticMeshComponent"))) do
        local okG, c = pcall(function() return e:get() end)
        c = (okG and c) or e
        -- A component without a mesh gives a null one, whose name crashes (alive.lua).
        local ok, hit = pcall(function()
            local mesh = c.StaticMesh
            return alive.of(mesh) and mesh:GetFName():ToString():find("Socket", 1, true)
        end)
        if ok and hit then return c end
    end
end

-- The socket's face is its mesh's +Y (it pointed up, 2026-11-16). The battery
-- is turned so that +Y points out of the character's chest with Z up.
local function turnBody(bat, puppet)
    local mesh = socketMesh(bat)
    if not mesh then return end
    local frame = anim.mesh(puppet)
    local f, u = frame:GetRightVector(), frame:GetUpVector()
    local c, sn = math.cos(math.rad(SOCKET_TILT)), math.sin(math.rad(SOCKET_TILT))
    local yd = comb(f, u, f, c, -sn, 0)
    local zd = comb(u, f, u, c, sn, 0)
    local xd = cross(yd, zd)
    local xc, yc, zc = mesh:GetForwardVector(), mesh:GetRightVector(), mesh:GetUpVector()
    local function map(v) return comb(xd, yd, zd, dot(v, xc), dot(v, yc), dot(v, zc)) end
    local bf, br, bu = map(bat:GetActorForwardVector()), map(bat:GetActorRightVector()), map(bat:GetActorUpVector())
    local rot = StaticFindObject("/Script/Engine.Default__KismetMathLibrary"):MakeRotationFromAxes(bf, br, bu)
    bat:K2_SetActorRotation(rot, true)
end

local function placeBody(body, bat, puppet)
    -- Placed from the actor, not the PowerSocket bone: the bone moves with
    -- the animation, and the socket jumped a few cm sideways when the idle
    -- pose set in after a second of standing still (2026-11-16).
    local frame = anim.mesh(puppet)
    local l, f, u = frame:K2_GetComponentLocation(), frame:GetRightVector(), frame:GetUpVector()
    local h = POWERSOCKET_HEIGHT + SOCKET_UP
    local chest = { X = l.X + f.X * SOCKET_FORWARD + u.X * h, Y = l.Y + f.Y * SOCKET_FORWARD + u.Y * h, Z = l.Z + f.Z * SOCKET_FORWARD + u.Z * h }
    -- The socket is moved onto the chest, not the battery: the battery's own
    -- origin is not where its socket sits.
    local sock = socketMesh(bat) or socketOf(body, bat)
    local at = bat:K2_GetActorLocation()
    if sock then
        local s = sock:K2_GetComponentLocation()
        at = { X = at.X + chest.X - s.X, Y = at.Y + chest.Y - s.Y, Z = at.Z + chest.Z - s.Z }
    else
        at = chest
    end
    bat:K2_SetActorLocation(at, false, {}, true)
end

-- The game's dismantle flags (names from the game's reflection: bIsDismantlable
-- next to bAllowFabricationOnTop, bCanDismantle next to bCanRepair). Each is
-- only read and written where it is a boolean on this actor or one of its own
-- components; returns "owner.flag" for every one set to false.
local DISMANTLE_FLAGS = { "bIsDismantlable", "bCanDismantle" }
function M.noDismantle(actor)
    local locked = {}
    local function lock(obj, label)
        for _, f in ipairs(DISMANTLE_FLAGS) do
            local ok, v = pcall(function() return obj[f] end)
            if ok and type(v) == "boolean" then
                if pcall(function() obj[f] = false end) then locked[#locked + 1] = label .. "." .. f end
            end
        end
    end
    lock(actor, "actor")
    local okC, comps = pcall(function()
        return actor:K2_GetComponentsByClass(StaticFindObject("/Script/Engine.ActorComponent"))
    end)
    for _, e in ipairs((okC and comps) or {}) do
        pcall(function()
            local c = e
            pcall(function() c = e:get() end)
            if c:GetOwner():GetAddress() == actor:GetAddress() then lock(c, c:GetFName():ToString()) end
        end)
    end
    return locked
end

local function makeBody(id, body, puppet)
    local cls = StaticFindObject(BAT_CLASS)
    if not (cls and cls:IsValid()) then pcall(LoadAsset, (BAT_CLASS:gsub("_C$", ""))) cls = StaticFindObject(BAT_CLASS) end
    if not (cls and cls:IsValid()) then log.warn("body socket: battery class missing") return end
    local l = puppet:K2_GetActorLocation()
    local ok, bat = pcall(function()
        return StaticFindObject("/Script/Voyage.Default__VoyageMiscBlueprintFunctionLibrary"):SpawnRuntimeActorFromClass(puppet:GetWorld(), cls,
            { Translation = { X = l.X, Y = l.Y, Z = l.Z + 120 }, Rotation = { X = 0, Y = 0, Z = 0, W = 1 }, Scale3D = { X = 1, Y = 1, Z = 1 } },
            { Value = 0 }, nil, nil)
    end)
    if not (ok and bat and bat:IsValid()) then log.error("body socket: runtime creation failed (%s)", tostring(bat)) return end
    -- The battery simulates physics: it fell and was flung 40-300 m between
    -- placements, dragging the plugged cable along, and could not be attached.
    pcall(function() bat.RootComponent:SetSimulatePhysics(false) end)
    pcall(function() bat.RootComponent:SetMobility(2) end)
    -- Everything but the socket is hidden; the cable plugs into the socket.
    -- The battery's own components: going through every primitive in the
    -- world stalled the game 117-134 ms each time the body was made (2026-11-21).
    -- Only a StaticMeshComponent has a mesh to ask for: asked, another
    -- primitive (the cable) failed, and the pcall log took it for a fault.
    local meshClass = StaticFindObject("/Script/Engine.StaticMeshComponent")
    for _, e in ipairs(bat:K2_GetComponentsByClass(StaticFindObject("/Script/Engine.PrimitiveComponent")) or {}) do
        pcall(function()
            local c = e
            pcall(function() c = e:get() end)
            -- Bare objects and components the body lost answer nothing: GetOwner
            -- and GetFName threw here (0.2.44).
            local owner = alive.of(c) and c:GetOwner()
            if alive.of(owner) and owner:GetAddress() == bat:GetAddress() then
                -- The socket's mesh (SM_Socket_Electrical_Output) sits in an
                -- unnamed StaticMeshComponent, so the mesh name counts too.
                local name = c:GetFName():ToString()
                if meshClass and meshClass:IsValid() and c:IsA(meshClass) then
                    local mesh = c.StaticMesh
                    if alive.of(mesh) then name = name .. " " .. mesh:GetFName():ToString() end
                end
                -- Only the socket keeps collision, as query only and ignoring
                -- pawns: the player's plug trace has to reach it.
                if name:find("Socket", 1, true) then
                    c:SetCollisionEnabled(1)
                    c:SetCollisionResponseToChannel(2, 0)
                else
                    c:SetVisibility(false, false)
                    c:SetCollisionEnabled(0)
                end
            end
        end)
    end
    -- The dismantle tool took the hidden battery apart (2026-12-04: "Zerlegen
    -- (Durapack)" on the other player's chest), handing out its parts. Only
    -- this battery's own actor and components are written, never shared data.
    local locked = M.noDismantle(bat)
    log.debug("body socket: dismantling locked: %s", #locked > 0 and table.concat(locked, ", ") or "-")
    local okT, errT = pcall(turnBody, bat, puppet)
    if not okT then log.error("body socket: rotation failed: %s", tostring(errT)) end
    placeBody(body, bat, puppet)
    -- On the chest bone, so the socket moves with the body: on the actor it
    -- stayed put while the body leaned and swayed in the walk and run blend
    -- spaces, and seemed to trail behind (2026-11-18). Placed once, keeping
    -- the offset; the regular re-placement from the actor is skipped then.
    local okA = pcall(function()
        bat:K2_AttachToComponent(anim.mesh(puppet), FName(CHEST_BONE), 1, 1, 1, false)
    end)
    body.onBone = okA
    if not okA then
        okA = pcall(function() bat:K2_AttachToComponent(puppet.RootComponent, FName("None"), 1, 1, 1, false) end)
    end
    local parent
    pcall(function() parent = bat:GetAttachParentActor() end)
    body.attached = okA and parent and parent:IsValid() and parent:GetAddress() == puppet:GetAddress()
    body.batPath, body.puppetAddr, body.made = pathOf(bat), puppet:GetAddress(), now()
    log.debug("body socket: battery %s at chest of puppet %d, attached %s", body.batPath, id, tostring(body.attached))
end

-- The battery is an actor of its own: it does not go with the puppet it is
-- fastened to, so it is destroyed here (the puppet changed, or its player left).
local function removeBody(id)
    local body = bodies[id]
    if not body then return end
    local a = body.batPath and StaticFindObject(body.batPath)
    if a and a:IsValid() then pcall(function() a:K2_DestroyActor() end) end
    bodies[id] = nil
end

-- Player to player cable. The hidden battery shows the LOCAL player's own
-- level, so the game sees equal levels at both ends and moves nothing; one of
-- the two players (the lower slot: the host when it is one of them) then
-- balances the two real batteries itself while the cable is in.
-- Letting the game's cable move power between a player and a battery that
-- mirrored the other player made power appear, vanish and swing between plus
-- and minus whatever was counted (2026-11-17, five attempts).
-- The game charged a player from a battery at 70.8 a second on the bench (testbank
-- laddmat.lua); unlocked upgrades raise it, and 50 here was too slow (user 2026-11-25).
-- Each player's own rate is learnt from their body socket whenever the game charges
-- them, and the receiving player's rate is used.
local DEFAULT_RATE = 70
local ownRate = DEFAULT_RATE
local bodySocketPath
local function learnRate()
    local s = bodySocketPath and StaticFindObject(bodySocketPath)
    if not (s and s:IsValid()) then
        s = nil
        local pawn = localPC().Pawn
        for _, e in ipairs(pawn:K2_GetComponentsByClass(StaticFindObject("/Script/Voyage.ModuleSocketComponent")) or {}) do
            local c = e
            pcall(function() c = e:get() end)
            if c:GetFName():ToString() == "ElectricSocket" then s = c end
        end
        if not s then return end
        bodySocketPath = s:GetFullName():match("%S+%s+(%S+)")
    end
    local r = s.ResourceTransferPerSecond
    if r and r > ownRate + 0.5 and r < 100000 then
        ownRate = r
        log.debug("body socket: own charge rate %.1f per s (from game)", r)
    end
end
local function ownLevel(cap)
    local okB, _, have, max = pcall(battery)
    if not (okB and max and max > 0) then return 0 end
    return math.max(0, math.min(cap, have / max * cap))
end

-- The cables with a player's body at an end come from power.lua's cable poll
-- (P8): it names every cable end each second anyway, a puppet's battery as
-- "@du<slot>#..." and the own body as "@jag#...". Walking every cable of the
-- world here (about 13 game calls per cable) every half second cost some
-- 40 ms a second for as long as any puppet stood, cable or not. An entry is
-- up to a pass old, so the few that match are checked live before use.
-- fn() -> index (path -> { a, b }), when the poll last filled it.
local cableIndex
local INDEX_STALE = 5

function M.setCableIndex(fn) cableIndex = fn end

-- The index, or nil when there is none or the poll has stopped (copies being
-- summoned hold it): then only a cable already known is checked again.
local function indexEntries()
    if not cableIndex then return nil end
    local ok, idx, at = pcall(cableIndex)
    if not (ok and idx and at) or now() - at > INDEX_STALE then return nil end
    return idx
end

local function slotOfEnd(k) return tonumber(k:match("^@du(%d+)#")) end

-- The cable at path as it is now: the object and the addresses of the actors
-- its two ends are plugged into.
local function liveEnds(path)
    local c = path and StaticFindObject(path)
    if not (c and c:IsValid()) then return nil end
    local a, b = c:GetSocket(c.ConnectorMeshA), c:GetSocket(c.ConnectorMeshB)
    local oa = a and a:IsValid() and a:GetOwner()
    local ob = b and b:IsValid() and b:GetOwner()
    return c, (oa and oa:IsValid()) and oa:GetAddress() or nil, (ob and ob:IsValid()) and ob:GetAddress() or nil
end

local function pawnAddress()
    local pawn = localPC().Pawn
    return pawn and pawn:IsValid() and pawn:GetAddress() or nil
end

-- The cable between the local body and player id's hidden battery, when that
-- is the battery's only cable: returns the cable and whether the body is its
-- A end.
local function myCable(id, body, bat)
    local pawnAddr = pawnAddress()
    if not pawnAddr then return nil end
    local batAddr = bat:GetAddress()
    local function check(path)
        local c, la, lb = liveEnds(path)
        if not c then return nil end
        if la == batAddr and lb == pawnAddr then return c, false end
        if lb == batAddr and la == pawnAddr then return c, true end
    end
    local idx = indexEntries()
    if not idx then
        -- No index to go by: the known cable while it is still in.
        if body.cablePath then return check(body.cablePath) end
        return nil
    end
    local found, other = nil, false
    for path, e in pairs(idx) do
        local sa, sb = slotOfEnd(e.a), slotOfEnd(e.b)
        if sa == id or sb == id then
            local far = sa == id and e.b or e.a
            if far:sub(1, 5) == "@jag#" then found = path else other = true end
        end
    end
    if found and not other then return check(found) end
end

-- A game watching two others: the copy of their cable runs between their two
-- hidden batteries. Returns it and whether the first battery is its A end.
local function cableBetween(idA, idB, batA, batB)
    local idx = indexEntries()
    if not idx then return nil end
    local a, b = batA:GetAddress(), batB:GetAddress()
    for path, e in pairs(idx) do
        local sa, sb = slotOfEnd(e.a), slotOfEnd(e.b)
        if (sa == idA and sb == idB) or (sa == idB and sb == idA) then
            local c, la, lb = liveEnds(path)
            if c and la == a and lb == b then return c, true end
            if c and la == b and lb == a then return c, false end
        end
    end
end

-- Cable mode is the cable's DirectionA/DirectionB (one per end: 0 balance,
-- 1 in, 2 out; found by diffing a switch, 2026-11-17). It is read where it
-- was set and sent as "give"/"take"/"balance" from the sender's side; the
-- other side turns it round and sets its copy the same way.
-- Kept per cable in body.modeSeen: my side's mode as last read, sent or
-- applied. The player who balances the pair moves power by it (give: I give).
local MODE_OF = { give = 1, take = -1, balance = 0 }

local function readMode(c, bodyIsA)
    local bodyDir = bodyIsA and c.DirectionA or c.DirectionB
    local batDir = bodyIsA and c.DirectionB or c.DirectionA
    if bodyDir == 2 or batDir == 1 then return "give" end
    if bodyDir == 1 or batDir == 2 then return "take" end
    return "balance"
end

local function writeMode(c, bodyIsA, mode)
    local bodyDir = mode == "give" and 2 or mode == "take" and 1 or 0
    local batDir = mode == "give" and 1 or mode == "take" and 2 or 0
    local da, db = bodyDir, batDir
    if not bodyIsA then da, db = batDir, bodyDir end
    -- Through the socket as F does it: written straight into the fields, the
    -- arrow and the flow animation kept the old way (diesel, 2026-11-24).
    local sa, sb = c:GetSocket(c.ConnectorMeshA), c:GetSocket(c.ConnectorMeshB)
    if sa and sa:IsValid() and (da ~= 0 or db == 0 or not (sb and sb:IsValid())) then pcall(function() sa:SetSocketDirectionType(da) end)
    elseif sb and sb:IsValid() then pcall(function() sb:SetSocketDirectionType(db) end) end
    if c.DirectionA ~= da or c.DirectionB ~= db then c.DirectionA, c.DirectionB = da, db end
end

-- To everyone, with the partner's slot: the partner turns the mode round for
-- its end, any other game only turns its copy of the cable (no cdir goes out
-- for a cable in a player, power.lua).
local function syncMode(id, body, c, bodyIsA)
    local mode = readMode(c, bodyIsA)
    if mode == body.modeSeen then return end
    body.modeSeen = mode
    net.send("pwrmode", mode, id)
    log.debug("body socket: cable state %s toward player %d (set here)", mode, id)
end

-- The partner (slot id) set the cable between it and me.
local function applyPeerMode(id, mode)
    local body = bodies[id]
    if not body then return end
    local mine = mode == "give" and "take" or mode == "take" and "give" or "balance"
    body.modeSeen = mine
    local bat = body.batPath and StaticFindObject(body.batPath)
    local c, bodyIsA
    if bat and bat:IsValid() then c, bodyIsA = myCable(id, body, bat) end
    if c then pcall(writeMode, c, bodyIsA, mine) end
    log.debug("body socket: cable state %s (from player %d)", mine, id)
end

-- Two other players' cable, seen from player `from`: the copy here, between
-- their two hidden batteries, is turned the same way. Only for show: no power
-- moves in this game. Returns false while the copy is not here yet.
local function showOthersMode(from, to, mode)
    local a, b = bodies[from], bodies[to]
    local batA = a and a.batPath and StaticFindObject(a.batPath)
    local batB = b and b.batPath and StaticFindObject(b.batPath)
    if not (batA and batA:IsValid() and batB and batB:IsValid()) then return false end
    local c, fromIsA = cableBetween(from, to, batA, batB)
    if not c then return false end
    pcall(writeMode, c, fromIsA, mode)
    return true
end

-- The cable's flow animation: the game sets FlowStrength from real flow
-- every frame, so while the mod moves power it is set again each frame
-- (frame hook). fromBody: power leaves the local body.
local function markFlow(body, fromBody)
    if not (body and body.cablePath) then return end
    body.flowUntil, body.flowFromBody = now() + 0.8, fromBody
end

-- Power on its way to one player. What was sent is remembered for a while:
-- only that much may come back from that player (pwrback).
local function sendPower(id, amount)
    local g = given[id]
    if not g or now() - g.at > GIVEN_SECONDS then
        g = { sum = 0, at = now() }
        given[id] = g
    end
    g.sum, g.at = g.sum + amount, now()
    net.sendTo(id, "pwr", string.format("%.2f", amount))
end

local frameHooked = false
local function spread()
    local t = now()
    local dt = lastFrame and math.min(t - lastFrame, 0.1) or 0
    lastFrame = t
    if pending.inn <= 0 and pending.out <= 0 then return end
    local pm = localPC().Pawn.PlayerModuleComponent
    for _, k in ipairs({ "inn", "out" }) do
        local p = pending[k]
        if p > 0 then
            -- One step's amount (25) lasts its 0.5 s; a backlog goes faster.
            local x = math.min(p, math.max(ownRate, p * 2) * dt)
            pending[k] = p - x
            if k == "inn" then pm:ForceAddResource(ELECTRICITY, x) else pm:AddResource(ELECTRICITY, -x) end
        end
    end
end

-- A cable from a battery or other module into the puppet: the body battery is closed
-- to cable flow, so it never moved for the one watching while the other player
-- charged (2026-11-30). It flows while their battery rises.
-- With several players that module can be another player's hidden battery: the
-- copy of a cable between two others, which shows flow the same way.
local function extCable(id, body, bat)
    local pawnAddr = pawnAddress()
    local batAddr = bat:GetAddress()
    local function module(o) return o and o ~= pawnAddr and o ~= batAddr end
    local idx = indexEntries()
    if not idx then
        -- No index to go by: the known cable while it is still in.
        local c, la, lb = liveEnds(body.extPath)
        if c and la == batAddr and module(lb) then return c, true end
        if c and lb == batAddr and module(la) then return c, false end
        return nil
    end
    for path, e in pairs(idx) do
        local sa, sb = slotOfEnd(e.a), slotOfEnd(e.b)
        -- The far end in a module, the worn tank or another player's battery (the
        -- copy of a cable between two others): not loose, not the own pawn, and
        -- not this battery itself. The live module() check below still rejects
        -- the pawn and this battery by address.
        local far = (sa == id and e.b) or (sb == id and e.a) or nil
        if far and far ~= "-" and far:sub(1, 5) ~= "@jag#" and slotOfEnd(far) ~= id then
            local c, la, lb = liveEnds(path)
            if c and la == batAddr and module(lb) then return c, true end
            if c and lb == batAddr and module(la) then return c, false end
        end
    end
end

-- The cables' objects are kept (extObj, cableObj; P20), set with their paths
-- in the 0.5 s pass and looked up by path only when no longer valid: a
-- StaticFindObject per cable per frame before. Held (native.hold): a cable
-- unplugged or dismantled is freed between two frames.
local function cableObj(body, objKey, pathKey)
    local c = native.held(body[objKey])
    if c then return c end
    body[objKey] = nil
    c = body[pathKey] and StaticFindObject(body[pathKey])
    if not (c and c:IsValid()) then return nil end
    body[objKey] = native.hold(c)
    return c
end

local function extFlowFrame(body)
    if not (body.extUntil and now() < body.extUntil and body.extPath) then return end
    local c = cableObj(body, "extObj", "extPath")
    if not c then body.extPath = nil return end
    c.FlowStrength = 1
    c.FlowDirection = body.extBodyIsA and 1 or -1
end

local function cableFlowFrame(body)
    if not (body.flowUntil and now() < body.flowUntil and body.cablePath) then return end
    local c = cableObj(body, "cableObj", "cablePath")
    if not c then body.cablePath = nil return end
    -- From the A end to the B end is negative (tested 2026-11-17: it ran backwards).
    local fromA = (body.flowFromBody and body.bodyIsA) or (not body.flowFromBody and not body.bodyIsA)
    c.FlowStrength = 1
    c.FlowDirection = fromA and -1 or 1
end

-- Every frame. The own battery is one, however many cables there are; the
-- flow shown is per body (two time checks each while nothing flows).
local function flowFrame()
    pcall(spread)
    for _, body in pairs(bodies) do
        pcall(extFlowFrame, body)
        pcall(cableFlowFrame, body)
    end
end

-- While two players are cabled together, one of them moves power the way the
-- cable is set; balancing goes from the fuller battery (as a fraction) to the
-- emptier one until they match. pwr adds what fits and returns the rest
-- (pwrback); pwrpull asks the other one to give.
local function hookFrame()
    if frameHooked then return end
    frameHooked = true
    pcall(function() require("boat").addFrame(flowFrame) end)
end

local function balance(id, body, bat)
    local c, bodyIsA = myCable(id, body, bat)
    native.unhold(body.cableObj)
    if not c then body.modeSeen, body.cablePath, body.cableObj = nil, nil, nil return end
    body.cablePath, body.bodyIsA, body.cableObj = c:GetFullName():match("%S+%s+(%S+)"), bodyIsA, native.hold(c)
    hookFrame()
    local okM, errM = pcall(syncMode, id, body, c, bodyIsA)
    if not okM then log.error("body socket mode: %s", tostring(errM)) end
    -- One of the two moves the power, the same one in both games: the lower
    -- slot. That is the host whenever it is one of the two (as it always was
    -- with two players); between two guests it is the lower guest.
    if not (net.me and net.me < id) then return end
    local lv = levels[id]
    if not (lv and lv.level and lv.max and lv.max > 0) then return end
    if now() - lv.at > LEVEL_FRESH then return end
    local peerLevel, peerMax = lv.level, lv.max
    local pm, have, max = battery()
    have = have + pending.inn - pending.out
    if not (max and max > 0) then return end
    local amount, iGive
    local toPeer, toMe = (lv.rate or DEFAULT_RATE) * STEP, ownRate * STEP
    -- My side's mode of this cable: 1 I give, -1 the other gives, 0 balance.
    local dir = MODE_OF[body.modeSeen] or 0
    if dir == 0 then
        local mine, theirs = have / max, peerLevel / peerMax
        if math.abs(mine - theirs) < 0.01 then return end
        -- Half the gap in units, so both end at the same fraction.
        local gap = math.abs(mine - theirs) / (1 / max + 1 / peerMax) / 2
        iGive = mine > theirs
        amount = math.min(iGive and toPeer or toMe, gap)
    elseif dir > 0 then
        amount, iGive = math.min(toPeer, have - max * RESERVE, peerMax - peerLevel), true
    else
        amount, iGive = math.min(toMe, peerLevel - peerMax * RESERVE, max - have), false
    end
    if amount < 0.5 then return end
    if iGive then
        pending.out = pending.out + amount
        sendPower(id, amount)
        flowLog.sent = flowLog.sent + amount
        markFlow(body, true)
    else
        net.sendTo(id, "pwrpull", string.format("%.2f", amount))
        flowLog.got = flowLog.got + amount
        markFlow(body, false)
    end
end

local function bodyStep(id, body, puppet)
    local bat = body.batPath and StaticFindObject(body.batPath)
    -- Gone (the world took it): a new one is made, no sooner than the retry time.
    if not (bat and bat:IsValid()) then bodies[id] = { lastMake = body.lastMake } return end
    -- Not saved: the save component goes once the module has registered
    -- (it needs the save id for that).
    if body.made and now() - body.made > 3 then
        body.made = nil
        -- The game is told too (stock-take 2026-12-14): a save in between
        -- must not keep a hidden battery in the host's world.
        require("persist").keepOut(bat)
        local pc = bat:GetComponentByClass(StaticFindObject(PERSIST_CLASS))
        if pc and pc:IsValid() then pcall(function() pc:K2_DestroyComponent(bat) end) end
    end
    -- The puppet's mesh turns a little against its actor after the battery
    -- is attached (23 degrees, 6 cm off to the side), so it is set again.
    if puppet and puppet:IsValid() and not body.onBone then
        pcall(turnBody, bat, puppet)
        pcall(placeBody, body, bat, puppet)
    end
    local module = bat:GetComponentByClass(StaticFindObject(MODULE_CLASS))
    local cur, cap = module:GetResourceAmount(ELECTRICITY), module:GetMaxResourceAmount(ELECTRICITY)
    if cap <= 0 then return end
    -- Closed to the game's cable flow: even at equal fractions the game moved
    -- power from it into the player (capacities differ) and both players
    -- filled up while balancing (2026-11-17). Only balance() moves power.
    if not body.closed then
        local okC = pcall(function()
            module:SetOfferResourcesState(false)
            module:SetReceiveResourcesState(false)
        end)
        body.closed = true
        if okC then log.debug("body socket: battery on puppet %d closed for cable flow: %s", id, tostring(okC))
        else log("body socket: battery on puppet %d closed for cable flow: %s", id, tostring(okC)) end
    end
    -- AddResource moves exactly and at once (RemoveResource took less).
    local want = ownLevel(cap)
    if math.abs(want - cur) > 0.01 then module:AddResource(ELECTRICITY, want - cur) end
    local okB, errB = pcall(balance, id, body, bat)
    if not okB then log.error("body socket balancing: %s", tostring(errB)) end
    if body.extUntil and now() < body.extUntil then
        local c, bodyIsA = extCable(id, body, bat)
        local path = c and c:GetFullName():match("%S+%s+(%S+)")
        if path and path ~= body.extPath then log.debug("body socket: charging from a module, cable shows flow") end
        native.unhold(body.extObj)
        body.extPath, body.extBodyIsA, body.extObj = path, bodyIsA, native.hold(c)
        if path then hookFrame() end
    end
end

-- All cables together (a player balances at most a few): a line every 5 s.
local function logFlow()
    if now() - flowLog.at < 5 then return end
    if log.debugOn and (flowLog.sent ~= 0 or flowLog.got ~= 0) then
        local okL, _, have = pcall(battery)
        log.debug("body socket: balancing gave %.1f, bad again %.1f, my battery %s", flowLog.sent, flowLog.got,
            okL and string.format("%.1f", have) or "?")
    end
    flowLog.sent, flowLog.got, flowLog.at = 0, 0, now()
end

-- Fastened to the bone in whatever pose the puppet had when it was made: made
-- while the other player sat at the wheel, it ended up at the knees pointing
-- up once they stood (27 cm up instead of 116, 2026-11-23). While the puppet
-- stands still and upright, a socket off its place is fastened again.
local REANCHOR_CHECK = 2
local REANCHOR_OFF = 6         -- cm
local REANCHOR_FACE = 0.95     -- dot product with the wanted face direction

local function reanchor(body, puppet)
    local bat = StaticFindObject(body.batPath)
    local sock = bat and bat:IsValid() and socketMesh(bat)
    if not sock then return end
    local frame = anim.mesh(puppet)
    local l, f, u = frame:K2_GetComponentLocation(), frame:GetRightVector(), frame:GetUpVector()
    local last = body.lastPos
    body.lastPos = l
    if not last or (l.X - last.X) ^ 2 + (l.Y - last.Y) ^ 2 + (l.Z - last.Z) ^ 2 > 4 then return end
    local bone = anim.mesh(puppet):GetSocketLocation(FName(CHEST_BONE))
    local boneUp = dot({ X = bone.X - l.X, Y = bone.Y - l.Y, Z = bone.Z - l.Z }, u)
    if math.abs(boneUp - POWERSOCKET_HEIGHT) > 10 then return end
    local s = sock:K2_GetComponentLocation()
    local d = { X = s.X - l.X, Y = s.Y - l.Y, Z = s.Z - l.Z }
    local r = frame:GetForwardVector()
    local off = math.sqrt((dot(d, f) - SOCKET_FORWARD) ^ 2 + dot(d, r) ^ 2 + (dot(d, u) - POWERSOCKET_HEIGHT - SOCKET_UP) ^ 2)
    local c, sn = math.cos(math.rad(SOCKET_TILT)), math.sin(math.rad(SOCKET_TILT))
    local face = dot(sock:GetRightVector(), comb(f, u, f, c, -sn, 0))
    if off <= REANCHOR_OFF and face >= REANCHOR_FACE then return end
    bat:K2_DetachFromActor(1, 1, 1)
    turnBody(bat, puppet)
    placeBody(body, bat, puppet)
    bat:K2_AttachToComponent(anim.mesh(puppet), FName(CHEST_BONE), 1, 1, 1, false)
    log.debug("body socket: re-attached, set %.0f cm off and surface %.2f", off, face)
end

-- One player's body: made, kept in place. Returns true when it tried to make
-- the battery (the spawn is slow: one a tick is enough).
local function bodyTick(id, puppet)
    local body = bodies[id]
    if body and body.puppetAddr and body.puppetAddr ~= puppet:GetAddress() then
        removeBody(id)
        body = nil
    end
    if not body then
        body = {}
        bodies[id] = body
    end
    if not body.batPath then
        if now() - (body.lastMake or -100) >= 5 then
            body.lastMake = now()
            local ok, err = pcall(makeBody, id, body, puppet)
            if not ok then log.error("body socket error: %s", tostring(err)) end
            return true
        end
        return false
    end
    if not body.attached then
        local bat = StaticFindObject(body.batPath)
        if bat and bat:IsValid() then pcall(placeBody, body, bat, puppet) end
    elseif now() - (body.checked or 0) >= REANCHOR_CHECK then
        body.checked = now()
        local ok, err = pcall(reanchor, body, puppet)
        if not ok then log.error("body socket re-attach: %s", tostring(err)) end
    end
    return false
end

-- A player left: its socket goes with it (the battery is an actor of its own
-- and would stay floating), and so does what was known about its battery.
-- Power sent to it that it never took is lost with it.
local function peerLeft(id)
    pcall(removeBody, id)
    bodies[id], levels[id], given[id] = nil, nil, nil
    for key, sp in pairs(spect) do
        if sp.from == id or sp.to == id then spect[key] = nil end
    end
end

-- A player's puppet stands in the world (it joined, or a new world): it never
-- heard how the cables here are set, so each cable's mode is said once more,
-- to that player only.
local function puppetMade(id)
    for other, body in pairs(bodies) do
        if other ~= id and body.cablePath and body.modeSeen then
            net.sendTo(id, "pwrmode", body.modeSeen, other)
        end
    end
end

local listening = false

function M.init(netModule, logFn, localPCFn, nowFn, puppetFunction, peerinvModule, textFn, consoleFn)
    net, log, localPC, now, puppetFn, peerinv, T, console = netModule, log.of(logFn), localPCFn, nowFn, puppetFunction, peerinvModule, textFn, consoleFn
    -- init runs again for every session; the listeners are added once.
    if not listening and M.peers then
        listening = true
        M.peers.onLeave(function(id) peerLeft(id) end)
        M.peers.onPuppet(function(id) pcall(puppetMade, id) end)
    end
end

-- The hidden battery on a player's puppet (power.lua plugs cables into it).
-- Without a slot: the lowest slot that has one, which is "the other player"
-- as long as there is only one.
function M.socketPath(id)
    if id ~= nil then
        local body = bodies[tonumber(id) or -1]
        return body and body.batPath or nil
    end
    local low
    for slot, body in pairs(bodies) do
        if body.batPath and (not low or slot < low) then low = slot end
    end
    return low and bodies[low].batPath or nil
end

-- Whose puppet a hidden battery sits on (by its object path), or nil.
function M.playerOfSocket(path)
    if not path then return nil end
    for slot, body in pairs(bodies) do
        if body.batPath == path then return slot end
    end
    return nil
end

function M.reset()
    bodySocketPath = nil
    pending.inn, pending.out, lastFrame = 0, 0, nil
    -- The batteries went with the world.
    bodies, levels, given, spect, lastStep = {}, {}, {}, {}, -100
end

function M.tick()
    local peers = M.peers
    if not peers then return end
    -- Every puppet standing in the world has a body; a body whose puppet is
    -- gone is taken away.
    local standing, made = {}, false
    peers.each(function(id, puppet)
        standing[id] = puppet
        -- One battery a tick: the others' retry time has not started, so they
        -- follow in the next ticks.
        local body = bodies[id]
        if made and not (body and body.batPath) then return end
        if bodyTick(id, puppet) then made = true end
    end)
    for id in pairs(bodies) do
        if not standing[id] then pcall(removeBody, id) end
    end
    if now() - lastStep >= STEP then
        lastStep = now()
        for id, body in pairs(bodies) do
            if body.batPath and now() - (body.made or -100) >= STEP then
                local ok, err = pcall(bodyStep, id, body, standing[id])
                if not ok then log.error("body socket error: %s", tostring(err)) end
            end
        end
        -- Modes two other players set before their cable's copy was here.
        for key, sp in pairs(spect) do
            local okS, done = pcall(showOthersMode, sp.from, sp.to, sp.mode)
            if (okS and done) or now() >= sp.till then spect[key] = nil end
        end
        logFlow()
    end
    -- The own level, also while no puppet stands here: the others balance
    -- against it, and stop when it is no longer said (LEVEL_FRESH).
    if now() - lastLevel >= 2 and peers.count() > 0 then
        lastLevel = now()
        pcall(learnRate)
        local ok, _, have, max = pcall(battery)
        if ok then net.send("pwrlvl", string.format("%.1f", have + pending.inn - pending.out), string.format("%.1f", max), string.format("%.1f", ownRate)) end
    end
end

-- pwr, pwrpull and pwrback come from the one partner (they are sent to one
-- player); msg.from says who, and the answer goes back there.
function M.handle(msg)
    local kind = msg[1]
    local from = msg.from
    if kind == "pwr" then
        if not from then return true end
        local amount = tonumber(msg[3]) or 0
        local ok, err = pcall(function()
            local _, have, max = battery()
            local fits = math.max(0, math.min(amount, max - have - pending.inn))
            if fits > 0 then pending.inn = pending.inn + fits markFlow(bodies[from], false) end
            if fits < amount then net.sendTo(from, "pwrback", string.format("%.2f", amount - fits)) end
        end)
        if not ok then log.error("power error: %s", tostring(err)) end
        return true
    elseif kind == "pwrmode" then
        if not from then return true end
        -- msg[4]: the sender's partner. Without it (or when it is me) the
        -- cable is mine; else it joins two other players and only its copy
        -- here is turned, now or when the copy has come (spect).
        local to = tonumber(msg[4])
        local ok, err
        if to == nil or to == net.me then
            ok, err = pcall(applyPeerMode, from, msg[3])
        else
            ok, err = pcall(function()
                local done = showOthersMode(from, to, msg[3])
                spect[from .. ":" .. to] = (not done) and { from = from, to = to, mode = msg[3], till = now() + SPECT_SECONDS } or nil
            end)
        end
        if not ok then log.error("body socket mode: %s", tostring(err)) end
        return true
    elseif kind == "pwrpull" then
        -- The player balancing the cable between us asks for this much. That
        -- is the lower slot of the two: nobody else may ask.
        if not (from and net.me and from < net.me) then return true end
        local amount = tonumber(msg[3]) or 0
        local ok, err = pcall(function()
            local _, have = battery()
            local give = math.min(amount, have - pending.out)
            if give > 0 then
                pending.out = pending.out + give
                sendPower(from, give)
                markFlow(bodies[from], true)
            end
        end)
        if not ok then log.error("power error (balancing): %s", tostring(err)) end
        return true
    elseif kind == "pwrback" then
        -- Always taken, cable or not: the power left this battery before it
        -- was known whether it fits, and this is its only way back. No more
        -- than was sent to that player lately.
        local amount = tonumber(msg[3]) or 0
        local g = from and given[from]
        if g and now() - g.at <= GIVEN_SECONDS and amount > 0 then
            local back = math.min(amount, g.sum)
            g.sum = g.sum - back
            pending.inn = pending.inn + back
        end
        return true
    elseif kind == "pwrlvl" then
        if not from then return true end
        local lv = levels[from]
        if not lv then
            lv = {}
            levels[from] = lv
        end
        local before = lv.level
        lv.level, lv.max, lv.rate, lv.at = tonumber(msg[3]), tonumber(msg[4]), tonumber(msg[5]), now()
        local body = bodies[from]
        if body and before and lv.level and lv.level > before + 1 then body.extUntil = now() + 2.5 end
        return true
    end
    return false
end

-- For the offline tests (luatests): the lookups over power.lua's body-cable index.
M.myCable, M.cableBetween, M.extCable = myCable, cableBetween, extCable

return M
