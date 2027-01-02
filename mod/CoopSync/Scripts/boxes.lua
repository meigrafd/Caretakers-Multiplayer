-- Containers (player boxes, buoys, the fishing box): the host owns what is in
-- them. Each side watches the containers near its own player. A change the
-- host makes is sent as the full contents (boxs); a change the guest makes is
-- sent as item +/- count (boxd), applied by the host, which answers with the
-- full contents for the guest to match. The guest asks for the contents the
-- first time a container comes into range (boxq), since loot can differ.
-- Contents are read with GetAllItems + GetNumItems: no out parameters (see
-- the memory leak in docs/arkiv.md). Item state (ItemData) does not travel.
--
-- Up to eight players: boxq and boxd go to the host only; boxs always goes to
-- every guest, also as the answer to one guest's boxq (sendFull moves the
-- host's baseline, so a change it had not announced yet would never reach
-- the others); boxlid goes to everyone. A container the host does not have
-- loaded is answered with boxnone, to the asker; boxr goes to the guest
-- whose change it undoes.
--
-- Several players at one box (needle idea 5): with "the host's contents win",
-- a boxs the host sent before it had this guest's boxd (made by another
-- player's change) put a taken item back in the box here, to be taken twice;
-- and two guests taking the last item both kept it, the host only logging
-- that it could not take it out. Now each boxd carries a number per container
-- (seq), the host says in every boxs which number of each guest it has
-- applied last (ack, "slot:seq;..."), and the guest sets its box to the
-- host's contents plus its own changes the host has not applied yet. What
-- the host could not do of a change goes back to the sender as boxr, which
-- undoes it in that player's backpack. Lines without the new fields are the
-- old ones: a boxd without seq is applied and not acked, a boxs without ack
-- is the host's word as before. boxnone names the boxd it answers (its seq;
-- 0 for a boxq), and only that change is undone; a boxd says whether it
-- carries loot the guest's game just spawned, which no backpack gave and
-- which therefore never comes back as boxr.
--
-- A container the host does not have loaded has no owner: a guest's change
-- to it could reach neither the host's save nor the other guests, and its
-- container half lived only in this game's Lua state (lost on a world change
-- or at the end of the session). So the guest's game undoes such a change at
-- once, backpack first (refuse); guests cannot use containers outside the
-- host's loaded area, and one opened there stays empty until the host has it.
local M = {}
-- This guest leads a zone of its own (zone.lua): far from the host, whose
-- game has nothing loaded here. A field: the chunk is near the locals limit.
function M.ownZone()
    local z = package.loaded.zone
    return z ~= nil and z.isLeader() and z.leader() ~= 1
end
-- At most one heavy scan per tick (slots.lua): the inventory walk is one.
local slots = require("slots")
local native = require("native")
local log = require("log")

local INV_CLASS = "/Script/Voyage.VoyageBaseInventoryComponent"
local RANGE = 1600          -- a fabricator takes from crates within 15 m: what it took is told at once
local SCAN_EVERY = 2
local POLL_EVERY = 0.5
local ASK_AGAIN = 5
local ASK_ABSENT = 60       -- s between questions about a container the host does not have loaded

local net, localPC, now, props, isHost
local candidates, lastScan, lastPoll = {}, -100, -100
-- local id -> { counts, fp, pending, asked, closed, noHost, seq, out, spawned }
-- seq: the guest's last boxd number for it; out: { {seq, d} } sent, not acked yet;
-- spawned: InitialLootSpawned when it was last read (on a change, not per poll).
local known = {}
local acked = {}            -- host: local id -> { slot -> seq of its last boxd applied }
-- Host: slot -> how many players have left it. A boxd parked for the index
-- (props.parkIfUnsure, up to 10 s) can run after its sender left, with a
-- new player in the slot: its ack and boxr would land on that one.
local gen = {}
local absentLogged = {}     -- wire id -> true: a boxs for a container not loaded here has been logged
local loaded = {}

local function pathOf(obj)
    return obj:GetFullName():match("%S+%s+(%S+)")
end

local function loadItem(path)
    local item = loaded[path]
    if item and item:IsValid() then return item end
    item = StaticFindObject(path)
    if not (item and item:IsValid()) then
        pcall(LoadAsset, path:match("^(.-)%.") or path)
        item = StaticFindObject(path)
    end
    if item and item:IsValid() then loaded[path] = item return item end
    return nil
end

local function counts(inv)
    local out = {}
    for _, e in ipairs(inv:GetAllItems() or {}) do
        local okG, it = pcall(function() return e:get() end)
        it = (okG and it) or e
        if it:IsValid() then
            local p = pathOf(it)
            loaded[p] = it
            out[p] = inv:GetNumItems(it)
        end
    end
    return out
end

local function fingerprint(inv)
    return inv:GetTotalNumItems() .. ":" .. inv:GetNumOccupiedSlots()
end

