-- Items dropped from the inventory: the game spawns a new dynamic mesh actor
-- with a new save id. The dropper sees it begin play next to its pawn and sends
-- item type, transform and id; the other game spawns the same item with
-- VoyageInventoryUtils.SpawnActorsForItems and maps the sender's id to the id
-- of its own copy (props.alias), so carrying and picking it up stay in sync.
--
-- Up to eight players: "drop" and "rest" go to everyone, and every other game
-- makes its copy. The id in the message is the dropper's (props.wire) and is
-- passed on as it is, never marked with msg.from here: the game that moves the
-- boat streams the copy back under that same id. Which game that is, is
-- props.ownsPhysicsAt's answer and must be yes in exactly one game.
local M = {}
local log = require("log")
local native = require("native")
-- A queued actor is a hold (native.heldFields): one of a level streaming in can
-- wait seconds for its turn, and a level streamed out again meanwhile frees it
-- without the game destroying it first; entry.actor is nil then.
local queueEntry = native.heldFields("actor")
-- The same for a followed landing's root, and a pending copy's boat and actor:
-- kept for seconds, a cell streamed out meanwhile frees them.
local followEntry = native.heldFields("comp")
local pendingEntry = native.heldFields("boat", "actor")
local alive = require("alive")
-- Physics off with the body of a piece with joints coming along (see still.lua).
local still = require("still")
local piecekeep = require("piecekeep")

local DYN_CLASS = "/Script/Voyage.VoyageDynamicMeshActor"
local PERSIST_CLASS = "/Script/Voyage.VoyagePersistentActorComponent"
local UTILS = "/Script/Voyage.Default__VoyageInventoryUtils"
local DROP_LIFT = 20   -- cm above the sender's spot on the boat, clear of the deck
local ARM_AFTER = 0         -- main.lua already waits until the world has settled
local DROP_RADIUS = 500
local MATCH_RADIUS = 400
local FOLLOW_SECONDS = 15
local REST_MOVE, REST_TICKS = 2, 10
local PENDING_TIMEOUT = 5
local MACHINE_RADIUS = 400

-- A frozen drop hung in the air where the hand let go, in both games
-- (2026-11-20). It is put on whatever is under it: the floor's height is
-- found by halving a downward trace (the hit point is an out parameter), and
-- the piece's bounds give how far its bottom is from its origin.
local FLOOR_DEPTH, FLOOR_STEPS = 300, 8
-- Classes and function libraries looked up by path once per world (P27):
-- every drop, copy and examined actor asked for the same few again.
local consts = {}
local function const(path)
    local o = consts[path]
    if o and o:IsValid() then return o end
    o = StaticFindObject(path)
    consts[path] = o
    return o
end
local KML = "/Script/Engine.Default__KismetMathLibrary"

local function onFloor(actor, l)
    local ksl = const("/Script/Engine.Default__KismetSystemLibrary")
    local col = { R = 0, G = 0, B = 0, A = 0 }
    local function hits(depth)
        local ok, hit = pcall(function()
            return ksl:LineTraceSingle(actor, l, { X = l.X, Y = l.Y, Z = l.Z - depth }, 0, false, { actor }, 0, {}, true, col, col, 0)
        end)
        return ok and hit == true
    end
    if not hits(FLOOR_DEPTH) then return nil end
    local lo, hi = 0, FLOOR_DEPTH
    for _ = 1, FLOOR_STEPS do
        local mid = (lo + hi) / 2
        if hits(mid) then hi = mid else lo = mid end
    end
    local o, e = {}, {}
    actor:GetActorBounds(true, o, e, false)
    local c, x = (o.X and o) or o.Origin, (e.X and e) or e.BoxExtent
    local bottomBelowOrigin = l.Z - (c.Z - x.Z)
    return { X = l.X, Y = l.Y, Z = l.Z - hi + bottomBelowOrigin + 1 }
end

local net, localPC, now, props
local worldSince
local queue = {}            -- actors that began play, checked on the next tick
local pendingPeer = {}      -- spawns requested by other players (from = slot), waiting for their actor
local following = {}        -- own drops whose landing is streamed: { comp, id, untilT }
-- The pending drop whose copy is being spawned right now (spawnNow). An
-- actor that begins play inside that call is the copy and is tied to it
-- (entry.pending, pending.bound). By item and place alone, with several players
-- dropping the same material at one spot, a player's own drop was taken for
-- the copy and the copy then sent on as a new drop of its own.
local spawning
local BOUND_TIMEOUT = 60
local spawnQueued           -- the paced spawns of other players' drops (below)

local armed = false

-- A crafted item appears next to the player and flies into the inventory
-- about a second later. Taken for a drop, it hovered frozen on the guest and
-- popped up and vanished in the other game (2026-11-15). Actors that begin
-- play while the player's own fabricator works are left alone; one still
-- there after CRAFT_WAIT (inventory full) counts as a drop.
local CRAFT_WAIT = 3
local lastCrafting = -100
local function noteCrafting()
    local ok, busy = pcall(function()
        local pawn = localPC().Pawn
        -- At the wheel the pawn is the boat and has no fabricator; a stale one threw
        -- "TrivialObject" into the log on every tick (0.2.44).
        local fab = pawn and pawn:IsValid() and pawn.VoyageFabricator
        if not (fab and fab:IsValid()) then return false end
        return fab:IsFabricating() or fab:GetQueueLength() > 0
    end)
    if ok and busy then lastCrafting = now() end
end

local dynClass
local function isDynamic(actor)
    dynClass = (dynClass and dynClass:IsValid()) and dynClass or StaticFindObject(DYN_CLASS)
    return dynClass and dynClass:IsValid() and actor:IsA(dynClass)
end

local function pathOf(obj)
    return obj:GetFullName():match("%S+%s+(%S+)")
end

-- A portable module (petrol tank, battery) dropped from the inventory is a module
-- actor, not a dynamic mesh: it never reached the other game, so carrying it and
-- its level went nowhere (2026-11-21).
-- Asked by what the actor has, not by its class's name: "BP_Module_" was the
-- list, and a human seed, plant seeds and beds, ore, crates, carts and wall sockets
-- a player laid down were seen by nobody else (drop test over all items,
-- 2026-12-19). Flying Angels carry a module component too, were sent as drops
-- and multiplied between the games (0.2.12, 2026-11-21): no pawn is a drop.
local MODULE_CLASS = "/Script/Voyage.VoyageModuleComponent"
-- Never a drop: creatures, vehicles and boats, cables (power.lua), what is held
-- in the hand (gear.lua); a storm volume (weather.lua), a blueprint (build.lua)
-- and the hand hook of a line (power.lua).
local NOT_CLASSES = { "/Script/Engine.Pawn", "/Script/Voyage.ModulesConnectCable", "/Script/Voyage.VoyageEquipmentActor" }
local NOT_COMPONENT = "/Script/Voyage.VoyageWeatherVolume"
local NOT_NAMES = { BP_Location_Fabricator_C = true, BP_Hook_Attachment_C = true }

local function hasComponent(actor, path)
    local c = const(path)
    local comp = c and c:IsValid() and actor:GetComponentByClass(c)
    return comp and comp:IsValid() and true or false
end

-- Built modules sit in a socket or stand still; a dropped one falls free (or was
-- frozen here on a boat this game only follows).
local PLACED_RADIUS = 600
local function looseModule(actor, frozen)
    local root = actor.RootComponent
    local pa = root:GetAttachParent()
    return not (pa and pa:IsValid()) and (frozen or root:IsSimulatingPhysics(FName("None")))
end

-- Kept minimal: it runs for every actor that begins play. Only the path is
-- queued: a UObject kept from a hook until a later tick crashed UE4SS when Lua
-- collected it.
-- After a world change the hook is still registered while the next world
-- loads; what begins play then is the save's, never a drop. Taken for drops,
-- the host sent 5 carbon fibre from the reloaded world and the guest made them
-- a second time (2026-11-21).
local loaded, held = false, false
function M.pause() loaded, held = false, true end
-- What an actor's class is to this hook, by the class's address (P27):
-- "dyn" a dynamic mesh actor, "mod" one with a module component, "item" any
-- other the game saves (a seed, ore, a cart: an item if the game knows one for
-- it, examine), "none" neither. Most actors that stream in are none, and asking
-- each time was three calls more per actor.
local classVerdict = {}
local function verdictOf(actor)
    local cls = actor:GetClass()
    local addr = cls:GetAddress()
    local v = classVerdict[addr]
    if v then return v end
    if isDynamic(actor) then
        v = "dyn"
    else
        v = NOT_NAMES[cls:GetFName():ToString()] and "none" or nil
        for _, path in ipairs(NOT_CLASSES) do
            local c = const(path)
            if not v and c and c:IsValid() and actor:IsA(c) then v = "none" end
        end
        v = v or (hasComponent(actor, MODULE_CLASS) and "mod")
            or (hasComponent(actor, PERSIST_CLASS) and not hasComponent(actor, NOT_COMPONENT) and "item") or "none"
    end
    classVerdict[addr] = v
    return v
end

-- What this player puts out of the backpack gets the speed of the player's own body from the
-- game, as its physics has it in that very frame. Of a body carried by a boat under way that
-- number jumps with each uneven frame: at 1340 cm/s the canisters got 1338, 961, 674 and, after
-- a short standstill, 4740, and that one flew 12 m towards the bow. What the hull does there and
-- how the player walks over the deck are known exactly: that instead.
-- comp: the outlet of the backpack, just asked for its speed (machines.lua has the hook).
-- Only for who stands on that boat or jumps from its deck. Who stands on a pier as a boat goes
-- by is in its bounds as well.
M.TOSS = { MOST = 900, FALLING = 3, WITH = 150 }        -- cm/s; EMovementMode; cm/s
function M.TOSS.steady(comp)
    local pawn, owner = localPC().Pawn, comp:GetOwner()
    if not (pawn and pawn:IsValid() and owner and owner:IsValid()) or owner:GetAddress() ~= pawn:GetAddress() then return false end
    local l = comp:K2_GetComponentLocation()
    local key = package.loaded.boat and package.loaded.boat.deckKey()
    local _, at = props.boatAt(l)
    if not key or at ~= key then return false end
    local h = props.hullSpeedAt(l)
    local cm = h and pawn.CharacterMovement
    if not (cm and cm:IsValid()) then return false end
    local u = cm.Velocity
    -- The walk is against the deck, and so is a jump off it (boat.lua, setImpart). But who jumps
    -- at a wall has the wall's own speed for a moment (own.offWall there): that is nobody's walk.
    local x, y = u.X, u.Y
    if x * x + y * y > M.TOSS.MOST ^ 2 or cm.MovementMode == M.TOSS.FALLING and (x - h.X) ^ 2 + (y - h.Y) ^ 2 < M.TOSS.WITH ^ 2 then x, y = 0, 0 end
    comp.SpawnSettings.LinearVelocity = { X = h.X + x, Y = h.Y + y, Z = h.Z + u.Z }
    return true
end

