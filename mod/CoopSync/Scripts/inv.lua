-- The guest's own inventory. The guest loads the host's save, which carries the
-- host's inventory; that is replaced by the guest's own, kept in a file per
-- host and world on the guest's computer (the start kit the first time). The
-- vault is left alone: prog.lua handles it with the skills.
local M = {}
local dlog = require("dbg").log

local INV_CLASS = "/Script/Voyage.VoyageBaseInventoryComponent"
local VAULT = 2             -- EVoyageInventoryType::PlayerVault
local SAVE_SECONDS = 20

-- What a new player starts with (singleplayer: head light and repair tool).
-- A guest with nothing saved started with nothing at all: no head light
-- while the host had one (players' report 2026-12-10). It keeps these from
-- the host's character in the save, left where they are: emptying destroyed
-- the worn head light's actor, and both guests' games crashed a frame
-- later on their first join (2026-12-10). A head light the save has not
-- got is given (through the backpack, as a worn line of a file).
local HEADLIGHT = "/Game/Data/Assets/Equipment/Head/DA_Equipment_HeadLight.DA_Equipment_HeadLight"
M.STARTER = {
    [HEADLIGHT] = true,
    ["/Game/Data/Assets/Equipment/Hands/DA_Equipment_RepairTool.DA_Equipment_RepairTool"] = true,
}
M.STARTER_LINES = { [HEADLIGHT] = "EquipmentComponent|1|" .. HEADLIGHT .. "|1|1|30|" }

local log, localPC, lobby, ioName, props
local restored = false
-- Guest: the restore broke off (restored only says it was tried). The file
-- is the only copy of the guest's things: not written over until the next
-- world load (audit #19), as hostBroken for the host.
local guestBroken = false
-- Guest: lines of its file that the restore could neither put back nor lay
-- down; written on in both guest files and tried again at the next load.
local carried = {}
local keysLogged = false
local lastSave = 0

local function pathOf(obj)
    return obj:GetFullName():match("%S+%s+(%S+)")
end

-- The files, in the game's io folder: guest_inventory_<key>.txt (a guest's
-- things per host world, its .missing.txt beside it) and
-- host_inventory_<world>.txt (the host's own player, its .bak beside it).
-- Until 0.3.28 they were inv_<key>.txt (.saknas.txt) and spelare_<world>.txt:
-- an old one is renamed the first time its name is asked for.
local OLD_PREFIX = { guest_inventory_ = "inv_", host_inventory_ = "spelare_" }
local renamed = {}

local function exists(p)
    local f = io.open(p, "r")
    if f then f:close() return true end
    return false
end

local function invPath(prefix, key)
    local dir = "ue4ss/Mods/CoopSync/io/" .. ioName .. "/"
    local p = dir .. prefix .. key .. ".txt"
    if not renamed[p] then
        renamed[p] = true
        local old = dir .. OLD_PREFIX[prefix] .. key
        if not exists(p) and exists(old .. ".txt") then
            os.rename(old .. ".txt", p)
            -- What lies beside it.
            if exists(old .. ".txt.bak") then os.rename(old .. ".txt.bak", p .. ".bak") end
            if exists(old .. ".saknas.txt") then os.rename(old .. ".saknas.txt", dir .. prefix .. key .. ".missing.txt") end
            log("inventarie: %s heter nu %s", old .. ".txt", p)
        end
    end
    return p
end

local function filePath()
    local key = lobby.guestKey()
    return key and invPath("guest_inventory_", key)
end

local function namePath()
    local key = lobby.guestNameKey()
    return key and invPath("guest_inventory_", key)
end

-- The host's own player, kept by the mod: after a death the game saves the
-- world without the player (inventories, vault, battery, health all reset).
local function hostFilePath()
    local world = lobby.home()
    return world and invPath("host_inventory_", world)
end

local includeVault = false
local HOST_RESTORE_DELAY = 20
local hostSeen, hostBroken

local function inventories()
    local list, seen = {}, {}
    for _, owner in ipairs({ localPC().Pawn, localPC() }) do
        local ok, comps = pcall(function() return owner:K2_GetComponentsByClass(StaticFindObject(INV_CLASS)) end)
        for _, c in ipairs((ok and comps) or {}) do
            local okG, obj = pcall(function() return c:get() end)
            local inv = (okG and obj) or c
            local okT, t = pcall(function() return inv.Type end)
            local addr = inv:GetAddress()
            if not seen[addr] and (includeVault or not (okT and t == VAULT)) then
                seen[addr] = true
                list[#list + 1] = inv
            end
        end
    end
    return list
end

-- One line per occupied slot: inventory|slot|item path|count|flags|version|bytes
local function snapshot()
    local lines, unreadable = {}, 0
    for _, inv in ipairs(inventories()) do
        local name = inv:GetFName():ToString()
        local byName = {}
        local okA, all = pcall(function() return inv:GetAllItems() end)
        -- Returned as a plain Lua table of item objects.
        for _, e in ipairs((okA and type(all) == "table" and all) or {}) do
            local okG, it = pcall(function() return e:get() end)
            it = (okG and it) or e
            if it:IsValid() then byName[it:GetFName():ToString()] = pathOf(it) end
        end
        -- Some inventories report a huge slot count; the guest hung looping it.
        for i = 0, math.min(inv:GetLastOccupiedSlot(), 2000) do
            if inv:IsSlotOccupied(i) then
                local o = {}
                if inv:GetSlot(i, o) then
                    local s = o.OutItemData or (o.AssetName and o)
                    if not s then
                        if not keysLogged then
                            keysLogged = true
                            local keys = {}
                            for k, v in pairs(o) do keys[#keys + 1] = tostring(k) .. "=" .. type(v) end
                            log("inventarie: GetSlot gav %s", table.concat(keys, ", "))
                        end
                    end
                    local path = s and byName[s.AssetName:ToString()]
                    if not s then
                        unreadable = unreadable + 1
                    elseif path then
                        local bytes = {}
                        local raw = s.Data.ItemData
                        if type(raw) == "table" then
                            -- UE4SS 4 gives RemoteUnrealParams; tostring wrote their addresses.
                            for _, v in ipairs(raw) do bytes[#bytes + 1] = tostring(type(v) == "number" and v or v:get()) end
                        else
                            pcall(function() raw:ForEach(function(_, v) bytes[#bytes + 1] = tostring(v:get()) end) end)
                        end
                        lines[#lines + 1] = table.concat({ name, i, path, s.Data.ItemCount, s.Data.Flags, s.Data.Version,
                            table.concat(bytes, ",") }, "|")
                    else
                        unreadable = unreadable + 1
                        log("inventarie: hittar inte föremålet %s i %s", s.AssetName:ToString(), name)
                    end
                end
            end
        end
    end
    return lines, unreadable
end

local SURV = "/Script/Voyage.VoyageSurvivalComponent"
local HEALTH, ELECTRICITY = 8, 0

local function survival(p) return p:GetComponentByClass(StaticFindObject(SURV)) end

-- GetSlot (and GetAttributeValue) have out parameters, which UE4SS 3.0.1
-- never frees (see boat.moveActor): an inventory whose item counts, last slot
-- and battery have not changed is read in full again only every FULL_EVERY.
local FULL_EVERY = 900
local lastPrint, lastFull, lastPath = nil, -1e9, nil

local function fingerprint()
    local parts = {}
    for _, inv in ipairs(inventories()) do
        parts[#parts + 1] = string.format("%s:%d:%d", inv:GetFName():ToString(), inv:GetTotalNumItems(), inv:GetLastOccupiedSlot())
    end
    pcall(function()
        parts[#parts + 1] = string.format("%.0f", localPC().Pawn.PlayerModuleComponent:GetResourceAmount(ELECTRICITY) / 25)
    end)
    pcall(function()
        local h = {}
        survival(localPC().Pawn):GetAttributeValue(HEALTH, h)
        parts[#parts + 1] = string.format("%.0f", h.OutValue or 0)
    end)
    return table.concat(parts, "|")
end

-- force: written even when the fingerprint is unchanged (flush). tail: lines
-- written after the snapshot (the guest's carried lines).
local function save(path, extra, force, tail)
    if not path then return end
    local okF, fp = pcall(fingerprint)
    -- A new file (the host saved into another slot, so the world has a new name)
    -- is written even if nothing changed: skipped, the new slot's file stayed an
    -- old one and 2an lost the grinder and backpack at the next start (2026-12-01).
    if not force and okF and fp == lastPrint and path == lastPath and os.time() - lastFull < FULL_EVERY then return end
    local lines, unreadable = snapshot()
    -- A partial file would lose the rest of the guest's things next time.
    if unreadable > 0 then return end
    if type(extra) == "function" then extra = extra() end
    if extra then table.insert(lines, 1, extra) end
    for _, line in ipairs(tail or {}) do lines[#lines + 1] = line end
    local f = io.open(path, "w")
    if not f then return end
    f:write(table.concat(lines, "\n"), "\n")
    f:close()
    -- Only a file written counts: a failed extra() or open is tried again at
    -- the next save, not after FULL_EVERY.
    lastPrint, lastFull, lastPath = okF and fp or nil, os.time(), path
end

local function bodyLine(p)
    local h = {}
    survival(p):GetAttributeValue(HEALTH, h)
    return string.format("#kropp|%.3f|%.3f", p.PlayerModuleComponent:GetResourceAmount(ELECTRICITY), h.OutValue or 0)
end

local function setBody(p, battery, health)
    local pm = p.PlayerModuleComponent
    local cur = pm:GetResourceAmount(ELECTRICITY)
    if battery > cur then
        if pm:AddResource(ELECTRICITY, battery - cur) <= 0 then pm:ForceAddResource(ELECTRICITY, battery - cur) end
    elseif battery < cur then
        pm:RemoveResource(ELECTRICITY, cur - battery, 0)
    end
    if health > 0 then survival(p):SetAttributeValue(HEALTH, health, true) end
end

-- A new guest's body: the host's battery and health came with the host's
-- save (user 2026-12-10). Full, as a new player in singleplayer.
local function freshBody(p)
    local pm = p.PlayerModuleComponent
    local battery = pm:GetMaxResourceAmount(ELECTRICITY)
    local s = survival(p)
    local o = {}
    local health = (s:HasAttribute(HEALTH) and s:GetAttributeMaxValue(HEALTH, o)) and o.OutValue or 0
    setBody(p, battery, health)
    return battery, health
end
M.freshBody = freshBody

local function itemCount()
    local n = 0
    for _, inv in ipairs(inventories()) do
        local ok, all = pcall(function() return inv:GetAllItems() end)
        n = n + #((ok and type(all) == "table" and all) or {})
    end
    return n
end

local function loadItem(path)
    local item = StaticFindObject(path)
    if not (item and item:IsValid()) then
        pcall(LoadAsset, path:match("^(.-)%.") or path)
        item = StaticFindObject(path)
    end
    return item and item:IsValid() and item or nil
end

local pendingWorn  -- worn items laid down at restore, waiting for their state
local pendingEquip -- worn items put in the backpack at restore, waiting to be moved to their slot

local function equipTick()
    if not pendingEquip or os.clock() < pendingEquip.at then return end
    local items = pendingEquip.items
    pendingEquip = nil
    local byName = {}
    for _, inv in ipairs(inventories()) do byName[inv:GetFName():ToString()] = inv end
    local pack = byName.WeightInventory
    if not pack then return end
    for _, e in ipairs(items) do
        local target = byName[e.comp]
        local short = e.path:match("[^%.]+$") or e.path
        local o = {}
        local here = pack:IsSlotOccupied(e.packSlot) and pack:GetSlot(e.packSlot, o)
        local s = here and (o.OutItemData or o)
        if not (target and s and e.path:find(s.AssetName:ToString(), 1, true)) then
            log("inventarie: %s ligger inte kvar i ryggsäcken plats %d, flyttas inte", short, e.packSlot)
        elseif target:IsSlotOccupied(e.slot) then
            log("inventarie: %s plats %d upptagen, %s blir kvar i ryggsäcken", e.comp, e.slot, short)
        else
            -- The actor it spawns on the player is not a drop for the other game.
            props.dropQuietUntil = os.time() + 5
            local ok, r = pcall(function() return target:TransferSlot(pack, e.packSlot, e.slot, e.count) end)
            log("inventarie: %s på igen (%s plats %d): %s %s", short, e.comp, e.slot, tostring(ok), tostring(r))
        end
    end
end

-- A line carried on in the guest's file: a backpack line goes into a free
-- slot next time (its own may be taken by then); any other line as it was.
local function carryLine(line)
    local rest = line:match("^WeightInventory|%d+|(.*)$")
    return rest and ("WeightInventory|ledig|" .. rest) or line
end

-- Returns how many slots were filled, the file's lines that were not put
-- back (as they stand in the file), and of those the ones not laid on the
-- ground either, to be carried on (carryLine). Throws when it cannot go
-- through.
-- Empties an inventory but for the first slot of each start kit item, which
-- stays where it is. Returns the start kit paths kept.
local function clearToStarter(name, inv, kept)
    local paths = {}
    local okA, all = pcall(function() return inv:GetAllItems() end)
    for _, e in ipairs((okA and type(all) == "table" and all) or {}) do
        local okG, it = pcall(function() return e:get() end)
        it = (okG and it) or e
        if it:IsValid() then paths[it:GetFName():ToString()] = pathOf(it) end
    end
    local keepSlot = {}
    for i = 0, math.min(inv:GetLastOccupiedSlot(), 2000) do
        local o = {}
        if inv:IsSlotOccupied(i) and inv:GetSlot(i, o) then
            local s = o.OutItemData or (o.AssetName and o)
            local path = s and paths[s.AssetName:ToString()]
            if path and M.STARTER[path] and not kept[path] then
                kept[path] = true
                keepSlot[i] = true
            end
        end
    end
    if not next(keepSlot) then
        inv:ClearItems(true)
        return
    end
    for i = 0, math.min(inv:GetLastOccupiedSlot(), 2000) do
        if not keepSlot[i] and inv:IsSlotOccupied(i) then
            local o = {}
            local s = inv:GetSlot(i, o) and (o.OutItemData or (o.AssetName and o))
            inv:RemoveSlot(i, (s and s.Data and s.Data.ItemCount) or 1, true)
        end
    end
    dlog("inventarie: %s tömd utom startutrustningen", name)
end

-- A guest's file without its body line (none at all, or written before
-- 0.3.28, when only the host's had one): full values, not the host's.
local function giveFreshBody()
    local okB, battery, health = pcall(freshBody, localPC().Pawn)
    if okB then log("spelare: ny gäst, batteri %.0f och liv %.0f fulla", battery, health)
    else log("spelare: fulla värden: %s", tostring(battery)) end
end

local function restore(path, clear)
    local byName = {}
    for _, inv in ipairs(inventories()) do byName[inv:GetFName():ToString()] = inv end
    -- Nothing to empty or fill: the guest would keep the host's things and
    -- write them as its own.
    if clear and not next(byName) then error("no inventories") end
    local f = path and io.open(path, "r")
    local kept = {}
    if clear then
        -- Emptying destroys the equipped items' actors, which share save ids
        -- with the host's (same save): their removal must not reach the host.
        props.muteGone(5)
        -- Worn first: a start kit item worn is the one kept, not one in the backpack.
        local names = {}
        for name in pairs(byName) do names[#names + 1] = name end
        local function worn(n) return (n == "EquipmentComponent" or n == "WeaponHolsterComponent") and 0 or 1 end
        table.sort(names, function(a, b)
            if worn(a) ~= worn(b) then return worn(a) < worn(b) end
            return a < b
        end)
        for _, name in ipairs(names) do
            local inv = byName[name]
            local ok, err = pcall(function()
                if f then inv:ClearItems(true) else clearToStarter(name, inv, kept) end
            end)
            if not ok then log("inventarie: tömma %s: %s", name, tostring(err)) end
        end
    end
    -- Nothing saved: the start kit, as a file of the lines it lacks. Those
    -- that cannot be put back are not kept aside or carried on.
    local starter = not f
    local fileLines = {}
    if f then
        for line in f:lines() do fileLines[#fileLines + 1] = line end
        f:close()
    else
        local given = {}
        if clear then
            for p, line in pairs(M.STARTER_LINES) do
                if not kept[p] then
                    fileLines[#fileLines + 1] = line
                    given[#given + 1] = p:match("[^%.]+$")
                end
            end
        end
        if clear then giveFreshBody() end
        if #given > 0 then
            log("inventarie: inget sparat för %s, börjar med startutrustningen, får %s", tostring(path), table.concat(given, ", "))
        else
            log("inventarie: inget sparat för %s, börjar med startutrustningen", tostring(path))
        end
        if #fileLines == 0 then return 0, {}, {} end
    end
    local n, failed = 0, 0
    -- AddToSlot straight into the equipment or holster crashed (headlight, pistol,
    -- 2026-11), and laid on the ground behind the loading view worn things were
    -- lost (player report 2026-12-06). They go into the backpack, and the game's
    -- own TransferSlot moves them to their slot a moment later (equipTick).
    local lines, packedAt, wornLines = {}, {}, {}
    local hadBody = false
    for _, line in ipairs(fileLines) do
        if line:match("^EquipmentComponent|") or line:match("^WeaponHolsterComponent|") then
            wornLines[#wornLines + 1] = line
        else
            lines[#lines + 1] = line
        end
    end
    -- Last, so their free backpack slots do not take the slots of the backpack's own lines.
    for _, line in ipairs(wornLines) do
        local comp, wslot = line:match("^([^|]*)|(%d+)|")
        lines[#lines + 1] = (line:gsub("^[^|]*|%d+|", "WeightInventory|ledig|"))
        packedAt[#lines] = { orig = line, comp = comp, slot = tonumber(wslot) }
    end
    local packFailed = {}
    local missed = {}   -- lines not put back, as in the file
    local toEquip = {}
    local wornItems = {}
    local function addWorn(line)
        local itemPath, count, flags, bytes = line:match("^[^|]*|%d+|([^|]*)|(%d+)|(%d+)|%-?%d+|(.*)$")
        local item = itemPath and loadItem(itemPath)
        local list = {}
        if bytes and not bytes:find("Remote", 1, true) then
            for b in bytes:gmatch("%d+") do list[#list + 1] = tonumber(b) end
        end
        if item then wornItems[#wornItems + 1] = { item = item, count = tonumber(count), path = itemPath, flags = tonumber(flags), bytes = list, orig = line } end
        return item ~= nil
    end
    for li, line in ipairs(lines) do
        local name, slot, itemPath, count, flags, version, bytes = line:match("^([^|]*)|([%dledig]+)|([^|]*)|(%d+)|(%d+)|(%-?%d+)|(.*)$")
        local inv = name and byName[name]
        local full = false
        if inv and slot == "ledig" then
            local free = inv:GetNextEmptySlot()
            -- No free slot: not into slot -1, carried on (or laid down, worn).
            if free < 0 then full = true else slot = tostring(free) end
        end
        local item = itemPath and loadItem(itemPath)
        local battery, health = line:match("^#kropp|([%d%.]+)|([%d%.]+)$")
        if battery then
            hadBody = true
            local ok, err = pcall(setBody, localPC().Pawn, tonumber(battery), tonumber(health))
            if ok then dlog("spelare: batteri %s, liv %s: %s", battery, health, "ok")
            else log("spelare: batteri %s, liv %s: %s", battery, health, tostring(err)) end
        elseif inv and item and full then
            failed = failed + 1
            packFailed[li] = true
            missed[#missed + 1] = packedAt[li] and packedAt[li].orig or line
            log("inventarie: ingen ledig plats i %s för %s", name, itemPath)
        elseif inv and item then
            local data = { ItemCount = tonumber(count), Flags = tonumber(flags), Version = tonumber(version) }
            local list = {}
            -- Old files hold addresses ("RemoteUnrealParam: 0000...") instead of bytes.
            if not bytes:find("Remote", 1, true) then
                for b in bytes:gmatch("%d+") do list[#list + 1] = tonumber(b) end
            end
            dlog("inventarie: lägger %s i %s plats %s", itemPath:match("[^%.]+$") or itemPath, name, slot)
            -- A byte list in the struct crashed the game (UE4SS 4, drops.lua): the
            -- item goes in without its state, which is then written into the slot.
            local okA, added = pcall(function() return inv:AddToSlot(item, tonumber(slot), data, true) end)
            if okA and added and added > 0 and #list > 0 then
                local okS, errS = pcall(function()
                    inv.Items:ForEach(function(k, v)
                        if k:get() ~= tonumber(slot) then return end
                        local arr = v:get().Data.ItemData
                        for i, b in ipairs(list) do arr[i] = b end
                    end)
                end)
                if okS then dlog("inventarie: tillstånd för %s (%d byte): %s", itemPath:match("[^%.]+$") or itemPath, #list, "ok")
                else log("inventarie: tillstånd för %s (%d byte): %s", itemPath:match("[^%.]+$") or itemPath, #list, tostring(errS)) end
            end
            if okA and added and added > 0 then
                n = n + 1
                local p = packedAt[li]
                if p then toEquip[#toEquip + 1] = { comp = p.comp, slot = p.slot, packSlot = tonumber(slot), count = tonumber(count), path = itemPath } end
            else
                failed = failed + 1
                log("inventarie: kunde inte lägga %s i %s: %s", itemPath, name, tostring(added))
                packFailed[li] = true
                missed[#missed + 1] = packedAt[li] and packedAt[li].orig or line
            end
        elseif line ~= "" then
            failed = failed + 1
            packFailed[li] = true
            missed[#missed + 1] = packedAt[li] and packedAt[li].orig or line
            log("inventarie: hoppar över %s", line:sub(1, 120))
        end
    end
    -- A full backpack: laid down as before rather than lost. What can be
    -- neither put back nor laid down is carried on in the file (audit #20).
    local carry = {}
    for li, line in ipairs(lines) do
        if packFailed[li] then
            local p = packedAt[li]
            if not p then
                carry[#carry + 1] = carryLine(line)
            else
                log("inventarie: ryggsäcken tog inte %s, läggs på marken", p.comp)
                if not addWorn(p.orig) then carry[#carry + 1] = p.orig end
            end
        end
    end
    if #toEquip > 0 then pendingEquip = { at = os.clock() + 1, items = toEquip } end
    if #wornItems > 0 then
        -- Our own things laid down here are not drops for the other games.
        -- drops.lua mutes only its own sending for these seconds (the copies of
        -- what the up to seven others drop meanwhile are still made), and marks
        -- what it kept quiet as made here, so that picking one up does not
        -- remove the object with the same new save id in the other games.
        props.dropQuietUntil = os.time() + 5
        local okD, errD = pcall(function()
            local pawn = localPC().Pawn
            local l, fw = pawn:K2_GetActorLocation(), pawn:GetActorForwardVector()
            local items = {}
            for _, w in ipairs(wornItems) do items[w.item] = (items[w.item] or 0) + w.count end
            local transform = {
                Translation = { X = l.X + fw.X * 120, Y = l.Y + fw.Y * 120, Z = l.Z + 40 },
                Rotation = { X = 0, Y = 0, Z = 0, W = 1 }, Scale3D = { X = 1, Y = 1, Z = 1 },
            }
            StaticFindObject("/Script/Voyage.Default__VoyageInventoryUtils"):SpawnActorsForItems(
                pawn:GetWorld(), transform, items, { bSimulatePhysics = true, bAwake = true }, 0)
            -- Spawned without their own state, weapons were sometimes recycled into
            -- materials when picked up (todo 21/11); the state is written into each
            -- one's slot once they exist (wornTick).
            local withState = {}
            for _, w in ipairs(wornItems) do if #w.bytes > 0 then withState[#withState + 1] = w end end
            if #withState > 0 then pendingWorn = { at = os.clock() + 1, loc = transform.Translation, items = withState, tries = 0 } end
        end)
        for _, w in ipairs(wornItems) do
            if okD then dlog("inventarie: buren %s läggs på marken: %s", w.path:match("[^%.]+$") or w.path, "ok")
            else
                log("inventarie: buren %s läggs på marken: %s", w.path:match("[^%.]+$") or w.path, tostring(errD))
                carry[#carry + 1] = w.orig
            end
        end
    end
    if starter then
        log("inventarie: startutrustning %d platser (%d misslyckades)", n, failed)
        return n, {}, {}
    end
    log("inventarie: återställt %d platser (%d misslyckades) från %s", n, failed, path)
    if clear and not hadBody then giveFreshBody() end
    return n, missed, carry
end

local INV_COMP = "/Script/Voyage.VoyageBaseInventoryComponent"
local function wornTick()
    if not pendingWorn or os.clock() < pendingWorn.at then return end
    local pw = pendingWorn
    pw.tries, pw.at = pw.tries + 1, os.clock() + 1
    local cls = StaticFindObject(INV_COMP)
    for _, a in ipairs(FindObjects(0, "BP_DynamicMeshActor_C", "", 0, 0x30, false) or {}) do
        pcall(function()
            if not a:IsValid() then return end
            local l = a:K2_GetActorLocation()
            if (l.X - pw.loc.X) ^ 2 + (l.Y - pw.loc.Y) ^ 2 + (l.Z - pw.loc.Z) ^ 2 > 600 ^ 2 then return end
            local inv = a:GetComponentByClass(cls)
            if not (inv and inv:IsValid()) then return end
            for i, w in ipairs(pw.items) do
                if inv:GetNumItems(w.item) > 0 then
                    local done = false
                    inv.Items:ForEach(function(_, v)
                        if done then return end
                        local data = v:get().Data
                        local arr = data.ItemData
                        if arr:GetArrayNum() > 0 then return end
                        for j, b in ipairs(w.bytes) do arr[j] = b end
                        if w.flags then data.Flags = w.flags end
                        done = true
                    end)
                    if done then
                        dlog("inventarie: tillstånd för buren %s (%d byte) på marken", w.path:match("[^%.]+$") or w.path, #w.bytes)
                        table.remove(pw.items, i)
                        return
                    end
                end
            end
        end)
    end
    if #pw.items == 0 or pw.tries >= 5 then
        for _, w in ipairs(pw.items) do log("inventarie: hittade inte buren %s på marken", w.path) end
        pendingWorn = nil
    end
end

function M.init(logFn, localPCFn, lobbyModule, io, propsModule)
    log, localPC, lobby, ioName, props = logFn, localPCFn, lobbyModule, io, propsModule
end

local function hasLines(path)
    local f = path and io.open(path, "r")
    if not f then return false end
    local any = false
    for line in f:lines() do
        if line ~= "" and line:sub(1, 1) ~= "#" then any = true break end
    end
    f:close()
    return any
end

-- Lines of the mod's copy that are things carried or worn (not the vault, which
-- prog.lua refills from the skills, and not the body line).
local function carriedLines(path)
    local f = path and io.open(path, "r")
    if not f then return 0 end
    local n = 0
    for line in f:lines() do
        if line ~= "" and line:sub(1, 1) ~= "#" and not line:match("^VaultInventory|") then n = n + 1 end
    end
    f:close()
    return n
end
M.carriedLines = carriedLines
-- Whether the world gave the player back too little: nothing, or a quarter or
-- less of the copy's things. The game gives the photo drone at load on its own;
-- with it the count was 1 and a player loaded without lamp, pistol and
-- backpack was not put back, then saved over empty (user 2026-12-10).
function M.loadedTooLittle(n, saved)
    return n == 0 and saved > 0 or (saved >= 4 and n * 4 <= saved)
end

-- The host: a world loaded with an empty player while the mod's copy has
-- things is one saved after a death; the copy is put back.
local function hostTick(now, p)
    local path = hostFilePath()
    if not path then return end
    includeVault = true
    if not restored then
        -- Adding items spawns the equipped ones; at the moment the mod
        -- registers its hooks after the load that crashed UE4SS.
        hostSeen = hostSeen or now
        if now - hostSeen < HOST_RESTORE_DELAY then return end
        restored = true
        lastSave = now
        -- Without the vault: prog.lua refills it from the skills at load, so with it
        -- the count was never 0 and an emptied player was never put back (player
        -- reports 2026-12-07); 20 s later the empty player overwrote the copy.
        includeVault = false
        local n = itemCount()
        includeVault = true
        local saved = carriedLines(path)
        -- The copy as it was at this load, kept until the next load: the file
        -- is written over every SAVE_SECONDS, a loss seen later was gone with it.
        local src = io.open(path, "r")
        local data = src and src:read("*a")
        if src then src:close() end
        if data and data ~= "" then
            local keep = io.open(path .. ".load.bak", "w")
            if keep then keep:write(data) keep:close() end
        end
        if M.loadedTooLittle(n, saved) and hasLines(path) then
            log("spelare: världen gav %d föremål, kopian har %d, lägger tillbaka från %s", n, saved, path)
            local bak = data and io.open(path .. ".bak", "w")
            if bak then bak:write(data) bak:close() end
            local ok, err = pcall(restore, path, false)
            if not ok then
                hostBroken = true
                log("spelare-fel vid återställning, sparar inte över filen: %s", tostring(err))
            end
        else
            dlog("spelare: %d föremål i världen (kopian %d), ingen återställning", n, saved)
        end
        return
    end
    if hostBroken or now - lastSave < SAVE_SECONDS then return end
    lastSave = now
    local okD, dead = pcall(function() return survival(p):IsDead() end)
    if not okD or dead then return end
    local ok, err = pcall(save, path, function() return bodyLine(p) end)
    if not ok then log("spelare-fel vid sparning: %s", tostring(err)) end
end

-- Guest: lines of its file that the restore could not put back, added to
-- guest_inventory_<key>.missing.txt (they would be gone from the file with the next write).
local function keepAside(missed)
    local path = filePath()
    local aside = path and (path:gsub("%.txt$", ".missing.txt"))
    local f = aside and io.open(aside, "a")
    if not f then return end
    f:write(table.concat(missed, "\n"), "\n")
    f:close()
    log("inventarie: %d rader gick inte att lägga tillbaka, sparade i %s", #missed, aside)
end

-- Guest: the file, and the copy under the host's name (namePath).
local function guestSave(force)
    -- The body too (battery, health): without it a guest took over the
    -- host's values at every join (user 2026-12-10). Not while dead.
    save(filePath(), function()
        local p = localPC().Pawn
        local okD, dead = pcall(function() return survival(p):IsDead() end)
        if okD and not dead then return bodyLine(p) end
    end, force, carried)
    local np = namePath()
    if not np then return end
    local src = io.open(filePath(), "r")
    local data = src and src:read("*a")
    if src then src:close() end
    if data and data ~= "" then
        local dst = io.open(np, "w")
        if dst then dst:write(data) dst:close() end
    end
end

-- Called on the mod tick once the world has settled (main.lua waits 30 s).
function M.tick(now)
    local okW, errW = pcall(wornTick)
    if not okW then pendingWorn = nil log("inventarie: tillstånd på marken: %s", tostring(errW)) end
    local okE, errE = pcall(equipTick)
    if not okE then log("inventarie: ta på igen: %s", tostring(errE)) end
    local p = localPC().Pawn
    if not (p and p:IsValid()) then return end
    -- In a vehicle (gyro, boat wheel, drone) the pawn is the vehicle: its empty
    -- boxes were read as the player's inventory and the file written empty
    -- (user 2026-12-01). Nothing is read or written until back in the body.
    if not p:IsA(StaticFindObject("/Script/Engine.Character")) then return end
    if lobby.role() == "host" then return hostTick(now, p) end
    if lobby.role() ~= "guest" or not lobby.guestKey() then return end
    includeVault = false
    if not restored then
        restored = true
        local path = filePath()
        -- Joined another way than last time (LAN instead of Steam, a new address): the
        -- same host's file by its name (issue #4 point 2, 2026-12-05).
        if not hasLines(path) and hasLines(namePath()) then
            log("inventarie: inget sparat för %s, tar %s (samma värd och värld)", tostring(path), namePath())
            path = namePath()
        end
        -- Back as the guest in a copy of a world it hosted itself: its things are in
        -- its own host file for that world (user 2026-12-05, swapping host).
        local origin = lobby.ownOrigin()
        local own = origin and invPath("host_inventory_", origin)
        if origin and not hasLines(path) then
            if hasLines(own) then
                log("inventarie: förra värdens egna saker från %s", own)
                path = own
            end
        end
        -- In a copy another guest made of a world this game was a guest in
        -- too: its things are in the name file from then (audit #22).
        if not hasLines(path) then
            for _, k in ipairs(lobby.copyNameKeys() or {}) do
                local p = invPath("guest_inventory_", k)
                if hasLines(p) then
                    log("inventarie: inget sparat för %s, tar %s (kopia av en värld vi var gäst i)", tostring(path), p)
                    path = p
                    break
                end
            end
        end
        local ok, n, missed, carry = pcall(restore, path, true)
        -- Not from the own host file (its vault lines are not the guest's).
        carried = (ok and path ~= own and carry) or {}
        if not ok then
            guestBroken = true
            log("inventarie-fel vid återställning, sparar inte över filen: %s", tostring(n))
        elseif #missed > 0 and path ~= own then
            -- Kept aside, or they were gone with the next write. Not from the
            -- own host file: its vault lines are not put back by design.
            local ok2, err2 = pcall(keepAside, missed)
            if not ok2 then log("inventarie: %s", tostring(err2)) end
        end
        lastSave = now
        return
    end
    if guestBroken then return end
    if now - lastSave >= SAVE_SECONDS then
        lastSave = now
        local ok, err = pcall(guestSave)
        if not ok then log("inventarie-fel vid sparning: %s", tostring(err)) end
    end
end

-- Guest: the file written at once, when the player is about to leave the
-- world (the pause menu opens, the lost-host dialog is answered, a kick,
-- following the host). Every SAVE_SECONDS alone, what went into a box in the
-- last seconds before leaving was in the file and the box both at the next
-- join (audit #18). Only where the tick would write: in the body, after a
-- restore that went through, with no worn thing still waiting for its slot.
-- why: for the log. Returns whether it wrote.
function M.flush(why)
    if not (lobby and localPC) then return false end
    -- The guest's place too (spot.lua), at the same moments.
    pcall(function() require("spot").flush(why) end)
    local okP, p = pcall(function() return localPC().Pawn end)
    if not (okP and p and p:IsValid()) or not p:IsA(StaticFindObject("/Script/Engine.Character")) then return false end
    if lobby.role() ~= "guest" or not lobby.guestKey() then return false end
    if not restored or guestBroken or pendingEquip then return false end
    local ok, err = pcall(guestSave, true)
    if ok then dlog("inventarie: sparat före %s: %s", tostring(why), "ok")
    else log("inventarie: sparat före %s: %s", tostring(why), tostring(err)) end
    return ok
end

-- A new world load starts over.
function M.reset()
    restored, hostSeen, pendingWorn, pendingEquip, guestBroken, carried = false, nil, nil, nil, false, {}
end

return M
