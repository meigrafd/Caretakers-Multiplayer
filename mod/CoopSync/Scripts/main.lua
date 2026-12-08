-- UE4SS 4 names a rotator's pitch "pitch" both out and in, and ignores "Pitch" (3.0.1 used
-- "Pitch"), so since the move to UE4SS 4 every synced pitch was 0. Read and build rotators with these.
-- PITCH_FIX = false behaves as before the fix (control run on the bench, 2026-11-19).
-- Off from 19/11: on, the boat threw itself about when the guest took it over at the
-- quay. That was the stowed anchors (boat.lua restartRaisedAnchors); on again 21/11
-- after the same run with and without it gave the same tilt (11 and 10 degrees at speed).
PITCH_FIX = true
function RotP(r) if not PITCH_FIX then return r and r.Pitch end return r and (r.pitch or r.Pitch) end
function Rot(p, y, r) if not PITCH_FIX then return { Pitch = p, Yaw = y, Roll = r } end return { pitch = p, Pitch = p, Yaw = y, Roll = r } end
-- Rot into a table the caller keeps (per-frame placement, P4: a new rotator
-- per puppet per frame was garbage). Only for tables that go into a call.
function RotInto(t, p, y, r)
    if PITCH_FIX then t.pitch = p else t.pitch = nil end
    t.Pitch, t.Yaw, t.Roll = p, y, r
    return t
end

-- The mod makes 1.5-3.5 MB of short-lived garbage a second; incremental
-- collection stalled whichever module was running 30-50 ms in most 5 s
-- windows. Generational: 3-4 windows in 30 (bench 2026-11-24).
collectgarbage("generational")

-- How often each hook the mod registers fires (todo 6: what the hooks cost):
-- the busiest are logged once a minute.
local hookCalls, hookLogAt = {}, os.time()
local rawRegisterHook = RegisterHook
RegisterHook = function(name, fn, ...)
    local short = tostring(name):match("([^%.]+)$") or tostring(name)
    return rawRegisterHook(name, function(...)
        hookCalls[short] = (hookCalls[short] or 0) + 1
        return fn(...)
    end, ...)
end

local UEHelpers = require("UEHelpers")
local net = require("net")
local spy = require("spy")
local doors = require("doors")
local ladders = require("ladders")
local quests = require("quests")
local props = require("props")
local drops = require("drops")
local power = require("power")
local lobby = require("lobby")
local friends = require("friends")
local hostlost = require("hostlost")
local menu = require("menu")
local death = require("death")
local pausemenu = require("pausemenu")
local notice = require("notice")
local prog = require("prog")
local inv = require("inv")
local build = require("build")
local boat = require("boat")
local weather = require("weather")
local ocean = require("ocean")
local swarms = require("swarms")
local npc = require("npc")
local loading = require("loading")
local boxes = require("boxes")
local machines = require("machines")
local repair = require("repair")
local vehicles = require("vehicles")
local lamp = require("lamp")
local phone = require("phone")
local paint = require("paint")
local gear = require("gear")
local zap = require("zap")
local drone = require("drone")
local anim = require("anim")
local mapicons = require("mapicons")
local terminals = require("terminals")
local peerinv = require("peerinv")
local peerpower = require("peerpower")
local peers = require("peers")
local text = require("text")
local bugreport = require("bugreport")
local reportstate = require("reportstate")
local crumb = require("crumb")
local faults = require("faults")
local latency = require("latency")
local overview = require("overview")
local drift = require("drift")
local hostset = require("hostset")
-- At most one heavy scan per tick (boxes, machines, power, npc ask it).
local slots = require("slots")
local mods = require("mods")
-- Local additions on the developer's machine (not released): lokal\ next to Scripts.
local function localModule(name)
    local f = loadfile("ue4ss/Mods/CoopSync/lokal/" .. name .. ".lua")
    if not f then return nil end
    local ok, m = pcall(f)
    return ok and m or nil
end
local NOOP = function() end
local grafik = localModule("grafik") or { init = NOOP, tick = NOOP, enter = NOOP, leave = NOOP }

local function arg(cmdline, key)
    return cmdline:match("%-" .. key .. "=(%S+)")
end

local cmdline = UEHelpers.GetKismetSystemLibrary():GetCommandLine():ToString()
-- The test bench passes the role on the command line and gives each game its
-- own io folder; a normal start picks the role from the menu and uses "main".
local cmdRole = arg(cmdline, "coopRole")
local slot = arg(cmdline, "coopSlot")
local join = arg(cmdline, "coopJoin")
-- World names may contain spaces, so this one can be quoted.
local hostWorld = cmdline:match('"%-coopHost=([^"]+)"') or cmdline:match('%-coopHost="([^"]+)"') or arg(cmdline, "coopHost")
local ioName = arg(cmdline, "coopIo") or cmdRole or "main"
local role

local logPath = "ue4ss/Mods/CoopSync/coopsync_" .. ioName .. ".log"
-- Each start begins a new log. coopnet copies the last one to reports\<io>\last
-- when the game closes; .prev.log is for a run that ended without that copy.
do
    local prev = logPath:gsub("%.log$", ".prev.log")
    os.remove(prev)
    os.rename(logPath, prev)
end
-- Crash crumbs (crumb.lua): an unbuffered file of their own next to the log,
-- rotated to .crumb.prev.log the same way.
crumb.init("ue4ss/Mods/CoopSync/coopsync_" .. ioName .. ".crumb.log")

-- One handle with a buffer, flushed at the end of every tick (flushLog):
-- opened and closed per line, a log line cost 120 us, a burst of 50 lines 6 ms.
-- A line about an error ("fel") is flushed at once, so it is on disk if the
-- game goes down right after it.
local logFile, logDirty = nil, false
-- Debug output (dbg.lua): log(...) is always written, dbg.log(...) only with
-- the "debuglog" setting on, marked [debug].
local dbg = require("dbg")
-- Swedish or English log lines (loglang.lua), this game's own choice.
local loglang = require("loglang")
loglang.init(ioName)

local function flushLog()
    if not (logDirty and logFile) then return end
    logDirty = false
    if not logFile:flush() then
        logFile:close()
        logFile = nil
    end
end

-- One line to the UE4SS console (dbg.ascii: the text console cannot show
-- UTF-8) and to the log file (UTF-8). isDebug: from dbg.log, marked [debug].
local function writeLine(isDebug, fmt, ...)
    local line = string.format(loglang.format(fmt), loglang.args(...))
    if isDebug then line = "[debug] " .. line end
    print("[CoopSync] " .. dbg.ascii(line) .. "\n")
    if not logFile then
        logFile = io.open(logPath, "a")
        if logFile then logFile:setvbuf("full", 16384) end
    end
    if logFile and logFile:write(os.date("%H:%M:%S "), line, "\n") then
        logDirty = true
        if line:find("fel", 1, true) or line:find("rror", 1, true) then flushLog() end
        return
    end
    if logFile then
        logFile:close()
        logFile = nil
    end
    -- As before, one open per line, while the handle cannot be had.
    local f = io.open(logPath, "a")
    if f then
        f:write(os.date("%H:%M:%S "), line, "\n")
        f:close()
    end
end
dbg.sink = writeLine

-- What always matters (dbg.lua says what that is); debugging goes to dbg.log.
local function log(fmt, ...) writeLine(false, fmt, ...) end

-- Since UE4SS 4 calls inside pcall failed silently for days (the hull never
-- found, pitch always 0; 2026-11-15..18). The first error of each pcall site
-- is logged; the global is replaced, so every module's pcall goes through here.
local rawPcall = pcall
local pcallSeen, pcallLogged = {}, 0
local function pcallDone(ok, ...)
    if not ok and pcallLogged < 300 then
        local info = debug and debug.getinfo(2, "Sl")
        local site = info and ((info.short_src or "?"):match("[^/\\]+$") .. ":" .. tostring(info.currentline)) or "?"
        if not pcallSeen[site] then
            pcallSeen[site] = true
            pcallLogged = pcallLogged + 1
            rawPcall(log, "pcall-fel %s: %s", site, (tostring((...)):match("[^\n]*")))
        end
    end
    return ok, ...
end
function pcall(f, ...) return pcallDone(rawPcall(f, ...)) end


-- UEHelpers.GetPlayerController can return another player's controller, so
-- everything keys off the local one.
-- FindAllOf walks the whole object array, and every module asks for the
-- controller several times a tick (the boat once a frame), so it is cached.
local cachedPC, cachedPCAt = nil, -100
local function localPC()
    local t = os.clock()
    if cachedPC and t - cachedPCAt < 2 then
        local ok, valid = pcall(function() return cachedPC:IsValid() end)
        if ok and valid then return cachedPC end
    end
    cachedPCAt = t
    for _, pc in ipairs(FindAllOf("PlayerController") or {}) do
        local ok, isLocal = pcall(function() return pc:IsValid() and pc:IsLocalController() end)
        if ok and isLocal then cachedPC = pc return pc end
    end
    cachedPC = nil
    return UEHelpers.GetPlayerController()
