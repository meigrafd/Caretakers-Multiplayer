-- Repairs. A module (a broken solar panel on a quay) repaired in one game
-- stayed broken in the other (2026-11-16). Modules near the own player are
-- watched; when one's durability rises the new value is sent (rep) and the
-- other game repairs its module up to it with the game's own Repair.
-- Durability lost over time is left to each game.
--
-- Up to eight players: rep goes to everyone and only ever raises, so the
-- same repair arriving from any player, or twice, does no harm.
local M = {}

local MODULE_CLASS = "/Script/Voyage.VoyageModuleComponent"
local NEAR = 2000           -- cm: repairing is done standing next to a module
local SCAN_EVERY = 5
local POLL_EVERY = 0.5
local RISE = 0.5            -- durability units counted as a repair

local log = require("log")
local native = require("native")
local net, localPC, now, props, boxes
local near = {}             -- module component path -> last durability seen
local lastScan, lastPoll = -100, -100
-- module component path -> { v = durability set from another game, t = when }.
-- Honoured for a few seconds only: kept for ever, a later repair done here
-- that ended near the same value (typically full) was taken for the echo and
-- never sent, and the module stayed broken in the other games.
local echo = {}
local ECHO_SECONDS = 3

local function isEcho(path, d)
    local e = echo[path]
    if not e then return false end
    if now() - e.t > ECHO_SECONDS then echo[path] = nil return false end
    return math.abs(e.v - d) < RISE
end

local function pathOf(obj)
    return obj:GetFullName():match("%S+%s+(%S+)")
end

-- The scan (P26). It walked every module of the world (about 757) with
-- about 5.5 calls each in one call every SCAN_EVERY s, about 23 ms in one
-- tick. Now the walk's list is taken once and gone through over SLICES of
-- this module's turns, and whether a component is a template (its name) is
-- kept per address (tmpl), so a module costs IsValid, its owner and place.
-- The list holds UObjects across turns, so every entry is checked with
-- IsValid first and a pass is finished at the latest PASS_MAX s after its
-- walk, whatever turns the rotation skipped.
-- A freed address is reused by the next object made there, so tmpl is
-- started over every TMPL_SECONDS (and beyond TMPL_MAX entries). The kept
-- path only decides whether to look closer: a module found near the player
-- has its path read again (one call, for the few near ones), since a module
-- streamed in at a reused address got the old path, poll found nothing or
-- another object there, and a repair at it within that minute was never sent.
local SLICES, PASS_MAX, TMPL_MAX, TMPL_SECONDS = 4, 0.5, 4096, 60
local tmpl, tmplN, tmplAt = {}, 0, -100   -- component address -> path, or false for a template
local scanPass              -- { list, i, found, pos, at }

-- Stage 2, in shadow: the modules near the player by a sphere overlap (the
-- engine's own spatial query, as boat.lua's trap log asks) next to the walk,
-- and what one finds and the other not is logged once per module
-- ("lagning-ab"). Used instead of the walk only once a session has shown
-- that the two agree ('primary'; 'off' stops it).
-- 'off' since 2026-12-15: 71 minutes of a session at three players (reports
-- 20261214) gave the answer. In every scan the overlap missed modules the
-- walk found, and in 78-87 % it had some the walk did not: the two do not
-- agree, so the overlap cannot replace the walk. Kept running it cost a
-- second query of 4-5 ms (up to 15) every 5 s in each game with the debug
-- log on.
local OVERLAP_MODE = "off"
local KSL = "/Script/Engine.Default__KismetSystemLibrary"
local abLogged = {}

-- The path of a module component read now, or false for a template; the
-- verdict is kept per address.
local function freshPath(c, addr)
    local path = pathOf(c)
    -- Templates first: calls on them have crashed the game.
    local t = (path and not path:find("Default__", 1, true) and not path:find("_GEN_VARIABLE", 1, true)) and path or false
    if tmpl[addr] == nil then
        if tmplN >= TMPL_MAX then tmpl, tmplN = {}, 0 end   -- addresses get reused as the world streams
        tmplN = tmplN + 1
    end
    tmpl[addr] = t
    return t
