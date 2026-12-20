-- The route a player is laying a mounted cable along (Update 8), shown to the
-- others: green while it can be built, red when it cannot (longer than 50 m).
-- User 2026-12-17: "this laying mode the guests should see too".
--
-- Read live 2026-12-17 (user's game): while a player lays, the game draws the
-- route as a tube in a ProceduralMeshComponent on the player's character
-- (section 0: rings of 10 sides, about 6 cm round, 45 rings for a short
-- route, 81 over 50 m), the component in world place with the vertices
-- relative to it. Its material is a MaterialInstanceDynamic of
-- FX_DissolveWireframe_Mat whose "Color" is green (0.02, 1, 0) or red
-- (1, 0, 0.01). With no route the section is gone. The game's laying code
-- (UVoyageMountedCableLocationGenerator) shows nothing of the route to
-- Lua; the mesh is all there is.
--
--   cpv|<frame>|<r,g,b>|<sides>|<radius>|<x,y,z;dx,dy,dz;...>
--   cpvx                                  the route is gone (built or let go)
--
-- The DLL reads the mesh straight from the engine's arrays and takes it back
-- to one point a ring (native.tubeRead, native/src/tube.hpp), a few
-- microseconds; here the points go into the frame of the boat under the
-- route (<frame>: the boat keyed as power.lua keys things) or the world ("-"),
-- in whole cm, each point after the first as the step from the one before.
-- Sent when it changed, at most every CFG.EVERY s; reliable (a line this long
-- goes reliable anyway), so the last one is the route the others keep.
--
-- The others draw it in a ProceduralMeshComponent of their own on the
-- player's puppet, fastened to their boat at the boat's own place, so it
-- goes with the boat without a word more; the DLL makes the tube
-- (native.tubeDraw), with the game's material and the sender's colour.
local log = require("log")
local native = require("native")
local xform = require("xform")
local net, props, power, peers, localPC

local M = {}
local CFG = {
    ENABLED = true,
    EVERY = 0.2,         -- s between two looks at the own route (and sends)
    FIND_EVERY = 1,      -- s between two searches for the own mesh without the DLL's news
    RETRY = 1,           -- s between two tries to draw a route whose player or boat is not here yet
    MESH = "/Script/ProceduralMeshComponent.ProceduralMeshComponent",
    MATERIAL = "/Game/Materials/Crafting/FX_DissolveWireframe_Mat.FX_DissolveWireframe_Mat",
    COLOR = "Color",
    GREEN = "0.02,1.00,0.00",   -- the game's colour of a route that can be built
    MAX_SIDES = 64,
    MAX_RADIUS = 100,
    IDENTITY = { Translation = { X = 0, Y = 0, Z = 0 }, Rotation = { X = 0, Y = 0, Z = 0, W = 1 }, Scale3D = { X = 1, Y = 1, Z = 1 } },
}
M.CFG = CFG

local function now() return os.clock() end

-- The meshes and materials are holds (native.hold): a mesh goes with its
-- character or puppet, and IsValid on it once freed is an access violation
-- past every pcall. A held field reads nil once it is gone.
local ownEntry = native.heldFields("mesh")
local viewEntry = native.heldFields("mesh", "mid")
-- Sender: the own character's mesh and what was sent last.
local own = ownEntry({ pawn = nil, at = -100, found = -100, sent = nil, follower = nil, failed = nil })
-- Receiver: player id -> { want = the last route, mesh, mid, frame, color, drawn }
local views = {}
local lastRetry = -100

local function valid(o) return o ~= nil and o:IsValid() end

-- The own laying mesh: the newest the DLL heard of on the own character, or a
-- look at the character's components now and then without the DLL's news.
local function ownMesh()
    local pc = localPC and localPC()
    local pawn = pc and valid(pc) and pc.Pawn
    if not valid(pawn) then return nil end
    -- By address: each read of Pawn is a new Lua object of the same actor.
    local pa = pawn:GetAddress()
    if own.pawn ~= pa then own.pawn, own.mesh, own.found, own.color = pa, nil, -100, nil end
    if own.follower == nil then own.follower = native.follow(CFG.MESH) or false end
    if own.follower then
        for _, c in ipairs(native.made(own.follower)) do
            local okO, o = pcall(function() return c:GetOwner():GetAddress() end)
            if okO and o == pa then own.mesh = c end
        end
    end
    local m = own.mesh
    if m then return m end
    if own.follower and own.found > -100 then return nil end
    if now() - own.found < CFG.FIND_EVERY then return nil end
    own.found = now()
    for _, e in ipairs(pawn:K2_GetComponentsByClass(StaticFindObject(CFG.MESH)) or {}) do
        local c = e
        pcall(function() c = e:get() end)
        if valid(c) then own.mesh = c end
    end
    return own.mesh
end

-- The points (component frame) as a line in the frame: the boat under the
-- middle of the route, or the world.
local function lineOf(mesh, packed, n)
    local tf = xform.read(mesh:K2_GetComponentToWorld(), {})
    if not tf then return nil end
    local world = {}
    for i = 1, n do
        local x, y, z = string.unpack("<fff", packed, (i - 1) * 12 + 1)
        world[i] = { xform.location(tf, x, y, z) }
    end
    local mid = world[(n + 1) // 2]
    local frame, btf = "-", nil
    local b = props.boatAt and props.boatAt({ X = mid[1], Y = mid[2], Z = mid[3] })
    if b then
        local okK, key = pcall(power.keyOf, b)
        btf = okK and key and xform.read(b:GetTransform(), {})
        if btf then frame = key end
    end
    local parts, px, py, pz = {}, 0, 0, 0
    for i = 1, n do
        local x, y, z = world[i][1], world[i][2], world[i][3]
        if btf then x, y, z = xform.inverseLocation(btf, x, y, z) end
        x, y, z = math.floor(x + 0.5), math.floor(y + 0.5), math.floor(z + 0.5)
        parts[i] = string.format("%d,%d,%d", x - px, y - py, z - pz)
        px, py, pz = x, y, z
    end
    return frame, table.concat(parts, ";")
end

-- The route's colour as "r,g,b", or nil while the mesh has no material in its
-- slot: the game showed none for a moment, one look after a route was first
-- sent (host's log 2026-12-20, 00:13:16). The null material was asked for its
-- colour all the same, which wrote a pcall error line, and the route went out
-- as green whatever it was.
local function colorOf(mesh)
    local m = mesh:GetMaterial(0)
    if not valid(m) then return nil end
    local okC, c = pcall(function()
        local v = m:K2_GetVectorParameterValue(FName(CFG.COLOR))
        return string.format("%.2f,%.2f,%.2f", v.R, v.G, v.B)
    end)
    return okC and c or nil
end

local function gone()
    own.color = nil
    if own.sent then
        net.sendSure("cpvx")
        own.sent = nil
    end
end

local function look()
    if not (native.tubeOn and net.me) then return end
    if now() - own.at < CFG.EVERY then return end
    own.at = now()
    local mesh = ownMesh()
    if not mesh then return gone() end
    local sides, radius, packed = native.tubeRead(mesh)
    if not sides then
        if radius and own.failed ~= radius then
            own.failed = radius
            log.debug("layview: the own route is not read: %s", radius)
        end
        return gone()
    end
    local n = #packed // 12
    if n < 2 then return gone() end
    local frame, line = lineOf(mesh, packed, n)
    if not frame then return end
    -- Read once a look (it was read for the comparison and again for the
    -- send). A route whose colour cannot be read keeps the one it had.
    local color = colorOf(mesh) or own.color or CFG.GREEN
    own.color = color
    local text = table.concat({ frame, color, tostring(sides), string.format("%.1f", radius), line }, "|")
    if text == own.sent then return end
    if not own.sent then log.debug("layview: own route sent (%d points, %s)", n, frame == "-" and "in the world" or "on " .. frame) end
    own.sent = text
    net.send("cpv", frame, color, tostring(sides), string.format("%.1f", radius), line)
end

-- Receiver ---------------------------------------------------------------

local function hide(v)
    local m = v.mesh
    if m then pcall(function() m:ClearAllMeshSections() end) end
    v.drawn = nil
end

-- The view's mesh on the player's puppet, made once a puppet.
local function meshFor(v, puppet)
    local m = v.mesh
    if m and v.mid and v.puppet == puppet:GetAddress() then return m end
    v.mesh, v.mid, v.frame, v.color, v.puppet = nil, nil, nil, nil, puppet:GetAddress()
    local mat = StaticFindObject(CFG.MATERIAL)
    if not valid(mat) then return nil, "the game's preview material is not loaded" end
    local c = puppet:AddComponentByClass(StaticFindObject(CFG.MESH), true, CFG.IDENTITY, false)
    if not valid(c) then return nil, "no mesh made" end
    pcall(function() c:SetCollisionEnabled(0) end)
    pcall(function() c:SetCastShadow(false) end)
    local mid = c:CreateDynamicMaterialInstance(0, mat, FName("None"))
    if not valid(mid) then return nil, "no material made" end
    v.mesh, v.mid = c, mid
    return c
end

local function draw(id)
    local v = views[id]
    local w = v and v.want
    if not w then return true end
    local puppet = peers.puppet(id)
    if not puppet then return false end
    local frameActor
    if w.frame ~= "-" then
        frameActor = power.resolveKey(w.frame)
        if not valid(frameActor) then return false end
    end
    local mesh, why = meshFor(v, puppet)
    if not mesh then
        if v.said ~= why then
            v.said = why
            log.debug("layview: player %s's route not drawn: %s", tostring(id), why)
        end
        return false
    end
    if v.frame ~= w.frame then
        if frameActor then
            mesh:K2_AttachToComponent(frameActor.RootComponent, FName("None"), 2, 2, 2, false)
        else
            mesh:K2_DetachFromComponent(1, 1, 1, false)
            mesh:K2_SetWorldLocationAndRotation({ X = 0, Y = 0, Z = 0 }, { Pitch = 0, Yaw = 0, Roll = 0 }, false, {}, true)
        end
        v.frame = w.frame
    end
    if v.color ~= w.color then
        local mid = v.mid
        if not mid then return false end
        mid:SetVectorParameterValue(FName(CFG.COLOR), { R = w.r, G = w.g, B = w.b, A = 1 })
        v.color = w.color
    end
    local ok, err = native.tubeDraw(mesh, w.sides, w.radius, w.line)
    if not ok then
        -- The DLL leaves the tube it drew before. The host's last route as a
        -- hose was built (a point or two at its socket) drew nothing, and the
        -- route before it stood green on the wall in the guest's game where
        -- the hose was built (user 2026-12-18, guest log 04:05:30).
        if v.drawn then hide(v) end
        if v.said ~= err then
            v.said = err
            log.debug("layview: player %s's route not drawn: %s", tostring(id), tostring(err))
        end
        return true -- this route will not draw; the next one may
    end
    if not v.drawn then log.debug("layview: player %s's route shown (%s)", tostring(id), w.frame == "-" and "in the world" or "on " .. w.frame) end
    v.drawn, v.said = true, nil
    return true
end

local function onRoute(msg)
    local id = tonumber(msg.from)
    if not id then return end
    local sides, radius = tonumber(msg[5]), tonumber(msg[6])
    local r, g, b = (msg[4] or ""):match("^([%d%.]+),([%d%.]+),([%d%.]+)$")
    local line = msg[7]
    if not (msg[3] and sides and radius and r and type(line) == "string") then return end
    if sides < 3 or sides > CFG.MAX_SIDES or sides % 1 ~= 0 or not (radius > 0 and radius <= CFG.MAX_RADIUS) then return end
    local v = views[id] or viewEntry({})
    views[id] = v
    v.want = { frame = msg[3], color = msg[4], r = tonumber(r), g = tonumber(g), b = tonumber(b), sides = sides, radius = radius, line = line }
    v.waiting = not draw(id)
end

local function onGone(msg)
    local id = tonumber(msg.from)
    local v = id and views[id]
    if not v then return end
    v.want, v.waiting = nil, nil
    hide(v)
end

function M.tick()
    if not CFG.ENABLED then return end
    look()
    if now() - lastRetry >= CFG.RETRY then
        lastRetry = now()
        for id, v in pairs(views) do
            if v.waiting then v.waiting = not draw(id) end
        end
    end
end

function M.handle(msg)
    local kind = msg[1]
    if kind ~= "cpv" and kind ~= "cpvx" then return false end
    if not CFG.ENABLED then return true end
    local ok, err = pcall(kind == "cpv" and onRoute or onGone, msg)
    if not ok then log.error("layview: %s", tostring(err)) end
    return true
end

function M.init(netModule, logFn, localPCFn)
    net, log, localPC = netModule, log.of(logFn), localPCFn
    props, power, peers = require("props"), require("power"), require("peers")
end

function M.reset()
    own = ownEntry({ pawn = nil, at = -100, found = -100, sent = nil, follower = nil, failed = nil })
    views, lastRetry = {}, -100
end

return M