end

local function levelName()
    return UEHelpers.GetGameplayStatics():GetCurrentLevelName(localPC(), true):ToString()
end

-- The wall clock (os.clock is wall time on Windows). The game's GetRealTimeSeconds
-- adds at most 50 ms a frame: a game below 20 fps fell behind (10 fps: 10 s in 20,
-- bench 2026-11-30), and the guest's stamps drifted 14-40 s a minute from the
-- host's in the game launcher's split screen, the puppet ever more out of step.
local function realTime()
    return os.clock()
end

local function console(cmd)
    UEHelpers.GetKismetSystemLibrary():ExecuteConsoleCommand(localPC(), cmd, nil)
end

-- The other players (up to seven) are shown as puppets: see peers.lua, which
-- keeps one per player slot with its own positions, clock and animation.
-- Own positions go out POS_INTERVAL apart, from the frame hook.
local POS_INTERVAL = 1 / 30
-- lastPosSent: the last frame the position was looked at (drone, montages and
-- rays hang off the same call and keep its rate); whether a pos line went out
-- is gate.lua's (posGate), with this frame's pose in posPose.
local lastPosSent, posReady = -100, false
local gate = require("gate")
local xform = require("xform")
local posGate, posPose = gate.newPos(), {}

local lastPosLog = 0
local lastBaseName, lastStanding
local seenBases = {}
local markerKey = false   -- F6 pressed, handled in the next tick
local BOAT_HALF = { X = 2500, Y = 1200 }   -- measured on first use from the boat's bounds
local boatHalfMeasured = false
local onDeck   -- last position on a boat deck: { key, x, y, z, yaw } in the boat's frame

local function f1(v) return string.format("%.1f", v) end

-- Standing on a boat: the position in the boat's frame. While driving, the
-- pawn is the boat itself and the character stays where it stood, at the helm.
local function measureBoat()
    if boatHalfMeasured then return end
    for key, b in pairs(boat.list()) do
        if b:IsValid() then
            -- World-aligned bounds, so the longer side is used both ways.
            local okR, r = pcall(function()
                local o, e = {}, {}
                b:GetActorBounds(true, o, e, false)
                return (e.X and e) or e.BoxExtent
            end)
            if okR and r and r.X and r.X > 100 then
                BOAT_HALF = { X = math.max(r.X, r.Y), Y = math.min(r.X, r.Y) }
                boatHalfMeasured = true
                dbg.log("båtens gränser %s: %.0f x %.0f x %.0f", key, r.X, r.Y, r.Z)
                return
            end
        end
    end
end

local function deckPosition(pawn)
    pcall(measureBoat)
    if boat.isBoat(pawn) then
        if onDeck and onDeck.key == boat.keyOf(pawn) then return onDeck end
        return nil
    end
    -- pawn:GetMovementBase() is not callable here (UE4SS), so the base was
    -- never seen and the bounds below decided alone (2026-11-16).
    local okB, base = pcall(function() return pawn.CharacterMovement:GetMovementBase() end)
    local owner = okB and base and base:IsValid() and base:GetOwner()
    local baseName = owner and owner:IsValid() and (owner:GetClass():GetFName():ToString() .. "/" .. base:GetFName():ToString()) or "-"
    -- The deck may be a module actor attached to the boat.
    for _ = 1, 5 do
        if not (owner and owner:IsValid()) or boat.isBoat(owner) then break end
        owner = owner:GetAttachParentActor()
    end
    local l = pawn:K2_GetActorLocation()
    local how = "underlag"
    -- Standing on something that is not part of a boat (ground, the quay, its
    -- mooring socket) is never on board: next to a moored boat the puppets
    -- were inside its bounds and swayed with the waves on land (2026-11-16).
    -- The bounds below only count with nothing underfoot (jumping).
    local onLand = okB and base and base:IsValid() and not (owner and owner:IsValid() and boat.isBoat(owner))
    if onLand then owner = nil end
    if not onLand and not (owner and owner:IsValid() and boat.isBoat(owner)) then
        -- Otherwise: inside a boat's bounds counts as on board.
        owner = nil
        for _, b in pairs(boat.list()) do
            if b:IsValid() then
                local rel = UEHelpers.GetKismetMathLibrary():InverseTransformLocation(b:GetTransform(), l)
                local ax, ay = math.abs(rel.X), math.abs(rel.Y)
                local inside = (ax < BOAT_HALF.X and ay < BOAT_HALF.Y) or (ax < BOAT_HALF.Y and ay < BOAT_HALF.X)
                if inside and math.min(ax, ay) < BOAT_HALF.Y and rel.Z > -300 and rel.Z < 1500 then
                    owner, how = b, "inom båten"
                    break
                end
            end
        end
    end
    -- Logged when the boat (or none) changes, not every step between stairs and floors.
    local standing = owner and (boat.keyOf(owner) .. " (" .. how .. ")") or "ingen båt"
    if baseName ~= lastBaseName then
        lastBaseName = baseName
        -- Each kind of ground once per game run (debug): what a player can ride
        -- (a lift, a platform) shows here by its class.
        local kind = baseName:match("^[^/]+")
        if kind and not seenBases[kind] then
            seenBases[kind] = true
            dbg.log("nytt underlag: %s (rörlighet %s)", baseName, tostring(okB and base and base:IsValid() and base.Mobility))
        end
        if standing ~= lastStanding then dbg.log("står på %s -> %s", baseName, standing) end
        lastStanding = standing
    end
    if not owner then onDeck = nil return nil end
    local rel = UEHelpers.GetKismetMathLibrary():InverseTransformLocation(owner:GetTransform(), l)
    local yaw = pawn:K2_GetActorRotation().Yaw - owner:K2_GetActorRotation().Yaw
    onDeck = { key = boat.keyOf(owner), x = rel.X, y = rel.Y, z = rel.Z, yaw = yaw }
    return onDeck
end

-- Which boat the local player is on is decided in the tick (deckPosition
-- makes many game calls); each send only works out the place on that boat.
local deckKey, deckDriving = nil, false

local function refreshDeck()
    local pawn = localPC().Pawn
    if not (pawn and pawn:IsValid()) then return end
    local okD, d = pcall(deckPosition, pawn)
    if not okD then log("däck-fel: %s", tostring(d)) end
    deckKey = okD and d and d.key or nil
    deckDriving = boat.isBoat(pawn)
end

-- Coop.deckMeasure (test bench): how much each way of finding the player's place on the
-- deck jumps between sends, and how far apart the two are, logged every 5 s.
local deckM = { at = 0, n = 0, jumpOld = 0, jumpBased = 0, apart = 0, noBase = 0 }
local function measureDeck(old, based)
    local m = deckM
    local function d(a, b) return math.sqrt((a.X - b.X) ^ 2 + (a.Y - b.Y) ^ 2 + (a.Z - b.Z) ^ 2) end
    m.n = m.n + 1
    if m.lastOld then m.jumpOld = math.max(m.jumpOld, d(old, m.lastOld)) end
    m.lastOld = old
    if based then
        if m.lastBased then m.jumpBased = math.max(m.jumpBased, d(based, m.lastBased)) end
        m.lastBased = based
        m.apart = math.max(m.apart, d(old, based))
    else
        m.noBase, m.lastBased = m.noBase + 1, nil
    end
    if realTime() - m.at >= 5 then
        dbg.log("däck-mätning: %d prov, största hopp gammal %.1f cm, via bas %.1f cm, isär högst %.1f cm, utan bas %d",
            m.n, m.jumpOld, m.jumpBased, m.apart, m.noBase)
        deckM = { at = realTime(), n = 0, jumpOld = 0, jumpBased = 0, apart = 0, noBase = 0, lastOld = m.lastOld, lastBased = m.lastBased }
    end
end

-- The boat's and the base's transforms as numbers (xform.read), and the
-- answer, kept from send to send (30 a second, P4/P25).
local boatTf, baseTf, deckNow = {}, {}, {}
-- Whether the movement base (by address) belongs to the boat (by key): asked
-- per send it was GetOwner and two GetAddress calls.
local baseOn = { addr = nil, key = nil, on = false }