end

-- The kept path of a module component, or false for a template; per address.
-- It may be another object's that was at this address: only a filter.
local function pathFor(c)
    local addr = c:GetAddress()
    local t = tmpl[addr]
    if t == nil then t = freshPath(c, addr) end
    return t
end

-- One module of the walk: near the player, its durability goes into found,
-- under its path read now (see tmpl).
local function visit(c, p, found)
    if not c:IsValid() then return end
    if not pathFor(c) then return end
    local owner = c:GetOwner()
    if not (owner and owner:IsValid()) then return end
    local l = owner:K2_GetActorLocation()
    if (l.X - p.X) ^ 2 + (l.Y - p.Y) ^ 2 + (l.Z - p.Z) ^ 2 < NEAR * NEAR then
        local path = freshPath(c, c:GetAddress())
        if not path then return end
        found[path] = near[path] or c:GetDurability()
    end
end

-- Stage 2: the module components on actors within NEAR, by path; nil when
-- the query failed.
local function overlapNear(pawn, p)
    local out = {}
    local ok = pcall(function()
        StaticFindObject(KSL):SphereOverlapActors(pawn, p, NEAR, { 0, 1, 2, 3, 4, 5, 6, 7, 8 },
            StaticFindObject("/Script/Engine.Actor"), { pawn }, out)
    end)
    if not ok then return nil end
    local cls = StaticFindObject(MODULE_CLASS)
    local set = {}
    for _, e in ipairs(out) do
        pcall(function()
            local a = e.get and e:get() or e
            if not (a and a:IsValid()) then return end
            local c = a:GetComponentByClass(cls)
            if not (c and c:IsValid()) then return end
            -- All near: the path read now, as visit does.
            local path = pathFor(c) and freshPath(c, c:GetAddress())
            if path then set[path] = true end
        end)
    end
    return set
end

local function compareOverlap(P)
    local found, pos = P.found, P.pos
    local pawn = localPC().Pawn
    if not (pawn and pawn:IsValid()) then return end
    local c0 = os.clock()
    local set = overlapNear(pawn, pos)
    local ms = (os.clock() - c0) * 1000
    if not set then
        if not abLogged["?"] then abLogged["?"] = true log.error("repair-ab error: overlap failed") end
        return
    end
    local miss, extra = 0, 0
    for path in pairs(found) do
        if not set[path] then
            miss = miss + 1
            if not abLogged[path] then
                abLogged[path] = true
                log.debug("repair-ab: missing in overlap %s", path:match("[^.]+$") or path)
            end
        end
    end
    for path in pairs(set) do
        if not found[path] then
            extra = extra + 1
            if not abLogged["+" .. path] then
                abLogged["+" .. path] = true
                log.debug("repair-ab: only in overlap %s", path:match("[^.]+$") or path)
            end
        end
    end
    -- The costs once, and again when what differs changes.
    local sig = miss .. "/" .. extra
    if abLogged["ms"] ~= sig then
        abLogged["ms"] = sig
        log.debug("repair-ab: scan %d modules in %.1f ms, overlap %.1f ms, %d missing in overlap, %d only there",
            P.n or 0, P.ms or 0, ms, miss, extra)
    end
end

