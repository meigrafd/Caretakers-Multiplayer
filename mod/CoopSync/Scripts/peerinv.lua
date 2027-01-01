-- The other player's backpack, opened with E on the puppet. Each side sends
-- its own backpack (the weight inventory) when it changes (pinv, full). The
-- receiver keeps a hidden player box attached to the puppet with those
-- contents, so the game's own E and inventory menu work on it. What the local
-- player takes out or puts in is sent to the owner as item +/- count (pinvd);
-- the owner applies it to its backpack and sends the new contents back.
-- Item state (ItemData: charge, fill level, durability) travels beside the counts
-- as a list per item name in slot order; a battery handed over this way came full
-- or empty (todo 24/11).
--
-- Up to seven other players: one box per player (slot), on that player's
-- puppet, with its own baseline. pinv goes to everyone (each game keeps a box
-- of each other player); pinvd goes only to the owner of the box that was
-- changed (sent to all, every other player would have taken the items out of
-- its own backpack). The owner decides what a change came to: what it could not
-- take out (two players took the same item) goes back to the sender as pinvr,
-- which takes it out of its own backpack again; what was put in and found no
-- room goes back the same way and is put back into the sender's backpack.
-- pinvq asks one player for its backpack (a box just made, nothing received
-- yet).
local M = {}
local log = require("log")
local native = require("native")
local anim = require("anim")

local BOX_CLASS = "/Game/Blueprints/Interactives/Containers/BP_Inventory_PlayerBox_Small.BP_Inventory_PlayerBox_Small_C"
local INV_CLASS = "/Script/Voyage.VoyageBaseInventoryComponent"
local MODULE_CLASS = "/Script/Voyage.VoyageModuleComponent"
local PERSIST_CLASS = "/Script/Voyage.VoyagePersistentActorComponent"
local POLL_EVERY = 0.5
local SUMMON_AGAIN = 10
local MAX_STATE_BYTES = 4096
-- At the head: looking there shows the box's name (peerpower.lua's choices).
local OFFSET = { X = 0, Y = 0, Z = 155 }   -- on the body mesh, whose origin is at the feet; head bone at 160

local net, localPC, now, boxes, console
local own = { fp = nil, counts = {} }          -- our backpack as last sent
-- Per other player (slot): its box and the box as last set from that player.
--   boxPath, lastSummon   the box actor and when it was last asked for
--   fp, counts, states    the baseline: what the local player changes is the
--                         difference to it (nil until contents have been set)
--   last                  { counts, states, raw }: the newest backpack received,
--                         also before the box existed or after it was lost
--   setRaw                the payload the box was last set from
--   name                  the name on the box
local mirror = {}
local boxOwner = {}                             -- box actor path -> slot
local lastPoll = -100

local function mirrorOf(id)
    local m = mirror[id]
    if not m then
        m = { lastSummon = -100, lastAsked = -100, lastAttach = -100 }
        mirror[id] = m
    end
    return m
end

local function pathOf(obj)
    return obj:GetFullName():match("%S+%s+(%S+)")
end

local function backpack()
    local ok, inv = pcall(function() return localPC():GetInventoryComponent(1) end)
    if ok and inv and inv:IsValid() then return inv end
end

local function fingerprint(inv) return inv:GetTotalNumItems() .. ":" .. inv:GetNumOccupiedSlots() end

local function box(id)
    local m = mirror[id]
    local a = m and m.boxPath and StaticFindObject(m.boxPath)
    if a and a:IsValid() then return a, a:GetComponentByClass(StaticFindObject(INV_CLASS)) end
end

local function boxesNow()
    local set = {}
    local ok, comps = pcall(native.all, "VoyageBaseInventoryComponent", 0x10)
    for _, c in ipairs((ok and comps) or {}) do
        pcall(function()
            local o = c:GetOwner()
            if o and o:IsValid() and o:GetClass():GetFName():ToString() == "BP_Inventory_PlayerBox_Small_C" then set[o:GetAddress()] = o end
        end)
    end
    return set
end