local function encode(c)
    local parts = {}
    for p, n in pairs(c) do if n ~= 0 then parts[#parts + 1] = p .. "=" .. n end end
    table.sort(parts)
    return table.concat(parts, ";")
end

local function decode(s)
    local out = {}
    for p, n in (s or ""):gmatch("([^;=]+)=(%-?%d+)") do out[p] = tonumber(n) end
    return out
end

local function diff(from, to)
    local d, any = {}, false
    for p, n in pairs(to) do
        if n ~= (from[p] or 0) then d[p] = n - (from[p] or 0) any = true end
    end
    for p, n in pairs(from) do
        if to[p] == nil and n ~= 0 then d[p] = -n any = true end
    end
    return d, any
end

-- A slot's ItemDataMap holds what ItemData does not: a petrol backpack's fuel is the module
-- state under "Comp0" (bench 2026-11-25). Encoded "key=hex+key=hex". Written by adding an
-- empty entry and filling its Data byte by byte; a Lua byte list handed to
-- the game in one go crashed it (SetSlotData, 2026-11-22). The key is a plain string: an
-- entry added with FString(key) reads back the same here, but the game does not find it, and
-- a battery with 37 in it was worn with 0 (upstream 0.3.00-n2, bench 2026-12-29).
local function mapEncode(data)
    local parts = {}
    -- A slot read through GetSlot comes as a plain table whose map cannot be
    -- walked (inv.lua reads the maps from the component's Items for that):
    -- nothing to read here, and no error once a session for it.
    local map = data.ItemDataMap
    if type(map) == "table" and map.ForEach == nil then return "" end
    data.ItemDataMap:ForEach(function(k, v)
        local hex = {}
        v:get().Data:ForEach(function(_, b) hex[#hex + 1] = string.format("%02x", b:get()) end)
        parts[#parts + 1] = k:get():ToString() .. "=" .. table.concat(hex)
    end)
    table.sort(parts)
    return table.concat(parts, "+")
end

local function mapWrite(data, enc)
    local n = 0
    for key, hex in (enc or ""):gmatch("([%w_]+)=(%x*)") do
        local arr
        data.ItemDataMap:ForEach(function(k, v) if k:get():ToString() == key then arr = v:get().Data end end)
        if not arr then
            data.ItemDataMap:Add(key, { Data = {} })
            data.ItemDataMap:ForEach(function(k, v) if k:get():ToString() == key then arr = v:get().Data end end)
        end
        if arr then
            arr:Empty()
            local i = 0
            for h in hex:gmatch("%x%x") do
                i = i + 1
                arr[i] = tonumber(h, 16)
            end
            n = n + 1
        end
    end
    return n
end

local function mapCount(data)
    local n = 0
    data.ItemDataMap:ForEach(function() n = n + 1 end)
    return n
end

-- The game's containers whose class is not named BP_Inventory_...: the crates on a rocket's
-- reward platform were empty for every guest (test rig 2027-01-02).
local OTHER_CONTAINERS = { BP_RocketReward_InventoryBox_C = true, BP_Rocket_Reward_C = true, BP_Building_Container_Small_C = true }
local function isContainer(owner)
    local cls = owner:GetClass():GetFName():ToString()
    return cls:sub(1, 13) == "BP_Inventory_" or OTHER_CONTAINERS[cls] == true
end

-- A recycler's input, what a player puts in at its screen, is a container
-- too: its VoyageBaseInventory (InteractGetInventory hands that one out; read
-- in the game's program and in the running game 2026-12-18). The recycler has
-- two more inventories of the same class, the hidden intake for what is
-- thrown in and the output: those are machines.lua's. M.onRecycler
-- (machines.holdRecycler) is told before the input is touched, so a copy that
-- must not work is held before it gets anything to eat.
local function isRecycler(owner)
    return owner:GetClass():GetFName():ToString():sub(1, 18) == "BP_Module_Recycler"
end
local function recyclerInput(owner)
    if M.onRecycler then M.onRecycler(owner) end
    local inv = owner.VoyageBaseInventory
    return inv and inv:IsValid() and inv or nil
end

-- The container at the committees' terminal, filled there and sent to a
-- committee (committee.lua): the console's CommitteeInventory.
local function isConsole(owner)
    return owner:GetClass():GetFName():ToString() == "BP_Committee_Concole_C"
end

-- The Exodus rocket's storage: what flies away in it comes back as the reward. What a guest
-- put in was in that guest's game only, and the host's rocket flew without it (test rig
-- 2027-01-02). In flight it has none: every game empties its own at the launch.
local function isRocket(owner)
    return owner:GetClass():GetFName():ToString() == "BP_Rocket_Functional_C"
end
local function rocketInput(owner)
    if owner.VoyageRocketState:HasLaunched() ~= false then return nil end
    return owner.VoyageInventoryWeightLimited
end

-- The inventory of something that is no container but has one for the players
-- (nil: none now), and whether it is such a thing.
local function ownInput(owner)
    if isRecycler(owner) then return recyclerInput(owner), true end
    if isRocket(owner) then return rocketInput(owner), true end
    if isConsole(owner) then
        local inv = owner.CommitteeInventory
        return inv and inv:IsValid() and inv or nil, true
    end
    return nil, false
end

local function idOfActor(owner, persistCls)
    -- Placed in the level: the same name in both games, while the save id can
    -- be shared (props.idOf).
    local path = owner:GetFullName():match("%S+%s+(%S+)")
    if path and path:find("_UAID_", 1, true) then return path end
    local pc = owner:GetComponentByClass(persistCls or StaticFindObject("/Script/Voyage.VoyagePersistentActorComponent"))
    local id = pc and pc:IsValid() and pc.PersistentUniqueId
    if not id or id == 0 then return nil end
    return tostring(id)
end

-- 0x30 leaves out class defaults and templates (archetypes), exactly the ones
-- named Default__/_GEN_VARIABLE (measured, testbank/motor/skanpris.lua); with
-- the class looked up once, the scan took half the time (2026-11-21).
-- FindObjects takes 3 ms for 1800 inventories, the calls on each 41 ms, every
-- 2 s a stall (2026-11-24). What an inventory is, is kept by address and looked
-- at again after 20-40 s, spread out; one without a save id yet soon.
local invCache = {}         -- address -> { untilT, comp, cand = { path, id, inv }, owner } or { untilT, comp }
-- The inventory, its owner and the candidate's inventory are holds
-- (native.heldFields): kept 20-40 s and read every 0.5 s, while the game frees
-- crates (a mine going off, a buoy sinking, one dismantled, the sea streamed
-- out). A freed one reads nil, not freed memory; an entry whose own inventory
-- is gone is one for another object at a reused address, and is made anew.
local cacheEntry = native.heldFields("comp", "owner")
-- spot: the rocket's storage is 31 m above the rocket's own place.
local candEntry = native.heldFields("inv", "spot")
M.candEntry = candEntry   -- tests
local RECHECK, RECHECK_SPREAD, RECHECK_EMPTY = 20, 20, 2
local MAX_CHECKS = 300      -- after loading every inventory is new

-- A candidate's inventory: the one the scan found, kept, and looked up by its
-- path only when that is gone. StaticFindObject took 20-25 ms a call while
-- the world streamed in at sea (it waits for the loading), and the poll
-- looked up every crate on every pass: 135 ms a second of the host's ticks
-- at the wheel (user 2026-12-13).
function M.invOf(cand)
    local inv = cand.inv
    if inv then return inv end
    inv = StaticFindObject(cand.path)
    if not (inv and inv:IsValid()) then return nil end
    cand.inv = inv
    return inv
end

-- The game's own events for a container, heard through the DLL
-- (native.onCall): its contents changed, its lid was opened or shut. Read in
-- the game's program (2026-12-18): BP_Inventory_Container_Base binds
-- "Inventory Changed" (the name has a space) to its inventory, the player
-- boxes a component event that redraws their item counter, and IsClosed is
-- set only in PlayerInteraction and PlayerInteractionRelease. The large
-- containers bind nothing, and an inventory can be changed without its event
-- (RemoveItem's bNotifyChanged), so the poll stays: a container whose event
-- was heard is looked at in that tick instead of up to POLL_EVERY later, and
-- the log says for every change which of the two found it. Whether the poll
-- can go for the classes that have an event is decided from that.
local EV = {
    DIR = "/Game/Blueprints/Interactives/Containers/",
    HOOK_EVERY = 10,    -- s between tries to hook what is not loaded yet
    FNS = {
        { "BP_Inventory_Container_Base", "Inventory Changed" },
        { "BP_Inventory_Container_Base", "PlayerInteraction" },
        { "BP_Inventory_Container_Base", "PlayerInteractionRelease" },
        { "BP_Inventory_Container_Base_WeightLimited", "PlayerInteraction" },
        { "BP_Inventory_Container_Base_WeightLimited", "PlayerInteractionRelease" },
        { "BP_Inventory_PlayerBox",
            "BndEvt__BP_Inventory_PlayerBox_VoyageInventoryWeightLimited_K2Node_ComponentBoundEvent_1_InventoryDelegate__DelegateSignature" },
    },
    hookedAt = {},      -- index in FNS -> the function's address it was hooked at (kept over worlds)
    done = {}, tryAt = -100, left = nil,
    byOwner = {},       -- a container's address -> its candidate (from the last scan)
    heard = {},         -- index in FNS -> times heard
    now = false,        -- true while a container is looked at because of its event
}
M.EV = EV

local function scan()
    candidates = {}
    EV.byOwner = {}
    local persistCls = StaticFindObject("/Script/Voyage.VoyagePersistentActorComponent")
    local c0 = os.clock()
    local ok, comps = pcall(native.all, "VoyageBaseInventoryComponent", 0x30)
    local c1, checked = os.clock(), 0
    local t, cache = now(), {}
    for _, c in ipairs((ok and comps) or {}) do
        pcall(function()
            local addr = c:GetAddress()
            local e = invCache[addr]
            if e and e.comp == nil then e = nil end
            -- Over the cap an expired entry is used once more; a new one waits.
            if not (e and e.untilT > t) and checked >= MAX_CHECKS then
                if not e then return end
            elseif not (e and e.untilT > t) then
                checked = checked + 1
                e = cacheEntry({ untilT = t + RECHECK + math.random() * RECHECK_SPREAD, comp = c })
                local owner = c:GetOwner()
                local takes = owner and owner:IsValid() and isContainer(owner)
                if not takes and owner and owner:IsValid() then
                    local input = ownInput(owner)
                    takes = input ~= nil and input:GetAddress() == addr
                    if not input and isRocket(owner) then known[idOfActor(owner, persistCls) or ""] = nil end    -- as in the poll
                end
                if takes then
                    local id = idOfActor(owner, persistCls)
                    if id then
                        local rocket = isRocket(owner)
                        e.cand, e.owner, e.ownerAddr = candEntry({ path = pathOf(c), id = id, inv = c, rocket = rocket,
                            spot = rocket and owner.ItemsContainer_InteractArea or nil }), owner, owner:GetAddress()
                    else e.untilT = t + RECHECK_EMPTY end
                end
            end
            cache[addr] = e
            -- The puppet's box is told apart only after it is made.
            local ow = e.cand and e.owner
            if ow and not (M.skip and M.skip(ow)) then
                candidates[#candidates + 1] = e.cand
                EV.byOwner[e.ownerAddr] = e.cand
            end
        end)
    end
    invCache = cache
    local c2 = os.clock()
    if log.debugOn and (c2 - c0) * 1000 > 15 then
        log.debug("crates: pass %.0f ms (search %.0f, %d of %d checked)", (c2 - c0) * 1000, (c1 - c0) * 1000,
            checked, #((ok and comps) or {}))
    end
end

-- For committee.lua: how a console is named to the others, and by that name.
M.idOfActor = idOfActor
function M.actorOf(id)
    local pc = props.findById(id)
    local owner = pc and pc:IsValid() and pc:GetOwner()
    return owner and owner:IsValid() and owner or nil
end

local function inventoryOf(id)
    local pc = props.findById(id)
    if not (pc and pc:IsValid()) then return nil end
    local owner = pc:GetOwner()
    if not (owner and owner:IsValid()) then return nil end
    local input, own = ownInput(owner)
    if own then
        if input then return input, owner end
        return nil
    end
    local inv = owner:GetComponentByClass(StaticFindObject(INV_CLASS))
    if inv and inv:IsValid() then return inv, owner end
    return nil
end

-- Applies a per-item difference; returns how many items it could not move.
local function apply(inv, d)
    local short = 0
    for p, n in pairs(d) do
        local item = loadItem(p)
        if not item then
            short = short + math.abs(n)
            log.warn("crates: cannot find item %s", p)
        elseif n > 0 then
            local added = inv:AddItems({ [item] = n }, true, true, 0)
            if (added or 0) < n then short = short + n - (added or 0) end
        elseif n < 0 then
            local removed = inv:RemoveItem(item, -n, -1, true)
            if (removed or 0) < -n then short = short + (-n) - (removed or 0) end
        end
    end
    return short
end

-- The part of d that did not happen, by the counts before and after (signed
-- as in d): what was not taken out is negative, what found no room positive.
-- By counts rather than by what AddItems/RemoveItem return. peerinv's own
-- version also asks AddItems for what it put in: equipment the game puts on
-- at once never raises the backpack's count.
local function notDone(d, before, after)
    local out, any = {}, false
    for p, n in pairs(d) do
        local moved = (after[p] or 0) - (before[p] or 0)
        local rest = 0
        if n < 0 then rest = math.max(n, math.min(0, n - moved))
        elseif n > 0 then rest = math.min(n, math.max(0, n - moved)) end
        if rest ~= 0 then out[p] = rest any = true end
    end
    return out, any
end

-- Host: "slot:seq;..." for the guests whose changes to this container it has applied.
local function ackField(id)
    local parts = {}
    for slot, seq in pairs(acked[id] or {}) do parts[#parts + 1] = slot .. ":" .. seq end
    table.sort(parts)
    return table.concat(parts, ";")
end

-- Guest: the host's contents plus what it has not applied yet of the own
-- changes (none below zero: someone else took it first, a boxr will follow).
local function rebase(host, out)
    local t = {}
    for p, n in pairs(host) do t[p] = n end
    for _, e in ipairs(out or {}) do
        for p, n in pairs(e.d) do t[p] = (t[p] or 0) + n end
    end
    for p, n in pairs(t) do if n < 0 then t[p] = 0 end end
    return t
end

local function backpack()
    local ok, inv = pcall(function() return localPC():GetInventoryComponent(1) end)
    if ok and inv and inv:IsValid() then return inv end
    return nil
end

-- true/false, or nil when it cannot be read.
local function lootSpawned(owner)
    -- A recycler, the committees' console and the rocket have no loot: what is in there
    -- came from a backpack, and an undone change goes back there (an unread
    -- flag counts as loot).
    local okR, rec = pcall(function() return isRecycler(owner) or isConsole(owner) or isRocket(owner) end)
    if okR and rec then return true end
    local ok, v = pcall(function() return owner.InitialLootSpawned end)
    if ok and type(v) == "boolean" then return v end
    return nil
end

local function closedOf(owner)
    local ok, v = pcall(function() return owner.IsClosed end)
    if ok and type(v) == "boolean" then return v end
    return nil
end

local function setLid(owner, closed)
    if closedOf(owner) == closed then return end
    -- Open/Close only play the lid; the state is the base class's IsClosed.
    pcall(function() owner.IsClosed = closed end)
    pcall(function() if closed then owner:Close() else owner:Open() end end)
end

-- Host: the full contents, to every guest. The last field says that the
-- loot has been spawned: each guest opening the container for the first time
-- spawned its own on top and sent it here as a change, once per guest.
local function sendFull(id, inv, k, owner)
    local c = counts(inv)
    k.counts, k.fp = c, fingerprint(inv)
    net.send("boxs", props.wire(id), encode(c), lootSpawned(owner) == true and 1 or 0, ackField(id))
end

-- Host: guests told "not here" (boxnone) about a container, by its wire id.
-- When the container comes to be here, they get its contents at once. A
-- guest built a crate and asked in the same moment, before the host's copy
-- of it was made: told "not here", it asked again only after ASK_ABSENT
-- (60 s), and for that minute everything it put in was taken out again
-- (report 20261218-205845). Looked at only when props has linked or indexed
-- something new (its version, its pass number), never each tick.
local OW = { ids = {}, n = 0, version = nil, pass = nil }
M.OW = OW
local function owedMark() return props.version, props.passNo and props.passNo() end
local function owe(id, slot)
    if not (id and slot) then return end
    if not OW.ids[id] then
        OW.ids[id], OW.n = {}, OW.n + 1
        OW.version, OW.pass = owedMark()
    end
    OW.ids[id][slot] = true
end
local function payOwed()
    if OW.n == 0 then return end
    local v, p = owedMark()
    if v == OW.version and p == OW.pass then return end
    OW.version, OW.pass = v, p
    for id in pairs(OW.ids) do
        local inv, owner = inventoryOf(id)
        if inv then
            OW.ids[id], OW.n = nil, OW.n - 1
            local localId = idOfActor(owner) or id
            local k = known[localId]
            if not k then
                k = { counts = counts(inv), fp = fingerprint(inv), closed = closedOf(owner), spawned = lootSpawned(owner) }
                known[localId] = k
            end
            sendFull(localId, inv, k, owner)
            log("crates: %s is here now, its contents sent to who asked before", tostring(id))
        end
    end
end

-- Guest: a change of its own to the host, numbered, kept until acked. sp is
-- InitialLootSpawned now: gone from false to true since the last change seen
-- here, the game spawned the container's loot in this change, which did not
-- come from the backpack and must not be refunded there (loot flag).
local function sendChange(id, k, d, sp)
    local loot = k.spawned == false and sp == true
    -- For undoing it on boxnone (refuse): a flag that could not be read counts as loot.
    local undoLoot = sp ~= false and k.spawned ~= true
    k.spawned = sp
    k.seq = (k.seq or 0) + 1
    k.out = k.out or {}
    k.out[#k.out + 1] = { seq = k.seq, d = d, loot = undoLoot }
    net.sendHost("boxd", props.wire(id), encode(d), k.seq, loot and 1 or 0)
end

-- Guest: undoes a change d made here to a container the host does not have
-- loaded (no one could bring it to the host's save or to the other guests).
-- The backpack first, measured: the box goes back only by what the backpack
-- really gave back or took, so nothing comes out of nothing. Loot the game
-- just spawned (loot) came from no backpack: what it added only leaves the
-- box. Returns what could not be undone (signed as in d) and whether any.
local function refuse(k, inv, owner, d, loot)
    local bp, give, boxUndo = backpack(), {}, {}
    for p, n in pairs(d) do
        if loot and n > 0 then boxUndo[p] = -n else give[p] = n end
    end
    if bp and next(give) then
        local okB, before = pcall(counts, bp)
        apply(bp, give)
        local okA, after = pcall(counts, bp)
        if okB and okA then
            for p in pairs(give) do
                local moved = (after[p] or 0) - (before[p] or 0)
                if moved ~= 0 then boxUndo[p] = -moved end
            end
        end
    end
    local before = counts(inv)
    apply(inv, boxUndo)
    local after = counts(inv)
    local rest, any = {}, false
    for p, n in pairs(d) do
        local r = n + (after[p] or 0) - (before[p] or 0)
        if r ~= 0 then rest[p] = r any = true end
    end
    k.spawned = lootSpawned(owner)
    return rest, any
end

-- Name, colour and the two icons a player gave a crate (boxlook): a word of the
-- shared state store (net.lua), so the newest counts in every game; a crate loaded
-- after the word came takes it when it is first looked at. The fields and the game's
-- own setters are from Bemno (upstream 2026-12-31).
M.LOOK_EVERY = 1
function M.lookOf(inv)
    local c = inv.Color
    return string.format("%.4f,%.4f,%.4f,%.4f,%d,%d,", c.R, c.G, c.B, c.A, inv.PrimaryIconIndex, inv.SecondaryIconIndex)
        .. inv.Name:ToString():gsub("[%%|\r\n]", function(ch) return string.format("%%%02X", ch:byte()) end)
end
function M.setLook(inv, look)
    local pat = "^([^,]+,[^,]+,[^,]+,[^,]+),(%-?%d+),(%-?%d+),(.*)$"
    local color, one, two, name = look:match(pat)
    local r, g, b, a = (color or ""):match("^([^,]+),([^,]+),([^,]+),([^,]+)$")
    r, g, b, a = tonumber(r), tonumber(g), tonumber(b), tonumber(a)
    if not (name and r and g and b and a) then return false end
    local color0, one0, two0, name0 = M.lookOf(inv):match(pat)
    if color ~= color0 then inv:SetInventoryColor({ R = r, G = g, B = b, A = a }) end
    if one ~= one0 then inv:SetPrimaryIconIndex(math.tointeger(tonumber(one))) end
    if two ~= two0 then inv:SetSecondaryIconIndex(math.tointeger(tonumber(two))) end
    if name ~= name0 then
        inv:SetInventoryName(FText((name:gsub("%%(%x%x)", function(h) return string.char(tonumber(h, 16)) end))))
    end
    return color ~= color0 or one ~= one0 or two ~= two0 or name ~= name0
end
function M.watchLook(id, inv, k)
    if now() - (k.lookAt or -100) < M.LOOK_EVERY then return end
    k.lookAt = now()
    local look = M.lookOf(inv)
    if not k.look then
        local word = net.stateValue("boxlook", props.wire(id))
        if word and M.setLook(inv, word) then look = M.lookOf(inv) end
    elseif look ~= k.look then
        net.send("boxlook", props.wire(id), look)
        log.debug("crates: %s has another name, colour or icon, sent", id)
    end
    k.look = look
end
function M.tookLook(id, msg)
    local inv, owner = inventoryOf(id)
    if not inv then
        props.parkIfUnsure("boxlook", id, function() M.tookLook(id, msg) end)
        return
    end
    local localId = idOfActor(owner) or id
    if M.setLook(inv, msg[4] or "") then log.debug("crates: %s got its name, colour or icon from player %s", localId, tostring(msg.from)) end
    if known[localId] then known[localId].look = M.lookOf(inv) end
end

-- Guest: asks the host for a container's contents, by the name both games know it by.
local function ask(id, k)
    k.asked, k.name = now(), props.wire(id)
    net.sendHost("boxq", k.name)
end

-- Guest: crates this player has just built, until the host's first word on them. Built
-- empty: what is in one already was put in by this player, and is a change for the host.
-- Seen with the things in it the first time, it counted as full of its own, and the
-- host's answer, an empty crate, took them out for good (test rig 2027-01-02).
M.new = {}
local function firstSeen(id, inv, owner)
    local k = { counts = counts(inv), fp = fingerprint(inv), closed = closedOf(owner), spawned = lootSpawned(owner) }
    if M.new[id] then k.counts, k.fp, k.spawned = {}, nil, true end
    known[id] = k
    return k
end
function M.built(id)
    if isHost then return end
    M.new[id] = true
    local k = known[id]
    if k then k.counts, k.fp, k.spawned, k.pending, k.noHost = {}, nil, true, true, nil end
end

local function watch(id, inv, owner)
    local k = known[id]
    if not k then
        k = firstSeen(id, inv, owner)
        if not isHost then
            k.pending = true
            ask(id, k)
        end
        return
    end
    k.seen = now()
    -- Just built, its lid and look were told under a name no other game has: once more under the new one.
    local name = props.wire(id)
    if k.told and k.told ~= name and props.isOwnNew(id) then k.closed, k.look = nil, k.look and "" end
    k.told = name
    local closed = closedOf(owner)
    if closed ~= nil and closed ~= k.closed then
        k.closed = closed
        net.send("boxlid", props.wire(id), closed and 1 or 0)
    end
    pcall(M.watchLook, id, inv, k)
    -- A crate just built here is asked for before build.lua has named it: the host
    -- never has one by that first name, and for ASK_ABSENT everything put in was
    -- taken out again (report 20270101-234747). Named since, it is asked for at once.
    if (k.pending or k.noHost) and k.name ~= props.wire(id) then ask(id, k) end
    if k.pending then
        if now() - k.asked > ASK_AGAIN then ask(id, k) end
        return
    end
    if k.noHost and M.ownZone() then
        -- This guest leads a zone of its own, far from the host (zone.lua),
        -- where the host's game has nothing loaded: a change here is kept
        -- (it cannot reach the host's save). Undone, a guest could not empty
        -- a buoy out at sea and it never sank (report 20261208-202054).
        if k.fp == nil or fingerprint(inv) ~= k.fp then
            k.counts, k.fp, k.short = counts(inv), fingerprint(inv), nil
            log.debug("crates: %s not on host, own zone: the change is kept here", id)
        end
        if now() - k.asked > ASK_ABSENT then ask(id, k) end
        return
    end
    if k.noHost then
        -- The host does not have it loaded: asked again now and then. A
        -- change made here meanwhile is undone at once (refuse): it could
        -- reach neither the host's save nor the other guests, and the
        -- container's half of it lived only in this game. The baseline stays;
        -- what could not be undone yet is tried again each poll (fp unset),
        -- and if the host's contents come first it goes there as a boxd.
        if k.fp == nil or fingerprint(inv) ~= k.fp then
            local c = counts(inv)
            local d, any = diff(k.counts, c)
            if any then
                local sp = lootSpawned(owner)
                local rest, short = refuse(k, inv, owner, d, sp ~= false and k.spawned ~= true)
                local was = k.short
                k.short = short and encode(rest) or nil
                if k.short ~= was or not short then
                    log("crates: %s not on host, my change undone: %s%s", id, encode(d),
                        short and string.format(" (left: %s)", k.short) or "")
                end
            else
                k.short = nil
            end
            k.fp = (not k.short) and fingerprint(inv) or nil
        end
        if now() - k.asked > ASK_ABSENT then ask(id, k) end
        return
    end
    local fp = fingerprint(inv)
    if fp == k.fp then return end
    local c = counts(inv)
    local d, any = diff(k.counts, c)
    if not any then k.counts, k.fp = c, fp return end
    if isHost then
        k.counts, k.fp = c, fp
        sendFull(id, inv, k, owner)
    else
        -- Kept in k.out until the host acks it: if it turns out not to have
        -- the container (boxnone), nothing sent since then has been applied
        -- anywhere.
        k.counts, k.fp = c, fp
        sendChange(id, k, d, lootSpawned(owner))
    end
    if log.debugOn then
        log.debug("crates: %s changed on my side: %s (found by %s)", id, encode(d),
            EV.now and "its event" or "the poll, " .. owner:GetClass():GetFName():ToString())
    end
end

-- A container's event ran here (told by the DLL at the next pump): it is
-- looked at now, if the poll has seen it before and it is in range (one seen
-- for the first time is read and asked for by the poll, within its budget).
-- What this game itself put into a container on another player's word fires
-- the event too: the baseline was set with it, and nothing is found.
function EV.on(i)
    return function(owner)
        EV.heard[i] = (EV.heard[i] or 0) + 1
        if EV.heard[i] == 1 then log.debug("crates: %s heard through the DLL for the first time", EV.FNS[i][2]:sub(1, 40)) end
        local addr = owner:GetAddress()
        local cand = EV.byOwner[addr]
        if not (cand and known[cand.id]) then return end
        local inv = M.invOf(cand)
        local ow = inv and inv:IsValid() and inv:GetOwner()
        -- Another object at an address used again: not this candidate's.
        if not (ow and ow:IsValid() and ow:GetAddress() == addr) then return end
        local pawn = localPC().Pawn
        if not (pawn and pawn:IsValid()) then return end
        local me, l = pawn:K2_GetActorLocation(), ow:K2_GetActorLocation()
        local dx, dy, dz = l.X - me.X, l.Y - me.Y, l.Z - me.Z
        if dx * dx + dy * dy + dz * dz >= RANGE * RANGE then return end
        EV.now = true
        local ok, err = pcall(watch, cand.id, inv, ow)
        EV.now = false
        if not ok then log.error("crates error %s (event): %s", cand.id, tostring(err)) end
    end
end

-- Hooked once a class is loaded; again only when it was loaded anew at
-- another place. Without the DLL's hooks the poll alone finds the changes.
function EV.hook(t)
    if EV.left == 0 or t - EV.tryAt < EV.HOOK_EVERY then return end
    EV.tryAt = t
    if not native.hooks() then EV.left = 0 return end
    local left = 0
    for i, f in ipairs(EV.FNS) do
        if not EV.done[i] then
            local path = EV.DIR .. f[1] .. "." .. f[1] .. "_C:" .. f[2]
            local fn = StaticFindObject(path)
            if fn and fn:IsValid() then
                local addr = fn:GetAddress()
                if EV.hookedAt[i] == addr or native.onCall(path, EV.on(i)) then
                    EV.hookedAt[i], EV.done[i] = addr, true
                    log.debug("crates: %s of %s heard through the DLL", f[2]:sub(1, 40), f[1])
                end
            end
            if not EV.done[i] then left = left + 1 end
        end
    end
    EV.left = left
end

-- Blueprint class names do not work in FindObjects; modules are found through
-- their C++ module component, filtered on the owner's class name.
-- Walked every module of the world (about 757) with five calls each, in one
-- tick, for machines.lua every 3 s and terminals.lua every 5 s: about 3800
-- calls for an answer that only changes when a module is made or destroyed.
-- The answer is now kept per name for as long as the list of module
-- components is the same one (native.all's version); without the DLL's list
-- there is no version and every call walks as before.
-- A component whose owner is not there (yet) is kept aside and asked again
-- at every call: the list's version does not change when its owner comes.
-- The first build kept nothing while there was one such component, and in
-- the first session there always was one ("not kept" at every walk,
-- 2026-12-15), so the walk went on as before.
local namedKept = {}        -- match -> { version, owners, open }
local function namedOwner(c, match)
    local owner = c:GetOwner()
    if not (owner and owner:IsValid()) then return nil, c:IsValid() end
    if owner:GetClass():GetFName():ToString():find(match) then
        local full = pathOf(owner)
        if not (full:find("Default__", 1, true) or full:find("_GEN_VARIABLE", 1, true)) then return owner end
    end
    return nil, false
end
function M.modulesNamed(match)
    local out = {}
    local ok, comps, version = pcall(native.all, "VoyageModuleComponent", 0x30)
    local kept = ok and version and namedKept[match]
    if kept and kept.version == version then
        local open = {}
        for _, c in ipairs(kept.open) do
            local okC, owner, later = pcall(namedOwner, c, match)
            if okC and owner then kept.owners[#kept.owners + 1] = owner
            elseif okC and later then open[#open + 1] = c end
        end
        kept.open = open
        for _, owner in ipairs(kept.owners) do
            if owner:IsValid() then out[#out + 1] = owner end
        end
        return out
    end
    local open = {}
    for _, c in ipairs((ok and comps) or {}) do
        local okC, owner, later = pcall(namedOwner, c, match)
        if okC and owner then out[#out + 1] = owner
        elseif not okC or later then open[#open + 1] = c end
    end
    if log.debugOn then log.debug("crates: modules named %s walked: %d of %d, %d without an owner, %s", match, #out, #((ok and comps) or {}), #open, version and "kept" or "not kept") end
    namedKept[match] = ok and version and { version = version, owners = { table.unpack(out) }, open = open } or nil
    return out
end

M.counts, M.diff, M.apply, M.encode, M.decode, M.loadItem, M.idOfActor = counts, diff, apply, encode, decode, loadItem, idOfActor
M.mapEncode, M.mapWrite, M.mapCount = mapEncode, mapWrite, mapCount

function M.init(netModule, logFn, localPCFn, nowFn, propsModule, host)
    net, log, localPC, now, props, isHost = netModule, log.of(logFn), localPCFn, nowFn, propsModule, host
end

function M.reset()
    candidates, known, lastScan, lastPoll, invCache, M.new = {}, {}, -100, -100, {}, {}
    namedKept = {}
    M.PB.at, M.PB.left, M.PB.loggedAt = 1, 0, -100
    absentLogged, acked = {}, {}
    OW.ids, OW.n, OW.version, OW.pass = {}, 0, nil, nil
    M.FL.sent, M.FL.unknown, M.FL.new, M.FL.at = {}, {}, {}, -100
    M.EV.done, M.EV.tryAt, M.EV.left, M.EV.byOwner, M.EV.heard = {}, -100, nil, {}, {}
end

-- A player has left (slot), or the session is over (nil). The host's ack for
-- a slot must go with its player: the next one in that slot numbers from 1
-- again, and its first changes would count as applied already. Over (nil),
-- a guest's unacked changes go too: no host will ack them now.
-- A boxd of the slot's player still parked for the index is marked stale by
-- the slot's generation (see handle).
function M.forget(slot)
    slot = tonumber(slot)
    if slot then
        for _, a in pairs(acked) do a[slot] = nil end
        for id, slots in pairs(OW.ids) do
            slots[slot] = nil
            if not next(slots) then OW.ids[id], OW.n = nil, OW.n - 1 end
        end
        gen[slot] = (gen[slot] or 0) + 1
        return
    end
    acked = {}
    for _, k in pairs(known) do k.out, k.seq = nil, nil end
end

-- For the tests: the host's ack field and a guest's unacked changes.
function M.ackField(id) return ackField(id) end
function M.outOf(id) return known[id] and known[id].out end

-- Time per part: a guest joining at a place full of containers spent up to
-- 440 ms a tick in this module for half a minute (report 20261212-210107),
-- and the diagnosis line has one number for all of it. "new" is a container
-- seen for the first time (read and asked for), "known" the poll of one seen
-- before, "find" looking each candidate up; per poll the largest single one
-- counts as the max.
local part = require("parts").new("crates")
M.part = part
-- A poll looks at the candidates for at most BUDGET ms and goes on where it
-- stopped in the next tick, until all were looked at once (a pass); the next
-- pass POLL_EVERY s after the last began. With hundreds of containers around,
-- reading each one new (contents, lid, the host asked) took a tick up to 440 ms.
local PB = { BUDGET = 3, at = 1, left = 0, LOG_EVERY = 10, loggedAt = -100 }
M.PB = PB

function M.tick()
    part.log()
    local t = now()
    local okE, errE = pcall(EV.hook, t)
    if not okE then log.error("crates: events: %s", tostring(errE)) end
    if isHost then
        local okO, errO = pcall(payOwed)
        if not okO then log.error("crates: owed contents: %s", tostring(errO)) end
    end
    -- The scan before the poll's gate: one refused its slot (slots.lua) asks
    -- again next tick, not a poll (10 ticks) later; the poll meanwhile uses
    -- the last scan's candidates.
    if t - lastScan >= SCAN_EVERY and slots.take("boxes") then lastScan = t part("scan", scan) end
    if PB.left <= 0 then
        if t - lastPoll < POLL_EVERY then return end
        lastPoll = t
        PB.left = #candidates
        if isHost then
            local okF, errF = part("buoys", M.floatPoll)
            if not okF then log.error("boxes: buoys: %s", tostring(errF)) end
        end
    end
    local pawn = localPC().Pawn
    if not (pawn and pawn:IsValid()) then PB.left = 0 return end
    local me = pawn:K2_GetActorLocation()
    local clock = os.clock
    local findMs, newMs, newMax, knownMs, knownMax = 0, 0, 0, 0, 0
    local n, i, looked, t0 = #candidates, PB.at, 0, clock()
    if i > n then i = 1 end
    local want = math.min(PB.left, n)
    while looked < want do
        local cand = candidates[i]
        i, looked = i % n + 1, looked + 1
        local c0 = clock()
        local inv = M.invOf(cand)
        local owner = inv and inv:IsValid() and inv:GetOwner()
        -- A detonated sea mine left its inventory without an owner, and the error
        -- stopped every box's sync each poll (bench 2026-12-01).
        -- Emptied by the launch: no player took that out.
        if owner and cand.rocket and owner:IsValid() and not rocketInput(owner) then known[cand.id], owner = nil, nil end
        if owner and owner:IsValid() then
            local l = cand.spot and cand.spot:K2_GetComponentLocation() or owner:K2_GetActorLocation()
            local dx, dy, dz = l.X - me.X, l.Y - me.Y, l.Z - me.Z
            if dx * dx + dy * dy + dz * dz < RANGE * RANGE then
                local c1 = clock()
                findMs = findMs + (c1 - c0)
                local new = known[cand.id] == nil
                local ok, err = pcall(watch, cand.id, inv, owner)
                if not ok then log.error("crates error %s: %s", cand.id, tostring(err)) end
                local d = clock() - c1
                if new then newMs, newMax = newMs + d, math.max(newMax, d)
                else knownMs, knownMax = knownMs + d, math.max(knownMax, d) end
                c0 = nil
            end
        end
        if c0 then findMs = findMs + (clock() - c0) end
        if (clock() - t0) * 1000 >= PB.BUDGET then break end
    end
    PB.at, PB.left = i, looked < want and PB.left - looked or 0
    if PB.left > 0 and log.debugOn and t - PB.loggedAt >= PB.LOG_EVERY then
        PB.loggedAt = t
        log.debug("crates: poll over its %d ms, %d of %d looked at, the rest next tick", PB.BUDGET, looked, n)
    end
    part.add("find", findMs * 1000)
    if newMs > 0 then part.add("new", newMs * 1000) part.add("new one", newMax * 1000) end
    if knownMs > 0 then part.add("known", knownMs * 1000) part.add("known one", knownMax * 1000) end
end

-- Buoys float with physics in every game, and the boat of the one who steers it
-- pushes them about in that game only: a buoy two players stood on was not
-- there for the one at the wheel (user 2026-12-10), like the sea mines before;
-- after a relog it was. The host's place is the place: it sends where its
-- buoys are (boxpos) when one moved, and all of them now and then; a guest
-- puts its own copy there when that lies POS_OFF cm or more away.
-- A buoy the host's game made this session is in no other game: the trash
-- areas that make them stand still there (ocean.lua). Its line carries its
-- class, and a guest near it makes a copy (idea and the three findings: Bemno,
-- CoopSync 0.3.00-n6, ocean.lua): a copy sinks whatever its buoyancy says, so
-- it has no physics and follows the host's as an egg sack does (ocean.follow);
-- without physics nothing can push it, so nothing bumps into it, a boat would
-- stop dead; and an empty one sinks by itself, which a copy is until its
-- contents are here. It goes with the host's (props' "gone").
-- WAIT: s a buoy must stay unknown, one from the save is in the index by then.
-- NEAR: cm from this player; farther off the game has the sea unloaded.
local FL = { EVERY = 2, AGAIN = 10, MOVED = 30, OFF = 300, WAIT = 5, NEAR = 20000, sent = {}, unknown = {}, new = {}, at = -100 }
M.FL = FL
FL.PERSIST = "/Script/Voyage.VoyagePersistentActorComponent"
-- The class path of a buoy made this session, "" for one of the save or the
-- level (stored ones carry their zone, as loose items do: ocean.lua). Kept in
-- FL.new: one the host's save takes meanwhile is still in no guest's world.
function FL.newClass(id, owner)
    if not id:find("^%-?%d+$") then return "" end
    local pc = owner:GetComponentByClass(StaticFindObject(FL.PERSIST))
    local zone = pc.LastStoredZoneId:ToString()
    return (zone == "" or zone == "None") and pathOf(owner:GetClass()) or ""
end
function FL.make(msg)
    local path, x, y, z = msg[10], tonumber(msg[4]), tonumber(msg[5]), tonumber(msg[6])
    local me = localPC().Pawn:K2_GetActorLocation()
    if not (x and y and z) or (me.X - x) ^ 2 + (me.Y - y) ^ 2 + (me.Z - z) ^ 2 > FL.NEAR ^ 2 then return end
    local cls = require("assets").want(path)
    local ps = native.first("VoyagePersistentSubsystem")
    if not (cls and cls:IsValid() and ps and ps:IsValid()) then return end
    local yaw = math.rad((tonumber(msg[8]) or 0) / 2)
    local a = ps:SpawnRuntimeActorFromClass(ps:GetOuter(), cls, nil, { Rotation = { X = 0, Y = 0, Z = math.sin(yaw), W = math.cos(yaw) },
        Translation = { X = x, Y = y, Z = z }, Scale3D = { X = 1, Y = 1, Z = 1 } }, { Value = 0 }, nil, {})
    if not (a and a:IsValid()) then return end
    local pc = a:GetComponentByClass(StaticFindObject(FL.PERSIST))
    local id = pc and pc:IsValid() and pc.PersistentUniqueId
    if not id or id == 0 then a:K2_DestroyActor() return end
    props.alias(msg[3], tostring(id), pc)
    a.InitialLootSpawned = msg[11] == "1"
    pcall(function() a.CanSink = false end)      -- not every kind has it
    a.RootComponent:SetSimulatePhysics(false)
    for _, e in ipairs(a:K2_GetComponentsByClass(StaticFindObject("/Script/Engine.PrimitiveComponent")) or {}) do
        local c = e.get and e:get() or e
        if c:GetCollisionEnabled() == 3 then c:SetCollisionEnabled(1) end
    end
    require("persist").keepOut(a)
    log.debug("boxes: buoy %s of the host made here as %s", msg[3], tostring(id))
end
local function isFloater(owner)
    return owner:GetClass():GetFName():ToString():find("Buoy", 1, true) ~= nil
end
local function floatPoll()
    local t = now()
    if t - FL.at < FL.EVERY then return end
    FL.at = t
    for _, cand in ipairs(candidates) do
        pcall(function()
            -- Whether it floats is known after the first look.
            if cand.floater == false then return end
            local inv = M.invOf(cand)
            local owner = inv and inv:IsValid() and inv:GetOwner()
            if not (owner and owner:IsValid()) then return end
            if cand.floater == nil then cand.floater = isFloater(owner) end
            if not cand.floater then return end
            local l, r = owner:K2_GetActorLocation(), owner:K2_GetActorRotation()
            local o = FL.sent[cand.id]
            local d = o and math.sqrt((l.X - o.X) ^ 2 + (l.Y - o.Y) ^ 2 + (l.Z - o.Z) ^ 2) or math.huge
            if d < FL.MOVED and t - o.t < FL.AGAIN then return end
            local cls = FL.new[cand.id] or FL.newClass(cand.id, owner)
            FL.new[cand.id] = cls
            if cls ~= "" then
                props.markOwn(cand.id)
                require("ocean").follow(props.wire(cand.id), owner)
            end
            if not FL.sent[cand.id] then
                local okN, name = pcall(function() return owner:GetFName():ToString() end)
                log.debug("boxes: buoy %s (%s) sent first at %.0f %.0f %.0f", tostring(cand.id),
                    okN and name or "?", l.X, l.Y, l.Z)
            end
            FL.sent[cand.id] = { X = l.X, Y = l.Y, Z = l.Z, t = t }
            net.send("boxpos", props.wire(cand.id), string.format("%.0f", l.X), string.format("%.0f", l.Y),
                string.format("%.0f", l.Z), string.format("%.1f", r.Pitch), string.format("%.1f", r.Yaw),
                string.format("%.1f", r.Roll), cls, owner.InitialLootSpawned and 1 or 0)
        end)
    end
end
M.floatPoll = floatPoll
local function placeFloater(id, owner, msg)
    if not isFloater(owner) then return end
    local x, y, z = tonumber(msg[4]), tonumber(msg[5]), tonumber(msg[6])
    if not (x and y and z) then return end
    local l = owner:K2_GetActorLocation()
    local d = math.sqrt((l.X - x) ^ 2 + (l.Y - y) ^ 2 + (l.Z - z) ^ 2)
    if d < FL.OFF then return end
    owner:K2_SetActorLocationAndRotation({ X = x, Y = y, Z = z },
        { Pitch = tonumber(msg[7]) or 0, Yaw = tonumber(msg[8]) or 0, Roll = tonumber(msg[9]) or 0 }, false, {}, true)
    pcall(function()
        local root = owner.RootComponent
        root:SetPhysicsLinearVelocity({ X = 0, Y = 0, Z = 0 }, false, FName("None"))
        root:SetPhysicsAngularVelocityInDegrees({ X = 0, Y = 0, Z = 0 }, false, FName("None"))
    end)
    log.debug("boxes: buoy %s lay %.0f cm from the host's place, moved there", tostring(id), d)
end

function M.handle(msg)
    local kind = msg[1]
    if kind == "boxlook" then
        local ok, err = pcall(M.tookLook, msg[3], msg)
        if not ok then log.error("crates: look of %s: %s", tostring(msg[3]), tostring(err)) end
        return true
    end
    if kind ~= "boxs" and kind ~= "boxd" and kind ~= "boxq" and kind ~= "boxlid" and kind ~= "boxnone"
        and kind ~= "boxr" and kind ~= "boxpos" then return false end
    -- Questions and changes are for the host; contents and "not here" are the
    -- host's word. Anything else is dropped before the container is looked
    -- up: a guest that made a known entry for it never asked the host.
    local fromHost = msg.from == net.HOST
    if kind == "boxq" or kind == "boxd" then
        if not isHost or not msg.from then return true end
    elseif kind == "boxs" or kind == "boxnone" or kind == "boxr" or kind == "boxpos" then
        if isHost or not fromHost then return true end
    end
    local id = msg[3]
    if kind == "boxr" then
        -- What the host could not do of this player's change: undone in the
        -- backpack, where the game put what was taken (or took what was put
        -- in). Not tied to the container being loaded here.
        local inv = backpack()
        local undo = decode(msg[4])
        local short = inv and apply(inv, undo) or -1
        log.error("crates: %s, host could not apply my change %s, undo in backpack: %s%s", tostring(id),
            tostring(msg[5] or "?"), msg[4] or "",
            short < 0 and " (no backpack)" or short > 0 and (" (" .. short .. " did not work)") or "")
        return true
    end
    -- The sender's slot generation when the line came; the same table is
    -- handled again when a parked line runs.
    if kind == "boxd" and msg.boxGen == nil then msg.boxGen = gen[msg.from] or 0 end
    local stale = kind == "boxd" and msg.boxGen ~= (gen[msg.from] or 0)
    local inv, owner = inventoryOf(id)
    if kind == "boxpos" then
        if inv then
            local ok, err = pcall(placeFloater, id, owner, msg)
            if not ok then log.error("boxes: buoy %s: %s", tostring(id), tostring(err)) end
        elseif not FL.unknown[id] then
            -- A buoy at the host this game does not know by that id: a buoy
            -- the others stood on was not there at the host (2026-12-14), and
            -- nothing said whether the host's places ever arrived.
            FL.unknown[id] = now()
            log.debug("boxes: buoy %s of the host not known here (at %s %s %s)", tostring(id),
                tostring(msg[4]), tostring(msg[5]), tostring(msg[6]))
        elseif (msg[10] or "") ~= "" and now() - FL.unknown[id] >= FL.WAIT and not props.missUnsure(id) then
            local ok, err = pcall(FL.make, msg)
            if not ok then log.error("boxes: buoy %s: %s", tostring(id), tostring(err)) end
        end
        return true
    end
    -- Here but not indexed yet (P18): answered once props' next index pass
    -- is done, not with boxnone. Contents (boxs) are the newest only.
    if not inv and props.parkIfUnsure(kind ~= "boxd" and kind or nil, id, function() M.handle(msg) end) then return true end
    if not inv then
        -- The host's contents go to every guest, for every change by any of
        -- them: a guest elsewhere is told about containers it has not loaded
        -- all the time, so that is logged once per container.
        if kind ~= "boxs" then
            log.debug("crates: %s %s does not exist here", kind, tostring(id))
        elseif id and not absentLogged[id] then
            absentLogged[id] = true
            log.debug("crates: box %s does not exist here (logged once)", tostring(id))
        end
        -- The asker waited for an answer for ever, asking every few seconds
        -- and keeping its own changes back. The boxd's seq is named, so the
        -- guest holds back that change only: a later one may be applied
        -- already, the container loaded here meanwhile. A stale boxd's
        -- sender is gone, and its seq would hit the slot's next player.
        if kind == "boxq" then
            net.sendTo(msg.from, "boxnone", id, 0)
            owe(id, msg.from)
        elseif kind == "boxd" and not stale then
            net.sendTo(msg.from, "boxnone", id, tonumber(msg[5]) or "")
            owe(id, msg.from)
        end
        return true
    end
    local localId = idOfActor(owner) or id
    local k = known[localId]
    if kind == "boxlid" then
        -- No entry is made for a lid alone: on a guest that container then
        -- counted as known, and the host was never asked for its contents.
        local closed = msg[4] == "1"
        if k then k.closed = closed end
        setLid(owner, closed)
        return true
    end
    if kind == "boxnone" then
        if k and M.new[localId] then
            -- The host's copy is still to be made: its contents come by themselves then (owe).
            k.asked = now()
        elseif k then
            -- The change it names was not applied: it is undone here at once
            -- (refuse), and the baseline goes back to before it. What could
            -- not be undone yet stays a difference to the baseline, which the
            -- next poll tries again (fp unset). Only that one: a later boxd
            -- may have found the container loaded and been applied, and
            -- undone here too it would be lost. 0 answers a boxq, which
            -- undoes nothing (each boxd gets its own answer); no seq is an
            -- old host, for which none was applied.
            local which = tonumber(msg[4])
            if M.ownZone() then
                -- Far from the host in a zone of its own: kept here (poll).
                k.out, k.fp = nil, nil
            elseif k.out and #k.out > 0 and which ~= 0 then
                local base, keep, undone = {}, {}, {}
                for p, n in pairs(k.counts) do base[p] = n end
                for _, e in ipairs(k.out) do
                    if which == nil or e.seq == which then
                        for p, n in pairs(e.d) do base[p] = (base[p] or 0) - n end
                        undone[#undone + 1] = e
                    else
                        keep[#keep + 1] = e
                    end
                end
                for _, e in ipairs(undone) do
                    local rest, short = refuse(k, inv, owner, e.d, e.loot)
                    log("crates: %s not on host, my change undone: %s%s", localId, encode(e.d),
                        short and string.format(" (left: %s)", encode(rest)) or "")
                end
                if #undone > 0 then k.counts, k.fp = base, nil end
                k.out = (#keep > 0) and keep or nil
            end
            if not k.noHost then log.debug("crates: %s not on host right now, asking again later", localId) end
            k.pending, k.noHost, k.asked = false, true, now()
        end
        return true
    end
    if not k then k = firstSeen(localId, inv, owner) end
    if kind == "boxq" then
        sendFull(localId, inv, k, owner)
    elseif kind == "boxd" then
        local d = decode(msg[4])
        -- The guest may have opened it first and spawned its own loot: then
        -- what it adds came from no backpack (the guest's loot flag; an old
        -- guest's line is told by the flag here, still unset before it).
        local loot = msg[6] == "1" or lootSpawned(owner) == false
        pcall(function() owner.InitialLootSpawned = true end)
        local okB, before = pcall(counts, inv)
        local short = apply(inv, d)
        local okA, after = pcall(counts, inv)
        -- Something that did not go is worth reading in every log; the change itself is detail.
        local say = short > 0 and log.warn or log.debug
        say("crates: player %s changed %s: %s%s", tostring(msg.from), localId, msg[4] or "",
            short > 0 and (" (" .. short .. " did not work)") or "")
        -- Two players took the same item, or the box was full: the sender
        -- has what the box never gave (or lost what it never got). Counts
        -- that could not be read say nothing, and then nothing goes back.
        -- Spawned loot that found no room is lost, as before boxr: given to
        -- the backpack it would be items out of nothing (two guests opening
        -- a fresh crate at once each spawn theirs). A stale line's sender
        -- has left, and the slot may hold a new player: nothing goes back,
        -- and no ack is kept for it. Its change is still applied, as its
        -- game made it.
        if okB and okA and not stale then
            local rest, any = notDone(d, before, after)
            if any and loot then
                local lost = {}
                for p, n in pairs(rest) do
                    if n > 0 then lost[p], rest[p] = n, nil end
                end
                if next(lost) then log("crates: %s, newly created contents from player %s did not fit: %s", localId,
                    tostring(msg.from), encode(lost)) end
                any = next(rest) ~= nil
            end
            if any then
                net.sendTo(msg.from, "boxr", props.wire(localId), encode(rest), msg[5] or "")
                log.error("crates: %s failed, player %s gets back: %s", localId, tostring(msg.from), encode(rest))
            end
        end
        if stale then log.warn("crates: change %s from player %s who has left, no reply", localId, tostring(msg.from)) end
        -- Ack only a numbered change: a boxd without seq is the old line.
        -- The last one applied, not the highest: the next player in a slot
        -- numbers from 1 again.
        local seq = tonumber(msg[5])
        if seq and not stale then
            acked[localId] = acked[localId] or {}
            acked[localId][msg.from] = seq
        end
        sendFull(localId, inv, k, owner)
    elseif kind == "boxs" then
        -- Read before the host's flag is taken over: whether this game had
        -- spawned the loot itself (sendChange's loot flag).
        local spawnedHere = lootSpawned(owner)
        if msg[5] == "1" then pcall(function() owner.InitialLootSpawned = true end) end
        -- Which of the own changes the host has applied (the ack field; none
        -- in an old line, and without the own slot nothing can be told).
        local ack = msg[6]
        local mine
        if ack and net.me then
            mine = 0
            for slot, seq in ack:gmatch("(%d+):(%d+)") do
                if tonumber(slot) == net.me then mine = tonumber(seq) end
            end
        end
        if mine and k.out then
            local keep = {}
            for _, e in ipairs(k.out) do if e.seq > mine then keep[#keep + 1] = e end end
            k.out = (#keep > 0) and keep or nil
        elseif not mine then
            k.out = nil
        end
        local watched = k.noHost or k.pending or now() - (k.seen or -100) < POLL_EVERY * 4
        -- Loot this game spawned while the host's answer was under way: the host has its own.
        local ownLoot = k.pending and spawnedHere ~= false and k.spawned == false
        if watched and not ownLoot and fingerprint(inv) ~= k.fp then
            -- Changed here since the last poll and not sent yet (or while the
            -- host did not have it, or had not answered): taking the host's contents now put
            -- a taken item back and lost one put in. With more players at a
            -- box this happens often. The change goes to the host first.
            -- Only for a container this player is at: elsewhere the host's
            -- contents simply win, as before.
            local c = counts(inv)
            local d, any = diff(k.counts, c)
            k.counts, k.fp, k.noHost = c, fingerprint(inv), nil
            if any then
                sendChange(localId, k, d, spawnedHere)
                k.spawned = lootSpawned(owner)
                if log.debugOn then log.debug("crates: %s changed on my side before the host's contents arrived: %s", localId, encode(d)) end
                -- An old host (no ack): its answer holds both, as before.
                if not mine then k.out = nil return true end
            end
        end
        -- The host's contents plus the own changes it has not applied yet: a
        -- boxs made by another player's change before this one's boxd came
        -- put a taken item back here, to be taken a second time.
        local target = rebase(decode(msg[4]), k.out)
        local d, any = diff(counts(inv), target)
        if any then
            local short = apply(inv, d)
            if short > 0 or log.debugOn then
                local say = short > 0 and log.warn or log.debug
                say("crates: %s set as host's%s: %s%s", localId, k.out and (" + " .. #k.out .. " own") or "",
                    encode(d), short > 0 and (" (" .. short .. " did not work)") or "")
            end
        end
        k.counts, k.fp, k.pending, k.noHost = counts(inv), fingerprint(inv), false, nil
        k.spawned = lootSpawned(owner)
        M.new[localId] = nil
    end
    return true
end

return M