-- A drop on a boat this game only follows (moved by the mod every frame)
-- was flung metres away within one tick and lost. It is frozen where it
-- appeared; the copy in the game that moves the boat falls on its steady
-- boat and this one follows it (props.watch there, weld at the end).
-- Asked in the order of what each question costs, for this runs in the hook
-- for every loose piece that begins play (thousands as a world loads around a
-- far player): nothing is frozen off a boat, so the place is tested against
-- the boats first; then the own player's distance; the machines only where
-- the answer depends on them. They used to be asked first, for every piece:
-- some five game calls per machine, and a full scan when their list was due.
-- Its place is kept as seen from the boat (frozenAt): it may wait two seconds for its save id, and
-- put back then where it had appeared in the world it lay 29 m behind a boat at 50 km/h.
local function frozenAt(f)
    local ok, l, r = pcall(function()
        local b = f.key and require("boat").find(f.key)
        if not b then return nil end
        local tf, kml = b:GetTransform(), const(KML)
        return kml:TransformLocation(tf, f.on), kml:TransformRotation(tf, f.turn)
    end)
    if ok and l and r then return { X = l.X, Y = l.Y, Z = l.Z }, Rot(RotP(r) or 0, r.Yaw or 0, r.Roll or 0) end
    return f.loc, f.rot
end

local function freezeOnFollowedBoat(actor, entry)
    local l = actor:K2_GetActorLocation()
    if not props.onBoat(l) then return end
    local pawn = localPC().Pawn
    local p = pawn and pawn:IsValid() and pawn:K2_GetActorLocation()
    local near = p and math.sqrt((l.X - p.X) ^ 2 + (l.Y - p.Y) ^ 2 + (l.Z - p.Z) ^ 2) <= DROP_RADIUS
    -- A machine's output appears wherever the player is; on the
    -- following boat it bounced around (2026-11-16).
    local machine, asked = nil, false
    if not near then
        machine, asked = M.machines and M.machines.nearMachine(l, MACHINE_RADIUS), true
        if not machine then return end
    end
    local b = props.deckBoat(l, actor)
    if not b or props.ownsPhysicsAt(l) then return end
    if not asked then machine = M.machines and M.machines.nearMachine(l, MACHINE_RADIUS) end
    if machine and M.machines.runsJob(machine) then
        entry.hide = true
        props.hideOutput(actor)
    end
    still.off(actor.RootComponent)
    local r = actor:K2_GetActorRotation()
    -- What a player drops falls from where it came out, in the game that moves the boat.
    if machine then
        local okF, floor = pcall(onFloor, actor, l)
        if okF and floor and floor.Z < l.Z then l = floor end
    end
    local f = { loc = { X = l.X, Y = l.Y, Z = l.Z }, rot = Rot(RotP(r) or 0, r.Yaw or 0, r.Roll or 0) }
    entry.frozen = f
    pcall(function()
        local tf, kml = b:GetTransform(), const(KML)
        local on, turn = kml:InverseTransformLocation(tf, f.loc), kml:InverseTransformRotation(tf, f.rot)
        f.on, f.turn = { X = on.X, Y = on.Y, Z = on.Z }, Rot(RotP(turn) or 0, turn.Yaw or 0, turn.Roll or 0)
        f.key = require("boat").keyOf(b)
    end)
end

-- A copy spawned on a boat must not push anything until claimForPeer decides,
-- one or more ticks later. Holding it at BeginPlay (query only) may not last:
-- the game goes on setting the piece up after that. Fastened to the hull
-- without physics such a copy has no give, and an anchored boat was thrown 6
-- degrees over as one came out over an earlier piece in the outlet (user
-- 2026-12-15; in the host logs of 12-15 December 41 of 964 outputs with an
-- earlier piece there went with a jolt, none of 68 with a free outlet). So the
-- hold is put right after the spawn call and the whole actor is without
-- collision until the claim, which checks the hold once more.
-- The actor's collision must be on for the read: off, it may read as 0.
local function holdCopy(p, actor, when)
    if not (p.boat and alive.of(actor)) then return end
    local root = actor.RootComponent
    local ok, was = pcall(function() return root:GetCollisionEnabled() end)
    if p.held and ok and was == 1 then return end
    log.debug("copy on the boat: held %s, collision %s %s, held again", tostring(p.held), tostring(was), when)
    local okH, held = pcall(props.holdOnBoat, root, p.boat)
    p.held = okH and held or p.held
end

-- Collision back on, with the hold checked: before the copy is placed or left.
local function showCopy(p, actor, when)
    if not p.off then return end
    p.off = nil
    pcall(function() actor:SetActorEnableCollision(true) end)
    holdCopy(p, actor, when)
end