-- The same set through FindAllOf, which looks for the one class: boxesNow
-- goes through every inventory in the world (about 1800, five calls each),
-- about 90 ms per new puppet's box before and after its summon (P6, P13).
-- nil when FindAllOf failed. FindAllOf gives nil when there is none.
-- Trusted (fastOk) only once it has found a new box that boxesNow agreed
-- with: until then makeBox still takes boxesNow's set too, so a FindAllOf
-- that cannot see the class never leaves a summoned box nobody knows of.
local fastOk = false
local function boxesFast()
    local ok, list = pcall(native.all, "BP_Inventory_PlayerBox_Small_C")
    if not ok then return nil end
    local set = {}
    for _, o in ipairs(list or {}) do
        pcall(function()
            if o:IsValid() and not o:GetFullName():find("Default__", 1, true) then set[o:GetAddress()] = o end
        end)
    end
    return set
end

-- The box's name is what the game shows when the player looks at it. Defined
-- above makeBox: below it, makeBox called a nil and the name was never set
-- on a new box (pcall log 2026-11-19).
-- With several puppets the name is what tells whose backpack it is: the
-- player's name (peers.lua), unless M.setName gave another. Set again only
-- when it changes.
local nameForAll
local function applyName(id)
    local m = mirror[id]
    local want = m and (m.name or nameForAll or (M.peers and M.peers.name(id)))
    if not want or want == "" or m.nameSet == want then return end
    local a, inv = box(id)
    if not (a and inv and inv:IsValid()) then return end
    pcall(function() a.MaxNameLength = 200 end)
    inv:SetInventoryName(FText(want))
    m.nameSet = want
end

local function attach(made, puppet)
    -- On the body mesh (anim.mesh): a player-character puppet's actor stands
    -- at the capsule centre, and the box hung a metre above the head.
    pcall(function() made:K2_AttachToComponent(anim.mesh(puppet), FName("None"), 1, 1, 1, false) end)
    pcall(function() made.RootComponent:K2_SetRelativeLocationAndRotation(OFFSET, Rot(0, 0, 0), false, {}, true) end)
end

-- A puppet is made again when its actor is lost (peers.lua); the box was
-- fastened once and stayed, hidden and still openable, where the old puppet had
-- stood. It is put on the puppet standing now.
local function keepOnPuppet(id, a, puppet)
    local m = mirror[id]
    local parent = a.RootComponent:GetAttachParent()
    local owner = parent and parent:IsValid() and parent:GetOwner()
    if owner and owner:IsValid() and owner:GetAddress() == puppet:GetAddress() then return end
    if now() - m.lastAttach < SUMMON_AGAIN then return end
    m.lastAttach = now()
    attach(a, puppet)
    log.debug("buddy's backpack: player %d's crate was not attached to the puppet, attaching again", id)
end

