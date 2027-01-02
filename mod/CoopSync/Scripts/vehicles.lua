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
local native = require("native")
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

-- A vehicle built this session (the gyrocopter, user 2026-12-13) has another
-- save id in each game: keyed by its bare id, the host's v-…3054 and the
-- guests' v-…2920 and v-…1296 were three vehicles, so nobody saw another sit
-- in it, fly it or fold its rotor. Keyed by props.wire, as cables and drops
-- are: the builder's tagged id (h-…) in every game. One from the save keeps
-- its bare id, the same everywhere.
local props
function M.keyFor(id)
    if not id or id == 0 then return nil end
    local raw = tostring(id)
    if props == nil then
        local ok, p = pcall(require, "props")
        props = ok and p or false
    end
    if props and props.wire then
        local ok, w = pcall(props.wire, raw)
        if ok and w then raw = w end
    end
    return "v" .. raw
end

-- The gyro's anchor (user 2026-12-14: placed in one game, not seen in the
-- other). It is no item of its own: the gyro has two mooring sockets
-- (MooringSocketA/B, UModuleSocketComponent), and its anchor is a hook line
-- (BP_ModuleCable_Hook_C, a ModulesConnectCable with bMooringCable) from one
-- of them whose other end, the hook, lies in the world, plugged into nothing.
-- power.lua sends it as any cable (socket key "i<id>#MooringSocket|-"), but
-- the copy's check for mooring lines removed it 5 s later because it "never
-- got into both sockets" (host log 2026-12-14, every gyro hook of both
-- guests), and laying it took the boat over ("mooring ..., I steer now").
-- power.lua asks these two to tell such a line from a boat's mooring line.
-- Socket key ("i" .. wired id .. "#" .. name, power.lua) -> the vehicle's key
-- (the same wired id, M.keyFor) when it is a vehicle known here, else nil.
function M.vehicleOfSocket(sock)
    if type(sock) ~= "string" then return nil end
    local id = sock:match("^i([^#]+)#")
    local key = id and ("v" .. id)
    if key and vehicles[key] then return key end
    return nil
end

-- A module's key (power.lua: "i" .. wired id) -> the key of the vehicle whose
-- own module it is ("v" .. the same id), when that is a vehicle known here.
function M.ofModule(moduleKey)
    if type(moduleKey) ~= "string" then return nil end
    -- (One of several modules of an actor has "~" and its name behind the actor's key.)
    local id = moduleKey:match("^i([^~#|]+)")
    local key = id and ("v" .. id)
    if key and vehicles[key] then return key end
    return nil
end

-- Does this player drive the vehicle that module is the module of, now?
function M.drives(moduleKey)
    return driving ~= nil and M.ofModule(moduleKey) == driving
end

-- A vehicle's anchor: one end in a vehicle's socket, the other loose ("-").
-- The vehicle's key, or nil.
function M.anchorOf(sockA, sockB)
    if sockA == "-" and sockB ~= "-" then return M.vehicleOfSocket(sockB) end
    if sockB == "-" and sockA ~= "-" then return M.vehicleOfSocket(sockA) end
    return nil
end

local function keyOf(a)
    local pc = a:GetComponentByClass(StaticFindObject(PERSIST_CLASS))
    local id = pc and pc:IsValid() and pc.PersistentUniqueId
    return M.keyFor(id)
end

local function isA(a, className)
    local cls = StaticFindObject(className)
    return cls ~= nil and cls:IsValid() and a:IsA(cls)
end

-- props.lua: a vehicle another game runs. Its end here is a lost copy's (one left
-- behind by a boat it followed was destroyed by the game, and told, it was taken from
-- the player who had it: upstream 0.2.65). Nobody's yet: the host's, whose save has it.
-- wireId: its name in every game. props.lua has it from before it freed the id: asked
-- after that, a vehicle built this session was looked up by its bare id, as nobody's.
function M.notMine(a, wireId)
    if not isA(a, VEHICLE_CLASS) or isA(a, BOAT_CLASS) or isA(a, DRONE_CLASS) then return false end
    -- (One placed in the level goes by its path there, and by its save id here.)
    local key = wireId and wireId:sub(1, 1) ~= "/" and "v" .. wireId or keyOf(a)
    if not key or owner[key] == "me" then return false end
    return owner[key] ~= nil or not net.isHost()
end

local function scan()
    lastScan = now()
    local fresh = {}
    local boatCls, droneCls = StaticFindObject(BOAT_CLASS), StaticFindObject(DRONE_CLASS)
    local ok, found = pcall(native.all, "VoyageVehiclePawn", 0x10)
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
    -- One just built goes by its own number until the shared one is known here, a look later.
    local was = {}
    for key, p in pairs(vehicles) do was[p] = key end
    for key, p in pairs(fresh) do
        local old = was[p]
        if old and old ~= key and not fresh[old] and not vehicles[key] then M.renamed(old, key) end
    end
    vehicles = fresh
end

-- The actor found by a vehicle's path, kept (P19): a StaticFindObject per
-- followed vehicle per frame. Held (native.heldFields): a vehicle streamed out
-- is freed between two frames, and IsValid on it read freed memory. Looked up
-- by path again every HANDLE_RECHECK s, when gone, and when the path changed
-- (the list is rebuilt).
local HANDLE_RECHECK = 1
local handles = {}          -- key -> { path, a, at }
local handleEntry = native.heldFields("a")

local function actorOf(key)
    local p = vehicles[key]
    if not p then return nil end
    local h = handles[key]
    if h and h.path == p and now() - h.at < HANDLE_RECHECK then
        local a = h.a
        if a then return a end
    end
    local a = StaticFindObject(p)
    if a and a:IsValid() then
        if not h then
            h = handleEntry({})
            handles[key] = h
        end
        h.path, h.a, h.at = p, a, now()
        return a
    end
    handles[key] = nil
end

-- A copy another player drives and the boats do not push each other. It is put where its driver
-- has it, whatever is in the way: a gyro set down on the boat's landing pad by a guest stood a little
-- deeper in the deck here, and pressed the boat under, 9 degrees and the rail in the water. In its driver's game it stands on that boat as ever, and here again once it is
-- this game's to move.
-- The game keeps this for each part by itself, and the landing pad, a workbench, a wall socket are
-- actors of their own that hang on the boat and push it as one piece with it (apart from the hull
-- alone it was pressed under all the same). So with every one of them, and again
-- every PHYSICS_RECHECK while it is near: something may have been built since. All of them are kept by a
-- hold and get it back at the end of the ride, also what has left the boat meanwhile (a crate a forklift
-- then drove through). Never a character: whoever is at the helm hangs on the boat, and would have walked
-- through that vehicle from then on.
local apartOf = {}              -- key -> { [address of a boat or of what hangs on it] = hold }
-- cm: a boat further off is left alone. Asked again after each third of it, and for the place the copy
-- is about to be put: one 160 m astern here was set onto the deck its driver had it on, still pushing,
-- and the boat heeled 58 degrees.
M.APART_REACH = 15000
M.apartAt = {}                  -- key -> where it was asked for last
local function forgetApart(key)
    for _, h in pairs(apartOf[key] or {}) do native.unhold(h) end
    apartOf[key], M.apartAt[key] = nil, nil
end
function M.apartFromBoats(a, apart, key, to)
    key = key or a:GetAddress()
    local was = apartOf[key]
    if not (apart or was) then return 0 end
    local ps = FindFirstOf("VoyagePersistentSubsystem")
    if not (ps and ps:IsValid()) then return 0 end
    local n = 0
    if not apart then
        for _, h in pairs(was) do
            local x = native.held(h)
            if x and pcall(function() ps:EnableCollisionsBetweenActors(a, x, true) end) then n = n + 1 end
        end
        forgetApart(key)
        return n
    end
    was = was or {}
    apartOf[key] = was
    local own, at = a:GetAddress(), to or a:K2_GetActorLocation()
    M.apartAt[key] = { X = at.X, Y = at.Y, Z = at.Z }
    local char = StaticFindObject("/Script/Engine.Character")
    local function one(x)
        local addr = x:GetAddress()
        if addr == own or was[addr] and native.held(was[addr]) or x:IsA(char) then return end
        ps:EnableCollisionsBetweenActors(a, x, false)
        was[addr], n = native.hold(x), n + 1
    end
    for _, b in pairs(require("boat").list() or {}) do
        pcall(function()
            local l = b:K2_GetActorLocation()
            if (l.X - at.X) ^ 2 + (l.Y - at.Y) ^ 2 > M.APART_REACH ^ 2 then return end
            one(b)
            local hang = {}
            b:GetAttachedActors(hang, true, true)
            for _, e in pairs(hang) do
                pcall(function()
                    local x = e.get and e:get() or e
                    if x and x:IsValid() then one(x) end
                end)
            end
        end)
    end
    return n
end
function M.apartFar(key, to)
    local w = M.apartAt[key]
    return not w or (w.X - to.X) ^ 2 + (w.Y - to.Y) ^ 2 + (w.Z - to.Z) ^ 2 > (M.APART_REACH / 3) ^ 2
