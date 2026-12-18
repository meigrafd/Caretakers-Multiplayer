-- The settings of the signal modules of Update 8 (chips with their program,
-- processors, sequencers, switches, sensors, displays, actuators, logic
-- gates): what one player sets in a module's screen is set in every game
-- (user 2026-12-17: "Level > 0.35" set in a chip at the host, the guests'
-- chip kept its old program).
--
-- Whole, not picked: the module's own saved properties, as the game writes
-- them into its save record (native.saveBytes, the actor's ByteData, the last
-- one in the record; persist_rec.hpp), go over as they are and are put into
-- the other games' module with the game's own reader (native.applyProps).
-- So every setting the game saves goes along, also ones no one listed here
-- (a chip's program has fixed arrays that Lua cannot read, Sources[3] and
-- Params[3]).
--
-- Fresh: the record is written anew from the module as it is now
-- (native.saveBytes(.., true)). The stored one is the last save's: a chip's
-- new program was not in it until the game saved, and nothing was sent
-- (21:23 session, user: "the value of a signal chip is not synced").
--
-- Settings, not state: a module also saves what it is doing (a chip's
-- Runtime, a processor's timer and held value, a sequencer's step). That
-- changes by itself while it runs, and each game runs its own from the same
-- inputs. The saved properties were read out whole for every module there
-- was (host 2026-12-17, 21:31: chip, processor, switch, sensor, display) and
-- the ones holding state are named in STATE; the rest go over. A block is
-- split at its properties (M.tagsOf, the game's tagged layout: name, type
-- tree, size, flags, value) and only the settings are compared and sent;
-- the game's reader sets the properties a block holds and leaves the others
-- alone. Each send names the properties that changed in the debug log, so a
-- state property not named here shows itself as one changing on its own.
--
-- Seen: each second the modules of these classes within REACH of this
-- player (a screen is used standing at the module) are read, one a tick; a
-- block other than the one last seen or set here is sent. A chip's record
-- is 48 kB and takes about 1 ms to write (host, 2026-12-17), hence only near
-- ones, and one a tick; the time it takes is in the debug log every
-- SHOW_EVERY s.
-- Applied: the block from the other game is put into the module found by its
-- key (power.keyOf / resolveKey), and the block this game then writes is kept
-- as seen, so it does not go back. A chip is then given its program anew
-- (SetProgram), so that it runs the new one.
--
-- Readings: what a sensor measures (wind, heading, depth, light, nearness,
-- warmth) comes from the host. Each game measured for itself, once a second,
-- from its own wind and its own copy of the boat; the values went apart
-- (user 2026-12-17: the wind sensor's value differed), and with them every
-- chip, display and valve fed by it. The host sends the readings of its
-- sensors that changed (sensv, every SENSOR_EVERY s, all of them every
-- SENSOR_FULL s); a guest puts each one into its sensor (CurrentValue) and
-- out on the sensor's socket as the sensor does (ModuleComponent's
-- SetSignalOutput*, tried at the host with the value it had). The guest's
-- game still samples by itself (on a timer the mod cannot reach), so the
-- host's value is put back in every tick when it differs; a sensor the
-- host has not named for SENSOR_STALE s (out of its area) measures for
-- itself again.
--
-- Not yet: modules a chip names by address (SourceModuleAddress,
-- TargetModuleAddress) are the same in every game for modules from the save;
-- for one built in this session the address may differ (see placed.lua).
local log = require("log")
local native = require("native")
local M = {}
local CFG = {
    ENABLED = true,
    REACH = 800,          -- cm from the player: a module's screen is used standing at it
    EVERY = 1.0,          -- s between two looks for near modules
    MAX_HEX = 200000,     -- a block's hex at most (a chip's program: 43 kB, 86 kB as hex)
    SENSOR_EVERY = 0.25,  -- s between two sends of changed readings (the game samples once a second)
    SENSOR_FULL = 5,      -- s between two sends of every reading (a guest that joined meanwhile)
    SENSOR_STALE = 3,     -- s without the host's word after which a guest's sensor is its own again
    SHOW_EVERY = 10,      -- s between two debug lines of how often readings were put back
}
M.CFG = CFG

