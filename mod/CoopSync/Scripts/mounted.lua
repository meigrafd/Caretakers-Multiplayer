-- Mounted cables (Update 8, AVoyageMountedCable, 15 kinds): what the save
-- record they are sent with (placed.lua) does not settle.
--
-- 1. A cable between two sockets of a boat hangs on the boat. The game
-- fastens it as it is laid, but its AttachActor refuses, without a word, a
-- thing whose bounds are more than 100 cm outside those of what it is to hang
-- on (read in the program 2026-12-22). The barge's end about 24 m behind its
-- middle; behind the platform mounted at its stern the players had built two
-- diesel tanks, and the hoses between them and the wall sockets there lay
-- wholly outside. They stayed in the world, solid, with both ends plugged into
-- the boat: it could go astern but not ahead, tore free in the waves, and the
-- hoses hung over the water 92 m behind it (reports 20261221-235813,
-- 20261222-000045). Loaded from a save, the game tries the same way and
-- refuses again. So here every mounted cable that hangs on nothing while both
-- its sockets belong to one boat or vehicle is fastened to it, in every
-- game: its own, a copy, one of the save. One that joins the boat to the quay
-- is left alone. Where it belongs is known from its sockets: every one of the
-- 31 the game had fastened itself had its origin at its first socket and the
-- boat's rotation, its second end within 0.06 cm (measured the same night). So
-- a cable the boat has already left behind is put back in its place.
--
-- 2. Its direction (balance, in, out). A press of F turns it in the game's
-- own C++. For a cable of the other sort that is seen in its DirectionA/B
-- (power.lua, cdir); a mounted one has the same fields, but the game writes
-- them only when the cable is let go. The direction in force is a byte in the
-- socket's Port the engine is not told of (after its last known field), read through
-- the DLL (native.fieldByte): a guest turned his cable to "out" and the host
-- kept balance (report 20261221-235503). The game calls the module's
-- ConnectionsChanged with it, heard through the DLL (gameev.lua, soon()).
--
--   mdir|<cable>|<direction at its first socket>    0 balance, 1 in, 2 out
--
-- The other end always has the opposite (SetSocketDirectionType sets both).
-- "mdir" is a kind of net.lua's shared object store: the last word counts in
-- every game, a joiner gets it, and a cable not here yet takes it when it comes.
local M = {}

local CFG = {
    CLASS = "VoyageMountedCable",
    SOCKET = "ModuleSocketComponent",
    -- s between two looks while a cable is not settled (its sockets not known
    -- yet, not built to its end, not named by placed.lua). A look goes once
    -- over the sockets, 0.6 ms for 344 of them.
    CHECK = 0.5,
    -- A cable this long here (s) is looked at every LATE s only: built when a
    -- player comes back to it, or never. What joins or turns one is heard.
    YOUNG = 10,
    LATE = 5,
    FIT = 30,           -- cm the second socket may be off the cable's end (0.06 measured)
    PORT = "Port", PORT_SIZE = 0x70, DIRECTION = 0x68,
    PAWN = "/Script/Engine.Pawn",
    CHARACTER = "/Script/Engine.Character",
    KML = "/Script/Engine.Default__KismetMathLibrary",
}
M.CFG = CFG

local log = require("log")
local native = require("native")
local net, power, props, placed

