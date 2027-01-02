-- Building. A blueprint (BP_Location_Fabricator_C) is real only in the game of
-- whoever placed it; the other games show a ghost: the module itself, summoned
-- without collision and without its persistent component (so it is never saved
-- as a free module). When the blueprint is built the ghost (or the same
-- blueprint, when it came with the save) is removed and the module is summoned
-- in its place with the ids paired. A blueprint is never created by the mod:
-- summon and deferred spawn both left it half set up and crashed the game.
--
-- Up to eight players: bp, bplook, bpgone and built go to everyone; materials
-- are asked of ONE player at a time (needmat to that player, givemat back to
-- the asker), or every player near would give the full amount.
--
-- The keys of the blueprints here are compared with the host's (drift.lua's
-- "build" domain) and mended by M.heal, further down: a guest asks the host
-- for the blueprints it lacks (bpask) and the host says each again to that
-- guest alone, with the placer's slot as a last field of bp.
local M = {}
local log = require("log")

local FAB = "BP_Location_Fabricator_C"
local PERSIST_CLASS = "/Script/Voyage.VoyagePersistentActorComponent"
local POLL_SECONDS = 1
local NEAR = 400            -- cm: a new module this close to a vanished blueprint is what it became

local net, now, props, console, localPC
local lastPoll = 0
local fabs                  -- path -> { key, item, loc, rot, near } for blueprints in this game
local ghosts = {}           -- key -> path of a ghost module shown for another player's blueprint
local ghostOwner = {}       -- key -> slot of the player whose blueprint the ghost stands for
-- key -> slot of another player that announced a blueprint with this key. A
-- key of an own blueprint must never be in here: when it is, two games made
-- the same key (props' maker tags) and a bpgone/built for it is about theirs.
local placers = {}
-- Host only, for a guest that asks for a blueprint again (M.heal): the bp
-- line a ghost was made from (key -> its fields from the item on; a real copy
-- keeps them in its entry, f.said), and the look each blueprint of another
-- player was last given (key -> r, g, b, fade as they came). Neither can be
-- read back from the ghost. Dropped with the blueprint.
local ghostSaid = {}
local heardLook = {}

-- The own slot (net.me; the host is always 1).
local function mySlot()
    return net.me or (props.isHost and net.HOST) or nil
end

local function who(slot)
    return slot and ("player " .. tostring(slot)) or "the other"
end
local classOf = {}          -- item path -> module class path, learnt from finished builds

local function pathOf(obj)
    return obj:GetFullName():match("%S+%s+(%S+)")
end

local function persistOf(actor)
    local pc = actor:GetComponentByClass(StaticFindObject(PERSIST_CLASS))
    if pc and pc:IsValid() then return pc end
end

local function idOf(actor)
    local pc = persistOf(actor)
    local id = pc and pc.PersistentUniqueId
    if id and id ~= 0 then return tostring(id) end
end

-- The objects of a class, and whether the list is complete: a failed lookup
-- (of the list or of one entry) leaves out what may still be there.
local function listOf(className)
    local ok, found = pcall(FindObjects, 0, className, "", 0, 0, false)
    local list, complete = {}, ok
    for _, a in ipairs((ok and found) or {}) do
        local okV, v = pcall(function() return a:IsValid() and not a:GetFullName():find("Default__", 1, true) end)
        if okV and v then list[#list + 1] = a end
        if not okV then complete = false end
    end
    return list, complete
end

local function dist(a, b)
    return math.sqrt((a.X - b.X) ^ 2 + (a.Y - b.Y) ^ 2 + (a.Z - b.Z) ^ 2)
end

-- Paths of modules within NEAR of loc. Only modules can be what a blueprint
-- became; going through every saved object took 200-370 ms for each new
-- blueprint (2026-11-24).
local function actorsNear(loc)
    local set = {}
    for _, mc in ipairs(listOf("VoyageModuleComponent")) do
        pcall(function()
            local a = mc:GetOwner()
            -- By path only: the set is kept while the blueprint stands, and an
            -- actor in it would be one kept across ticks.
            if a and a:IsValid() and dist(a:K2_GetActorLocation(), loc) < NEAR then set[pathOf(a)] = a end
        end)
    end
    return set
end

-- The same by path only, for a blueprint's near set: kept while the blueprint
-- stands, so no actor in it (one kept across ticks may be freed meanwhile).
local function pathsNear(loc)
    local set = {}
    for p in pairs(actorsNear(loc)) do set[p] = true end
    return set
end

-- A module whose origin is known here (another blueprint's hook child or
-- guess, a module made for another player's build, a ghost) is never what an
-- open blueprint turned into: it goes into their near sets, so a blueprint
-- removed next to it is not reported as built (audit #2). except: the
-- blueprint the module came from, which may still have to guess it after
-- waiting for its save id.
local function claim(path, except)
    if not path then return end
    for p, f in pairs(fabs or {}) do
        if p ~= except and f.near then f.near[path] = true end
    end
end

local mountOf   -- defined further down, next to place
local notModule -- defined further down, next to learn

local function describe(fab)
    local item = fab.FabricationItemOrPattern
    local v, r = fab:K2_GetActorLocation(), fab:K2_GetActorRotation()
    local raw = idOf(fab)
    return {
        raw = raw, key = props.wire(raw or ""), item =(item and item:IsValid()) and pathOf(item) or nil,
        loc = { X = v.X, Y = v.Y, Z = v.Z }, rot = Rot(RotP(r) or 0, r.Yaw or 0, r.Roll or 0),
        near = pathsNear(v), mount = { mountOf(fab) },
    }
end

-- A blueprint's bp line from the item on (item, place, yaw, the seven mount
-- fields), from its entry; nil when the entry does not hold all of it.
-- Where it is now when that is known: on a boat that has moved since, the
-- place it was put at is somewhere in the water.
local function bpLine(f)
    local at = f.at or f.loc
    if not (f.item and at and f.rot and f.mount) then return nil end
    return { f.item, string.format("%.1f", at.X), string.format("%.1f", at.Y), string.format("%.1f", at.Z),
        string.format("%.2f", f.rot.Yaw), table.unpack(f.mount, 1, 7) }
end

-- The same fields of a bp line that came.
local function saidLine(m)
    return { table.unpack(m, 4, 15) }
end

-- The module class for an item, learnt from an earlier finished build. The
-- item itself does not name it: its DroppedActor is the parts box a dropped
-- module turns into, so the first blueprint of a kind shows no ghost.
local function moduleClass(itemPath)
    if classOf[itemPath] then return classOf[itemPath] end
    log.debug("build: no module class known for %s yet (ghost shown after first build)", itemPath)
end

-- Summons a class and returns the new actor (summon only finds loaded classes).
local function summon(classPath)
    local cls = StaticFindObject(classPath)
    if not (cls and cls:IsValid()) then
        -- In parentheses: gsub's count would go along as a second argument.
        pcall(LoadAsset, (classPath:gsub("_C$", "")))
        pcall(LoadAsset, classPath:match("^(.-)%.") or classPath)
    end
    local name = classPath:match("%.([^%.]+)$") or classPath
    local before = {}
    for _, a in ipairs(listOf(name)) do before[a:GetAddress()] = true end
    console("summon " .. name)
    for _, a in ipairs(listOf(name)) do
        if not before[a:GetAddress()] then return a end
    end
end

local function runtimeSpawn(classPath, loc, rot)
    local cls = StaticFindObject(classPath)
    if not (cls and cls:IsValid()) then
        pcall(LoadAsset, (classPath:gsub("_C$", "")))
        cls = StaticFindObject(classPath)
    end
    if not (cls and cls:IsValid()) then return end
    local half = math.rad(rot.Yaw or 0) / 2
    local ok, a = pcall(function()
        local pc = localPC()
        return StaticFindObject("/Script/Voyage.Default__VoyageMiscBlueprintFunctionLibrary"):SpawnRuntimeActorFromClass(pc.Pawn:GetWorld(), cls,
            { Translation = { X = loc.X, Y = loc.Y, Z = loc.Z }, Rotation = { X = 0, Y = 0, Z = math.sin(half), W = math.cos(half) },
              Scale3D = { X = 1, Y = 1, Z = 1 } },
            { Value = 0 }, nil, nil)
    end)
    if ok and a and a:IsValid() then
        log.debug("build: %s created as runtime actor", classPath)
        return a
    end
    log.error("build: runtime creation of %s failed (%s), summon instead", classPath, tostring(a))
end

-- What an actor is fastened to (a module built on the boat sits on the boat)
-- and where relative to it, as seven message fields. The boat floats a little
-- differently in the two games, so a world position put it off the deck, and
-- it stayed behind when the boat moved.
mountOf = function(actor)
    local ok, fields = pcall(function()
        local parent = actor:GetAttachParentActor()
        if not (parent and parent:IsValid()) then return nil end
        local id = idOf(parent)
        local key = id and ("i" .. props.wire(id)) or ("p" .. pathOf(parent))
        local root = actor.RootComponent
        local l, r = root.RelativeLocation, root.RelativeRotation
        return { key, string.format("%.1f", l.X), string.format("%.1f", l.Y), string.format("%.1f", l.Z),
            string.format("%.2f", RotP(r)), string.format("%.2f", r.Yaw), string.format("%.2f", r.Roll) }
    end)
    if ok and fields then return table.unpack(fields) end
    return "-", "0", "0", "0", "0", "0", "0"
end

local function resolveMount(key)
    if key:sub(1, 1) == "i" then
        -- Now, not after props' next index pass (P18): a build is placed once.
        local pc = (props.findByIdNow or props.findById)(key:sub(2))
        local owner = pc and pc:GetOwner()
        if owner and owner:IsValid() then return owner end
    elseif key:sub(1, 1) == "p" then
        local a = StaticFindObject(key:sub(2))
        if a and a:IsValid() then return a end
    end
end

-- m: the seven mount fields from the message, starting at index i.
local function place(actor, loc, rot, m, i)
    local key = m and m[i]
    local parent = key and key ~= "-" and resolveMount(key)
    if parent then
        local n = function(k) return tonumber(m[i + k]) or 0 end
        -- A runtime-spawned player box did not attach (static root), and its
        -- deck offset became a world position far off the map (2026-11-16).
        pcall(function() actor.RootComponent:SetMobility(2) end)
        -- A simulating root is not attached: the large player box stayed loose,
        -- was put at the world spot and bounced off out of sight (2026-11-19).
        -- Only a root that can simulate: a blueprint's root is a plain scene
        -- component, and asking it wrote an error for every blueprint placed
        -- on a mount (2026-12-18).
        pcall(function()
            local root, prim = actor.RootComponent, StaticFindObject("/Script/Engine.PrimitiveComponent")
            if prim and prim:IsValid() and root:IsA(prim) then root:SetSimulatePhysics(false) end
        end)
        -- A mount that went stale between the lookup and the attach threw here, and
        -- the piece was then never placed at all - it was missing in the other
        -- player's world (0.2.44: "attempt to call a TrivialObject value"). The world
        -- spot below is a better answer than nothing.
        local okA = pcall(function() actor:K2_AttachToActor(parent, FName("None"), 0, 0, 0, false) end)
        local pa = okA and actor:GetAttachParentActor()
        if pa and pa:IsValid() and pa:GetAddress() == parent:GetAddress() then
            actor.RootComponent:K2_SetRelativeLocationAndRotation({ X = n(1), Y = n(2), Z = n(3) },
                Rot(n(4), n(5), n(6)), false, {}, true)
            return
        end
        log.error("build: %s could not be attached to %s, placing at world position", pathOf(actor), key)
    end
    if key and key ~= "-" and not parent then log.warn("build: cannot find %s to attach to, placing at world position", key) end
    actor:K2_SetActorLocationAndRotation(loc, rot, false, {}, true)
end

local function destroyLocal(path)
    local a = StaticFindObject(path)
    if not (a and a:IsValid()) then return end
    local id = idOf(a)
    if id then props.suppressGone(id) end
    require("persist").destroy(a)
end

-- Remote blueprints -----------------------------------------------------------

-- A real blueprint draws every part with one dynamic instance of this
-- material: Color is blue (DefaultColor) or red (PausedColor, materials
-- missing), Fade runs while it is being built, Origin/HalfHeight place the
-- fade on the module.
local OVERLAY = "/Game/Materials/Crafting/FX_DissolveOverlay_Mat.FX_DissolveOverlay_Mat"
local BLUE = { R = 0, G = 0.75, B = 1, A = 1 }

local function setOrigin(mid, a)
    local o, e = {}, {}
    a:GetActorBounds(true, o, e, false)
    local c, x = (o.X and o) or o.Origin, (e.X and e) or e.BoxExtent
    mid:SetVectorParameterValue(FName("Origin"), { R = c.X, G = c.Y, B = c.Z, A = 1 })
    mid:SetScalarParameterValue(FName("HalfHeight"), x.Z)
end

local function blueprintMaterial(a)
    local parent = StaticFindObject(OVERLAY)
    if not (parent and parent:IsValid()) then
        pcall(LoadAsset, OVERLAY)
        parent = StaticFindObject(OVERLAY)
    end
    if not (parent and parent:IsValid()) then return nil end
    local mid = StaticFindObject("/Script/Engine.Default__KismetMaterialLibrary"):CreateDynamicMaterialInstance(localPC(), parent, FName("None"), 0)
    if not (mid and mid:IsValid()) then return nil end
    mid:SetVectorParameterValue(FName("Color"), BLUE)
    mid:SetVectorParameterValue(FName("BaseColor"), { R = 0.1, G = 0.1, B = 0.1, A = 1 })
    mid:SetScalarParameterValue(FName("Fade"), 0)
    setOrigin(mid, a)
    return mid
end

-- The ghost's material, looked up again each time (a UObject kept between
-- ticks has crashed UE4SS).
local function ghostMaterial(key)
    local a = ghosts[key] and StaticFindObject(ghosts[key])
    if not (a and a:IsValid()) then return nil end
    local comps = a:K2_GetComponentsByClass(StaticFindObject("/Script/Engine.PrimitiveComponent"))
    for _, c in ipairs(comps or {}) do
        local okG, comp = pcall(function() return c:get() end)
        comp = (okG and comp) or c
        local ok, mat = pcall(function() return comp:GetMaterial(0) end)
        if ok and mat and mat:IsValid() and mat:GetFName():ToString():find("FX_DissolveOverlay", 1, true) then return mat, a end
    end
end

local function applyLook(key, r, g, b, fade)
    for path, f in pairs(fabs or {}) do
        if f.copy and f.key == key then
            local fab = StaticFindObject(path)
            local mid = fab and fab:IsValid() and fab.DynamicMaterialInstOverlay
            if mid and mid:IsValid() then
                mid:SetVectorParameterValue(FName("Color"), { R = r, G = g, B = b, A = 1 })
                -- Without Fade the copy kept the material's default and looked
                -- dull next to the placer's own, which has Fade 0 (2026-11-15).
                mid:SetScalarParameterValue(FName("Fade"), fade)
            end
            return
        end
    end
    local mat, a = ghostMaterial(key)
    if not mat then return end
    mat:SetVectorParameterValue(FName("Color"), { R = r, G = g, B = b, A = 1 })
    mat:SetScalarParameterValue(FName("Fade"), fade)
    -- The ghost rides on the boat; the fade is placed where it is now.
    setOrigin(mat, a)
end

-- Placer: the colour and fade of each own blueprint, sent when they change.
local LOOK_SECONDS = 0.25
local lastLook, sentLook = 0, {}
local function sendLooks()
    if now() - lastLook < LOOK_SECONDS then return end
    lastLook = now()
    for path, f in pairs(fabs or {}) do
        if not f.fromSave and not f.copy then
            local fab = StaticFindObject(path)
            local mid = fab and fab:IsValid() and fab.DynamicMaterialInstOverlay
            if mid and mid:IsValid() then
                local c = mid:K2_GetVectorParameterValue(FName("Color"))
                local fade = mid:K2_GetScalarParameterValue(FName("Fade"))
                local s = string.format("%.2f|%.2f|%.2f|%.2f", c.R or 0, c.G or 0, c.B or 0, fade or 0)
                if sentLook[f.key] ~= s then
                    sentLook[f.key] = s
                    net.send("bplook", f.key, string.format("%.2f", c.R or 0), string.format("%.2f", c.G or 0),
                        string.format("%.2f", c.B or 0), string.format("%.2f", fade or 0))
                end
            end
        end
    end
end

-- A real blueprint for another player's, owned by the boat: owned by a player it
-- would build by itself, owned by the boat it waits, like one loaded from the
-- save. Its materials it would take at once all the same (the blueprint factory
-- queues the item, and the queue pays), in every game once more: only the
-- placer's holds any (unpaid, removeRemote). The player here can remove it
-- (bpgone goes back) or build it by interacting (built goes back); a ghost
-- module could do neither.
local FACTORY = "/Game/Blueprints/Fabrication/BP_Physical_Fabricator_Factory.BP_Physical_Fabricator_Factory_C"

local function hullOf(b)
    for _, e in ipairs(b:K2_GetComponentsByClass(StaticFindObject("/Script/Engine.PrimitiveComponent")) or {}) do
        local okG, c = pcall(function() return e:get() end)
        c = (okG and c) or e
        if c:GetFName():ToString() == "VehicleMesh" then return c end
    end
end

-- fn() while no inventory lets a fabricator take from it (the game's own switch for that).
local function unpaid(fn)
    local native, off = require("native"), {}
    local okO, err = pcall(function()
        for _, inv in ipairs(native.all("VoyageBaseInventoryComponent", native.LIVE_BANNED) or {}) do
            if inv:IsValid() and inv.bAllowNearbyQueries == true then
                off[#off + 1] = inv
                inv:SetAllowNearbyQueries(false)
            end
        end
    end)
    if not okO then log.error("build: a copy may take materials here: %s", tostring(err)) end
    local ok, made = pcall(fn)
    for _, inv in ipairs(off) do pcall(function() if inv:IsValid() then inv:SetAllowNearbyQueries(true) end end) end
    return ok, made
end

local function realCopy(key, itemPath, loc, rot, m, from)
    local item = StaticFindObject(itemPath)
    if not (item and item:IsValid()) then pcall(LoadAsset, itemPath:match("^(.-)%.") or itemPath) item = StaticFindObject(itemPath) end
    local factory = StaticFindObject(FACTORY)
    if not (factory and factory:IsValid()) then pcall(LoadAsset, (FACTORY:gsub("_C$", ""))) factory = StaticFindObject(FACTORY) end
    local sub = FindFirstOf("VoyageEffectSubsystem")
    local mount = m[9] and m[9] ~= "-" and resolveMount(m[9])
    local owner, hull = mount, nil
    if mount and require("boat").isBoat(mount) then hull = hullOf(mount) end
    if not owner then for _, b in pairs(require("boat").list()) do owner = b break end end
    if not (item and item:IsValid() and factory and factory:IsValid() and sub and sub:IsValid() and owner) then
        log("build: real copy of %s does not work (item %s, factory %s, owner %s)", key, tostring(item ~= nil), tostring(factory ~= nil), tostring(owner ~= nil))
        return false
    end
    local wl, wp, wy, wr = loc, 0, rot.Yaw or 0, 0
    if mount then
        local n = function(k) return tonumber(m[9 + k]) or 0 end
        local kml = StaticFindObject("/Script/Engine.Default__KismetMathLibrary")
        wl = kml:TransformLocation(mount:GetTransform(), { X = n(1), Y = n(2), Z = n(3) })
        -- The full rotation against what it sits on: a blueprint snapped to the deck's grid
        -- follows the boat's pitch and roll, and the world yaw alone left the copy crooked
        -- against the floor (player report 7/12).
        local w = kml:ComposeRotators(Rot(n(4), n(5), n(6)), mount:K2_GetActorRotation())
        wp, wy, wr = RotP(w) or 0, w.Yaw, w.Roll
    end
    -- FRotator to quaternion as the engine does it (pitch about Y, yaw about Z, roll about X).
    local sp, cp = math.sin(math.rad(wp) / 2), math.cos(math.rad(wp) / 2)
    local sy, cy = math.sin(math.rad(wy) / 2), math.cos(math.rad(wy) / 2)
    local sr, cr = math.sin(math.rad(wr) / 2), math.cos(math.rad(wr) / 2)
    local q = { X = cr * sp * sy - sr * cp * cy, Y = -cr * sp * cy - sr * cp * sy, Z = cr * cp * sy - sr * sp * cy, W = cr * cp * cy + sr * sp * sy }
    local transform = { Translation = { X = wl.X, Y = wl.Y, Z = wl.Z }, Rotation = q, Scale3D = { X = 1, Y = 1, Z = 1 } }
    local ok, fab = unpaid(function() return sub:Fabricate(owner, item, transform, hull, factory) end)
    if not (ok and fab and fab:IsValid()) then
        log.error("build: real copy of %s failed: %s", key, tostring(fab))
        return false
    end
    local path = pathOf(fab)
    -- Fabricate leaves it without parts (invisible); placing one in the game
    -- builds them with this.
    local okV, errV = pcall(function() fab:UpdateVisualizationItem(item) end)
    if not okV then log.error("build: copy's appearance: %s", tostring(errV)) end
    if mount and not hull then pcall(place, fab, loc, rot, m, 9) end
    fabs = fabs or {}
    local okD, f = pcall(describe, fab)
    if not okD then
        -- Without the modules already there, any of them was taken for what
        -- the copy became once it was removed.
        local okN, near = pcall(pathsNear, wl)
        f = { loc = wl, near = okN and near or {}, mount = { "-", "0", "0", "0", "0", "0", "0" } }
    end
    f.key, f.item, f.copy, f.owner = key, itemPath, true, from
    -- The placer's own words rather than what the copy says of itself: its
    -- description may have failed (above), and the mount is the placer's.
    if props.isHost then f.said = saidLine(m) end
    fabs[path] = f
    -- The copy is a saved actor with a save id of its own that no other game
    -- knows. When the player here builds or removes it the game destroys it,
    -- and props would send that bare id as gone: with three games or more
    -- each of them removed whatever carries that id there. bpgone/built say
    -- it already, under the placer's key, so its removal is never sent.
    local tries = 0
    local function mute()
        tries = tries + 1
        local c = StaticFindObject(path)
        if not (c and c:IsValid()) then return end
        local id = idOf(c)
        if id then
            props.suppressGone(id)
            -- Described before the id was set: with it the copy can be
            -- parked when the world unloads it, and muted again on its return.
            local e = fabs and fabs[path]
            if e then e.raw, e.muted = e.raw or id, true end
            -- A player joining later finds it in the save under that id; the
            -- id map names it by the placer's key there (audit #16).
            if props.isHost and props.nameForJoiners then props.nameForJoiners(id, key) end
        elseif tries < 20 then
            ExecuteInGameThreadWithDelay(1000, mute)
        end
    end
    pcall(mute)
    log.debug("build: real copy %s of blueprint %s from %s (%s)", path, key, who(from), itemPath)
    return true
end

local function showGhost(key, itemPath, loc, rot, m, from)
    if ghosts[key] then return end
    -- The same save id as a blueprint of this game's save, under another
    -- player's key: that player took one from the save for its own (04:36
    -- above, an older build). Named so here, never made a second time.
    local raw = tostring(key):match("(%-%d+)$") or tostring(key):match("_(%d+)$")
    for _, f in pairs(fabs or {}) do
        if raw and f.fromSave and f.raw and tostring(f.raw) == raw and f.key ~= key then
            log("build: %s sent blueprint %s of this game's save as its own, named so here, no copy", who(from), key)
            f.key = key
            return
        end
    end
    for _, f in pairs(fabs or {}) do
        if f.key == key then
            -- This game has it too (came with the save, or a real copy). An
            -- own blueprint under the same key is two games making one key.
            if not f.copy and not f.fromSave then
                log("build: %s has a blueprint with my key %s, not shown here", who(from), key)
            end
            return
        end
    end
    local okR, made = pcall(realCopy, key, itemPath, loc, rot, m, from)
    if okR and made then return end
    if not okR then log.error("build error (real copy): %s", tostring(made)) end
    local cls = moduleClass(itemPath)
    if not cls then return end
    local a = summon(cls)
    if not a then log.error("build: ghost for %s could not be created", key) return end
    -- Never saved (stock-take 2026-12-14): the game is told, then the component goes.
    require("persist").keepOut(a)
    local pc = persistOf(a)
    if pc then pcall(function() pc:K2_DestroyComponent(a) end) end
    pcall(function() a:SetActorEnableCollision(false) end)
    place(a, loc, rot, m, 9)
    -- Looks like a blueprint: the blueprint's own overlay material, coloured
    -- and faded as the placer's (bplook); without it the placement material.
    local okM, errM = pcall(function()
        local mat = blueprintMaterial(a) or localPC().Pawn.LocationFabricatorPlacementComponent.Material
        local comps = a:K2_GetComponentsByClass(StaticFindObject("/Script/Engine.PrimitiveComponent"))
        for _, c in ipairs(comps) do
            local okG, comp = pcall(function() return c:get() end)
            comp = (okG and comp) or c
            pcall(function()
                for i = 0, comp:GetNumMaterials() - 1 do comp:SetMaterial(i, mat) end
            end)
        end
    end)
    if not okM then log.error("build: ghost material: %s", tostring(errM)) end
    ghosts[key], ghostOwner[key] = pathOf(a), from
    if props.isHost then ghostSaid[key] = saidLine(m) end
    claim(ghosts[key])
    log.debug("build: ghost %s for blueprint %s from %s (%s)", pathOf(a), key, who(from), itemPath)
end

local function removeGhost(key)
    local a = ghosts[key] and StaticFindObject(ghosts[key])
    if a and a:IsValid() then a:K2_DestroyActor() end
    ghosts[key], ghostOwner[key], ghostSaid[key] = nil, nil, nil
end

-- Blueprints that went out of this game far from the player: the world
-- unloading them (props.lua sees saved actors go so), not the player removing
-- them. raw save id -> their entry, taken back when one with that id loads
-- again; removed: a bpgone/built for it came meanwhile, so it goes then.
local dormant = {}
local WITNESS = 3000        -- cm: only a player this close saw a blueprint go

local function removeRemote(key, why)
    heardLook[key] = nil
    if ghosts[key] then removeGhost(key) end
    for _, f in pairs(dormant) do
        -- As below: an own one under a key another player made too stays.
        if f.key == key and (f.copy or f.fromSave or not placers[key]) then f.removed = true end
    end
    for path, f in pairs(fabs or {}) do
        if f.key == key then
            if not f.copy and not f.fromSave and placers[key] then
                -- An own blueprint is removed by a message only when a holder
                -- of its copy built or removed that copy. Here another player
                -- has a blueprint of its own under the same key, and the
                -- message is about that one: removing mine deleted work that
                -- nobody had touched.
                log("build: my blueprint %s is kept, %s has its own with the same key", key, who(placers[key]))
            else
                if not f.copy and not f.fromSave then
                    -- Removed or built from a copy, which holds no materials: those in mine come back,
                    -- by the game's own call for a blueprint taken back.
                    local fab = StaticFindObject(path)
                    local okB, err = pcall(function() if fab and fab:IsValid() then fab.VoyageFabricator:CancelAndSpawnItemsInInventory() end end)
                    if not okB then log.error("build: the materials in my blueprint %s did not come back: %s", key, tostring(err)) end
                end
                destroyLocal(path)
                fabs[path] = nil
            end
        end
    end
    log.debug("build: blueprint %s gone here (%s)", key, why)
end

-- On a boat the copy is welded into the hull like the game's own modules
-- (props.weldOnBoat). Only attached, with full collision after the half second,
-- it shoved the hull once this game ran the boat's physics: a lamp built at the
-- bow by the other player spun the boat round its bow (2026-11-24). Where the
-- other game runs the physics weldOnBoat fastens query only, and so do the
-- module's other parts, so it cannot push when the physics moves here later.
function M.boatAbove(a)
    local boat = require("boat")
    local p = a:GetAttachParentActor()
    for _ = 1, 5 do
        if not (p and p:IsValid()) then return nil end
        if boat.isBoat(p) then return p end
        p = p:GetAttachParentActor()
    end
end

-- A vehicle (a pawn: gyrocopter, jet ski) is never fastened: the game leaves
-- one built on deck loose with its own physics. Welded into the hull, the
-- gyrocopter a guest built turned the host's boat round and round faster and
-- faster until everyone was thrown off the deck (user 2026-12-18).
local PAWN_CLASS = "/Script/Engine.Pawn"
function M.isVehicle(a)
    local ok, yes = pcall(function()
        local c = StaticFindObject(PAWN_CLASS)
        return c and c:IsValid() and a:IsA(c)
    end)
    return ok and yes == true
end

-- Whether a part of it falls by itself (simulates physics). Only primitive
-- components are asked: a plain scene component has no such call.
function M.falls(a)
    local ok, yes = pcall(function()
        for _, e in ipairs(a:K2_GetComponentsByClass(StaticFindObject("/Script/Engine.PrimitiveComponent")) or {}) do
            local okG, c = pcall(function() return e:get() end)
            c = (okG and c) or e
            if c:IsSimulatingPhysics(FName("None")) then return true end
        end
    end)
    return ok and yes == true
end

-- The solid parts of a machine besides its root, joined to the hull with it.
-- The game's own machines have nearly every such part in the hull's body (the part
-- is marked for it, bAutoWeld), but WeldPrimitive takes the root alone: the others
-- stayed solid bodies of their own that touched the hull and shoved it. A
-- refinery and a food processor guests built threw the ship into the sky, 90 m
-- up (2026-12-30). A part is joined to the piece it hangs on, so that one moves
-- on with it as before; what cannot be joined is query only and pushes nothing.
-- Returns how many were joined and how many are query only.
local SOLID = 2             -- ECollisionEnabled: 2 physics only, 3 query and physics
function M.joinParts(a)
    local lib = StaticFindObject("/Script/Voyage.Default__VoyageMiscBlueprintFunctionLibrary")
    local rootAddr = a.RootComponent:GetAddress()
    local open, inHull = {}, { [rootAddr] = true }
    for _, e in ipairs(a:K2_GetComponentsByClass(StaticFindObject("/Script/Engine.PrimitiveComponent")) or {}) do
        pcall(function()
            local okG, c = pcall(function() return e:get() end)
            c = (okG and c) or e
            local addr = c:GetAddress()
            if addr == rootAddr then return end
            if lib:IsPrimitiveWelded(c) then inHull[addr] = true
            elseif c:GetCollisionEnabled() >= SOLID then open[#open + 1] = c end
        end)
    end
    local joined, left = 0, {}
    -- Again until nothing more joins: a part's own piece may come after it in the list.
    local more = true
    while more and #open > 0 do
        more, left = false, {}
        for _, c in ipairs(open) do
            local ok, on = pcall(function()
                local p = c:GetAttachParent()
                if not (c.BodyInstance.bAutoWeld and p and p:IsValid() and inHull[p:GetAddress()]) then return false end
                lib:WeldPrimitive(p, c)
                return lib:IsPrimitiveWelded(c)
            end)
            if ok and on == true then
                inHull[c:GetAddress()] = true
                joined, more = joined + 1, true
            else left[#left + 1] = c end
        end
        open = left
    end
    for _, c in ipairs(open) do
        pcall(function() c:SetCollisionEnabled(1) end)
    end
    return joined, #open
end

-- After a machine's root was fastened to a boat, here or by props (a weld from
-- another game, a module put back): its other parts with it.
function M.fastenParts(a)
    local root = a.RootComponent
    if StaticFindObject("/Script/Voyage.Default__VoyageMiscBlueprintFunctionLibrary"):IsPrimitiveWelded(root) then
        local ok, joined, loose = pcall(M.joinParts, a)
        if not ok then log.error("build: parts of %s not joined: %s", pathOf(a), tostring(joined))
        elseif joined + loose > 0 then log.debug("build: parts of %s: %d joined to the hull, %d query only", pathOf(a), joined, loose) end
        return
    end
    -- A player box's root is marked as one, so the catch looks at it
    -- before the next box list has it.
    local okB, isBox = pcall(props.isPlayerBox, a)
    local rootAddr = okB and isBox and root:GetAddress()
    for _, e in ipairs(a:K2_GetComponentsByClass(StaticFindObject("/Script/Engine.PrimitiveComponent")) or {}) do
        local okG, c = pcall(function() return e:get() end)
        c = (okG and c) or e
        pcall(function() c:SetCollisionEnabled(1) end)
        -- Watched by props' F-move catch at once (P20), not only after
        -- its next box list.
        pcall(function() props.watchQueryOnly(c, rootAddr and c:GetAddress() == rootAddr) end)
    end
end

local function fastenOnBoat(a)
    if M.isVehicle(a) then return false end
    local root = a.RootComponent
    local l = root:K2_GetComponentLocation()
    local b = M.boatAbove(a)
    if not (b or props.onBoat(l)) then return false end
    -- On another module it stays on that one. Moved to the hull, a guest's data ports on
    -- batteries were the ship's in the host's save, and after the next load their cables
    -- carried the ship's values (2027-01-02).
    local on = root:GetAttachParent()
    if not (b and on and on:IsValid() and on:GetOwner():GetAddress() ~= b:GetAddress()) then on = nil end
    props.weldOnBoat(root, l, b, on)
    M.fastenParts(a)
    return true
end

-- Modules this game made for other players' builds, so drops.lua does not take
-- them for a module the player put down from the inventory.
local recentRemote = {}     -- { loc, t }

-- A new module here came from a build: a blueprint (or the other's ghost) stood
-- there, or this game just made it for the other player's build.
function M.claimedNear(loc)
    for _, f in pairs(fabs or {}) do
        if f.loc and dist(f.loc, loc) < NEAR then return true end
    end
    for _, path in pairs(ghosts) do
        local g = StaticFindObject(path)
        if g and g:IsValid() and dist(g:K2_GetActorLocation(), loc) < NEAR then return true end
    end
    for i = #recentRemote, 1, -1 do
        local r = recentRemote[i]
        if now() - r.t > 10 then table.remove(recentRemote, i)
        elseif dist(r.loc, loc) < NEAR then return true end
    end
    return false
end

-- Two games finishing the same blueprint at once (the placer's own and a
-- copy, or two copies) each send built, and every game ends with both modules:
-- the same in all games, as it was with two players.
-- A blueprint can turn into a loose item (a decoration: BP_DynamicMeshActor_C,
-- DA_ItemLoot_Trash_SmallTable_03, user 2026-12-18). The placer's game sent it
-- twice, as its drop (drops.lua) and as what the blueprint became (built,
-- the same id), and the others made two pieces in one spot: they shoved each
-- other off the rock, one was gone, the other lay 108 m lower under water
-- (read live at the host). Whichever comes first makes the piece: built
-- leaves one its id already names alone, and drops.lua makes none for an id
-- built made (M.madeFor).
M.madeFor = {}              -- peer id -> true: made here by built
-- What a blueprint turned into is not always a module. A decoration (a
-- statue: DA_ItemLoot_Statue_Dancing_Small) becomes the game's plain item
-- actor (BP_DynamicMeshActor_C), which has nothing of its own: its mesh and
-- its item come from the item it is spawned for. Made by its class like a
-- module it stood in the other games as an empty shell, no mesh and no
-- item (read live at the host, 2026-12-19: the builder saw a statue, the
-- others nothing), and the builder's game sends no drop for what its own
-- blueprint made. Such a piece is made the way the game makes an item's
-- actor (drops.lua, SpawnActorsForItems), with the builder's id.
-- Told by the piece itself, no list of classes: the game's own base class of
-- everything that gets its look from an item (VoyageDynamicMeshActor, with
-- the field CurrentVisualizeItem) and no module on it. A missing module
-- alone says nothing: Update 8's corner and stair tiles, the wireless
-- sockets and the mounted cables have none and are classes with a look of
-- their own. Made from their item they were never linked to the builder's
-- (drops.lua links item shells and modules), the copy passed for a thing of
-- this game and went back to the builder, who then had two (build test over
-- all items, 2026-12-19). The first of a class is made to see that and taken
-- away again; its class is remembered for the game run.
M.plain = {}                -- class path -> true: made from its item
function M.plainPiece(a)
    local ok, plain = pcall(function()
        local shell = StaticFindObject("/Script/Voyage.VoyageDynamicMeshActor")
        if not (shell and shell:IsValid() and a:IsA(shell)) then return false end
        local c = a:GetComponentByClass(StaticFindObject("/Script/Voyage.VoyageModuleComponent"))
        return not (c ~= nil and c:IsValid())
    end)
    return ok and plain
end
function M.fromItem(key, classPath, loc, rot, peerModuleId, itemPath, from)
    local how = require("drops").makeBuilt(from, peerModuleId, itemPath, loc, rot)
    log.debug("build: blueprint %s of %s turned into the item %s (%s, no module): made from the item, %s", key, who(from), itemPath, classPath, how)
end

-- The item a module was built from, on the copy too. The game sets it on what a
-- blueprint makes (ModuleComponent.ItemAsset); a module made from its class has
-- the class's own. A mod can add pieces that are a stock class with an item of
-- its own and tell them apart by that alone: the NWG Extender Pack's 8 to 20 port
-- extenders are the game's 4 port one, and all 25 kinds stood here as plain
-- 4 port extenders, with no socket for a cable in any of the added ports
-- (2026-12-30). Set at once: such a mod looks at a new piece a moment after it
-- was made.
function M.setItem(a, itemPath)
    if not itemPath or itemPath == "" then return false end
    local ok, set = pcall(function()
        local c = a:GetComponentByClass(StaticFindObject("/Script/Voyage.VoyageModuleComponent"))
        if not (c and c:IsValid()) then return false end
        local item = StaticFindObject(itemPath)
        if not (item and item:IsValid()) then
            pcall(LoadAsset, itemPath)
            item = StaticFindObject(itemPath)
        end
        if not (item and item:IsValid()) then
            log.warn("build: the item %s is not in this game (a mod the others have?), %s stays a plain one", itemPath, pathOf(a))
            return false
        end
        -- The field a blueprint names its item in may hold a pattern as well.
        local kind = StaticFindObject("/Script/Voyage.VoyageItem")
        if not (kind and kind:IsValid() and item:IsA(kind)) then return false end
        local has = c.ItemAsset
        if has and has:IsValid() and has:GetAddress() == item:GetAddress() then return false end
        c.ItemAsset = item
        return true
    end)
    if not ok then log.error("build: item of %s: %s", itemPath, tostring(set)) end
    return ok and set
end

local function buildRemote(key, classPath, loc, rot, peerModuleId, itemPath, m, from)
    removeRemote(key, "built at " .. who(from))
    recentRemote[#recentRemote + 1] = { loc = loc, t = now() }
    -- (A creature is its builder's own and comes by the creature sync: npc.lua M.claimOwn.)
    if M.notModule(classPath) then log.debug("build: %s is not a module, not created by the build", classPath) return end
    if peerModuleId and peerModuleId ~= "" and props.findByIdNow and props.findByIdNow(peerModuleId) then
        log.debug("build: blueprint %s of %s turned into %s, already here as their drop, no second one", key, who(from), peerModuleId)
        return
    end
    if peerModuleId and peerModuleId ~= "" then M.madeFor[peerModuleId] = true end
    if itemPath and itemPath ~= "" then M.learn(itemPath, classPath) end
    local hasItem = itemPath and itemPath ~= "" and peerModuleId and peerModuleId ~= ""
    if hasItem and M.plain[classPath] then return M.fromItem(key, classPath, loc, rot, peerModuleId, itemPath, from) end
    -- A summoned module registers before it has a save id, gets address 0 and
    -- never joins the power grid: cables to the peer's modules never plugged
    -- in (no power on land, 2026-11-16). The runtime spawn gives the id at once.
    local a = runtimeSpawn(classPath, loc, rot) or summon(classPath)
    if not a then log.error("build: module %s could not be created", classPath) return end
    M.setItem(a, itemPath)
    if hasItem and M.plainPiece(a) then
        M.plain[classPath] = true
        destroyLocal(pathOf(a))
        return M.fromItem(key, classPath, loc, rot, peerModuleId, itemPath, from)
    end
    -- Summon puts it in front of the player, often inside the boat; with
    -- collision on it shoved the boat before it was moved.
    pcall(function() a:SetActorEnableCollision(false) end)
    -- A vehicle keeps its own physics as the game made it (never fastened,
    -- fastenOnBoat); its physics is not switched here either.
    local vehicle = M.isVehicle(a)
    place(a, loc, rot, m, 13)
    local placed = pathOf(a)
    claim(placed)
    local okB, onBoat = pcall(fastenOnBoat, a)
    if not okB then log.error("build: attach to boat: %s", tostring(onBoat)) end
    local okT, errT = pcall(require("persist").tell, a)
    if not okT then log.error("build: %s not told what it hangs on: %s", placed, tostring(errT)) end
    log.debug("build: %s on the boat: %s%s", placed, tostring(okB and onBoat), vehicle and " (a vehicle: loose, its own physics)" or "")
    if okB and onBoat then placed = nil end
    -- What falls gets its collision back now, at its place: for half a second
    -- without it a portable battery, a water tank, a cart fell 1.2 m into the
    -- deck it was built on or through it into the sea, 17 m below the
    -- builder's (test copies, 2026-12-19).
    if placed and M.falls(a) then
        pcall(function() a:SetActorEnableCollision(true) end)
    elseif placed then ExecuteInGameThreadWithDelay(500, function()
        local m2 = StaticFindObject(placed)
        if m2 and m2:IsValid() then pcall(function() m2:SetActorEnableCollision(true) end) end
    end) end
    -- The save id is set a moment after spawning; pair it once it is there.
    local path = pathOf(a)
    local tries = 0
    local function pair()
        tries = tries + 1
        local m = StaticFindObject(path)
        if not (m and m:IsValid()) then return end
        local id = idOf(m)
        if id then
            props.alias(peerModuleId, id, persistOf(m))
            if log.debugOn then
                local v = m:K2_GetActorLocation()
                log.debug("build: module %s built here as %s (id %s = their %s) at %.0f %.0f %.0f, should be %.0f %.0f %.0f",
                    classPath, path, id, peerModuleId, v.X, v.Y, v.Z, loc.X, loc.Y, loc.Z)
            end
        elseif tries < 20 then
            ExecuteInGameThreadWithDelay(1000, pair)
        else
            log("build: module %s got no id", path)
        end
    end
    ExecuteInGameThreadWithDelay(500, pair)
end

-- Own blueprints --------------------------------------------------------------

-- What each blueprint turned into, from a pre-hook on its AttachSpawnedActor
-- (Child = the new module). Guessing by "a new actor with a save id near the
-- blueprint" matched a door when the module had no save id yet, and taught
-- build_classes.txt wrong classes.
local SPAWN_HOOK = "/Game/Blueprints/Fabrication/BP_Location_Fabricator.BP_Location_Fabricator_C:AttachSpawnedActor"
local spawnedBy = {}        -- blueprint path -> module path
local waitingId = {}        -- blueprint path -> { f, since }: module known, save id not yet set
local WAIT_ID_SECONDS = 20
local hooked = false

function M.arm()
    if hooked then return end
    local ok, err = pcall(RegisterHook, SPAWN_HOOK, function(ctx, child)
        pcall(function()
            local fab, c = ctx:get(), child:get()
            if fab and fab:IsValid() and c and c:IsValid() then
                local fabPath = pathOf(fab)
                spawnedBy[fabPath] = pathOf(c)
                -- Not into its own blueprint: see claim.
                claim(spawnedBy[fabPath], fabPath)
            end
        end)
    end)
    hooked = ok
    if not M.armLogged or ok then
        M.armLogged = true
        if ok then log.debug("build: hook on AttachSpawnedActor %s", "ok")
        else log("build: hook on AttachSpawnedActor %s", tostring(err)) end
    end
end

local function sendBuilt(f, a, id)
    local cls = pathOf(a:GetClass())
    local v, r = a:K2_GetActorLocation(), a:K2_GetActorRotation()
    if f.item then M.learn(f.item, cls) end
    heardLook[f.key] = nil
    props.markOwn(id)
    require("boxes").built(tostring(id))
    -- A decoration becomes a loose item (see M.plainPiece): told to the others
    -- here, so ocean.lua must not take it for one this game made by itself. At a
    -- guest more than 5 m from its blueprint it was removed 5 s later, and
    -- only the builder did not see the statue (three players, 2026-12-19).
    local told = props.sentDrops[tostring(id)]
    props.sentDrops[tostring(id)] = true
    net.send("built", f.key, cls, string.format("%.1f", v.X), string.format("%.1f", v.Y), string.format("%.1f", v.Z),
        string.format("%.2f", RotP(r) or 0), string.format("%.2f", r.Yaw or 0), string.format("%.2f", r.Roll or 0),
        props.wire(id), f.item or "", mountOf(a))
    log.debug("build: my blueprint %s built into %s (id %s)", f.key, cls, id)
    -- And what it hangs on, as drops.lua tells of one it hears of first. The others make such an item
    -- loose, at a place in the world: a couch a guest built on a boat under way lay 29 m behind it
    -- there, or slid off the deck, and the guest's own went after it.
    if not told and M.plainPiece(a) and require("drops").builtOn(a) then props.sendFastened(id, a.RootComponent) end
end

-- A portable module (petrol generator, 2026-11-20) is not attached to
-- anything, so AttachSpawnedActor never runs for it. Then the module is a new
-- actor with a module component where the blueprint stood, one that was not
-- there when the blueprint was placed; never a character.
-- Copies of other players' drops (props.claimedPaths) and the hidden batteries
-- on their puppets (peerpower) are never it either.
local MODULE_COMPONENT = "/Script/Voyage.VoyageModuleComponent"
-- Nor a tool or lamp a player carries or wears: a cancelled wall stair's
-- blueprint was taken as built into the host's own headlamp
-- (BP_Equipment_Light_Nebular_V2_Headlight_C on BP_FirstPersonCharacter,
-- user 2026-12-18), and every game got that instead of the blueprint's end.
-- Held tools are VoyageEquipmentActor (gear.lua sends them); anything hanging
-- on a pawn belongs to that pawn.
local EQUIPMENT, PAWN = "/Script/Voyage.VoyageEquipmentActor", "/Script/Engine.Pawn"
local function carried(a)
    local ok, yes = pcall(function()
        local e = StaticFindObject(EQUIPMENT)
        if e and e:IsValid() and a:IsA(e) then return true end
        local pa, pw = a:GetAttachParentActor(), StaticFindObject(PAWN)
        return (pa and pa:IsValid() and pw and pw:IsValid() and pa:IsA(pw)) == true
    end)
    return ok and yes
end
M.carried = carried
-- Nor a module loaded from the save (placed.fromSave: its runtime id): one
-- that streams in after the blueprint was first seen is not in f.near either.
-- A joiner set down 2.3 km away saw four saved turbine blueprints and the
-- modules around them load in the same second; the blueprints went, and each
-- was taken as built into a module that had stood there all along (a sonar,
-- two switches, a wind turbine). The others got a module for each, and three
-- turbines stood in one place in the host's save for good (2026-12-16 23:23,
-- found 2026-12-18). Not the tag Restored: things made this session have it.
local function fromSave(a)
    local pl = package.loaded.placed
    local ok, yes = pcall(function() return pl and pl.fromSave(a) end)
    return ok and yes == true
end
M.fromSave = fromSave
-- And only what a blueprint made: the game tags every actor a blueprint
-- spawns "Fabricated" before it attaches it (BP_Location_Fabricator's event
-- graph, read 2026-12-18: Tags.AddUnique 'ExcludeFromModuleGroups' and
-- 'Fabricated', then AttachSpawnedActor, always in that order). Whatever
-- stands near a vanished blueprint without that tag was not built from one.
local function fabricated(a)
    local ok, yes = pcall(function() return a:ActorHasTag(FName("Fabricated")) end)
    return ok and yes == true
end
local function guessModule(f)
    local modCls = StaticFindObject(MODULE_COMPONENT)
    local pp = package.loaded.peerpower
    local best, bestD
    for p, a in pairs(actorsNear(f.loc)) do
        if not f.near[p] and not (props.claimedPaths and props.claimedPaths[p]) and not (pp and pp.playerOfSocket(p))
            and not notModule(pathOf(a:GetClass())) and not carried(a) and not fromSave(a) and fabricated(a) then
            local c = a:GetComponentByClass(modCls)
            if c and c:IsValid() then
                local d = dist(a:K2_GetActorLocation(), f.loc)
                if not bestD or d < bestD then best, bestD = a, d end
            end
        end
    end
    return best
end

local function vanished(path, f)
    if not spawnedBy[path] and not f.guessed then
        local okG, g = pcall(guessModule, f)
        if okG and g then
            f.guessed = true
            spawnedBy[path] = pathOf(g)
            claim(spawnedBy[path])
            -- Said in every log: the game calls AttachSpawnedActor for each
            -- build today, so this line tells when the hook missed one.
            log("build: no hook hit for %s, new module where it stood: %s", f.key, pathOf(g))
        end
    end
    local spawned = spawnedBy[path]
    if spawned then
        local a = StaticFindObject(spawned)
        if a and a:IsValid() then
            local id = idOf(a)
            if id then
                spawnedBy[path] = nil
                return sendBuilt(f, a, id)
            end
            waitingId[path] = waitingId[path] or { f = f, since = now() }
            return
        end
        spawnedBy[path] = nil
    end
    -- Gone where the player could not see it go (or the player's place is
    -- unknown): the world unloaded it. bpgone took it out of every game
    -- (audit #17); it is parked and taken back when it loads again.
    local okW, d = pcall(function()
        local pawn = localPC().Pawn
        if not (pawn and pawn:IsValid()) then return nil end
        return dist(pawn:K2_GetActorLocation(), f.at or f.loc)
    end)
    if not (okW and d and d <= WITNESS) then
        if f.raw then
            dormant[f.raw] = f
            log.debug("build: blueprint %s gone far from the player, counted as unloaded (id %s)", f.key, f.raw)
        else
            log("build: blueprint %s gone far from the player and without a save id, no bpgone", f.key)
        end
        return
    end
    -- No module from the hook: the blueprint was removed. Guessing "a new
    -- actor with a save id where it stood" took the player standing there,
    -- and the other game summoned a second player character (2026-11-15).
    heardLook[f.key] = nil
    net.send("bpgone", f.key)
    log.debug("build: my blueprint %s removed", f.key)
end

-- A blueprint without a save id yet is described again only after a while.
local DESCRIBE_AGAIN = 5
local describeTried = {}   -- path -> time

-- A parked blueprint loaded again (see dormant): its entry goes back under
-- the new path, unannounced. Returns true when the blueprint was handled.
local function wake(path, fab)
    local okI, raw = pcall(idOf, fab)
    local f = okI and raw and dormant[raw]
    if not f then return false end
    dormant[raw] = nil
    if f.removed then
        destroyLocal(path)
        log.debug("build: blueprint %s loaded again, removed by the others meanwhile", f.key)
        return true
    end
    fabs[path] = f
    -- Muted before it went (a copy, a renamed one from the save): the game
    -- may have used up that mute when it unloaded it.
    if f.muted then props.suppressGone(raw) end
    log.debug("build: blueprint %s loaded again", f.key)
    return true
end

local function poll()
    local seen = {}
    local list, complete = listOf(FAB)
    for _, fab in ipairs(list) do
        local path = pathOf(fab)
        seen[path] = true
        local woke = not fabs[path] and next(dormant) ~= nil and wake(path, fab)
        local known = fabs[path]
        if known then
            -- Where it is now (on a moving boat not where it was placed).
            pcall(function()
                local v = fab:K2_GetActorLocation()
                known.at = { X = v.X, Y = v.Y, Z = v.Z }
            end)
        end
        if not woke and not fabs[path] and now() - (describeTried[path] or -100) >= DESCRIBE_AGAIN then
            describeTried[path] = now()
            local ok, f = pcall(describe, fab)
            if not ok and not M.reported then
                M.reported = true
                log.error("build error (describe %s): %s", path, tostring(f))
            end
            if ok and f.key ~= "" then
                fabs[path] = f
                if not M.firstDone then
                    -- Blueprints that came with the save exist in both games.
                    f.fromSave = true
                elseif fromSave(fab) then
                    -- Streamed in later from the save, far from where the
                    -- player was at the start: no new blueprint. A guest 537 m
                    -- from the boat sent the four saved turbine blueprints on
                    -- it as new, and the host made a second of each beside its
                    -- own (user 2026-12-18, 04:36).
                    f.fromSave = true
                    log.debug("build: blueprint %s from the save loaded in (id %s)", path, f.key)
                elseif not f.item then
                    log("build: new blueprint %s without item", path)
                else
                    local rawId = idOf(fab)
                    if rawId then props.markOwn(rawId) f.key = props.wire(rawId) end
                    net.send("bp", f.key, table.unpack(bpLine(f)))
                    log.debug("build: new blueprint %s (%s, id %s)", path, f.item, f.key)
                end
            end
        end
    end
    -- Only a complete list says which blueprints came with the save.
    if complete then M.firstDone = true end
    -- A blueprint placed this session before this game joined is in the save
    -- under the host's bare id, and the others name it by its placer's key.
    -- The host's id map (props) arrives after the first poll, a few lines a
    -- tick, so the key of a save blueprint is looked up again each poll: with
    -- the bare id kept, needmat, bpgone and built for it never matched here.
    local function rename(f)
        if f.fromSave and f.raw then
            local key = props.wire(f.raw)
            if key ~= f.key then
                log.debug("build: blueprint %s from the save file is called %s on the others", f.key, key)
                f.key, f.muted = key, true
                -- Built or removed here, bpgone/built say so under the key;
                -- a gone for it too took the placer's original over there.
                props.suppressGone(f.raw)
            end
        end
    end
    for _, f in pairs(fabs) do rename(f) end
    -- Parked ones too: they come back under the name the others use.
    for _, f in pairs(dormant) do rename(f) end
    for path, w in pairs(waitingId) do
        local a = spawnedBy[path] and StaticFindObject(spawnedBy[path])
        local id = a and a:IsValid() and idOf(a)
        if id then
            waitingId[path], spawnedBy[path] = nil, nil
            local ok, err = pcall(sendBuilt, w.f, a, id)
            if not ok then log.error("build error: %s", tostring(err)) end
        elseif not (a and a:IsValid()) or now() - w.since > WAIT_ID_SECONDS then
            waitingId[path], spawnedBy[path] = nil, nil
            log("build: module from %s got no save id, guessing", w.f.key)
            local ok, err = pcall(vanished, path, w.f)
            if not ok then log.error("build error: %s", tostring(err)) end
        end
    end
    -- A list that missed some: nothing is judged gone this poll.
    if not complete then return end
    for path in pairs(describeTried) do
        if not seen[path] then describeTried[path] = nil end
    end
    for path, f in pairs(fabs) do
        if not seen[path] then
            if f.loc then recentRemote[#recentRemote + 1] = { loc = f.loc, t = now() } end
            fabs[path] = nil
            local ok, err = pcall(vanished, path, f)
            if not ok then log.error("build error: %s", tostring(err)) end
        end
    end
end

-- Item -> module class pairs learnt from finished builds are kept in a file,
-- so a blueprint of a module built once before shows a ghost from then on.
-- Until 0.3.30 byggklasser.txt.
local CLASS_FILE = require("store").renamed("ue4ss/Mods/CoopSync/byggklasser.txt", "ue4ss/Mods/CoopSync/build_classes.txt")

-- What a blueprint can never turn into; such a pair is ignored wherever it
-- comes from (old build_classes.txt lines, the other game's message).
function notModule(classPath)
    return classPath:find("Character", 1, true) or classPath:find("Spawner", 1, true) or classPath:find("/AI/", 1, true)
end
M.notModule = notModule

function M.learn(itemPath, classPath)
    if notModule(classPath) then return end
    if classOf[itemPath] == classPath then return end
    classOf[itemPath] = classPath
    local f = io.open(CLASS_FILE, "a")
    if f then f:write(itemPath, "|", classPath, "\n") f:close() end
end

function M.init(netModule, logFn, nowFn, propsModule, consoleFn, localPCFn)
    net, log, now, props, console, localPC = netModule, log.of(logFn), nowFn, propsModule, consoleFn, localPCFn
    local f = io.open(CLASS_FILE, "r")
    if f then
        for line in f:lines() do
            local item, cls = line:match("^([^|]+)|(.+)$")
            if item and not notModule(cls) then classOf[item] = cls end
        end
        f:close()
    end
end

-- Runs in the world once it has settled.
-- Materials ------------------------------------------------------------------
-- The game builds a blueprint by itself once the placer's inventory holds what
-- it needs. What the placer lacks is asked of a player standing near the
-- blueprint (their ghost of it), who gives it: parts first, raw materials in a
-- later round if they have none of the parts. The given items go into the
-- placer's inventory, where the game picks them up.
--
-- With several players near, one is asked per round, in turn (needmat goes to
-- that player only): asked all at once, each gave the full amount. The answer
-- (givemat) goes to the asker only: sent to everyone, everyone got the items.
local NEED_SECONDS = 2
local GIVE_RANGE = 1500     -- cm from the blueprint
local PLAYER_INVENTORY = 1  -- EVoyageInventoryType::PlayerInventory
local quietUntil = {}       -- key -> time; a give is on its way, do not ask again yet
local lastNeed = 0
-- When both players had a blueprint needing the same parts, each gave its
-- parts to the other's and asked them back, every few seconds, for ever
-- (2026-11-15). A player that is asking for its own gives nothing to a player
-- in a higher slot and still gives to a lower one, so of any two the lower
-- slot's blueprint is finished first (host before guest, as it was with two).
local lastAsk = -100
local ASKING_SECONDS = NEED_SECONDS * 3
local askTurn = {}          -- key -> rounds asked, picks whose turn it is to be asked
-- A blueprint from the save is in every game and the host asks for it. Guests
-- standing at one that the host does not have loaded would wait for ever, so
-- the lowest slot among them asks instead, once the host has been silent
-- about that blueprint for a while. Never with two players: the only one who
-- could give is the host.
local hostAsked = {}        -- key -> time the host last asked this game for it
local HOST_ASKS_SECONDS = 30
local ELECT_WAIT = 10       -- s at the blueprint before a guest asks: the host's turn comes round first

-- A requirement map as a list of { item, count } (UE4SS hands it over as a
-- Lua table of wrapped keys and values).
local function entries(m)
    local list = {}
    local function add(k, v)
        local okK, key = pcall(function() return k:get() end)
        key = (okK and key) or k
        local okV, val = pcall(function() return v:get() end)
        val = (okV and val) or v
        if key and tonumber(val) then list[#list + 1] = { item = key, n = tonumber(val) } end
    end
    if type(m) == "table" then
        for k, v in pairs(m) do add(k, v) end
    else
        pcall(function() m:ForEach(add) end)
    end
    return list
end

local function encodeItems(list)
    local parts = {}
    for _, e in ipairs(list) do parts[#parts + 1] = pathOf(e.item) .. "=" .. e.n end
    return table.concat(parts, ";")
end

local function decodeItems(s)
    local list = {}
    for path, n in (s or ""):gmatch("([^=;]+)=(%d+)") do list[#list + 1] = { path = path, n = tonumber(n) } end
    return list
end

local function missingFor(fab)
    -- Paid and being built, it lacks nothing. The requirements below are the whole
    -- recipe again then, and what is in the blueprint is no longer in the backpack:
    -- the other player's went over in full, for nothing (test rig 2027-01-02).
    local lacks = {}
    fab:GetMissingRequirements({}, lacks)
    if #entries(lacks.OutRequirements or lacks) == 0 then return {}, {} end
    local r = {}
    fab.VoyageFabricator:CalculateFabricationRequirements(fab.FabricationItemOrPattern, r, 1)
    local res = r.Result or r
    -- LocalItems lagged behind what had just been given, so the same items
    -- were asked for again and again; the player's own count is used too.
    local have = {}
    for _, e in ipairs(entries(res.LocalItems)) do have[pathOf(e.item)] = e.n end
    local inv = M.playerInventory()
    local function haveOf(item)
        local own = 0
        if inv then pcall(function() own = inv:GetNumItems(item) end) end
        return math.max(have[pathOf(item)] or 0, own)
    end
    local function short(m)
        local out = {}
        for _, e in ipairs(entries(m)) do
            local lack = e.n - haveOf(e.item)
            if lack > 0 then out[#out + 1] = { item = e.item, n = lack } end
        end
        return out
    end
    return short(res.ItemsRequired), short(res.MaterialsRequired)
end

-- May this guest ask for a blueprint that came with the save? givers: slots
-- within range of it, lowest first.
local function guestAsksSaved(f, at, givers)
    local me = mySlot()
    -- The host asks one player per round, and a round in which that player
    -- gives takes some 6 s: with many players at the blueprint the host's turn
    -- to ask this one comes round less often than HOST_ASKS_SECONDS.
    local silent = math.max(HOST_ASKS_SECONDS, 8 * (#givers + 1))
    local ok = me ~= nil and givers[1] > me     -- neither the host nor a lower guest is there
        and now() - (hostAsked[f.key] or -100) > silent
    if ok then
        local okP, d = pcall(function() return dist(localPC().Pawn:K2_GetActorLocation(), at) end)
        ok = okP and d <= GIVE_RANGE
    end
    if not ok then f.electSince = nil return false end
    f.electSince = f.electSince or now()
    return now() - f.electSince >= ELECT_WAIT
end

-- Only the player at the blueprint asks for it: the host asked for every
-- blueprint from the save while a guest stood within GIVE_RANGE of it, from
-- anywhere, so the guest building there gave its materials away into the
-- host's backpack, where nothing used them (user 2026-12-13). Now this player
-- must be within ASK_RANGE and no other player nearer: that one is building.
local ASK_RANGE = 500       -- cm from the blueprint

-- Pure: may a player mine cm from the blueprint ask, with the others at
-- the distances in theirs?
function M.mayAsk(mine, theirs)
    if not mine or mine > ASK_RANGE then return false end
    for _, d in ipairs(theirs or {}) do
        if d < mine then return false end
    end
    return true
end

local function askForMaterials()
    if now() - lastNeed < NEED_SECONDS then return end
    lastNeed = now()
    -- Where the other players are, read once per round, in slot order.
    local others = {}
    if M.peers then
        M.peers.each(function(slot, actor)
            local okL, l = pcall(function() return actor:K2_GetActorLocation() end)
            if okL and l then others[#others + 1] = { slot = slot, loc = l } end
        end)
    end
    if #others == 0 then return end
    for path, f in pairs(fabs) do
        if (quietUntil[f.key] or 0) <= now() and not f.copy then
            local fab = StaticFindObject(path)
            -- A player gives only from within GIVE_RANGE, and the requirement
            -- query has an out parameter that UE4SS never frees (see
            -- boat.moveActor): asked only while someone is that close.
            local givers = {}
            local okN, at = pcall(function() return fab:K2_GetActorLocation() end)
            if fab and fab:IsValid() and okN and at then
                local okM, mine = pcall(function() return dist(localPC().Pawn:K2_GetActorLocation(), at) end)
                local closer = {}
                for _, o in ipairs(others) do
                    local d = dist(o.loc, at)
                    if d <= GIVE_RANGE then givers[#givers + 1] = o.slot end
                    closer[#closer + 1] = d
                end
                if not (okM and M.mayAsk(mine, closer)) then givers = {} end
            end
            -- Nobody there: the wait before a guest asks starts anew when
            -- someone comes (guestAsksSaved is not reached without givers).
            if #givers == 0 then f.electSince = nil end
            -- A blueprint from the save is in every game: one game asks (the
            -- host, see guestAsksSaved), or each would ask the others for the
            -- same materials.
            if #givers > 0 and (props.isHost or not f.fromSave or guestAsksSaved(f, at, givers)) then
                local ok, parts, raw = pcall(missingFor, fab)
                if ok and (#parts > 0 or #raw > 0) then
                    lastAsk = now()
                    askTurn[f.key] = (askTurn[f.key] or 0) + 1
                    local to = givers[(askTurn[f.key] - 1) % #givers + 1]
                    net.sendTo(to, "needmat", f.key, encodeItems(parts), encodeItems(raw))
                elseif not ok and not M.needReported then
                    M.needReported = true
                    log.error("build error (needs): %s", tostring(parts))
                end
            end
        end
    end
end

function M.playerInventory()
    local okP, inv = pcall(function() return localPC():GetInventoryComponent(PLAYER_INVENTORY) end)
    if okP and inv and inv:IsValid() then return inv end
end
local playerInventory = M.playerInventory

-- What this game gave and the receiver has not confirmed yet (audit #54): the
-- items left this inventory before the asker had them. A receiver that left
-- (crashed, or its slot taken again) before the line arrived, or could not
-- take everything, lost them. Each handover has an id (givemat field 5); the
-- receiver answers with gotmat and what it could not take, which comes back
-- here, and a receiver that leaves first gets nothing: all of it comes back.
-- A gotmat lost on the way leaves the handover open until KEEP s have passed.
--   pending: id -> { to = slot, key, items = { {item, n} }, at }
local hand = { pending = {}, seq = 0, KEEP = 60 }

-- Items back into this player's inventory.
function hand.back(list, why)
    if #list == 0 then return end
    local inv = playerInventory()
    if not inv then log.warn("build: inventory not found, %s does not come back (%s)", encodeItems(list), why) return end
    for _, e in ipairs(list) do
        local ok, err = pcall(function() inv:AddItems({ [e.item] = e.n }, true, true, 0) end)
        if not ok then log.error("build: could not take back %s: %s", pathOf(e.item), tostring(err)) end
    end
    log("build: %s back (%s)", encodeItems(list), why)
end

function hand.prune()
    for id, p in pairs(hand.pending) do
        if now() - p.at > hand.KEEP then hand.pending[id] = nil end
    end
end

-- gotmat: the receiver took the handover, rest (path=n;...) it could not.
function hand.confirmed(id, rest, from)
    local p = id and hand.pending[id]
    if not (p and p.to == from) then return end
    hand.pending[id] = nil
    local back = {}
    for _, r in ipairs(decodeItems(rest)) do
        for _, e in ipairs(p.items) do
            if e.n > 0 and pathOf(e.item) == r.path then
                local k = math.min(e.n, r.n)
                e.n = e.n - k
                back[#back + 1] = { item = e.item, n = k }
                break
            end
        end
    end
    hand.back(back, string.format("player %d did not take all for %s", from, p.key))
end

-- The receiver left before it confirmed. Not when this game ends the session
-- itself (net.me is gone then): the others may have the items already.
function hand.left(slot)
    if net.me == nil then return end
    for id, p in pairs(hand.pending) do
        if p.to == slot then
            hand.pending[id] = nil
            if now() - p.at <= hand.KEEP then
                hand.back(p.items, string.format("player %d left before the receipt for %s", slot, p.key))
            end
        end
    end
end

local function giveMaterials(key, partsText, rawText, from)
    -- The items go back to the asker alone; without a sender they would be lost.
    if not from then return end
    hand.prune()
    if from == net.HOST then hostAsked[key] = now() end
    if (quietUntil[key] or 0) > now() then return end
    -- bad: something is wrong (always logged); the other reasons are routine.
    local function skip(why, bad)
        M.skipLogged = M.skipLogged or {}
        if M.skipLogged[key] ~= why then
            M.skipLogged[key] = why
            if bad then log("build: gives nothing to %s: %s", key, why)
            else log.debug("build: gives nothing to %s: %s", key, why) end
        end
    end
    -- The asker's blueprint is shown here as a ghost or a copy, or, when it
    -- came with the save, this game has the blueprint itself.
    local ghost = ghosts[key] and StaticFindObject(ghosts[key])
    if not (ghost and ghost:IsValid()) then
        ghost = nil
        for path, f in pairs(fabs or {}) do
            if f.key == key and (f.fromSave or f.copy) then ghost = StaticFindObject(path) end
        end
    end
    if not (ghost and ghost:IsValid()) then return skip("no ghost or own copy here") end
    -- Asking myself: nothing for a higher slot (see lastAsk). Without a slot
    -- of my own the old rule: the host yields nothing, a guest gives.
    local me = mySlot()
    local keep = props.isHost
    if me then keep = from > me end
    if keep and now() - lastAsk < ASKING_SECONDS then return skip("lacks the materials for its own blueprint") end
    local pawn = localPC().Pawn
    if not (pawn and pawn:IsValid()) then return skip("no player") end
    local d = dist(pawn:K2_GetActorLocation(), ghost:K2_GetActorLocation())
    if d > GIVE_RANGE then return skip(string.format("too far away (%.0f cm)", d)) end
    local inv = playerInventory()
    if not inv then return skip("cannot find the inventory", true) end
    local function take(list)
        local given = {}
        for _, e in ipairs(list) do
            local item = StaticFindObject(e.path)
            local has = item and item:IsValid() and inv:GetNumItems(item) or 0
            local n = math.min(has, e.n)
            if n > 0 then
                local ok, removed = pcall(function() return inv:RemoveItem(item, n, -1, true) end)
                if ok and removed and removed > 0 then given[#given + 1] = { item = item, n = removed } end
            end
        end
        return given
    end
    local given = take(decodeItems(partsText))
    if #given == 0 then given = take(decodeItems(rawText)) end
    if #given == 0 then return skip("has none of what is needed") end
    quietUntil[key] = now() + 4
    hand.seq = hand.seq + 1
    local id = tostring(hand.seq)
    hand.pending[id] = { to = from, key = key, items = given, at = now() }
    net.sendTo(from, "givemat", key, encodeItems(given), id)
    if log.debugOn then log.debug("build: gave %s to blueprint %s on %s", encodeItems(given), key, who(from)) end
end

-- givemat is sent to the asker only, so what arrives is for this player. The
-- giver has already taken the items out of its inventory: they are taken in
-- even when the blueprint has gone meanwhile, or they would be lost. rest is
-- decodeItems(text): each entry's n is lowered by what the inventory took, the
-- rest goes back to the giver (gotmat, M.handle), also when this fails.
local function receiveMaterials(key, text, from, rest)
    local inv = playerInventory()
    if not inv then log.warn("build: cannot find my inventory for given material") return end
    local mine = false
    for _, f in pairs(fabs or {}) do
        if f.key == key and not f.copy then mine = true end
    end
    if not mine then log("build: material from %s to %s, which is not my blueprint (accepted anyway)", who(from), key) end
    quietUntil[key] = now() + 4
    for _, e in ipairs(rest) do
        local item = StaticFindObject(e.path)
        if item and item:IsValid() then
            local okB, before = pcall(function() return inv:GetNumItems(item) end)
            local ok, err = pcall(function() inv:AddItems({ [item] = e.n }, true, true, 0) end)
            if not ok then log.error("build: could not receive %s: %s", e.path, tostring(err))
            else
                -- Not counted: taken as all in, rather than given twice.
                local okA, after = pcall(function() return inv:GetNumItems(item) end)
                local took = (okB and okA and tonumber(before) and tonumber(after)) and after - before or e.n
                e.n = math.max(0, e.n - math.max(0, took))
            end
        else
            log.warn("build: %s does not exist here, goes back", e.path)
        end
    end
    log.debug("build: got %s for blueprint %s from %s", text, key, who(from))
end

-- A player has left: its ghosts can be neither built nor removed here, so
-- they go. Real copies stay (they are in the save and can be built), and so
-- does everything else: the slot's next player starts with nothing here.
local function peerLeft(slot)
    for key, owner in pairs(ghostOwner) do
        if owner == slot then
            pcall(removeGhost, key)
            log.debug("build: ghost %s gone, player %d has left", key, slot)
        end
    end
    for key, owner in pairs(placers) do
        if owner == slot then placers[key] = nil end
    end
    for _, f in pairs(fabs or {}) do
        if f.owner == slot then f.owner = nil end
    end
    hand.left(slot)
end

local listening = false
local function listen()
    if listening or not M.peers then return end
    listening = true
    M.peers.onLeave(peerLeft)
    -- A player whose puppet has just been made (joined, or loaded the world
    -- again) has not seen the looks sent before: they are sent again.
    M.peers.onPuppet(function() sentLook = {} end)
end

function M.tick()
    listen()    -- once: tick runs again for every session
    local okL, errL = pcall(sendLooks)
    if not okL and not M.lookReported then M.lookReported = true log.error("build error (color): %s", tostring(errL)) end
    if now() - lastPoll < POLL_SECONDS then return end
    lastPoll = now()
    fabs = fabs or {}
    hand.prune()
    poll()
    askForMaterials()
end

-- For drift.lua: the blueprints in this game (path -> { key, ... }; own ones,
-- real copies of others' and those from the save, nil before the first poll)
-- and the ghosts shown for others' (key -> path). Read only.
-- Parked blueprints are still there, only not loaded: they count too.
function M.ledger()
    if not (fabs and next(dormant)) then return fabs, ghosts end
    local all = {}
    for path, f in pairs(fabs) do all[path] = f end
    for raw, f in pairs(dormant) do
        if not f.removed then all["dormant:" .. raw] = f end
    end
    return all, ghosts
end

-- The repair (drift.lua's M.HEAL) --------------------------------------------
-- drift.lua finds that the blueprint keys here are not the host's and hands
-- each key that differs to M.heal; this game is a guest then.
--
-- A key the host has and this game lacks (take): a blueprint cannot be made
-- from its key, so the keys of one repair are collected and asked of the
-- host in one line, "bpask|key|key|...". The host says each one it can
-- describe to the asker alone, as the bp line of the first time (and bplook
-- when the look is known), with the placer's slot as a sixteenth field, so
-- the copy or ghost made here belongs to the player it belonged to the first
-- time. It is shown through the bp handler like any other: a key that has
-- come meanwhile, or asked for twice, makes nothing (showGhost).
--   What the host says again: its own blueprint and one from the save (from
--   the entry), a real copy and a ghost of another player's (the line they
--   were made from), each also when parked. What it does not: a key it has
--   no entry for (built or removed meanwhile) and an entry without an item;
--   both are logged and nothing is guessed.
--   A blueprint whose placer is the asker is not shown there: it went out of
--   that game (built or removed with the line lost, or unloaded before it
--   had a save id), and a copy of it would stand next to the original when
--   that loads again. It stays reported.
--
-- A key only this game has (extra):
--   a blueprint placed here: its bp never reached the host, so it is said
--     again to everyone, as the first time (who has it makes nothing);
--   anything else (a ghost, a real copy, one from the save): it is gone at
--     the host and the bpgone or built for it was lost, so it goes here as a
--     bpgone from the host would take it. A blueprint placed here is never
--     removed so (removeRemote keeps it).
-- A finished blueprint leaves the ledger in every game (the builder's poll
-- drops it, built removes it in the others), so it is never asked back; in
-- the seconds a builder waits for its module's save id (waitingId) the key
-- is still elsewhere, and is not asked for from here.
--
-- M.heal.PART: characters of keys in one bpask; more go in several lines.
-- coopnet takes no line above 256 KB, and drift.lua sends its entries in
-- lines of this length (HEAL.PART): over a thousand keys.
local asks = {}

-- This game's entry for a key, a loaded one before a parked one. own: only
-- a blueprint placed here.
local function entryOf(key, own)
    for _, f in pairs(fabs or {}) do
        if f.key == key and not (own and (f.copy or f.fromSave)) then return f end
    end
    for _, f in pairs(dormant) do
        if f.key == key and not f.removed and not (own and (f.copy or f.fromSave)) then return f end
    end
end

-- Host: one blueprint again for the guest that lacks it.
local function sayAgain(to, key)
    local f = entryOf(key)
    local line, placer
    if f then
        line = f.said or bpLine(f)
        if f.copy then placer = f.owner
        elseif not f.fromSave then placer = mySlot() end
    elseif ghosts[key] then
        line, placer = ghostSaid[key], ghostOwner[key]
    else
        log("build: player %d asks for blueprint %s, which is not here (any more): not said", to, key)
        return false
    end
    if not line then
        log("build: blueprint %s cannot be described for player %d (no item or place known here), not said", key, to)
        return false
    end
    -- Without a placer (one from the save, a copy whose placer has left) it
    -- is the host's, as the sender of the line.
    net.sendTo(to, "bp", key, line[1], line[2], line[3], line[4], line[5], line[6], line[7], line[8], line[9],
        line[10], line[11], line[12], placer)
    local own, heard = sentLook[key], heardLook[key]
    if own then
        local r, g, b, fade = own:match("^(.-)|(.-)|(.-)|(.-)$")
        if r then net.sendTo(to, "bplook", key, r, g, b, fade) end
    elseif heard then
        net.sendTo(to, "bplook", key, heard[1], heard[2], heard[3], heard[4])
    end
    return true
end

local function answerAsk(msg)
    local to = tonumber(msg.from)
    if not (props.isHost and to) then return end
    -- Before the first complete list the entries here are not all there.
    if not M.firstDone then
        log("build: player %d asks for blueprints before they are listed here, not answered", to)
        return
    end
    local said, n = 0, 0
    for i = 3, #msg do
        n = n + 1
        if sayAgain(to, msg[i]) then said = said + 1 end
    end
    log("build: player %d asked for %d blueprints it lacks, %d said again", to, n, said)
end

M.heal = {
    PART = 16000,
    -- A text when the keys here are not the ones to compare yet. The host's
    -- id map names the blueprints from the save, and poll renames them up to
    -- POLL_SECONDS after the name has come: until then such a blueprint has
    -- an old key here (it would be removed as "only here") and lacks its new
    -- one (it would be asked for, and a copy made next to it).
    ready = function()
        if not M.firstDone then return "the blueprints here are not listed yet" end
        if props.idsReady and not props.idsReady() then return "the host's names have not all come" end
        for _, t in ipairs({ fabs or {}, dormant }) do
            for _, f in pairs(t) do
                if f.fromSave and f.raw and props.wire(f.raw) ~= f.key then
                    return "a blueprint from the save is being renamed"
                end
            end
        end
        asks = {}
        return nil
    end,
    take = function(key)
        -- In this game's world too, only not loaded: a copy would stand beside it.
        if props.savedHere(key) then return end
        for _, w in pairs(waitingId) do
            if w.f.key == key then error("being finished here, its built line is on the way") end
        end
        asks[#asks + 1] = key
    end,
    extra = function(key)
        local f = entryOf(key, true)
        if not f then
            -- A blueprint that came with the save is a real one of the game's,
            -- and what is from the save is told from what this player just
            -- placed by the first poll alone: one placed in the second before
            -- it would count as saved. A repair never destroys such a
            -- blueprint; it stays, and stays reported.
            local any = entryOf(key)
            if any and any.fromSave then
                log.debug("build: blueprint %s is from the save and not loaded at the host: kept", key)
                return
            end
            removeRemote(key, "not at the host any more")
            log("build: blueprint %s is not at the host any more, removed here", key)
            return
        end
        local line = bpLine(f)
        if not line then error("my blueprint has no item, it cannot be announced") end
        net.send("bp", key, table.unpack(line))
        -- Its look goes again with the next change of look (sendLooks).
        sentLook[key] = nil
        log("build: my blueprint %s is not at the host, said again", key)
    end,
    done = function()
        local keys = asks
        asks = {}
        local part, len = {}, 0
        for _, key in ipairs(keys) do
            if len > 0 and len + #key + 1 > M.heal.PART then
                net.sendHost("bpask", table.unpack(part))
                part, len = {}, 0
            end
            part[#part + 1] = key
            len = len + #key + 1
        end
        if #part > 0 then
            net.sendHost("bpask", table.unpack(part))
            log("build: asked the host for %d blueprints that are not here", #keys)
        end
    end,
}

function M.reset()
    fabs, ghosts, M.firstDone = nil, {}, false
    ghostOwner, placers = {}, {}
    ghostSaid, heardLook, asks = {}, {}, {}
    sentLook = {}
    spawnedBy, waitingId = {}, {}
    M.madeFor = {}
    describeTried, recentRemote, dormant = {}, {}, {}
    quietUntil, askTurn, hostAsked, lastAsk = {}, {}, {}, -100
    hand.pending = {}
end

local function num(s) return tonumber(s) or 0 end

function M.handle(msg)
    local kind = msg[1]
    if kind == "bp" then
        -- 16: the placer, when the host says a blueprint again for a repair
        -- (M.heal). Only the host's word is taken for it.
        local from = msg.from
        local placer = msg.from == net.HOST and tonumber(msg[16]) or nil
        if placer and placer ~= msg.from then
            if placer == mySlot() then
                log("build: the host still has my blueprint %s, which is gone here; not shown", tostring(msg[3]))
                return true
            end
            from = placer
        end
        if from and msg[3] then placers[msg[3]] = from end
        local ok, err = pcall(showGhost, msg[3], msg[4], { X = num(msg[5]), Y = num(msg[6]), Z = num(msg[7]) },
            Rot(0, num(msg[8]), 0), msg, from)
        if not ok then log.error("build error (ghost): %s", tostring(err)) end
        return true
    elseif kind == "bpask" then
        local ok, err = pcall(answerAsk, msg)
        if not ok then log.error("build error (ask): %s", tostring(err)) end
        return true
    elseif kind == "bplook" then
        if props.isHost and msg[3] then
            local l = heardLook[msg[3]] or {}
            l[1], l[2], l[3], l[4] = msg[4], msg[5], msg[6], msg[7]
            heardLook[msg[3]] = l
        end
        local ok, err = pcall(applyLook, msg[3], num(msg[4]), num(msg[5]), num(msg[6]), num(msg[7]))
        if not ok then log.error("build error (color): %s", tostring(err)) end
        return true
    elseif kind == "bpgone" then
        local ok, err = pcall(removeRemote, msg[3], "removed at " .. who(msg.from))
        if not ok then log.error("build error: %s", tostring(err)) end
        return true
    elseif kind == "needmat" then
        local ok, err = pcall(giveMaterials, msg[3], msg[4], msg[5], msg.from)
        if not ok then log.error("build error (give): %s", tostring(err)) end
        return true
    elseif kind == "givemat" then
        -- 5: the handover's id, answered on every path (gotmat).
        local rest = decodeItems(msg[4])
        local ok, err = pcall(receiveMaterials, msg[3], msg[4], msg.from, rest)
        if not ok then log.error("build error (receive): %s", tostring(err)) end
        if msg[5] and msg.from then
            local back = {}
            for _, e in ipairs(rest) do
                if e.n > 0 then back[#back + 1] = e.path .. "=" .. e.n end
            end
            net.sendTo(msg.from, "gotmat", msg[3], msg[5], table.concat(back, ";"))
        end
        return true
    elseif kind == "gotmat" then
        local ok, err = pcall(hand.confirmed, msg[4], msg[5], msg.from)
        if not ok then log.error("build error (receipt): %s", tostring(err)) end
        return true
    elseif kind == "built" then
        local ok, err = pcall(buildRemote, msg[3], msg[4], { X = num(msg[5]), Y = num(msg[6]), Z = num(msg[7]) },
            Rot(num(msg[8]), num(msg[9]), num(msg[10])), msg[11], msg[12], msg, msg.from)
        if not ok then log.error("build error (module): %s", tostring(err)) end
        return true
    end
    return false
end

return M
