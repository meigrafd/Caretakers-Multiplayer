-- The photo drone. Flying it possesses the drone pawn while the character
-- stands where it was (main.lua keeps sending the character). The flier sends
-- the drone's meshes once (relative to the drone) and its place every frame;
-- the other games draw the same meshes on that player's puppet, placed in
-- world space, and take them away when the drone has been silent a while.
-- Several players may fly at once: everything received is kept per sender
-- (msg.from) and drawn on that sender's puppet.
local M = {}
local crumb = require("crumb")
local log = require("log")
local net, localPC, now

local MESH_CLASS = "/Script/Engine.MeshComponent"
local SKEL_CLASS = "/Script/Engine.SkeletalMeshComponent"
local STATIC_CLASS = "/Script/Engine.StaticMeshComponent"
local KML = "/Script/Engine.Default__KismetMathLibrary"
-- Silent this long, a drone is taken away. 0.6 s until there were more than
-- two players: the places wait in the tick's backlog (inbox.lua), and with seven
-- players' traffic a wait above the limit took the meshes away and built them
-- again at the next place.
local LIST_KEEPALIVE, SILENT_SECONDS = 3, 1.5

local function pathOf(o) return o:GetFullName():match("%S+%s+(%S+)") end
local function f1(v) return string.format("%.1f", v or 0) end
-- Pitch as UE4SS 4 names it, whatever PITCH_FIX says (that switch guards the boat).
local function pitchOf(r) return r.pitch or r.Pitch or 0 end
local function rot(p, y, r) return { pitch = p, Pitch = p, Yaw = y, Roll = r } end

local leaveHooked = false
local playerLeft

function M.init(netModule, logFn, localPCFn, nowFn)
    net, log, localPC, now = netModule, log.of(logFn), localPCFn, nowFn
    if not leaveHooked and M.peers then
        leaveHooked = true
        M.peers.onLeave(function(slot) playerLeft(slot) end)
    end
end

function M.isDrone(pawn)
    return pawn:GetClass():GetFName():ToString():find("Drone", 1, true) ~= nil
end

-- Flying.
local listFor, list, listSentAt = nil, nil, -100

local function meshList(pawn)
    local kml = StaticFindObject(KML)
    local t = pawn:GetTransform()
    local out = {}
    for _, e in ipairs(pawn:K2_GetComponentsByClass(StaticFindObject(MESH_CLASS)) or {}) do
        pcall(function()
            local c = e.get and e:get() or e
            if not c:IsVisible() then return end
            local kind, asset
            if c:IsA(StaticFindObject(SKEL_CLASS)) then
                kind, asset = "K", c:GetSkinnedAsset()
            elseif c:IsA(StaticFindObject(STATIC_CLASS)) then
                kind, asset = "S", c.StaticMesh
            end
            if not (kind and asset and asset:IsValid()) then return end
            local l = kml:InverseTransformLocation(t, c:K2_GetComponentLocation())
            local r = kml:InverseTransformRotation(t, c:K2_GetComponentRotation())
            local s = c:K2_GetComponentScale()
            out[#out + 1] = table.concat({ kind, pathOf(asset), f1(l.X), f1(l.Y), f1(l.Z), f1(pitchOf(r)), f1(r.Yaw), f1(r.Roll),
                string.format("%.3f", s.X), string.format("%.3f", s.Y), string.format("%.3f", s.Z) }, ",")
        end)
    end
    return table.concat(out, ";")
end

-- Called every frame from the position sending while the own pawn is a drone.
function M.send(pawn)
    local addr = pawn:GetAddress()
    if listFor ~= addr then
        listFor, list = addr, meshList(pawn)
        if log.debugOn then
            log.debug("drone: %s, parts %s", pawn:GetClass():GetFName():ToString(), list == "" and "-" or list:gsub("[^;]*/([^/.,]+)%.[^;]*", "%1"))
        end
    end
    if list ~= "" and now() - listSentAt >= LIST_KEEPALIVE then
        listSentAt = now()
        net.send("dronm", list)
    end
    local l, r = pawn:K2_GetActorLocation(), pawn:K2_GetActorRotation()
    net.send("dron", f1(l.X), f1(l.Y), f1(l.Z), f1(pitchOf(r)), f1(r.Yaw), f1(r.Roll))