local follower
local cables = {}           -- address -> { c = hold, at, a = its first socket's address, fast, dir, said }
local dirty, nextLook, words = false, -100, nil
local consts = {}

local function now() return os.clock() end

local function const(path)
    local o = consts[path]
    if o and o:IsValid() then return o end
    o = StaticFindObject(path)
    consts[path] = o
    return o
end

local function vec(v) return { X = v.X, Y = v.Y, Z = v.Z } end
local function dist(a, b) return math.sqrt((a.X - b.X) ^ 2 + (a.Y - b.Y) ^ 2 + (a.Z - b.Z) ^ 2) end
local function name(o) return o:GetFName():ToString() end

local function add(c, t)
    if not (c and c:IsValid()) or name(c):find("^Default__") then return end
    cables[c:GetAddress()] = { c = native.hold(c), at = t }
end

-- The boat or vehicle a socket belongs to: the root of the first pawn it
-- hangs on, however many things are between them. nil: it stands in the world,
-- or hangs on a player.
local function baseOf(sock)
    local c = sock
    for _ = 1, 40 do
        local o = c:GetOwner()
        if o and o:IsValid() and o:IsA(const(CFG.PAWN)) then
            local root = o.RootComponent
            if o:IsA(const(CFG.CHARACTER)) or not (root and root:IsValid()) then return nil end
            return root, o
        end
        local p = c:GetAttachParent()
        if not (p and p:IsValid()) then return nil end
        c = p
    end
    return nil
end

-- Its two sockets with the first one first, and how far the second is from
-- where the cable has its end, with the cable turned as rot says. Their
-- numbers do not tell them apart: sockets of the same kind of module share
-- one, and a copy may have the sender's.
local function ordered(c, socks, rot)
    local tb = vec(c.SocketTransformB.Translation)
    local v = const(CFG.KML):Quat_RotateVector({ X = rot.X, Y = rot.Y, Z = rot.Z, W = rot.W }, tb)
    local l1, l2 = vec(socks[1]:K2_GetComponentLocation()), vec(socks[2]:K2_GetComponentLocation())
    local d1 = dist({ X = l1.X + v.X, Y = l1.Y + v.Y, Z = l1.Z + v.Z }, l2)
    local d2 = dist({ X = l2.X + v.X, Y = l2.Y + v.Y, Z = l2.Z + v.Z }, l1)
    if d1 <= d2 then return socks[1], socks[2], d1, l1 end
    return socks[2], socks[1], d2, l2
end

local function fasten(e, c, socks)
    local root = c.RootComponent
    if not (root and root:IsValid()) then return end
    local parent = root:GetAttachParent()
    if parent and parent:IsValid() then e.fast = true return end
    local base, owner = baseOf(socks[1])
    local other = base and baseOf(socks[2])
    if not (other and other:GetAddress() == base:GetAddress()) then return end
    local tf = base:K2_GetComponentToWorld()
    local first, _, off, l = ordered(c, socks, tf.Rotation)
    if off > CFG.FIT then
        if not e.said then
            e.said = true
            log.warn("mounted: %s hangs on nothing, but its end is %.0f cm from its socket on %s: left as it is", name(c), off, name(owner))
        end
        return
    end
    local was = dist(vec(c:K2_GetActorLocation()), l)
    local at = vec(const(CFG.KML):InverseTransformLocation(tf, l))
    c:K2_AttachToComponent(base, FName("None"), 1, 1, 1, true)
    root:K2_SetRelativeLocationAndRotation(at, { Pitch = 0, Yaw = 0, Roll = 0 }, false, {}, true)
    local p = root:GetAttachParent()
    if not (p and p:IsValid()) then
        if not e.said then log.error("mounted: %s could not be fastened to %s", name(c), name(owner)) end
        e.said = true
        return
    end
    e.fast, e.a = true, first:GetAddress()
    log("mounted: %s hung on nothing with both ends on %s, fastened to it (it lay %.0f cm away)", name(c), name(owner), was)
end

-- The first socket's direction; nil when it cannot be turned (a socket that
-- only gives or takes), or the DLL cannot read it.
local function directionOf(first, second)
    if first.Port.Type ~= 0 or second.Port.Type ~= 0 then return nil end
    local d = native.fieldByte(first, CFG.PORT, CFG.PORT_SIZE, CFG.DIRECTION)
    return d and d <= 2 and d or nil
end

-- The name the other games know the cable by, and whether this player laid it
-- in this session; nil while placed.lua has not named it yet.
local function keyOf(c)
    local pc = c.PersistentActorComponent
    local id = pc and pc:IsValid() and pc.PersistentUniqueId
    if not id or id == 0 then return nil end
    id = tostring(id)
    local mine = props.isOwnNew(id)
    if not (mine or props.isCopy(id)) and placed.fromSave(c) == false then return nil end
    return power.keyOf(c), mine
end

