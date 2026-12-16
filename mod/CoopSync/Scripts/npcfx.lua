-- A creature's ranged attack, seen by everyone (user 2026-12-14): the laser
-- shark shot at a guest, only the host saw the beam. A creature's AI runs in
-- the leader's game (npc.lua), the others' copies have it off, so the beam was
-- drawn in that one game only. (Its hits go to the player since npc.puppetShot.)
--
-- Every creature, not one kind (user 2026-12-14: "for all enemies, data
-- driven"): what makes one count as attacking, and which effects are
-- mirrored, is the CFG table below, not code per creature. The leader looks
-- at the creatures that have a target (their controller's CurrentTarget,
-- every ENGAGED_EVERY s), and of those reads the attack flags every
-- POLL_EVERY s; others cost nothing (50 creatures, 4 flags at 10 Hz would be
-- 2000 property reads a second). It sends their effects (npcfx, to everyone):
--  * the creature's own Niagara components, by component name, whenever one
--    is switched on or off ("c"): the copy has the same components and
--    switches its own;
--  * Niagara systems spawned while it attacks (any CFG.ATTACK_FLAGS) whose
--    owner is the creature ("s"): asset, the
--    component they hang on, socket and relative pose; the copies spawn the
--    same there. Each gets a number; when it ends at the leader, "x" ends it
--    at the copies.
-- New components are heard of through the DLL (native.watchNew), only while
-- a ranged creature attacks. Which effect draws the beam the header does not
-- say: with debug on every one found is logged with its asset.
local M = {}

local log = require("log")
local native = require("native")
-- Used for the beam's direction. It was read as a global that does not exist:
-- "attempt to index a nil value (global 'UEHelpers')" (report 20261214).
-- Asked for when first needed: the module is UE4SS's and not there offline.
local UEHelpers = setmetatable({}, { __index = function(_, k) return require("UEHelpers")[k] end })

local NIAGARA_CLASS = "/Script/Niagara.NiagaraComponent"
local LIB = "/Script/Niagara.Default__NiagaraFunctionLibrary"
-- Header-declared bools of the creature classes (AVoyageNPCSimpleBaseCharacter):
-- any one true is an attack. A class without one reads nil and is skipped.
M.CFG = {
    ATTACK_FLAGS = { "AttackingRanged", "WeaponAbilityActive", "AttackingMelee", "SpecialAttackChargeActive" },
}
local POLL_EVERY = 0.1
local ENGAGED_EVERY = 0.5
-- After the last attack, new components are still looked at this long (an
-- effect spawned as the attack ends), then the watch is dropped.
local WATCH_AFTER = 3
-- A copy's spawned effect the leader never ended (a lost "x") goes after this.
local MAX_LIFE = 30

local net, now, isLeader
local lastPoll = -100
local engaged = {}      -- key -> true while the creature has a target
local engagedAt = -100
local own = {}          -- key -> { addr, comps = { { c, name, on } } }
local mark, watchUntil = nil, -100
local sent = {}         -- id -> { h, key } of spawned effects sent, kept by DLL handle
local nextId = 0
local shown = {}        -- copies: "key#id" -> { h, at }
local logged = {}

local function pathOf(o) return o:GetFullName():match("%S+%s+(%S+)") end
local function f1(v) return string.format("%.1f", v or 0) end
local function nums(s)
    local t = {}
    for n in (s or ""):gmatch("[^,]+") do t[#t + 1] = tonumber(n) or 0 end
    return t
end

-- e with a DLL handle of c, or c itself where the DLL could not keep it.
local function kept(c, e)
    e.h = native.keep(c)
    if not e.h then e.c = c end
    return e
end

local function niagaraClass()
    local c = StaticFindObject(NIAGARA_CLASS)
    return c and c:IsValid() and c or nil
end

local function hasTarget(a)
    local c = a.Controller
    if not (c and c:IsValid()) then return false end
    local t = c.CurrentTarget
    return t ~= nil and t:IsValid()
end

local function attacking(a)
    for _, f in ipairs(M.CFG.ATTACK_FLAGS) do
        local ok, v = pcall(function() return a[f] end)
        if ok and v == true then return true end
    end
    return false
end

local function ownComps(key, a)
    local addr = a:GetAddress()
    local o = own[key]
    if o and o.addr == addr then return o end
    o = { addr = addr, comps = {} }
    own[key] = o
    pcall(function()
        for _, e in ipairs(a:K2_GetComponentsByClass(niagaraClass()) or {}) do
            local c = e.get and e:get() or e
            local on = c:IsActive()
            o.comps[#o.comps + 1] = kept(c, {
                name = c:GetFName():ToString(), on = on })
        end
    end)
    return o
end

local function compOf(e) return e.h and native.get(e.h) or e.c end

local function send(...) net.send("npcfx", ...) end

-- Leader -------------------------------------------------------------------

local function sendSpawn(key, a, c)
    local sys = c:GetAsset()
    if not (sys and sys:IsValid()) then return end
    local parent = c:GetAttachParent()
    local onA = parent and parent:IsValid() and parent:GetOwner():GetAddress() == a:GetAddress()
    local l, r = c.RelativeLocation, c.RelativeRotation
    if not onA then
        -- Spawned in the world: its pose relative to the creature.
        local kml = UEHelpers.GetKismetMathLibrary()
        local t = a:GetTransform()
        l = kml:InverseTransformLocation(t, c:K2_GetComponentLocation())
        r = kml:InverseTransformRotation(t, c:K2_GetComponentRotation())
    end
    nextId = nextId + 1
    sent[nextId] = kept(c, { key = key })
    send(key, "s", tostring(nextId), pathOf(sys), onA and parent:GetFName():ToString() or "-",
        onA and c:GetAttachSocketName():ToString() or "None",
        table.concat({ f1(l.X), f1(l.Y), f1(l.Z) }, ","), table.concat({ f1(r.Pitch), f1(r.Yaw), f1(r.Roll) }, ","))
    local name = sys:GetFName():ToString()
    if not logged[name] then
        logged[name] = true
        log.debug("npcfx: %s spawned %s on %s", key, name, onA and parent:GetFName():ToString() or "the world")
    end
end

local function pollLeader(npcs)
    local any = false
    local byAddr = {}
    if now() - engagedAt >= ENGAGED_EVERY then
        engagedAt = now()
        local was = engaged
        engaged = {}
        for key, a in pairs(npcs) do
            local ok, yes = pcall(function() return a:IsValid() and hasTarget(a) end)
            if ok and yes then engaged[key] = true end
        end
        -- One that let go: its own effects are told off once.
        for key in pairs(was) do
            if not engaged[key] and own[key] then
                for _, e in ipairs(own[key].comps) do
                    if e.on then e.on = false send(key, "c", e.name, "0") end
                end
            end
        end
    end
    for key in pairs(engaged) do
        local a = npcs[key]
        pcall(function()
            if not (a and a:IsValid()) then return end
            byAddr[a:GetAddress()] = { key = key, a = a }
            if attacking(a) then any = true end
            for _, e in ipairs(ownComps(key, a).comps) do
                local c = compOf(e)
                local on = c and c:IsValid() and c:IsActive() or false
                if on ~= e.on then
                    e.on = on
                    send(key, "c", e.name, on and "1" or "0")
                    if not logged[key .. e.name] then
                        logged[key .. e.name] = true
                        local sys = c and c:IsValid() and c:GetAsset()
                        log.debug("npcfx: %s's own %s (%s) %s", key, e.name,
                            sys and sys:IsValid() and sys:GetFName():ToString() or "?", on and "on" or "off")
                    end
                end
            end
        end)
    end
    if any then watchUntil = now() + WATCH_AFTER end
    if now() < watchUntil then
        if not mark then mark = native.watchNew(niagaraClass()) end
        if mark then
            local list
            mark, list = native.newSince(mark, 12)
            for _, c in ipairs(list) do
                pcall(function()
                    if not c:IsValid() then return end
                    local o = c:GetOwner()
                    local n = o and o:IsValid() and byAddr[o:GetAddress()]
                    if n then sendSpawn(n.key, n.a, c) end
                end)
            end
        end
    else
        mark = nil
    end
    for id, e in pairs(sent) do
        local c = compOf(e)
        local alive = c and c:IsValid() and c:IsActive()
        if not alive then
            send(e.key, "x", tostring(id))
            if e.h then native.release(e.h) end
            sent[id] = nil
        end
    end
end

-- Copies -------------------------------------------------------------------

local function compNamed(a, name)
    for _, e in ipairs(a:K2_GetComponentsByClass(niagaraClass()) or {}) do
        -- The list holds wrapped values in the game (e:get()); the call on
        -- the wrapper failed at every copy (guest log 2026-12-14).
        local c = e.get and e:get() or e
        if c:IsValid() and c:GetFName():ToString() == name then return c end
    end
end

local function anyComp(a, name)
    if name == "-" then return nil end
    for _, e in ipairs(a:K2_GetComponentsByClass(StaticFindObject("/Script/Engine.SceneComponent")) or {}) do
        local c = e.get and e:get() or e
        if c:IsValid() and c:GetFName():ToString() == name then return c end
    end
end

local function endShown(k)
    local e = shown[k]
    shown[k] = nil
    if not e then return end
    local c = native.get(e.h) or e.c
    if e.h then native.release(e.h) end
    pcall(function() if c and c:IsValid() then c:K2_DestroyComponent(c:GetOwner()) end end)
end

local function onCopy(msg)
    local key, what = msg[3], msg[4]
    local a = require("npc").copyFor(key)
    if not (a and a:IsValid()) then return end
    if what == "c" then
        local c = compNamed(a, msg[5])
        if not c then return end
        if msg[6] == "1" then c:Activate(true) else c:Deactivate() end
    elseif what == "s" then
        local sys = require("assets").want(msg[6])
        if not (sys and sys:IsValid()) then return end
        local l, r = nums(msg[9]), nums(msg[10])
        if #l < 3 or #r < 3 then return end
        local lib = StaticFindObject(LIB)
        local parent = anyComp(a, msg[7])
        local c
        if parent then
            c = lib:SpawnSystemAttached(sys, parent, FName(msg[8]), { X = l[1], Y = l[2], Z = l[3] },
                { Pitch = r[1], Yaw = r[2], Roll = r[3] }, 0, true, true, 0, true)
        else
            local kml = UEHelpers.GetKismetMathLibrary()
            local t = a:GetTransform()
            local wl = kml:TransformLocation(t, { X = l[1], Y = l[2], Z = l[3] })
            local wr = kml:TransformRotation(t, { Pitch = r[1], Yaw = r[2], Roll = r[3] })
            c = lib:SpawnSystemAtLocation(a, sys, wl, wr, { X = 1, Y = 1, Z = 1 }, true, true, 0, true)
        end
        if c and c:IsValid() then
            local k = key .. "#" .. msg[5]
            endShown(k)
            shown[k] = kept(c, { at = now() })
        end
    elseif what == "x" then
        endShown(key .. "#" .. msg[5])
    end
end

-- -------------------------------------------------------------------------

function M.tick()
    local t = now()
    if t - lastPoll < POLL_EVERY then return end
    lastPoll = t
    local npc = require("npc")
    if isLeader() then
        pollLeader(npc.actors())
    end
    for k, e in pairs(shown) do
        if t - e.at > MAX_LIFE then endShown(k) end
    end
end

function M.handle(msg)
    if msg[1] ~= "npcfx" then return false end
    if isLeader() then return true end
    local ok, err = pcall(onCopy, msg)
    if not ok then log.debug("npcfx: %s", tostring(err)) end
    return true
end

function M.reset()
    for _, e in pairs(sent) do if e.h then native.release(e.h) end end
    for k in pairs(shown) do endShown(k) end
    engaged, own, sent, shown, logged = {}, {}, {}, {}, {}
    mark, watchUntil, nextId, engagedAt = nil, -100, 0, -100
end

-- isLeaderFn: whether this game runs the creatures (npc.boss() is this slot).
function M.init(netModule, nowFn, isLeaderFn)
    net, now, isLeader = netModule, nowFn, isLeaderFn
end

return M