-- Returns true when a box was asked for (one summon per tick: the scan before
-- and after must see exactly one new box).
local function makeBox(id, puppet)
    local m = mirrorOf(id)
    if now() - m.lastSummon < SUMMON_AGAIN then return false end
    m.lastSummon = now()
    local cls = StaticFindObject(BOX_CLASS)
    if not (cls and cls:IsValid()) then pcall(LoadAsset, BOX_CLASS:match("^(.-)%.")) end
    local c0 = os.clock()
    local fastBefore = boxesFast()
    local before = (not (fastOk and fastBefore)) and boxesNow() or nil
    console("summon BP_Inventory_PlayerBox_Small_C")
    local made, how
    local fastAfter = fastBefore and boxesFast()
    if fastAfter then
        for addr, o in pairs(fastAfter) do if not fastBefore[addr] then made = o end end
    end
    if before then
        -- Not trusted yet: boxesNow decides, and FindAllOf is trusted from
        -- the first time both found the same new box.
        local slow
        for addr, o in pairs(boxesNow()) do if not before[addr] then slow = o end end
        if slow and made and made:GetAddress() == slow:GetAddress() then fastOk = true end
        made, how = slow, "all inventories"
    else
        how = "FindAllOf"
    end
    log.debug("buddy's backpack: crate for player %d searched with %s in %.1f ms", id, how, (os.clock() - c0) * 1000)
    if not made then log.error("buddy's backpack: crate for player %d could not be created", id) return true end
    -- Never saved into the world, never pushed around. The game is told first
    -- (stock-take 2026-12-14), then its save component goes.
    require("persist").keepOut(made)
    -- And never taken apart: the dismantle tool of the one who stands here
    -- emptied the other player's backpack onto the ground (persist.keepWhole).
    local whole = require("persist").keepWhole(made)
    local pc = made:GetComponentByClass(StaticFindObject(PERSIST_CLASS))
    if pc and pc:IsValid() then pcall(function() pc:K2_DestroyComponent(made) end) end
    pcall(function() made.RootComponent:SetSimulatePhysics(false) end)
    attach(made, puppet)
    pcall(function() made:SetActorHiddenInGame(true) end)
    -- Query only, like peerpower's battery: with full collision the hidden box,
    -- teleported with the puppet into the deck and the recycler, shoved the
    -- moored boat until it rolled onto the quay (2026-11-17). E still hits it.
    -- Standing in a recycler, its intake (CheckOverlaps) swallowed the box and
    -- spat out copies of the other player's backpack. It skips object type 22,
    -- the type of welded crates (bench 2026-11-17).
    for _, c in ipairs(made:K2_GetComponentsByClass(StaticFindObject("/Script/Engine.PrimitiveComponent")) or {}) do
        pcall(function()
            local comp = c
            pcall(function() comp = c:get() end)
            comp:SetCollisionEnabled(1)
            comp:SetCollisionObjectType(22)
            comp:SetCollisionResponseToChannel(2, 0)
            comp:SetGenerateOverlapEvents(false)
        end)
    end
    -- A small box holds far less than a backpack (22 items did not fit).
    pcall(function()
        local inv = made:GetComponentByClass(StaticFindObject(INV_CLASS))
        inv.bAllowBeyondWeightLimit = true
        inv:SetMaxWeightLimit(100000)
    end)
    -- Fabricators take materials from inventories near them: with the puppet
    -- standing by, one player's crafting used up the other's backpack (player
    -- reports 29/11). Off, the game's nearby count leaves the box out (bench:
    -- 131 iron near the fabricator with it, 93 without, 38 in the box).
    pcall(function() made:GetComponentByClass(StaticFindObject(INV_CLASS)):SetAllowNearbyQueries(false) end)
    if m.boxPath then boxOwner[m.boxPath] = nil end
    m.boxPath = pathOf(made)
    boxOwner[m.boxPath] = id
    m.fp, m.counts, m.states, m.setRaw, m.nameSet = nil, nil, nil, nil, nil
    -- Nothing received from that player yet: the box can be opened all the
    -- same, so it gets what it holds now (nothing) as its baseline. Without
    -- one, what the local player put in before the first pinv was never sent
    -- to the owner and the first setBox took it out again: gone in every game.
    if not m.last then
        pcall(function()
            local inv = made:GetComponentByClass(StaticFindObject(INV_CLASS))
            local c, fp = boxes.counts(inv), fingerprint(inv)
            m.counts, m.states, m.fp = c, {}, fp
        end)
    end
    m.lastAttach = now()
    pcall(applyName, id)
    log.debug("buddy's backpack: crate %s on player %d's puppet, never taken apart: %s", m.boxPath, id, tostring(whole))
    return true
end

