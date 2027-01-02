-- Things a player places that no other module knows, sent as the game's own
-- save record and made again from it in the other games (native/src/persist.hpp).
--
-- User 2026-12-17: the mounted power cable of Update 8 (BP_MountedCable_-
-- Electric_C, an AVoyageMountedCable, no ModulesConnectCable) that a guest
-- laid was never seen by the host. There are 15 kinds of them (power, fuel,
-- gas, water, data; normal, thin, thick). Asked for: data-driven, so that the
-- next new kind comes over without a new mod, and done by the DLL. No list of
-- kinds here: every new thing with a save component (VoyagePersistentActor-
-- Component) is a candidate. Only what the other modules already send is
-- left out (SKIP below): their own way of sending stays.
--
--   plc|<wire id>|<class path>|<parent>|<part>|x|y|z|pitch|yaw|roll|<ends>|<record as hex>|<raw id>
--   plcx|<wire id>                          it was taken away
--
-- <parent> is what the thing hangs on (the boat), keyed as power.lua keys the
-- owners of sockets ("i" + save id as props.lua sends it, "p" + path for a
-- thing of the level), "-" for none; <part> the part of it (the boat's
-- VehicleMesh); x..roll its place relative to that part, or in the world with
-- no parent. <ends>: the socket each of its saved ends (SavedEnds, a mounted
-- cable's two plugs) is plugged into, as power.lua keys sockets ("<thing>#<
-- socket name>": the boat's own sockets too, which have no save id), ";"
-- between them, "-" for an end not known; "-" for none at all.
--
-- How the copy is made, tested live in the user's game (2026-12-17): spawned
-- of its class through the save system (SpawnRuntimeActorFromClass) at its
-- place, computed from where its parent is in this game now; given the
-- record's saved properties (applyProps); fastened to the parent at the same
-- relative place; then the game's restore (native.restore, with an empty
-- record: the sender's holds its place in the sender's world): the
-- cable builds its sections and its clamps itself, plugs into its sockets and
-- is saved. Not so (each tried):
--   - made from the record (SpawnRuntimeActorFromData): nothing appeared;
--   - restore without the properties, or the properties without restore: no
--     sections;
--   - placed by world coordinates read a minute before: the boat had drifted a
--     few cm, the cable lay beside its floor and never got its clamps;
--   - spawned 50 m away and moved: the save system lost track of it;
--   - a copy next to its original on the same sockets: the game crashed.
-- The record names the ends by numbers of the placer's game (the module's
-- runtime id and its ModuleAddressCached; the socket id is the same
-- everywhere): the receiver writes its own numbers into the record first,
-- else the copy would lie there unplugged.
--
-- New: its runtime id (PersistentUniqueIdRuntime) is larger than the largest
-- the save had when this world settled (SavedLargestRuntimeId): the game
-- counts these up. A thing the world loads from the save has a smaller one and
-- is never sent; nor is a copy this module made. A new thing goes out once its
-- record stayed the same for STABLE s: a mounted cable is built section by
-- section after it is laid (blue), and a half-built one is no copy to make. A
-- record that changes later goes out again, at most every CHECK s, and the
-- others make their copy anew. A copy that is taken away in its game takes
-- the thing away everywhere.
-- Not new in that sense, and never sent: what the world itself brings.
--   - A thing of the level. A map cell streaming in gives its lamps,
--     containers, spawners, triggers and vault units runtime ids above the
--     save's too; only REACH kept them from being sent (40 kinds, 1300 lines
--     "is farther than 3000 cm" in the reports of 2026-12-18), and a cell that
--     streams in around a player is nearer. Read in the running game
--     2026-12-18: such a thing lies in its cell's level
--     (/Game/Maps/VoyageWorld2/_Generated_/<cell>...:PersistentLevel.X_UAID_..)
--     or a level instance's (the boat's), a placed one in the world's own
--     (/Game/Maps/VoyageWorld2.VoyageWorld2:PersistentLevel.X-584479970),
--     where the player's controller lies as well.
--   - A thing a spawner of the level made at runtime (the level's
--     VoyagePersistentRuntimeActorComponent keeps the id of what it spawned,
--     SpawnedId). Every game's own spawner makes it when its cell loads:
--     four holo memories at the host were sent and made again at a guest
--     (reports 20261218-211521 and -212916). SpawnedId is from the game's
--     class list and was not seen live (no spawner was loaded where the host
--     stood): the line of a thing sent says how many spawners were looked at.
-- In a guest's game a copy is kept out of the save (persist.keepOut): the
-- host's world is the one that is saved, where it is real. So the world does
-- not bring it back either once the guest was far away and it was unloaded: a
-- cable the host had laid on the wall was gone for the guest who came back
-- (two copies on one PC, 2026-12-19). The line it came with is kept, and it is
-- made again from that once the player is near its place (AGAIN).
local M = {}