local function scan()
    if not scanPass then
        lastScan = now()
        local pawn = localPC().Pawn
        if not (pawn and pawn:IsValid()) then return end
        local p = pawn:K2_GetActorLocation()
        -- 0x30: no class defaults or templates (see boxes.scan); the name check stays.
        if now() - tmplAt >= TMPL_SECONDS or now() < tmplAt then tmpl, tmplN, tmplAt = {}, 0, now() end
        local ok, comps = pcall(native.all, "VoyageModuleComponent", 0x30)
        scanPass = { list = (ok and comps) or {}, i = 1, found = {}, pos = { X = p.X, Y = p.Y, Z = p.Z }, at = now(), ms = 0 }
    end
    local P = scanPass
    local c0 = os.clock()
    local n = #P.list
    -- Past PASS_MAX the rest goes now: the list's UObjects are not kept longer.
    local last = (now() - P.at > PASS_MAX) and n or math.min(n, P.i + math.ceil(n / SLICES) - 1)
    -- Walked over several ticks: one the game freed since is skipped by the
    -- DLL's live list, not asked IsValid (freed memory).
    local live = native.liveSet("VoyageModuleComponent")
    for i = P.i, last do
        local c = P.list[i]
        if not live or live[c:GetAddress()] then pcall(visit, c, P.pos, P.found) end
    end
    P.i = last + 1
    P.ms = P.ms + (os.clock() - c0) * 1000
    if P.i <= n then return end
    scanPass = nil
    near = P.found
    P.n = n
    -- The comparison is only for the debug log (log.lua): an extra overlap query.
    if OVERLAP_MODE == "shadow" and require("log").debugOn then
        local ok, err = pcall(compareOverlap, P)
        if not ok then log.error("repair-ab error: %s", tostring(err)) end
    end
end

local function poll()
    lastPoll = now()
    for path, last in pairs(near) do
        local c = StaticFindObject(path)
        if c and c:IsValid() then
            local ok, d = pcall(function() return c:GetDurability() end)
            if ok and d then
                if d > last + RISE and not isEcho(path, d) then
                    local id = boxes.idOfActor(c:GetOwner())
                    if id then
                        net.send("rep", props.wire(id), string.format("%.2f", d))
                        if log.debugOn then
                            log.debug("repair: %s %.1f -> %.1f of %.1f, sent", require("alive").class(c:GetOwner()) or "?", last, d,
                                c:GetMaxDurability())
                        end
                    end
                end
                near[path] = d
            end
        else
            near[path] = nil
        end
    end
end

local function apply(id, target, from)
    local pc = props.findById(id)
    -- Here but not indexed yet: done once props' next index pass is (P18).
    if not pc and props.parkIfUnsure("rep", id, function() apply(id, target, from) end) then return end
    local owner = pc and pc:IsValid() and pc:GetOwner()
    if not (owner and owner:IsValid()) then log.warn("repair: module %s does not exist here", tostring(id)) return end
    local c = owner:GetComponentByClass(StaticFindObject(MODULE_CLASS))
    if not (c and c:IsValid()) then log("repair: %s has no module component", tostring(id)) return end
    local before = c:GetDurability()
    if before >= target - 0.1 then return end
    local path = pathOf(c)
    echo[path] = { v = target, t = now() }
    -- On another player's word: exp it gives is not this player's (prog.lua).
    local prog = require("prog")
    local ok, err = pcall(function() prog.mirrored(function() c:Repair(target - before) end) end)
    local after = c:GetDurability()
    -- Repair may take a share instead of units; then the rest goes in once more.
    if ok and after < target - 0.1 and after > before then
        pcall(function() prog.mirrored(function() c:Repair((target - after) * (target - before) / (after - before)) end) end)
        after = c:GetDurability()
    end
    if near[path] then near[path] = after end
    -- A failed Repair is an error; a working one only debug detail.
    local report = ok and log.debug or log.error
    report("repair: %s %.1f -> %.1f (target %.1f from player %s, broken %s): %s", owner:GetFName():ToString(), before, after, target,
        tostring(from), tostring(c:IsBroken()), ok and "ok" or tostring(err))
end

function M.init(netModule, logFn, localPCFn, nowFn, propsModule, boxesModule)
    net, log, localPC, now, props, boxes = netModule, log.of(logFn), localPCFn, nowFn, propsModule, boxesModule
end

function M.reset()
    near, echo, lastScan, lastPoll = {}, {}, -100, -100
    tmpl, tmplN, tmplAt, scanPass, abLogged = {}, 0, -100, nil, {}
end

function M.tick()
    if scanPass or now() - lastScan >= SCAN_EVERY then scan() end
    if now() - lastPoll >= POLL_EVERY then poll() end
end

function M.handle(msg)
    if msg[1] ~= "rep" then return false end
    apply(msg[3], tonumber(msg[4]) or 0, msg.from)
    return true
end

return M
