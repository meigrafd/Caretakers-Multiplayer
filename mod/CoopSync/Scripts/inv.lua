-- The guest's own inventory. The guest loads the host's save, which carries the
-- host's inventory; that is replaced by the guest's own, kept in a file per
-- host and world on the guest's computer (the start kit the first time). The
-- vault is left alone: prog.lua handles it with the skills.
local M = {}
local log = require("log")
local native = require("native")
local writeWhole = require("wholefile")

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

local localPC, lobby, ioName, props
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

-- The files here are the only copies of a player's things: written whole, or
-- the old one stays. Said once per file until a write goes through.
local writeFailed = {}
local function writeFile(path, text)
    local done, why = writeWhole(path, text)
    if not done and not writeFailed[path] then
        log.error("inventory: %s could not be written, what was there is kept: %s", path, tostring(why))
    end
    writeFailed[path] = not done or nil
    return done
end

local function readAll(path)
    local f = io.open(path, "r")
    local data = f and f:read("a")
    if f then f:close() end
    return data
end

local function pathOf(obj)
    return obj:GetFullName():match("%S+%s+(%S+)")
end

-- The files, in the game's io folder: guest_inventory_<key>.txt (a guest's
-- things per host world, its .missing.txt beside it) and
-- host_inventory_<world id>.txt (the host's own player, its .bak beside it).
-- Until 0.3.28 they were inv_<key>.txt (.saknas.txt) and spelare_<world>.txt,
-- and until 0.3.30 the key by the host's name was spelled namn_
-- (store.oldKey): an old one is renamed the first time its name is asked for.
local OLD_PREFIX = { guest_inventory_ = "inv_", host_inventory_ = "spelare_" }
local renamed = {}

-- The names a file may still have, newest first: { name without ending,
-- ending of the file beside it that lists what is missing }.
local function oldNames(prefix, key)
    local out = {}
    local oldKey = require("store").oldKey(key)
    if oldKey then out[#out + 1] = { prefix .. oldKey, ".missing.txt" } end
    out[#out + 1] = { OLD_PREFIX[prefix] .. key, ".saknas.txt" }
    if oldKey then out[#out + 1] = { OLD_PREFIX[prefix] .. oldKey, ".saknas.txt" } end
    return out
end

local function exists(p)
    local f = io.open(p, "r")
    if f then f:close() return true end
    return false
end

-- The game died between the two last steps of a write (wholefile.lua).
local function takeTmp(p)
    if not exists(p) and exists(p .. ".tmp") then os.rename(p .. ".tmp", p) end
end

local function ioDir() return "ue4ss/Mods/CoopSync/io/" .. ioName .. "/" end

local function invPath(prefix, key)
    local dir = ioDir()
    local p = dir .. prefix .. key .. ".txt"
    if not renamed[p] then
        renamed[p] = true
        takeTmp(p)
        for _, o in ipairs(oldNames(prefix, key)) do
            local old = dir .. o[1]
            if not exists(p) and exists(old .. ".txt") then
                os.rename(old .. ".txt", p)
                -- What lies beside it.
                if exists(old .. ".txt.bak") then os.rename(old .. ".txt.bak", p .. ".bak") end
                if exists(old .. o[2]) then os.rename(old .. o[2], dir .. prefix .. key .. ".missing.txt") end
                log("inventory: %s is now %s", old .. ".txt", p)
            end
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
-- By the world's id, not its slot: a new world in a used slot got the old
-- one's copy. A world without an id of its own has the slot's name for it, so
-- its file keeps its name. One by the slot's name beside an id, from before 0.3.37, is
-- taken over only where no other world came into the slot since (lobby.sameSlot).
local function hostFilePath()
    local world = lobby.worldId()
    if not world then return nil end
    local p = invPath("host_inventory_", world)
    local slot = lobby.sameSlot and lobby.sameSlot()
    if slot and slot ~= world and not exists(p) then
        local old = invPath("host_inventory_", slot)
        if exists(old) then
            os.rename(old, p)
            log("player: the mod's copy of %s goes by the world's id now (%s)", slot, world)
        end
    end
    return p
end

local includeVault = false
local HOST_RESTORE_DELAY = 20
local hostSeen, hostBroken

-- The player's body. In a seat (boat wheel, gyro, drone) the pawn is the
-- vehicle and the body sits in it: nothing is read then (M.tick), except for
-- the save on leaving the world (M.flush), which names the body here.
local bodyPawn, seated
local function ownPawn() return seated or localPC().Pawn end

local function inventories()
    local list, seen = {}, {}
    for _, owner in ipairs({ ownPawn(), localPC() }) do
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

-- The fill of an item with a module of its own (a petrol backpack's fuel) is not
-- in ItemData: it is the module state under "Comp0" in the slot's ItemDataMap
-- (bench 2026-11-25, boxes.mapEncode "key=hex+key=hex"). In it the amount of a
-- resource is a little-endian double right after the type's name,
-- "EModuleResourceType::Petrol" and its 0 byte (106 = 106 on the bench).
-- Without the map in the file a guest's petrol backpack came back empty at
-- every join (a guest's Oni Petromax, 2026-12-14).
M.RESOURCES = { Electricity = 0, Petrol = 1, Oil = 2, SaltWater = 3, FreshWater = 4, Methane = 10,
    Oxygen = 11, Diesel = 16 }

local function hexOf(s) return (s:gsub(".", function(c) return string.format("%02x", c:byte()) end)) end

-- Calls fn(entryStart, valueStart) for each resource marker in enc that stands
-- on a byte boundary of its entry's hex, with the 16 hex digits of a value after it.
local function eachMarker(enc, fn)
    for name, v in pairs(M.RESOURCES) do
        local marker = hexOf("EModuleResourceType::" .. name) .. "00"
        local pos = 1
        while true do
            local i = enc:find(marker, pos, true)
            if not i then break end
            pos = i + 1
            -- The hex starts after the last "=" before it: odd offsets are halves of two bytes.
            local eq = enc:sub(1, i):match(".*()=")
            local j = i + #marker
            if eq and (i - eq - 1) % 2 == 0 and enc:sub(j, j + 15):match("^%x+$") and #enc:sub(j, j + 15) == 16 then
                fn(v, j)
                break
            end
        end
    end
end

-- resource type -> amount for the amounts in an encoded map (above 0, below 1e7).
function M.amountsIn(enc)
    local out = {}
    eachMarker(enc or "", function(t, j)
        local b = {}
        for x in enc:sub(j, j + 15):gmatch("%x%x") do b[#b + 1] = tonumber(x, 16) end
        local ok, amount = pcall(function() return string.unpack("<d", string.char(table.unpack(b))) end)
        if ok and amount == amount and amount > 0 and amount < 1e7 then out[t] = amount end
    end)
    return out
end

-- resource type -> true for every amount the map holds, whatever its value.
function M.typesIn(enc)
    local out = {}
    eachMarker(enc or "", function(t) out[t] = true end)
    return out
end

-- The encoded map with the amount of each type in amounts (type -> amount)
-- written over the one it holds; types it does not hold are left out.
function M.withAmounts(enc, amounts)
    local at = {}
    eachMarker(enc or "", function(t, j) if amounts[t] then at[#at + 1] = { j, amounts[t] } end end)
    for _, a in ipairs(at) do
        enc = enc:sub(1, a[1] - 1) .. hexOf(string.pack("<d", a[2])) .. enc:sub(a[1] + 16)
    end
    return enc
end

local MODULE_CLASS = "/Script/Voyage.VoyageModuleComponent"
local WORN = { EquipmentComponent = true, WeaponHolsterComponent = true }
-- DA name -> resource types its map held at the last snapshot: what the
-- fingerprint reads from the worn actors' modules (nothing else is asked).
local wornTypes = {}

-- The actors on the player by the DA name in theirs, with their module (fillWorn in peerinv.lua).
local function wornModules()
    local out = {}
    local pawn = ownPawn()
    local attached = {}
    pawn:GetAttachedActors(attached, true, true)
    local cls = StaticFindObject(MODULE_CLASS)
    for _, e in ipairs(attached) do
        pcall(function()
            local a = e
            pcall(function() a = e:get() end)
            local daName = a:IsValid() and a:GetFName():ToString():match("(DA_[%w_]+)")
            if daName and not out[daName] then
                local m = a:GetComponentByClass(cls)
                if m and m:IsValid() then out[daName] = m end
            end
        end)
    end
    return out
end

-- A worn item's module is what the player uses up and refills; the slot's map
-- may hold the amount from when it was put on. The live amount is written.
local function moduleFor(daName, modules)
    if not (daName and modules) then return nil end
    if modules[daName] then return modules[daName] end
    -- An actor's name may carry a number after the DA name; or, as
    -- peerinv.fillWorn takes it, its DA part is found in the slot's.
    for n, m in pairs(modules) do
        if n:sub(1, #daName + 1) == daName .. "_" and n:sub(#daName + 2):match("^%d+$") then return m end
    end
    for n, m in pairs(modules) do
        if daName:find(n, 1, true) then return m end
    end
end

local function liveMap(enc, daName, modules)
    local m = moduleFor(daName, modules)
    if not m then return enc end
    local live = {}
    for t in pairs(M.typesIn(enc)) do
        local ok, a = pcall(function() return m and m:GetResourceAmount(t) end)
        if ok and type(a) == "number" and a == a and a >= 0 then live[t] = a end
    end
    -- An empty module (never filled from the slot yet) keeps the slot's amount.
    for t, a in pairs(live) do if a < 0.5 then live[t] = nil end end
    return next(live) and M.withAmounts(enc, live) or enc
end

local function mapOf(data)
    local ok, enc = pcall(function() return require("boxes").mapEncode(data) end)
    return ok and type(enc) == "string" and enc or ""
end

-- One line per occupied slot: inventory|slot|item path|count|flags|version|bytes,
-- and |map (boxes.mapEncode) when the slot has one.
-- st: { lines, unreadable, modules, types }, filled by one inventory after
-- another (snapshotOne), so that a save can read them over several ticks.
local function snapshotOne(inv, st)
    local lines, types = st.lines, st.types
    do
        local name = inv:GetFName():ToString()
        local byName = {}
        local okA, all = pcall(function() return inv:GetAllItems() end)
        -- Returned as a plain Lua table of item objects.
        for _, e in ipairs((okA and type(all) == "table" and all) or {}) do
            local okG, it = pcall(function() return e:get() end)
            it = (okG and it) or e
            if it:IsValid() then byName[it:GetFName():ToString()] = pathOf(it) end
        end
        -- The slots' maps read from the component's own Items (slot -> entry),
        -- as peerinv does: GetSlot's out struct comes back as a Lua table whose
        -- ItemDataMap has no ForEach, so every map read failed and a petrol
        -- backpack was saved empty (user 2026-12-14, after the first fix).
        local maps = {}
        pcall(function()
            inv.Items:ForEach(function(k, v)
                local okK, slot = pcall(function() return k:get() end)
                local okM, enc = pcall(function() return require("boxes").mapEncode(v:get().Data) end)
                if okK and okM and type(enc) == "string" and enc ~= "" then maps[slot] = enc end
            end)
        end)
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
                            log("inventory: GetSlot returned %s", table.concat(keys, ", "))
                        end
                    end
                    local path = s and byName[s.AssetName:ToString()]
                    if not s then
                        st.unreadable = st.unreadable + 1
                    elseif path then
                        local bytes = {}
                        local raw = s.Data.ItemData
                        if type(raw) == "table" then
                            -- UE4SS 4 gives RemoteUnrealParams; tostring wrote their addresses.
                            for _, v in ipairs(raw) do bytes[#bytes + 1] = tostring(type(v) == "number" and v or v:get()) end
                        else
                            pcall(function() raw:ForEach(function(_, v) bytes[#bytes + 1] = tostring(v:get()) end) end)
                        end
                        local line = table.concat({ name, i, path, s.Data.ItemCount, s.Data.Flags, s.Data.Version,
                            table.concat(bytes, ",") }, "|")
                        local map = maps[i] or mapOf(s.Data)
                        if map ~= "" then
                            local daName = path:match("(DA_[%w_]+)$")
                            if WORN[name] and daName and next(M.typesIn(map)) then
                                if st.modules == nil then
                                    local okW, mods = pcall(wornModules)
                                    st.modules = okW and mods or false
                                end
                                map = liveMap(map, daName, st.modules or nil)
                                for t in pairs(M.typesIn(map)) do
                                    types[daName] = types[daName] or {}
                                    types[daName][t] = true
                                end
                            end
                            line = line .. "|" .. map
                        end
                        lines[#lines + 1] = line
                    else
                        st.unreadable = st.unreadable + 1
                        log.warn("inventory: cannot find item %s in %s", s.AssetName:ToString(), name)
                    end
                end
            end
        end
    end
end

local function snapshot()
    local st = { lines = {}, unreadable = 0, types = {} }
    for _, inv in ipairs(inventories()) do snapshotOne(inv, st) end
    wornTypes = st.types
    return st.lines, st.unreadable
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
        parts[#parts + 1] = string.format("%.0f", ownPawn().PlayerModuleComponent:GetResourceAmount(ELECTRICITY) / 25)
    end)
    pcall(function()
        local h = {}
        survival(ownPawn()):GetAttributeValue(HEALTH, h)
        parts[#parts + 1] = string.format("%.0f", h.OutValue or 0)
    end)
    -- Fuel used or filled in a worn item counts as a change too; without it
    -- the file kept the old fill for up to FULL_EVERY. Only the items and types
    -- the last snapshot found with an amount are read.
    if next(wornTypes) then
        pcall(function()
            local modules = wornModules()
            local names = {}
            for daName in pairs(wornTypes) do names[#names + 1] = daName end
            table.sort(names)
            for _, daName in ipairs(names) do
                local m = moduleFor(daName, modules)
                local ts = {}
                for t in pairs(wornTypes[daName]) do ts[#ts + 1] = t end
                table.sort(ts)
                for _, t in ipairs(ts) do
                    local ok, a = pcall(function() return m and m:GetResourceAmount(t) end)
                    parts[#parts + 1] = string.format("%s:%d:%.0f", daName, t, ok and type(a) == "number" and a or -1)
                end
            end
        end)
    end
    return table.concat(parts, "|")
end

-- force: written even when the fingerprint is unchanged (flush). tail: lines
-- written after the snapshot (the guest's carried lines).
-- The timed save reads inventories for PASS_MS a turn, whole ones (savePass). Read in one go it
-- took 30-50 ms of a tick at the guests and 15-24 at the host, about three
-- times a minute while the battery or the health changed (92 of a guest's
-- 5-s windows had such a tick, reports 20261214). What was read is written
-- only if the fingerprint is still the one from before the first inventory:
-- an item moved between two of them while they were read would be in the
-- file twice or not at all. A pass thrown away is started again at the next
-- turn; after PASS_TRIES in a row (something changes all the time, a jet
-- pack burning fuel) it is read in one go as before, so the file never waits
-- on a quiet moment. A forced save (flush: leaving the world) is always read
-- in one go.
-- Returns "pending" while a pass goes on (the caller comes back next turn).
local savePass, passDropped = nil, 0
local PASS_TRIES = 2
-- A quarter of a frame at 60 a second. An inventory that takes longer alone
-- is still read whole: the cut is between inventories.
local PASS_MS = 4
local function save(path, extra, force, tail)
    if not path then return end
    if force then savePass = nil end
    local pass = savePass
    if pass and pass.path ~= path then pass, savePass = nil, nil end
    local okF, fp
    if pass then okF, fp = true, pass.fp else okF, fp = pcall(fingerprint) end
    -- A new file (the host saved into another slot, so the world has a new name)
    -- is written even if nothing changed: skipped, the new slot's file stayed an
    -- old one and 2an lost the grinder and backpack at the next start (2026-12-01).
    if not pass and not force and okF and fp == lastPrint and path == lastPath and os.time() - lastFull < FULL_EVERY then return end
    local lines, unreadable
    if force or not okF or passDropped >= PASS_TRIES then
        passDropped = 0
        lines, unreadable = snapshot()
    else
        if not pass then
            -- Holds (native.hold): the pass runs over several turns, and an
            -- inventory freed meanwhile (a box broken, a world streamed out)
            -- is read nil, not asked IsValid in freed memory.
            local list = {}
            for i, inv in ipairs(inventories()) do list[i] = native.hold(inv) or false end
            pass = { path = path, fp = fp, list = list, i = 1, st = { lines = {}, unreadable = 0, types = {} } }
            savePass = pass
        end
        local c0 = os.clock()
        while pass.i <= #pass.list do
            local inv = pass.list[pass.i] and native.held(pass.list[pass.i])
            if not inv then
                savePass, passDropped = nil, passDropped + 1
                return "pending"
            end
            snapshotOne(inv, pass.st)
            pass.i = pass.i + 1
            if pass.i <= #pass.list and (os.clock() - c0) * 1000 >= PASS_MS then return "pending" end
        end
        savePass = nil
        local okN, fpNow = pcall(fingerprint)
        if not (okN and fpNow == pass.fp) then
            passDropped = passDropped + 1
            return "pending"
        end
        passDropped = 0
        wornTypes = pass.st.types
        lines, unreadable = pass.st.lines, pass.st.unreadable
    end
    -- A partial file would lose the rest of the guest's things next time.
    if unreadable > 0 then return end
    if type(extra) == "function" then extra = extra() end
    if extra then table.insert(lines, 1, extra) end
    for _, line in ipairs(tail or {}) do lines[#lines + 1] = line end
    if not writeFile(path, table.concat(lines, "\n") .. "\n") then return false end
    -- Only a file written counts: a failed extra() or write is tried again at
    -- the next save, not after FULL_EVERY.
    lastPrint, lastFull, lastPath = okF and fp or nil, os.time(), path
end

local function bodyLine(p)
    local h = {}
    survival(p):GetAttributeValue(HEALTH, h)
    return string.format("#body|%.3f|%.3f", p.PlayerModuleComponent:GetResourceAmount(ELECTRICITY), h.OutValue or 0)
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
local pendingMaps  -- { at, list = { { inv, slot, path, map } } }: maps written again after MAP_AGAIN

-- A slot given a new item gets a blank map from the game a moment later (a
-- petrol backpack's empty Comp0), over what was written at once: the fuel was
-- lost (bench 2026-11-25, peerinv.lua LATE_WRITE). Written again after this,
-- the same second as the worn items' move (equipTick), and before it.
local MAP_AGAIN = 1

-- Writes an encoded map (boxes.mapEncode) into the slot of inv. Returns whether it found the slot.
local function writeMap(inv, slot, map)
    local done = false
    inv.Items:ForEach(function(k, v)
        if done or k:get() ~= slot then return end
        require("boxes").mapWrite(v:get().Data, map)
        done = true
    end)
    return done
end

local function mapTick()
    if not pendingMaps or os.clock() < pendingMaps.at then return end
    local list = pendingMaps.list
    pendingMaps = nil
    local byName = {}
    for _, inv in ipairs(inventories()) do byName[inv:GetFName():ToString()] = inv end
    for _, e in ipairs(list) do
        local inv = byName[e.inv]
        local o = {}
        local s = inv and inv:IsSlotOccupied(e.slot) and inv:GetSlot(e.slot, o) and (o.OutItemData or o)
        local short = e.path:match("[^%.]+$") or e.path
        if s and e.path:find(s.AssetName:ToString(), 1, true) then
            local ok, r = pcall(writeMap, inv, e.slot, e.map)
            local say = (ok and r) and log.debug or log
            say("inventory: fill of %s written again (%s slot %d): %s", short, e.inv, e.slot, tostring(r))
        else
            log("inventory: %s is no longer in %s slot %d, its fill not written again", short, e.inv, e.slot)
        end
    end
end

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
            log("inventory: %s is no longer in backpack slot %d, not moved", short, e.packSlot)
        elseif target:IsSlotOccupied(e.slot) then
            log("inventory: %s slot %d taken, %s stays in the backpack", e.comp, e.slot, short)
        else
            -- The actor it spawns on the player is not a drop for the other game.
            props.dropQuietUntil = os.time() + 5
            local ok, r = pcall(function() return target:TransferSlot(pack, e.packSlot, e.slot, e.count) end)
            log("inventory: %s worn again (%s slot %d): %s %s", short, e.comp, e.slot, tostring(ok), tostring(r))
            -- The fill goes along into the worn slot, where peerinv.fillWorn
            -- fills the actor's module from it once it appears.
            if ok and e.map and e.map ~= "" then
                local okM, errM = pcall(writeMap, target, e.slot, e.map)
                if not okM then log("inventory: fill of %s in %s slot %d: %s", short, e.comp, e.slot, tostring(errM)) end
            end
        end
    end
end

-- A line carried on in the guest's file: a backpack line goes into a free
-- slot next time (its own may be taken by then); any other line as it was.
local function carryLine(line)
    local rest = line:match("^WeightInventory|%d+|(.*)$")
    return rest and ("WeightInventory|free|" .. rest) or line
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
    log.debug("inventory: %s emptied but for the start kit", name)
end

-- A guest's file without its body line (none at all, or written before
-- 0.3.28, when only the host's had one): full values, not the host's.
local function giveFreshBody()
    local okB, battery, health = pcall(freshBody, localPC().Pawn)
    if okB then log("player: new guest, battery %.0f and health %.0f full", battery, health)
    else log("player: full values: %s", tostring(battery)) end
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
            if not ok then log.error("inventory: empty %s: %s", name, tostring(err)) end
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
            log("inventory: nothing saved for %s, starting with the start kit, given %s", tostring(path), table.concat(given, ", "))
        else
            log("inventory: nothing saved for %s, starting with the start kit", tostring(path))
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
        lines[#lines + 1] = (line:gsub("^[^|]*|%d+|", "WeightInventory|free|"))
        packedAt[#lines] = { orig = line, comp = comp, slot = tonumber(wslot) }
    end
    local packFailed = {}
    local missed = {}   -- lines not put back, as in the file
    local toEquip = {}
    local maps = {}
    local wornItems = {}
    local function addWorn(line)
        local itemPath, count, flags, bytes, map = line:match("^[^|]*|%d+|([^|]*)|(%d+)|(%d+)|%-?%d+|([^|]*)|?(.*)$")
        local item = itemPath and loadItem(itemPath)
        local list = {}
        if bytes and not bytes:find("Remote", 1, true) then
            for b in bytes:gmatch("%d+") do list[#list + 1] = tonumber(b) end
        end
        if item then wornItems[#wornItems + 1] = { item = item, count = tonumber(count), path = itemPath, flags = tonumber(flags), bytes = list, map = map, orig = line } end
        return item ~= nil
    end
    for li, line in ipairs(lines) do
        -- The map field (|map) is missing in lines written before 0.5.x and in slots without one.
        local name, slot, itemPath, count, flags, version, bytes, map = line:match("^([^|]*)|([%dfrledig]+)|([^|]*)|(%d+)|(%d+)|(%-?%d+)|([^|]*)|?(.*)$")
        local inv = name and byName[name]
        local full = false
        -- "ledig": the same word in files written until 0.3.30.
        if inv and (slot == "free" or slot == "ledig") then
            local free = inv:GetNextEmptySlot()
            -- No free slot: not into slot -1, carried on (or laid down, worn).
            if free < 0 then full = true else slot = tostring(free) end
        end
        local item = itemPath and loadItem(itemPath)
        -- "#kropp" in files written until 0.3.30.
        local battery, health = line:match("^#body|([%d%.]+)|([%d%.]+)$")
        if not battery then battery, health = line:match("^#kropp|([%d%.]+)|([%d%.]+)$") end
        if battery then
            hadBody = true
            local ok, err = pcall(setBody, localPC().Pawn, tonumber(battery), tonumber(health))
            if ok then log.debug("player: battery %s, health %s: %s", battery, health, "ok")
            else log("player: battery %s, health %s: %s", battery, health, tostring(err)) end
        elseif inv and item and full then
            failed = failed + 1
            packFailed[li] = true
            missed[#missed + 1] = packedAt[li] and packedAt[li].orig or line
            log("inventory: no free slot in %s for %s", name, itemPath)
        elseif inv and item then
            local data = { ItemCount = tonumber(count), Flags = tonumber(flags), Version = tonumber(version) }
            local list = {}
            -- Old files hold addresses ("RemoteUnrealParam: 0000...") instead of bytes.
            if not bytes:find("Remote", 1, true) then
                for b in bytes:gmatch("%d+") do list[#list + 1] = tonumber(b) end
            end
            log.debug("inventory: putting %s in %s slot %s", itemPath:match("[^%.]+$") or itemPath, name, slot)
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
                if okS then log.debug("inventory: state for %s (%d bytes): %s", itemPath:match("[^%.]+$") or itemPath, #list, "ok")
                else log("inventory: state for %s (%d bytes): %s", itemPath:match("[^%.]+$") or itemPath, #list, tostring(errS)) end
            end
            if okA and added and added > 0 and map ~= "" then
                local okM, errM = pcall(writeMap, inv, tonumber(slot), map)
                if okM then log.debug("inventory: fill of %s: %s", itemPath:match("[^%.]+$") or itemPath, tostring(errM))
                else log("inventory: fill of %s: %s", itemPath:match("[^%.]+$") or itemPath, tostring(errM)) end
                maps[#maps + 1] = { inv = name, slot = tonumber(slot), path = itemPath, map = map }
            end
            if okA and added and added > 0 then
                n = n + 1
                local p = packedAt[li]
                if p then toEquip[#toEquip + 1] = { comp = p.comp, slot = p.slot, packSlot = tonumber(slot), count = tonumber(count), path = itemPath, map = map } end
            else
                failed = failed + 1
                log.error("inventory: could not put %s in %s: %s", itemPath, name, tostring(added))
                packFailed[li] = true
                missed[#missed + 1] = packedAt[li] and packedAt[li].orig or line
            end
        -- "#start": a mark upstream 0.2.99 wrote into its files, no item.
        elseif line ~= "" and line ~= "#start" then
            failed = failed + 1
            packFailed[li] = true
            missed[#missed + 1] = packedAt[li] and packedAt[li].orig or line
            log("inventory: skipping %s", line:sub(1, 120))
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
                log("inventory: the backpack did not take %s, laid on the ground", p.comp)
                if not addWorn(p.orig) then carry[#carry + 1] = p.orig end
            end
        end
    end
    if #toEquip > 0 then pendingEquip = { at = os.clock() + 1, items = toEquip } end
    if #maps > 0 then pendingMaps = { at = os.clock() + MAP_AGAIN, list = maps } end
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
            -- The item asset is a hold (native.hold): it is looked for in the
            -- ground's inventories for up to 5 s.
            for _, w in ipairs(wornItems) do
                if #w.bytes > 0 or (w.map or "") ~= "" then
                    w.itemK = native.hold(w.item)
                    withState[#withState + 1] = w
                end
            end
            if #withState > 0 then pendingWorn = { at = os.clock() + 1, loc = transform.Translation, items = withState, tries = 0 } end
        end)
        for _, w in ipairs(wornItems) do
            if okD then log.debug("inventory: backpack %s is put on the ground: %s", w.path:match("[^%.]+$") or w.path, "ok")
            else
                log("inventory: backpack %s is put on the ground: %s", w.path:match("[^%.]+$") or w.path, tostring(errD))
                carry[#carry + 1] = w.orig
            end
        end
    end
    if starter then
        log("inventory: start kit %d slots (%d failed)", n, failed)
        return n, {}, {}
    end
    log("inventory: restored %d slots (%d failed) from %s", n, failed, path)
    if clear and not hadBody then giveFreshBody() end
    return n, missed, carry
end

-- The hotbar ---------------------------------------------------------------
-- The action bar is an inventory on the player state (ActionBar) whose slots
-- point at things in the player's inventories (live 2026-12-12: item type and
-- count, no state bytes). It is in the world save, so a guest got the host's
-- bar, order and macro slots (user 2026-12-12). A guest's own is kept in its
-- own file beside the inventory file (.hotbar.txt) and put back after its
-- things; with no file yet, the bar is left as it is and saved from then on.
-- Only bar lines: a line that cannot be put back is left out, never laid down
-- (the things themselves are in the inventory).
local BAR_DELAY, BAR_MAX = 2, 60
local barPending, barReady, barWritten = nil, false, nil

local function barOf()
    local ps = localPC().PlayerState
    local bar = ps and ps.ActionBar
    if bar and bar:IsValid() then return bar end
end

local function barPath(path) return path and (path:gsub("%.txt$", ".hotbar.txt")) end

-- slot|item path|count|flags|version per occupied slot; nil when a slot could
-- not be read (a partial bar is not written).
local function barLines()
    local bar = barOf()
    if not bar then return nil end
    local byName = {}
    local okA, all = pcall(function() return bar:GetAllItems() end)
    for _, e in ipairs((okA and type(all) == "table" and all) or {}) do
        local okG, it = pcall(function() return e:get() end)
        it = (okG and it) or e
        if it:IsValid() then byName[it:GetFName():ToString()] = pathOf(it) end
    end
    local lines = {}
    for i = 0, math.min(bar:GetLastOccupiedSlot(), BAR_MAX) do
        if bar:IsSlotOccupied(i) then
            local o = {}
            if not bar:GetSlot(i, o) then return nil end
            local st = o.OutItemData or (o.AssetName and o)
            local path = st and byName[st.AssetName:ToString()]
            if not path then return nil end
            lines[#lines + 1] = table.concat({ i, path, st.Data.ItemCount, st.Data.Flags, st.Data.Version }, "|")
        end
    end
    return lines
end

local function saveBar(path)
    if not (barReady and path) then return end
    local lines = barLines()
    if not lines then return end
    local text = table.concat(lines, "\n") .. "\n"
    if text == barWritten then return end
    if not writeFile(barPath(path), text) then return end
    barWritten = text
    log.debug("hotbar: %d slots saved", #lines)
end

local function restoreBar(path)
    takeTmp(barPath(path))
    local f = io.open(barPath(path), "r")
    if not f then
        log("hotbar: nothing saved, the host's stays until the player changes it")
        return
    end
    local lines = {}
    for line in f:lines() do if line ~= "" then lines[#lines + 1] = line end end
    f:close()
    local bar = barOf()
    if not bar then error("no action bar") end
    bar:ClearItems(true)
    local n, failed = 0, 0
    for _, line in ipairs(lines) do
        local slot, itemPath, count, flags, version = line:match("^(%d+)|([^|]+)|(%d+)|(%d+)|(%-?%d+)$")
        local item = itemPath and loadItem(itemPath)
        local ok, added = false, nil
        if item then
            -- A count of 0 (none of it at hand right now) is still a slot.
            local data = { ItemCount = math.max(tonumber(count), 1), Flags = tonumber(flags), Version = tonumber(version) }
            ok, added = pcall(function() return bar:AddToSlot(item, tonumber(slot), data, true) end)
        end
        if ok and added and added > 0 then n = n + 1
        else
            failed = failed + 1
            log.warn("hotbar: slot %s (%s) failed: %s", tostring(slot), tostring(itemPath), tostring(added))
        end
    end
    log("hotbar: %d slots restored (%d failed)", n, failed)
end

local function barTick()
    if not barPending or os.clock() < barPending.at or pendingEquip then return end
    local path = barPending.path
    barPending = nil
    local ok, err = pcall(restoreBar, path)
    if not ok then log.error("hotbar error: %s", tostring(err)) end
    -- Saved from now on either way: the player's own changes are kept.
    barReady = true
    pcall(function() barWritten = table.concat(barLines() or {}, "\n") .. "\n" end)
end

local INV_COMP = "/Script/Voyage.VoyageBaseInventoryComponent"
local function wornTick()
    if not pendingWorn or os.clock() < pendingWorn.at then return end
    local pw = pendingWorn
    pw.tries, pw.at = pw.tries + 1, os.clock() + 1
    local cls = StaticFindObject(INV_COMP)
    for _, a in ipairs(native.all("BP_DynamicMeshActor_C", 0x30) or {}) do
        pcall(function()
            if not a:IsValid() then return end
            local l = a:K2_GetActorLocation()
            if (l.X - pw.loc.X) ^ 2 + (l.Y - pw.loc.Y) ^ 2 + (l.Z - pw.loc.Z) ^ 2 > 600 ^ 2 then return end
            local inv = a:GetComponentByClass(cls)
            if not (inv and inv:IsValid()) then return end
            for i, w in ipairs(pw.items) do
                local item = native.held(w.itemK)
                if item and inv:GetNumItems(item) > 0 then
                    local done = false
                    inv.Items:ForEach(function(_, v)
                        if done then return end
                        local data = v:get().Data
                        local arr = data.ItemData
                        if arr:GetArrayNum() > 0 then return end
                        for j, b in ipairs(w.bytes) do arr[j] = b end
                        if w.flags then data.Flags = w.flags end
                        if (w.map or "") ~= "" then pcall(require("boxes").mapWrite, data, w.map) end
                        done = true
                    end)
                    if done then
                        log.debug("inventory: state for backpack %s (%d bytes) on the ground", w.path:match("[^%.]+$") or w.path, #w.bytes)
                        table.remove(pw.items, i)
                        return
                    end
                end
            end
        end)
    end
    if #pw.items == 0 or pw.tries >= 5 then
        for _, w in ipairs(pw.items) do log("inventory: did not find backpack %s on the ground", w.path) end
        pendingWorn = nil
    end
end

function M.init(logFn, localPCFn, lobbyModule, io, propsModule)
    log, localPC, lobby, ioName, props = log.of(logFn), localPCFn, lobbyModule, io, propsModule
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

-- Diagnosis: since 0.3.31 the host's world loaded with an empty player every
-- time (user 2026-12-12, 18:27 and 20:13; 15 items still at 01:47 with
-- 0.3.29), and the restore below gave everything back as new items. What the
-- player holds is said per inventory at these seconds after the world was
-- first seen, before and after the restore: whether the things never come,
-- come late (then the restore made doubles) or come and go again.
M.CHECK_AT = { 1, 5, 10, 19, 25, 40, 60 }
local checkNext

local function holdings()
    local was = includeVault
    includeVault = true
    local parts = {}
    local ok, err = pcall(function()
        for _, inv in ipairs(inventories()) do
            local okA, all = pcall(function() return inv:GetAllItems() end)
            parts[#parts + 1] = string.format("%s %d", inv:GetFName():ToString(),
                #((okA and type(all) == "table" and all) or {}))
        end
    end)
    includeVault = was
    if not ok then return "unreadable: " .. tostring(err) end
    return #parts > 0 and table.concat(parts, ", ") or "no inventories"
end
M.holdings = holdings

local function sayHoldings(now)
    local at = checkNext and M.CHECK_AT[checkNext]
    if not (at and hostSeen and now - hostSeen >= at) then return end
    checkNext = checkNext + 1
    log("player: %d s after the load (%s): %s", at, restored and "after the restore check" or "before the restore check", holdings())
end

-- The copy's lines without the vault, written beside it and put back
-- (clear: over what the player has). Returns what restore returns.
local function putBackCarried(path, data, clear)
    local lines = {}
    for line in (data or ""):gmatch("[^\n]+") do
        if not line:match("^VaultInventory|") then lines[#lines + 1] = line end
    end
    local tmp = path .. ".putback"
    -- Half a file would be put back as all there was.
    assert(writeFile(tmp, table.concat(lines, "\n") .. "\n"), "not written")
    local ok, put, missed = pcall(restore, tmp, clear)
    os.remove(tmp)
    if not ok then error(put, 0) end
    return put, missed
end

-- The host: the mod keeps a copy of the player as a backup only. A world
-- loaded with far fewer things than the copy is reported, never put back.
local function hostTick(now, p)
    local path = hostFilePath()
    if not path then return end
    includeVault = true
    if not hostSeen then hostSeen, checkNext = now, 1 end
    sayHoldings(now)
    if not restored then
        -- Adding items spawns the equipped ones; at the moment the mod
        -- registers its hooks after the load that crashed UE4SS.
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
        local data = readAll(path)
        if data and data ~= "" then writeFile(path .. ".load.bak", data) end
        -- Never put back (user 2026-12-13): the game alone keeps the host's
        -- things. Put back every load, the vault part failed each time (29
        -- items) and a save made right after the load held the near empty
        -- player, so the next load was short again. The copy is only a
        -- backup: kept as it is for this session (not written over with the
        -- short player) and in .bak, to give back by hand.
        -- Unless the save held no player character at all: a world saved
        -- after a death and the mod's respawn (death.lua, the game's
        -- NotPersistent tag) gave a new, empty player and an empty vault
        -- (prog.lua adds the skills again and says so). Then the game has
        -- none of the things, nothing can be doubled, and the copy's carried
        -- lines go back once (not the vault: prog.lua refills it). Lost twice
        -- in one evening without it (user 2026-12-14).
        local prog = package.loaded.prog
        if M.loadedTooLittle(n, saved) and hasLines(path) and prog and prog.playerMissing then
            local okP, put, missed = pcall(putBackCarried, path, data)
            if okP then
                log.warn("player: the save held no player character; %d of the copy's %d things put back (%d not)",
                    put or 0, saved, #(missed or {}))
                return
            end
            log.error("player: putting the copy back: %s", tostring(put))
        end
        if M.loadedTooLittle(n, saved) and hasLines(path) then
            hostBroken = true
            if data then writeFile(path .. ".bak", data) end
            log.warn("player: the world gave %d items, the mod's copy has %d; not put back, the copy is kept in %s.bak",
                n, saved, path)
        else
            log.debug("player: %d items in the world (copy %d), no restore", n, saved)
        end
        return
    end
    if hostBroken or (not savePass and passDropped == 0 and now - lastSave < SAVE_SECONDS) then return end
    lastSave = now
    local okD, dead = pcall(function() return survival(p):IsDead() end)
    if not okD or dead then return end
    local ok, err = pcall(save, path, function() return bodyLine(p) end)
    if not ok then log.error("player error during save: %s", tostring(err)) end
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
    log.error("inventory: %d lines could not be put back, kept in %s", #missed, aside)
end

-- Guest: the file as it was when this world was entered, kept once per
-- world before the first write, in .bak1 (the newest) to .bak5. The file is
-- the only copy of the guest's things: a write from the wrong world took them
-- all, with nothing to give back (user 2026-12-17). Five: one per world entered,
-- which covers an evening's rejoins and the day before.
M.BACKUPS_KEPT = 5
local backedUp = {}
local function backupOnce(path)
    if not path or backedUp[path] then return end
    backedUp[path] = true
    local data = readAll(path)
    if not data or data == "" then return end
    -- The new one first: on a full disk the oldest went for nothing.
    local new = path .. ".newbak"
    if not writeFile(new, data) then return end
    os.remove(path .. ".bak" .. M.BACKUPS_KEPT)
    for i = M.BACKUPS_KEPT - 1, 1, -1 do os.rename(path .. ".bak" .. i, path .. ".bak" .. (i + 1)) end
    os.rename(new, path .. ".bak1")
    log.debug("inventory: %s kept as it was in .bak1", path)
end

-- Guest: the file, and the copy under the host's name (namePath).
local function guestSave(force)
    -- The body too (battery, health): without it a guest took over the
    -- host's values at every join (user 2026-12-10). Not while dead.
    backupOnce(filePath())
    local r = save(filePath(), function()
        local p = ownPawn()
        local okD, dead = pcall(function() return survival(p):IsDead() end)
        if okD and not dead then return bodyLine(p) end
    end, force, carried)
    -- Still being read (save): the bar and the copy when the file is written.
    if r == "pending" then return end
    if r == false then return false end
    local okB, errB = pcall(saveBar, filePath())
    if not okB then log.error("hotbar error while saving: %s", tostring(errB)) end
    local np = namePath()
    if not np then return end
    local data = readAll(filePath())
    if data and data ~= "" then writeFile(np, data) end
end

-- Called on the mod tick once the world has settled (main.lua waits 30 s).
function M.tick(now)
    local okM, errM = pcall(mapTick)
    if not okM then pendingMaps = nil log.error("inventory: writing fills again: %s", tostring(errM)) end
    local okW, errW = pcall(wornTick)
    if not okW then pendingWorn = nil log("inventory: state on the ground: %s", tostring(errW)) end
    local okE, errE = pcall(equipTick)
    if not okE then log.error("inventory: wearing again: %s", tostring(errE)) end
    local okB, errB = pcall(barTick)
    if not okB then barPending = nil log.error("hotbar error: %s", tostring(errB)) end
    local p = localPC().Pawn
    if not (p and p:IsValid()) then return end
    -- In a vehicle (gyro, boat wheel, drone) the pawn is the vehicle: its empty
    -- boxes were read as the player's inventory and the file written empty
    -- (user 2026-12-01). Nothing is read or written until back in the body.
    if not p:IsA(StaticFindObject("/Script/Engine.Character")) then return end
    bodyPawn = p
    if lobby.role() == "host" then return hostTick(now, p) end
    if lobby.role() ~= "guest" or not lobby.guestKey() then return end
    includeVault = false
    if not restored then
        restored = true
        local path = filePath()
        -- Joined another way than last time (LAN instead of Steam, a new address): the
        -- same host's file by its name (issue #4 point 2, 2026-12-05).
        if not hasLines(path) and hasLines(namePath()) then
            log("inventory: nothing saved for %s, taking %s (same host and world)", tostring(path), namePath())
            path = namePath()
        end
        -- Back as the guest in a copy of a world it hosted itself: its things are in
        -- its own host file for that world (user 2026-12-05, swapping host).
        local origin = lobby.ownOrigin()
        local own
        -- "<world> (2)": a second copy the other player kept of it (lobby.lua, CP).
        for _, name in ipairs({ origin or false, origin and lobby.unnumbered(origin) }) do
            -- By the world's id, or by its slot from before 0.3.37.
            for _, key in ipairs(name and { lobby.idOf(name) or name, name } or {}) do
                if not hasLines(own) then own = invPath("host_inventory_", key) end
            end
        end
        if origin and not hasLines(path) then
            if hasLines(own) then
                log("inventory: the former host's own things from %s", own)
                path = own
            end
        end
        -- In a copy another guest made of a world this game was a guest in
        -- too: its things are in the name file from then (audit #22).
        if not hasLines(path) then
            for _, k in ipairs(lobby.copyNameKeys() or {}) do
                local p = invPath("guest_inventory_", k)
                if hasLines(p) then
                    log("inventory: nothing saved for %s, taking %s (copy of a world we were a guest in)", tostring(path), p)
                    path = p
                    break
                end
            end
        end
        local ok, n, missed, carry = pcall(restore, path, true)
        -- The bar after the things it points at, and after the worn ones are on (equipTick).
        if ok then
            barPending = { at = os.clock() + BAR_DELAY, path = filePath() }
        end
        -- Not from the own host file (its vault lines are not the guest's).
        carried = (ok and path ~= own and carry) or {}
        if not ok then
            guestBroken = true
            log.error("inventory error during restore, not overwriting the file: %s", tostring(n))
        elseif #missed > 0 and path ~= own then
            -- Kept aside, or they were gone with the next write. Not from the
            -- own host file: its vault lines are not put back by design.
            local ok2, err2 = pcall(keepAside, missed)
            if not ok2 then log.error("inventory: %s", tostring(err2)) end
        end
        lastSave = now
        return
    end
    if guestBroken then return end
    if savePass or passDropped > 0 or now - lastSave >= SAVE_SECONDS then
        lastSave = now
        local ok, err = pcall(guestSave)
        if not ok then log.error("inventory error during save: %s", tostring(err)) end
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
    if not (okP and p and p:IsValid()) then return false end
    local character = StaticFindObject("/Script/Engine.Character")
    local body
    if not p:IsA(character) then
        -- Leaving from a seat: the body the tick last saw, if the game still
        -- has it. Without this nothing was written, and what went into a
        -- crate in the 20 s before sitting down was in the file and in the
        -- crate at the next join (audit 2026-12-15).
        local okB, there = pcall(function() return bodyPawn and bodyPawn:IsValid() and bodyPawn:IsA(character) end)
        if not (okB and there) then return false end
        body = bodyPawn
    end
    if lobby.role() ~= "guest" or not lobby.guestKey() then return false end
    -- Nor while a restored fill waits to be written again (mapTick): the game may
    -- have blanked it, and the file would keep the blank.
    if not restored or guestBroken or pendingEquip or pendingMaps then return false end
    seated = body
    local ok, err = pcall(guestSave, true)
    seated = nil
    -- Not written (said in writeFile).
    if ok and err == false then return false end
    if ok then log.debug("inventory: saved before %s: %s", tostring(why), "ok")
    else log("inventory: saved before %s: %s", tostring(why), tostring(err)) end
    return ok
end

-- A new world load starts over.
function M.reset()
    restored, hostSeen, pendingWorn, pendingEquip, guestBroken, carried = false, nil, nil, nil, false, {}
    backedUp, renamed = {}, {}
    -- Of the world that was left: the next one's copy is judged anew at its load.
    hostBroken = nil
    pendingMaps, wornTypes = nil, {}
    savePass, passDropped = nil, 0
    bodyPawn, seated = nil, nil
    checkNext = nil
    barPending, barReady, barWritten = nil, false, nil
end

return M