-- The KismetMathLibrary way, for a UE4SS whose FTransform has no plain fields.
local function onDeckKml(pawn, b, l)
    local kml = UEHelpers.GetKismetMathLibrary()
    local rel = kml:InverseTransformLocation(b:GetTransform(), l)
    local okB, based = pcall(function()
        local bm = pawn.BasedMovement
        local base = bm.MovementBase
        if not (base and base:IsValid() and base:GetOwner():GetAddress() == b:GetAddress()) then return nil end
        local frame = kml:MakeTransform(base:K2_GetComponentLocation(), base:K2_GetComponentRotation(), { X = 1, Y = 1, Z = 1 })
        local q = bm.Location
        return kml:InverseTransformLocation(b:GetTransform(), kml:TransformLocation(frame, { X = q.X, Y = q.Y, Z = q.Z }))
    end)
    return rel, okB and based or nil, b:K2_GetActorRotation().Yaw
end

-- The place on the deck from one read of the boat's transform, in Lua.
local function onDeckLua(pawn, b, bt, l)
    local x, y, z = xform.inverseLocation(bt, l.X, l.Y, l.Z)
    local rel = { X = x, Y = y, Z = z }
    local okB, based = pcall(function()
        local bm = pawn.BasedMovement
        local base = bm.MovementBase
        if not (base and base:IsValid()) then return nil end
        local addr = base:GetAddress()
        local c = baseOn
        if c.addr ~= addr or c.key ~= deckKey then
            c.addr, c.key, c.on = addr, deckKey, base:GetOwner():GetAddress() == b:GetAddress()
        end
        if not c.on then return nil end
        -- Location is in the deck's frame without its scale (as the frame was
        -- made with scale 1 before), and a NetQuantize vector UE4SS will not
        -- pass on as a Vector.
        local ft = xform.read(base:K2_GetComponentToWorld(), baseTf)
        if not ft then return nil end
        local q = bm.Location
        local wx, wy, wz = xform.locationNoScale(ft, q.X, q.Y, q.Z)
        local bx, by, bz = xform.inverseLocation(bt, wx, wy, wz)
        return { X = bx, Y = by, Z = bz }
    end)
    return rel, okB and based or nil, xform.yaw(bt)
end

local function onDeckNow(pawn, l, r)
    if not deckKey then return nil end
    if deckDriving then return onDeck end
    -- The tick decided this boat (refreshDeck): only whether it is still there.
    local b = boat.get(deckKey)
    if not b then return nil end
    -- The character's location can be a frame behind the boat's (whichever moved last
    -- this frame), so at speed the puppet slid back and forth (user 2026-11-18). The
    -- location relative to the deck it stands on is saved together with the character.
    local bt = xform.read(b:GetTransform(), boatTf)
    local rel, based, boatYaw
    if bt then rel, based, boatYaw = onDeckLua(pawn, b, bt, l) else rel, based, boatYaw = onDeckKml(pawn, b, l) end
    if based and math.abs(based.X - rel.X) + math.abs(based.Y - rel.Y) + math.abs(based.Z - rel.Z) > 100 then based = nil end
    if Coop and Coop.deckMeasure then measureDeck(rel, based) end
    if based then rel = based end
    local d = deckNow
    d.key, d.x, d.y, d.z, d.yaw = deckKey, rel.X, rel.Y, rel.Z, r.Yaw - boatYaw
    return d
end

-- Flying the photo drone possesses the drone: its position was sent and the
-- puppet flew around (2026-11-18). The body stays where it stood, so for any
-- pawn that is neither the character nor a vehicle the character is sent.
local ownCharPath, bodyFor, bodyIsPawn, pawnIsChar
-- The character found by ownCharPath, kept and checked with IsValid instead of
-- a StaticFindObject per send while the drone flies (P25); and the vehicle
-- pawn class, looked up once.
local ownChar, vehClass
local function ownBody(pawn)
    local addr = pawn:GetAddress()
    if bodyFor ~= addr then
        bodyFor = addr
        local cls = pawn:GetClass():GetFName():ToString()
        pawnIsChar = cls:find("FirstPersonCharacter", 1, true) ~= nil
        if pawnIsChar then
            ownCharPath = pawn:GetFullName():match("%S+%s+(%S+)")
            ownChar = nil
            bodyIsPawn = true
        else
            if not (vehClass and vehClass:IsValid()) then vehClass = StaticFindObject("/Script/Voyage.VoyageVehiclePawn") end
            local veh = vehClass
            -- The camera drone is a vehicle pawn too, but the body stays behind.
            bodyIsPawn = not cls:find("Drone", 1, true) and (boat.isBoat(pawn) or (veh and pawn:IsA(veh)) or not ownCharPath)
            if not bodyIsPawn then dbg.log("egen pawn %s: skickar gubbens läge i stället", cls) end
        end
    end
    -- At the wheel the boat is the pawn and the character rides mounted on it
    -- (bMountCharacterWithVehicle): the boat's own place was sent and the other
    -- saw the driver standing mid-deck (user 2026-11-21).
    -- The same for every vehicle: in the gyro the puppet sat mid-rear, at the
    -- vehicle's own place, for the other player (user 2026-12-01).
    if bodyIsPawn and not pawnIsChar then
        local okD, d = pcall(function() return pawn:GetDriver() end)
        if okD and d and d:IsValid() then return d, true end
    end
    if bodyIsPawn then return pawn end
    if not (ownChar and ownChar:IsValid()) then ownChar = ownCharPath and StaticFindObject(ownCharPath) or nil end
    if ownChar and ownChar:IsValid() then return ownChar end
    return pawn
end