end
-- to: where the copy is put next.
local function setPhysics(key, a, on, to)
    local root = a.RootComponent
    if not (root and root:IsValid()) then return end
    if on then
        if physicsOff[key] then
            pcall(M.apartFromBoats, a, false, key)
            pcall(M.freePartsPhysics, a, true)
            pcall(function() root:SetSimulatePhysics(true) end)
            pcall(function() root:WakeAllRigidBodies() end)
            physicsOff[key] = nil
        end
        return
    end
    local addr = a:GetAddress()
    local t = now()
    if physicsOff[key] ~= addr then
        forgetApart(key)                    -- (a copy made anew knows nothing of it)
        pcall(M.apartFromBoats, a, true, key, to)
        local okS, sim = pcall(function() return root:IsSimulatingPhysics(FName("None")) end)
        if okS and sim then pcall(function() root:SetSimulatePhysics(false) end) end
        pcall(M.freePartsPhysics, a, false)
        physicsOff[key], physicsChecked[key] = addr, t
    elseif t - (physicsChecked[key] or 0) >= PHYSICS_RECHECK or to and M.apartFar(key, to) then
        -- Simulating again although this game follows the owner: the copy
        -- would fall away from where it is placed every frame.
        physicsChecked[key] = t
        local okS, sim = pcall(function() return root:IsSimulatingPhysics(FName("None")) end)
        if okS and sim then pcall(function() root:SetSimulatePhysics(false) end) end
        pcall(M.freePartsPhysics, a, false)
        pcall(M.apartFromBoats, a, true, key, to)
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
local wrap                   -- defined with lerp below

-- The gyrocopter's controls (user 2026-12-14): the driver tilted the rotor and
-- turned the wheel, the others saw them still. The game moves these parts from
-- the driver's input, which only the driver's game has; the copy got the hull's
-- pose only. The driver sends each part's relative rotation (field 12 of veh,
-- "p:y:r" per part, "-" for one it lacks), the copies put their parts there.
-- Header-declared fields of AVoyageVehicleGyroCopter, read only.
-- The rotor (user 2026-12-14, again): the others saw the hull tilt but not the
-- rotor disc, and the rotor turned wrongly. Which of the rotor's components
-- carries the disc tilt and which the spin the header does not say, so the
-- propeller meshes are sent too (appended: an older reader takes the first
-- four), and the spin is taken out of the 25 Hz samples (below, M.SPIN).
M.PARTS = { "TiltControlComp", "PropellerRotatorComp", "SteeringComp", "SteeringWheelComp", "PropellerMesh", "BackPropellerMesh" }
M.GYRO_CLASS = "/Script/Voyage.VoyageVehicleGyroCopter"
local gyroOf = {}            -- key -> true/false once looked at (cleared in M.reset)

-- A part's component per actor address, read once (a property read costs
-- 20-75 us from Lua; the copy's parts are set every frame). false: it has none.
-- Each is held (native.hold): the copy streamed out frees its parts, and an
-- address in use again by another actor finds its own parts, not freed ones.
local compsOf = {}           -- actor address -> { [i] = hold | false }
local function partComp(a, addr, i)
    local list = compsOf[addr]
    if not list then
        list = {}
        compsOf[addr] = list
    end
    local k = list[i]
    if k == false then return nil end
    local c = k and native.held(k)
    if c then return c end
    local ok, got = pcall(function() return a[M.PARTS[i]] end)
    c = ok and got and got:IsValid() and got or nil
    list[i] = c and native.hold(c) or false
    return c
end

-- The gyro's rotor blades (Propeller) are no attached part: a body of their
-- own with physics, held to the rotor head by a physics constraint only
-- (read live, 2026-12-18). The copy's hull follows the driver without physics,
-- set anew each frame, and the constraint does not drag the blades along: they
-- stayed on deck where the gyro took off while it flew away with the driver
-- (user 2026-12-18, "fixed once already"). While the copy follows the driver
-- the blades are placed with the hull too: their physics off, at the rotor
-- head (PropellerRotatorComp, the part they hang on), with the driver's turn.
M.ROTOR_HEAD = 2             -- index into M.PARTS the free part is placed at
local function isFree(a, addr, i)
    local list = compsOf[addr]
    local key = "free" .. i
    if list and list[key] ~= nil then return list[key] end
    local c = partComp(a, addr, i)
    local free = false
    if c and i ~= M.ROTOR_HEAD then
        local ok, pa = pcall(function() return c:GetAttachParent() end)
        free = ok and not (pa and pa:IsValid())
    end
    compsOf[addr][key] = free
    return free
end
M.isFree = isFree

-- Physics of the free parts: off while the copy follows its driver, on again
-- (and woken) once the copy is left to itself.
function M.freePartsPhysics(a, on)
    local addr = a:GetAddress()
    for i in ipairs(M.PARTS) do
        if isFree(a, addr, i) then
            local c = partComp(a, addr, i)
            if c then
                pcall(function() c:SetSimulatePhysics(on) end)
                if on then pcall(function() c:WakeAllRigidBodies() end) end
            end
        end
    end
end

-- Spin. A rotor turning faster than 180 degrees per 40 ms (4500 deg/s) is
-- aliased by 25 Hz samples, and the shortest-way interpolation of a part's
-- Euler angles turned it backwards or jerked it at the wrap. The driver's game
-- measures each spinning part's turn between two following frames (well under
-- 180 degrees there) and sends its axis and rate (field 13 of veh); the copies
-- turn the part themselves every frame by that rate, and take only the rest of
-- its rotation (the tilt, if that part carries it) from the samples
-- (swing-twist below). Indices into M.PARTS of the parts that may spin.
M.SPIN = { 2, 5, 6 }
-- Two reads more than this apart (a hitch) could hold a wrapped turn above
-- 3600 deg/s: the measurement waits for the next line's pair of frames.
M.SPIN_PAIR_MAX = 0.05

local RAD, HALF = math.pi / 180, math.pi / 360

-- FRotator -> FQuat and back, as the engine does (UnrealMath.cpp), degrees.
function M.quat(p, y, r)
    local sp, cp = math.sin(p * HALF), math.cos(p * HALF)
    local sy, cy = math.sin(y * HALF), math.cos(y * HALF)
    local sr, cr = math.sin(r * HALF), math.cos(r * HALF)
    return { cr * sp * sy - sr * cp * cy, -cr * sp * cy - sr * cp * sy, cr * cp * sy - sr * sp * cy, cr * cp * cy + sr * sp * sy }
end

local function norm180(a) return (a + 180) % 360 - 180 end

function M.rotOf(q)
    local x, y, z, w = q[1], q[2], q[3], q[4]
    local sing = z * x - w * y
    local yaw = math.atan(2 * (w * z + x * y), 1 - 2 * (y * y + z * z)) / RAD
    if sing < -0.4999995 then return -90, yaw, norm180(-yaw - 2 * math.atan(x, w) / RAD) end
    if sing > 0.4999995 then return 90, yaw, norm180(yaw - 2 * math.atan(x, w) / RAD) end
    return math.asin(2 * sing) / RAD, yaw, math.atan(-2 * (w * x + y * z), 1 - 2 * (x * x + y * y)) / RAD
end

