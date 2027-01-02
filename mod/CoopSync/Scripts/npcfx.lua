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
--  * the variables of its anim blueprint ("a"): the laser shark's cannon came
--    out and turned at the target in the leader's game only (user 2026-12-17:
--    a guest saw the shark, never its gun nor that it shot). Its blueprint
--    (AnimBP_NPC_Shark_Laser_C, read live) moves the gun by its own
--    AttackingRanged, HasTarget, TargetLocation, LookAtRotation and
--    LaserAnimationBlendAlpha, worked out from the AI and its target, which a
--    copy has off. Every plain variable of the creature's anim blueprint
--    (bool, number, vector, rotator; read off the class, not named here) goes
--    while it fights and a little after; the copy writes them over its own
--    right after each update of its blueprint (the puppets' way, anim.lua).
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
-- Anim variables: all of them again this often while sent (a lost line), and a
-- copy that heard none this long goes back to its own blueprint.
M.ANIM = { FULL_EVERY = 2, STALE = 3 }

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

-- Anim variables -------------------------------------------------------------
-- The plain variables of an anim blueprint class, from the class itself: its
-- chain up to AnimInstance, without the graph's nodes and the blueprint's own
-- machinery. Kind by the property's own type, never by reading its value:
-- b bool, n number, v vector, r rotator; anything else is not touched. The
-- first version read every variable's value to see its kind, and the game
-- crashed in the mod's tick right after three rolling robots came near
-- (user 2026-12-18, 00:23:48, access violation inside UE4SS): a value of a
-- type UE4SS does not handle can take the game down where no pcall helps.
local animFields = {}   -- class address -> { { name, kind } }
local SKIP = { "^AnimGraphNode", "^__", "^UberGraphFrame$", "^AnimBlueprintExtension" }
local function skipped(n)
    for _, p in ipairs(SKIP) do if n:find(p) then return true end end
    return false
end
-- Structs (a target's place, a look-at rotation) are left out for now: which
-- struct a StructProperty holds needs GetStruct on the property, a call that
-- was part of a probe that crashed the game (2026-12-09). They are named in
-- the log once per class, until a solo test shows the call is safe.
local KIND = { BoolProperty = "b", FloatProperty = "n", DoubleProperty = "n", IntProperty = "n", ByteProperty = "n" }
local function typeOf(prop)
    local okT, t = pcall(function() return prop:GetClass():GetFName():ToString() end)
    return okT and t or nil
end
function M.fieldsOf(ai)
    local cls = ai:GetClass()
    local addr = cls:GetAddress()
    local f = animFields[addr]
    if f then return f end
    f = {}
    local structs = {}
    local c = cls
    while c and c:IsValid() do
        if c:GetFName():ToString() == "AnimInstance" then break end
        c:ForEachProperty(function(prop)
            local n = prop:GetFName():ToString()
            if skipped(n) then return end
            local t = typeOf(prop)
            if t and KIND[t] then f[#f + 1] = { n, KIND[t] }
            elseif t == "StructProperty" then structs[#structs + 1] = n end
        end)
        c = c:GetSuperStruct()
    end
    animFields[addr] = f
    local names = {}
    for _, e in ipairs(f) do names[#names + 1] = e[1] end
    log.debug("npcfx: anim variables of %s: %s; structs not mirrored: %s", cls:GetFName():ToString(),
        table.concat(names, ", "), #structs > 0 and table.concat(structs, ", ") or "-")
    return f
end
local function g(v) return string.format("%.4g", v) end
-- "name=value" per variable: numbers to 4 digits, vectors and rotators as three.
function M.animRead(ai)
    local out = {}
    for _, e in ipairs(M.fieldsOf(ai)) do
        local n, k = e[1], e[2]
        local ok, v = pcall(function() return ai[n] end)
        if ok and v ~= nil then
            local s
            if k == "b" then s = v and "1" or "0"
            elseif k == "n" then s = g(v)
            elseif k == "v" then s = g(v.X) .. "," .. g(v.Y) .. "," .. g(v.Z)
            else s = g(v.Pitch) .. "," .. g(v.Yaw) .. "," .. g(v.Roll) end
            out[n] = k .. s
        end
    end
    return out
end
function M.animValue(s)
    local k, rest = s:sub(1, 1), s:sub(2)
    if k == "b" then return rest == "1" end
    if k == "n" then return tonumber(rest) end
    local a, b, c = rest:match("^([^,]+),([^,]+),([^,]+)$")
    a, b, c = tonumber(a), tonumber(b), tonumber(c)
    if not (a and b and c) then return nil end
    if k == "v" then return { X = a, Y = b, Z = c } end
    if k == "r" then return { Pitch = a, Yaw = b, Roll = c } end
end

local animSent = {}     -- leader: key -> { vals = { name -> text }, full = time }
local animUntil = {}    -- leader: key -> sent until (fighting, and WATCH_AFTER more)

local function sendAnim(key, a, t)
    -- The creature list is read every 2 s; one the game ended since is not touched.
    if not a:IsValid() then return end
    local okA, ai = pcall(function()
        local m = a.Mesh
        return m and m:IsValid() and m:GetAnimInstance() or nil
    end)
    if not (okA and ai and ai:IsValid()) then return end
    local vals = M.animRead(ai)
    local s = animSent[key]
    local full = not s or t - s.full >= M.ANIM.FULL_EVERY
    local parts = {}
    for n, v in pairs(vals) do
        if full or s.vals[n] ~= v then parts[#parts + 1] = n .. "=" .. v end
    end
    if full then s = { vals = {}, full = t } animSent[key] = s end
    if #parts == 0 then return end
    table.sort(parts)
    for n, v in pairs(vals) do s.vals[n] = v end
    net.send("npcfx", key, "a", table.concat(parts, ";"))
end

-- Copies: anim instance address -> { key, vals = { name -> value }, at }; the
-- hook writes the values after the blueprint's own update.
M.animOver = {}
local animHooked = {}   -- function path -> true once tried
local function writeAnim(ctx)
    local x = ctx:get()
    local o = M.animOver[x:GetAddress()]
    if not o then return end
    for k, v in pairs(o.vals) do x[k] = v end
end
local function onAnimUpdate(ctx)
    if not next(M.animOver) then return end
    pcall(writeAnim, ctx)
end
-- The class's own update and each parent's that has one, up to AnimInstance:
-- not every class has one.
local function hookAnim(ai)
    local c = ai:GetClass()
    while c and c:IsValid() do
        if c:GetFName():ToString() == "AnimInstance" then break end
        local fn = c:GetFullName():match("%S+%s+(%S+)") .. ":BlueprintUpdateAnimation"
        if not animHooked[fn] then
            animHooked[fn] = true
            if not fn:find("^/Script/") then
                local f = StaticFindObject(fn)
                local ok = f and f:IsValid() and pcall(RegisterHook, fn, onAnimUpdate, onAnimUpdate)
                log.debug("npcfx: anim hook on %s: %s", fn:match("[^/]+$") or fn, ok and "on" or "none")
            end
        end
        c = c:GetSuperStruct()
    end
end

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
    for key in pairs(engaged) do animUntil[key] = now() + WATCH_AFTER end
    for key, untilT in pairs(animUntil) do
        local a = npcs[key]
        if now() > untilT or not a then
            animUntil[key], animSent[key] = nil, nil
        else
            local okA, errA = pcall(sendAnim, key, a, now())
            if not okA and not logged["anim " .. key] then
                logged["anim " .. key] = true
                log.debug("npcfx: %s anim variables: %s", key, tostring(errA))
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
        local name = msg[6]:match("[^.]+$") or msg[6]
        if not logged["copy " .. name] then
            logged["copy " .. name] = true
            log.debug("npcfx: %s's copy shows %s on %s: %s", key, name, parent and msg[7] or "the world", c and c:IsValid() and "ok" or "not made")
        end
    elseif what == "x" then
        endShown(key .. "#" .. msg[5])
    elseif what == "a" then
        local ai = a.Mesh:GetAnimInstance()
        if not (ai and ai:IsValid()) then return end
        local addr = ai:GetAddress()
        local o = M.animOver[addr]
        if not (o and o.key == key) then
            o = { key = key, vals = {} }
            M.animOver[addr] = o
            hookAnim(ai)
            log.debug("npcfx: %s's copy follows the leader's anim variables", key)
        end
        o.at = now()
        for n, v in (msg[5] or ""):gmatch("([^=;]+)=([^;]+)") do
            local x = M.animValue(v)
            if x ~= nil then o.vals[n] = x end
        end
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
    for addr, o in pairs(M.animOver) do
        if t - (o.at or -100) > M.ANIM.STALE then
            M.animOver[addr] = nil
            log.debug("npcfx: %s's copy back to its own anim variables", o.key)
        end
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
    animSent, animUntil, M.animOver, animFields = {}, {}, {}, {}
    mark, watchUntil, nextId, engagedAt = nil, -100, 0, -100
end

-- isLeaderFn: whether this game runs the creatures (npc.boss() is this slot).
function M.init(netModule, nowFn, isLeaderFn)
    net, now, isLeader = netModule, nowFn, isLeaderFn
end

return M