-- Saved properties that hold what a module is doing, not what a player set
-- (from the read-out above, and the classes' properties for the sequencer
-- and the actuator, of which there was none to read).
M.STATE = {
    Runtime = true,                                   -- chip: rows' values, timers, outputs sent
    bState = true, bPrevA = true, bPrevB = true, bPrevC = true, Timer = true, Count = true,
    DelayQueue = true, Delayed = true, GateHeld = true, Accumulator = true, bPrimed = true,
    PidIntegral = true, ValueA = true, ValueB = true, Result = true,  -- processor
    bRunning = true, CurrentStep = true, StepElapsed = true,         -- sequencer
    InputValue = true, CurrentValue = true, Fraction = true,         -- actuator, sensor, display
}

-- Base classes, so that a kind added in an update comes along: the command
-- base holds the switch, the sequencer and both actuators (the electricity
-- actuator, BP_Module_Actuator_Electricity_C, is no signal actuator and was
-- missed by the first list; read out live 2026-12-17). Modules whose own
-- block holds nothing but bCanBeDamaged (the speed sensor, the number
-- display) cost a read and send nothing.
M.CLASSES = {
    "VoyageModuleSignalChipActor", "VoyageModuleSignalProcessorBaseActor", "VoyageModuleCommandActor",
    "VoyageModuleSignalSensorActor", "VoyageModuleSignalDisplayActor", "VoyageModuleLogicGateActor",
    "VoyageModuleLevelSensorActor", "VoyageItemStockSensorModuleActor",
}

local net, localPC
local function now() return os.clock() end
local seen = {}       -- key -> the block last seen or set here
local queue = {}      -- near modules still to read this round: { actor, key }
local lastLook = -100

local NAME = "\9\0\0\0ByteData\0"

-- Readings (see the top). Signal types: EVoyageSignalType.
local T_BOOL, T_INT, T_FLOAT, T_VECTOR = 1, 2, 3, 4
local sentReading = {}  -- host: key -> the reading text last sent
local lastSensor, lastFull = -100, -100
local hostReading = {}  -- guest: key -> { t, s, x, y, z, at, actor }
-- The sensor and the queued modules are holds (native.hold): kept for as long
-- as the host sends, and the game frees one dismantled or streamed out.
local readingEntry = require("native").heldFields("actor")
local putBack, lastShow = 0, -100