local CFG = {
    ENABLED = true,
    SETTLE = 1.0,       -- s a new thing waits before it is read: the game sets it up first
    STABLE = 1.0,       -- s its record must stay the same before it goes out (built to the end)
    WAIT = 10,          -- s a new thing may go without a save id before it is dropped
    -- s a new thing may go without a save record: a mounted cable just built
    -- has none for some seconds (user's game 2026-12-17: none at 1 s, there
    -- 30 s later). A thing without one after this is nothing the game saves.
    RECORD_WAIT = 120,
    -- s another module has to name a new thing it is left to (its own sending,
    -- or a copy it made). One nobody named is written to the log, once a kind:
    -- that is how a kind the mod does not know yet is found in any session.
    NAMED_WAIT = 20,
    REACH = 3000,       -- cm from this player: farther, it is no thing this player placed
    CHECK = 1.0,        -- s between two reads of the own things for a newer state
    RETRY = 1.0,        -- s between two tries of a copy whose parent or ends are not here yet
    SAY_WAIT = 30,      -- s a copy waits before the log says what for (it keeps waiting)
    MAX_HEX = 196608,   -- characters of a record on the wire (coopnet's line limit is 256 KiB)
    AGAIN = 20000,      -- cm from the player: an unloaded copy is made again (the game unloads from some 400 m on)
    NEW = 4,            -- new things looked at per tick
    PERSIST = "VoyagePersistentActorComponent",
    PERSIST_PATH = "/Script/Voyage.VoyagePersistentActorComponent",
    MODULE_PATH = "/Script/Voyage.VoyageModuleComponent",
    END_REACH = 100,    -- cm from where the record has an end to its socket (8 cm read live)
    SOCKET = "ModuleSocketComponent",
    SPAWNER = "VoyagePersistentRuntimeActorComponent",
    SOCKET_PATH = "/Script/Voyage.ModuleSocketComponent",
    SCENE_PATH = "/Script/Engine.SceneComponent",
    KML = "/Script/Engine.Default__KismetMathLibrary",
    -- Sent by other modules (their file in brackets): an actor of one of
    -- these classes, or carrying one of these components, is theirs.
    SKIP_CLASSES = {
        "/Script/Engine.Pawn",                          -- creatures, vehicles, boats (npc, vehicles, boat)
        "/Script/Voyage.ModulesConnectCable",           -- cables and hoses (power)
        "/Script/Voyage.VoyageDynamicMeshActor",        -- items (props, drops)
        "/Script/Voyage.VoyageEquipmentActor",          -- held tools (gear)
    },
    SKIP_COMPONENTS = {
        "/Script/Voyage.VoyageModuleComponent",         -- modules (build, drops, boxes)
        "/Script/Voyage.PhysicsGrabComponent",          -- what can be carried (props)
        "/Script/Voyage.VoyageBaseInventoryComponent",  -- crates and chests (boxes)
        -- Storm volumes (weather): each game's mirror of the host's, sent from
        -- here as new, was made again in every other game and sent back from
        -- there, round and round, 853 lines in one evening; a guest stood in
        -- storms stacked on him at the host (user 2026-12-17: "my friend explodes
        -- for me but walks on normally").
        "/Script/Voyage.VoyageWeatherVolume",
    },
    -- Left to a module that names its things its own way, not by save id:
    -- never "sent by no module" (namedYet).
    OTHER_NAMES = { ["/Script/Voyage.VoyageWeatherVolume"] = true },   -- wvol
    SKIP_NAMES = {
        BP_Location_Fabricator_C = true,                -- blueprints (build): never made by the mod
        BP_Hook_Attachment_C = true,                    -- the hand hook of a line (power)
    },
}
M.CFG = CFG

local log = require("log")
local native = require("native")
local net, props, persist, assets, power, localPC

local follower, base
local queue = {}            -- { h = handle, at = first seen, last = record, still = unchanged since }
local own = {}              -- local id -> { h, sent = bytes, at, tag, cls, path }
local copies = {}           -- local id -> { h, wire, tag, cls, src = its message, plug = its two sockets' keys }
local byWire = {}           -- wire id -> local id of our copy
local waiting = {}          -- wire id -> { msg, at, said }: parent or an end not here yet
local away = {}             -- wire id -> { msg, l }: our copy, unloaded by the world, and where it was
local taken = {}            -- local id -> true: taken away on a word from another game (no echo)
local unnamed = {}          -- { h, at, cls, why }: left to another module, not named yet
local lastCheck, lastRetry = -100, -100
local lastNamed = -100
local noted = {}            -- one-time log lines
local consts = {}

local function now() return os.clock() end

local function const(path)
    local o = consts[path]
    if o and o:IsValid() then return o end
    o = StaticFindObject(path)
    consts[path] = o
    return o
end

local function once(key, fmt, ...)
    if noted[key] then return end
    noted[key] = true
    log.debug(fmt, ...)
end

-- Hex both ways through tables: gsub with a table runs in C.
local TO_HEX, FROM_HEX = {}, {}
for i = 0, 255 do
    local c, h = string.char(i), string.format("%02x", i)
    TO_HEX[c], FROM_HEX[h] = h, c
end
local function hex(bytes) return (bytes:gsub(".", TO_HEX)) end
local function unhex(text)
    if #text % 2 ~= 0 or text:find("[^0-9a-f]") then return nil end
    return (text:gsub("..", FROM_HEX))
end
M.hex, M.unhex = hex, unhex

-- The saved ends in a record (a mounted cable's SavedEnds, VoyageSocketRef:
-- AnchorId, ModuleId, SocketId, WorldLocation, Direction, bSearchNear), as the
-- game's tagged property stream writes them: per field its name, its type,
-- its size, one flag byte, then the value. A value is found as the bytes right
-- before the next field's name, and taken only when the size written before
-- it is the size it must have. Each end: { anchorAt, anchor, moduleAt, module,
-- socketAt, socket, worldAt } (positions in the record, 1-based). An end that
-- does not read so is left as the placer's game wrote it.
local function key(name) return string.pack("<i4", #name + 1) .. name .. "\0" end
local K = {
    ends = key("SavedEnds"), anchor = key("AnchorId"), module = key("ModuleId"),
    socket = key("SocketId"), world = key("WorldLocation"), dir = key("Direction"),
}
-- Where the value of size n starts that ends right before position nextAt, or nil.
local function valueBefore(bytes, nextAt, n)
    local at = nextAt - n
    if at < 6 then return nil end
    if string.unpack("<i4", bytes, at - 5) ~= n then return nil end
    return at
end
local function ends(bytes)
    local out = {}
    local from = 1
    while true do
        local s = bytes:find(K.ends, from, true)
        if not s then break end
        local stop = bytes:find(K.ends, s + #K.ends, true) or (#bytes + 1)
        local a = bytes:find(K.anchor, s, true)
        local m = a and a < stop and bytes:find(K.module, a, true)
        local so = m and m < stop and bytes:find(K.socket, m, true)
        local w = so and so < stop and bytes:find(K.world, so, true)
        local d = w and w < stop and bytes:find(K.dir, w, true)
        if d and d < stop then
            local anchorAt = valueBefore(bytes, m, 8)
            local moduleAt = valueBefore(bytes, so, 8)
            local socketAt = valueBefore(bytes, w, 4)
            local worldAt = valueBefore(bytes, d, 24)
            if anchorAt and moduleAt and socketAt and worldAt then
                out[#out + 1] = {
                    anchorAt = anchorAt, anchor = (string.unpack("<i8", bytes, anchorAt)),
                    moduleAt = moduleAt, module = (string.unpack("<i8", bytes, moduleAt)),
                    socketAt = socketAt, socket = (string.unpack("<I4", bytes, socketAt)), worldAt = worldAt,
                }
            end
        end
        from = s + #K.ends
    end
    return out
end
M.ends = ends

local function put(bytes, at, packed)
    return bytes:sub(1, at - 1) .. packed .. bytes:sub(at + #packed)
end

local function subsystem()
    local ps = native.first("VoyagePersistentSubsystem")
    return ps and ps:IsValid() and ps or nil
end

local function on() return CFG.ENABLED and native.persistOn end

-- The level an object lies in, from its full name.
local function levelOf(o)
    if not (o and o:IsValid()) then return nil end
    return (o:GetFullName() or ""):match("%s(%S-):PersistentLevel%.")
end

-- Why the actor is not this module's, or nil; and true when another module is
-- to send it.
local function skip(actor)
    local name = actor:GetClass():GetFName():ToString()
    if CFG.SKIP_NAMES[name] then return name end
    -- A child actor (a gyrocopter's light) is made by its parent in every
    -- game: sent as well, each game had two, and the copy went round as
    -- "changed, made anew" while the gyrocopter moved (user 2026-12-18).
    local okP, parent = pcall(function() return actor:GetParentActor() end)
    if okP and parent and parent:IsValid() then return "child actor" end
    for _, path in ipairs(CFG.SKIP_CLASSES) do
        local c = const(path)
        if c and c:IsValid() and actor:IsA(c) then return path, true end
    end
    for _, path in ipairs(CFG.SKIP_COMPONENTS) do
        local c = const(path)
        if c and c:IsValid() then
            local comp = actor:GetComponentByClass(c)
            if comp and comp:IsValid() then return path, true end
        end
    end
    local root = actor.RootComponent
    if root and root:IsValid() and root:IsSimulatingPhysics(FName("None")) then return "loose" end
    -- A thing of the level (see the top): in another level than the player's
    -- controller.
    local okL, other = pcall(function()
        local mine, its = levelOf(localPC()), levelOf(actor)
        return mine and its and mine ~= its
    end)
    if okL and other then return "the level it lies in" end
    return nil
end
M.skip = skip

-- How many spawners of the level are loaded, and whether one of them made
-- the thing with this save id.
local function spawnedByLevel(id)
    local n, hit = 0, false
    for _, c in ipairs(native.all(CFG.SPAWNER, 0x30) or {}) do
        local ok, spawned = pcall(function() return c:IsValid() and c.SpawnedId end)
        if ok and spawned then
            n = n + 1
            if spawned == id then hit = true end
        end
    end
    return hit, n
end

local function idOf(pc)
    local id = pc.PersistentUniqueId
    if not id or id == 0 then return nil end
    return id
end

-- Measured to the nearest point of the thing's bounds, not to its origin: a
-- mounted cable's origin is its first end, and a fuel hose laid 33 m up a
-- wall had it at the top while the player stood at the bottom, 34.7 m away
-- (user 2026-12-18): the hose was never sent, and the guest saw only the
-- green route of it. A cable is laid 50 m at most.
local function near(actor)
    local pc = localPC()
    local p = pc and pc.Pawn
    if not (p and p:IsValid()) then return false end
    local b = p:K2_GetActorLocation()
    local a, e = actor:K2_GetActorLocation(), { X = 0, Y = 0, Z = 0 }
    pcall(function()
        local o, x = {}, {}
        actor:GetActorBounds(false, o, x, false)   -- once a new thing (q.checked)
        local c, h = (o.X and o) or o.Origin, (x.X and x) or x.BoxExtent
        if c and c.X and h and h.X then a, e = c, h end
    end)
    local function off(c, h, v) return math.max(math.abs(v - c) - h, 0) end
    local dx, dy, dz = off(a.X, e.X, b.X), off(a.Y, e.Y, b.Y), off(a.Z, e.Z, b.Z)
    return dx * dx + dy * dy + dz * dz <= CFG.REACH * CFG.REACH
end

-- The record as the game would save it, or nil and why.
local function record(ps, pc)
    local t0 = now()
    local bytes, why = native.saveBytes(ps, pc)
    local ms = (now() - t0) * 1000
    if ms > 2 and log.debugOn then log.debug("placed: record read in %.1f ms (%d bytes)", ms, bytes and #bytes or 0) end
    return bytes, why
end

-- How the other games name a thing (power.lua's keys), and the thing here.
local function refOf(actor)
    if not (actor and actor:IsValid()) then return nil end
    return power.keyOf(actor)
end
local function actorOf(ref)
    local o = power.resolveKey(ref)
    return o and o:IsValid() and o or nil
end

local function components(actor, classPath)
    local out = {}
    for _, e in ipairs(actor:K2_GetComponentsByClass(const(classPath)) or {}) do
        local c = e
        pcall(function() c = e:get() end)
        out[#out + 1] = c
    end
    return out
end

local function componentNamed(actor, name)
    for _, c in ipairs(components(actor, CFG.SCENE_PATH)) do
        local ok, n = pcall(function() return c:GetFName():ToString() end)
        if ok and n == name then return c end
    end
end

local function runtimeIdOf(actor)
    local c = const(CFG.PERSIST_PATH)
    local pc = c and actor:GetComponentByClass(c)
    local id = pc and pc:IsValid() and pc.PersistentUniqueIdRuntime
    return id and id ~= 0 and id or nil
end

local function kml() return const(CFG.KML) end

-- Sender: the socket each saved end is plugged into: of the sockets with the
-- end's socket id (the same id on every module of a kind), the one where the
-- record has the end. Its runtime id cannot tell: the boat's own sockets have
-- none (AnchorId 0, read live 2026-12-17). Looked for where the cable has its ends now
-- (its origin and SocketTransformB, as mounted.lua): the record's places are the world's
-- as it was written, and on a sailing boat all were far behind, the ends went out as
-- unknown and the others' copies hung loose (2027-01-02).
-- known: the ends found before, for one that is not found now.
local function endsText(bytes, actor, known)
    local list = ends(bytes)
    if #list == 0 then return "-", known end
    local sockets = native.all(CFG.SOCKET) or {}
    local okN, here = pcall(function()
        local b = actor.SocketTransformB.Translation
        return { actor:K2_GetActorLocation(), kml():TransformLocation(actor:GetTransform(), { X = b.X, Y = b.Y, Z = b.Z }) }
    end)
    local function nearest(id, x, y, z)
        local best, bestD = nil, CFG.END_REACH * CFG.END_REACH
        for _, s in ipairs(sockets) do
            local okS, sid = pcall(function() return s.SocketId end)
            if okS and sid == id then
                local l = s:K2_GetComponentLocation()
                local d = (l.X - x) ^ 2 + (l.Y - y) ^ 2 + (l.Z - z) ^ 2
                if d <= bestD then best, bestD = s, d end
            end
        end
        return best and power.socketKeyOf(best)
    end
    local parts = {}
    for i, e in ipairs(list) do
        local l = okN and here[i]
        parts[i] = l and nearest(e.socket, l.X, l.Y, l.Z) or nearest(e.socket, string.unpack("<ddd", bytes, e.worldAt))
            or known and known[i] or "-"
    end
    return table.concat(parts, ";"), parts
end

local function fmt(n) return string.format("%.3f", n) end

local function send(id, e, bytes, actor)
    -- Too large is too large for good: not read again every second (check),
    -- a 2 MB record took 15 ms a read (2026-12-18). The size is known before
    -- the hex text is made.
    if 2 * #bytes > CFG.MAX_HEX then
        e.big = true
        once("big" .. id, "placed: %s %s has a record of %d bytes, too large to send", e.cls, id, #bytes)
        return
    end
    local text = hex(bytes)
    local root = actor.RootComponent
    local parent = root and root:IsValid() and root:GetAttachParent()
    local pref, part, tf = "-", "-", nil
    if parent and parent:IsValid() then
        local ref = refOf(parent:GetOwner())
        if ref then
            pref, part = ref, parent:GetFName():ToString()
            tf = kml():MakeRelativeTransform(root:K2_GetComponentToWorld(), parent:K2_GetComponentToWorld())
        end
    end
    tf = tf or actor:GetTransform()
    local l, r = tf.Translation, kml():Quat_Rotator(tf.Rotation)
    local t0 = now()
    local endsT
    endsT, e.ends = endsText(bytes, actor, e.ends)
    local ms = (now() - t0) * 1000
    e.sent, e.at = bytes, now()
    local wire = props.wire(tostring(id))
    e.wire = wire
    net.send("plc", wire, e.path, pref, part, fmt(l.X), fmt(l.Y), fmt(l.Z),
        fmt(r.Pitch), fmt(r.Yaw), fmt(r.Roll), endsT, text, tostring(id))
    if log.debugOn then
        log.debug("placed: %s %s sent (%d bytes, on %s/%s, ends %s, found in %.1f ms)", e.cls, wire, #bytes, pref, part, endsT, ms)
    end
end

-- The socket of a copy that is joined to another than the copy's other socket
-- in this game, and that other one's key; nil when both are free or joined to
-- each other, or when the copy is not in two sockets here. plug: the keys of
-- its two sockets (ownEnds).
local function heldElse(plug)
    if not plug or #plug ~= 2 then return nil end
    local sa, sb = power.findSocket(plug[1]), power.findSocket(plug[2])
    if not (sa and sa:IsValid() and sb and sb:IsValid()) then return nil end
    for i = 1, 2 do
        local s, other = i == 1 and sa or sb, i == 1 and sb or sa
        local ok, o = pcall(function() return s:GetConnectedSocket() end)
        if ok and o and o:IsValid() and o:GetAddress() ~= other:GetAddress() then
            local okK, k = pcall(power.socketKeyOf, o)
            return plug[i], okK and k or "?"
        end
    end
    return nil
end

-- True when the game itself threw this copy out, which is no removal to tell
-- the others. A mounted cable whose two sockets are here and that is built
-- tries each tick to join them; after three ticks in which they are not
-- joined to each other it removes itself (the game's tick of the cable, read
-- in the program 2026-12-19: a count at the end of the object, Remove without
-- a player at 3). So a copy plugged into a socket that holds something else
-- in this game was gone 63 ms after it was made; its end went out as taken
-- away, and the hose its placer had just laid was gone in every game, three
-- hoses in a row (reports 20261219-204010; the socket there still held a hose
-- of the save that everyone else had taken away). A player cannot take a copy
-- away in that state: it does not live that long. Asked by props.lua as the
-- thing ends (it sends removals too) and by ended() below; the answer of the
-- first is kept.
local function thrownOut(localId)
    local c = copies[localId]
    if not c or own[localId] or taken[localId] or not c.plug then return false end
    if c.out == nil then
        local at, by = heldElse(c.plug)
        c.out, c.outAt, c.outBy = at ~= nil, at, by
    end
    return c.out
end
M.thrownOut = thrownOut

local function ended(localId, reason, l)
    local e = own[localId]
    local c = copies[localId]
    local out = reason == 0 and thrownOut(localId)
    if c and c.msg and reason ~= 0 and not taken[localId] then away[c.wire] = { msg = c.msg, l = l } end
    own[localId], copies[localId] = nil, nil
    if c and byWire[c.wire] == localId then byWire[c.wire] = nil end
    local wasTaken = taken[localId]
    taken[localId] = nil
    local entry = e or c
    if entry then native.release(entry.h) end
    if out then
        -- Kept and tried again each second: made once the socket is free
        -- (onPlaced looks first).
        if c.src and not waiting[c.wire] then waiting[c.wire] = { msg = c.src, at = now() } end
        log.error("placed: %s %s cannot be plugged in here: its socket %s is joined to %s in this game. The game took the copy away; the others keep theirs, and it is made here once the socket is free",
            c.cls or "?", c.wire, tostring(c.outAt), tostring(c.outBy))
        return
    end
    -- Destroyed: taken away (not streamed out). A copy taken here goes too.
    if reason ~= 0 or wasTaken or not entry then return end
    -- The name it went out under, not asked for now: props.lua hears the end
    -- too and has given the name back by then. Asked here it was the bare save
    -- id, which no other game knows this thing by, and which may be another
    -- thing there (a guest's module taken away stayed at the host, 2026-12-19).
    -- The game says itself what an end is: what it unloads (from some 400 m on)
    -- ends with reason 3, only what is destroyed with 0 (measured 2026-12-19).
    local wire = entry.wire
    if not wire then return end
    -- Nor one made on another player's word through props.lua ("gone"): each of
    -- seven guests sent it back, and the host passed every one on (2026-12-19).
    if props.goneSince and props.goneSince(wire) then return end
    net.send("plcx", wire)
    log.debug("placed: %s %s taken away here, sent", entry.cls or "?", wire)
end

-- How far a thing is built, as a number that changes while the game builds
-- it (a mounted cable's BuiltSections); nil for a thing that has none.
local function builtOf(actor)
    local ok, n = pcall(function() return actor.BuiltSections end)
    return ok and math.type(n) == "integer" and n or nil
end

local function watch(actor, localId)
    local l = actor:K2_GetActorLocation()
    return native.watchEnd(actor, function(reason) ended(localId, reason, { X = l.X, Y = l.Y, Z = l.Z }) end)
end

-- A new save component, SETTLE s after it was made. True: done with it.
local function look(q, ps, t)
    local pc = native.get(q.h)
    if not (pc and pc:IsValid()) then return true end
    local actor = pc:GetOwner()
    if not (actor and actor:IsValid()) then return true end
    local id = idOf(pc)
    if not id then return t - q.at > CFG.WAIT end
    local key = tostring(id)
    if own[key] or copies[key] or (props.isCopy and props.isCopy(key)) then return true end
    local rt = pc.PersistentUniqueIdRuntime
    if not rt or rt == 0 then return t - q.at > CFG.WAIT end
    if not (base and rt > base) then return true end
    -- Named by another module already (a blueprint turned into it, build.lua):
    -- sent here as well, every other game had two of it. Asked at every look:
    -- asked at the first one only, a mounted cable and a wireless socket whose
    -- blueprint was told as built during the STABLE s went out twice (build
    -- test over all items, 2026-12-19).
    if props.isOwnNew and props.isOwnNew(key) then return true end
    local cls = actor:GetClass():GetFName():ToString()
    if not q.checked then
        local why, theirs = skip(actor)
        if why then
            once("skip" .. cls, "placed: %s left to the module of %s", cls, why)
            if theirs and not CFG.OTHER_NAMES[why] and not noted["unnamed" .. cls] and near(actor) then
                unnamed[#unnamed + 1] = { h = native.keep(pc), at = t, cls = cls, why = why }
            end
            return true
        end
        if not near(actor) then
            once("far" .. key, "placed: new %s %s is farther than %d cm, not sent", cls, key, CFG.REACH)
            return true
        end
        local okS, made, n = pcall(spawnedByLevel, id)
        if okS and made then
            once("skip" .. cls, "placed: %s left to the module of %s", cls, "the level's own spawner")
            return true
        end
        q.spawners = okS and n or -1
        q.checked = true
    end
    if q.again and t < q.again then return false end
    local bytes, err = record(ps, pc)
    if not bytes then
        q.norec, q.again = q.norec or t, t + 0.5
        if t - q.norec <= CFG.RECORD_WAIT then return false end
        once("rec" .. cls, "placed: no record for %s after %d s: %s", cls, CFG.RECORD_WAIT, tostring(err))
        return true
    end
    if q.norec and log.debugOn then
        log.debug("placed: %s %s has its record after %.1f s", cls, key, t - q.norec)
        q.norec = nil
    end
    -- Still being built: wait until it stays the same.
    if bytes ~= q.last then
        q.last, q.still = bytes, t
        return false
    end
    if t - q.still < CFG.STABLE then return false end
    local full = actor:GetClass():GetFullName()
    local e = { h = native.keep(pc), cls = cls, once = q.once, path = full and full:match("%S+%s+(%S+)") or cls }
    props.registerOwn(key, pc)
    own[key] = e
    e.tag = watch(actor, key)
    e.built = builtOf(actor)
    -- A thing the game builds in steps goes out with its record of now. The
    -- record read above is the one the first look had the game write (there
    -- was none), a second after the thing was made, and it stays that one:
    -- "the same for STABLE s" says nothing about the building. A short cable
    -- is finished in that second: the record said 1 of 2 sections, the
    -- number noted here was 2 already, so check() never saw it change and
    -- nothing went out again. A guest's thin cables lay half built, one
    -- stretch glowing, in the host's game until the guest's game rewrote its
    -- records ten minutes later and all of them came anew at once (23:10:47
    -- and 23:20:48, user 2026-12-19: "finished in his game but not in mine").
    -- Written anew here, record and number are of the same moment; what is
    -- built after that check() sends.
    if e.built then bytes = native.saveBytes(ps, pc, true) or bytes end
    send(key, e, bytes, actor)
    if log.debugOn then log.debug("placed: %s %s is no spawner's of the level (%d looked at)", cls, key, q.spawners or -1) end
    return true
end

-- For drops.lua: a module this player put down from the inventory goes out
-- from here, with its record, like a placed thing (its kind is another module's
-- otherwise, skip). Once only: what changes in it afterwards its own module
-- sends by its name (power, boxes, sigsync). True when it is taken.
function M.take(actor)
    if not on() then return false end
    local pc = actor:GetComponentByClass(const(CFG.PERSIST_PATH))
    local h = pc and pc:IsValid() and native.keep(pc)
    if not h then return false end
    queue[#queue + 1] = { h = h, at = now() - CFG.SETTLE, checked = true, once = true }
    return true
end

-- The state of a loose thing for its drop line, and set on the copy made from
-- one (drops.lua): "" when there is none or it is too large.
function M.recordOf(actor)
    if not on() then return "" end
    local ps = subsystem()
    local pc = actor:GetComponentByClass(const(CFG.PERSIST_PATH))
    local bytes = ps and pc and pc:IsValid() and native.saveBytes(ps, pc, true)
    if not bytes or 2 * #bytes > CFG.MAX_HEX then return "" end
    return hex(bytes)
end
function M.applyRecord(actor, text)
    local ps, bytes = on() and subsystem() or nil, unhex(text)
    if not ps then return false, "no save record calls here" end
    if not bytes then return false, "it came broken" end
    return native.applyProps(ps, actor, bytes)
end

-- Own things whose record changed go out again.
-- Did this game save since `ago` s? Each save rewrites the records of the
-- own things without a change anyone sees: every cable went out anew at each
-- autosave (04:01:33, 04:54:38 one second after the save, user 2026-12-18)
-- and every other game made all its copies again, 5 KB and a few ms each.
-- What is read in the check after a save is taken as sent. A change made in
-- the same second as the save goes with its next change; a joiner has it from
-- the save anyway. A save still being written counts: at a guest it took 2 s, its
-- records changed within them, and all seven cables went out anew (2027-01-02).
local function savedWithin(ago)
    local ok, yes = pcall(function()
        local s = native.first("VoyageGameStateSubsystem")
        return s:GetTimeSinceLastSave() <= ago + 0.5 or s:HasPendingSaveGame() == true
    end)
    return ok and yes
end

local function check(ps, t)
    if t - lastCheck < CFG.CHECK then return end
    local ago = t - lastCheck
    lastCheck = t
    local saved, kept = savedWithin(ago), 0
    for key, e in pairs(own) do
        local pc = native.get(e.h)
        local actor = pc and pc:IsValid() and pc:GetOwner()
        if not (actor and actor:IsValid()) then
            own[key] = nil
        elseif not (e.big or e.once) then
            -- Built further since it went out: the record the game keeps is
            -- the one of its first second (written once, then only by a save),
            -- so it never changed, and what a save then wrote was taken as the
            -- save's doing. A guest's cables stayed half built in the other
            -- games, 2 of 5 sections, and so in the save a joiner loads
            -- (reports 20261219-005301). Its record is written anew once the
            -- number stood still for STABLE s, and goes out, save or not.
            local built = builtOf(actor)
            if built ~= e.built then e.built, e.builtAt = built, t end
            local fresh
            if e.builtAt and t - e.builtAt >= CFG.STABLE then
                e.builtAt = nil
                fresh = native.saveBytes(ps, pc, true)
                if fresh and fresh ~= e.sent then
                    send(key, e, fresh, actor)
                    if log.debugOn then log.debug("placed: %s %s built further (%s), sent again", e.cls, key, tostring(built)) end
                end
            end
            local bytes = not fresh and record(ps, pc)
            if bytes and bytes ~= e.sent then
                if saved then
                    e.sent, kept = bytes, kept + 1
                else
                    send(key, e, bytes, actor)
                end
            end
        end
    end
    if kept > 0 and log.debugOn then log.debug("placed: %d record(s) rewritten by the save, not sent", kept) end
end

-- What was left to another module and has no name after NAMED_WAIT s: said in
-- the log, with what it is. Not a thing on a player's body (each game's own).
local function namedYet(t)
    if #unnamed == 0 or t - lastNamed < 1 then return end
    lastNamed = t
    for i = #unnamed, 1, -1 do
        local u = unnamed[i]
        if t - u.at >= CFG.NAMED_WAIT then
            table.remove(unnamed, i)
            local ok, err = pcall(function()
                local pc = native.get(u.h)
                local actor = pc and pc:IsValid() and pc:GetOwner()
                local id = actor and actor:IsValid() and idOf(pc)
                if not id then return end
                id = tostring(id)
                if props.isOwnNew(id) or props.isCopy(id) or props.wire(id) ~= id then return end
                local on = actor:GetAttachParentActor()
                if on and on:IsValid() and on:IsA(const("/Script/Engine.Pawn")) then return end
                if noted["unnamed" .. u.cls] then return end
                noted["unnamed" .. u.cls] = true
                log.info("placed: new %s %s was sent by no module (left to %s): the others do not have it", u.cls, id, u.why)
            end)
            native.release(u.h)
            if not ok then log.error("placed: %s", tostring(err)) end
        end
    end
end

local onPlaced

local function retry(t)
    if t - lastRetry < CFG.RETRY then return end
    lastRetry = t
    local okA, errA = pcall(M.makeAgain)
    if not okA then log.error("placed: %s", tostring(errA)) end
    local list = waiting
    waiting = {}
    for _, w in pairs(list) do
        local ok, err = pcall(onPlaced, w.msg, w)
        if not ok then log.error("placed: %s", tostring(err)) end
    end
end

-- Copies the world unloaded, made again: one a second at most (some 3 ms each).
local function makeAgain()
    local pc = localPC()
    local pawn = pc and pc.Pawn
    if next(away) == nil or not (pawn and pawn:IsValid()) then return end
    local p = pawn:K2_GetActorLocation()
    for wire, w in pairs(away) do
        -- On something that moves (a boat): where that is now.
        local l = w.l
        local on = w.msg[5]:sub(1, 1) == "i" and actorOf(w.msg[5])
        if on then l = on:K2_GetActorLocation() end
        if (l.X - p.X) ^ 2 + (l.Y - p.Y) ^ 2 + (l.Z - p.Z) ^ 2 < CFG.AGAIN ^ 2 then
            away[wire] = nil
            waiting[wire] = waiting[wire] or { msg = w.msg, at = now() }
            return
        end
    end
end

M.makeAgain = makeAgain

-- Loaded from the save (true), new this session (false), or not known (nil):
-- its runtime id is at most the save's largest when this world settled. The
-- tag Restored does not tell it: blueprints the mod made this session had it
-- too (user's game 2026-12-18), and SavedLargestRuntimeId grows with each save,
-- so the value read at the start is kept.
function M.fromSave(actor)
    if not base then return nil end
    local ok, rt = pcall(function()
        return actor:GetComponentByClass(const(CFG.PERSIST_PATH)).PersistentUniqueIdRuntime
    end)
    if not (ok and math.type(rt) == "integer" and rt ~= 0) then return nil end
    return rt <= base
end

function M.tick()
    if not on() then
        once("off", CFG.ENABLED and "placed: the DLL has no save record calls, placed things are not sent" or "placed: off, placed things are not sent")
        return
    end
    local ps = subsystem()
    if not ps then return end
    if not follower then
        follower = native.follow(CFG.PERSIST)
        if not follower then return end
        local okB, b = pcall(function() return ps.SavedLargestRuntimeId end)
        base = okB and math.type(b) == "integer" and b or nil
        log.debug("placed: watching new things (runtime ids above %s)", tostring(base))
        if not base then once("nobase", "placed: the save's largest runtime id is not known, nothing is sent") end
    end
    local t = now()
    for _, pc in ipairs(native.made(follower)) do
        local h = native.keep(pc)
        if h then queue[#queue + 1] = { h = h, at = t } end
    end
    local looked, i = 0, 1
    while i <= #queue and looked < CFG.NEW do
        local q = queue[i]
        if t - q.at < CFG.SETTLE then break end
        looked = looked + 1
        local okL, done = pcall(look, q, ps, t)
        if not okL then log.error("placed: %s", tostring(done)) end
        if not okL or done then
            native.release(q.h)
            table.remove(queue, i)
        else
            i = i + 1
        end
    end
    check(ps, t)
    namedYet(t)
    retry(t)
end

-- The world to make a thing in: the subsystem lives in it.
local function worldOf(ps)
    local w = ps:GetOuter()
    if w and w:IsValid() then return w end
    return nil
end

-- The class, or nil while it loads beside the game (assets.lua: a cable kind
-- nobody here used yet is not loaded) and "failed" when it will not load.
local function classOf(path)
    local c = StaticFindObject(path)
    if c and c:IsValid() then return c end
    if assets.failed(path) then return nil, "failed" end
    c = assets.want(path)
    if c and c:IsValid() then return c end
    return nil
end

-- The module a socket belongs to (its ModuleOwner; the boat's own sockets
-- sit on a socket actor and belong to a module of the boat), or nil.
local function moduleOf(sock)
    local ok, m = pcall(function() return sock.ModuleOwner:Get() end)
    if ok and m and m:IsValid() then return m end
    local o = sock:GetOwner()
    local mc = o and o:IsValid() and o:GetComponentByClass(const(CFG.MODULE_PATH))
    return mc and mc:IsValid() and mc or nil
end

-- The record with this game's numbers for its ends, or nil and the socket
-- when one is not here (yet). Third, the keys of the sockets it is plugged
-- into here.
-- The socket's own number is one of them. It is the same in every game for
-- the sockets of the level and of the boat, and another in each game for the
-- sockets of what a player built in the session (a data port, a cable
-- extender, a battery pack: "VoyageModuleSocketView3 here has id 1477380955,
-- the record 1024537791", 11 sockets in one evening's log of the host, 16 the
-- session before). The game looks a saved end's socket up by that number, so
-- a mounted cable from another player stayed unplugged at such a socket: "the
-- number display shows what arrives for the other player, not for me" (user
-- 2026-12-20, a display fed through an extender the guest had built). The
-- sender names the socket by its thing and its name, which is how it is
-- found here; its number in this game is written into the record.
local function ownEnds(bytes, text)
    if text == "-" then return bytes end
    local list = ends(bytes)
    local plug = {}
    local i = 0
    for key in (text .. ";"):gmatch("([^;]*);") do
        i = i + 1
        local e = list[i]
        if e and key ~= "-" then
            local s = power.findSocket(key)
            if not (s and s:IsValid()) then return nil, key end
            local okS, sid = pcall(function() return s.SocketId end)
            if not (okS and math.type(sid) == "integer" and sid >= 0 and sid <= 0xFFFFFFFF) then
                log.debug("placed: socket %s here has no number to be read (%s): end left as it came", key, tostring(sid))
            else
                if sid ~= e.socket then
                    log.debug("placed: socket %s has the number %d here, %d in the record: this game's is written in", key, sid, e.socket)
                    bytes = put(bytes, e.socketAt, string.pack("<I4", sid))
                end
                plug[#plug + 1] = key
                -- An end on a thing with a runtime id names it so; the boat's
                -- own sockets name none (0), and stay so.
                local o = s:GetOwner()
                local rt = e.anchor ~= 0 and o and o:IsValid() and runtimeIdOf(o)
                if rt then bytes = put(bytes, e.anchorAt, string.pack("<i8", rt)) end
                local m = moduleOf(s)
                local okM, addr = pcall(function() return m.ModuleAddressCached end)
                if m and okM and math.type(addr) == "integer" then
                    bytes = put(bytes, e.moduleAt, string.pack("<i8", addr))
                end
                local l = s:K2_GetComponentLocation()
                bytes = put(bytes, e.worldAt, string.pack("<ddd", l.X, l.Y, l.Z))
            end
        end
    end
    return bytes, nil, plug
end
M.ownEnds = ownEnds

-- Takes our copy of wire away for good (a newer state came, or the placer
-- took it): no word goes back.
local function dropCopy(wire)
    local key = byWire[wire]
    local c = key and copies[key]
    if not c then return false end
    local pc = native.get(c.h)
    local actor = pc and pc:IsValid() and pc:GetOwner()
    native.unwatchEnd(c.tag)
    native.release(c.h)
    copies[key], byWire[wire] = nil, nil
    -- Not a removal to send: the copy is named for the placer's thing (alias),
    -- and its end went out as that thing gone. The host's own save rewrites
    -- its cables' records, each went out anew, the guest made its copies
    -- again, and the host lost four thin power cables on the boat at once
    -- (user 2026-12-18, 04:54:38). Far from the player it was taken for
    -- unloading and nothing went (04:01:33, the hoses on land).
    if props.suppressGone then props.suppressGone(key) end
    if actor and actor:IsValid() then persist.destroy(actor) end
    return true
end

-- The copy, made the tested way (see the top of the file): actor, its save
-- component and its save id, or nil and why.
local function make(ps, cls, parent, rel, bytes)
    local w = worldOf(ps)
    if not w then return nil, "no world" end
    local k = kml()
    local relT = k:MakeTransform(rel.loc, rel.rot, { X = 1, Y = 1, Z = 1 })
    local worldT = parent and k:ComposeTransforms(relT, parent:K2_GetComponentToWorld()) or relT
    local q, l = worldT.Rotation, worldT.Translation
    local tf = { Rotation = { X = q.X, Y = q.Y, Z = q.Z, W = q.W },
        Translation = { X = l.X, Y = l.Y, Z = l.Z }, Scale3D = { X = 1, Y = 1, Z = 1 } }
    local actor = ps:SpawnRuntimeActorFromClass(w, cls, nil, tf, { Value = 0 }, nil, {})
    if not (actor and actor:IsValid()) then return nil, "the game made nothing" end
    local okP, why = native.applyProps(ps, actor, bytes)
    if not okP then
        persist.destroy(actor)
        return nil, "its properties were refused: " .. tostring(why)
    end
    if parent then
        actor:K2_AttachToComponent(parent, FName("None"), 1, 1, 1, true)
        actor.RootComponent:K2_SetRelativeLocationAndRotation(rel.loc, rel.rot, false, {}, true)
        local okT, errT = pcall(persist.tell, actor)
        if not okT then log.error("placed: not told what it hangs on: %s", tostring(errT)) end
    end
    local c = const(CFG.PERSIST_PATH)
    local pc = c and actor:GetComponentByClass(c)
    local id = pc and pc:IsValid() and idOf(pc)
    if not id then
        persist.destroy(actor)
        return nil, "no save id here"
    end
    local okR, whyR = native.restore(ps, actor, id)
    if not okR then
        persist.destroy(actor)
        return nil, "the game's restore refused it: " .. tostring(whyR)
    end
    return actor, pc, id
end
M.make = make

local function wait(msg, w, what)
    local wire = msg[3]
    w = w or { msg = msg, at = now() }
    waiting[wire] = w
    if not w.said and now() - w.at > CFG.SAY_WAIT then
        w.said = true
        log("placed: %s %s from player %s still waits for %s", msg[4], wire, tostring(msg.from), what)
    end
end

onPlaced = function(msg, w)
    local wire, path, pref, part = msg[3], msg[4], msg[5], msg[6]
    local endsT, text, raw = msg[13], msg[14], msg[15]
    if not (wire and path and pref and part and endsT and text) then return end
    if not on() then
        once("offrx", "placed: a placed %s came, but the DLL has no save record calls", path)
        return
    end
    local ps = subsystem()
    if not ps then return end
    local bytes = unhex(text)
    if not bytes then
        log.debug("placed: %s %s came broken", path, wire)
        return
    end
    away[wire] = nil
    -- Tried again every second: then only what the index has (a miss that
    -- looks itself goes through every save component).
    local find = w and props.findById or props.findByIdNow
    -- The same thing from the save here: named, not made again. Only one that is from the
    -- save: games give new things the same numbers, and another player's battery was taken
    -- for the one this player had just dropped (22 of 320, two copies on one PC, 2027-01-01).
    if not byWire[wire] and raw and raw ~= wire and not copies[raw] then
        local same = find(raw)
        local thing = same and same:IsValid() and same:GetOwner()
        if thing and thing:IsValid() and M.fromSave(thing) ~= false then
            props.alias(wire, raw, same)
            log.debug("placed: %s %s is %s here already", path, wire, raw)
            return
        end
    end
    -- Here already under its name, but not made by this module (the save a
    -- joiner loaded, or another message made it): the newer state takes its
    -- place, as with a copy. Made beside it, there were two.
    if not byWire[wire] then
        local known = find(wire)
        local id = known and known:IsValid() and idOf(known)
        -- In this world, only not loaded: made beside it, there were two on
        -- the same sockets once it came back.
        if not id and props.savedHere and props.savedHere(wire) then return wait(msg, w, "its older self to load") end
        if id then
            id = tostring(id)
            if own[id] or (props.isOwnNew and props.isOwnNew(id)) then return end
            copies[id], byWire[wire] = { h = native.keep(known), wire = wire, cls = path }, id
        end
    end
    local cls, failed = classOf(path)
    if not cls then
        if not failed then return wait(msg, w, "its class to load") end
        once("cls" .. path, "placed: %s from player %s: no such class here", path, tostring(msg.from))
        return
    end
    local parent
    if pref ~= "-" then
        local o = actorOf(pref)
        parent = o and componentNamed(o, part)
        if not parent then return wait(msg, w, pref .. "/" .. part) end
    end
    local mine, missing, plug = ownEnds(bytes, endsT)
    if not mine then return wait(msg, w, "its end " .. tostring(missing)) end
    -- One of its sockets holds something else here: made now, the game would
    -- throw the copy out three ticks later (thrownOut). It waits for the
    -- socket, as for anything else it needs. Not asked while an older copy of
    -- it is here: that one holds the sockets, and goes just below.
    if not byWire[wire] then
        local at, by = heldElse(plug)
        if at then return wait(msg, w, string.format("its socket %s to be free (joined to %s here)", at, by)) end
    end
    -- A newer state: the copy is made anew from it.
    if dropCopy(wire) then log.debug("placed: %s %s changed in player %s's game, made anew", path, wire, tostring(msg.from)) end
    local rel = {
        loc = { X = tonumber(msg[7]) or 0, Y = tonumber(msg[8]) or 0, Z = tonumber(msg[9]) or 0 },
        rot = { Pitch = tonumber(msg[10]) or 0, Yaw = tonumber(msg[11]) or 0, Roll = tonumber(msg[12]) or 0 },
    }
    local t0 = now()
    local actor, pc, id = make(ps, cls, parent, rel, mine)
    local ms = (now() - t0) * 1000
    if not actor then
        log("placed: %s %s from player %s could not be made: %s", path, wire, tostring(msg.from), tostring(pc))
        return
    end
    local key = tostring(id)
    props.alias(wire, key, pc)
    if net.isHost() then props.nameForJoiners(key, wire) else persist.keepOut(actor) end
    local e = { h = native.keep(pc), wire = wire, cls = path, msg = not net.isHost() and msg or nil,
        src = msg, plug = plug and #plug == 2 and plug or nil }
    copies[key], byWire[wire] = e, key
    e.tag = watch(actor, key)
    log.debug("placed: %s %s from player %s made here as %s in %.1f ms", path, wire, tostring(msg.from), key, ms)
end

local function onTaken(msg)
    local wire = msg[3]
    if not wire then return end
    waiting[wire], away[wire] = nil, nil
    if dropCopy(wire) then
        log.debug("placed: %s taken away in player %s's game, here too", wire, tostring(msg.from))
        return
    end
    local pc = props.findByIdNow(wire)
    if not (pc and pc:IsValid()) then
        if props.keepGone and props.keepGone(wire) then log.debug("placed: %s taken away while it is not loaded here", wire) end
        return
    end
    local actor = pc:GetOwner()
    if not (actor and actor:IsValid()) then return end
    local id = idOf(pc)
    if id then taken[tostring(id)] = true end
    persist.destroy(actor)
    log.debug("placed: %s taken away in player %s's game, here too", wire, tostring(msg.from))
end

function M.handle(msg)
    local kind = msg[1]
    if (kind == "plc" or kind == "plcx") and not CFG.ENABLED then return true end
    if kind == "plc" then
        local ok, err = pcall(onPlaced, msg)
        if not ok then log.error("placed: %s", tostring(err)) end
        return true
    end
    if kind == "plcx" then
        local ok, err = pcall(onTaken, msg)
        if not ok then log.error("placed: %s", tostring(err)) end
        return true
    end
    return false
end

function M.init(netModule, logFn, localPCFn)
    net, log, localPC = netModule, log.of(logFn), localPCFn
    props, persist, assets, power = require("props"), require("persist"), require("assets"), require("power")
    props.thrownOut = thrownOut
end

function M.reset()
    for _, q in ipairs(queue) do native.release(q.h) end
    for _, u in ipairs(unnamed) do native.release(u.h) end
    unnamed, lastNamed = {}, -100
    for _, e in pairs(own) do native.unwatchEnd(e.tag) native.release(e.h) end
    for _, e in pairs(copies) do native.unwatchEnd(e.tag) native.release(e.h) end
    follower, base, queue, own, copies, byWire, waiting, taken, away = nil, nil, {}, {}, {}, {}, {}, {}, {}
    lastCheck, lastRetry = -100, -100
end

return M
