-- The doors of the large containers (BP_Inventory_Container_Large_C and its
-- kin). doors.lua never saw them: they are no BP_DoorBase_C but two leaves
-- swinging freely on a hinge. The container carries a BP_PhysicalDoor-
-- Component_Hinge_C per leaf, which stays where the closed door is; as the
-- container begins, the game makes the real leaf beside it, a simulated
-- StaticMeshComponent_<number> with a constraint (logs 2026-12-15). Its number
-- differs from game to game, the hinge component's name does not: a leaf is
-- named by its container's path and its hinge, and its pose is the one in the
-- frame of that hinge component, so a container that stands elsewhere or
-- tilted still gets the same opening.
--
-- Nobody saw them open (user 2026-12-15): grabbed, a leaf went out as a pose of
-- the whole container (props.lua), whose body is static and stays put.
-- props.lua leaves these leaves alone now (M.isLeaf).
--
--   cdoor|<container path>#<hinge>|x,y,z,pitch,yaw,roll
--
-- "cdoor" is a kind of net.lua's shared object store: the last word counts in
-- every game, and a player who joins gets it. A container that is not loaded
-- here, or loads again closed, gets its word when it comes.
local M = {}

local CFG = {
    NEAR = 1500,        -- cm: a leaf is moved by a player who stands at it; the container is 6 m long, its origin in the middle
    LEAVES = 4,         -- leaves looked at per tick (one call each while it stands still)
    BOXES = 4,          -- containers whose place is read per tick
    NEW = 4,            -- new hinges taken in per tick (some 10 calls each)
    LIST = 5,           -- s between two lists without the DLL's
    STEP = 0.5,         -- deg: turned less since the last look, it stands
    MOVED = 2,          -- deg from the pose all have: somebody moves it here
    EVERY = 0.12,       -- s between two poses of a moving leaf
    STILL = 0.4,        -- s without a turn: it has come to rest, the last pose goes out
    QUIET = 1,          -- s after a received pose is in place in which this leaf's own swinging counts for nothing
    DRIVE = 0.5,        -- s after a pose of another player in which the leaf is theirs
    GLIDE = 0.35,       -- part of the way left a received pose is moved per tick
    HAND = 15,          -- deg off the pose last set: a hand here took hold of it
    FIT = 30,           -- cm: the second best leaf for a hinge must be this much worse
    TRIES = 10,         -- looks for a container's leaves before it is left alone
}
M.CFG = CFG
local HINGE = "BP_PhysicalDoorComponent_Hinge_C"
-- The map's stand-in for far away primitives carries such components too.
local STANDIN = "BP_TemporaryPrimitiveActor"
local MESH = "/Script/Engine.StaticMeshComponent"
local ZERO = { X = 0, Y = 0, Z = 0 }

local log = require("log")
local native = require("native")
local net, localPC
local boxes = {}            -- container path -> { a, path, addr, hinges = { name -> comp }, leaves = { name -> leaf }, n, tries, near }
local order = {}            -- container paths, for the rounds
local byAddr = {}           -- container address -> box
local known = {}            -- hinge component address -> { c = comp, path, name }
local queue = {}            -- holds (native.hold) of hinge components not taken in yet
-- Containers, hinges and leaves are kept as holds (native.hold) and taken out
-- at each use (native.held): a container picked up, dismantled or streamed out
-- is freed by the game between ticks, and a kept object asked IsValid then is
-- an access violation past every pcall (the crashes of 2026-12-18 were such a
-- read in the tick).
local shared = {}           -- key -> pose (text) every game has
local version, lastList, listed = nil, -100, 0
local boxAt, leafAt = 1, 1
local near = {}             -- leaves near the player, in a row
local moving = {}           -- key -> leaf gliding to a received pose
local heldAddr

local function now() return os.clock() end
local function norm(a) return (a + 180) % 360 - 180 end