-- The actor's own saved properties in a record: after the last ByteData name,
-- size (int32), a flag byte, count (int32, size less 4), the bytes.
function M.propsOf(rec)
    if type(rec) ~= "string" then return nil end
    local n, from = nil, 1
    while true do
        local i = rec:find(NAME, from, true)
        if not i then break end
        n, from = i, i + 1
    end
    if not n then return nil end
    local s = n + #NAME
    for p = s, math.min(#rec - 8, s + 127) do
        local size, num = string.unpack("<i4", rec, p), string.unpack("<i4", rec, p + 5)
        if num > 0 and size == num + 4 and p + 9 + num - 1 <= #rec then return rec:sub(p + 9, p + 8 + num) end
    end
    return nil
end

-- A block's top-level properties, the game's tagged layout (UE 5.4 and on):
-- a name (int32 length, text with its 0), the type as a tree (each node a
-- name and an int32 count of the nodes under it, read depth first), int32
-- size, a flag byte (1: an int32 array index follows, 2: a 16-byte guid; 4,
-- extensions: not seen, not read), then size bytes; "None" ends the list.
-- A block begins with one byte before its first property (0 in all read).
-- -> { head = bytes before the first, list = { {name, from, to} }, tail =
-- from "None" on }, or nil when it is not this layout.
local function str(b, p)
    if p + 3 > #b then return nil end
    local n = string.unpack("<i4", b, p)
    if n < 1 or n > 1024 or p + 3 + n > #b then return nil end
    if b:byte(p + 3 + n) ~= 0 then return nil end
    return b:sub(p + 4, p + 2 + n), p + 4 + n
end
local function typeTree(b, p, depth)
    if depth > 8 then return nil end
    local _, q = str(b, p)
    if not q or q + 3 > #b then return nil end
    local n = string.unpack("<i4", b, q)
    q = q + 4
    if n < 0 or n > 16 then return nil end
    for _ = 1, n do
        q = typeTree(b, q, depth + 1)
        if not q then return nil end
    end
    return q
end
function M.tagsOf(b)
    if type(b) ~= "string" or #b < 10 then return nil end
    local p, list = 2, {}
    while true do
        local name, q = str(b, p)
        if not name then return nil end
        if name == "None" then return { head = b:sub(1, 1), list = list, tail = b:sub(p) } end
        q = typeTree(b, q, 0)
        if not q or q + 4 > #b then return nil end
        local size, flags = string.unpack("<i4", b, q), b:byte(q + 4)
        q = q + 5
        if flags & 4 ~= 0 or size < 0 then return nil end
        if flags & 1 ~= 0 then q = q + 4 end
        if flags & 2 ~= 0 then q = q + 16 end
        local to = q + size - 1
        if to > #b then return nil end
        list[#list + 1] = { name, p, to }
        p = to + 1
    end
end

-- The settings of a block: its properties but the STATE ones, as a block
-- again. -> the block, the names in it; the whole block when it is not the
-- tagged layout.
function M.settingsOf(b)
    local t = M.tagsOf(b)
    if not t then return b, nil end
    local parts, names = { t.head }, {}
    for _, e in ipairs(t.list) do
        if not M.STATE[e[1]] then
            parts[#parts + 1] = b:sub(e[2], e[3])
            names[#names + 1] = e[1]
        end
    end
    parts[#parts + 1] = t.tail
    return table.concat(parts), names
end

-- The names of the properties that differ between two blocks (for the log).
function M.changedIn(old, new)
    local a, b = M.tagsOf(old), M.tagsOf(new)
    if not (a and b) then return "?" end
    local was, out = {}, {}
    for _, e in ipairs(a.list) do was[e[1]] = old:sub(e[2], e[3]) end
    for _, e in ipairs(b.list) do
        if was[e[1]] ~= new:sub(e[2], e[3]) then out[#out + 1] = e[1] end
        was[e[1]] = nil
    end
    for n in pairs(was) do out[#out + 1] = n .. " (gone)" end
    table.sort(out)
    return #out > 0 and table.concat(out, " ") or "none"
end

-- A record around a block, as the DLL's reader takes it (persist_rec.hpp).
function M.recordOf(props)
    return NAME .. string.pack("<i4", #props + 4) .. "\0" .. string.pack("<i4", #props) .. props
end

local function subsystem()
    local ps = native.first("VoyagePersistentSubsystem")
    return ps and ps:IsValid() and ps or nil
end

local persistCls
local readTime, reads, lastTimeShown = 0, 0, -100
local function readProps(ps, actor)
    persistCls = (persistCls and persistCls:IsValid()) and persistCls
        or StaticFindObject("/Script/Voyage.VoyagePersistentActorComponent")
    local comp = actor:GetComponentByClass(persistCls)
    if not (comp and comp:IsValid()) then return nil end
    local t0 = now()
    local rec = native.saveBytes(ps, comp, true)
    readTime, reads = readTime + (now() - t0), reads + 1
    local props = M.propsOf(rec)
    return props and M.settingsOf(props) or nil
end

local function hex(s) return require("placed").hex(s) end
local function unhex(s) return require("placed").unhex(s) end

local function nearModules()
    local pawn = localPC().Pawn
    if not (pawn and pawn:IsValid()) then return {} end
    local p = pawn:K2_GetActorLocation()
    local out = {}
    for _, cls in ipairs(M.CLASSES) do
        for _, a in ipairs(native.all(cls) or {}) do
            pcall(function()
                if not a:IsValid() then return end
                local l = a:K2_GetActorLocation()
                if (l.X - p.X) ^ 2 + (l.Y - p.Y) ^ 2 + (l.Z - p.Z) ^ 2 < CFG.REACH ^ 2 then out[#out + 1] = a end
            end)
        end
    end
    return out
end

function M.tick()
    if not CFG.ENABLED or not net or not net.me then return end
    local t = now()
    if net.me == net.HOST then pcall(M.sendReadings, t) else M.followReadings(t) end
    if not native.persistOn then return end
    if log.debugOn and t - lastTimeShown >= CFG.SHOW_EVERY then
        if reads > 0 then
            log.debug("sigsync: %d module records written in %.0f s, %.2f ms each", reads, t - lastTimeShown, readTime * 1000 / reads)
        end
        readTime, reads, lastTimeShown = 0, 0, t
    end
    if #queue == 0 then
        if t - lastLook < CFG.EVERY then return end
        lastLook = t
        for _, a in ipairs(nearModules()) do queue[#queue + 1] = require("native").hold(a) end
        return
    end
    local a = require("native").held(table.remove(queue))
    if not a then return end
    local ps = subsystem()
    if not ps then return end
    local power = require("power")
    local okK, key = pcall(power.keyOf, a)
    if not (okK and type(key) == "string" and key ~= "") then return end
    local okP, props = pcall(readProps, ps, a)
    if not (okP and props) then return end
    if seen[key] == nil then
        seen[key] = props
        return
    end
    if seen[key] == props then return end
    local what = M.changedIn(seen[key], props)
    seen[key] = props
    local h = hex(props)
    if #h > CFG.MAX_HEX then
        log("sigsync: %s %s: settings of %d bytes, too many to send", key, a:GetClass():GetFName():ToString(), #props)
        return
    end
    net.send("sigset", key, h)
    log.debug("sigsync: %s (%s) changed here (%s), %d bytes sent", key, a:GetClass():GetFName():ToString(), what, #props)
end

local function onSet(msg)
    local key, h = msg[2], msg[3]
    if not (key and h) then return end
    local props = unhex(h)
    if not props then
        log.debug("sigsync: %s came broken", key)
        return
    end
    local a = require("power").resolveKey(key)
    if not (a and a:IsValid()) then
        log.debug("sigsync: %s from player %s is not here", key, tostring(msg.from))
        return
    end
    local ps = subsystem()
    if not ps then return end
    local ok, why = native.applyProps(ps, a, M.recordOf(props))
    if not ok then
        log("sigsync: %s from player %s not taken: %s", key, tostring(msg.from), tostring(why))
        return
    end
    -- A chip runs what its program was when it was set: given it anew.
    local okS = pcall(function()
        if a:IsA(StaticFindObject("/Script/Voyage.VoyageModuleSignalChipActor")) then a:SetProgram(a:GetProgram()) end
    end)
    -- What this game writes now is what it was told: not sent back.
    local okR, mine = pcall(readProps, ps, a)
    seen[key] = okR and mine or props
    log.debug("sigsync: %s (%s) set from player %s, %d bytes%s", key, a:GetClass():GetFName():ToString(),
        tostring(msg.from), #props, okS and "" or ", program not given anew")
end

local function readingText(v)
    return string.format("%d,%.4f,%.3f,%.3f,%.3f", v.Type, v.Scalar, v.Vector.X, v.Vector.Y, v.Vector.Z)
end

-- Host: the readings of its sensors, the changed ones (or all), one line.
function M.sendReadings(t)
    if t - lastSensor < CFG.SENSOR_EVERY then return end
    lastSensor = t
    local full = t - lastFull >= CFG.SENSOR_FULL
    if full then lastFull = t end
    local power = require("power")
    local parts = {}
    for _, a in ipairs(native.all("VoyageModuleSignalSensorActor") or {}) do
        pcall(function()
            if not a:IsValid() then return end
            local key = power.keyOf(a)
            local text = readingText(a.CurrentValue)
            if full or sentReading[key] ~= text then
                sentReading[key] = text
                parts[#parts + 1] = key .. "," .. text
            end
        end)
    end
    if #parts > 0 then net.send("sensv", table.concat(parts, ";")) end
end

local function onReadings(msg)
    -- The host's word only; a guest's game measures for itself.
    if tonumber(msg.from) ~= net.HOST or net.me == net.HOST then return end
    local t = now()
    for e in (msg[2] or ""):gmatch("[^;]+") do
        local key, ty, sc, x, y, z = e:match("^([^,]+),(%d+),([-%d.eE]+),([-%d.eE]+),([-%d.eE]+),([-%d.eE]+)$")
        if key then
            local r = hostReading[key] or readingEntry({})
            r.t, r.s, r.x, r.y, r.z, r.at = tonumber(ty), tonumber(sc), tonumber(x), tonumber(y), tonumber(z), t
            hostReading[key] = r
        end
    end
end

-- Guest: the host's reading into its sensor and out on its socket.
local function putReading(a, r)
    local v = a.CurrentValue
    if v.Type == r.t and math.abs(v.Scalar - r.s) < 1e-4 and math.abs(v.Vector.X - r.x) < 1e-3
        and math.abs(v.Vector.Y - r.y) < 1e-3 and math.abs(v.Vector.Z - r.z) < 1e-3 then return false end
    v.Type, v.Scalar = r.t, r.s
    v.Vector.X, v.Vector.Y, v.Vector.Z = r.x, r.y, r.z
    local mc, sock, key = a.ModuleComponent, a.OutputSocket, a:GetReadingKey()
    if r.t == T_BOOL then mc:SetSignalOutputBool(sock, key, r.s ~= 0)
    elseif r.t == T_VECTOR then mc:SetSignalOutputVector(sock, key, { X = r.x, Y = r.y, Z = r.z })
    elseif r.t == T_FLOAT or r.t == T_INT then mc:SetSignalOutputFloat(sock, key, r.s) end
    return true
end

function M.followReadings(t)
    local power = require("power")
    for key, r in pairs(hostReading) do
        if t - r.at > CFG.SENSOR_STALE then
            hostReading[key] = nil
        else
            if not r.actor then
                local f = power.resolveKey(key)
                if f and f:IsValid() then r.actor = f end
            end
            local a = r.actor
            if a then
                local ok, put = pcall(putReading, a, r)
                if ok and put then putBack = putBack + 1
                elseif not ok and not r.said then
                    r.said = true
                    log("sigsync: reading of %s not put in: %s", key, tostring(put))
                end
            end
        end
    end
    if log.debugOn and t - lastShow >= CFG.SHOW_EVERY then
        if putBack > 0 then log.debug("sigsync: the host's sensor readings put back %d times in %.0f s", putBack, t - lastShow) end
        putBack, lastShow = 0, t
    end
end

function M.handle(msg)
    local kind = msg[1]
    if kind ~= "sigset" and kind ~= "sensv" then return false end
    if CFG.ENABLED then
        local ok, err = pcall(kind == "sigset" and onSet or onReadings, msg)
        if not ok then log.error("sigsync: %s", tostring(err)) end
    end
    return true
end

function M.init(netModule, logFn, localPCFn)
    net, log, localPC = netModule, log.of(logFn), localPCFn
end

function M.reset()
    seen, queue, lastLook = {}, {}, -100
    readTime, reads, lastTimeShown = 0, 0, -100
    sentReading, hostReading, lastSensor, lastFull, putBack, lastShow = {}, {}, -100, -100, 0, -100
end

return M