end

function M.stopped()
    if listFor then listFor, listSentAt = nil, -100 end
end

-- Drawing at the other games. slot -> what that player's drone is:
--   wanted    the mesh list last received
--   shown     the components made for it: list of { comp, path, rel loc, rel rot }
--             (comp kept, P19; looked up by path when no longer valid)
--   shownFor  address of the puppet they were made on
--   missing   a part could not be built: its mesh was not loaded
--   target    the place last received, heardAt when
local drones = {}
-- Meshes and parts are holds (native.hold): a mesh nothing holds any more is
-- unloaded, a part goes with its puppet; IsValid on either once freed is an
-- access violation past every pcall.
local native = require("native")
local cache = native.heldMap()      -- mesh path -> mesh, held
local partEntry = native.heldFields("comp")
local kmlObj

local function droneOf(slot)
    local d = drones[slot]
    if not d then
        d = { wanted = nil, shown = {}, shownFor = nil, target = nil, heardAt = -100 }
        drones[slot] = d
    end
    return d
end

-- canLoad: only from the tick (a mesh list being handled). The meshes are
-- built from the frame hook, where LoadAsset flushes async loading and has
-- crashed the game (anim.lua); there a mesh is only looked up.
local function load(path, canLoad)
    local o = cache[path]
    if o then return o end
    o = StaticFindObject(path)
    if not (o and o:IsValid()) and canLoad then
        local ok, l = pcall(LoadAsset, path)
        o = ok and l or nil
    end
    if o and o:IsValid() then cache[path] = o return o end
end

local IDENTITY = { Translation = { X = 0, Y = 0, Z = 0 }, Rotation = { X = 0, Y = 0, Z = 0, W = 1 }, Scale3D = { X = 1, Y = 1, Z = 1 } }

local function partOf(s)
    local c = s.comp
    if c then return c end
    c = StaticFindObject(s.path)
    if c and c:IsValid() then
        s.comp = c
        return c
    end
    s.comp = nil
end

local function clear(d)
    for _, s in ipairs(d.shown) do
        local c = partOf(s)
        -- The owner as the argument: given anything else UE refuses ("May not destroy component").
        if c then pcall(function() c:K2_DestroyComponent(c:GetOwner()) end) end
    end
    d.shown = {}
    d.placedTarget, d.placedOn = nil, nil
end

-- The player has gone (before its puppet is destroyed); the slot may be the
-- next player's.
playerLeft = function(slot)
    local d = drones[slot]
    if not d then return end
    pcall(clear, d)
    drones[slot] = nil
end