local function sendOwnPosition()
    local pawn = localPC().Pawn
    if not (pawn and pawn:IsValid()) then return end
    local own = pawn
    local driver
    pawn, driver = ownBody(pawn)
    if own ~= pawn and drone.isDrone(own) then
        local okDr, errDr = pcall(drone.send, own)
        if not okDr then log("drönare-sändfel: %s", tostring(errDr)) end
    else
        drone.stopped()
    end
    local l = pawn:K2_GetActorLocation()
    local r = pawn:K2_GetActorRotation()
    local okD, d = pcall(onDeckNow, pawn, l, r)
    lastPosSent = realTime()
    -- The pawn moves in its own tick after the frame hook, so what is read here is
    -- where it was at the previous frame; stamped with the clock at the call, the
    -- puppet moved unevenly for the other player (bench 2026-12-06, gubbjamn.lua).
    local st = string.format("%.3f", (boat.prevFrameNow and boat.prevFrameNow() or realTime()))
    -- At the wheel the sent body is the boat, which has no mesh: the error
    -- was logged every frame (2026-11-18).
    local isChar = pawnIsChar or not bodyIsPawn or driver
    -- The gait goes with the position (fields 13-17), stamped like it.
    local okF, a1, a2, a3, a4, a5, ai = false
    -- The body's address when ownBody already has it (the character itself is
    -- the pawn): anim.lua keeps the anim instance for it (P25).
    if isChar then okF, a1, a2, a3, a4, a5, ai = pcall(anim.fields, pawn, own == pawn and bodyFor or nil) end
    if not (okF and a1) then okF, ai = false, nil end
    -- The line is built every frame but sent only when the pose changed
    -- (gate.lua, P14): still, one line every 0.25 s instead of 30 a second.
    local e = posPose
    local deck = okD and d or nil
    if deck then
        e.x, e.y, e.z, e.yaw, e.key = deck.x, deck.y, deck.z, deck.yaw, deck.key
        if okF then
            gate.put(posGate, st, f1(l.X), f1(l.Y), f1(l.Z), f1(r.Yaw), deck.key, f1(deck.x), f1(deck.y), f1(deck.z), f1(deck.yaw), a1, a2, a3, a4, a5)
        else
            gate.put(posGate, st, f1(l.X), f1(l.Y), f1(l.Z), f1(r.Yaw), deck.key, f1(deck.x), f1(deck.y), f1(deck.z), f1(deck.yaw))
        end
    else
        e.x, e.y, e.z, e.yaw, e.key = l.X, l.Y, l.Z, r.Yaw, ""
        -- Folded (faults.lua): this runs every frame.
        if not okD then faults.fold("däck", "däck-fel", d) end
        if okF then
            gate.put(posGate, st, f1(l.X), f1(l.Y), f1(l.Z), f1(r.Yaw), "", "", "", "", "", a1, a2, a3, a4, a5)
        else
            gate.put(posGate, st, f1(l.X), f1(l.Y), f1(l.Z), f1(r.Yaw))
        end
    end
    e.wx, e.wy, e.wz = l.X, l.Y, l.Z
    -- The receivers' interpolation delay (interp.lua) needs this player's place.
    peers.setSelf(l.X, l.Y, l.Z)
    if okF then e.g1, e.g2, e.g3, e.g4, e.g5 = a1, a2, a3, a4, a5 else e.g1, e.g2, e.g3, e.g4, e.g5 = nil, nil, nil, nil, nil end
    local send, preroll = gate.pos(posGate, e, lastPosSent)
    gate.emit(posGate, net.send, "pos", send, preroll)
    -- Montages only: the gait goes with pos (P15). The anim instance read for
    -- the gait above is passed on, not looked up a second time.
    if isChar then
        local okN, errN = pcall(anim.send, pawn, ai)
        if not okN then faults.fold("anim-sänd", "anim-sändfel", errN) end
    end
    zap.frame()
    local now = os.time()
    -- Only for the debug log (dbg.lua): the peers' positions are read just for it.
    if dbg.on and now - lastPosLog >= 5 then
        lastPosLog = now
        local parts = {}
        peers.each(function(id, actor)
            local q = actor:K2_GetActorLocation()
            parts[#parts + 1] = string.format("%d: %.0f %.0f %.0f", id, q.X, q.Y, q.Z)
        end)
        dbg.log("jag %.0f %.0f %.0f | dockor %s", l.X, l.Y, l.Z, #parts > 0 and table.concat(parts, ", ") or "-")
    end
end

-- Echo test: the host pings, each guest answers, latency.lua keeps the round
-- trip per guest and sends the table to everyone.
local pingSent, lastPing = 0, 0

local worldSince
-- The level name, read once at the top of each tick (P11): the tick asked it
-- ten times, each four game calls. Nil before the first tick.
local curLevel
-- The guest keeps the host's world messages until its own world has settled
-- (the same 30 s the modules wait). Handled while the world was still loading,
-- the host's first burst (boat, weather, swarms) crashed the guest inside
-- UE4SS a few seconds later, every time the guest joined a world the host had
-- just made (LAN, 2026-11-17). Positions are dropped, the rest is replayed.
local early = {}
local EARLY_MAX = 20000
-- Only what is always sent again is not kept: with seven other players the
-- streams filled EARLY_MAX and pushed out the one-off events.
local EARLY_SKIP = {
    pos = true, boat = true, bctl = true, npc = true, npcs = true, dron = true,
    anim = true, amon = true, swp = true, wvol = true, wvols = true, wtime = true, zap = true, fx = true, wfx = true,
    ping = true, pong = true, sum = true,
}
-- A crate's, vehicle's or door's last pose goes out once, at the end of the
-- movement: these are kept, but only the newest per sender and object. The
-- older line is blanked (false) and the new one goes to the end, so it stays
-- behind any letgo/rest/weld that came between the two. Which kinds carry
-- their whole state in each line is net.STREAM_KEEP's (the ones kept to one
-- line; bctl and dron are in EARLY_SKIP above): prop, veh, doorpos.
-- A crate's movement is over with these: a later carry must not take away
-- the pose its rest stands on. (net.STREAM_FENCE also has gone and
-- doorstate; kept as before here.)
local EARLY_ENDS = { rest = true, letgo = true, weld = true }
local earlyLast = {}
local earlyFullLogged = false

local function keepEarly(msg)
    local kind = msg[1]
    if EARLY_SKIP[kind] then return end
    if #early >= EARLY_MAX then
        if not earlyFullLogged then
            earlyFullLogged = true
            log("gäst: bufferten under laddningen är full (%d), senare meddelanden tappas", EARLY_MAX)
        end
        return
    end
    local key = msg[3] and (tostring(msg.from) .. "|" .. kind .. "|" .. msg[3])
    if key and net.STREAM_KEEP[kind] == 1 then
        local old = earlyLast[key]
        if old then early[old] = false end
        earlyLast[key] = #early + 1
    elseif EARLY_ENDS[kind] and msg[3] then
        earlyLast[tostring(msg.from) .. "|prop|" .. msg[3]] = nil
    end
    early[#early + 1] = msg
end
-- The world counts as settled once it has run calmly: at least SETTLE_MIN s in,
-- the own pawn there, and no tick later than HITCH for CALM_SECONDS (a world
-- still streaming in stalls the game). Never later than SETTLE_MAX, the fixed
-- 30 s used before (2026-11-21): a fast computer gets in sooner, a slow one
-- still waiting on streaming waits as before.
local SETTLE_MIN, SETTLE_MAX, CALM_SECONDS, HITCH = 15, 30, 5, 0.15
local settledAt, calmSince, lastTickAt
local function updateSettle()
    if settledAt then return end
    local t = realTime()
    if lastTickAt and t - lastTickAt > HITCH then calmSince = nil end
    lastTickAt = t
    calmSince = calmSince or t
    local since = t - worldSince
    local p = localPC().Pawn
    local pawnOk = p ~= nil and p:IsValid()
    if since >= SETTLE_MAX or (since >= SETTLE_MIN and pawnOk and t - calmSince >= CALM_SECONDS) then
        settledAt = t
        log("världen satt sig efter %.1f s (%s)", since, since >= SETTLE_MAX and "längsta väntan" or "lugnt i " .. CALM_SECONDS .. " s")
    end
end

-- inWorld: the level is VoyageWorld2, read once per batch of messages by the
-- caller (pumpNet), not here: levelName is four game calls, and a guest takes
-- in 300-400 lines a second with seven other players (P11).
local function guestSettled(inWorld)
    return worldSince ~= nil and settledAt ~= nil and inWorld
end

local function handle(msg, inWorld)
    if msg[1] == "mouse" then pcall(death.mouse, msg) pcall(pausemenu.mouse, msg) end
    -- coopnet's own lines have no sender. Only the host's own lines show that
    -- the host is alive: its coopnet goes on passing the other guests' lines
    -- while its game hangs.
    if msg.from == net.HOST then hostlost.heard() end
    if msg[1] == "hostbye" then
        if msg.from == net.HOST and role == "guest" then hostlost.hostBye() end
        pcall(lobby.handle, msg)
        return
    end
    -- A key typed into the game window while the chat is open (keys.py).
    if msg[1] == "key" then pcall(pausemenu.key, msg) return end
    -- coopnet never hands a game its own lines; one that claims to be from
    -- this game's slot is dropped before any module sees it.
    if msg.from and msg.from == net.me then return end
    if bugreport.handle(msg) or menu.handle(msg) or friends.handle(msg) or lobby.handle(msg) then return end
    -- The host's round trip table only stores numbers: taken before the role
    -- and the settled world, so a guest still joining or loading sees the
    -- others' values in its player list (never kept in early). The same line
    -- carries the host's link states and times in the session (overview.lua).
    if msg[1] == "pings" then latency.apply(msg) overview.apply(msg) return end
    -- The host's settings (hostset.lua): only values, taken at once like the
    -- table above, so a guest still loading the world already has them.
    if msg[1] == "hset" then hostset.apply(msg) return end
    if not role then return end
    if role == "guest" and not guestSettled(inWorld) then
        keepEarly(msg)
        return
    end
    -- The host's ledger digests (drift.lua): after the settle gate, a guest
    -- still loading has nothing to compare (and EARLY_SKIP drops them).
    if msg[1] == "sum" then drift.apply(msg) return end
    if doors.handle(msg) or ladders.handle(msg) or quests.handle(msg) or swarms.handle(msg) or props.handle(msg) or drops.handle(msg) or paint.handle(msg) or gear.handle(msg) or zap.handle(msg) or drone.handle(msg) or power.handle(msg) or mods.handle(msg) or prog.handle(msg) or build.handle(msg) or boat.handle(msg) or weather.handle(msg) or npc.handle(msg) or boxes.handle(msg) or machines.handle(msg) or repair.handle(msg) or vehicles.handle(msg) or lamp.handle(msg) or phone.handle(msg) or mapicons.handle(msg) or terminals.handle(msg) or peerinv.handle(msg) or peerpower.handle(msg) or anim.handle(msg) or ocean.handle(msg) then return end
    local kind = msg[1]
    if kind == "pos" then
        peers.onPos(msg)
    elseif kind == "ping" and role == "guest" and msg.from == net.HOST then
        net.sendHost("pong", msg[3], msg[4])
    elseif kind == "pong" and role == "host" then
        -- Per sender: averaged over all guests, one lagging player hid among
        -- the others. latency.pong drops answers to a stamp of the world
        -- before (realTime starts over with each world).
        local stamp = tonumber(msg[4])
        if stamp then latency.pong(msg.from, (realTime() - stamp) * 1000) end
    end
end

local sectionCost, sectionAt = {}, os.time()
-- The parts of the tick that load assets or spawn (crash crumbs, crumb.lua):
-- a hard crash in one of them leaves its name as the last open line. Only
-- these, so a quiet tick writes no crumb at all. Each is closed ("klar") when
-- it returns: the parts after it write nothing, and a crash in one of them
-- must not be blamed on the last crumbed part.
local CRUMB_PARTS = { anim = "del anim", npc = "del npc", vehicles = "del fordon", build = "del bygge", drops = "del drops" }
local function timed(name, fn, ...)
    local tag = CRUMB_PARTS[name]
    local crumbed = tag ~= nil and crumb.at(tag)
    local c0 = os.clock()
    local ok, err = pcall(fn, ...)
    if crumbed then crumb.close(tag) end
    local ms = (os.clock() - c0) * 1000
    local e = sectionCost[name] or { sum = 0, max = 0 }
    e.sum, e.max = e.sum + ms, math.max(e.max, ms)
    sectionCost[name] = e
    return ok, err
end

-- Messages are read every rendered frame once the world runs (boat.lua's
-- frame hook) and every tick otherwise; read only per tick they waited up to
-- 50 ms in each game. The frame hook runs inside an actor's tick, where a
-- handler's LoadAsset flushed async loading and the guest died with "Loading
-- is stuck, flush will never finish" (a drop of unloaded loot). There only
-- the timing-critical kinds are handled; the rest wait for the tick, which
-- UE4SS runs at the top of the engine tick.
-- doorstate goes with doorpos (in wire order); dron only stores numbers. Not
-- dronm: its handler loads assets.
local FRAME_KINDS = { pos = true, prop = true, boat = true, bctl = true, npc = true, doorpos = true, doorstate = true, veh = true, dron = true, ping = true, pong = true }
-- The number streams outside FRAME_KINDS (coopnet session.py STATE_KINDS and
-- the other lines sent again and again): only counted by the crash crumbs,
-- like FRAME_KINDS (anim too: a state kind no game sends any more; wvol only
-- stores numbers, weather.lua places the volumes in its tick). Not all of
-- EARLY_SKIP: fx, wfx and amon are sent again but are one-off work here (an
-- effect spawned or attached, a montage played on a puppet), among the
-- likeliest hard crashes, so they get a crumb line. zap is counted except its
-- header line ("H"), which sets mesh and material; a new ray component on
-- the lines between is crumbed in zap.lua.
-- pings: the host's round trip table every 2 s, only stored (latency.lua).
-- sum: the host's ledger digests every 10 s, only compared (drift.lua).
local COUNTED = { swp = true, cflow = true, charge = true, npcs = true, wvols = true, wtime = true, wvol = true, bctl = true, dron = true, anim = true, pings = true, sum = true }
local function counted(msg)
    local kind = msg[1]
    if FRAME_KINDS[kind] or COUNTED[kind] then return true end
    return kind == "zap" and msg[3] ~= "H"
end
local backlog = {}
local NET_BUDGET = 6
-- A save cut (lobby.lua savecut) went to the backlog in the frame hook: from
-- it on every line waits there for the tick, in wire order. Handled in the
-- frame hook, a pose that came after the cut went into early before the cut
-- emptied it, and was lost.
local cutQueued = false

local function pumpNet(fromFrame)
    local c0 = os.clock()
    local msgs = net.receive()
    local e = sectionCost["läsa"] or { sum = 0, max = 0 }
    local ms0 = (os.clock() - c0) * 1000
    e.sum, e.max = e.sum + ms0, math.max(e.max, ms0)
    sectionCost["läsa"] = e
    if fromFrame then
        local fast = {}
        for _, msg in ipairs(msgs) do
            if msg[1] == "savecut" then cutQueued = true end
            if FRAME_KINDS[msg[1]] and not cutQueued then fast[#fast + 1] = msg else backlog[#backlog + 1] = msg end
        end
        msgs = fast
    elseif #backlog > 0 then
        for _, msg in ipairs(msgs) do backlog[#backlog + 1] = msg end
        msgs, backlog = backlog, {}
    end
    -- Whether the guest is in the world, read once for the batch and only
    -- when a guest has something to handle (the host never asks): the level
    -- cannot change inside one Lua call (travel waits for the engine), so it
    -- is the same for every message. Modules must not read levelName per
    -- message (P11). Read lazily: a message in the batch can make this game
    -- a guest (lobby.handle on a join).
    local inWorld
    -- Per tick the handling stops after NET_BUDGET ms and the rest waits for
    -- the next: a burst of messages took 51 ms in one tick (2026-11-17).
    for i, msg in ipairs(msgs) do
        if not fromFrame and i > 1 and (os.clock() - c0) * 1000 > NET_BUDGET then
            -- Put back in one pass: inserted one by one at the front, a backlog of
            -- thousands (loose items of a new area) cost 300 ms a tick and never
            -- drained, only for the guest (2026-11-21).
            local rest = {}
            for j = i, #msgs do rest[#rest + 1] = msgs[j] end
            for _, m in ipairs(backlog) do rest[#rest + 1] = m end
            backlog = rest
            break
        end
        local c1 = os.clock()
        if inWorld == nil and role == "guest" then
            if fromFrame or curLevel == nil then
                local okL, lv = pcall(levelName)
                inWorld = okL and lv == "VoyageWorld2"
            else
                inWorld = curLevel == "VoyageWorld2"
            end
        end
        -- Crash crumb (crumb.lua) before the handler and "klar" after it:
        -- one-off kinds get a line, the number streams only a count.
        local kind = msg[1]
        local crumbed = false
        if counted(msg) then crumb.count(kind) else crumbed = crumb.rx(kind, msg.from, #msg) end
        local ok, err = pcall(handle, msg, inWorld == true)
        if kind == "savecut" then cutQueued = false end
        if crumbed then crumb.close() end
        -- Folded (faults.lua), never parked: a dropped event would part the games.
        if not ok then faults.fold("m:" .. tostring(kind), "fel i " .. tostring(kind), err) end
        local name = "m:" .. tostring(kind)
        local k = sectionCost[name] or { sum = 0, max = 0 }
        local ms = (os.clock() - c1) * 1000
        k.sum, k.max = k.sum + ms, math.max(k.max, ms)
        sectionCost[name] = k
    end
    -- Host: the save for joining guests and its cut, only once this game
    -- has applied what coopnet already relayed to them (lobby.afterNet).
    if not fromFrame then
        local okC, errC = pcall(lobby.afterNet, #backlog == 0)
        if not okC then faults.fold("savecut", "överföringsfel", errC) end
    end
end

-- Guest: the boat is placed by the mod every frame, and in high waves the
-- guest bounced on the deck and died (2026-11-15). Fall damage while the
-- guest stands on a boat is cancelled (impact velocity set to zero) and logged.
local FALL_HOOK = "/Script/Voyage.VoyageCombatBlueprintFunctionLibrary:ApplyCharacterFalldamage"
local fallGuarded = false
local function armFallGuard()
    if fallGuarded or role ~= "guest" then return end
    fallGuarded = true
    local ok, err = pcall(RegisterHook, FALL_HOOK, function(_, character, velocity)
        pcall(function()
            local c = character:get()
            local p = localPC().Pawn
            if not (c and c:IsValid() and p and p:IsValid() and c:GetAddress() == p:GetAddress()) then return end
            local v = velocity:get()
            local onBoat = props.onBoat(c:K2_GetActorLocation())
            if onBoat then velocity:set({ X = 0, Y = 0, Z = 0 }) end
            dbg.log("fallskada: fart %.0f %.0f %.0f, på båten %s%s", v.X or 0, v.Y or 0, v.Z or 0, tostring(onBoat), onBoat and ", nollad" or "")
        end)
    end)
    if ok then dbg.log("fallskydd på båten: %s", "ok") else log("fallskydd på båten: %s", tostring(err)) end
end

-- name, function, error label, takes the time
local worldModules = {
    { "death", function() return death.tick() end, "död-fel" },
    { "pausemenu", function() return pausemenu.tick() end, "pausmeny-fel" },
    { "prog", function() return prog.tick() end, "progressions-fel" },
    { "inv", function(t) return inv.tick(t) end, "inventarie-fel", true },
    { "build", function() return build.tick() end, "bygge-fel" },
    { "weather", function() return weather.tick() end, "väder-fel" },
    { "ocean", function() return ocean.tick() end, "hav-fel" },
    { "anim", function() return anim.load() end, "anim-fel" },
    { "npc", function() return npc.tick() end, "npc-fel" },
    { "swarms", function() return swarms.tick() end, "svärm-fel" },
    { "boxes", function() return boxes.tick() end, "lådor-fel" },
    { "machines", function() return machines.tick() end, "maskin-fel" },
    { "repair", function() return repair.tick() end, "lagnings-fel" },
    { "vehicles", function() return vehicles.tick() end, "fordons-fel" },
    { "lamp", function() return lamp.tick() end, "lamp-fel" },
    { "phone", function() return phone.tick() end, "telefon-fel" },
    { "paint", function() return paint.tick() end, "färg-fel" },
    { "gear", function() return gear.tick() end, "utrustning-fel" },
    { "mapicons", function() return mapicons.tick() end, "karta-fel" },
    { "terminals", function() return terminals.tick() end, "terminal-fel" },
    { "peerinv", function() return peerinv.tick() end, "ryggsäck-fel" },
    { "peerpower", function() return peerpower.tick() end, "ström-fel" },
}
local WORLD_BUDGET = 4
local worldTurn, worldNext = 0, 0

-- The stream lane (P13): npc and vehicle positions go out every tick, after
-- the messages are in (ownership applied) and before the heavy parts, not
-- on those modules' turn in the rotation. On their turn the rate fell with
-- the length of the round (more players, more per-puppet work) and the
-- copies ran past their 0.10-0.15 s buffer and jumped. EVERY is 0.04, under
-- the 50 ms tick, so a tick that comes a little early is never skipped.
-- runs, gapMax: lane runs and the longest gap between two, per 5 s.
local lane = { EVERY = 0.04, last = -100, runs = 0, gapMax = 0 }

-- Lua's own heap (P4), so a log shows whether the stalls come from a large
-- live heap or from much garbage: sampled after every tick and frame (cheap,
-- no game call), logged with the 5 s diagnosis. The lowest value seen is about
-- the heap after a full collection. A drop of over 1 MB between two samples
-- is a major collection, and when that frame or tick took over 10 ms of Lua
-- it is counted as a stall the collector probably caused.
local heap = { low = math.huge, high = 0, last = nil, majors = 0, stalls = 0, stallMax = 0 }
local function sampleHeap(ms)
    local kb = collectgarbage("count")
    local h = heap
    if kb < h.low then h.low = kb end
    if kb > h.high then h.high = kb end
    if h.last and h.last - kb > 1024 then
        h.majors = h.majors + 1
        if ms > 10 then
            h.stalls = h.stalls + 1
            if ms > h.stallMax then h.stallMax = ms end
        end
    end
    h.last = kb
end
-- The frame's crash crumbs are marked and closed in boat.lua itself
-- (crumb.frameIn/frameOut): frameCost is skipped for a frame after a hitch.
boat.frameCost = sampleHeap

-- A full collection where the game stalls anyway (P4): a world left (the
-- loading screen) and the session over (back on the title screen). Never in
-- the join snapshot's handling, which already stalls the frame (P6).
local function collectAtSafePoint(why)
    local c0 = os.clock()
    local before = collectgarbage("count")
    collectgarbage("collect")
    dbg.log("minne: städat vid %s, %.1f -> %.1f MB på %.0f ms", why, before / 1024, collectgarbage("count") / 1024,
        (os.clock() - c0) * 1000)
end

local function tick()
    -- A new tick: the heavy-scan slot (slots.lua) is free again.
    slots.tick()
    -- The level once per tick (P11); every check below compares this.
    do
        local c0 = os.clock()
        local okL, lv = pcall(levelName)
        curLevel = okL and lv or nil
        local e = sectionCost["nivånamn"] or { sum = 0, max = 0 }
        local ms = (os.clock() - c0) * 1000
        e.sum, e.max = e.sum + ms, math.max(e.max, ms)
        sectionCost["nivånamn"] = e
    end
    timed("lobby", lobby.tick)
    timed("grafik", grafik.tick)
    timed("vänner", friends.tick)
    -- No level to be had: the tick stops here, as when each check asked it.
    if curLevel == nil then error("nivånamnet gick inte att läsa") end
    if curLevel == "Empty" then
        local okMenu, errMenu = pcall(menu.tick)
        if not okMenu then log("meny-fel: %s", tostring(errMenu)) end
    else
        friends.setActive(false)
    end
    spy.tick()
    timed("nät", pumpNet)
    if not role then return end
    if curLevel == "Empty" then
        local leftWorld = worldSince ~= nil
        if leftWorld then
            -- Left a world (the guest follows the host to a reload or another world):
            -- nothing of the old world carries over into the next one.
            early, earlyLast, earlyFullLogged, cutQueued = {}, {}, false, false
            props.reset() power.reset() drops.reset() doors.reset() ladders.reset() prog.reset() quests.reset()
            faults.reset() drift.worldLeft() hostset.worldLeft() slots.reset()
        end
        settledAt, calmSince, lastTickAt = nil, nil, nil
        -- GetRealTimeSeconds starts over with each world: with the old stamps kept, no own
        -- position was sent and the other's new ones were dropped as older (user 2026-11-27).
        lastPosSent = -100 posGate = gate.newPos() peers.worldLeft() lane.last = -100
        worldSince = nil posReady = false death.reset() inv.reset() build.reset() boat.reset() weather.reset() ocean.reset() swarms.reset() npc.reset() loading.reset() boxes.reset() machines.reset() repair.reset() vehicles.reset() lamp.reset() phone.reset() paint.reset() gear.reset() zap.reset() drone.reset() mapicons.reset() terminals.reset() peerinv.reset() peerpower.reset() hostlost.reset() notice.reset()
        if leftWorld then collectAtSafePoint("världsbyte") end
        return
    end
    worldSince = worldSince or realTime()
    updateSettle()
    timed("notis", notice.tick, realTime(), settledAt ~= nil and curLevel == "VoyageWorld2")
    if markerKey then
        markerKey = false
        local okM, errM = pcall(peers.toggleShowAll)
        if not okM then log("F6-fel: %s", tostring(errM)) end
    end
    timed("rapportnot", reportstate.tick)
    if role == "guest" and curLevel == "VoyageWorld2" then
        local since = realTime() - worldSince
        local p = localPC().Pawn
        -- Six seconds after settling (was a fixed 36 s), with the host's position in.
        local ready = (settledAt ~= nil and realTime() - settledAt >= 6 and peers.hostSeen() and p ~= nil and p:IsValid()) or since >= 120
        local okL, errL = timed("laddvy", loading.tick, realTime(), ready)
        if not okL then faults.fold("laddvy", "laddvy-fel", errL) end
    end
    if not settledAt then return end
    timed("värdkoll", hostlost.tick, true)
    if #early > 0 then
        dbg.log("gäst: %d meddelanden från laddningen hanteras nu", #early)
        for _, msg in ipairs(early) do
            if msg then backlog[#backlog + 1] = msg end
        end
        early, earlyLast = {}, {}
    end
    props.arm()
    boat.arm()
    pcall(build.arm)
    armFallGuard()
    doors.flush()
    timed("stegar", ladders.tick, realTime())
    timed("uppdrag", quests.tick, realTime())
    timed("moddar", mods.tick)
    timed("däck", refreshDeck)
    posReady = true
    -- Sent from the frame hook; here only when that has stopped running.
    if realTime() - lastPosSent > 0.1 then timed("pos", sendOwnPosition) end
    local laneT = realTime()
    if curLevel == "VoyageWorld2" and (laneT - lane.last >= lane.EVERY or laneT < lane.last) then
        local t = laneT
        if lane.last > 0 and t - lane.last > lane.gapMax then lane.gapMax = t - lane.last end
        lane.last, lane.runs = t, lane.runs + 1
        -- These and the parts below are folded (faults.lua) but never parked:
        -- they carry the core of the sync, and one that fails late in its
        -- run has still done its work before the error.
        local o1, e1 = timed("npc-ström", npc.sendStreams)
        if not o1 then faults.fold("npc-ström", "npc-fel", e1) end
        local o2, e2 = timed("fordon-ström", vehicles.sendOwned)
        if not o2 then faults.fold("fordon-ström", "fordons-fel", e2) end
    end
    local okProps, errProps = timed("props", props.tick)
    if not okProps then faults.fold("props", "props-fel", errProps) end
    local okDrops, errDrops = true, nil
    if curLevel == "VoyageWorld2" then okDrops, errDrops = timed("drops", drops.tick) end
    if not okDrops then faults.fold("drops", "drops-fel", errDrops) end
    local okPower, errPower = true, nil
    if curLevel == "VoyageWorld2" then okPower, errPower = timed("power", power.tick) end
    if not okPower then faults.fold("power", "power-fel", errPower) end
    timed("docka", peers.tick)
    if curLevel == "VoyageWorld2" then
        -- The world modules run in turn, as many as fit in WORLD_BUDGET ms
        -- this tick, starting where the last tick stopped. All in one tick,
        -- their scans coincided and the guest's frame stood still for 20-57 ms
        -- several times every 5 s (2026-11-17); now each waits a tick or two.
        -- The boat's state goes out every tick.
        local okBoat, errBoat = timed("boat", boat.tick)
        if not okBoat then faults.fold("boat", "båt-fel", errBoat) end
        local t0 = os.clock()
        local n = #worldModules
        for k = 0, n - 1 do
            if k > 0 and (os.clock() - t0) * 1000 > WORLD_BUDGET then break end
            local m = worldModules[(worldTurn + k) % n + 1]
            -- A module that has failed every run for a while is parked
            -- (faults.lua) and skipped here, but for a test run every
            -- PROBE_SECONDS: one that goes through runs again as before.
            local name = m[1]
            if faults.due(name) then
                local ok, err = timed(name, m[2], m[4] and realTime() or nil)
                faults.result(name, m[3], ok, err)
            end
            worldNext = (worldTurn + k + 1) % n
        end
        worldTurn = worldNext
        -- Ledger digests (drift.lua): no game call, a table walk a second;
        -- the host sends them every 10 s.
        timed("drift", drift.tick)
    end
    if role == "host" then
        local now = realTime()
        if now - lastPing >= 0.5 then
            lastPing = now
            pingSent = pingSent + 1
            net.send("ping", pingSent, string.format("%.3f", now))
        end
        timed("eko", latency.hostTick)
        -- The host settings' kick limits (ping, silence): numbers only.
        timed("värdval", hostset.hostTick)
    end
end

net.init(ioName)
peers.init(log, localPC, realTime, console, ioName)
-- F6: every other player's dot with name and distance, however far, until
-- F6 again (peers.lua). The key only sets a flag: the tick does the work in
-- the game thread.
if RegisterKeyBind and Key and Key.F6 then
    local okK, errK = pcall(RegisterKeyBind, Key.F6, function() markerKey = true end)
    if not okK then log("F6 gick inte att binda: %s", tostring(errK)) end
end
-- What "the other player's puppet" was while there was one: any one puppet
-- (the lowest slot). Modules reach every player through their .peers field.
local function anyPuppet() return (peers.any()) end
for _, m in ipairs({ doors, ladders, props, drops, power, lobby, friends, hostlost, menu, death, pausemenu, prog, inv, build, boat,
    weather, ocean, swarms, npc, loading, boxes, machines, repair, vehicles, lamp, phone, paint, gear, zap, drone, anim, mapicons,
    terminals, peerinv, peerpower, bugreport }) do
    m.peers = peers
end
mods.init(net, log, props, ioName)
log("laddad (%s), roll %s, sparplats %s, ansluter %s", ioName, tostring(cmdRole), tostring(slot), tostring(join))
doors.init(net, log)
ladders.init(net, log)
quests.init(net, log, localPC)
props.init(net, log, localPC, realTime)
drops.init(net, log, localPC, realTime, props)
local npcFrameAdded = false
local function setRole(r)
    role = r
    grafik.enter()
    bugreport.inWorld = true
    props.isHost = r == "host"
    mods.setRole(r)
    power.init(net, log, localPC, realTime, props, console, r == "host", anyPuppet)
    boat.init(net, log, localPC, realTime, r == "host")
    vehicles.init(net, log, localPC, realTime, boat)
    if not npcFrameAdded then npcFrameAdded = true boat.addFrame(function() timed("nät", pumpNet, true) end) boat.addFrame(function()
        if posReady and realTime() - lastPosSent >= POS_INTERVAL then timed("pos", sendOwnPosition) end
        peers.frame()
    end) boat.addFrame(function()
        -- A part of its own in boat.lua's per-frame log (P19): the drone's
        -- cost shows apart from the puppets'.
        local okDf, errDf = pcall(drone.frame)
        if not okDf then faults.fold("drönare", "drönare-fel", errDf) end
    end) boat.addFrame(npc.frame) boat.addFrame(props.frame) boat.addFrame(vehicles.frame) boat.addFrame(power.frame) end
    weather.init(net, log, localPC, realTime, props, console, r == "host")
    ocean.init(net, log, localPC, realTime, props, r == "host")
    swarms.init(net, log, localPC, realTime, r == "host", anyPuppet)
    doors.host = r == "host"
    npc.init(net, log, localPC, realTime, console, r == "host")
    boxes.init(net, log, localPC, realTime, props, r == "host")
    machines.init(net, log, localPC, realTime, props, boxes, r == "host")
    drops.machines = machines
    repair.init(net, log, localPC, realTime, props, boxes)
    terminals.init(net, log, realTime, boxes, props)
    -- Recording (F7) is a test bench tool: only with a role from the command line.
    log("roll: %s", r)
end
grafik.init(log, cmdline)
lobby.init(net, log, levelName, setRole, ioName, function() return curLevel end)
-- Back on the title screen after a session: the sync stops (a guest role left
-- on would, among other things, stop the swarm spawners in a singleplayer world).
-- Parked modules (faults.lua) run again in the next session's world: with the
-- role gone the tick no longer reaches the world-left reset.
lobby.onLeave = function() role = nil mods.setRole(nil) notice.reset() peers.clear() grafik.leave() faults.reset() latency.reset() overview.reset() drift.reset() hostset.reset() boxes.forget() slots.reset() collectAtSafePoint("sessionens slut") end
-- The session's players as lobby learns of them (the host from coopnet, a
-- guest from the host's roster). The overview takes the time it first saw
-- each one (by epoch: a new player in a freed slot starts at zero).
lobby.onPlayer = function(id, name, epoch) peers.ensure(id) peers.setName(id, name) overview.saw(id, epoch) drift.saw(id) end
-- What a player who has gone still has waiting here (a guest loading the
-- world, or the tick's backlog) is dropped before the modules forget it:
-- replayed afterwards it built that player's state up again, for an empty
-- slot or for the next one in it. The host's word that a crate is on that
-- player's back goes too.
local function fromLeaver(m, id)
    return m and (m.from == id or (m[1] == "onback" and m.from == net.HOST and tonumber(m[4]) == id))
end
lobby.onPlayerLeft = function(id)
    id = tonumber(id)
    if id then
        for i, m in ipairs(early) do
            if fromLeaver(m, id) then early[i] = false end
        end
        local keep = {}
        for _, m in ipairs(backlog) do
            if not fromLeaver(m, id) then keep[#keep + 1] = m end
        end
        backlog = keep
        latency.forget(id)
        overview.forget(id)
        drift.forget(id)
        hostset.forget(id)
        boxes.forget(id)
    end
    peers.remove(id)
end
-- The host's save for this guest is being made (lobby.lua savecut): what
-- was kept while waiting for the world is in it. Replayed after loading, a
-- drop made a second copy and a socket switched twice. Emptied whole, the
-- poses too: one kept without the rest or letgo before it never ends.
lobby.onSaveCut = function()
    local n = 0
    for _, m in ipairs(early) do if m then n = n + 1 end end
    early, earlyLast, earlyFullLogged = {}, {}, false
    log("gäst: värdens sparning för oss börjar, %d sparade meddelanden kastas (de finns i världsfilen)", n)
end
lobby.onDropped = function() hostlost.hostBye() end
lobby.onLinkLost = function() hostlost.linkLost() end
lobby.onLinkEvent = function(slot, why) overview.linkLost(slot, why) end
friends.init(net, log, lobby, ioName)
hostlost.init(log, localPC, lobby)
menu.init(lobby, log, localPC, friends)
death.init(log, localPC, anyPuppet)
pausemenu.init(log, localPC, lobby)
notice.init(log, localPC)
bugreport.init(log)
faults.init(log)
latency.init(net, log)
-- The host's link states and times in the session go out with its round
-- trip table; a guest's own link is judged by how long the host is silent.
overview.init(net, lobby, function() return hostlost.since() end)
latency.extra = overview.wire
-- The ledgers drift.lua folds; it makes no game call of its own.
drift.init(net, log, {
    build = build.ledger, doors = doors.ledger, machines = machines.ledger,
    idsReady = function() return props.idsReady() end,
})
-- After lobby (it sets lobby.playerLimit) and drift (it sets drift.hints).
hostset.init(net, log, lobby, ioName)
reportstate.init(localPC, peers, function() return role end, levelName)
prog.init(net, log, localPC, realTime, lobby, ioName)
inv.init(log, localPC, lobby, ioName, props)
build.init(net, log, realTime, props, console, localPC)
npc.peer = anyPuppet
npc.boats = boat.list
loading.init(log, localPC, console)
mapicons.init(net, log, realTime)
peerinv.init(net, log, localPC, realTime, boxes, console, anyPuppet)
boxes.skip = peerinv.isPuppetBox
peerpower.init(net, log, localPC, realTime, anyPuppet, peerinv, text, console)
lamp.init(net, log, localPC, realTime, console, anyPuppet)
phone.init(net, log, realTime, function() return role == "host" end)
anim.init(net, log, realTime)
anim.stateOf = function(id) local q = peers.find(id) return q and q.anim end
peers.seated = function(id) return vehicles.peerSeated(id) end
paint.init(net, log, realTime, function() return role == "host" end)
gear.init(net, log, localPC, realTime, anyPuppet)
-- The character even while driving: from the boat pawn the paint and gear came out
-- empty and the list was sent anew at every turn at the helm (pcall log 2026-11-19).
gear.body = function()
    local p = localPC().Pawn
    if not (p and p:IsValid()) then return p end
    ownBody(p)
    local c = ownCharPath and StaticFindObject(ownCharPath)
    return (c and c:IsValid()) and c or p
end
zap.init(net, log, localPC, realTime)
drone.init(net, log, localPC, realTime)
power.setPuppetSocket(peerpower.socketPath)
-- peerpower finds the cables at the players' bodies in power.lua's poll (P8).
peerpower.setCableIndex(power.bodyCables)
ExecuteInGameThread(function() pcall(peers.removeOld) end)

-- Test bench hook: Mods/CoopSync/test_<role>.lua runs once per (re)load on the
-- game thread with access to the helpers below.
Coop = {
    log = log, net = net, localPC = localPC, console = console,
    puppet = anyPuppet, peers = peers,
    -- For timing tests (testbank/motor/mikro.lua).
    sendOwnPosition = sendOwnPosition, placePuppet = peers.frame, refreshDeck = refreshDeck,
    spy = spy,
    props = props,
    drops = drops,
    power = power,
    lobby = lobby,
    death = death,
    boat = boat,
    world = function() return localPC():GetWorld() end,
    boxes = boxes,
    machines = machines,
    repair = repair,
    vehicles = vehicles,
    lamp = lamp,
    phone = phone,
    peerpower = peerpower,
    grafik = grafik,
}
-- Test engine: testbank2.ps1 kör drops io/<role>/cmd.lua into the running game
-- and waits for io/<role>/svar.txt. Runs in the live Lua state instead of
-- reloading the mod, which crashes once global hooks are registered.
local CMD_FILE = "ue4ss/Mods/CoopSync/io/" .. ioName .. "/cmd.lua"
local REPLY_FILE = "ue4ss/Mods/CoopSync/io/" .. ioName .. "/svar.txt"
local cmd = nil
local cmdCheck = 0
function Coop.say(fmt, ...)
    if not cmd then return end
    local line = select("#", ...) > 0 and string.format(fmt, ...) or tostring(fmt)
    cmd.out[#cmd.out + 1] = line
    dbg.log("kör: %s", line)
end
function Coop.done(err)
    if not cmd then return end
    cmd.out[#cmd.out + 1] = err and ("KLAR fel: " .. tostring(err)) or "KLAR ok"
    local tmp = REPLY_FILE .. ".tmp"
    local f = io.open(tmp, "w")
    if f then
        f:write(table.concat(cmd.out, "\n"), "\n")
        f:close()
        os.remove(REPLY_FILE)
        os.rename(tmp, REPLY_FILE)
    end
    cmd = nil
end
function Coop.wait(ms)
    if cmd then cmd.waiting, cmd.deadline = true, os.clock() + (ms or 120000) / 1000 end
end
function Coop.after(ms, fn)
    local token = cmd
    ExecuteInGameThreadWithDelay(ms, function()
        if cmd ~= token then return end
        local ok, err = pcall(fn)
        if not ok then Coop.done(err) end
    end)
end
local function pollCommand()
    if cmd then
        if cmd.waiting and os.clock() > cmd.deadline then Coop.done("tidsgräns") end
        return
    end
    local f = io.open(CMD_FILE, "r")
    if not f then return end
    local src = f:read("a")
    f:close()
    os.remove(CMD_FILE)
    cmd = { out = {} }
    local chunk, err = load(src, "=cmd")
    local ok, res = false, err
    if chunk then ok, res = pcall(chunk) end
    if not ok then Coop.done(res)
    elseif cmd and not cmd.waiting then
        if res ~= nil then Coop.say("retur: %s", tostring(res)) end
        Coop.done()
    end
end

ExecuteInGameThreadWithDelay(3000, function()
    local path = "ue4ss/Mods/CoopSync/test_" .. ioName .. ".lua"
    local f = io.open(path, "r")
    if not f then return end
    f:close()
    local ok, err = pcall(dofile, path)
    if ok then dbg.log("test_%s.lua: %s", ioName, "ok") else log("test_%s.lua: %s", ioName, tostring(err)) end
end)

local tickErrors = 0
-- The whole loop runs on the game thread: LoopAsync touched the Lua state from
-- its own thread while game-thread hooks ran in it, and the Lua GC crashed.
local tickCost = { at = os.time(), n = 0, sum = 0, max = 0 }
LoopInGameThreadWithDelay(50, function()
    cmdCheck = cmdCheck + 1
    if cmdCheck >= 10 then
        cmdCheck = 0
        local okc, errc = pcall(pollCommand)
        if not okc then log("kör-fel: %s", tostring(errc)) cmd = nil end
    end
    local c0 = os.clock()
    local ok, err = pcall(tick)
    -- What the tick sent out to coopnet now (net.lua buffers the lines),
    -- and what it logged to disk.
    pcall(net.flush)
    pcall(flushLog)
    -- The tick got through: its crumbs (crumb.lua) are closed with an "ok".
    pcall(crumb.done, "tick")
    local ms = (os.clock() - c0) * 1000
    tickCost.n, tickCost.sum = tickCost.n + 1, tickCost.sum + ms
    if ms > tickCost.max then tickCost.max = ms end
    sampleHeap(ms)
    if os.time() - tickCost.at >= 5 then
        -- The heavy-scan slots (slots.lua): how many ran, waited and ran
        -- beside another; nil when none asked (not in a world). Asked either
        -- way: it starts its counters over.
        local slotDiag = slots.diag()
        -- The routine lines below only with debug output on (dbg.lua): no
        -- formatting for nothing; the counters start over either way.
        if dbg.on then
            local parts = {}
            for name, e in pairs(sectionCost) do
                if e.sum / tickCost.n > 0.3 or e.max > 5 then parts[#parts + 1] = string.format("%s %.1f/%.0f", name, e.sum / tickCost.n, e.max) end
            end
            if slotDiag then parts[#parts + 1] = slotDiag end
            dbg.log("diagnos: modens tick %.1f ms snitt, %.1f ms max (%d tick) %s", tickCost.sum / tickCost.n, tickCost.max, tickCost.n, table.concat(parts, ", "))
        end
        sectionCost = {}
        -- The errors counted, not logged, in these 5 s (faults.lua).
        local reps = faults.repeats()
        if reps then log("diagnos: upprepade fel: %s", reps) end
        -- The stream lane (P13): how often it ran, its longest gap, the lines it sent.
        if dbg.on and lane.runs > 0 then
            -- glesade: steps the distance tiers (tiers.lua) skipped for far objects.
            dbg.log("diagnos: strömmar %d körningar, längsta glapp %.0f ms, %d npc- och %d fordonsrader, glesade %d npc och %d fordon",
                lane.runs, lane.gapMax * 1000, npc.lines or 0, vehicles.lines or 0, npc.thinned or 0, vehicles.thinned or 0)
        end
        lane.runs, lane.gapMax = 0, 0
        npc.lines, vehicles.lines, npc.thinned, vehicles.thinned = 0, 0, 0, 0
        tickCost = { at = os.time(), n = 0, sum = 0, max = 0 }
        -- The heap (P4) and the stream lines coalesced away after a hitch (P10):
        -- a pos gap in peers.lua's log right after such a burst is no loss.
        local h = heap
        if dbg.on then dbg.log("minne: %.1f MB nu, lägst %.1f, högst %.1f, %d stora städningar, %d stopp över 10 ms (längsta %.0f ms), %d rader sammanslagna",
            (h.last or 0) / 1024, (h.low < math.huge and h.low or 0) / 1024, h.high / 1024, h.majors, h.stalls, h.stallMax,
            net.coalesced) end
        heap = { low = math.huge, high = 0, last = h.last, majors = 0, stalls = 0, stallMax = 0 }
        net.coalesced = 0
        if os.time() - hookLogAt >= 60 then
            if dbg.on then
                local list = {}
                for name, n in pairs(hookCalls) do list[#list + 1] = { name = name, n = n } end
                table.sort(list, function(a, b) return a.n > b.n end)
                local top = {}
                for i = 1, math.min(8, #list) do top[i] = string.format("%s %d", list[i].name, list[i].n) end
                if #top > 0 then dbg.log("diagnos: krokar senaste %d s: %s", os.time() - hookLogAt, table.concat(top, ", ")) end
            end
            hookCalls, hookLogAt = {}, os.time()
        end
    end
    if not ok then
        tickErrors = tickErrors + 1
        if tickErrors <= 5 or tickErrors % 1000 == 0 then log("tick-fel #%d: %s", tickErrors, tostring(err)) end
    end
end)

if not cmdRole then lobby.startCoopnet() end
lobby.fromCommandLine(cmdRole, slot, join, hostWorld)