-- name -> { "hex/flags/map", ... } for the slots that carry state, in slot order
-- (map: boxes.mapEncode, the fuel of a petrol backpack).
local function slotStates(inv)
    local out = {}
    inv.Items:ForEach(function(_, v)
        pcall(function()
            local s = v:get()
            local arr = s.Data.ItemData
            local len = arr:GetArrayNum()
            local okM, map = pcall(boxes.mapEncode, s.Data)
            map = okM and map or ""
            -- The whole backpack goes in one message line.
            if (len == 0 and map == "") or len + #map / 2 > MAX_STATE_BYTES then return end
            local hex = {}
            arr:ForEach(function(_, b) hex[#hex + 1] = string.format("%02x", b:get()) end)
            local name = s.AssetName:ToString()
            out[name] = out[name] or {}
            table.insert(out[name], table.concat(hex) .. "/" .. tostring(s.Data.Flags) .. "/" .. map)
        end)
    end)
    return out
end

local function encodeStates(st)
    local parts = {}
    for name, list in pairs(st) do parts[#parts + 1] = name .. ":" .. table.concat(list, ",") end
    table.sort(parts)
    return table.concat(parts, ";")
end

local function decodeStates(s)
    local out = {}
    for name, list in (s or ""):gmatch("([^;:]+):([^;]*)") do
        out[name] = {}
        for e in list:gmatch("[^,]+") do table.insert(out[name], e) end
    end
    return out
end

-- Writes the listed states into the slots of each item in order. only: a set of slot
-- indexes to write (the slots AddItems just made), or nil for all.
local function writeStates(inv, st, only)
    local used, n = {}, 0
    inv.Items:ForEach(function(k, v)
        pcall(function()
            if only and not only[k:get()] then return end
            local s = v:get()
            local name = s.AssetName:ToString()
            local list = st[name]
            if not list then return end
            local arr = s.Data.ItemData
            local j = (used[name] or 0) + 1
            local hex, flags, map = (list[j] or ""):match("^(%x*)/(%-?%d+)/?(.*)$")
            if not hex then return end
            used[name] = j
            local i = 0
            for h in hex:gmatch("%x%x") do
                i = i + 1
                arr[i] = tonumber(h, 16)
            end
            if tonumber(flags) then s.Data.Flags = tonumber(flags) end
            if map ~= "" then pcall(boxes.mapWrite, s.Data, map) end
            n = n + 1
        end)
    end)
    return n
end

-- AddItems gives a new slot a blank state a moment later (a petrol backpack's empty
-- Comp0), over what was written at once: the fuel was lost (bench 2026-11-25). The
-- state is written again after LATE_WRITE.
local LATE_WRITE = 1
local lateWrites = {}       -- { inv = function, states, only, at, slot (a box's owner) }

local function slotKeys(inv)
    local set = {}
    inv.Items:ForEach(function(k) set[k:get()] = true end)
    return set
end

local function runLateWrites()
    for i = #lateWrites, 1, -1 do
        local w = lateWrites[i]
        if now() >= w.at then
            table.remove(lateWrites, i)
            local inv = w.inv()
            if inv and inv:IsValid() then
                local okW, n = pcall(writeStates, inv, w.states, w.only)
                local say = okW and log.debug or log.error
                say("buddy's backpack: state written again in %d slots%s", okW and n or 0, okW and "" or (": " .. tostring(n)))
            end
        end
    end
end

-- For compbag.lua. inv: a function that finds the inventory when it is time.
M.fingerprint, M.slotStates, M.writeStates, M.slotKeys = fingerprint, slotStates, writeStates, slotKeys
M.encodeStates, M.decodeStates = encodeStates, decodeStates
function M.writeLater(states, inv)
    if next(states) then lateWrites[#lateWrites + 1] = { inv = inv, states = states, at = now() + LATE_WRITE } end
end

-- Entries in now that are not in before (both lists per name): what was put in.
local function addedStates(before, now_)
    local out = {}
    for name, list in pairs(now_) do
        local left = {}
        for _, e in ipairs(before[name] or {}) do left[e] = (left[e] or 0) + 1 end
        for _, e in ipairs(list) do
            if (left[e] or 0) > 0 then left[e] = left[e] - 1
            else out[name] = out[name] or {} table.insert(out[name], e) end
        end
    end
    return out
end

-- Sets player id's box to that player's backpack. Without a box nothing
-- happens: the contents wait in mirror[id].last until the box is made.
local function setBox(id, target, states, raw)
    local m = mirrorOf(id)
    local a, inv = box(id)
    if not (a and inv and inv:IsValid()) then return end
    local d, any = boxes.diff(boxes.counts(inv), target)
    if any then
        local short = boxes.apply(inv, d)
        if short > 0 then log("buddy's backpack: %d did not fit in player %d's crate", short, id) end
    end
    if states then
        pcall(writeStates, inv, states, nil)
        lateWrites[#lateWrites + 1] = { inv = function() local _, i = box(id) return i end, states = states,
            at = now() + LATE_WRITE, slot = id }
    end
    m.counts, m.fp, m.setRaw = boxes.counts(inv), fingerprint(inv), raw
    local okS, st = pcall(slotStates, inv)
    m.states = okS and st or {}
end

-- Checked again now and then: a change of state alone (charge, fuel) does not
-- show in the fingerprint. Sent again unchanged only now and then: a box
-- that has nothing yet asks for it (pinvq), so the blind resend is only a
-- safety net. With one other player it stays at 10 s as before; with more,
-- every backpack every 10 s to everyone was traffic for nothing.
local RESEND_EVERY = 10
local RESEND_BLIND_MANY = 60
local lastOwnSent, lastOwnCheck = -100, -100

-- to: one player (the answer to its pinvq), or nil for everyone.
local function sendOwn(inv, to)
    own.counts = boxes.counts(inv)
    local okS, st = pcall(slotStates, inv)
    local c, s = boxes.encode(own.counts), okS and encodeStates(st) or ""
    if to then
        net.sendTo(to, "pinv", c, s)
        return
    end
    local blind = (M.peers and M.peers.count() > 1) and RESEND_BLIND_MANY or RESEND_EVERY
    local fp = fingerprint(inv)
    if fp == own.fp and c == own.sentCounts and s == own.sentStates and now() - lastOwnSent < blind then return end
    own.fp, own.sentCounts, own.sentStates, lastOwnSent = fp, c, s, now()
    net.send("pinv", c, s)
end

local function pollOwn()
    local inv = backpack()
    if not inv then return end
    if fingerprint(inv) == own.fp and now() - lastOwnCheck < RESEND_EVERY then return end
    lastOwnCheck = now()
    sendOwn(inv, nil)
end

-- force: compare the counts even when the fingerprint (total:slots) is the
-- same. Taking one item and putting another in within one poll keeps it: the
-- swap was never sent, and the owner's next pinv set the box back (the taken
-- item doubled, the one put in gone). Forced before every setBox from a pinv
-- and every RESEND_EVERY in the tick.
local function pollBox(id, force)
    local m = mirror[id]
    local a, inv = box(id)
    if not (m and a and inv and inv:IsValid()) or not m.counts then return end
    local fp = fingerprint(inv)
    if fp == m.fp and not force then return end
    local c = boxes.counts(inv)
    local d, any = boxes.diff(m.counts, c)
    if fp == m.fp and not any then return end
    local okS, st = pcall(slotStates, inv)
    st = okS and st or {}
    local added = encodeStates(addedStates(m.states or {}, st))
    m.counts, m.fp, m.states = c, fp, st
    -- The box is no longer what it was set from: the owner's next pinv must be
    -- applied even when it is the same payload again (the owner had no room
    -- for the item, or no longer had what was taken: its answer is what puts
    -- the box right).
    m.setRaw = nil
    if any then
        -- Only to the owner of this box; its slot goes along so that a line
        -- that reached someone else is not applied to that player's backpack.
        net.sendTo(id, "pinvd", boxes.encode(d), added, id)
        if log.debugOn then log.debug("buddy's backpack: I changed player %d's: %s%s", id, boxes.encode(d), added ~= "" and (", state " .. added) or "") end
    end
end

-- The name on the box of one player (slot), or without a slot on all of them
-- in place of the players' names.
function M.setName(text, slot)
    if slot then
        mirrorOf(slot).name = text
        pcall(applyName, slot)
        return
    end
    nameForAll = text
    for id in pairs(mirror) do pcall(applyName, id) end
end

-- A puppet's box (any player's) is not a world container (boxes.lua leaves it alone).
function M.isPuppetBox(actor)
    if next(boxOwner) == nil then return false end
    return boxOwner[pathOf(actor)] ~= nil
end

-- A player has gone: its box goes with it (left in the world, the others could
-- empty a backpack its owner still has), and the next player in that slot must
-- not inherit the baseline or the contents.
local function playerLeft(id)
    local a, inv = box(id)
    if a then
        -- Emptied first, in case the game lets a destroyed box spill what it
        -- holds: loose copies of that backpack next to the local player would
        -- be sent to everyone as drops.
        pcall(function() inv:ClearItems(true) end)
        pcall(function() a:K2_DestroyActor() end)
        log.debug("buddy's backpack: player %d is gone, crate removed", id)
    end
    local m = mirror[id]
    if m and m.boxPath then boxOwner[m.boxPath] = nil end
    mirror[id] = nil
    for i = #lateWrites, 1, -1 do
        if lateWrites[i].slot == id then table.remove(lateWrites, i) end
    end
end

local leaveHooked = false

-- puppetFunction (one puppet, whichever) is no longer used: every player's
-- puppet comes from M.peers, set by main.lua before this.
function M.init(netModule, logFn, localPCFn, nowFn, boxesModule, consoleFn, puppetFunction)
    net, log, localPC, now, boxes, console = netModule, log.of(logFn), localPCFn, nowFn, boxesModule, consoleFn
    if not leaveHooked and M.peers then
        leaveHooked = true
        M.peers.onLeave(function(id) playerLeft(id) end)
    end
end

local wornSeen = {}         -- worn item actor address -> time to check it, or true when done

function M.reset()
    wornSeen = {}
    -- The boxes went with the world.
    mirror, boxOwner, own, lastPoll = {}, {}, { counts = {} }, -100
    lastOwnSent, lastOwnCheck = -100, -100
    lateWrites = {}
end

-- A petrol backpack given by the other player carries its fuel in the slot data
-- (Comp0 in ItemDataMap, 106 = 106 on the bench), yet put on, its module started at 0;
-- an own backpack kept its fuel (user 2026-11-25). A worn item's module that starts
-- empty is filled once from its slot data, a second after it appears.
local WORN_DELAY = 1
-- The amounts in a slot's map: inv.lua reads them for the guest's file too.
local function amountsIn(hex) return require("inv").amountsIn(hex) end

local function slotAmounts(daName)
    local pc = localPC()
    for _, owner in ipairs({ pc.Pawn, pc }) do
        for _, e in ipairs(owner:K2_GetComponentsByClass(StaticFindObject("/Script/Voyage.VoyageBaseInventoryComponent")) or {}) do
            local inv = e
            pcall(function() inv = e:get() end)
            local found
            inv.Items:ForEach(function(_, v)
                if found then return end
                local sl = v:get()
                if sl.AssetName:ToString():find(daName, 1, true) then
                    local okM, map = pcall(boxes.mapEncode, sl.Data)
                    if okM and map ~= "" then found = amountsIn(map) end
                end
            end)
            if found and next(found) then return found end
        end
    end
end

local function fillWorn()
    local pawn = localPC().Pawn
    if not (pawn and pawn:IsValid()) then return end
    local attached = {}
    pawn:GetAttachedActors(attached, true, true)
    local cls = StaticFindObject(MODULE_CLASS)
    for _, e in ipairs(attached) do
        local a = e
        pcall(function() a = e:get() end)
        local addr = a:IsValid() and a:GetAddress()
        local daName = addr and a:GetFName():ToString():match("(DA_[%w_]+)")
        if daName and wornSeen[addr] ~= true then
            if not wornSeen[addr] then
                wornSeen[addr] = now() + WORN_DELAY
            elseif now() >= wornSeen[addr] then
                wornSeen[addr] = true
                local m = a:GetComponentByClass(cls)
                local want = m and m:IsValid() and slotAmounts(daName)
                for t, amount in pairs(want or {}) do
                    local cur = m:GetResourceAmount(t)
                    -- Only an empty module: slot data that lags behind a worn item's use
                    -- must not top it up.
                    if cur < 0.5 and amount > 0.5 then
                        m:ForceAddResource(t, amount - cur)
                        log.debug("equipment %s: module had %.1f of resource %d, filled to %.1f from slot data", daName, cur, t, m:GetResourceAmount(t))
                    end
                end
            end
        end
    end
end

function M.tick()
    if now() - lastPoll < POLL_EVERY then return end
    lastPoll = now()
    runLateWrites()
    local okF, errF = pcall(fillWorn)
    if not okF and not M.fillErrLogged then M.fillErrLogged = true log("equipment filling: %s", tostring(errF)) end
    pollOwn()
    if not M.peers then return end
    -- Every player whose puppet stands in the world, in slot order. One
    -- player's error must not keep the others' boxes from being looked at.
    local summoned = false
    M.peers.each(function(id, puppet)
        local ok, err = pcall(function()
            local m = mirrorOf(id)
            local a = box(id)
            if not a then
                if summoned then return end
                summoned = makeBox(id, puppet)
                -- What that player sent before its box existed (or before it was lost).
                if box(id) and m.last then setBox(id, m.last.counts, m.last.states, m.last.raw) end
                return
            end
            -- Neither may keep the box from being read.
            pcall(keepOnPuppet, id, a, puppet)
            pcall(applyName, id)
            local due = now() - (m.lastCounted or -100) >= RESEND_EVERY
            if due then m.lastCounted = now() end
            pollBox(id, due)
            -- A box with nothing received for it yet (this game or that player
            -- loaded later than the other sent): its owner is asked.
            if not m.last and now() - m.lastAsked >= SUMMON_AGAIN then
                m.lastAsked = now()
                net.sendTo(id, "pinvq")
            end
        end)
        if not ok then
            local m = mirrorOf(id)
            if not m.errLogged then m.errLogged = true log("buddy's backpack: player %d: %s", id, tostring(err)) end
        end
    end)
end

-- What of d did not happen in an inventory that held `before` and now holds
-- `after`: per item the part that was not taken out (negative) or found no
-- room (positive). An item put in may leave the backpack at once (the game
-- puts equipment on), so a count that did not rise alone does not mean it was
-- refused: a put-in rest counts only where AddItems said so too (gave: per
-- item what it returned; no number is no word, and nothing goes back), the
-- smaller of the two.
local function notDone(d, before, after, gave)
    local out, any = {}, false
    for p, n in pairs(d) do
        local moved = (after[p] or 0) - (before[p] or 0)
        local rest = 0
        if n < 0 then
            rest = math.max(n, math.min(0, n - moved))
        elseif n > 0 and type(gave[p]) == "number" then
            rest = math.max(0, math.min(n, n - gave[p], n - moved))
        end
        if rest ~= 0 then out[p] = rest any = true end
    end
    return out, any
end

-- For me? The slot the sender meant is the last field (pinvd, pinvr).
local function meant(slot)
    slot = tonumber(slot)
    return slot == nil or net.me == nil or slot == net.me
end

function M.handle(msg)
    if msg[1] == "pinv" then
        -- The backpack of the player who sent it, into that player's box.
        local id = msg.from
        -- Not from someone who has left: its late line would stay for the next
        -- player in that slot.
        if not (id and M.peers and M.peers.find(id)) then return true end
        local m = mirrorOf(id)
        -- What the local player just moved in that box is sent first: set over
        -- it, the box was put back and the change never reached the owner (the
        -- taker kept the item and so did the owner).
        local okP, errP = pcall(pollBox, id, true)
        if not okP then log.error("buddy's backpack: player %d: %s", id, tostring(errP)) end
        local raw = (msg[3] or "") .. "|" .. (msg[4] or "")
        m.last = { counts = boxes.decode(msg[3]), states = msg[4] and decodeStates(msg[4]) or nil, raw = raw }
        -- The same contents again (the blind resend) for a box nobody touched:
        -- nothing to count, compare and write.
        local a, inv = box(id)
        if a and inv and inv:IsValid() and m.counts and m.setRaw == raw then
            local okF, fp = pcall(fingerprint, inv)
            if okF and fp == m.fp then return true end
        end
        setBox(id, m.last.counts, m.last.states, raw)
        return true
    elseif msg[1] == "pinvq" then
        -- Someone made its box of me and has nothing in it: only that player is answered.
        local inv = msg.from and backpack()
        if inv then pcall(sendOwn, inv, msg.from) end
        return true
    elseif msg[1] == "pinvd" then
        -- What another player moved in its box of MY backpack. Sent to its owner
        -- only; anything that says another slot is not for this backpack.
        if not msg.from or not meant(msg[5]) then return true end
        local d = boxes.decode(msg[3])
        local inv = backpack()
        local before, after, short, written, gave = {}, {}, 0, 0, {}
        if inv then
            local okC, c = pcall(boxes.counts, inv)
            local okB, keys = pcall(slotKeys, inv)
            -- Removals as a whole; each put-in item on its own, keeping what
            -- AddItems itself returned (boxes.apply makes a nil 0 added).
            local takes = {}
            for p, n in pairs(d) do
                if n < 0 then
                    takes[p] = n
                elseif n > 0 then
                    local item = boxes.loadItem(p)
                    if not item then
                        short = short + n
                        log.warn("crates: cannot find item %s", p)
                    else
                        local added = inv:AddItems({ [item] = n }, true, true, 0)
                        gave[p] = added
                        if (tonumber(added) or 0) < n then short = short + n - (tonumber(added) or 0) end
                    end
                end
            end
            short = short + boxes.apply(inv, takes)
            if msg[4] and msg[4] ~= "" and okB then
                local okA, keysAfter = pcall(slotKeys, inv)
                local fresh = {}
                for k in pairs(okA and keysAfter or {}) do if not keys[k] then fresh[k] = true end end
                local st = decodeStates(msg[4])
                local okW, n = pcall(writeStates, inv, st, fresh)
                written = okW and n or 0
                lateWrites[#lateWrites + 1] = { inv = backpack, states = st, only = fresh, at = now() + LATE_WRITE }
            end
            local okD, c2 = pcall(boxes.counts, inv)
            -- Counts that could not be read say nothing: no undo is asked for then.
            if okC and okD then before, after = c, c2 else before, after = nil, nil end
        end
        -- Something that did not go is worth reading in every log; the change itself is detail.
        local say = short > 0 and log.warn or log.debug
        say("buddy's backpack: player %d changed mine: %s%s, %d states", msg.from, msg[3] or "", short > 0 and (" (" .. short .. " did not work)") or "", written)
        -- With several players two can take the same item before the box of
        -- either shows it gone, or the owner used it meanwhile. The owner's
        -- backpack decides: what could not be taken out here is sent back and
        -- the sender takes it out of its own backpack again (it had an item this
        -- player never lost). Put-in items that found no room go back too (its
        -- own game took them out of its backpack): without that the next pinv
        -- set the sender's box to this backpack and they were gone everywhere.
        -- Nothing goes to a player who has left (a late line), nor without a
        -- backpack here.
        if before then
            local rest, any = notDone(d, before, after, gave)
            if any and M.peers and not M.peers.find(msg.from) then
                log("buddy's backpack: player %d has left, gets nothing back: %s", msg.from, boxes.encode(rest))
            elseif any then
                net.sendTo(msg.from, "pinvr", boxes.encode(rest), msg.from)
                log.error("buddy's backpack: failed on my side, player %d may take it back: %s", msg.from, boxes.encode(rest))
            end
        end
        -- Send the result even if nothing changed, so the other box is corrected.
        own.fp = nil
        return true
    elseif msg[1] == "pinvr" then
        -- The owner of a box no longer had what this player took out of it
        -- (someone else was first): those items are taken out here again.
        -- What this player put in and found no room there (positive) is put
        -- back here; its state (charge, fuel) does not come back. A full
        -- backpack here is only logged.
        if not msg.from or not meant(msg[4]) then return true end
        local inv = backpack()
        if inv then
            local undo, back = {}, {}
            for p, n in pairs(boxes.decode(msg[3])) do
                if n < 0 then undo[p] = n elseif n > 0 then back[p] = n end
            end
            if next(undo) then
                local short = boxes.apply(inv, undo)
                log.error("buddy's backpack: player %d could not accept my change, undone on my side: %s%s", msg.from,
                    boxes.encode(undo), short > 0 and (" (" .. short .. " did not work)") or "")
            end
            if next(back) then
                local short = boxes.apply(inv, back)
                log("buddy's backpack: player %d had no room, back on my side: %s%s", msg.from,
                    boxes.encode(back), short > 0 and (" (" .. short .. " did not work)") or "")
            end
        else
            log("buddy's backpack: no backpack here, player %d's answer is lost: %s", msg.from, msg[3] or "")
        end
        return true
    end
    return false
end

return M