local function build(slot, d, puppet)
    clear(d)
    d.missing = nil
    d.shownFor = puppet:GetAddress()
    local shown = d.shown
    for entry in (d.wanted or ""):gmatch("[^;]+") do
        local ok, err = pcall(function()
            local kind, asset, lx, ly, lz, rp, ry, rr, sx, sy, sz = entry:match(
                "^(%a),([^,]+),([^,]+),([^,]+),([^,]+),([^,]+),([^,]+),([^,]+),([^,]+),([^,]+),([^,]+)$")
            if not kind then return end
            local mesh = load(asset, false)
            -- Not loaded (any more): the next mesh list loads it and has
            -- the drone built again (M.handle).
            if not mesh then d.missing = true log.warn("drone: cannot find %s", asset) return end
            local c = puppet:AddComponentByClass(StaticFindObject(kind == "K" and SKEL_CLASS or STATIC_CLASS), true, IDENTITY, false)
            if kind == "K" then c:SetSkeletalMeshAsset(mesh) else c:SetStaticMesh(mesh) end
            pcall(function() c:SetCollisionEnabled(0) end)
            c:SetAbsolute(true, true, true)
            c:SetWorldScale3D({ X = tonumber(sx), Y = tonumber(sy), Z = tonumber(sz) })
            shown[#shown + 1] = partEntry({ comp = c, path = pathOf(c), loc = { X = tonumber(lx), Y = tonumber(ly), Z = tonumber(lz) },
                rot = rot(tonumber(rp), tonumber(ry), tonumber(rr)) })
        end)
        if not ok then log.error("drone error: %s", tostring(err)) end
    end
    log.debug("drone: %d parts on the puppet for player %d", #shown, slot)
end

function M.handle(msg)
    if msg[1] ~= "dronm" and msg[1] ~= "dron" then return false end
    local slot = msg.from
    -- Only a player of the session has a puppet to draw on.
    if not slot or (M.peers and not M.peers.find(slot)) then return true end
    if msg[1] == "dronm" then
        local d = droneOf(slot)
        local changed = msg[3] ~= d.wanted
        if changed then d.wanted, d.shownFor = msg[3], nil end
        -- The meshes are loaded here, in the tick, for build to find. Also for
        -- a list already known while parts are not shown: when the drone was
        -- taken away nothing held its meshes any more and the engine may have
        -- unloaded them, or a load failed the first time. The list comes
        -- again every few seconds, so this is the retry.
        if changed or d.missing or #d.shown == 0 then
            local all = true
            for entry in (msg[3] or ""):gmatch("[^;]+") do
                local asset = entry:match("^%a,([^,]+),")
                if asset and not load(asset, true) then
                    all = false
                    -- Said once per list, not with every repeat of it.
                    if changed then log.warn("drone: cannot load %s", asset) end
                end
            end
            -- Built without some part: built again now that all are loaded
            -- (not while one still fails: that built it anew every list).
            if d.missing and all then d.missing, d.shownFor = nil, nil end
        end
        return true
    end
    local d = droneOf(slot)
    local n = {}
    for i = 3, 8 do n[#n + 1] = tonumber(msg[i]) or 0 end
    d.target = { loc = { X = n[1], Y = n[2], Z = n[3] }, rot = rot(n[4], n[5], n[6]) }
    d.heardAt = now()
    return true
end

local function frameOne(slot, d, t)
    if t - d.heardAt > SILENT_SECONDS then
        if #d.shown > 0 then
            clear(d)
            d.shownFor = nil
        end
        return
    end
    if not (d.target and d.wanted) then return end
    -- The place only changes with a dron line (30 a second): a frame with the
    -- same target on the same puppet has nothing to do, and no game call is
    -- made (P19). The puppet is the same while peers keeps the same object.
    local p = M.peers and M.peers.find(slot)
    if d.target == d.placedTarget and d.shownFor ~= nil and p and p.puppet == d.placedOn and d.placedOn ~= nil then return end
    local puppet = M.peers and M.peers.puppet(slot)
    if not puppet then return end
    if d.shownFor ~= puppet:GetAddress() then
        -- A crash crumb (crumb.lua): the drone is built on the puppet from the
        -- frame hook, a few components spawned at once.
        local crumbed = crumb.at("drone is built for player " .. tostring(slot))
        -- Under pcall so an error still closes the crumb (an open one reads as
        -- a crash); the error goes on to frameOne's caller as before.
        local okB, errB = pcall(build, slot, d, puppet)
        if crumbed then crumb.close() end
        if not okB then error(errB, 0) end
    end
    if not (kmlObj and kmlObj:IsValid()) then kmlObj = StaticFindObject(KML) end
    local kml = kmlObj
    local tr = kml:MakeTransform(d.target.loc, d.target.rot, { X = 1, Y = 1, Z = 1 })
    for _, s in ipairs(d.shown) do
        local c = partOf(s)
        if c then
            c:K2_SetWorldLocationAndRotation(kml:TransformLocation(tr, s.loc), kml:TransformRotation(tr, s.rot), false, {}, true)
        end
    end
    d.placedTarget, d.placedOn = d.target, p and p.puppet
end

-- Every rendered frame (main's frame callback, next to the puppets): each
-- flying player's drone on that player's puppet, placed again only when a new
-- place came. One player's error does not stop the others.
function M.frame()
    local t = now()
    for slot, d in pairs(drones) do
        local ok, err = pcall(frameOne, slot, d, t)
        -- Folded per player (faults.lua): not a log line every frame.
        if not ok then require("faults").fold("drone:" .. tostring(slot), string.format("drone error (player %s)", tostring(slot)), err) end
    end
end

function M.reset()
    for _, d in pairs(drones) do pcall(clear, d) end
    drones = {}
    listFor, list, listSentAt = nil, nil, -100
end

return M
