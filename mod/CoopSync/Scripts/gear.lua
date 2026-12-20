-- What the player wears on the body (the backpack: a skeletal mesh following
-- the character's skeleton, added to the pawn at run time). The sender lists
-- the pawn's visible meshes beyond the fixed ones and sends them when they
-- change; the other game puts the same meshes on the puppet, skeletal ones
-- driven by the puppet's own skeleton.
--
-- Up to eight players: the list goes to every other player, and each sender's
-- list is kept and shown on its own puppet (worn[msg.from]).
local M = {}
local log = require("log")
local assets = require("assets")
local anim = require("anim")
-- Dead objects answer false without a line in the report log (see alive.lua).
local alive = require("alive")
-- The kept actors and the layer are holds (native.hold): shots.lua, zap.lua
-- and anim.lua read them every tick or frame, and a weapon put away, dropped
-- or gone with the world is freed in between; IsValid on it then is an access
-- violation past every pcall. A held field reads nil once it is gone.
local native = require("native")
native.heldFields("handActor", "handLayerClass", "handLayerInst")(M)
local net, localPC, now, puppetFn

-- The list is said again to a player whose puppet has just been made here (it
-- joined, or a new world) and to one that says "ready", so the keepalive is
-- only a last resort. It was 10 s: the list is several kB in one line, and the
-- host passes every player's on to all the others.
local POLL_SECONDS, KEEPALIVE = 1, 60
-- The crowbar is always there but hidden until held; visible it is sent.
local FIXED = { CharacterMesh0 = true, SK_Head = true, SK_LeftArm = true, SK_RightArm = true, SK_Foot = true }
local KML = "/Script/Engine.Default__KismetMathLibrary"
local weaponPaths = {}
local MESH_CLASS = "/Script/Engine.MeshComponent"
local SKEL_CLASS = "/Script/Engine.SkeletalMeshComponent"
local STATIC_CLASS = "/Script/Engine.StaticMeshComponent"

local lastPoll, lastSent, sent = -100, -100, nil
local sentLayer, sentPose = nil, nil   -- the arm pose fields sent with `sent`
-- slot -> what that player wears:
--   wanted     the list it last sent
--   shownFor   address of the puppet the list was put on, shownList that list
--   added      entry -> path of the component added to the puppet for it
--              (true: a body material, set but no component; false: failed)
local worn = {}
-- slot -> true: that player has the list in `sent`. Everyone in the session
-- when it went to all (a player still loading keeps it in inbox.lua's early
-- queue), and whoever got it alone since. Without it the several kB went out
-- once more for every puppet made, also after a new world where all had it.
local told = {}

local function pathOf(o) return o:GetFullName():match("%S+%s+(%S+)") end
-- "-0" and "0" flip while the hand moves, and the list was sent anew each second.
local function noNegZero(s) return (s:gsub("^%-(0%.?0*)$", "%1")) end
local function f1(v) return noNegZero(string.format("%.1f", v or 0)) end
local function f0(v) return noNegZero(string.format("%.0f", v or 0)) end


-- The mesh's materials, so a painted or skinned weapon looks the same (the
-- copies came out in the default colours, 2026-11-18). A material made at
-- run time is not an asset; its parent is sent.
local function matsOf(c)
    local parts = {}
    for i = 0, c:GetNumMaterials() - 1 do
        local m = c:GetMaterial(i)
        if m and m:IsValid() and m:GetClass():GetFName():ToString() == "MaterialInstanceDynamic" then m = m.Parent end
        parts[#parts + 1] = (m and m:IsValid()) and pathOf(m) or "-"
    end
    return table.concat(parts, "+")
end

local function entryOf(c)
    if FIXED[c:GetFName():ToString()] or not c:IsVisible() then return nil end
    local parent = c:GetAttachParent()
    if not (parent and parent:IsValid() and parent:GetFName():ToString() == "CharacterMesh0") then return nil end
    local kind, asset
    if c:IsA(StaticFindObject(SKEL_CLASS)) then
        kind, asset = "K", c:GetSkinnedAsset()
    elseif c:IsA(StaticFindObject(STATIC_CLASS)) then
        kind, asset = "S", c.StaticMesh
    end
    if not (kind and asset and asset:IsValid()) then return nil end
    local l, r, s = c.RelativeLocation, c.RelativeRotation, c.RelativeScale3D
    return table.concat({ kind, pathOf(asset), c:GetAttachSocketName():ToString(), f1(l.X), f1(l.Y), f1(l.Z),
        f1(RotP(r)), f1(r.Yaw), f1(r.Roll), f1(s.X), f1(s.Y), f1(s.Z), matsOf(c) }, ",")
end

-- Everything fastened to the character, at any depth: weapons and tools at
-- a hand or holster bone, the backpack at PowerSocket, modules on the
-- backpack's socket, a scope on a weapon. Each actor's meshes are placed
-- relative to the bone its chain hangs on. Cables are power.lua's.
local EQUIP_CLASS = "/Script/Voyage.VoyageEquipmentActor"

M.CFG = M.CFG or {}
-- Meshes left off the list, by a part of their asset name. The scope's laser
-- beam and its hit dot change length and place every frame the weapon moves:
-- each change was a new list, sent again and built anew on the puppets (502
-- rebuilds in 15 minutes in a guest's log, 2026-12-14), and they took the
-- two places a pass (GEAR_PER_PASS) the weapon's own meshes waited for.
M.CFG.SKIP_MESHES = { "Scope_Beam", "Scope_Laser_Hit" }
local function skipped(asset)
    local name = asset:GetFName():ToString()
    for _, part in ipairs(M.CFG.SKIP_MESHES) do
        if name:find(part, 1, true) then return true end
    end
    return false
end
M.skipped = skipped

local function anchorSocket(a, body)
    -- The attached actor itself can be gone by now: every call on it threw.
    if not alive.of(a) then return nil end
    local c = a.RootComponent
    for _ = 1, 12 do
        -- A piece whose actor is gone keeps a null root, on which the call below
        -- threw into the log (0.2.44); it hangs on nothing.
        if not alive.of(c) then return nil end
        local parent = c:GetAttachParent()
        if not alive.of(parent) then return nil end
        if parent:GetAddress() == body:GetAddress() then return c:GetAttachSocketName():ToString() end
        c = parent
    end
end

M.weaponInHand = false
-- The equipment in a hand socket (shots.lua reads its ammunition), or nil.
M.handPath = nil
-- The actors themselves beside their paths (weaponActors[i] is weaponPaths[i]):
-- shots.lua and zap.lua looked the paths up again, and these paths are not
-- found by the game (13 ms a miss, several a second, 2026-12-14).
M.handActor = nil
-- handHeld: an actor was kept for handPath; handActor nil then means it is
-- gone, and the path is not looked up (a miss costs 13 ms).
M.handHeld = false
M.weaponActors = native.heldMap()

-- The arms' pose for the weapon in the hand (user 2026-12-14: another player's
-- rifle hung low at the hip, never raised to aim). The character's anim
-- blueprint (ABP_Manny_New) takes the arm pose from a layer the equipment
-- brings: AVoyageEquipmentActor::EquipmentAnimationBlueprint, a child of
-- ABP_Equipment_Base, linked into the character's mesh. Only the meshes were
-- copied to the puppet, never that layer. Its class goes with the gear line
-- (anim.setEquip links it on the puppet), and with it the pose type the own
-- linked layer computed (EVoyageEquipmentPoseType: the puppet's layer has no
-- equipment actor to read it from). The own layer instance is kept for
-- anim.lua, which reads its ADSAmount for the pos line's flags.
M.handLayer, M.handLayerClass, M.handLayerInst, M.handPose = nil, nil, nil, nil
local layerLogged = {}
local function handLayer(body, a)
    local cls = a and alive.of(a) and a.EquipmentAnimationBlueprint
    if not (cls and alive.of(cls)) then
        M.handLayer, M.handLayerClass, M.handLayerInst, M.handPose = nil, nil, nil, nil
        return
    end
    M.handLayer, M.handLayerClass = pathOf(cls), cls
    local inst = body:GetLinkedAnimLayerInstanceByClass(cls)
    if not alive.of(inst) then inst = nil end
    M.handLayerInst = inst
    local pose = inst and inst.PoseType
    M.handPose = type(pose) == "number" and string.format("%d", pose) or nil
    if not layerLogged[M.handLayer] then
        layerLogged[M.handLayer] = true
        log.debug("equipment: arm pose %s, own layer %s, pose type %s", M.handLayer:match("[^.]+$") or M.handLayer,
            inst and "found" or "not found", tostring(M.handPose))
    end
end
local function weaponEntries(pawn, out)
    local inHand, handPath, handActor = false, nil, nil
    local actors = native.heldMap()
    local body = pawn.Mesh
    local kml = StaticFindObject(KML)
    local equipCls = StaticFindObject(EQUIP_CLASS)
    local cableCls = StaticFindObject("/Script/Voyage.ModulesConnectCable")
    local attached = {}
    pawn:GetAttachedActors(attached, true, true)
    weaponPaths = {}
    for _, x in ipairs(attached) do
        pcall(function()
            local a = x.get and x:get() or x
            if not a:IsValid() or a.bHidden then return end
            -- Only cables themselves: a stowed cable reel is shown like any crate.
            if cableCls and cableCls:IsValid() and a:IsA(cableCls) then return end
            local socket = anchorSocket(a, body)
            if not socket then return end
            local isEquip = equipCls and a:IsA(equipCls)
            if isEquip then
                weaponPaths[#weaponPaths + 1] = pathOf(a)
                actors[#weaponPaths] = a
            end
            if isEquip and socket:find("hand", 1, true) and not handPath then inHand, handPath, handActor = true, pathOf(a), a end
            local st = body:GetSocketTransform(FName(socket), 0)
            for _, e in ipairs(a:K2_GetComponentsByClass(StaticFindObject(MESH_CLASS)) or {}) do
                pcall(function()
                    local c = e.get and e:get() or e
                    if not c:IsVisible() or c:GetClass():GetFName():ToString():find("Spline", 1, true) then return end
                    local kind, asset
                    if c:IsA(StaticFindObject(SKEL_CLASS)) then
                        kind, asset = "K", c:GetSkinnedAsset()
                    elseif c:IsA(StaticFindObject(STATIC_CLASS)) then
                        kind, asset = "S", c.StaticMesh
                    end
                    if not (kind and asset and asset:IsValid()) or skipped(asset) then return end
                    local l = kml:InverseTransformLocation(st, c:K2_GetComponentLocation())
                    local r = kml:InverseTransformRotation(st, c:K2_GetComponentRotation())
                    -- Scale relative to the bone: the badge's world scale sat
                    -- at 1.25 and flipped between 1.2 and 1.3 each second.
                    local s, bs = c:K2_GetComponentScale(), st.Scale3D
                    local function rs(v, b0) return string.format("%.2f", v / ((b0 and b0 ~= 0) and b0 or 1)) end
                    -- Whole cm and degrees: read while the hand moves, tenths
                    -- changed every second and the list was sent anew each time.
                    out[#out + 1] = table.concat({ kind, pathOf(asset), socket, f0(l.X), f0(l.Y), f0(l.Z),
                        f0(RotP(r)), f0(r.Yaw), f0(r.Roll), rs(s.X, bs.X), rs(s.Y, bs.Y), rs(s.Z, bs.Z), matsOf(c) }, ",")
                end)
            end
        end)
    end
    M.weaponPaths, M.weaponActors = weaponPaths, actors
    M.weaponInHand, M.handPath, M.handActor, M.handHeld = inHand, handPath, handActor, handActor ~= nil
    local okL, errL = pcall(handLayer, body, handActor)
    if not okL then
        M.handLayer, M.handLayerClass, M.handLayerInst, M.handPose = nil, nil, nil, nil
        log.debug("equipment: arm pose of the weapon not read: %s", tostring(errL))
    end
end

-- The body to read: main.lua sets it (the character, also while a drone is flown).
M.body = function() return localPC().Pawn end

local function ownList()
    local pawn = M.body()
    if not (pawn and pawn:IsValid()) then return nil end
    local out = {}
    for _, e in ipairs(pawn:K2_GetComponentsByClass(StaticFindObject(MESH_CLASS)) or {}) do
        local c = e.get and e:get() or e
        local ok, entry = pcall(entryOf, c)
        if ok and entry then out[#out + 1] = entry end
    end
    local okW, errW = pcall(weaponEntries, pawn, out)
    if not okW then log.error("equipment: weapon error %s", tostring(errW)) end
    -- The body's paint: the materials on the character mesh.
    pcall(function()
        local body = pawn.Mesh
        for i = 0, body:GetNumMaterials() - 1 do
            local m = body:GetMaterial(i)
            if m and m:IsValid() then out[#out + 1] = "M," .. i .. "," .. pathOf(m) end
        end
    end)
    table.sort(out)
    return table.concat(out, ";")
end

local function removeAdded(path)
    if type(path) ~= "string" then return end
    local c = StaticFindObject(path)
    -- The owner as the argument: given anything else UE refuses ("May not destroy component").
    if c and c:IsValid() then pcall(function() c:K2_DestroyComponent(c:GetOwner()) end) end
end

local IDENTITY = { Translation = { X = 0, Y = 0, Z = 0 }, Rotation = { X = 0, Y = 0, Z = 0, W = 1 }, Scale3D = { X = 1, Y = 1, Z = 1 } }

-- An asset for a piece, loaded in the background (assets.lua). The second
-- value is true while it is on its way: the piece waits for the next poll.
local function asset(path)
    local a = assets.want(path)
    if a and a:IsValid() then return a end
    return nil, assets.pending(path)
end

local WAIT = "wait"   -- addOne: an asset is still loading, try the piece again

local function setMaterial(puppet, entry)
    local i, path = entry:match("^M,(%d+),(.+)$")
    if not i then return false end
    local m, coming = asset(path)
    if coming then return WAIT end
    -- A material made at run time (a painted copy) is not an asset; the
    -- puppet keeps the default for that slot.
    if m and m:IsValid() then anim.mesh(puppet):SetMaterial(tonumber(i), m) end
    return true
end

local function addOne(puppet, entry)
    -- A body material counts as done (true): left as not added, every one of
    -- them was set again each time anything in the list changed.
    local set = setMaterial(puppet, entry)
    if set then return set end
    local kind, meshPath, socket, lx, ly, lz, rp, ry, rr, sx, sy, sz, mats = entry:match(
        "^(%a),([^,]+),([^,]*),([^,]+),([^,]+),([^,]+),([^,]+),([^,]+),([^,]+),([^,]+),([^,]+),([^,]+),?([^,]*)$")
    if not kind then return end
    -- The mesh and its materials first, all asked for at once: the component
    -- is made only when everything it shows is in.
    local mesh, coming = asset(meshPath)
    local materials = {}
    for mp in (mats or ""):gmatch("[^+]+") do
        local m, onItsWay = false, false
        if mp ~= "-" then m, onItsWay = asset(mp) end
        materials[#materials + 1] = m or false
        coming = coming or onItsWay
    end
    if coming then return WAIT end
    if not mesh then log.warn("equipment: cannot find %s", meshPath) return end
    local body = anim.mesh(puppet)
    local c = puppet:AddComponentByClass(StaticFindObject(kind == "K" and SKEL_CLASS or STATIC_CLASS), true, IDENTITY, false)
    if kind == "K" then c:SetSkeletalMeshAsset(mesh) else c:SetStaticMesh(mesh) end
    c:K2_AttachToComponent(body, FName(socket), 0, 0, 0, false)
    c:K2_SetRelativeLocationAndRotation({ X = tonumber(lx), Y = tonumber(ly), Z = tonumber(lz) },
        Rot(tonumber(rp), tonumber(ry), tonumber(rr)), false, {}, true)
    c:SetRelativeScale3D({ X = tonumber(sx), Y = tonumber(sy), Z = tonumber(sz) })
    pcall(function() c:SetCollisionEnabled(0) end)
    for slot, m in ipairs(materials) do
        if m then pcall(function() c:SetMaterial(slot - 1, m) end) end
    end
    -- Worn meshes share the body's skeleton; a weapon at a bone has its own.
    if kind == "K" and socket == "None" then pcall(function() c:SetLeaderPoseComponent(body, false, false) end) end
    log.debug("equipment: %s on the puppet", meshPath:match("[^.]+$"))
    return pathOf(c)
end

-- New pieces put on per call: each one is a mesh load (LoadAsset) and a new
-- component, and a newcomer's whole outfit (or seven at once after a world
-- load) in one tick was a stall per puppet (P6). The rest follow in the next
-- polls, a second apart.
local GEAR_PER_PASS = 2

-- One player's list (w = worn[slot]) on that player's puppet.
local function showOnPuppet(w, puppet)
    local wanted = w.wanted
    if not (wanted and puppet and puppet:IsValid()) then return end
    local addr = puppet:GetAddress()
    if w.shownFor == addr and w.shownList == wanted then return end
    -- Going on with a list left half done (GEAR_PER_PASS), or a new list.
    local resume = w.shownFor == addr and w.resume == wanted
    if w.shownFor ~= addr then w.added = {} end
    w.shownFor, w.shownList, w.resume = addr, wanted, nil
    local added = w.added
    -- A piece that could not be put on is tried again with the next list, as
    -- before; not again in every pass of the same one.
    if not resume then
        for entry, path in pairs(added) do
            if path == false then added[entry] = nil end
        end
    end
    -- Only what changed is swapped: rebuilding everything each time flickered.
    local want = {}
    for entry in wanted:gmatch("[^;]+") do want[entry] = true end
    for entry, path in pairs(added) do
        if not want[entry] then if path then removeAdded(path) end added[entry] = nil end
    end
    local n = 0
    for entry in pairs(want) do
        if added[entry] == nil then
            if n >= GEAR_PER_PASS then
                -- Not all on yet: the list counts as shown only when they are.
                w.shownList, w.resume = nil, wanted
                break
            end
            n = n + 1
            local ok, res = pcall(addOne, puppet, entry)
            if not ok then log.error("equipment error: %s", tostring(res)) end
            if ok and res == WAIT then
                -- Still loading: the list is not shown yet, the next poll goes on.
                -- Asking cost nothing, so it does not count as a piece put on.
                w.shownList, w.resume = nil, wanted
                n = n - 1
            else
                added[entry] = (ok and res) or false
            end
        end
    end
end

function M.tick()
    if now() - lastPoll < POLL_SECONDS then return end
    lastPoll = now()
    local list = ownList()
    -- The arm pose layer and its pose type as two more fields (an older
    -- game reads only the list).
    local layer, pose = M.handLayer or "-", M.handPose or "-"
    if list and (list ~= sent or layer ~= sentLayer or pose ~= sentPose or now() - lastSent >= KEEPALIVE) then
        -- Only what changed: the whole list each time was the biggest part of a report's log.
        if list ~= sent and log.debugOn then
            local function names(l)
                local set = {}
                for e in (l or ""):gmatch("[^;]+") do set[(e:gsub("^.*/([^/.,]+)%..*$", "%1"))] = true end
                return set
            end
            local old, new, diff = names(sent), names(list), {}
            for n in pairs(new) do if not old[n] then diff[#diff + 1] = "+" .. n end end
            for n in pairs(old) do if not new[n] then diff[#diff + 1] = "-" .. n end end
            table.sort(diff)
            log.debug("equipment: %s", #diff > 0 and table.concat(diff, " ") or "same, new order")
        end
        sent, lastSent, sentLayer, sentPose = list, now(), layer, pose
        net.send("gear", list == "" and "-" or list, layer, pose)
        told = {}
        for _, id in ipairs(M.peers and M.peers.ids() or {}) do told[id] = true end
    end
    -- Each player's list on its own puppet (a comparison each while nothing
    -- has changed).
    if M.peers then
        M.peers.each(function(id, puppet)
            local w = worn[id]
            if not w then return end
            local ok, err = pcall(showOnPuppet, w, puppet)
            if not ok then log.error("equipment error: %s", tostring(err)) end
            -- Again each poll: a puppet (and its anim state) made after the
            -- line came gets the arm pose too; a comparison while unchanged.
            if anim.setEquip then anim.setEquip(id, w.layer, w.pose) end
        end)
    end
end

-- Where a cable from another player's weapon should end on that player's
-- puppet: the weapon's own socket mesh, else the right hand. Whose puppet it
-- is shows in which list was put on it.
function M.weaponSocketPoint(puppet)
    local okA, addr = pcall(function() return puppet:GetAddress() end)
    for _, w in pairs(worn) do
        if okA and w.shownFor == addr then
            for entry, path in pairs(w.added) do
                if type(path) == "string" and entry:find("Socket_Electrical", 1, true) and entry:find("hand", 1, true) then
                    local c = StaticFindObject(path)
                    if c and c:IsValid() then return c:K2_GetComponentLocation() end
                end
            end
        end
    end
    local ok, l = pcall(function() return anim.mesh(puppet):GetSocketLocation(FName("hand_r")) end)
    if ok then return l end
end

-- The own list to one player alone: it came after the list was last sent to
-- everyone. Nothing before the first list has gone out (that one reaches it).
local function resendTo(id)
    if not id or sent == nil or told[id] then return end
    told[id] = true
    net.sendTo(id, "gear", sent == "" and "-" or sent, sentLayer or "-", sentPose or "-")
end

-- A player left: what its puppet wore goes, and the slot starts empty for
-- whoever gets it next.
local function peerLeft(id)
    local w = worn[id]
    worn[id], told[id] = nil, nil
    if not w then return end
    for _, path in pairs(w.added) do
        if path then pcall(removeAdded, path) end
    end
end

local listening = false

function M.init(netModule, logFn, localPCFn, nowFn, puppetFunction)
    net, log, localPC, now, puppetFn = netModule, log.of(logFn), localPCFn, nowFn, puppetFunction
    -- init runs again for every session; the listeners are added once.
    if not listening and M.peers then
        listening = true
        M.peers.onLeave(function(id) peerLeft(id) end)
        -- A puppet has been made: that player is in the world and listening.
        M.peers.onPuppet(function(id) resendTo(id) end)
    end
end

function M.handle(msg)
    if msg[1] == "ready" then
        -- A guest's world has settled (power.lua answers it; not consumed here).
        pcall(resendTo, msg.from)
        return false
    end
    if msg[1] ~= "gear" then return false end
    local id = msg.from
    if not id then return true end
    local w = worn[id]
    if not w then
        w = { wanted = nil, shownFor = nil, shownList = nil, added = {} }
        worn[id] = w
    end
    w.wanted = (msg[3] == "-" or not msg[3]) and "" or msg[3]
    -- The arm pose layer (a class path) and pose type; none from an older game.
    local layer = msg[4]
    w.layer = (type(layer) == "string" and layer:find("^/")) and layer or nil
    w.pose = w.layer and tonumber(msg[5]) or nil
    if anim.setEquip then anim.setEquip(id, w.layer, w.pose) end
    return true
end

-- For a bug report (user 2026-12-20, report 20261220-013144: a puppet showed
-- a tool at the holster its player said he did not have, and neither log
-- said what that player's own game listed as worn nor what the puppet had
-- been given: the log only names what a list gained or lost). One line: the
-- pieces this game sends as worn, each with the bone it hangs on, and every
-- other player's as last received. The body's paint (M,...) is left out.
local function pieces(list)
    local out = {}
    for e in (list or ""):gmatch("[^;]+") do
        local kind, mesh, socket = e:match("^(%a),([^,]+),([^,]*),")
        if kind and kind ~= "M" then
            out[#out + 1] = (mesh:match("[^./]+$") or mesh) .. "@" .. (socket ~= "" and socket or "-")
        end
    end
    table.sort(out)
    return #out > 0 and table.concat(out, " ") or "-"
end

function M.describe()
    local parts, ids = { "own " .. pieces(sent) }, {}
    for id in pairs(worn) do ids[#ids + 1] = id end
    table.sort(ids)
    for _, id in ipairs(ids) do parts[#parts + 1] = "player " .. tostring(id) .. " " .. pieces(worn[id].wanted) end
    return table.concat(parts, " | ")
end

function M.reset()
    lastPoll, lastSent, sent, told = -100, -100, nil, {}
    sentLayer, sentPose = nil, nil
    -- The own equipment went with the world: no stale actors for shots/zap.
    M.handActor, M.handHeld, M.weaponActors = nil, false, native.heldMap()
    M.handLayer, M.handLayerClass, M.handLayerInst, M.handPose = nil, nil, nil, nil
    -- The puppets went with the world. The lists stand, as before: the others
    -- send theirs again only if their world was loaded anew too.
    for _, w in pairs(worn) do
        w.shownFor, w.shownList, w.added = nil, nil, {}
    end
end

return M