-- As in doors.lua: a level instance's number differs from game to game.
local function pathOf(a)
    local p = a:GetFullName():match("%S+%s+(%S+)")
    return p and (p:gsub("_LevelInstance_%d+%.", "_LevelInstance_#."))
end

-- Rotations as quaternions { x, y, z, w }, the engine's formulas (vehicles.lua).
local function quat(r) return require("vehicles").quat(r.Pitch, r.Yaw, r.Roll) end
local function mul(a, b)
    return { a[4] * b[1] + a[1] * b[4] + a[2] * b[3] - a[3] * b[2],
        a[4] * b[2] - a[1] * b[3] + a[2] * b[4] + a[3] * b[1],
        a[4] * b[3] + a[1] * b[2] - a[2] * b[1] + a[3] * b[4],
        a[4] * b[4] - a[1] * b[1] - a[2] * b[2] - a[3] * b[3] }
end
local function conj(q) return { -q[1], -q[2], -q[3], q[4] } end
local function turn(q, x, y, z) return require("xform").rotate(q[1], q[2], q[3], q[4], x, y, z) end

-- A leaf's mesh and hinge while both live, else nil.
local function objs(lf)
    local c, h = native.held(lf.ch), native.held(lf.hh)
    if c and h then return c, h end
    return nil
end

-- The leaf's pose in its hinge's frame: { x, y, z, pitch, yaw, roll }.
local function poseOf(lf, c, hinge)
    local hl, hr = hinge:K2_GetComponentLocation(), hinge:K2_GetComponentRotation()
    local l, r = c:K2_GetComponentLocation(), c:K2_GetComponentRotation()
    local hq = quat(hr)
    local back = conj(hq)
    local x, y, z = turn(back, l.X - hl.X, l.Y - hl.Y, l.Z - hl.Z)
    local p, yw, ro = require("vehicles").rotOf(mul(back, quat(r)))
    return { x, y, z, p, yw, ro }
end

local function place(lf, pose, c, hinge)
    local hl, hr = hinge:K2_GetComponentLocation(), hinge:K2_GetComponentRotation()
    local hq = quat(hr)
    local x, y, z = turn(hq, pose[1], pose[2], pose[3])
    local p, yw, ro = require("vehicles").rotOf(mul(hq, require("vehicles").quat(pose[4], pose[5], pose[6])))
    x, y, z = x + hl.X, y + hl.Y, z + hl.Z
    if native.set(c, "world", x, y, z, p, yw, ro, true) == false then
        c:K2_SetWorldLocationAndRotation({ X = x, Y = y, Z = z }, { Pitch = p, Yaw = yw, Roll = ro }, false, {}, true)
    end
    c:SetPhysicsLinearVelocity(ZERO, false, FName("None"))
    c:SetPhysicsAngularVelocityInDegrees(ZERO, false, FName("None"))
    lf.pose, lf.raw = pose, yw
end

local function text(p)
    return (string.format("%.1f,%.1f,%.1f,%.1f,%.1f,%.1f", p[1], p[2], p[3], p[4], p[5], p[6]):gsub("%-0%.0%f[,%z]", "0.0"))