local function onBeginPlay(ctx)
    if not armed or not loaded then return end
    local actor = ctx:get()
    -- Test bench spies get every actor: a second BeginPlay hook never fired.
    if M.spy then M.spy(pathOf(actor)) end
    local okV, verdict = pcall(verdictOf, actor)
    if not okV or verdict == "none" then return end
    -- Something with a save id came into the world: props' index pass may
    -- find what it missed (P18). No game call. (This hook is registered
    -- once, arm(): twice, every count would double.)
    pcall(props.noteBegin)
    local entry = queueEntry({ module = verdict == "mod", other = verdict ~= "dyn", actor = actor })
    if spawning then
        -- The copy of another player's drop: never crafted, never an own drop,
        -- and ocean.lua must not take it for new loot before it is linked.
        entry.pending = spawning
        spawning.bound = true
        -- The path is read here only: it is of no use for any other actor,
        -- and its full name was asked of every one that began play.
        props.claimedPaths[pathOf(actor)] = true
        -- On a boat: held to it at once, not a fixed block in the hull's way.
        if spawning.boat then
            pcall(function() spawning.held = props.holdOnBoat(actor.RootComponent, spawning.boat) end)
            spawning.actor = actor
        end
        queue[#queue + 1] = entry
        return
    end
    if now() - lastCrafting < 1.5 then
        entry.crafted = now()
        queue[#queue + 1] = entry
        return
    end
    -- What stands still is not frozen: a module stays where it was put.
    if not entry.other or looseModule(actor) then pcall(freezeOnFollowedBoat, actor, entry) end
    queue[#queue + 1] = entry
end

local function itemOf(actor)
    local ok, item = pcall(function() return actor.CurrentVisualizeItem end)
    if ok and item and item:IsValid() then return item end
    local utils = const(UTILS)
    ok, item = pcall(function() return utils:FindItemForActor(actor) end)
    if ok and item and item:IsValid() then return item end
end

local function saveId(actor)
    local pc = actor:GetComponentByClass(const(PERSIST_CLASS))
    if not (pc and pc:IsValid()) then return nil end
    local id = pc.PersistentUniqueId
    if not id or id == 0 then return nil end
    return tostring(id), pc
end

local function dist(a, b)
    local dx, dy, dz = a.X - b.X, a.Y - b.Y, a.Z - b.Z
    return math.sqrt(dx * dx + dy * dy + dz * dz)
end

local function f1(v) return string.format("%.1f", v or 0) end

local INV_CLASS = "/Script/Voyage.VoyageBaseInventoryComponent"

-- A dropped stack (a cable roll is one item with the length as its count)
-- keeps its items in the actor's own inventory.
local function inventoryOf(actor)
    local inv = actor:GetComponentByClass(const(INV_CLASS))
    if inv and inv:IsValid() then return inv end
end

-- A single-use module or a loot actor carries no inventory component of its own;
-- indexing nil put an error into the report log on every such drop (0.2.44, host
-- and guest). One piece of junk is one piece.
local function countOf(actor, item)
    local inv = inventoryOf(actor)
    if not inv then return 1 end
    local ok, n = pcall(function() return inv:GetNumItems(item) end)
    return (ok and n and n > 0) and n or 1
end

-- The item's own state (weapon wear and attachments, charge) lies as bytes in
-- its inventory slot. Copies spawned without it were sometimes recycled into
-- materials when picked up (todo 21/11). Sent as hex with the drop.
-- SetSlotData with a byte list from Lua crashed the game (UE4SS 4, even 8
-- bytes; bench 2026-11-22), so the receiver writes into the slot's own array.
local function firstSlot(inv)
    for i = 0, 40 do if inv:IsSlotOccupied(i) then return i end end
end

local function stateOf(actor)
    local inv = inventoryOf(actor)
    local slot = inv and firstSlot(inv)
    if not slot then return "", "" end
    local o = {}
    if not inv:GetSlot(slot, o) then return "", "" end
    local d = (o.OutItemData or o).Data
    local hex = {}
    local raw = d.ItemData
    if type(raw) == "table" then
        for _, v in ipairs(raw) do hex[#hex + 1] = string.format("%02x", type(v) == "number" and v or v:get()) end
    else
        raw:ForEach(function(_, v) hex[#hex + 1] = string.format("%02x", v:get()) end)
    end
    if #hex == 0 then return "", "" end
    return table.concat(hex), tostring(d.Flags)
end

-- The slot's ItemDataMap (a petrol backpack's fuel), boxes.mapEncode.
local function mapOf(actor)
    local inv = inventoryOf(actor)
    if not inv then return "" end
    local out
    inv.Items:ForEach(function(_, v)
        if out then return end
        out = require("boxes").mapEncode(v:get().Data)
    end)
    return out or ""
end

local function applyState(actor, hex, flags, map)
    local n = 0
    inventoryOf(actor).Items:ForEach(function(_, v)
        if n > 0 then return end
        local data = v:get().Data
        if map and map ~= "" then pcall(require("boxes").mapWrite, data, map) end
        local arr = data.ItemData
        local i = 0
        for h in hex:gmatch("%x%x") do
            i = i + 1
            arr[i] = tonumber(h, 16)
        end
        if tonumber(flags) then data.Flags = tonumber(flags) end
        n = arr:GetArrayNum()
    end)
    return n
end

-- Copies without physics waiting for the sender's rest message. One never put
-- down (the message lost, or taken by another item with the same save id)
-- gets its place by the same rules as a rest after WAIT_FOR_REST.
-- h: the DLL's handle for the copy (native.keep; nil without the DLL), id:
-- the dropper's id for it, t: when it began to wait.
local waiting = {}          -- { path, untilT, h, id, t }
-- The other game's machine output, let fall here one by one (MACHINE_GAP apart).
local machineQueue, lastMachineDrop = {}, -100
local MACHINE_GAP = 0.6

-- Output fastened at the outlet while the boat was under way: it falls once
-- the boat lies still. Until now it hung there for good (user 2026-12-15).
local underway = {}         -- { path, id, boat (piecekeep.ref) }
local underwayAt = -100
local boatMoving            -- below

local function releaseUnderway()
    if #underway == 0 or now() - underwayAt < 1 then return end
    underwayAt = now()
    for i = #underway, 1, -1 do
        local u = underway[i]
        local boat = piecekeep.deref(u.boat)
        if not boat then
            table.remove(underway, i)
            piecekeep.drop(u.boat)
        elseif not boatMoving(boat) then
            table.remove(underway, i)
            local a = StaticFindObject(u.path)
            local root = alive.of(a) and a.RootComponent
            local pa = alive.of(root) and root:GetAttachParent()
            local on = alive.of(pa) and pa:GetOwner()
            -- Still where the mod fastened it: not picked up, welded elsewhere
            -- or carried by another player since, and the boat still this game's.
            if alive.of(on) and on:GetAddress() == boat:GetAddress() and not props.remoteOf(u.id)
                and props.ownsPhysicsAt(root:K2_GetComponentLocation()) then
                machineQueue[#machineQueue + 1] = { path = u.path, id = u.id, held = true, boat = u.boat }
            else
                piecekeep.drop(u.boat)
            end
        end
    end
end

local function release(m)
    local a = StaticFindObject(m.path)
    local root = a and a:IsValid() and a.RootComponent
    if not (root and root:IsValid()) then piecekeep.drop(m.boat) return end
    -- Waiting its turn the boat set off: fastened until it lies still again.
    local boat = piecekeep.deref(m.boat)
    if boat and not m.hand and boatMoving(boat) and props.fastenOnBoat(root, boat) then
        piecekeep.set(root, m.id, "hold", boat)
        underway[#underway + 1] = { path = m.path, id = m.id, boat = m.boat }
        return
    end
    piecekeep.drop(m.boat)
    if not m.hand then lastMachineDrop = now() end
    if m.held then props.unfasten(root) end
    root:SetSimulatePhysics(true)
    -- With the boat's own speed, as the game throws one out: without it a piece
    -- stood still in the world while the deck sailed on under it.
    if m.hand and boat then root:SetPhysicsLinearVelocity(boat:GetVelocity(), false, FName("None")) end
    root:WakeAllRigidBodies()
    piecekeep.set(root, m.id, "fall", m.hand and boat)
    if m.hand then props.watch(m.id, root) return end
    local l = root:K2_GetComponentLocation()
    following[#following + 1] = followEntry({ comp = root, id = m.id, untilT = now() + FOLLOW_SECONDS, still = 0,
        start = { X = l.X, Y = l.Y, Z = l.Z }, nudges = 0 })
end

-- One of a machine's per MACHINE_GAP, and one a tick of each player who drops by hand:
-- the player's output throws out ten a second and looks at nothing in its way (radius
-- 0, read 2027-01-01). One per gap, 560 boxes hung in the air for minutes.
local function releaseMachineOutput()
    releaseUnderway()
    local due, lanes, rest = {}, { machine = now() - lastMachineDrop < MACHINE_GAP }, {}
    for _, m in ipairs(machineQueue) do
        local lane = m.hand or "machine"
        if lanes[lane] then rest[#rest + 1] = m else lanes[lane] = true due[#due + 1] = m end
    end
    for i = #machineQueue, 1, -1 do machineQueue[i] = rest[i] end
    for _, m in ipairs(due) do release(m) end
end
local WAIT_FOR_REST = FOLLOW_SECONDS + 10

-- Another game's machine output this game lets fall stood still in the fabricator's
-- outlet for a moment: taken as its rest, it was fastened there in every game and
-- hung in the outlet (user 2026-12-10). Still within NUDGE_NEAR of where it came
-- out, it is pushed out, away from the machine and down, up to NUDGE_TRIES times.
local NUDGE_NEAR, NUDGE_TRIES, NUDGE_SPEED = 60, 3, 150
function M.nudgeOutput(f, l)
    if f.nudges >= NUDGE_TRIES or dist(l, f.start) >= NUDGE_NEAR then return false end
    f.nudges = f.nudges + 1
    local dx, dy = 0, 0
    pcall(function()
        local m = require("machines").nearMachine(l, 400)
        local a = m and StaticFindObject(m.actor)
        local c = a and a:IsValid() and a:K2_GetActorLocation()
        if c then
            local h = math.sqrt((l.X - c.X) ^ 2 + (l.Y - c.Y) ^ 2)
            if h > 1 then dx, dy = (l.X - c.X) / h, (l.Y - c.Y) / h end
        end
    end)
    pcall(function()
        f.comp:SetPhysicsLinearVelocity({ X = dx * NUDGE_SPEED, Y = dy * NUDGE_SPEED, Z = -NUDGE_SPEED }, false, FName("None"))
        f.comp:WakeAllRigidBodies()
    end)
    log.debug("machine output %s stands still in the outlet, pushed out (%d)", tostring(f.id), f.nudges)
    return true
end

-- The copy of a waiting entry at the end of its wait, or nil when it is
-- gone. Most are gone by then (picked up, merged, ground), and each was
-- looked up by a path that no longer exists: 154 such lookups in one session,
-- 14-19 ms each, several in one tick after a burst of drops (ticks of 94 ms).
-- A gone that came for it since says so without any lookup, the DLL's handle
-- says so at once; only without the DLL is the path asked, once, as before.
local function orphanOf(w)
    local gone = w.id and props.goneSince and props.goneSince(w.id)
    if gone and gone >= w.t then
        native.release(w.h)
        return nil
    end
    if w.h then
        local a = native.get(w.h)
        native.release(w.h)
        return a
    end
    return StaticFindObject(w.path)
end

-- True when the game itself fastened this new piece as it made it: built
-- from a blueprint (the game's own tag on what a blueprint turns into,
-- BP_Location_Fabricator) and hanging on what the blueprint stood on (the
-- game welds it there, AttachSpawnedActor). Such a piece stands where it was
-- built, in the air too. Sent as a drop that comes to rest, every other game
-- laid it there with physics and it fell: a player built 24 stair plates up to
-- 53 m high that only that player saw (reports 20261219-211712 and -212019,
-- "rests with the owner, lies here with physics" for each).
function M.builtOn(actor)
    local root = actor.RootComponent
    if not (alive.of(root) and alive.of(root:GetAttachParent())) then return false end
    local tags = actor.Tags
    for i = 1, #tags do
        if tags[i]:ToString() == "Fabricated" then return true end
    end
    return false
end

-- Is this piece, whose rest message never came, left frozen by the mod: no
-- physics and fastened to nothing. Not one that one of the game's snap sockets
-- took in meanwhile (a continuity token on its pedestal stands so on purpose:
-- the host "put down" the locked token, user 2026-12-19, 01:18:56).
--
-- Nor one a player still moves (id: its name on the wire; props.remoteOf: its
-- poses are coming in). A piece of the level a player lifts is a drop too,
-- and it is carried for as long as the player likes: a house plant a guest
-- carried for 27 s got physics at the host after 25 ("never came to rest, put
-- down here"), while the host went on placing it at the guest's hand every
-- frame for another 11 s. In the second the guest's came to rest on a
-- pedestal and the host's copy got its collision back, the game broke the
-- copy (OnDestructed; report 20261220-003813, "he put two plants on the
-- pillars, I see only the left one"). Concluded, not watched: placing a body
-- by teleport keeps its speed, so it fell faster and faster on the spot and
-- hit the pedestal at that speed. Such a stream ends in a rest or is taken
-- over here, and either puts the piece down.
function M.orphanLoose(root, id)
    if id and props.remoteOf and props.remoteOf(id) then return false end
    return alive.of(root) and not root:IsSimulatingPhysics(FName("None")) and not alive.of(root:GetAttachParent())
        and not (props.heldBySocket and props.heldBySocket(root)) or false
end

local function putDownOrphans()
    for i = #waiting, 1, -1 do
        local w = waiting[i]
        if now() > w.untilT then
            table.remove(waiting, i)
            local a = orphanOf(w)
            -- alive.of throughout: the lookup, the root and the parent can each be a
            -- null object, on which IsValid itself threw ("UObject instance is
            -- nullptr" from here in a session's log).
            if alive.of(a) then
                -- Taken into an inventory over there, the copy here was destroyed but is
                -- found until the next garbage collection: twelve such pieces were "put
                -- down" a second apart after the guest picked them up (2026-12-10).
                local okD, dying = pcall(function() return a:IsActorBeingDestroyed() end)
                local root = not (okD and dying) and a.RootComponent
                if M.orphanLoose(root, w.id) then
                    local l = root:K2_GetComponentLocation()
                    if props.onBoat(l) then props.weldOnBoat(root, l)
                    else root:SetSimulatePhysics(true) end
                    log("drop from others: %s never came to rest, put down here", w.path:match("[^.]+$"))
                end
            end
        end
    end
end

-- Machine output queued to fall stood frozen and unattached in the world while the
-- boat drove on: the hull hit it, pitched 20 degrees and stuck until the output was
-- picked up (user 2026-11-27, Zanek31 2026-11-24). Under way it is fastened instead.
local MOVING_SPEED = 50
boatMoving = function(b)
    if not (b and b:IsValid()) then return false end
    local v = b:GetVelocity()
    return v.X * v.X + v.Y * v.Y > MOVING_SPEED * MOVING_SPEED
end

-- Returns true when the actor is the copy of another player's drop.
-- bound: the pending drop this actor was spawned for (onBeginPlay saw it begin
-- play inside the spawn call); only that one is taken then. Without it the copy
-- is found by item and place as before, among the pendings no actor is tied to.
-- A fruit that hangs on another game's tree ("t" drop, ocean.lua): hung on
-- this game's copy of that tree, the way the tree's own blueprint hangs one
-- (the save system's attach, no physics), at the size it has there. Fastened
-- like that the game treats it as its own: an unripe one cannot be touched,
-- and one pulled off ends here and comes to the puller as a loose fruit, which
-- takes it off the owner's tree through its removal (props.lua). Left loose
-- (as a "w" drop until 2026-12-21) the copy fell off the branch full size, and
-- lifting it pulled the fruit off the owner's tree, into the owner's backpack
-- (reports 20261221-212837 and -213026).
-- The copy of a fruit whose tree is not loaded here yet (this player is far
-- off while the fruit comes) waits in M.HUNG.waiting and is hung once the
-- tree is: left loose it could be lifted, which pulls the fruit off the
-- owner's tree. No end to the wait but the copy's own: it lasts as long as
-- the fruit does. Asked every SECONDS, only while a copy waits.
M.HUNG = { SECONDS = 5, waiting = {}, at = -100 }

-- This game's actor of the tree the drop names.
function M.HUNG.tree(p)
    if (p.tree or "") == "" then return nil end
    local ok, t = pcall(function()
        local pc = props.findById(p.tree)
        local a = pc and pc:IsValid() and pc:GetOwner()
        return a and a:IsValid() and a or nil
    end)
    return ok and t or nil
end

function M.HUNG.hang(actor, root, p, tree)
    pcall(still.off, root)
    local okA, hung = false, false
    if tree then okA, hung = pcall(function() return require("persist").attach(actor, tree.Root) end) end
    if p.scale then pcall(function() root:SetWorldScale3D({ X = p.scale, Y = p.scale, Z = p.scale }) end) end
    if okA and hung then
        log.debug("drop from player %s: fruit %s hung on tree %s, size %.2f", tostring(p.from), p.peerId, p.tree, p.scale or 1)
        return true
    end
    if p.waits then return false end
    -- It stays in the air where it hangs in the other game.
    log("drop from player %s: fruit %s is not hung on a tree here yet (tree %s: %s), left in its place without physics", tostring(p.from),
        p.peerId, p.tree ~= "" and p.tree or "not named", tree and "the game refused" or "not found")
    if p.tree ~= "" then
        p.waits = true
        M.HUNG.waiting[#M.HUNG.waiting + 1] = queueEntry({ actor = actor, p = p })
    end
    return false
end

-- From M.tick: the copies whose tree was not here.
function M.HUNG.retry()
    if #M.HUNG.waiting == 0 or now() - M.HUNG.at < M.HUNG.SECONDS then return end
    M.HUNG.at = now()
    for i = #M.HUNG.waiting, 1, -1 do
        local e = M.HUNG.waiting[i]
        local ok, done = pcall(function()
            local actor = e.actor
            if not alive.of(actor) then return true end
            local tree = M.HUNG.tree(e.p)
            if not tree then return false end
            if e.p.treeRel then
                actor:K2_SetActorLocationAndRotation(const(KML):TransformLocation(tree:GetTransform(), e.p.treeRel), e.p.rot, false, {}, true)
            end
            return M.HUNG.hang(actor, actor.RootComponent, e.p, tree)
        end)
        if not ok then log.error("drop error (fruit copy): %s", tostring(done)) end
        if not ok or done then table.remove(M.HUNG.waiting, i) end
    end
end

local function claimForPeer(actor, item, loc, bound)
    for i, p in ipairs(pendingPeer) do
        local hit
        if bound then hit = p == bound
        else hit = not p.bound and (not item or p.item == pathOf(item)) and dist(loc, p.loc) < MATCH_RADIUS end
        if hit then
            table.remove(pendingPeer, i)
            local id, pc = saveId(actor)
            -- The boat sailed on between spawn and claim: placed where it was, the
            -- copy stood frozen in the world ahead of the hull (user 2026-11-27).
            local pb = p.boat
            if pb then
                p.loc = const(KML):TransformLocation(pb:GetTransform(), p.rel)
            end
            -- A fruit hangs where its tree stands in this game.
            local tree = p.hung and M.HUNG.tree(p) or nil
            if tree and p.treeRel then
                pcall(function() p.loc = const(KML):TransformLocation(tree:GetTransform(), p.treeRel) end)
            end
            actor:K2_SetActorLocationAndRotation(p.loc, p.rot, false, {}, true)
            if id then props.alias(p.peerId, id, pc) end
            props.claimedPaths[pathOf(actor)] = true
            if p.world and props.worldLoot then props.worldLoot[pathOf(actor)] = true end
            -- This game moves the boat: the dropper froze its drop; this copy
            -- falls and is streamed back until it rests, then welded there.
            -- With more than two players the games that neither dropped it nor
            -- move the boat do what the dropper does (weld a frozen one, else
            -- wait for the stream): the branches below ask only "do I move the
            -- boat", which props.ownsPhysicsAt must answer yes to in one game.
            -- Ocean trash the host found is never the boat's: floating under the hull
            -- it was welded into it and threw the boat over (2026-11-19).
            local root = actor.RootComponent
            -- Without collision since the spawn (holdCopy): back on, query only.
            showCopy(p, actor, "at the claim")
            -- Held on the boat since the spawn: let go before it gets physics.
            local function free() if p.held then props.unfasten(root) else props.canBeCarried(actor) end end
            if p.hung then
                free()
                actor.bSimulatePhysics = false      -- it hangs, also when the game builds its mesh anew
                M.HUNG.hang(actor, root, p, tree)
            elseif props.weldWaits(p.peerId) then
                -- Built and fastened over there, and the line that says so is here already
                -- (props.claimed, below, puts it there): it neither falls nor waits for a rest.
                free()
            elseif p.world then
                free()
                pcall(function() root:SetSimulatePhysics(true) end)
                pcall(piecekeep.set, root, p.peerId, "fall")
            elseif p.machineOut and boatMoving(p.boat) and props.fastenOnBoat(root, p.boat) then
                -- The other game shows its copy only once told where this one lies.
                props.sendProp(p.peerId, root, nil, true)
                net.send("rest", p.peerId)
                pcall(piecekeep.set, root, p.peerId, "hold", p.boat)
                underway[#underway + 1] = { path = pathOf(actor), id = p.peerId, boat = piecekeep.ref(p.boat) }
            elseif p.frozen and p.boat and props.ownsBoat(p.boat) then
                -- The boat the dropper named: by this game's outline of it, a box dropped
                -- at the rail was on no boat and hung there for good (2027-01-01).
                -- Falls here like this game's own machine output; streamed until it rests.
                -- One at a time: arriving in a burst, five copies at the outlet at once
                -- got physics together and flew apart (2026-11-19). What a player dropped
                -- by hand falls too: welded where it appeared, a stack hung in the air,
                -- one inside the other (user 2027-01-01).
                pcall(still.off, root)
                machineQueue[#machineQueue + 1] = { path = pathOf(actor), id = p.peerId, held = p.held, boat = piecekeep.ref(p.boat),
                    hand = not p.machineOut and (p.from or 0) or nil }
                if p.held then pcall(piecekeep.set, root, p.peerId, "hold", p.boat) end
            elseif props.onBoat(p.loc) and props.ownsPhysicsAt(p.loc) then
                free()
                pcall(function() root:SetSimulatePhysics(true) end)
                if pb then pcall(function() root:SetPhysicsLinearVelocity(pb:GetVelocity(), false, FName("None")) end) end   -- as in release()
                pcall(piecekeep.set, root, p.peerId, "fall", pb)
                props.watch(p.peerId, root)
            else
                -- Whoever streams it (the dropper, or the game that moves the boat)
                -- sends the rest message that puts it down (settle): no physics
                -- until then, here or on a boat that only follows.
                pcall(still.off, root)
                if p.held then pcall(piecekeep.set, root, p.peerId, "hold", p.boat) end
                waiting[#waiting + 1] = { path = pathOf(actor), untilT = now() + WAIT_FOR_REST,
                    h = native.keep(actor), id = p.peerId, t = now() }
            end
            if (p.record or "") ~= "" then
                local pl = package.loaded.placed
                local okA, done, why = pcall(function() return pl.applyRecord(actor, p.record) end)
                if not (okA and done) then log("drop from others: its record was not set: %s", tostring(okA and why or done)) end
            end
            if p.state ~= "" or p.map ~= "" then
                local okA, n = pcall(applyState, actor, p.state, p.flags, p.map)
                if okA then log.debug("drop from others: state %s", n .. " bytes")
                else log("drop from others: state %s", tostring(n)) end
            end
            -- Read once (P27): topped up, it holds p.count.
            local have = item and countOf(actor, item) or p.count
            if p.count > have then
                local ok, err = pcall(function() inventoryOf(actor):AddItems({ [item] = p.count - have }, true, true, 0) end)
                if not ok then log.error("drop from others: could not top up count: %s", tostring(err)) end
                if ok then have = p.count end
            end
            if log.debugOn then
                log.debug("drop from player %s: %s as %s (id %s = their %s), count %d of %d%s", tostring(p.from), p.item, actor:GetFullName(),
                    tostring(id), p.peerId, have, p.count, p.machineOut and ", machine output" or "")
            end
            pcall(props.claimed, p.peerId)
            return true
        end
    end
    return false
end

-- Walking into a new area or a burst of spawns queued hundreds of new items,
-- each examined in full with every machine looked up by path: 50-340 ms
-- stalls several times a minute (2026-11-24). Far items are dropped early
-- when no drop from the other player is due, and the queue has a budget.
local EXAMINE_BUDGET = 0.004
local machineSpots, machineSpotsAt = {}, -100
local MACHINE_FASTEST, MACHINE_FRESH = 3000, 0.1      -- cm/s, s

-- How far the actor is from the player: to its origin, and for a big one whose
-- origin is past DROP_RADIUS to the nearest point of its bounds. A shipping
-- container's origin lies metres from where it was laid down (drop test
-- 2026-12-19). Only for a thing new in this session: a container of the world
-- that streams in is no drop.
local BIG_RADIUS = 2000
local function fromPlayer(actor, loc, pawnLoc)
    local d = dist(loc, pawnLoc)
    if d <= DROP_RADIUS or d > BIG_RADIUS then return d end
    local pl = package.loaded.placed
    if not (pl and pl.fromSave(actor) == false) then return d end
    local o, x = {}, {}
    actor:GetActorBounds(true, o, x, false)
    local c, h = (o.X and o) or o.Origin, (x.X and x) or x.BoxExtent
    if not (c and c.X and h and h.X) then return d end
    local function off(a, b, e) return math.max(math.abs(a - b) - e, 0) end
    local dx, dy, dz = off(c.X, pawnLoc.X, h.X), off(c.Y, pawnLoc.Y, h.Y), off(c.Z, pawnLoc.Z, h.Z)
    return math.min(d, math.sqrt(dx * dx + dy * dy + dz * dz))
end

-- What an own decoy has just become, wherever that lies.
local function spentDecoy(loc)
    local thrown = package.loaded.thrown
    return thrown ~= nil and thrown.spentAt(loc)
end

local function farFromEverything(loc, actor)
    -- Only a drop due near this place counts (it was: any drop due anywhere,
    -- which with seven other players is most of the time), and only one whose
    -- copy is still looked for by place.
    for _, p in ipairs(pendingPeer) do
        if not p.bound and dist(loc, p.loc) < MATCH_RADIUS then return false end
    end
    local pawn = localPC().Pawn
    if not (pawn and pawn:IsValid()) then return false end
    if fromPlayer(actor, loc, pawn:K2_GetActorLocation()) <= DROP_RADIUS or spentDecoy(loc) then return false end
    if M.machines then
        local function look()
            machineSpotsAt = now()
            local ok, spots = pcall(M.machines.positions)
            machineSpots = ok and spots or {}
        end
        local function nearest()
            local best = math.huge
            for _, m in ipairs(machineSpots) do best = math.min(best, dist(loc, m)) end
            return best
        end
        if now() - machineSpotsAt > 1 then look() end
        -- The machines of a boat under way are up to a second's way from where they were looked up
        -- (9 m/s: past the radius; what the fabricator put out with its player a few steps off was
        -- taken for the world's and not told): one that may have come here is looked up again.
        local d, age = nearest(), now() - machineSpotsAt
        if age > MACHINE_FRESH and d < MACHINE_RADIUS + age * MACHINE_FASTEST then
            look()
            d = nearest()
        end
        if d < MACHINE_RADIUS then return false end
    end
    return true
end

-- When something last left an inventory of the own player (M.tick: the DLL
-- hears the game say so). The game's own word that a thing standing there was
-- put down by this player, not made by the world.
local handedAt = -100
local HANDED_BEFORE, HANDED_AFTER = 4, 1      -- s: the thing may take a while to load
function M.handed() handedAt = now() end

-- Why a thing that is no plain item actor is not this player's drop; "retry"
-- while its id is not known yet; nil: it may be one.
local function notMine(entry, actor)
    local okP, parent = pcall(function() return actor:GetParentActor() end)
    if okP and parent and parent:IsValid() then return "a part of another thing" end
    local id = saveId(actor)
    if id and (props.isCopy(id) or props.isOwnNew(id)) then return "known already" end
    local pl = package.loaded.placed
    local saved = pl and pl.fromSave(actor)
    if saved then return "from the save" end
    if not id or saved == nil then
        return now() - entry.t < 2 and "retry" or "without an id of this session"
    end
end

local function examine(entry)
    if entry.crafted then
        if entry.known == nil and alive.of(entry.actor) and props.recorded then
            local id = saveId(entry.actor)
            if id then entry.known = props.recorded(id) == true end
        end
        if now() - entry.crafted < CRAFT_WAIT then return "retry" end
        entry.crafted = nil
        entry.t = now()
    end
    -- The actor itself, not a lookup by name: a name that no longer exists
    -- took about 40 ms to fail, and a world loaded around a far player
    -- (peers.streamTick) queues thousands of loose pieces (upstream 0.2.51).
    local actor = entry.actor
    if not alive.of(actor) then return end
    entry.t = entry.t or now()
    if not (actor and actor:IsValid() and (entry.other or isDynamic(actor))) then return end
    -- What a player takes apart flies to them (the game's own pull, 3 s at most). Frozen
    -- on a boat another game moves it stayed beside the guest who did it (2027-01-02).
    if entry.frozen and props.flies(actor, (frozenAt(entry.frozen))) then
        if entry.hide then
            actor:SetActorEnableCollision(true)
            props.revealOutput(actor, "taken apart")
        end
        entry.frozen, entry.hide = nil, nil
    end
    -- Asked as soon as it has an id: a save meanwhile may make a new one known too.
    if entry.known == nil and not entry.pending and not entry.adopted and props.recorded then
        local id = saveId(actor)
        if id then entry.known = props.recorded(id) == true end
    end
    if not entry.frozen and not entry.pending and farFromEverything(actor:K2_GetActorLocation(), actor) then return end
    local item = itemOf(actor)
    -- An egg sack spawned for the host's never gets CurrentVisualizeItem, so
    -- it was never linked and the guest removed it as its own (2026-11-17).
    -- Without an item it is matched by place alone.
    if not item then
        if now() - entry.t < 1 then return "retry" end
        if not claimForPeer(actor, nil, actor:K2_GetActorLocation(), entry.pending) then
            log("drop without item: %s", actor:GetFullName())
            if entry.pending then showCopy(entry.pending, actor, "left unlinked") end
            -- Never sent, so nothing answers: fastened here like any frozen drop.
            if entry.frozen then
                props.weldOnBoat(actor.RootComponent, actor:K2_GetActorLocation())
                props.revealOutput(actor, "without an item")
            end
        end
        return
    end
    if entry.pending then
        -- Spawned here for another player's drop: linked to exactly that one,
        -- and never sent as a drop of this game (the dropper would get it back
        -- as a second item, through every other game).
        -- The save id comes a moment after BeginPlay, and claimForPeer reads it
        -- once: claimed without it, the copy was never linked. Waited for here
        -- (its pending lasts BOUND_TIMEOUT).
        if not saveId(actor) and now() - entry.t < 2 then return "retry" end
        if not claimForPeer(actor, item, actor:K2_GetActorLocation(), entry.pending) then
            log("drop from others: copy %s no longer belongs to any pending drop", actor:GetFullName())
            showCopy(entry.pending, actor, "left unlinked")
        end
        return
    end
    -- (What was built hangs on the boat already, in its place.)
    local okO, standing = pcall(M.builtOn, actor)
    if entry.frozen and not (okO and standing) then
        pcall(function()
            still.off(actor.RootComponent)
            local at, turned = frozenAt(entry.frozen)
            actor:K2_SetActorLocationAndRotation(at, turned, false, {}, true)
        end)
    end
    local loc = actor:K2_GetActorLocation()
    -- The same wait for a copy found by item and place (PENDING_TIMEOUT is longer).
    if not saveId(actor) and now() - entry.t < 2 then return "retry" end
    if claimForPeer(actor, item, loc) then return end
    -- A fruit this game's tree just made hangs on it: the tree's, never this
    -- player's drop however near the player stands (ocean.lua sends the
    -- leader's and removes a follower's).
    local oc = package.loaded.ocean
    if oc and oc.TREE and oc.TREE.of(actor) then return end
    if entry.other then
        local why = notMine(entry, actor)
        if why == "retry" then return "retry" end
        if why then return end
        local okL, loose = pcall(looseModule, actor, entry.frozen ~= nil)
        -- A module put down from the inventory (the big petrol reserve) stands
        -- still like a built one and was seen only by the one who placed it (user
        -- 2026-11-25; the rule for it was never reached: it asked a field that
        -- nothing set, found by the drop test 2026-12-19). It goes out with its
        -- save record (placed.lua). Built ones are build.lua's: a blueprint or
        -- ghost stood there. What stands still and is no module is placed.lua's
        -- already.
        if not (okL and loose) then
            local build, pl = package.loaded.build, package.loaded.placed
            if not entry.module or actor.bHidden or not (build and pl) then return end
            if build.claimedNear(loc) then log.debug("module at a blueprint, build.lua's: %s", actor:GetFullName()) return end
            local pawn = localPC().Pawn
            if not (pawn and pawn:IsValid()) or dist(loc, pawn:K2_GetActorLocation()) > PLACED_RADIUS then return end
            if handedAt < entry.t - HANDED_BEFORE then
                if now() - entry.t < HANDED_AFTER then return "retry" end
                log.debug("new module beside the player, nothing left the inventory, not sent: %s", actor:GetFullName())
                return
            end
            if pl.take(actor) then log.debug("put down %s: sent with its record", actor:GetFullName()) end
            return
        end
    end
    -- (A pending whose copy is tied to it needs no guard: that copy never comes here.)
    for _, p in ipairs(pendingPeer) do
        if not p.bound and dist(loc, p.loc) < MATCH_RADIUS then
            log.warn("unknown actor at pending drop, not sent: %s (%s)", actor:GetFullName(), pathOf(item))
            return
        end
    end
    local pawn = localPC().Pawn
    if not (pawn and pawn:IsValid()) then return end
    local d = entry.module and dist(loc, pawn:K2_GetActorLocation()) or fromPlayer(actor, loc, pawn:K2_GetActorLocation())
    -- Machines: only the game that runs the job hands anything out
    -- (machines.lua), and its output is sent wherever that player is.
    local machine = M.machines and M.machines.nearMachine(loc, MACHINE_RADIUS)
    local mine = machine and M.machines.runsJob(machine)
    if d > DROP_RADIUS and not mine and not spentDecoy(loc) then return end
    -- Loaded again, not dropped: an area coming in around the player (sent home, woken
    -- up elsewhere) had its loot within reach taken for this player's drops, 16 pieces
    -- at once, and every other game made a second one of each. The save's records know
    -- those; a new one they do not know, 25 s on neither (both measured 2026-12-29).
    -- handedAt is no help here: it is set by any inventory, those of the area's own
    -- machines too, as they load.
    if entry.known then
        log.debug("loaded again beside the player, no drop: %s", actor:GetFullName())
        -- On a boat another game moves: its physics went off as it came, and it is told
        -- nobody, so nothing else fastens it.
        if entry.frozen then
            if props.deckBoat(loc, actor) and not props.ownsPhysicsAt(loc) then props.weldOnBoat(actor.RootComponent, loc) end
            if entry.hide then props.revealOutput(actor, "loaded again") end
        end
        return
    end
    -- inv.lua lays the player's worn things on the ground at restore: not drops
    -- for the other games. Only the sending is muted; the test stood at the top
    -- and also threw away the copies of everything the others dropped while this
    -- game loaded (replayed in exactly these seconds), which then stayed
    -- unlinked for good.
    if entry.quiet or (props.dropQuietUntil and os.time() < props.dropQuietUntil) then
        entry.quiet = true
        local qid = saveId(actor)
        if not qid then
            if now() - entry.t < 2 then return "retry" end
            return
        end
        -- It exists in this game only. Its new save id is one the other games
        -- hand out too: picked up, its bare id in "gone" removed whatever carries
        -- that id in every other game. Marked as made here, and its removal is
        -- not sent.
        pcall(props.markOwn, qid)
        pcall(props.suppressGone, qid)
        return
    end
    local id, ownPc = saveId(actor)
    if not id then
        -- The save id may be assigned a moment after BeginPlay.
        if now() - entry.t < 2 then return "retry" end
        log("drop without save id: %s", actor:GetFullName())
        return
    end
    local r = actor:K2_GetActorRotation()
    -- On a boat also its place on the boat: the receiver's boat lies elsewhere (the
    -- follower shows it 0.12 s late), and spawned at the world spot the piece came
    -- inside the hull and the push threw the boat over (2026-11-19, also 0.2.6).
    local bkey, rel = "", nil
    local b = props.deckBoat(loc, actor)
    if b then
        bkey = require("boat").keyOf(b)
        rel = const(KML):InverseTransformLocation(b:GetTransform(), loc)
    end
    local okB, built = pcall(M.builtOn, actor)
    -- Also where it was frozen at its first moment, on a boat this game only follows (told as a
    -- drop, a guest's couch fell and slid off the deck in the host's game, and the guest's own went
    -- after it), and beside a machine that runs here: only a blueprint gives that tag.
    built = okB and built and not entry.adopted
    -- "m": frozen output of this game's machine. The game that moves the boat lets
    -- its copy fall and streams it back (claimForPeer); welded at the outlet in both
    -- games, grinder output hung in the air there (2026-11-19).
    local kind = entry.frozen and (mine and not built and "m" or "f") or ""
    -- Grabbed loose loot (adopt): the others link their own piece at the place.
    if entry.adopted then kind = "a" end
    props.sentDrops[id] = true
    pcall(props.registerOwn, id, ownPc)
    local rawId = id
    id = props.wire(id)
    local okS, hex, flags = pcall(stateOf, actor)
    if not okS then log.error("drop: could not read item state: %s", tostring(hex)) hex, flags = "", "" end
    local okM, map = pcall(mapOf, actor)
    map = okM and map or ""
    -- What is no plain item actor keeps its state in itself, not in an inventory
    -- slot (how far a plant has grown, a human seed's time left).
    local record = entry.other and not mine and package.loaded.placed and package.loaded.placed.recordOf(actor) or ""
    net.send("drop", id, pathOf(item), f1(loc.X), f1(loc.Y), f1(loc.Z), f1(RotP(r)), f1(r.Yaw), f1(r.Roll), countOf(actor, item),
        kind, bkey, rel and f1(rel.X) or "", rel and f1(rel.Y) or "", rel and f1(rel.Z) or "", hex, flags, map, record)
    -- A frozen drop is not streamed: the copy in the game that moves the boat
    -- lands and this one (and every other game's) follows.
    -- On a boat this game moves, it is watched like a let-go crate: streamed
    -- until it rests, then welded there in both games.
    -- A machine's output is not welded: welded into the hull at the outlet,
    -- still moving, the boat leaned until the piece was gone (2026-11-18).
    if entry.frozen then
        -- The game welds a frozen drop into the hull, which fails on the boat this
        -- game only follows (its physics off): the piece hung in the air as the boat
        -- moved on (2026-11-19). Fastened to the hull by the mod instead.
        if b and not props.ownsPhysicsAt(loc) then props.weldOnBoat(actor.RootComponent, loc) end
        if built then props.sendFastened(rawId, actor.RootComponent) end
        if entry.hide and kind == "m" then
            pcall(function() actor:SetActorEnableCollision(false) end)
        elseif entry.hide then
            props.revealOutput(actor, "not the machine's")
        end
    elseif entry.adopted then
        -- In the player's hand: props.lua streams it from here on.
    elseif built then
        -- Not followed to a rest: it does not move, and a rest lays it down
        -- with physics in the other games. Fastened there as here.
        props.sendFastened(rawId, actor.RootComponent)
    elseif b and props.ownsPhysicsAt(loc) and not machine then
        props.watch(id, actor.RootComponent, true)
    else
        M.follow(id, actor.RootComponent)
    end
    if log.debugOn then
        log.debug("dropped %s (id %s = %s, %.0f cm from me, count %d%s)", pathOf(item), rawId, id, d, countOf(actor, item),
            entry.frozen and ", frozen on the boat" or built and ", built and fastened by the game" or "")
    end
end

-- Loose loot the games do not share (user 2026-12-08): what the game lays
-- about as an area loads has no save id, or one each game gave it at its own
-- save, so the same crate or robot body went by another id or none in every
-- game. Carried by one, it was seen by nobody; picked up or recycled by one,
-- it stayed with the others; and the drop sent for it when grabbed made a
-- second one beside theirs. Such a piece is found by item and place instead:
-- the nearest one here showing the same item within a few metres that no
-- other game knows yet (not a copy, not made and sent here, not in the hand).
-- A = a grab ("a" drop, the piece just lifted), W = the host's new world loot
-- ("w" drop, at rest), GONE = a removal (props.lua).
-- The pieces and their places are read once per pass of the mod's loop (CACHE
-- seconds of os.clock, under the loop's 50 ms): the host's new world loot
-- comes in bursts as an area loads, and reading every place of 1700 pieces
-- for each one stalled the frame (ocean.lua's numbers). Never kept longer: a
-- call through an actor the game freed meanwhile crashed it (props.lua).
-- Only the place of a piece that lay still between two readings is kept, at most
-- STILL seconds, by its address (a number, no call through it): nearly all of
-- them lie, and a burst read every place anew in every pass. A piece carried off
-- within that second, or a new one at a freed address, can be missed; one that is
-- found has its place read again in any case.
-- FAR: a lifted piece with none within A is also taken from up to this far when
-- there is no doubt which one it is: the only one of the item, or at most half
-- as far as the next. The same broken ventilation grate had fallen some metres
-- apart in two games; each lifted its own, and both got two (user 2026-12-15).
-- A piece with no own one here at all is remembered (lifted, LATER seconds
-- between two looks): the area may not be loaded yet, and when it loads, this
-- game lays its own piece there beside the copy; that one goes.
M.LOOSE = { A = 200, W = 100, GONE = 100, FAR = 600, LATER = 2, NEAR = 5000, SURE = 3, lifted = {}, lookAt = -100, CACHE = 0.03, STILL = 1, at = -100, list = {}, places = {} }
local function looseList()
    local L = M.LOOSE
    local t = os.clock()
    if t - L.at < L.CACHE and t >= L.at then return L.list end
    L.at, L.list = t, {}
    local ok, found = pcall(native.all, "VoyageDynamicMeshActor", 0x10)
    local old, places = L.places, {}
    local function read(a)
        if not a:IsValid() then return end
        local addr = a:GetAddress()
        local p = old[addr]
        if not (p and p.still and t - p.at < L.STILL and t >= p.at) then
            local l = a:K2_GetActorLocation()
            p = { X = l.X, Y = l.Y, Z = l.Z, at = t - math.random() * L.STILL / 2, still = p ~= nil and dist(p, l) < 1 }
        end
        places[addr] = p
        L.list[#L.list + 1] = { a = a, loc = p }
    end
    for _, a in ipairs((ok and found) or {}) do pcall(read, a) end
    L.places = places
    return L.list
end
-- noId: only one without a save id (placegone.lua).
function M.nearLoose(itemPath, loc, radius, noId)
    local heldAddr = props.grabbedOwnerAddr and props.grabbedOwnerAddr()
    local best, bestD, n, nextD = nil, math.huge, 0, math.huge
    -- One function for the call, run only for a piece near the place: the
    -- distance to the place read last is plain Lua, and a new function was
    -- made and called for every loose piece of the world before it.
    local function consider(e)
        local a = e.a
        if not a:IsValid() then return end
        local d = dist(a:K2_GetActorLocation(), loc)
        if d > radius or d >= nextD then return end
        local item = itemOf(a)
        if not (item and pathOf(item) == itemPath) then return end
        if props.claimedPaths[pathOf(a)] then return end
        if heldAddr and a:GetAddress() == heldAddr then return end
        if props.endedName and props.endedName(a) then return end
        local id = saveId(a)
        if id and (noId or props.wire(id) ~= id or props.sentDrops[id]) then return end
        n = n + 1
        if d < bestD then best, bestD, nextD = a, d, bestD else nextD = d end
    end
    local reach = radius + 100
    for _, e in ipairs(looseList()) do
        local p = e.loc
        local dx, dy, dz = p.X - loc.X, p.Y - loc.Y, p.Z - loc.Z
        if dx * dx + dy * dy + dz * dz <= reach * reach then pcall(consider, e) end
    end
    return best, bestD, n, nextD
end

-- The own piece for one another player lifted at loc, or nil and why.
local function liftedHere(path, loc)
    local a, d, n, nextD = M.nearLoose(path, loc, M.LOOSE.FAR)
    if not a then return nil, string.format("none of mine within %d cm", M.LOOSE.FAR) end
    if d <= M.LOOSE.A or d * 2 <= nextD then return a, d end
    return nil, string.format("%d of mine near, %.0f and %.0f cm away, not clear which", n, d, nextD)
end

-- The pieces others lifted that had no own one here: one the game has laid
-- there since (the area came) is the same piece, and goes. Looked for only
-- within NEAR of this player: each look goes through every loose piece of the
-- world, and further off nobody here sees the second one. It has to lie there
-- SURE seconds: a piece just dropped here may wait 2 s for its save id before
-- it is sent (examine) and is nobody's until then.
local function laterLifted()
    local L = M.LOOSE
    local t = os.clock()
    if #L.lifted == 0 or t - L.lookAt < L.LATER and t >= L.lookAt then return end
    L.lookAt = t
    local here = localPC().Pawn:K2_GetActorLocation()
    for i = #L.lifted, 1, -1 do
        local e = L.lifted[i]
        local a, d
        if dist(here, e.loc) <= L.NEAR then a, d = M.nearLoose(e.path, e.loc, L.A) end
        local addr = a and a:GetAddress()
        if addr ~= e.addr then
            e.addr, e.since = addr, now()
        elseif a and now() - e.since >= L.SURE then
            table.remove(L.lifted, i)
            log("drop from player %s: own %s came %.0f cm from where they lifted %s, removed", tostring(e.from), pathOf(a), d, e.peerId)
            props.removeQuiet(a)
        end
    end
end

-- An "a" or "w" drop: this game's own unshared piece at the place is taken for
-- the copy (claimForPeer, as if spawned for it). An "a" drop whose id is known
-- here needs nothing: this game has that very piece. Returns true when no copy
-- is to be made.
local function linkLoose(rec)
    if rec.mode ~= "a" and rec.mode ~= "w" then return false end
    if rec.mode == "a" and props.findByIdNow and props.findByIdNow(rec.peerId) then
        log.debug("drop from player %s: %s is already here, no copy", tostring(rec.from), rec.peerId)
        return true
    end
    if not (rec.loc.X and rec.loc.Y and rec.loc.Z) then return false end
    local a, d
    if rec.mode == "a" then
        a, d = liftedHere(rec.path, rec.loc)
        if not a then
            log.debug("drop from player %s: lifted %s at %.0f %.0f %.0f, %s: a copy", tostring(rec.from), rec.path, rec.loc.X, rec.loc.Y, rec.loc.Z, d)
            if not M.nearLoose(rec.path, rec.loc, M.LOOSE.FAR) then
                M.LOOSE.lifted[#M.LOOSE.lifted + 1] = { path = rec.path, loc = rec.loc, peerId = rec.peerId, from = rec.from }
            end
            return false
        end
    else
        a, d = M.nearLoose(rec.path, rec.loc, M.LOOSE.W)
        if not a then return false end
    end
    if not saveId(a) and not (props.giveId and props.giveId(a)) then return false end
    local pending = pendingEntry({ from = rec.from, peerId = rec.peerId, item = rec.path, loc = rec.loc, rot = rec.rot, t = now(),
        count = rec.count, world = rec.mode == "w", frozen = false, state = rec.state, flags = rec.flags, map = rec.map, record = rec.record })
    pendingPeer[#pendingPeer + 1] = pending
    local claimed = claimForPeer(a, itemOf(a), a:K2_GetActorLocation(), pending)
    if not claimed then
        for i = #pendingPeer, 1, -1 do
            if pendingPeer[i] == pending then table.remove(pendingPeer, i) end
        end
        return false
    end
    log("drop from player %s: own %s %.0f cm away taken for %s, no copy", tostring(rec.from), pathOf(a), d, rec.peerId)
    return true
end
M.linkLoose = linkLoose

-- A loose piece the own player just grabbed that has a save id the others
-- may not know (a bare id: not a copy, not made here): sent as an "a" drop,
-- so a game without it links its own piece at the place or makes a copy, and
-- the carrying is seen. Once per id and world. True when it went out.
function M.announce(actor, id)
    if not (actor and actor:IsValid() and isDynamic(actor)) then return false end
    local item = itemOf(actor)
    if not item then return false end
    local loc, r = actor:K2_GetActorLocation(), actor:K2_GetActorRotation()
    local bkey, rel = "", nil
    local b = props.deckBoat(loc, actor)
    if b then
        bkey = require("boat").keyOf(b)
        rel = const(KML):InverseTransformLocation(b:GetTransform(), loc)
    end
    local okS, hex, flags = pcall(stateOf, actor)
    if not okS then hex, flags = "", "" end
    local okM, map = pcall(mapOf, actor)
    net.send("drop", id, pathOf(item), f1(loc.X), f1(loc.Y), f1(loc.Z), f1(RotP(r)), f1(r.Yaw), f1(r.Roll), countOf(actor, item),
        "a", bkey, rel and f1(rel.X) or "", rel and f1(rel.Y) or "", rel and f1(rel.Z) or "", hex, flags, okM and map or "")
    log.debug("lifted %s (id %s), told the others", pathOf(item), id)
    return true
end

-- A loose item the own player just grabbed that has no save id (props.lua
-- gave it one): sent to the others as a drop, so each makes its copy and the
-- carrying is seen (user 2026-12-04). True when the drop went out.
function M.adopt(actor)
    local path = actor:GetFullName():match("%S+%s+(%S+)")
    if not path then return false end
    examine({ path = path, actor = actor, t = now(), adopted = true })
    return props.sentDrops[saveId(actor) or ""] == true
end

-- A piece loaded frozen from the save (props.lua ST): removed and spawned
-- anew at its place with physics. The removal goes out by its save id
-- (props' end-play hook) and the new piece as this game's drop (the spawn
-- hook), as when the robot in front of the recycler was replaced by hand
-- (2026-12-08). A stack or a piece with its own state (wear, charge) is
-- left: spawned anew it would lose them. True when it was replaced.
function M.replaceFrozen(actor)
    local item = itemOf(actor)
    if not item then return false end
    local count = countOf(actor, item)
    local okS, hex = pcall(stateOf, actor)
    if count ~= 1 or not okS or (hex or "") ~= "" then
        log.debug("frozen piece %s left: count %d or its own state", tostring(pathOf(actor)), count)
        return false
    end
    local l = actor:K2_GetActorLocation()
    log("frozen piece from the save replaced: %s (id %s)", pathOf(item), tostring(saveId(actor)))
    require("persist").destroy(actor)
    local okP, err = pcall(function()
        local items = {}
        items[item] = 1
        const(UTILS):SpawnActorsForItems(localPC():GetWorld(), {
            Translation = { X = l.X, Y = l.Y, Z = l.Z + 20 },
            Rotation = { X = 0, Y = 0, Z = 0, W = 1 }, Scale3D = { X = 1, Y = 1, Z = 1 },
        }, items, { bSimulatePhysics = true, bAwake = true }, 0)
    end)
    if not okP then log.error("frozen piece: new %s could not be made: %s", pathOf(item), tostring(err)) end
    return true
end

function M.init(netModule, logFn, localPCFn, nowFn, propsModule)
    net, log, localPC, now, props = netModule, log.of(logFn), localPCFn, nowFn, propsModule
    piecekeep.init(nowFn, propsModule)
end

-- Registered only once the world has settled: during loading BeginPlay runs
-- for thousands of actors, and entering Lua that often has crashed UE4SS.
local hooked = false

-- A short E on a loose weapon broke it into materials (SpawnDestroyedActor,
-- then RecycleItems) in MP, for copies and for the guest's own drops alike,
-- while singleplayer picks it up; the cause was not found (2026-11-22). The
-- hook picks the weapon up first, so the breaking finds an empty actor.
local DESTROY_FN = "/Script/Voyage.VoyageDestructibleObjectComponent:SpawnDestroyedActor"
local PICKUP_RADIUS = 400

-- Once the breaking has begun CollectActor says no (the other player's drop,
-- 2026-11-23). The item is moved by hand instead, item state and all, and
-- the emptied actor leaves nothing to recycle.
local function moveToPlayer(actor, item, pawn)
    local name = item:GetFName():ToString()
    local hex, flags = stateOf(actor)
    local src = inventoryOf(actor)
    if not src then log("scrapping %s: actor has no inventory", name) return false end
    local n = countOf(actor, item)
    for _, owner in ipairs({ pawn, localPC() }) do
        for _, e in ipairs(owner:K2_GetComponentsByClass(StaticFindObject(INV_CLASS)) or {}) do
            local inv = e
            pcall(function() inv = e:get() end)
            local before = inv:GetNumItems(item)
            inv:AddItems({ [item] = n }, true, true, 0)
            local got = inv:GetNumItems(item) - before
            if got > 0 then
                src:RemoveItem(item, got, -1, true)
                local applied = 0
                if hex ~= "" then
                    inv.Items:ForEach(function(_, v)
                        if applied > 0 then return end
                        pcall(function()
                            local s = v:get()
                            if s.AssetName:ToString() ~= name or s.Data.ItemData:GetArrayNum() > 0 then return end
                            local i = 0
                            for h in hex:gmatch("%x%x") do i = i + 1 s.Data.ItemData[i] = tonumber(h, 16) end
                            if tonumber(flags) then s.Data.Flags = tonumber(flags) end
                            applied = i
                        end)
                    end)
                end
                if log.debugOn then
                    log.debug("%s x%d moved to %s instead of being scrapped, state %d bytes", name, got, inv:GetFName():ToString(), applied)
                end
                return true
            end
        end
    end
    log("%s: did not fit", name)
    return false
end

-- Copies the mod fastens to the boat (at a machine's outlet, props.settle) were
-- broken the same way: the guest's E turned the host's backpack battery, parts and
-- materials into scrap (player reports 29/11). World loot and rubbish is meant to
-- be scrapped with E and is left alone.
-- A sea mine is always the game's to break, a copy too: dismantled at the
-- guest, the host's mine came into the guest's backpack as two 200 kg mines
-- instead of iron and copper ore (user 2026-12-13, the third time: copies of
-- world pieces are not always known as such).
local SCRAP_OK = { "DA_ItemLoot_", "DA_Trash_", "DA_Prop_", "_Scraps", "DA_Item_SeaMine" }

local function scrapOk(name)
    for _, p in ipairs(SCRAP_OK) do if name:find(p, 1, true) then return true end end
    return false
end

-- Only what the mod syncs is kept from the scrapping: a copy made here, or a
-- piece this game dropped or announced. A sea mine from the world went into
-- the host's backpack, 2000 kg, instead of breaking into scrap (user 2026-12-12).
-- A piece of the world itself (ocean trash, a sea mine), sent by the host as
-- "w" or the copy of one, is the game's to scrap like any world piece: broken
-- with E, a sea mine went into the backpack, 1000 kg (user 2026-12-12, again
-- after the first fix: the host's own world pieces count as its own new ids).
local function synced(actor)
    local path = pathOf(actor)
    if props.worldLoot and props.worldLoot[path] then return false end
    if props.claimedPaths[path] then return true end
    local id = saveId(actor)
    if not id then return false end
    if props.worldIds and props.worldIds[id] then return false end
    return props.sentDrops[id] == true or (props.isCopy ~= nil and props.isCopy(id))
        or (props.isOwnNew ~= nil and props.isOwnNew(id))
end

local function pickUpInstead(ctx)
    local actor = ctx:get():GetOwner()
    if not (actor and actor:IsValid() and isDynamic(actor)) then return end
    local item = itemOf(actor)
    local name = item and item:GetFName():ToString() or "?"
    if log.debugOn then log.debug("scrapped: %s (%s)", actor:GetFName():ToString(), name) end
    if not item then return end
    local weapon = name:find("DA_Weapon_", 1, true) ~= nil
    -- Loose copies were broken too (the host's crafted parts arrived loose at
    -- the guest, 2026-11-30), so only rubbish and loot are left to the game.
    -- What the game breaks here is marked as this player's doing (props.touch):
    -- a piece of the world has no save id, or another one in every game, and
    -- its end is told to the others by item and place only with that mark.
    -- Taken apart with the dismantle tool it was never in a hand, nothing was
    -- told, and the plates one player cleared off a wall stayed on it for the
    -- others (report 20261221-225858: ten pieces in a minute, none told).
    if not weapon and scrapOk(name) then props.touch(actor) return end
    if not weapon and not synced(actor) then
        log.debug("scrapped by the game: %s is not synced", name)
        props.touch(actor)
        return
    end
    local pawn = localPC().Pawn
    if not (pawn and pawn:IsValid()) or dist(pawn:K2_GetActorLocation(), actor:K2_GetActorLocation()) > PICKUP_RADIUS then return end
    if weapon then
        local ok = pawn:CollectActor(actor)
        -- Not picked up is a failure; picked up is the expected detour.
        if ok then log.debug("weapon %s: E would scrap it, picked up instead: %s", name, tostring(ok))
        else log("weapon %s: E would scrap it, picked up instead: %s", name, tostring(ok)) end
        if ok then return end
    end
    if not moveToPlayer(actor, item, pawn) and not weapon then
        -- CollectActor runs whatever the debug setting; only the line depends on it.
        local collected = pawn:CollectActor(actor)
        if collected then log.debug("%s: E would scrap it, picked up instead: %s", name, tostring(collected))
        else log("%s: E would scrap it, picked up instead: %s", name, tostring(collected)) end
    end
end

-- The game's calls when something leaves an inventory of the own player: the
-- menu's "drop", and any inventory's word that an item was taken out (dragged
-- out with the mouse, the game calls nothing else that can be heard).
local HANDED = { "/Script/Voyage.VoyagePlayerController:OnPlayerDropFromInventory",
    "/Script/Voyage.VoyageInventoryQuerySourceInterface:OnInventoryRemoved" }
local function hearHanded()
    local n = 0
    for _, path in ipairs(HANDED) do if native.onCall(path, M.handed) then n = n + 1 end end
    log.debug("drop sync: %d of %d calls for a thing put down are heard", n, #HANDED)
end

-- The menu's "drop" is one call for the whole stack; the player's output then throws the
-- pieces out one by one, ten a second, each with this call. With the first call alone only
-- the modules of the first 4 s were sent, 394 of 501 batteries were not (2027-01-01).
-- Machines have the same output: theirs is no word about the player.
local OUTPUT_FN = "/Game/Blueprints/Fabrication/BP_Physical_Inventory_Output.BP_Physical_Inventory_Output_C:DropItem"
local OUTPUT_EVERY = 10               -- s between tries while the class is not loaded
local outputAt, outputHeard, outputTry = nil, false, -100
local function thrownOut(output)
    local pawn, owner = localPC().Pawn, output:GetOwner()
    if pawn and pawn:IsValid() and owner and owner:IsValid() and owner:GetAddress() == pawn:GetAddress() then M.handed() end
end
local function hearOutput()
    if outputHeard or now() - outputTry < OUTPUT_EVERY or not native.hooks() then return end
    outputTry = now()
    local f = StaticFindObject(OUTPUT_FN)
    if not (f and f:IsValid()) then return end
    -- Loaded anew with another world, it may be at another place.
    local addr = f:GetAddress()
    if outputAt == addr or native.onCall(OUTPUT_FN, thrownOut) then
        outputAt, outputHeard = addr, true
        log.debug("drop sync: each piece the player's output throws out is heard")
    end
end

local function arm()
    if hooked then return end
    hooked = true
    local ok, err = pcall(RegisterBeginPlayPostHook, function(ctx) pcall(onBeginPlay, ctx) end)
    armed = ok
    local okH, errH = pcall(hearHanded)
    if not okH then log.error("drop sync: %s", tostring(errH)) end
    if ok then log.debug("drop sync: %s", "ok") else log.error("drop sync: %s", tostring(err)) end
    local okW, errW = pcall(RegisterHook, DESTROY_FN, function(ctx)
        local okP, errP = pcall(pickUpInstead, ctx)
        if not okP then log.error("weapon pickup: %s", tostring(errP)) end
    end)
    if okW then log.debug("weapon on E: %s", "ok") else log.error("weapon on E: %s", tostring(errW)) end
end

local part = require("parts").new("drops")   -- time per part of the tick

function M.tick()
    part.log()
    worldSince = worldSince or now()
    if now() - worldSince < ARM_AFTER then return end
    arm()
    local okH, errH = pcall(hearOutput)
    if not okH then log.error("drop sync (output): %s", tostring(errH)) end
    if not loaded and not held then loaded, queue = true, {} end
    noteCrafting()
    local q = queue
    queue = {}
    local c0 = os.clock()
    for i, entry in ipairs(q) do
        if os.clock() - c0 > EXAMINE_BUDGET then
            for j = i, #q do queue[#queue + 1] = q[j] end
            break
        end
        local ok, res = part("examining", function() return examine(entry) end)
        if not ok then log.error("drop error: %s", tostring(res))
        elseif res == "retry" then queue[#queue + 1] = entry end
    end
    -- The followed drops, with the boats read once for all of them
    -- (props.withBoats): each pose sent asked for the boats and the boat's
    -- transform anew.
    local okK, errK = part("kept", piecekeep.tick)
    if not okK then log.error("drop error (kept): %s", tostring(errK)) end
    if props.withBoats then props.withBoats(M.followTick) else M.followTick() end
    local okQ, errQ = part("queue", spawnQueued)
    if not okQ then log.error("drop error (queue): %s", tostring(errQ)) end
    local okL, errL = part("lifted", laterLifted)
    if not okL then log.error("drop error (lifted): %s", tostring(errL)) end
    M.HUNG.retry()
    local okM, errM = part("machine", releaseMachineOutput)
    if not okM then log.error("drop error (machine): %s", tostring(errM)) end
    local okO, errO = part("waiting", putDownOrphans)
    if not okO then log.error("drop error (pending): %s", tostring(errO)) end
    for i = #pendingPeer, 1, -1 do
        local p = pendingPeer[i]
        -- One whose copy is tied to it waits until that copy has been examined
        -- (the queue has a budget, and seven players' bursts fill it): given up
        -- after 5 s, the copy came up unlinked. It stands in nobody's way.
        if now() - p.t > (p.bound and BOUND_TIMEOUT or PENDING_TIMEOUT) then
            log("drop from player %s never arrived: %s (their id %s)", tostring(p.from), p.item, p.peerId)
            table.remove(pendingPeer, i)
        end
    end
end

function M.follow(id, comp) following[#following + 1] = followEntry({ comp = comp, id = id, untilT = now() + FOLLOW_SECONDS, still = 0 }) end
-- The own drops whose landing is streamed (M.tick).
function M.followTick()
    -- With more than one other player every pose is passed on by the host to
    -- each of them: a landing drop is then streamed every second tick (10 a
    -- second; the poses carry the sender's time and are played back between).
    -- With one other player every tick, as before.
    local thin = M.peers ~= nil and M.peers.count() > 1
    for i = #following, 1, -1 do
        local f = following[i]
        local comp = f.comp
        -- Picked up before it had come to rest, it was followed on, up to 15 s: poses and a
        -- rest went out after the weld of a seed put into its pod, and the others' copy
        -- of the seed was taken out of the socket again (report 20270101-225339).
        if not comp or props.taken(f.id) then
            table.remove(following, i)
        else
            -- Relative to the boat with its key: in world coordinates the
            -- copy got physics back on a following boat and bounced.
            f.odd = not f.odd
            local sent = not thin or f.odd
            if sent then props.sendProp(f.id, comp) end
            local l = comp:K2_GetComponentLocation()
            if f.last and dist(l, f.last) < REST_MOVE then f.still = f.still + 1 else f.still = 0 end
            f.last = { X = l.X, Y = l.Y, Z = l.Z }
            -- Followed until it rests (it was 3 s, and an item still rolling
            -- then ended elsewhere in the other game); the rest message makes
            -- the copy stay exactly there.
            if f.still >= REST_TICKS and f.start and now() <= f.untilT and M.nudgeOutput(f, l) then
                f.still = 0
            elseif f.still >= REST_TICKS or now() > f.untilT then
                table.remove(following, i)
                -- The copies rest at the last pose sent: that must be this one,
                -- and it must arrive (prop lines go unreliable).
                props.sendProp(f.id, comp, nil, true)
                net.send("rest", f.id)
                if props.noteRested then pcall(props.noteRested, f.id, comp) end
            end
        end
    end
end

-- Other players' drops are spawned from a queue in the tick (P27): each
-- spawn ran in the message handler, and a burst (seven players dropping,
-- or the loot of a new area) filled every tick's message budget with spawns
-- and held other kinds back; the budget is checked between messages, so one
-- spawn that started late ran over it. Now at most SPAWNS_PER_TICK a tick,
-- the nearest to the player first, or the oldest once one has waited
-- MAX_WAIT s. One picked up (gone) before its turn is not made at all.
local SPAWNS_PER_TICK, SPAWN_MAX_WAIT, MISSING_TTL = 2, 3, 30
local spawnQueue = {}
-- path -> when its item could not be loaded: the next drop of it within
-- MISSING_TTL is dropped at once instead of loading again.
local missingItem = {}

-- The item, if it is loaded. A miss loads it (LoadAsset can take a while)
-- and says so: the spawn waits for the next tick, which has its own budget.
local function findItem(path)
    local item = StaticFindObject(path)
    if item and item:IsValid() then return item end
    local t = missingItem[path]
    if t and now() - t < MISSING_TTL and now() >= t then return nil, "missing" end
    -- A crash crumb (crumb.lua): a load that takes the game down names its
    -- asset; closed when the load returns.
    local crumb = require("crumb")
    local crumbed = crumb.at("drops loading " .. tostring(path))
    local ok, loaded = pcall(LoadAsset, path)
    if crumbed then crumb.close() end
    if ok and loaded and loaded:IsValid() then return nil, "loaded" end
    item = StaticFindObject(path)
    if item and item:IsValid() then return nil, "loaded" end
    missingItem[path] = now()
    return nil, "missing"
end

-- A drop line as it came; no game call (boat.find waits for the spawn too:
-- the boat moves on while the drop waits).
local function parseDrop(msg)
    local rec = { from = msg.from, peerId = msg[3], path = msg[4], tq = now(),
        loc = { X = tonumber(msg[5]), Y = tonumber(msg[6]), Z = tonumber(msg[7]) },
        rot = Rot(tonumber(msg[8]), tonumber(msg[9]), tonumber(msg[10])), count = tonumber(msg[11]) or 1,
        mode = msg[12], boatKey = msg[13], state = msg[17] or "", flags = msg[18] or "", map = msg[19] or "", record = msg[20] or "",
        scale = tonumber(msg[21]), tree = msg[22] or "" }
    if tonumber(msg[16]) then rec.rel = { X = tonumber(msg[14]), Y = tonumber(msg[15]), Z = tonumber(msg[16]) } end
    return rec
end

local function spawnNow(rec)
    local loc = rec.loc
    local b = rec.boatKey and rec.boatKey ~= "" and require("boat").find(rec.boatKey)
    local rel
    if b and rec.rel then
        rel = { X = rec.rel.X, Y = rec.rel.Y, Z = rec.rel.Z + ((rec.mode == "f" or rec.mode == "m") and 0 or DROP_LIFT) }
        loc = const(KML):TransformLocation(b:GetTransform(), rel)
    else
        b = nil
    end
    local item = StaticFindObject(rec.path)
    if not (item and item:IsValid()) then log.warn("drop from player %s: cannot find item %s", tostring(rec.from), rec.path) return end
    -- from: who dropped it (for the log; the copy is found by the spawn itself
    -- or by item and place, and peerId is that player's id for it, kept as sent).
    -- t is the spawn, not the receipt: PENDING_TIMEOUT counts from here.
    local pending = pendingEntry({ from = rec.from, peerId = rec.peerId, item = rec.path, loc = loc, rel = rel, boat = b, rot = rec.rot, t = now(),
        count = rec.count, world = rec.mode == "w", frozen = rec.mode == "f" or rec.mode == "m", machineOut = rec.mode == "m",
        state = rec.state, flags = rec.flags, map = rec.map, record = rec.record,
        -- "t": hangs on a tree (M.HUNG); its place seen from the tree comes where a boat's would.
        hung = rec.mode == "t", scale = rec.scale, tree = rec.tree, treeRel = rec.mode == "t" and rec.rel or nil })
    pendingPeer[#pendingPeer + 1] = pending
    local transform = {
        Translation = loc,
        Rotation = { X = 0, Y = 0, Z = 0, W = 1 },
        Scale3D = { X = 1, Y = 1, Z = 1 },
    }
    local items = {}
    items[item] = 1
    -- What begins play inside the call is this drop's copy (onBeginPlay).
    spawning = pending
    local ok, err = pcall(function()
        -- Without physics until claimForPeer decides: spawned with it inside the
        -- grinder (the drop often arrives seconds late), copies were shot out, bounced
        -- about and hit the hull until the boat rolled over (2026-11-19).
        const(UTILS):SpawnActorsForItems(localPC():GetWorld(), transform, items,
            { bSimulatePhysics = false, bAwake = true }, 0)
    end)
    spawning = nil
    -- The same call, before the next physics step.
    local copy = pending.actor
    pending.actor = nil
    if alive.of(copy) then
        holdCopy(pending, copy, "after the spawn")
        if pending.held then pending.off = pcall(function() copy:SetActorEnableCollision(false) end) end
    end
    -- Nothing was made: left waiting, it took an unrelated actor near the spot
    -- for its copy, or kept an own drop there from being sent.
    if not ok and not pending.bound then
        for i = #pendingPeer, 1, -1 do
            if pendingPeer[i] == pending then table.remove(pendingPeer, i) end
        end
    end
    -- A failed spawn always shows; a made copy is sync detail.
    if not ok or log.debugOn then
        (ok and log.debug or log.error)("drop from player %s: SpawnActorsForItems(%s) -> %s%s", tostring(rec.from), rec.path, ok and "ok" or tostring(err),
            now() - rec.tq >= 0.5 and string.format(" (waited %.1f s)", now() - rec.tq) or "")
    end
end

-- Up to SPAWNS_PER_TICK queued drops, from M.tick.
spawnQueued = function()
    if #spawnQueue == 0 then return end
    local here
    pcall(function()
        local pawn = localPC().Pawn
        if pawn and pawn:IsValid() then here = pawn:K2_GetActorLocation() end
    end)
    local spawned = 0
    while spawned < SPAWNS_PER_TICK and #spawnQueue > 0 do
        -- Picked up or ground at its owner before its turn: never made here.
        for i = #spawnQueue, 1, -1 do
            local r = spawnQueue[i]
            local gone = props.goneSince and props.goneSince(r.peerId)
            if gone and gone >= r.tq then
                table.remove(spawnQueue, i)
                log.debug("drop from player %s: %s gone before the copy, not created", tostring(r.from), r.peerId)
            end
        end
        -- Made here already for the blueprint it came out of (build.lua
        -- M.madeFor): one piece, not two in one spot.
        local bld = package.loaded.build
        for i = #spawnQueue, 1, -1 do
            local r = spawnQueue[i]
            if not r.built and bld and bld.madeFor and bld.madeFor[r.peerId] then
                table.remove(spawnQueue, i)
                log.debug("drop from player %s: %s made here already from their blueprint, no second one", tostring(r.from), r.peerId)
            end
        end
        if #spawnQueue == 0 then break end
        -- The oldest when it has waited too long, else the nearest.
        local pick = 1
        if now() - spawnQueue[1].tq <= SPAWN_MAX_WAIT and here then
            local best
            for i, r in ipairs(spawnQueue) do
                local l = r.loc
                local d = (l.X and l.Y and l.Z) and ((l.X - here.X) ^ 2 + (l.Y - here.Y) ^ 2 + (l.Z - here.Z) ^ 2) or math.huge
                if not best or d < best then best, pick = d, i end
            end
        end
        local rec = spawnQueue[pick]
        local okL, linked = pcall(linkLoose, rec)
        if not okL then log.error("drop error (own item): %s", tostring(linked)) end
        local item, why
        if okL and linked then
            table.remove(spawnQueue, pick)
            item, why = nil, "linked"
        else
            item, why = findItem(rec.path)
        end
        if why == "linked" then
            spawned = spawned + 1
        elseif not item and why == "missing" then
            table.remove(spawnQueue, pick)
            log.warn("drop from player %s: cannot find item %s", tostring(rec.from), rec.path)
        elseif not item then
            -- Loaded now: spawned from the next tick, this one has had its load.
            break
        else
            table.remove(spawnQueue, pick)
            local ok, err = pcall(spawnNow, rec)
            if not ok then log.error("drop error (copy): %s", tostring(err)) end
            spawned = spawned + 1
        end
    end
end

-- For build.lua: what another player's blueprint turned into is a plain item
-- (a decoration), made here like any item copy, standing where it was built
-- (mode "f": not lifted, not falling). One piece per id: a drop line for the
-- same id that waits here already makes it and is kept, one that comes later
-- is taken out by build.madeFor.
function M.makeBuilt(from, peerId, itemPath, loc, rot)
    for _, r in ipairs(spawnQueue) do
        if r.peerId == peerId then
            r.built = true
            return "by their drop line waiting here"
        end
    end
    spawnQueue[#spawnQueue + 1] = { from = from, peerId = peerId, path = itemPath, tq = now(), loc = { X = loc.X, Y = loc.Y, Z = loc.Z },
        rot = rot, count = 1, mode = "f", boatKey = "", state = "", flags = "", map = "", built = true }
    return "queued"
end

function M.handle(msg)
    if msg[1] ~= "drop" then return false end
    local rec = parseDrop(msg)
    spawnQueue[#spawnQueue + 1] = rec
    -- What the world laid ("w") or a player lifted ("a") was there before.
    if rec.mode ~= "a" and rec.mode ~= "w" and rec.loc.X and rec.loc.Y and rec.loc.Z then
        require("placegone").dropped(rec.path, rec.loc)
    end
    return true
end

M.spawnQueue = function() return spawnQueue end

-- A new world in the same game run; the hooks stay registered.
function M.reset()
    loaded, held = false, false
    worldSince, lastCrafting, lastMachineDrop, handedAt = nil, -100, -100, -100
    outputHeard, outputTry = false, -100
    M.LOOSE.list, M.LOOSE.places, M.LOOSE.lifted, M.LOOSE.lookAt = {}, {}, {}, -100
    -- The handles of the copies still waiting go back to the DLL.
    for _, w in ipairs(waiting) do native.release(w.h) end
    for _, l in ipairs({ underway, machineQueue }) do
        for _, u in ipairs(l) do piecekeep.drop(u.boat) end
    end
    queue, pendingPeer, following, waiting, machineQueue = {}, {}, {}, {}, {}
    M.HUNG.waiting, M.HUNG.at = {}, -100
    underway, underwayAt = {}, -100
    piecekeep.reset()
    spawning = nil
    -- Drops of the old world are not made in the next; nothing of it is kept.
    spawnQueue, missingItem, consts, classVerdict = {}, {}, {}, {}
end

return M