-- True when there is nothing to wait for.
local function direction(e, c, socks)
    local o = socks[1]:GetConnectedSocket()
    if not (o and o:IsValid() and o:GetAddress() == socks[2]:GetAddress()) then
        e.dir = nil         -- let go: what it has once joined again is no player's doing
        return false
    end
    local first, second = socks[1], socks[2]
    if e.a == second:GetAddress() then
        first, second = second, first
    elseif e.a ~= first:GetAddress() then
        first, second = ordered(c, socks, c.RootComponent:K2_GetComponentToWorld().Rotation)
        e.a = first:GetAddress()
    end
    local is = directionOf(first, second)
    if not is then return true end
    local key, mine = keyOf(c)
    if not key then return false end
    local word = tonumber(net.stateValue("mdir", key))
    local was = e.dir
    if was and is ~= was or not was and not word and mine and is ~= 0 then
        -- Turned here; or before the cable had its name, when nobody could be told.
        e.dir = is
        net.send("mdir", key, is)
        log.debug("mounted: %s (%s) turned here, %s -> %d, sent", name(c), key, tostring(was), is)
        return true
    end
    e.dir = is
    if word and word ~= is and word ~= e.refused then
        first:SetSocketDirectionType(word)
        e.dir = directionOf(first, second) or is
        if e.dir == word then
            log.debug("mounted: %s (%s) turned as in the others' games, %d -> %d", name(c), key, is, word)
        else
            e.refused = word
            log.warn("mounted: %s (%s) should be turned to %d as in the others' games, it stays %d", name(c), key, word, e.dir)
        end
    end
    return true
end

local function look(t)
    -- The sockets by the cable they hold: the cable names them only in places
    -- the engine is not told of.
    local held = {}
    for _, s in ipairs(native.all(CFG.SOCKET, native.LIVE_BANNED) or {}) do
        if s:IsValid() then
            local c = s.MountedCable:Get()
            if c and c:IsValid() then
                local a = c:GetAddress()
                local l = held[a]
                if l then l[#l + 1] = s else held[a] = { s } end
            end
        end
    end
    local wait
    for a, e in pairs(cables) do
        local c = native.held(e.c)
        if not c then
            cables[a] = nil
        else
            local socks, settled = held[a], false
            if socks and #socks == 2 then
                local ok, err = pcall(function()
                    if not e.fast then fasten(e, c, socks) end
                    settled = direction(e, c, socks)
                end)
                if not ok then
                    settled = true
                    if not e.failed then log.error("mounted: %s", tostring(err)) end
                    e.failed = true
                end
            end
            -- What it is on may still be fastened itself (a world just loaded).
            local young = t - e.at < CFG.YOUNG
            if young or not settled then wait = math.min(wait or CFG.LATE, young and CFG.CHECK or CFG.LATE) end
        end
    end
    nextLook = wait and t + wait or math.huge
end

function M.tick()
    if not native.liveOn then return end
    local t = now()
    if not follower then
        follower = native.follow(CFG.CLASS)
        if not follower then return end
        for _, c in ipairs(native.all(CFG.CLASS, native.LIVE_BANNED) or {}) do add(c, t) end
        dirty = true
    end
    for _, c in ipairs(native.made(follower)) do
        add(c, t)
        dirty = true
    end
    -- A word came, or was noted for a newcomer (drift.lua): net.lua keeps the
    -- fold of them all, so asking costs nothing.
    local _, x = net.stateDigest("mdir")
    if x ~= words then words, dirty = x, true end
    if not dirty and t < nextLook then return end
    dirty = false
    if next(cables) == nil then nextLook = math.huge return end
    look(t)
end

-- gameev.lua: the game said that a socket was joined, let go or turned.
function M.soon() dirty = true end

-- Nothing to do with the line itself: its word is in net.lua's store, and the
-- next tick sees that.
function M.handle(msg) return msg[1] == "mdir" end

function M.init(netModule, logFn)
    net, log = netModule, log.of(logFn)
    power, props, placed = require("power"), require("props"), require("placed")
end

function M.reset()
    for _, e in pairs(cables) do native.unhold(e.c) end
    follower, cables, dirty, nextLook, words = nil, {}, false, -100, nil
end

return M