end
local function parse(s)
    local p = {}
    for v in tostring(s):gmatch("[^,]+") do
        local n = tonumber(v)
        if not n or n ~= n or math.abs(n) > 1000 then return nil end
        p[#p + 1] = n
    end
    return #p == 6 and p or nil
end

local function short(key) return key:match("[^%.]+$") or key end

-- One leaf's hinge against another pose: the largest turn, in degrees.
local function apart(a, b)
    return math.max(math.abs(norm(a[4] - b[4])), math.abs(norm(a[5] - b[5])), math.abs(norm(a[6] - b[6])))
end

-- A new hinge component: its container is noted.
local function takeIn(k)
    local c = native.held(k)
    if not c then return end
    local owner = c:GetOwner()
    if not (owner and owner:IsValid()) then return end
    local full = owner:GetFullName()
    if full:find("Default__", 1, true) or full:find(STANDIN, 1, true) then return end
    local path = pathOf(owner)
    if not path then return end
    local addr = owner:GetAddress()
    local b = boxes[path]
    if not b or b.addr ~= addr then
        if b then byAddr[b.addr] = nil else order[#order + 1] = path end
        b = { ah = native.hold(owner), path = path, addr = addr, hinges = {}, leaves = {}, n = 0, tries = 0 }
        boxes[path], byAddr[addr] = b, b
    end
    local name = c:GetFName():ToString()
    if not b.hinges[name] then b.n = b.n + 1 end
    b.hinges[name] = native.hold(c)
    b.leaves, b.built, b.tries = {}, false, 0
    local e = known[c:GetAddress()]
    if e then e.path = path end
end

local function drop(path)
    local b = boxes[path]
    if not b then return end
    if byAddr[b.addr] == b then byAddr[b.addr] = nil end
    for name in pairs(b.leaves) do moving[path .. "#" .. name] = nil end
    boxes[path] = nil
    for i, p in ipairs(order) do if p == path then table.remove(order, i) break end end
    -- Its leaves out of the looked-at list at once, not at the next change.
    local keep = {}
    for _, lf in ipairs(near) do if boxes[lf.key:match("^(.*)#[^#]+$")] then keep[#keep + 1] = lf end end
    near = keep
end

-- The hinge components made and gone since the last look.
local function list(t)
    if not (native.liveOn and version) and t - lastList < CFG.LIST then return end
    lastList = t
    if not native.known(HINGE) then return end
    local all, v = native.all(HINGE, native.LIVE_BANNED)
    if v ~= nil and v == version then return end
    version = v
    local here = {}
    for _, c in ipairs(all) do
        local addr = c:GetAddress()
        here[addr] = true
        if not known[addr] then
            known[addr] = { path = nil }
            queue[#queue + 1] = native.hold(c)
        end
    end
    for addr, e in pairs(known) do
        if not here[addr] then
            known[addr] = nil
            if e.path then drop(e.path) end
        end
    end
    -- A container dropped for one hinge comes back with those still here.
    for _, c in ipairs(all) do
        local e = known[c:GetAddress()]
        if e and e.path and not boxes[e.path] then e.path = nil queue[#queue + 1] = native.hold(c) end
    end
end

-- The real leaf of each hinge: of the container's made meshes the nearest.
-- A leaf turns about its own origin, so it stays at its hinge, open or not.
local function build(b)
    b.tries = b.tries + 1
    local a = native.held(b.ah)
    if not a then return false, "the container is gone" end
    local cand = {}
    for _, e in ipairs(a:K2_GetComponentsByClass(StaticFindObject(MESH)) or {}) do
        local okG, c = pcall(function() return e:get() end)
        c = okG and c or e
        if c:IsValid() and c:GetFName():ToString():match("^StaticMeshComponent_%d+$") and c:IsSimulatingPhysics(FName("None")) then
            cand[#cand + 1] = { c = c, l = c:K2_GetComponentLocation() }
        end
    end
    if #cand < b.n then return false end
    local leaves, used = {}, {}
    for name, hk in pairs(b.hinges) do
        local h = native.held(hk)
        if not h then return false end
        local hl = h:K2_GetComponentLocation()
        local best, d1, d2
        for _, k in ipairs(cand) do
            local d = math.sqrt((k.l.X - hl.X) ^ 2 + (k.l.Y - hl.Y) ^ 2 + (k.l.Z - hl.Z) ^ 2)
            if not d1 or d < d1 then best, d1, d2 = k, d, d1
            elseif not d2 or d < d2 then d2 = d end
        end
        if not best or used[best] or (d2 and d2 - d1 < CFG.FIT) then
            return false, string.format("%s: leaves %.0f and %.0f cm off", name, d1 or -1, d2 or -1)
        end
        used[best] = true
        leaves[name] = { ch = native.hold(best.c), hh = native.hold(h), key = b.path .. "#" .. name, addr = best.c:GetAddress(), off = d1 }
    end
    b.leaves, b.built = leaves, true
    for _, lf in pairs(leaves) do
        local c, h = objs(lf)
        if not c then return false end
        lf.pose = poseOf(lf, c, h)
        lf.base, lf.raw, lf.turnedAt = lf.pose, c:K2_GetComponentRotation().Yaw, -100
        log.debug("container door %s: leaf %.0f cm from its hinge, turned %.0f", short(lf.key), lf.off, lf.pose[5])
        local s = shared[lf.key]
        local p = s and parse(s)
        if p and apart(p, lf.pose) > CFG.MOVED then
            place(lf, p, c, h)
            lf.base, lf.quiet = p, now() + CFG.QUIET
        end
    end
    return true
end

-- A container's place read now and then: whose leaves are looked at.
local function rounds()
    local pc = localPC()
    local pawn = pc and pc:IsValid() and pc.Pawn
    if not (pawn and pawn:IsValid()) then return end
    local me = pawn:K2_GetActorLocation()
    local changed = false
    for _ = 1, math.min(CFG.BOXES, #order) do
        if boxAt > #order then boxAt = 1 end
        local path = order[boxAt]
        boxAt = boxAt + 1
        local b = boxes[path]
        local ok, err = pcall(function()
            local a = native.held(b.ah)
            if not a then drop(path) changed = true return end
            local l = a:K2_GetActorLocation()
            local is = (l.X - me.X) ^ 2 + (l.Y - me.Y) ^ 2 + (l.Z - me.Z) ^ 2 < CFG.NEAR ^ 2
            local want = is
            if not b.built and not is then
                -- Far off, only one with a word said about it.
                for name in pairs(b.hinges) do want = want or shared[path .. "#" .. name] ~= nil end
            end
            if want and not b.built and b.tries < CFG.TRIES then
                local done, why = build(b)
                if not done and b.tries >= CFG.TRIES then
                    log.warn("container %s: its door leaves were not found, its doors are not shared (%s)", short(path), tostring(why))
                end
                changed = changed or done
            end
            if is ~= b.near then b.near = is changed = true end
        end)
        if not ok then
            drop(path)
            changed = true
            log.error("container door error %s: %s", short(path), tostring(err))
        end
        if #order == 0 then break end
    end
    if changed then
        near = {}
        for _, b in pairs(boxes) do
            if b.near and b.built then for _, lf in pairs(b.leaves) do near[#near + 1] = lf end end
        end
    end
end

local function look(lf, t)
    if moving[lf.key] then return end
    local c, h = objs(lf)
    if not c then return end
    local raw = c:K2_GetComponentRotation().Yaw
    local turned = math.abs(norm(raw - lf.raw)) > CFG.STEP
    if turned then lf.raw, lf.turnedAt = raw, t end
    if t < (lf.quiet or -100) then
        lf.settle = true
        return
    end
    if lf.settle then
        -- What it did by itself after the received pose is nobody's word.
        lf.settle, lf.base, lf.turnedAt, lf.open = nil, poseOf(lf, c, h), -100, nil
        return
    end
    if not turned and not lf.open then return end
    local p = poseOf(lf, c, h)
    if not lf.open then
        if apart(p, lf.base) < CFG.MOVED then return end
        lf.open = true
    end
    local rest = t - lf.turnedAt >= CFG.STILL
    if not rest and t - (lf.sentAt or -100) < CFG.EVERY then return end
    local s = text(p)
    if s ~= shared[lf.key] or lf.again then
        shared[lf.key], lf.sentAt, lf.again = s, t, nil
        net.send("cdoor", lf.key, s)
    end
    lf.base = p
    if rest then
        lf.open = nil
        log.debug("container door %s: moved here, turned %.0f, sent", short(lf.key), p[5])
    end
end

local function glide(key, lf, t)
    local c, h = objs(lf)
    if not c then moving[key] = nil return end
    local to = lf.target
    -- Taken hold of here meanwhile: the local hand wins.
    if lf.addr == heldAddr or lf.set and math.abs(norm(c:K2_GetComponentRotation().Yaw - lf.raw)) > CFG.HAND then
        moving[key], lf.set, lf.target = nil, nil, nil
        lf.raw, lf.turnedAt, lf.quiet = c:K2_GetComponentRotation().Yaw, t, nil
        return
    end
    local from = lf.set and lf.pose or poseOf(lf, c, h)
    local last = apart(from, to) < 1
    local k = last and 1 or CFG.GLIDE
    local p = {}
    for i = 1, 3 do p[i] = from[i] + (to[i] - from[i]) * k end
    for i = 4, 6 do p[i] = norm(from[i] + norm(to[i] - from[i]) * k) end
    place(lf, last and to or p, c, h)
    lf.set = true
    if last then
        moving[key], lf.set, lf.target = nil, nil, nil
        lf.base, lf.quiet, lf.settle = to, t + CFG.QUIET, true
    end
end

function M.init(netModule, logFn, localPCFn)
    net, log, localPC = netModule, log.of(logFn), localPCFn
end

-- Whether a component is a container's door leaf (props.lua: such a thing in
-- the hand is no prop). Of a container with hinges everything in the hand but
-- its own body is one, also before its leaves were looked up.
function M.isLeaf(comp)
    local owner = comp:GetOwner()
    if not (owner and owner:IsValid()) then return false end
    local b = byAddr[owner:GetAddress()]
    if not b then return false end
    local root = owner.RootComponent
    return not (root and root:IsValid() and root:GetAddress() == comp:GetAddress())
end

-- What this player holds (props.lua, each tick): a leaf, or nil.
function M.hold(comp) heldAddr = comp and comp:GetAddress() or nil end

function M.tick()
    local t = now()
    list(t)
    for _ = 1, math.min(CFG.NEW, #queue) do
        local c = table.remove(queue)
        local ok, err = pcall(takeIn, c)
        if not ok then log.error("container door error: %s", tostring(err)) end
    end
    if #order == 0 then return end
    rounds()
    for key, lf in pairs(moving) do
        local ok, err = pcall(glide, key, lf, t)
        if not ok then moving[key] = nil log.error("container door error %s: %s", short(key), tostring(err)) end
    end
    for _ = 1, math.min(CFG.LEAVES, #near) do
        if leafAt > #near then leafAt = 1 end
        local lf = near[leafAt]
        leafAt = leafAt + 1
        local ok, err = pcall(look, lf, t)
        if not ok then log.error("container door error %s: %s", short(lf.key), tostring(err)) end
    end
end

function M.handle(msg)
    if msg[1] ~= "cdoor" then return false end
    local key, p = msg[3], parse(msg[4])
    if not (key and p) then return true end
    local path, name = key:match("^(.*)#([^#]+)$")
    local b = path and boxes[path]
    local lf = b and b.leaves[name]
    local t = now()
    -- Both pull at one leaf: the lower slot's hand counts in both games, and
    -- its next pose is the newer word everywhere (sent also if it did not
    -- move again: the others have the pose left out here).
    if lf and lf.addr == heldAddr and lf.sentAt and t - lf.sentAt < CFG.DRIVE and net.me and net.me < (msg.from or 0) then
        lf.open, lf.again = true, true
        return true
    end
    shared[key] = msg[4]
    if not lf then return true end
    lf.target, lf.open = p, nil
    moving[key] = lf
    return true
end

function M.reset()
    boxes, order, byAddr, known, queue, shared = {}, {}, {}, {}, {}, {}
    version, lastList, boxAt, leafAt = nil, -100, 1, 1
    near, moving, heldAddr = {}, {}, nil
end

return M