-- a * b: b first, then a (FQuat's order).
local function qmul(a, b)
    return { a[4] * b[1] + a[1] * b[4] + a[2] * b[3] - a[3] * b[2],
        a[4] * b[2] - a[1] * b[3] + a[2] * b[4] + a[3] * b[1],
        a[4] * b[3] + a[1] * b[2] - a[2] * b[1] + a[3] * b[4],
        a[4] * b[4] - a[1] * b[1] - a[2] * b[2] - a[3] * b[3] }
end
local function qconj(q) return { -q[1], -q[2], -q[3], q[4] } end

-- The local turn from rotation 0 to rotation 1 (relative rotations, the part
-- turned in its own frame): unit axis and degrees, or nil when it did not turn.
function M.turnOf(r0, r1)
    local d = qmul(qconj(M.quat(r0[1], r0[2], r0[3])), M.quat(r1[1], r1[2], r1[3]))
    if d[4] < 0 then d = { -d[1], -d[2], -d[3], -d[4] } end
    local s = math.sqrt(d[1] * d[1] + d[2] * d[2] + d[3] * d[3])
    if s < 1e-7 then return nil end
    return { d[1] / s, d[2] / s, d[3] / s }, 2 * math.atan(s, d[4]) / RAD
end

-- q = swing * twist, twist about the unit axis n: the swing and the twist's angle.
function M.swingTwist(q, n)
    local dot = q[1] * n[1] + q[2] * n[2] + q[3] * n[3]
    local len = math.sqrt(dot * dot + q[4] * q[4])
    if len < 1e-9 then return q, 0 end
    local t = { n[1] * dot / len, n[2] * dot / len, n[3] * dot / len, q[4] / len }
    return qmul(q, qconj(t)), 2 * math.atan(dot, q[4]) / RAD
end

-- The axis a part spins about is fixed in its own frame; the driver's game
-- measures it anew from every pair of frames. Running down after the driver
-- got out (slow turns) the tilt's own changes were most of the measured turn:
-- the axis swung around, the copy took the spin for tilt and the rotor flailed
-- and hit the deck (user 2026-12-14, twice). The copy keeps the first axis
-- measured at a clear spin (snapped to the part's nearest own axis), and of
-- later measurements only the turn about it.
M.SPIN_LOCK_RATE = 360       -- deg/s: a turn this fast is the spin, not the tilt
M.SPIN_SNAP = 0.9            -- a measured axis this close to a part's own axis is that axis
function M.snapAxis(n)
    local best, bi = 0, 0
    for i = 1, 3 do
        if math.abs(n[i]) > best then best, bi = math.abs(n[i]), i end
    end
    if best < M.SPIN_SNAP then return { n[1], n[2], n[3] } end
    local out = { 0, 0, 0 }
    out[bi] = n[bi] < 0 and -1 or 1
    return out
end
-- locked: the axis kept so far (or nil); s: { nx, ny, nz, rate } measured.
-- Returns the axis to keep and the rate about it (nil, nil: no spin yet).
function M.lockSpin(locked, s)
    if not locked then
        if math.abs(s[4]) < M.SPIN_LOCK_RATE then return nil, nil end
        locked = M.snapAxis(s)
    end
    local dot = s[1] * locked[1] + s[2] * locked[2] + s[3] * locked[3]
    return locked, s[4] * dot
end

local function axisAngle(n, deg)
    local s = math.sin(deg * HALF)
    return { n[1] * s, n[2] * s, n[3] * s, math.cos(deg * HALF) }
end

local function nlerp(a, b, k)
    local sign = (a[1] * b[1] + a[2] * b[2] + a[3] * b[3] + a[4] * b[4]) < 0 and -1 or 1
    local q = { a[1] + (sign * b[1] - a[1]) * k, a[2] + (sign * b[2] - a[2]) * k, a[3] + (sign * b[3] - a[3]) * k, a[4] + (sign * b[4] - a[4]) * k }
    local l = math.sqrt(q[1] * q[1] + q[2] * q[2] + q[3] * q[3] + q[4] * q[4])
    return { q[1] / l, q[2] / l, q[3] / l, q[4] / l }
end

-- The pose of a spinning part: the swing between two samples, turned by phase
-- about the axis. p0/p1 are { p, y, r } samples, n the unit axis.
function M.spinPose(p0, p1, k, n, phase)
    local s0 = M.swingTwist(M.quat(p0[1], p0[2], p0[3]), n)
    local s1 = M.swingTwist(M.quat(p1[1], p1[2], p1[3]), n)
    return M.rotOf(qmul(nlerp(s0, s1, k), axisAngle(n, phase)))
end

-- The driver's own measurement: rotations read at the frame after a line was
-- sent and at the frame after that (M.frame), the result sent with the next line.
local probe                  -- { key, t, rots } between the two frames, or { key } waiting for the first
local spinBy = {}            -- key -> { [j] = { nx, ny, nz, rate } } by M.SPIN index, last measured

local function spinText(key)
    if not gyroOf[key] then return "" end
    local list, out = spinBy[key] or {}, {}
    for j = 1, #M.SPIN do
        local s = list[j]
        out[j] = s and string.format("%.3f:%.3f:%.3f:%.1f", s[1], s[2], s[3], s[4]) or "-"
    end
    return table.concat(out, ",")
end

-- "nx:ny:nz:rate,-,..." -> { [j] = { nx, ny, nz, rate } }, or nil for an empty field.
function M.parseSpin(txt)
    if not txt or txt == "" then return nil end
    local out, j = {}, 0
    for part in (txt .. ","):gmatch("([^,]*),") do
        j = j + 1
        local x, y, z, r = part:match("^(-?[%d.]+):(-?[%d.]+):(-?[%d.]+):(-?[%d.]+)$")
        if x then
            x, y, z = tonumber(x), tonumber(y), tonumber(z)
            local l = math.sqrt(x * x + y * y + z * z)
            if l > 1e-6 then out[j] = { x / l, y / l, z / l, tonumber(r) } end
        end
    end
    return out
end

local function readSpinRots(a)
    local addr, rots = a:GetAddress(), {}
    for j, i in ipairs(M.SPIN) do
        local c = partComp(a, addr, i)
        if c then
            local ok, r = pcall(function() return c.RelativeRotation end)
            if ok and r then rots[j] = { RotP(r), r.Yaw, r.Roll } end
        end
    end
    return rots
end

-- Sender, every frame: the two reads of a probe (nothing when none is due).
local function measureSpin(a, t)
    if not probe.t then
        probe.t, probe.rots = t, readSpinRots(a)
        return
    end
    local dt = t - probe.t
    if dt <= 0 then return end
    local p = probe
    probe = nil
    if dt > M.SPIN_PAIR_MAX then return end
    local rots = readSpinRots(a)
    local list = spinBy[p.key]
    if not list then list = {} spinBy[p.key] = list end
    for j in ipairs(M.SPIN) do
        local r0, r1 = p.rots[j], rots[j]
        if r0 and r1 then
            local n, deg = M.turnOf(r0, r1)
            local last = list[j]
            -- Standing still: the axis stays, the rate is 0 (the copy's phase holds).
            if n then list[j] = { n[1], n[2], n[3], deg / dt }
            elseif last then list[j] = { last[1], last[2], last[3], 0 } end
        end
    end
end

-- Field 14 of veh carried the driver's rotor state (PropellerVelocity,
-- CommandedTilt), written into the copy for its own Tick. Both are the
-- gyro's flight inputs, not its pose (user 2026-12-14): the copy tilted its
-- rotor on top of the sent part poses, far more than the game does, and after
-- the driver got out the game that took the gyro over flew it with the
-- inputs left in it, hitting boat and gyro. The parts' poses (field 12) and
-- the spin (field 13) show the rotor; field 14 stays on the wire, empty.
function M.parseState(txt)
    if not txt or txt == "" then return nil end
    local v, p, y, r = txt:match("^(-?[%d.]+):(-?[%d.]+):(-?[%d.]+):(-?[%d.]+)$")
    if not v then return nil end
    return { tonumber(v), tonumber(p), tonumber(y), tonumber(r) }
end

local function partsText(key, a)
    if gyroOf[key] == nil then gyroOf[key] = isA(a, M.GYRO_CLASS) end
    if not gyroOf[key] then return "" end
    local addr = a:GetAddress()
    local out = {}
    for i in ipairs(M.PARTS) do
        local ok, txt = pcall(function()
            local c = partComp(a, addr, i)
            local r = c and c.RelativeRotation
            return r and string.format("%.1f:%.1f:%.1f", RotP(r), r.Yaw, r.Roll) or "-"
        end)
        out[i] = ok and txt or "-"
    end
    return table.concat(out, ",")
end

-- The seated pose (user 2026-12-14): the others saw a player sit in the gyro
-- otherwise than the driver did. The puppet plays one seated idle (the jet ski's)
-- in every vehicle; the game links the vehicle's own anim class into the
-- driver's mesh (AVoyageVehiclePawn::PossessedVehicleAnimationBlueprint). Read
-- only, logged once per drive, so the next evening's log names what the puppet
-- should show.
function M.logSeatPose(key)
    pcall(function()
        local a = actorOf(key)
        if not a then return end
        local abp = a.PossessedVehicleAnimationBlueprint
        local cls = a:GetClass():GetFName():ToString()
        -- (The own pawn is the vehicle now: its Mesh has no GetAnimInstance,
        -- the call failed every drive, 2026-12-14.)
        log("vehicle %s (%s): seat anim class %s", key, cls,
            abp and abp:IsValid() and abp:GetFullName() or "none")
    end)
end

-- "p:y:r,-,..." -> { [i] = { p, y, r } } (nil where "-"), or nil for an empty field.
function M.parseParts(txt)
    if not txt or txt == "" then return nil end
    local out, i = {}, 0
    for part in (txt .. ","):gmatch("([^,]*),") do
        i = i + 1
        local p, y, r = part:match("^(-?[%d.]+):(-?[%d.]+):(-?[%d.]+)$")
        if p then out[i] = { tonumber(p), tonumber(y), tonumber(r) } end
    end
    return out
end

-- The copy's own Tick poses these parts too (from its idle state): set only
-- on a change, a part the game had put back stayed there, and the driver's
-- tilt was not seen. So every frame while a line is followed, through the DLL
-- (0.25 us); from Lua (20-75 us a call, docs/native-plan.md) still only on a
-- change of more than 0.05 degrees (per copy, by address).
local partsSet = {}          -- copy address -> { [i] = { p, y, r } } last set from Lua
local spinOf = {}            -- copy address -> { [i] = { phase, at } } of its spinning parts
local spinIndex = {}         -- M.PARTS index -> M.SPIN index
local tiltCheckAt = {}       -- copy address -> when its tilt part was last checked (debug)
for j, i in ipairs(M.SPIN) do spinIndex[i] = j end

local function setPart(a, addr, i, p, y, r)
    local c = partComp(a, addr, i)
    if not c then return end
    if isFree(a, addr, i) then
        -- Not attached: its relative rotation is the world one, the driver's
        -- too; its place is the rotor head's.
        local head = partComp(a, addr, M.ROTOR_HEAD)
        local okL, l = pcall(function() return head:K2_GetComponentLocation() end)
        if not (okL and l) then return end
        if native.set(c, "world", l.X, l.Y, l.Z, p, y, r, true) ~= false then return end
        pcall(function() c:K2_SetWorldLocationAndRotation(l, Rot(p, y, r), false, {}, true) end)
        return
    end
    -- Set from Lua only when the DLL does not take it (false); nil: gone.
    if native.set(c, "relativeRotation", 0, 0, 0, p, y, r, true) ~= false then return end
    local last = partsSet[addr]
    if not last then last = {} partsSet[addr] = last end
    local l = last[i]
    if l and math.abs(l[1] - p) < 0.05 and math.abs(l[2] - y) < 0.05 and math.abs(l[3] - r) < 0.05 then return end
    last[i] = { p, y, r }
    pcall(function() c:K2_SetRelativeRotation(Rot(p, y, r), false, {}, true) end)
end

-- c0/c1: the parts of the two samples around the shown moment, k between them;
-- s1: the newer sample's spins (or nil), t: this frame's time.
local function placeParts(a, c0, c1, k, s1, t)
    local addr = a:GetAddress()
    for i in ipairs(M.PARTS) do
        local b = c1[i]
        if b then
            local f = c0 and c0[i] or b
            local j = spinIndex[i]
            local s = j and s1 and s1[j]
            local spins = s and spinOf[addr]
            if s and not spins then spins = {} spinOf[addr] = spins end
            local n, rate
            if s then n, rate = M.lockSpin(spins[i] and spins[i].axis, s) end
            if n then
                local sp = spins[i]
                if not sp then
                    -- Starts where the sample has it: no jump when the spin begins.
                    local _, tw = M.swingTwist(M.quat(b[1], b[2], b[3]), n)
                    sp = { phase = tw, at = t, axis = n }
                    spins[i] = sp
                end
                sp.phase = (sp.phase + rate * math.max(t - sp.at, 0)) % 360
                sp.at = t
                local ok, p, y, r = pcall(M.spinPose, f, b, k, n, sp.phase)
                if ok then setPart(a, addr, i, p, y, r) end
            else
                setPart(a, addr, i, f[1] + wrap(b[1] - f[1]) * k, f[2] + wrap(b[2] - f[2]) * k, f[3] + wrap(b[3] - f[3]) * k)
            end
        end
    end
    -- Debug, every 2 s: does the rotor tilt part keep what was set, or does
    -- the copy's own Tick move it on (the tilt seen too strong, 2026-12-14)?
    local b = c1[1]
    if b and log.debugOn and t - (tiltCheckAt[addr] or -100) >= 2 then
        tiltCheckAt[addr] = t
        pcall(function()
            local r = partComp(a, addr, 1).RelativeRotation
            local d = math.max(math.abs(wrap(RotP(r) - b[1])), math.abs(wrap(r.Yaw - b[2])), math.abs(wrap(r.Roll - b[3])))
            if d > 1 then
                log.debug("vehicle: rotor tilt part at %.1f %.1f %.1f, the driver's %.1f %.1f %.1f (moved on here)",
                    RotP(r), r.Yaw, r.Roll, b[1], b[2], b[3])
            end
        end)
    end
end

-- The forklift's fork (user 2026-12-15): how high it is and how it is tilted were
-- in the driver's game only. Every forklift's own Tick puts mast, carriage and fork
-- where ForkOffset and ForkTiltOffset say, also one nobody sits in (game file,
-- 5d42370): the driver sends the two (field 15 of veh, "offset:tilt"; field 10 of
-- vrest), the copies set them with the game's setters.
local forkOf = {}            -- key -> true/false once looked at
local forkSet = {}           -- copy address -> { offset, tilt, at } last set
M.FORK_STEP = 0.05
-- Set again this often while followed, whatever moved the copy's fork meanwhile (its lever).
M.FORK_AGAIN = 0.5

local function isFork(key, a)
    if forkOf[key] == nil then forkOf[key] = isA(a, require("forkload").CLASS) end
    return forkOf[key]
end

local function forkText(key, a)
    if not isFork(key, a) then return "" end
    local ok, txt = pcall(function() return string.format("%.1f:%.2f", a.ForkOffset, a.ForkTiltOffset) end)
    return ok and txt or ""
end

function M.parseFork(txt)
    local o, t = (txt or ""):match("^(-?[%d.]+):(-?[%d.]+)$")
    o, t = tonumber(o), tonumber(t)
    return o and t and { o, t } or nil
end

local function setFork(a, o, tilt, t)
    local addr = a:GetAddress()
    local s = forkSet[addr]
    if s and math.abs(s[1] - o) < M.FORK_STEP and math.abs(s[2] - tilt) < M.FORK_STEP and t - s.at < M.FORK_AGAIN then return end
    if not s then s = {} forkSet[addr] = s end
    s[1], s[2], s.at = o, tilt, t
    a:SetForkOffset(o)
    a:SetForkTiltOffset(tilt)
end

-- Engine sound and light of jet ski, gyro and forklift (ridden.lua): field 16 of veh.
local ridden = require("ridden")
local kinds = {}             -- key -> its kind there, false for none, once looked at

local function kindOf(key, a)
    if kinds[key] == nil then kinds[key] = ridden.kindOf(a, isA) end
    return kinds[key]
end

local function stateText(key, a, t)
    local kind = kindOf(key, a)
    if not kind then return "" end
    local ok, txt = pcall(ridden.text, kind, key, a, t)
    if ok then return txt end
    require("faults").fold("ridden-text", "vehicle state error", txt)
    return ""
end

-- Where it is on the boat it stands on or is above (field 17 of veh: "boat:x:y:z:pitch:yaw:roll", empty
-- off every boat), beside its place in the world. The others see that boat a moment later than the driver
-- does, and each at another place of its way: by the world alone a gyro on the pad of a boat under way stood
-- half a metre off for one player and a whole one for another, and one coming in to land slid beside it
-- (2 m/s). They set it on their own copy of the boat; onto it and off it the
-- difference is made up in BOAT_EASE.
M.BOAT_EASE = 0.4            -- s
function M.boatText(fl, fr, fb)
    if not (fl and fr and fb and fb ~= "") then return "" end
    return string.format("%s:%.1f:%.1f:%.1f:%.1f:%.1f:%.1f", fb, fl.X, fl.Y, fl.Z, fr[1], fr[2], fr[3])
end
function M.parseBoat(txt)
    local b, x, y, z, p, w, r = (txt or ""):match("^([^:]+):(-?[%d.]+):(-?[%d.]+):(-?[%d.]+):(-?[%d.]+):(-?[%d.]+):(-?[%d.]+)$")
    x, y, z, p, w, r = tonumber(x), tonumber(y), tonumber(z), tonumber(p), tonumber(w), tonumber(r)
    return x and y and z and p and w and r and { b = b, l = { X = x, Y = y, Z = z }, r = { p, w, r } } or nil
end

-- A vehicle nobody sits in rests when it stands still on what it stands on: a
-- boat under way carries it through the world all the time. Its place is
-- measured in the frame of the boat it stands on (restPose: one trace, so
-- asked once in FRAME_CHECK s and when it comes to rest; in between the boat
-- found last is used, one transform a line), in the world when it is on none.
local FRAME_CHECK = 1
local restPose, restFields, inBoat      -- defined with the resting place, below

-- fl, fr, fb, fat: the pose in the frame, the boat's key ("" the world) and
-- when the boat was last looked for.
local function framePose(a, l, r, s, t)
    local wl, wr = { X = l.X, Y = l.Y, Z = l.Z }, { RotP(r), r.Yaw, r.Roll }
    if s and s.fb ~= nil and t - s.fat < FRAME_CHECK then
        if s.fb == "" then return wl, wr, "", s.fat end
        local ok, fl, fr = pcall(inBoat, s.fb, wl, wr)
        if ok and fl then return fl, fr, s.fb, s.fat end
    end
    local fl, fr, fb = restPose(a)
    return fl, fr, fb, t
end

local function send(key, a)
    local l, r = a:K2_GetActorLocation(), a:K2_GetActorRotation()
    local t = now()
    local s = sent[key]
    if s and t - s.t < SEND_EVERY then return end
    local drv = driving == key and "1" or "0"
    local fl, fr, fb, fat
    -- One that is carried here (ride) stands on that boat exactly where it is set, and rests. Measured
    -- against a boat under way it never did, the two are not set in the same moment: its lines went on
    -- for ever, and the game that moves the boat was never given it.
    local rd = drv == "0" and M.ride.on[key]
    if rd then fl, fr, fb, fat = rd.l, rd.r, rd.b, t else fl, fr, fb, fat = framePose(a, l, r, s, t) end
    local still = 0
    if s then
        local d
        if fl and s.fl and s.fb == fb then
            d = math.sqrt((fl.X - s.fl.X) ^ 2 + (fl.Y - s.fl.Y) ^ 2 + (fl.Z - s.fl.Z) ^ 2)
        elseif fl and s.fl then
            d = math.huge                   -- onto a boat or off it: that is moving
        else
            d = math.sqrt((l.X - s.l.X) ^ 2 + (l.Y - s.l.Y) ^ 2 + (l.Z - s.l.Z) ^ 2)
        end
        if d / math.max(t - s.t, 0.001) < REST_SPEED then still = s.still + (t - s.t) end
    end
    -- (Or its driver, who had sat still in it, has just got out: nothing said that it rests then.)
    local rests = drv == "0" and still >= REST_SECONDS and (not s or s.still < REST_SECONDS or s.drv ~= "0")
    -- Where it rests, asked anew: the boat may be another than a second ago.
    if rests and not rd then fl, fr, fb, fat = framePose(a, l, r, nil, t) end
    sent[key] = { t = t, l = { X = l.X, Y = l.Y, Z = l.Z }, still = still, drv = drv, fl = fl, fr = fr, fb = fb, fat = fat }
    M.lines = M.lines + 1
    -- veh goes unreliable, and the copies have no physics of their own: the
    -- line after which nothing more is sent (the vehicle has come to rest,
    -- M.tick) and the first one after the driver got out go reliably, or a
    -- lost or congested end left a copy frozen in an in-between pose.
    local ends = (still >= REST_SECONDS and (not s or s.still < REST_SECONDS)) or (s and s.drv == "1" and drv == "0")
    local fn = ends and net.sendSure or net.send
    local parts = partsText(key, a)
    local spin, state = "", ""
    if parts ~= "" then
        -- Also after the driver got out: the rotor runs down while the lines go on.
        spin = spinText(key)
        -- The next turn is measured over the frames after this line (one
        -- vehicle at a time: the spins kept are that vehicle's).
        if not probe then probe = { key = key } end
    end
    fn("veh", key, f1(l.X), f1(l.Y), f1(l.Z), f1(RotP(r)), f1(r.Yaw), f1(r.Roll), drv,
        string.format("%.3f", t), parts, spin, state, forkText(key, a), stateText(key, a, t), M.boatText(fl, fr, fb))
    -- At rest with nobody in it: said to everyone with where it stands on its
    -- boat (vrest, from the owner). The copies, without physics while they
    -- follow these lines, get theirs back there (applyRest) and stand on
    -- their own game's boat from then on, as a vehicle nobody has driven does.
    if rests then
        net.sendSure("vrest", restFields(key, fl, fr, forkText(key, a), fb))
        log.debug("vehicle %s: at rest%s, said to everyone", key, fb ~= "" and (" on boat " .. fb) or "")
        if rd then M.ride.give(key, rd.b) end
    end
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
            -- The host speaks for one nobody owns (damaged lying about, user
            -- 2026-12-14: broken in one game only, never driven since).
            local mine = owner[key] == "me" or (owner[key] == nil and net.isHost())
            if last and math.abs(d - last) >= DUR_STEP and not echo and mine then
                durSet[key] = nil
                net.send("vdur", key, f1(d))
            end
        end
    end
end

-- False when the vehicle is not here (yet): the caller keeps the value.
local function setDurability(key, want)
    if not want then return true end
    local a = actorOf(key)
    local m = a and moduleOf(a)
    if not m then return false end
    local cur = m:GetDurability()
    if cur > want + DUR_STEP then
        StaticFindObject("/Script/Engine.Default__GameplayStatics"):ApplyDamage(a, cur - want, nil, nil, nil)
        cur = m:GetDurability()
    end
    if cur < want - DUR_STEP then m:Repair(want - cur) end
    durSet[key] = want
    durSeen[key] = m:GetDurability()
    log.debug("vehicle %s: condition %.1f from the other, here now %.1f", key, want, durSeen[key])
    return true
end

-- Where a vehicle rests and its condition, host's word (user 2026-12-14): a
-- parked gyro stood elsewhere in the host's game until a guest sat in it, and
-- a guest who joined again found it broken while it was whole at the host. A
-- vehicle nobody drives sent nothing, so a joining game kept its save's
-- place and condition, and one moved by the world alone (pushed, carried, a
-- wave) moved in each game on its own.
--   * The host answers a guest's "ready" with every vehicle's place (vrest,
--     unless someone drives it: that one comes in veh lines) and condition
--     (vdur), to that guest.
--   * The host watches the vehicles nobody owns; one that came to rest
--     (REST_SPEED for REST_SECONDS, as the owner's end line) somewhere else
--     than last told goes to everyone.
--   * A guest puts its copy there unless it is moving it itself, someone sits
--     in it, or the owner's lines are still coming (the owner's end line then
--     says where it rests, to the host as well).
-- What arrives before the vehicle is known here (the world still loading) is
-- kept until it is, a newer value replacing it.
M.REST_CHECK = 1             -- s between the host's looks at the vehicles nobody owns
-- A resting body's own jitter is well under this, and a wire value is a tenth:
-- closer than this a copy is where the host has it.
M.REST_NEAR_CM, M.REST_NEAR_DEG = 10, 2
local restWatch = {}         -- host: key -> { l, still, at, told = { l, r } }
local restAt = -100
local joiners = {}           -- host: slot -> true, guests that said "ready"
local pendRest, pendDur = {}, {}

local function poseOf(a)
    local l, r = a:K2_GetActorLocation(), a:K2_GetActorRotation()
    return { X = l.X, Y = l.Y, Z = l.Z }, { RotP(r), r.Yaw, r.Roll }
end

local function near(l0, r0, l1, r1)
    local d = math.sqrt((l0.X - l1.X) ^ 2 + (l0.Y - l1.Y) ^ 2 + (l0.Z - l1.Z) ^ 2)
    if d > M.REST_NEAR_CM then return false end
    for i = 1, 3 do
        if math.abs(wrap(r0[i] - r1[i])) > M.REST_NEAR_DEG then return false end
    end
    return true
end

-- The fields of a vrest after its kind. bkey: the boat whose frame l and r are
-- in, "" for the world.
restFields = function(key, l, r, fork, bkey)
    return key, f1(l.X), f1(l.Y), f1(l.Z), f1(r[1]), f1(r[2]), f1(r[3]), fork, bkey or ""
end

local function propsMod()
    if props == nil then
        local ok, p = pcall(require, "props")
        props = ok and p or false
    end
    return props
end

-- A vehicle's resting place for the others: in the frame of the boat it stands
-- on, else in the world. A joiner got the gyro's world place while the host was
-- sailing; its own boat was still elsewhere, and the gyro landed 175 m off,
-- beside the boat (user 2026-12-18, report 031210).
restPose = function(a)
    local l, r = poseOf(a)
    local props = propsMod()
    if not (props and props.boatFrameAt) then return l, r, "" end
    local ok, bl, br, bkey = pcall(function()
        local key, tf = props.boatFrameAt(l, a)
        if not (key and tf) then return nil end
        local kml = props.kml()
        local rl = kml:InverseTransformLocation(tf, l)
        local rr = kml:InverseTransformRotation(tf, Rot(r[1], r[2], r[3]))
        return { X = rl.X, Y = rl.Y, Z = rl.Z }, { RotP(rr), rr.Yaw, rr.Roll }, key
    end)
    if ok and bkey then return bl, br, bkey end
    return l, r, ""
end

-- A world pose in the frame of the boat with this key, as restPose gives it
-- for the boat it finds; nil when that boat is not here.
inBoat = function(bkey, l, r)
    local b = boat.find(bkey)
    local pm = propsMod()
    local kml = pm and pm.kml and pm.kml()
    if not (b and b:IsValid() and kml) then return nil end
    local tf = b:GetTransform()
    local rl = kml:InverseTransformLocation(tf, l)
    local rr = kml:InverseTransformRotation(tf, Rot(r[1], r[2], r[3]))
    return { X = rl.X, Y = rl.Y, Z = rl.Z }, { RotP(rr), rr.Yaw, rr.Roll }
end

local function someoneDrives(key, t)
    if key == driving then return true end
    local d = peerDrives[key]
    return d ~= nil and t - d.at < SEAT_TIMEOUT
end

-- Riding (user 2026-12-20, report 20261220-215559, both games on 0.3.37: "the
-- gyro slides on the ship, the anchors hold it", and the guest slid about on
-- the deck himself while the host sailed, which he had not before).
-- A boat another game moves is placed here every frame (boat.lua). A vehicle
-- standing on it with its own physics is not carried by that: it slides and
-- tips, as crates there bounce metres (props.lua, ownsBoat). Until 0.3.36 the
-- guest's gyro went through the hull and stayed where the voyage began; with
-- 0.3.37 its anchor lines stay in (power.lua), so it was dragged over the
-- deck on them instead, a body with physics tied to a hull that is set from
-- outside every frame.
-- A vehicle nobody sits in that stands on a boat another game moves has no
-- physics here and is set to its place on that boat every frame the boat
-- moved (boat.poseNow's stamp, as crates and puppets). Its place there is
-- what its owner or the host said (vrest, in the boat's frame), else where
-- this game's copy stands once it no longer falls or rises against the boat.
-- In the game that moves the boat it keeps its physics: without them the
-- barge pulled on a thing that could not move and stood (see "Towed" below).
-- Not ended here: a vehicle nobody owns on a boat a guest moves runs its
-- physics in that guest's game, and where it slides to there is not told.
M.RIDE_CHECK = 1             -- s between the looks
local ride = { on = {}, cand = {}, at = -100 }   -- on: key -> { b = boat key, l, r (in its frame), stamp }

M.ride = ride
function ride.followed(bkey)
    return bkey ~= nil and bkey ~= "" and boat ~= nil and boat.peerControls ~= nil and boat.poseNow ~= nil
        and boat.peerControls(bkey) == true
end

function ride.start(key, bkey, l, r, why)
    local rd = ride.on[key]
    if not rd or rd.b ~= bkey then
        log.debug("vehicle %s: rides on boat %s, which another game moves (%s)", key, bkey, why)
    end
    ride.on[key], ride.cand[key] = { b = bkey, l = l, r = r }, nil
end

-- physics: given back here (not when its driver's lines place it from now on).
function ride.stop(key, why, physics)
    ride.cand[key] = nil
    if not ride.on[key] then return end
    ride.on[key] = nil
    if physics then
        local a = actorOf(key)
        if a then setPhysics(key, a, true) end
    end
    log.debug("vehicle %s: rides no longer (%s)", key, why)
end

-- Whoever moves a boat has the vehicles parked on it. Only that game has their physics there (the
-- others let them ride), yet they stayed with whoever had driven them last: a guest parked the gyro
-- on the host's deck, laid a line from it and was pulled with it at the host at once, while in his
-- own game, whose word counted, it stood still for five seconds and then jumped 2 m to where it had
-- come to rest. So this game takes it as it is parked, without a word: it is where its driver said,
-- and is looked at from now on (sendOwned). The others follow this game's lines (accepts).
function ride.take(key, a, bkey, fl, fr)
    if not (boat and boat.controller and bkey and bkey ~= "" and boat.controller(bkey) == net.me) then return end
    if owner[key] ~= "me" then log.debug("vehicle %s: parked on boat %s, which this game moves: mine now", key, bkey) end
    local l = a:K2_GetActorLocation()
    owner[key], remote[key], peerDrives[key], restWatch[key] = "me", nil, nil, nil
    sent[key] = { t = now(), l = { X = l.X, Y = l.Y, Z = l.Z }, still = REST_SECONDS, drv = "0", fl = fl, fr = fr, fb = bkey, fat = now() }
end
-- And the other side of it: this game has said where it rests and lets it ride, so it is the
-- mover's. Both keeping it, the two stood a little apart for good after the helm had changed hands.
function ride.give(key, bkey)
    local to = boat and boat.controller and boat.controller(bkey)
    if to and to ~= net.me and actorOf(key) then owner[key], sent[key], remote[key] = to, nil, nil end
end

-- All that is known of a vehicle goes along to its other name (scan). A guest built a gyro on the
-- sailing boat; a third player's game found it standing there and carried it along with the boat,
-- under the name it had for a moment. Under the right one nobody did, and its physics were off: it
-- hung in the air over the sea where it had been built.
function M.renamed(old, key)
    for _, t in ipairs({ owner, sent, remote, physicsOff, physicsChecked, peerDrives, taken, gyroOf, spinBy, forkOf, kinds,
        durSeen, durSet, restWatch, pendRest, pendDur, ride.on, ride.cand, handles, apartOf, M.apartAt }) do
        if t[key] == nil then t[key] = t[old] end
        t[old] = nil
    end
    if driving == old then driving = key end
    log.debug("vehicle %s: is called %s from now on", old, key)
end

-- Every frame, after the boats were placed (M.frame).
function ride.frame()
    local kml
    for key, rd in pairs(ride.on) do
        local b, tf, _, stamp = boat.poseNow(rd.b)
        if b and stamp ~= rd.stamp then
            local a = actorOf(key)
            if a then
                if kml == nil then
                    local pm = propsMod()
                    kml = pm and pm.kml and pm.kml() or false
                end
                if kml then
                    local wl = kml:TransformLocation(tf, rd.l)
                    setPhysics(key, a, false, wl)
                    local wr = kml:TransformRotation(tf, Rot(rd.r[1], rd.r[2], rd.r[3]))
                    boat.moveActor(a, wl, Rot(RotP(wr), wr.Yaw, wr.Roll))
                    rd.stamp = stamp
                end
            end
        end
    end
end

-- Once every RIDE_CHECK: who rides no longer, and who stands on a boat
-- another game moves without anyone having said so (a vehicle from the save
-- after a join, this player's own after getting out, the boat's wheel taken
-- by another). The copy's own place is taken once it has not fallen or risen
-- against the boat for one look: left in the air above the deck, it lands first.
function ride.watch(t)
    if t - ride.at < M.RIDE_CHECK then return end
    ride.at = t
    if not (boat and boat.peerControls and boat.poseNow) then return end
    for key, rd in pairs(ride.on) do
        if someoneDrives(key, t) then
            ride.stop(key, "someone drives it", key == driving)
        elseif not boat.peerControls(rd.b) then
            ride.stop(key, "this game moves the boat now", true)
            local a = actorOf(key)
            if a then ride.take(key, a, rd.b, rd.l, rd.r) end
        end
    end
    -- What was this game's on a boat that has another mover now rides from where it was said to rest.
    for key, who in pairs(owner) do
        local s = who == "me" and not ride.on[key] and not someoneDrives(key, t) and sent[key]
        if s and s.drv == "0" and s.fl and s.still >= REST_SECONDS and ride.followed(s.fb) then
            ride.start(key, s.fb, s.fl, s.fr, "the boat has another mover")
            ride.give(key, s.fb)
        end
    end
    for key in pairs(vehicles) do
        local rem = remote[key]
        local a = not ride.on[key] and not someoneDrives(key, t) and not (rem and rem.heard and t - rem.heard < REST_SECONDS) and actorOf(key)
        local fl, fr, fb
        if a then fl, fr, fb = restPose(a) end
        local c = ride.cand[key]
        if not (fb and ride.followed(fb)) then
            ride.cand[key] = nil
        elseif c and c.b == fb and math.abs(fl.Z - c.z) <= REST_SPEED * (t - c.at) then
            ride.start(key, fb, fl, fr, "found standing on it")
        else
            ride.cand[key] = { b = fb, z = fl.Z, at = t }
        end
    end
end

local function answerJoiners(t)
    for slot in pairs(joiners) do
        joiners[slot] = nil
        local n = 0
        for key in pairs(vehicles) do
            local a = actorOf(key)
            if a then
                if not someoneDrives(key, t) then
                    local l, r, bkey = restPose(a)
                    net.sendTo(slot, "vrest", restFields(key, l, r, forkText(key, a), bkey))
                    n = n + 1
                end
                local m = moduleOf(a)
                if m then net.sendTo(slot, "vdur", key, f1(m:GetDurability())) end
            end
        end
        log("vehicles: place of %d and condition sent to player %d", n, slot)
    end
end

-- As seen from the boat it stands on: against the sea nothing on a moving boat is ever at rest. A
-- gyro a guest had built under way slid 8 m over the host's deck and stood four metres from there
-- for the guest, and nobody said a word. And where one nobody has driven rests is said again now
-- and then: whatever left a copy elsewhere, it is not for the rest of the evening.
M.REST_AGAIN, M.REST_NEW = 20, 5
local function watchRest(t)
    if t - restAt < M.REST_CHECK then return end
    restAt = t
    M.restSince = M.restSince or t          -- when this world's vehicles were first looked at
    for key in pairs(vehicles) do
        local a = owner[key] == nil and not someoneDrives(key, t) and actorOf(key)
        if a then
            local l, r, b = restPose(a)
            local w = restWatch[key]
            if not w then
                -- The first look: what the guests have from the save or the last line; told only
                -- once it has moved here. One that comes later may be new, and stand elsewhere for
                -- its builder: told in a moment.
                restWatch[key] = { l = l, b = b, still = REST_SECONDS, at = t, told = { l = l, r = r, b = b },
                    again = t - M.restSince < M.REST_NEW and t or t - M.REST_AGAIN + M.REST_NEW }
            else
                local d = math.sqrt((l.X - w.l.X) ^ 2 + (l.Y - w.l.Y) ^ 2 + (l.Z - w.l.Z) ^ 2)
                if b == w.b and d / math.max(t - w.at, 0.001) < REST_SPEED then w.still = w.still + (t - w.at) else w.still = 0 end
                w.l, w.b, w.at = l, b, t
                local news = b ~= w.told.b or not near(l, r, w.told.l, w.told.r)
                if w.still >= REST_SECONDS and (news or t - w.again >= M.REST_AGAIN) then
                    w.told, w.again = { l = l, r = r, b = b }, t
                    net.send("vrest", restFields(key, l, r, forkText(key, a), b))
                    if news then log.debug("vehicle %s: came to rest without an owner, place sent", key) end
                end
            end
        else
            restWatch[key] = nil
        end
    end
end

-- Guest: true when done with (placed, or not to be placed), false to keep it.
-- d.rests: the slot of the owner who says its vehicle rests there (send). Its
-- copy here gets its physics back: with them off it stood where the last line
-- had put it, in the world, while the boat under it moved. The host parked
-- the gyro on the barge; at the guest it sank into the deck as the barge
-- rocked and knocked the crates off the ceiling below, and when the barge
-- sailed it went through the hull and stayed where the voyage had begun (user
-- 2026-12-20, reports 20261220-210942 and -211117). The owner stays the
-- owner: when it moves there again, its lines come and are followed.
local function applyRest(key, d)
    local t = now()
    if someoneDrives(key, t) then return true end
    if owner[key] == "me" and sent[key] and sent[key].still < REST_SECONDS then return true end
    -- Another has taken it since: its word counts now.
    if d.rests and owner[key] ~= d.rests then return true end
    local rem = remote[key]
    if not d.rests and rem and rem.heard and t - rem.heard < REST_SECONDS then return true end
    local a = actorOf(key)
    if not a then return false end
    if d.f and isFork(key, a) then pcall(setFork, a, d.f[1], d.f[2], t) end
    -- As said, in that boat's frame: for riding on it (ride, above).
    local fb, fl, fr = d.b, d.l, d.r
    -- In the boat's frame: put on this game's copy of that boat, wherever it is.
    if d.b then
        local b = boat.find(d.b)
        if not (b and b:IsValid()) then return false end
        local pm = propsMod()
        local kml = pm and pm.kml and pm.kml()
        if not kml then return false end
        local tf = b:GetTransform()
        local wl = kml:TransformLocation(tf, d.l)
        local wr = kml:TransformRotation(tf, Rot(d.r[1], d.r[2], d.r[3]))
        d = { l = { X = wl.X, Y = wl.Y, Z = wl.Z }, r = { RotP(wr), wr.Yaw, wr.Roll }, f = d.f, rests = d.rests }
    end
    local l, r = poseOf(a)
    local there = near(l, r, d.l, d.r)
    if not there then
        local okM, errM = pcall(boat.moveActor, a, d.l, Rot(d.r[1], d.r[2], d.r[3]))
        log.debug("vehicle %s: placed where %s has it at rest (%.0f cm off): %s", key, d.rests and ("player " .. d.rests) or "the host",
            math.sqrt((l.X - d.l.X) ^ 2 + (l.Y - d.l.Y) ^ 2 + (l.Z - d.l.Z) ^ 2), okM and "ok" or tostring(errM))
    end
    -- The samples it followed would put it back (M.frame rechecks): an old
    -- buffer of a former owner, or the owner's own up to its rest.
    local rides = ride.followed(fb)
    -- (The host's word once more, and it rides there already: left as it is, or it would twitch.)
    local rd = ride.on[key]
    if rides and not d.rests and rd and rd.b == fb and near(rd.l, rd.r, fl, fr) then return true end
    if d.rests or rides or not there then remote[key] = nil end
    if rides then
        -- On a boat another game moves: no physics here, carried with the boat.
        ride.start(key, fb, fl, fr, d.rests and ("player " .. d.rests .. " says where") or "the host says where")
        setPhysics(key, a, false)
    else
        ride.stop(key, "it rests elsewhere", true)
        if d.rests then
            setPhysics(key, a, true)
            log.debug("vehicle %s: rests at player %d, its physics run here again", key, d.rests)
            ride.take(key, a, fb, fl, fr)
        end
    end
    return true
end

local function applyPending()
    for key, d in pairs(pendRest) do
        if vehicles[key] then
            local ok, done = pcall(applyRest, key, d)
            if not ok or done then pendRest[key] = nil end
        end
    end
    for key, want in pairs(pendDur) do
        if vehicles[key] then
            local ok, done = pcall(setDurability, key, want)
            if not ok or done then pendDur[key] = nil end
        end
    end
end

wrap = function(a) return (a + 180) % 360 - 180 end

local function lerp(a, b, k) return a + (b - a) * k end

-- Sound and light come from the player this game follows: while that one sits in
-- it, and for a kind that runs down afterwards until its lines have ended.
local RUN_DOWN = 1           -- s without a line: ended (they come every SEND_EVERY, thinned far away)
local function follows(key, kind)
    if key == driving then return false end
    local d, rem = peerDrives[key], remote[key]
    if d then return owner[key] == d.id end
    return kind.after == true and rem ~= nil and owner[key] == rem.from and rem.heard ~= nil and now() - rem.heard < RUN_DOWN
end

-- Every frame: copies of vehicles another player owns.
-- The pose of a sample in the world, brought onto this game's copy of the boat it was sent with (field 17).
-- rem.off: how far the two are apart, rem.w: how much of it is taken (0 to 1). loc, rot are changed.
local function onBoat(rem, p0, p1, k, loc, rot, t)
    local w, dt = rem.w, math.max(t - (rem.wt or t), 0)
    rem.wt = t
    local d1 = p1.d
    local d0 = d1 and p0.d and p0.d.b == d1.b and p0.d or d1
    local b, tf, kml
    if d1 and boat and boat.poseNow then
        b, tf = boat.poseNow(d1.b)
        local pm = b and propsMod()
        kml = pm and pm.kml and pm.kml()
    end
    if kml then
        local wl = kml:TransformLocation(tf, { X = lerp(d0.l.X, d1.l.X, k), Y = lerp(d0.l.Y, d1.l.Y, k), Z = lerp(d0.l.Z, d1.l.Z, k) })
        local wr = kml:TransformRotation(tf, Rot(d0.r[1] + wrap(d1.r[1] - d0.r[1]) * k, d0.r[2] + wrap(d1.r[2] - d0.r[2]) * k, d0.r[3] + wrap(d1.r[3] - d0.r[3]) * k))
        rem.off = { wl.X - loc.X, wl.Y - loc.Y, wl.Z - loc.Z, wrap(RotP(wr) - RotP(rot)), wrap(wr.Yaw - rot.Yaw), wrap(wr.Roll - rot.Roll) }
        -- (Its first line: at once; but not when it comes to the boat for the first time.)
        rem.w = math.min((w or p0 ~= p1 and not p0.d and 0 or 1) + dt / M.BOAT_EASE, 1)
    else
        rem.w = math.max((w or 0) - dt / M.BOAT_EASE, 0)
    end
    local o, share = rem.off, rem.w
    if not o or share <= 0 then return loc, rot end
    return { X = loc.X + o[1] * share, Y = loc.Y + o[2] * share, Z = loc.Z + o[3] * share },
        Rot(RotP(rot) + o[4] * share, rot.Yaw + o[5] * share, rot.Roll + o[6] * share)
end


function M.frame()
    local t = now()
    local frameT = boat and boat.frameNow and boat.frameNow() or t
    if probe then
        local pa = owner[probe.key] == "me" and actorOf(probe.key)
        if pa then
            local okM, errM = pcall(measureSpin, pa, frameT)
            if not okM then probe = nil log.error("vehicle spin: %s", tostring(errM)) end
        else
            probe = nil
        end
    end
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
            if p1.d or rem.w then
                local okB, l1, r1 = pcall(onBoat, rem, p0, p1, k, loc, rot, frameT)
                if okB then loc, rot = l1, r1 else require("faults").fold("vehicle-boat", "a vehicle's place on the boat", l1) end
            end
            pcall(boat.moveActor, a, loc, rot)
            if p1.c then placeParts(a, p0.c, p1.c, k, p1.s, frameT) end
            if p1.f then
                local f0 = p0.f or p1.f
                local okF, errF = pcall(setFork, a, lerp(f0[1], p1.f[1], k), lerp(f0[2], p1.f[2], k), t)
                if not okF then require("faults").fold("vehicle-fork", "vehicle fork error", errF) end
            end
            local kind = p1.j and kindOf(key, a)
            if kind and follows(key, kind) then
                local dt = p1.st - p0.st
                local speed = dt > 0 and math.sqrt((p1.l.X - p0.l.X) ^ 2 + (p1.l.Y - p0.l.Y) ^ 2 + (p1.l.Z - p0.l.Z) ^ 2) / dt or 0
                local okJ, errJ = pcall(ridden.show, kind, key, a, p1.j, speed, t)
                if not okJ then require("faults").fold("ridden-show", "vehicle show error", errJ) end
            end
            if show >= rem.buf[#rem.buf].st then rem.settled = t end
        end
    end
    if next(ride.on) then
        local okR, errR = pcall(ride.frame)
        if not okR then require("faults").fold("vehicle-ride", "vehicle ride error", errR) end
    end
    ridden.release(follows)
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

-- The vehicle the player in this slot sits in (its veh lines say so, the last
-- within a second), or nil. anim.lua takes the seat pose from it.
function M.seatOf(id)
    local t = now()
    id = tonumber(id) or id
    for key, d in pairs(peerDrives) do
        if d.id == id and t - d.at < 1 then return actorOf(key) end
    end
    return nil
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
            -- (One that rides on the boat of the one who has gone is taken with that boat, ride.watch:
            -- its lines begun here and stopped again within the second left it 3 m off for a third.)
            if net.isHost() and a and not ride.on[key] then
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
    gyroOf, partsSet = {}, {}
    forkOf, forkSet = {}, {}
    require("forkload").reset()
    kinds = {}
    ridden.reset()
    laneRun, watchers = 0, {}
    compsOf, spinOf, spinBy, probe = {}, {}, {}, nil
    restWatch, restAt, joiners, pendRest, pendDur, M.restSince = {}, -100, {}, {}, {}, nil
    wakeAt = -100
    ride.on, ride.cand, ride.at = {}, {}, -100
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
-- The driven vehicle went out on every lane run (25 lines a second) also
-- with every other player a kilometre off. Far from all of them it goes on
-- every DRIVEN_FAR_STEP-th run at most: 0.16 s between lines, well inside the
-- 1 s in which the others must hear of a driver (peerSeated, seatOf) and
-- SEAT_TIMEOUT; the receivers' interpolation widens with the gap (interp.lua).
M.DRIVEN_FAR_STEP = 4
M.thinned = 0               -- veh steps skipped by the tiers (main.lua's diagnosis)
-- An owned vehicle that has come to rest sends nothing, and was never looked
-- at again: the host flew the gyro onto a platform, got out and pushed it off
-- minutes later, and no line went while it fell or lay in the water. The
-- guest's copy, its physics off, stood on the platform until the host got in
-- again (user 2026-12-20, report 20261220-203458: 0 vehicle rows after the
-- rest line). The resting ones are looked at this often, and one that is no
-- longer where it came to rest (REST_NEAR_CM, REST_NEAR_DEG: the measure
-- the host's watch of the vehicles nobody owns uses) sends again as from its
-- first line, until it rests. Where it came to rest is a place on the boat it
-- stood on (send): carried along by that boat it has not moved, pushed off
-- it has. A quarter second: a body let go falls 30 cm in
-- it, which the copies, placed 0.1 s late and eased, take up without a jump;
-- one read of the pose (some 20 us) and, on a boat, of the boat's, per
-- resting vehicle of this player and look. The looks are on the lane because
-- the lines are.
M.WAKE_EVERY = 0.25
local wakeAt = -100

local function onThisRun(key, s, ws)
    if not ws or not s then return true end
    local every = tiers.every(M.peers.minDist2(ws, s.l.X, s.l.Y, s.l.Z))
    -- The driven one too, but never past DRIVEN_FAR_STEP.
    if key == driving and every > M.DRIVEN_FAR_STEP then every = M.DRIVEN_FAR_STEP end
    if tiers.due(laneRun, key, every) then return true end
    M.thinned = M.thinned + 1
    return false
end

function M.sendOwned()
    laneRun = laneRun + 1
    -- What the own fork lifts (gated in there), from this lane: this module's tick
    -- comes round too seldom for something that moves.
    local lifter = driving and owner[driving] == "me" and package.loaded.props and actorOf(driving)
    if lifter and isFork(driving, lifter) then
        local okL, errL = pcall(require("forkload").look, lifter, now(), package.loaded.props)
        if not okL then require("faults").fold("fork-load", "fork load error", errL) end
    end
    local ws = M.peers and M.peers.watchers and M.peers.watchers(watchers) or nil
    local t = now()
    local look = t - wakeAt >= M.WAKE_EVERY
    if look then wakeAt = t end
    for key, who in pairs(owner) do
        if who == "me" then
            local s = sent[key]
            local drv = key == driving and "1" or "0"
            -- A driver change goes out too: a player who parked (at
            -- rest) and got out sent no line at all, and the copies
            -- stayed taken until SEAT_TIMEOUT.
            local wants = key == driving or not s or s.still < REST_SECONDS or s.drv ~= drv
            if not wants and look and s.fl and not ride.on[key] then     -- (one that rides stands where it is set)
                local a = actorOf(key)
                if a then
                    local okW, moved = pcall(function()
                        local l, r = poseOf(a)
                        if s.fb == "" then return not near(l, r, s.fl, s.fr) end
                        local fl, fr = inBoat(s.fb, l, r)
                        -- Its boat is not here: where it is in the world tells.
                        if not fl then return (l.X - s.l.X) ^ 2 + (l.Y - s.l.Y) ^ 2 + (l.Z - s.l.Z) ^ 2 > M.REST_NEAR_CM ^ 2 end
                        return not near(fl, fr, s.fl, s.fr)
                    end)
                    if not okW then
                        require("faults").fold("vehicle-wake", "vehicle wake error", moved)
                    elseif moved then
                        -- As a vehicle whose first line goes: the time since the
                        -- rest line is no time it stood still.
                        sent[key], s, wants = nil, nil, true
                        log.debug("vehicle %s: moved while at rest, its lines go again", key)
                    end
                end
            end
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

-- Towed (tow.lua): a vehicle nobody sits in that hangs on a boat by mooring
-- lines runs its physics in the game that moves that boat. It stayed with
-- whoever rode it last, and in the boat's game it was a copy with its physics
-- off: the barge pulled on a thing that could not move and stood (21:55:51,
-- "stuck with throttle -1.00, 7 cm/s", lines 0, no anchor) or swung round it
-- (user 2026-12-17). Every game works out the same towing boat and takes the
-- same lines (accepts).
local function towed(t)
    local out = {}
    for own, bkey in pairs(require("tow").of(boat, t)) do
        local key = M.vehicleOfSocket(own .. "#")
        if key then out[key] = bkey end
    end
    return out
end
function M.towedBy(key)
    local ok, by = pcall(towed, now())
    return ok and by[key] or nil
end

-- This game moves the boat: it takes the vehicles the boat tows.
local function takeTowed(t)
    if not (boat and boat.controller) then return end
    for key, bkey in pairs(towed(t)) do
        if owner[key] ~= "me" and boat.controller(bkey) == net.me and not someoneDrives(key, t) then
            owner[key] = "me"
            remote[key], peerDrives[key] = nil, nil
            local a = actorOf(key)
            if a then setPhysics(key, a, true) end
            log("vehicle %s: towed by boat %s, which this game moves: its physics run here", key, bkey)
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
        if mine then M.logSeatPose(mine) end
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
        if mine then ride.stop(mine, "I drive it", true) end
    end
    if mine and owner[mine] ~= "me" then
        owner[mine] = "me"
        remote[mine], peerDrives[mine] = nil, nil
        local a = actorOf(mine)
        if a then setPhysics(mine, a, true) end
        log.debug("vehicle %s: I am driving, I own it", mine)
    end
    local okT, errT = pcall(takeTowed, t)
    if not okT then require("faults").fold("vehicle-tow", "vehicle tow error", errT) end
    local okD, errD = pcall(sendDurability)
    if not okD then log.error("vehicle condition: %s", tostring(errD)) end
    if net.isHost() then
        local okR, errR = pcall(watchRest, t)
        if not okR then log.error("vehicle rest: %s", tostring(errR)) end
        if next(joiners) then
            local okJ, errJ = pcall(answerJoiners, t)
            if not okJ then joiners = {} log.error("vehicle join answer: %s", tostring(errJ)) end
        end
    end
    -- (The host too: a guest's vehicle at rest whose boat was not here yet.)
    if next(pendRest) or next(pendDur) then applyPending() end
    local okW, errW = pcall(ride.watch, t)
    if not okW then require("faults").fold("vehicle-ride-watch", "vehicle ride look error", errW) end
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
    -- Towed (takeTowed): the game that moves the towing boat, while nobody sits in it.
    if not drives and not someoneDrives(key, t) then
        local b = M.towedBy(key)
        if b and boat.controller and boat.controller(b) == from then return true end
        -- And the one that moves the boat it is parked on (ride.take).
        local rd = ride.on[key]
        if rd and boat.controller and boat.controller(rd.b) == from then return true end
    end
    if cur == "me" then return drives end
    if drives then
        local d = peerDrives[key]
        local curDrives = d ~= nil and d.id == cur and t - d.at < 1
        return not curDrives or from < cur
    end
    return M.peers ~= nil and M.peers.find(cur) == nil
end

function M.handle(msg)
    if msg[1] == "ready" then
        -- A guest's world has settled (power.lua sends it): the host answers
        -- with every vehicle's place and condition on its next tick. Not
        -- consumed: handlers later in main.lua's chain answer it too.
        if net.isHost() and msg.from and msg.from ~= net.HOST then joiners[msg.from] = true end
        return false
    end
    if msg[1] == "vdur" then
        local key, want = msg[3], tonumber(msg[4])
        local ok, done = pcall(setDurability, key, want)
        if not ok then log.error("vehicle condition: %s", tostring(done)) end
        if ok and not done and key then pendDur[key] = want end
        return true
    end
    if msg[1] == "vrest" then
        local key = msg[3]
        -- The word of the vehicle's owner (it rests, send), or the host's for
        -- one nobody owns, and that never in the host's own game.
        local rests = key and msg.from ~= nil and owner[key] == msg.from and msg.from or nil
        if not rests and (net.isHost() or msg.from ~= net.HOST) then return true end
        local x, y, z = tonumber(msg[4]), tonumber(msg[5]), tonumber(msg[6])
        if not (key and x and y and z) then return true end
        local d = { l = { X = x, Y = y, Z = z }, r = { tonumber(msg[7]) or 0, tonumber(msg[8]) or 0, tonumber(msg[9]) or 0 },
            f = M.parseFork(msg[10]), b = (msg[11] and msg[11] ~= "") and msg[11] or nil, rests = rests }
        local ok, done = pcall(applyRest, key, d)
        if not ok then log.error("vehicle rest: %s", tostring(done)) end
        if ok and not done then pendRest[key] = d else pendRest[key] = nil end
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
        log.debug("vehicle %s: player %d %s and owns it", key, from, drives and "driving" or "moving")
    end
    local a = actorOf(key)
    if a then
        setPhysics(key, a, false, l)
        markTaken(key, a, drives, from)
    end
    if drives then
        local d = peerDrives[key]
        if d then d.id, d.at = from, t else peerDrives[key] = { id = from, at = t } end
    else
        peerDrives[key] = nil
    end
    local st = tonumber(msg[11]) or t
    -- Its owner's lines place it from here on.
    if ride.on[key] or ride.cand[key] then ride.stop(key, "its lines come", false) end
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
    rt.keep(rem.buf, { st = st, l = l, r = r, c = M.parseParts(msg[12]), s = M.parseSpin(msg[13]), f = M.parseFork(msg[15]), j = ridden.parse(msg[16]), d = M.parseBoat(msg[17]) }, 20)
    rem.heard = t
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
