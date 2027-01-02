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

-- The mod's own loader for its modules (modload.lua), before the first
-- require: with UE4SS's, every line number of a module is one too high.
-- Without the file everything loads as before.
do
    local f = loadfile("ue4ss/Mods/CoopSync/Scripts/modload.lua")
    local ok, m = false, nil
    if f then ok, m = pcall(f) end
    if ok and type(m) == "table" then
        package.loaded.modload = m
        m.install()
    end
end

-- The garbage collector, in small portions (heap.lua).
local heap = require("heap")
heap.start()

-- How often each hook the mod registers fires (todo 6: what the hooks cost):
-- the busiest are logged once a minute.
-- Each call also names the hook in the crash crumbs (crumb.hookIn/hookOut):
-- a crash in a hook left only "bildruta: klar" (user 2026-12-13).
local hookCalls, hookLogAt = {}, os.time()
local hookCrumb = require("crumb")
local rawRegisterHook = RegisterHook
local function crumbed(tag, fn)
    return function(...)
        hookCrumb.hookIn(tag)
        local r = table.pack(pcall(fn, ...))
        hookCrumb.hookOut(tag)
        if not r[1] then error(r[2], 0) end
        return table.unpack(r, 2, r.n)
    end
end
RegisterHook = function(name, fn, post, ...)
    local short = tostring(name):match("([^%.]+)$") or tostring(name)
    local pre = crumbed(short, fn)
    local counted = function(...)
        hookCalls[short] = (hookCalls[short] or 0) + 1
        return pre(...)
    end
    -- No post callback: called with two arguments, as before (UE4SS counts them).
    if post == nil and select("#", ...) == 0 then return rawRegisterHook(name, counted) end
    if type(post) == "function" then post = crumbed(short .. " (after)", post) end
    return rawRegisterHook(name, counted, post, ...)
end

-- Before native.lua, which puts its own StaticFindObject in place.
local nullguard = require("nullguard")
local UEHelpers = require("UEHelpers")
local net = require("net")
local spy = require("spy")
local doors = require("doors")
local ladders = require("ladders")
local quests = require("quests")
local props = require("props")
local drops = require("drops")
local power = require("power")
local cableload = require("cableload")
local lobby = require("lobby")
local hostupdate = require("hostupdate")
local friends = require("friends")
local hostlost = require("hostlost")
local menu = require("menu")
local death = require("death")
local pausemenu = require("pausemenu")
local mpwindow = require("mpwindow")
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
local shots = require("shots")
local zap = require("zap")
local assets = require("assets")
local drone = require("drone")
local anim = require("anim")
local mapicons = require("mapicons")
local terminals = require("terminals")
local rocket = require("rocket")
local npcfx = require("npcfx")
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
-- The guest's loading buffer and the tick's backlog (inbox.lua).
local inbox = require("inbox")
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
-- An error line is flushed at once, so it is on disk if the game goes down
-- right after it.
local logFile, logDirty = nil, false
-- The mod's log (log.lua): every module writes through it, this file is
-- where its lines end up.
local log = require("log")

local function flushLog()
    if not (logDirty and logFile) then return end
    logDirty = false
    if not logFile:flush() then
        logFile:close()
        logFile = nil
    end
end

-- One line to the UE4SS console (log.ascii: the text console cannot show
-- UTF-8) and to the log file (UTF-8).
log.sink = function(level, fmt, ...)
    local line = log.line(level, fmt, ...)
    print("[CoopSync] " .. log.ascii(line) .. "\n")
    if not logFile then
        logFile = io.open(logPath, "a")
        if logFile then logFile:setvbuf("full", 16384) end
    end
    if logFile and logFile:write(os.date("%H:%M:%S "), line, "\n") then
        logDirty = true
        if level == "error" then flushLog() end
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
            rawPcall(log.error, "pcall error %s: %s", site, log.errorLine((...)))
        end
    end
    return ok, ...
end
function pcall(f, ...) return pcallDone(rawPcall(f, ...)) end
-- Said once when the mod's own loader (modload.lua) loaded nothing: whoever
-- reads a line number in this log has to know it.
if not (package.loaded.modload and package.loaded.modload.own > 0) then
    log.warn("modules: loaded by UE4SS's loader, not the mod's own; line numbers of every file but main.lua are one too high in this log")
end


-- UEHelpers.GetPlayerController can return another player's controller, so
-- everything keys off the local one.
-- FindAllOf walks the whole object array, and every module asks for the
-- controller several times a tick (the boat once a frame), so it is cached.
-- The closures are made once: every module asks for the controller several times
-- a tick, and each of these pcall closures was short-lived garbage in the loop.
-- In a block, for the same 200-local limit as log.
local localPC
do
    -- A hold (native.hold): the old world's controller is freed while a new
    -- map loads, and the first tick after asked IsValid of it (freed memory).
    local cachedPC, cachedPCAt = nil, -100
    local function pcIsLocal(pc) return pc:IsValid() and pc:IsLocalController() end
    localPC = function()
        local t = os.clock()
        local native = require("native")
        if cachedPC and t - cachedPCAt < 2 then
            local pc = native.held(cachedPC)
            if pc then return pc end
        end
        cachedPCAt = t
        for _, pc in ipairs(FindAllOf("PlayerController") or {}) do
            local ok, isLocal = pcall(pcIsLocal, pc)
            if ok and isLocal then cachedPC = native.hold(pc) return pc end
        end
        cachedPC = nil
        return UEHelpers.GetPlayerController()
    end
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
-- The own body went out up to 30 times a second also with every other player
-- far away, and the host passes each line on to all of them. With the nearest
-- other player past tiers.lua's first tier (40 m) the interval grows with the
-- distance, to POS_FAR_STEP times at most: 0.13 s, inside the 0.16 s the
-- others play this player back behind (rt.lua's BASE), so nothing is guessed
-- ahead for it; past 60 m they move the puppet 10 times a second anyway
-- (peers.lua's LOD_HZ). Not while flying the drone: it may be right in front
-- of somebody while the body is far.
local POS_FAR_STEP = 4
local posStep = 1
local posTiers = require("tiers")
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
                log.debug("boat bounds %s: %.0f x %.0f x %.0f", key, r.X, r.Y, r.Z)
                return
            end
        end
    end
end

local function deckPosition(pawn)
    pcall(measureBoat)
    if boat.isBoat(pawn) then
        boat.standing = "driving"   -- for the boat's diagnosis line
        -- At the wheel: where the game put the driver on this boat (it rides
        -- mounted, bMountCharacterWithVehicle). The place kept from walking
        -- was sent instead, and the others saw the driver standing where they
        -- had taken the wheel from, not at it (user 2026-12-17).
        local okD, d = pcall(function() return pawn:GetDriver() end)
        if okD and d and d:IsValid() then
            local dl = d:K2_GetActorLocation()
            local rel = UEHelpers.GetKismetMathLibrary():InverseTransformLocation(pawn:GetTransform(), dl)
            onDeck = { key = boat.keyOf(pawn), x = rel.X, y = rel.Y, z = rel.Z,
                yaw = d:K2_GetActorRotation().Yaw - pawn:K2_GetActorRotation().Yaw }
            return onDeck
        end
        if onDeck and onDeck.key == boat.keyOf(pawn) then return onDeck end
        return nil
    end
    -- pawn:GetMovementBase() is not callable here (UE4SS), so the base was
    -- never seen and the bounds below decided alone (2026-11-16).
    -- Only a character stands on something. The camera drone is a vehicle
    -- pawn without a CharacterMovement; asked all the same, it wrote a pcall
    -- error line (host's log 2026-12-20, 00:40:28). With no base the bounds
    -- below decide, as they did after that error.
    local okB, base = pcall(function()
        if not pawn:IsA(StaticFindObject("/Script/Engine.Character")) then return nil end
        return pawn.CharacterMovement:GetMovementBase()
    end)
    local owner = okB and base and base:IsValid() and base:GetOwner()
    local ownerClass = owner and require("alive").class(owner)
    local baseName = ownerClass and (ownerClass .. "/" .. base:GetFName():ToString()) or "-"
    boat.standing = ownerClass and baseName or "none"   -- for the boat's diagnosis line
    -- An elevator's floor is ridden like a deck (doors.lua, liftKey).
    local lift = owner and owner:IsValid() and doors.liftKey(owner) or nil
    -- The deck may be a module actor attached to the boat.
    for _ = 1, 5 do
        if not (owner and owner:IsValid()) or boat.isBoat(owner) then break end
        owner = owner:GetAttachParentActor()
    end
    local l = pawn:K2_GetActorLocation()
    local how = "ground"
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
                    owner, how = b, "within the boat"
                    break
                end
            end
        end
    end
    -- Logged when the boat (or none) changes, not every step between stairs and floors.
    local standing = owner and (boat.keyOf(owner) .. " (" .. how .. ")") or lift and "an elevator" or "no boat"
    if baseName ~= lastBaseName then
        lastBaseName = baseName
        -- Each kind of ground once per game run (debug): what a player can ride
        -- (a lift, a platform) shows here by its class.
        local kind = baseName:match("^[^/]+")
        if kind and not seenBases[kind] then
            seenBases[kind] = true
            log.debug("new ground: %s (mobility %s)", baseName, tostring(okB and base and base:IsValid() and base.Mobility))
        end
        if standing ~= lastStanding then log.debug("standing on %s -> %s", baseName, standing) end
        lastStanding = standing
    end
    if not owner then
        -- The key only: the place on the elevator is worked out at each send.
        onDeck = lift and { key = lift, x = 0, y = 0, z = 0, yaw = 0 } or nil
        return onDeck
    end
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
    if not okD then log.error("deck error: %s", tostring(d)) end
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
        log.debug("deck measurement: %d samples, largest jump old %.1f cm, via base %.1f cm, ice highest %.1f cm, without base %d",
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
    -- An elevator: its actor, and its moving floor as the frame.
    local b, floor
    if doors.isLift(deckKey) then b, floor = doors.liftOf(deckKey) else b = boat.get(deckKey) end
    if not b then return nil end
    -- The character's location can be a frame behind the boat's (whichever moved last
    -- this frame), so at speed the puppet slid back and forth (user 2026-11-18). The
    -- location relative to the deck it stands on is saved together with the character.
    local bt = xform.read(floor and floor:K2_GetComponentToWorld() or b:GetTransform(), boatTf)
    local rel, based, boatYaw
    if bt then
        rel, based, boatYaw = onDeckLua(pawn, b, bt, l)
    elseif floor then
        rel = UEHelpers.GetKismetMathLibrary():InverseTransformLocation(floor:K2_GetComponentToWorld(), l)
        boatYaw = floor:K2_GetComponentRotation().Yaw
    else
        rel, based, boatYaw = onDeckKml(pawn, b, l)
    end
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
-- The character found by ownCharPath, kept instead of a StaticFindObject per
-- send while the drone flies (P25): a hold (native.hold), since a world change
-- frees it and IsValid on freed memory is a crash. And the vehicle pawn class,
-- looked up once.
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
            if not bodyIsPawn then log.debug("own pawn %s: sending character position instead", cls) end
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
    local native = require("native")
    local c = native.held(ownChar)
    if c then return c end
    c = ownCharPath and StaticFindObject(ownCharPath) or nil
    ownChar = native.hold(c)
    if ownChar then return c end
    return pawn
end

local function sendOwnPosition()
    local pawn = localPC().Pawn
    if not (pawn and pawn:IsValid()) then return end
    -- Where a slow call goes (pos took 465 ms once, 2026-12-12): the steps'
    -- times, logged only when the whole took more than POS_SLOW_MS.
    local pt = { os.clock() }
    local own = pawn
    local driver
    pawn, driver = ownBody(pawn)
    local flying = own ~= pawn and drone.isDrone(own)
    if flying then
        local okDr, errDr = pcall(drone.send, own)
        if not okDr then log.error("drone send error: %s", tostring(errDr)) end
    else
        drone.stopped()
    end
    local l = pawn:K2_GetActorLocation()
    local r = pawn:K2_GetActorRotation()
    pt[2] = os.clock()
    local okD, d = pcall(onDeckNow, pawn, l, r)
    pt[3] = os.clock()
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
    -- The aim (fields 18-19, anim.aim).
    local aimP, aimY
    if okF then aimP, aimY = anim.aim(ai) end
    pt[4] = os.clock()
    -- The line is built every frame but sent only when the pose changed
    -- (gate.lua, P14): still, one line every 0.25 s instead of 30 a second.
    local e = posPose
    local deck = okD and d or nil
    if deck then
        e.x, e.y, e.z, e.yaw, e.key = deck.x, deck.y, deck.z, deck.yaw, deck.key
        if okF then
            gate.put(posGate, st, f1(l.X), f1(l.Y), f1(l.Z), f1(r.Yaw), deck.key, f1(deck.x), f1(deck.y), f1(deck.z), f1(deck.yaw), a1, a2, a3, a4, a5, aimP or "", aimY or "")
        else
            gate.put(posGate, st, f1(l.X), f1(l.Y), f1(l.Z), f1(r.Yaw), deck.key, f1(deck.x), f1(deck.y), f1(deck.z), f1(deck.yaw))
        end
    else
        e.x, e.y, e.z, e.yaw, e.key = l.X, l.Y, l.Z, r.Yaw, ""
        -- Folded (faults.lua): this runs every frame.
        if not okD then faults.fold("deck", "deck error", d) end
        if okF then
            gate.put(posGate, st, f1(l.X), f1(l.Y), f1(l.Z), f1(r.Yaw), "", "", "", "", "", a1, a2, a3, a4, a5, aimP or "", aimY or "")
        else
            gate.put(posGate, st, f1(l.X), f1(l.Y), f1(l.Z), f1(r.Yaw))
        end
    end
    e.wx, e.wy, e.wz = l.X, l.Y, l.Z
    -- The receivers' interpolation delay (interp.lua) needs this player's place.
    peers.setSelf(l.X, l.Y, l.Z)
    posStep = flying and 1 or posTiers.step(peers.selfNearest2(), POS_FAR_STEP)
    if okF then e.g1, e.g2, e.g3, e.g4, e.g5 = a1, a2, a3, a4, a5 else e.g1, e.g2, e.g3, e.g4, e.g5 = nil, nil, nil, nil, nil end
    e.g6, e.g7 = aimP, aimY
    local send, preroll = gate.pos(posGate, e, lastPosSent)
    gate.emit(posGate, net.send, "pos", send, preroll)
    pt[5] = os.clock()
    -- Montages only: the gait goes with pos (P15). The anim instance read for
    -- the gait above is passed on, not looked up a second time.
    if isChar then
        local okN, errN = pcall(anim.send, pawn, ai)
        if not okN then faults.fold("anim-send", "anim send error", errN) end
    end
    pt[6] = os.clock()
    zap.frame()
    pt[7] = os.clock()
    if (pt[7] - pt[1]) * 1000 >= 50 then
        local function ms(a, b) return (pt[b] - pt[a]) * 1000 end
        log.debug("pos slow: %.0f ms (body/drone %.0f, deck %.0f, gait %.0f, send %.0f, montage %.0f, lightning %.0f)",
            ms(1, 7), ms(1, 2), ms(2, 3), ms(3, 4), ms(4, 5), ms(5, 6), ms(6, 7))
        if ms(6, 7) >= 20 then log.debug("pos slow, lightning parts: %s", zap.slowInfo()) end
    end
    local now = os.time()
    -- Only for the debug log (log.lua): the peers' positions are read just for it.
    if log.debugOn and now - lastPosLog >= 5 then
        lastPosLog = now
        local parts = {}
        peers.each(function(id, actor)
            local q = actor:K2_GetActorLocation()
            parts[#parts + 1] = string.format("%d: %.0f %.0f %.0f", id, q.X, q.Y, q.Z)
        end)
        log.debug("me %.0f %.0f %.0f | puppets %s", l.X, l.Y, l.Z, #parts > 0 and table.concat(parts, ", ") or "-")
    end
end

-- Echo test: the host pings, each guest answers, latency.lua keeps the round
-- trip per guest and sends the table to everyone.
local pingSent, lastPing = 0, 0

local worldSince
-- The level name, read once at the top of each tick (P11): the tick asked it
-- ten times, each four game calls. Nil before the first tick.
local curLevel
-- The guest keeps the other players' lines until its own world has settled
-- (inbox.lua: early, keepEarly, release).
-- The world counts as settled once it has run calmly: at least SETTLE_MIN s in,
-- the own pawn there, and no tick later than HITCH for CALM_SECONDS (a world
-- still streaming in stalls the game). Never later than SETTLE_MAX, the fixed
-- 30 s used before (2026-11-21): a fast computer gets in sooner, a slow one
-- still waiting on streaming waits as before.
-- SETTLE_MIN was 15: all eight loads of a session settled after exactly
-- 15.0 s "calm for 5 s" (reports 20261214), so the fixed wait decided and
-- not the world, which had run without a hitch since second 10 at the
-- latest. 8: a hitch later than second 3 still moves the moment (the calm
-- window starts over), so a world that is still streaming waits as before;
-- the log says when the last hitch was, to see whether less would do.
local SETTLE_MIN, SETTLE_MAX, CALM_SECONDS, HITCH = 8, 30, 5, 0.15
local settledAt, calmSince, lastTickAt
local lastHitchAt
local function updateSettle()
    if settledAt then return end
    local t = realTime()
    if lastTickAt and t - lastTickAt > HITCH then calmSince, lastHitchAt = nil, t - worldSince end
    lastTickAt = t
    calmSince = calmSince or t
    local since = t - worldSince
    local p = localPC().Pawn
    local pawnOk = p ~= nil and p:IsValid()
    if since >= SETTLE_MAX or (since >= SETTLE_MIN and pawnOk and t - calmSince >= CALM_SECONDS) then
        settledAt = t
        log("world settled after %.1f s (%s; last hitch %s)", since, since >= SETTLE_MAX and "longest wait" or "calm for " .. CALM_SECONDS .. " s",
            lastHitchAt and string.format("at %.1f s", lastHitchAt) or "none")
        -- The title window's mouse could stay over the game after a join: the
        -- cursor showed and the mouse did not turn the view (upstream 0.2.75).
        -- Not while something is open that the player needs it for, and not at
        -- the host, who did not join and may have a game window open by now.
        pcall(function()
            local pc = localPC()
            if role == "host" or not pc.bShowMouseCursor or mpwindow.isOpen() or pausemenu.isOpen() or death.screenOpen() then return end
            pc.bShowMouseCursor = false
            StaticFindObject("/Script/UMG.Default__WidgetBlueprintLibrary"):SetInputMode_GameOnly(pc, false)
            log("the menu's mouse cursor was still on, taken away")
        end)
    end
end

-- inWorld: the level is VoyageWorld2, read once per batch of messages by the
-- caller (pumpNet), not here: levelName is four game calls, and a guest takes
-- in 300-400 lines a second with seven other players (P11).
local function guestSettled(inWorld)
    return worldSince ~= nil and settledAt ~= nil and inWorld
end

local function handle(msg, inWorld)
    if msg[1] == "mouse" then pcall(death.mouse, msg) pcall(pausemenu.mouse, msg) pcall(mpwindow.mouse, msg) pcall(require("chat").mouse, msg) end
    -- coopnet's own lines have no sender. Only the host's own lines show that
    -- the host is alive: its coopnet goes on passing the other guests' lines
    -- while its game hangs.
    if msg.from == net.HOST then hostlost.heard() end
    if msg[1] == "hostbye" then
        if msg.from == net.HOST and role == "guest" then hostlost.hostBye() end
        pcall(lobby.handle, msg)
        return
    end
    -- coopnet never hands a game its own lines; one that claims to be from
    -- this game's slot is dropped before any module sees it.
    if msg.from and msg.from == net.me then return end
    -- The host is another build and offers its copy (hostupdate.lua): nothing
    -- else it says is for this one.
    if hostupdate.handle(msg) or (msg.from and hostupdate.active()) then return end
    -- The world chat (worldchat.lua) before anything asks for a role: it works playing alone too.
    if require("worldchat").handle(msg) then return end
    if bugreport.handle(msg) or menu.handle(msg) or friends.handle(msg) or lobby.handle(msg) or require("modsync").handle(msg) then return end
    -- The host's round trip table only stores numbers: taken before the role
    -- and the settled world, so a guest still joining or loading sees the
    -- others' values in its player list (never kept in early). The same line
    -- carries the host's link states and times in the session (overview.lua).
    if msg[1] == "pings" then latency.apply(msg) overview.apply(msg) return end
    -- The host's settings (hostset.lua): only values, taken at once like the
    -- table above, so a guest still loading the world already has them.
    if msg[1] == "hset" then hostset.apply(msg) return end
    if not role then return end
    -- What a player writes (chat.lua): only text, taken at once, so a guest still
    -- loading reads it once it is there.
    if require("chat").handle(msg) then return end
    if role == "guest" and not guestSettled(inWorld) then
        inbox.keepEarly(msg)
        return
    end
    -- The host has left its world: what the guests sent while the title screen loaded is
    -- about things the game has freed. A battery a guest carried was moved, and the
    -- host's game crashed (upstream 0.2.93, bench 2026-12-25).
    if role == "host" and not inWorld then return end
    -- The host's ledger digests (drift.lua): after the settle gate, a guest
    -- still loading has nothing to compare (and inbox.lua's EARLY_SKIP drops them).
    if msg[1] == "sum" then drift.apply(msg) return end
    -- The repair of a drifted domain (drift.lua): asked by a guest, sent by the host.
    if msg[1] == "heal" then drift.healAsked(msg) return end
    if msg[1] == "healset" then drift.healSet(msg) return end
    -- Positions, pings and pongs are what the games send most (30 positions a
    -- second from each player), and they used to be looked for only after the
    -- module handlers had been asked (upstream 0.2.43). No module handles these.
    local kind = msg[1]
    if kind == "pos" then
        peers.onPos(msg)
        return
    end
    if kind == "ping" then
        if role == "guest" and msg.from == net.HOST then net.sendHost("pong", msg[3], msg[4], net.stateTop()) end
        return
    end
    if kind == "pong" then
        if role == "host" then
            -- Per sender: averaged over all guests, one lagging player hid among
            -- the others. latency.pong drops answers to a stamp of the world
            -- before (realTime starts over with each world).
            local stamp = tonumber(msg[4])
            net.heardTop(tonumber(msg[5]))
            if stamp then latency.pong(msg.from, (realTime() - stamp) * 1000) end
        end
        return
    end
    if doors.handle(msg) or ladders.handle(msg) or quests.handle(msg) or swarms.handle(msg) or props.handle(msg) or drops.handle(msg) or paint.handle(msg) or gear.handle(msg) or shots.handle(msg) or zap.handle(msg) or drone.handle(msg) or power.handle(msg) or mods.handle(msg) or prog.handle(msg) or build.handle(msg) or boat.handle(msg) or weather.handle(msg) or npc.handle(msg) or boxes.handle(msg) or machines.handle(msg) or repair.handle(msg) or vehicles.handle(msg) or lamp.handle(msg) or phone.handle(msg) or terminals.handle(msg) or rocket.handle(msg) or npcfx.handle(msg) or peerinv.handle(msg) or peerpower.handle(msg) or anim.handle(msg) or ocean.handle(msg) or require("waves").handle(msg) or require("bolts").handle(msg) or require("seamines").handle(msg) or require("zone").handle(msg)
        or require("hoop").handle(msg) or require("cdoors").handle(msg) or require("pingmark").handle(msg) or require("placed").handle(msg) or require("mounted").handle(msg) or require("layview").handle(msg) or require("sigsync").handle(msg) or require("scans").handle(msg) or require("questlogic").handle(msg) or require("uplink").handle(msg) or require("mapicons").handle(msg) or require("mapmarks").handle(msg) or require("codelocks").handle(msg) or require("portals").handle(msg) or require("worldlogic").handle(msg) or require("committee").handle(msg) or require("growth").handle(msg) or require("thrown").handle(msg) or require("seedvaults").handle(msg) or require("compbag").handle(msg) then return end
end

local sectionCost, sectionAt = {}, os.time()
-- The parts of the tick that load assets or spawn (crash crumbs, crumb.lua):
-- a hard crash in one of them leaves its name as the last open line. Only
-- these, so a quiet tick writes no crumb at all. Each is closed ("klar") when
-- it returns: the parts after it write nothing, and a crash in one of them
-- must not be blamed on the last crumbed part.
local CRUMB_PARTS = { anim = "part anim", npc = "part npc", vehicles = "part vehicles", build = "part build", drops = "part drops" }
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
-- frame hook) and every tick otherwise; the frame hook handles only the
-- timing-critical kinds and the rest wait for the tick (inbox.lua:
-- FRAME_KINDS, split, take, putBack, and COUNTED for the crash crumbs).
local NET_BUDGET = 6

local function pumpNet(fromFrame)
    local c0 = os.clock()
    local msgs = net.receive()
    local e = sectionCost["read"] or { sum = 0, max = 0 }
    local ms0 = (os.clock() - c0) * 1000
    e.sum, e.max = e.sum + ms0, math.max(e.max, ms0)
    sectionCost["read"] = e
    if fromFrame then msgs = inbox.split(msgs) else msgs = inbox.take(msgs) end
    -- Whether this game is in the world, read once for the batch and only
    -- when there is something to handle: the level
    -- cannot change inside one Lua call (travel waits for the engine), so it
    -- is the same for every message. Modules must not read levelName per
    -- message (P11). Read lazily: a message in the batch can make this game
    -- a guest (lobby.handle on a join).
    local inWorld
    -- Per tick the handling stops after NET_BUDGET ms and the rest waits for
    -- the next: a burst of messages took 51 ms in one tick (2026-11-17).
    for i, msg in ipairs(msgs) do
        if not fromFrame and i > 1 and (os.clock() - c0) * 1000 > NET_BUDGET then
            inbox.putBack(msgs, i)
            break
        end
        local c1 = os.clock()
        if inWorld == nil and role then
            if fromFrame or curLevel == nil then
                local okL, lv = pcall(levelName)
                inWorld = okL and lv == "VoyageWorld2"
                -- Not to be read: the host goes on, a line dropped is lost.
                if role == "host" and not (okL and lv) then inWorld = true end
            else
                inWorld = curLevel == "VoyageWorld2"
            end
        end
        -- Crash crumb (crumb.lua) before the handler and "klar" after it:
        -- one-off kinds get a line, the number streams only a count.
        local kind = msg[1]
        local crumbed = false
        if inbox.counted(msg) then crumb.count(kind) else crumbed = crumb.rx(kind, msg.from, #msg) end
        local ok, err = pcall(handle, msg, inWorld == true)
        inbox.handled(kind)
        if crumbed then crumb.close() end
        -- Folded (faults.lua), never parked: a dropped event would part the games.
        if not ok then faults.fold("m:" .. tostring(kind), "error in " .. tostring(kind), err) end
        local name = "m:" .. tostring(kind)
        local k = sectionCost[name] or { sum = 0, max = 0 }
        local ms = (os.clock() - c1) * 1000
        k.sum, k.max = k.sum + ms, math.max(k.max, ms)
        sectionCost[name] = k
    end
    -- Host: the save for joining guests and its cut, only once this game
    -- has applied what coopnet already relayed to them (lobby.afterNet).
    if not fromFrame then
        local okC, errC = pcall(lobby.afterNet, inbox.backlogEmpty())
        if not okC then faults.fold("savecut", "transfer error", errC) end
    end
end

-- Guest: the boat is placed by the mod every frame, and in high waves the
-- guest bounced on the deck and died (2026-11-15). So on a boat the impact is no
-- harder than the height fallen gives (boat.fallHeight). It was set to zero, and a
-- jump from the mast cost a guest nothing (user 2027-01-02).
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
            local v, l = velocity:get(), c:K2_GetActorLocation()
            local x, y, z, said = v.X, v.Y, v.Z, ""
            if props.onBoat(l) then
                local h = boat.fallHeight(l.Z)
                local most = math.sqrt(2 * math.abs(c.CharacterMovement:GetGravityZ()) * h)
                velocity:set({ X = x, Y = y, Z = math.max(-most, math.min(most, z)) })
                said = string.format(", on a boat after %.0f cm: at most %.0f down", h, most)
            end
            log.debug("fall damage: speed %.0f %.0f %.0f%s", x, y, z, said)
        end)
    end)
    if ok then log.debug("fall protection on boat: %s", "ok") else log.error("fall protection on boat: %s", tostring(err)) end
end

-- name, function, error label, takes the time
local worldModules = {
    -- First: what the game told the DLL since the last tick (native.lua).
    { "native", function() return require("native").pump() end, "native error" },
    { "death", function() return death.tick() end, "death error" },
    { "prog", function() return prog.tick() end, "progression error" },
    { "inv", function(t) return inv.tick(t) end, "inventory error", true },
    { "spot", function(t) return require("spot").tick(t) end, "spot error", true },
    { "build", function() return build.tick() end, "build error" },
    { "weather", function() return weather.tick() end, "weather error" },
    { "waves", function() return require("waves").tick() end, "waves error" },
    { "bolts", function() return require("bolts").tick() end, "lightning error" },
    { "seamines", function() return require("seamines").tick() end, "sea mines error" },
    { "zone", function(t) return require("zone").tick(t) end, "zone error", true },
    { "resync", function() return require("resync").tick(os.clock()) end, "resync error", true },
    { "ocean", function() return ocean.tick() end, "sea error" },
    { "anim", function() return anim.load() end, "anim error" },
    { "npc", function() return npc.tick() end, "npc error" },
    { "pending", function() return require("pending").tick() end, "pending error" },
    { "swarms", function() return swarms.tick() end, "swarm error" },
    { "boxes", function() return boxes.tick() end, "crate error" },
    { "machines", function() return machines.tick() end, "machine error" },
    { "repair", function() return repair.tick() end, "repair error" },
    { "vehicles", function() return vehicles.tick() end, "vehicle error" },
    { "lamp", function() return lamp.tick() end, "lamp error" },
    { "phone", function() return phone.tick() end, "phone error" },
    { "paint", function() return paint.tick() end, "paint error" },
    { "gear", function() return gear.tick() end, "equipment error" },
    { "shots", function() return shots.tick() end, "shot error" },
    { "terminals", function() return terminals.tick() end, "terminal error" },
    { "rocket", function() return rocket.tick() end, "rocket error" },
    { "hoop", function() return require("hoop").tick() end, "hoop error" },
    { "mounted", function() return require("mounted").tick() end, "mounted cable error" },
    { "placed", function() return require("placed").tick() end, "placed error" },
    { "layview", function() return require("layview").tick() end, "layview error" },
    { "sigsync", function() return require("sigsync").tick() end, "sigsync error" },
    { "npcfx", function() return npcfx.tick() end, "npcfx error" },
    { "peerinv", function() return peerinv.tick() end, "backpack error" },
    { "peerpower", function() return peerpower.tick() end, "power error" },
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

-- The frame's crash crumbs are marked and closed in boat.lua itself
-- (crumb.frameIn/frameOut): frameCost is skipped for a frame after a hitch.
boat.frameCost = heap.step

local worldState, worldStateAt = nil, -100   -- hold on the world's game state (reload check)
local function tick()
    -- A name asked of an object that is not there ends the game: made an error.
    if not nullguard.done then nullguard.arm() end
    -- A new tick: the heavy-scan slot (slots.lua) is free again.
    slots.tick()
    -- The level once per tick (P11); every check below compares this.
    do
        local c0 = os.clock()
        local okL, lv = pcall(levelName)
        curLevel = okL and lv or nil
        local e = sectionCost["level name"] or { sum = 0, max = 0 }
        local ms = (os.clock() - c0) * 1000
        e.sum, e.max = e.sum + ms, math.max(e.max, ms)
        sectionCost["level name"] = e
    end
    timed("lobby", lobby.tick)
    -- Also on the title screen: a guest is asked about the host's mods while
    -- it joins, and the host's per-guest answer timers run in the world.
    timed("modds", require("modsync").tick)
    timed("hostupdate", hostupdate.tick)
    timed("grafik", grafik.tick)
    timed("friends", friends.tick)
    -- No level to be had: the tick stops here, as when each check asked it.
    if curLevel == nil then error("level name could not be read") end
    if curLevel == "Empty" then
        local okMenu, errMenu = pcall(menu.tick)
        if not okMenu then log.error("menu error: %s", tostring(errMenu)) end
    else
        -- In a world: only while the Multiplayer window shows its Friends page.
        friends.setActive(mpwindow.friendsOpen())
    end
    spy.tick()
    timed("net", pumpNet)
    timed("assets", assets.tick)
    timed("zap", zap.tick)
    timed("worldchat", require("worldchat").tick)
    if not role then
        timed("chat", require("chat").alone, curLevel ~= "Empty")
        return
    end
    -- The game can load the world anew without the Empty level in between:
    -- the host's own respawn after a death did (user 2026-12-18). Nothing was
    -- reset, and placed.lua took the whole reloaded world (the station's
    -- containers, spawners) for things the player had just built: sent to the
    -- guest, made there a second time inside the first, and its records read
    -- every second (2.7 MB, 13 ms a tick). The world's game state is held
    -- through the DLL (native.hold, an index and serial, no memory read): once
    -- the engine has freed it, the world was loaded anew.
    local reloaded = curLevel ~= "Empty" and worldSince ~= nil and worldState ~= nil
        and require("native").holdOn and not require("native").held(worldState)
    if reloaded then log("world: loaded anew without a level change (a respawn), everything of the old one let go") end
    if curLevel == "Empty" or reloaded then
        worldState, worldStateAt = nil, -100
        local leftWorld = worldSince ~= nil
        if leftWorld then
            -- Left a world (the guest follows the host to a reload or another world):
            -- nothing of the old world carries over into the next one.
            inbox.worldLeft()
            net.worldLeft()
            props.reset() power.reset() cableload.reset() drops.reset() doors.reset() ladders.reset() prog.reset() quests.reset() require("scans").reset() require("questlogic").reset() require("questskills").reset() require("questopen").reset() require("gameev").reset() require("uplink").reset() require("gone").reset() require("mapicons").reset() require("mapmarks").reset() require("codelocks").reset() require("portals").reset() require("worldlogic").reset() require("committee").reset() require("growth").reset() require("thrown").reset() require("seedvaults").reset() require("compbag").reset()
            faults.reset() drift.worldLeft() hostset.worldLeft() slots.reset()
        end
        settledAt, calmSince, lastTickAt, lastHitchAt = nil, nil, nil, nil
        -- GetRealTimeSeconds starts over with each world: with the old stamps kept, no own
        -- position was sent and the other's new ones were dropped as older (user 2026-11-27).
        lastPosSent = -100 posStep = 1 posGate = gate.newPos() peers.worldLeft() lane.last = -100
        worldSince = nil posReady = false death.reset() inv.reset() build.reset() boat.reset() weather.reset() require("waves").reset() require("bolts").reset() require("seamines").reset() ocean.reset() swarms.reset() npc.reset() loading.reset() boxes.reset() machines.reset() repair.reset() vehicles.reset() lamp.reset() phone.reset() paint.reset() gear.reset() shots.reset() zap.reset() assets.reset() drone.reset() terminals.reset() rocket.reset() npcfx.reset() peerinv.reset() peerpower.reset() hostlost.reset() notice.reset() pausemenu.reset() require("spot").reset() require("zone").reset() require("resync").reset() require("native").reset() require("pending").reset() require("hoop").reset() require("cdoors").reset() require("placed").reset() require("mounted").reset() require("layview").reset() require("sigsync").reset() require("tow").reset()
        if leftWorld then heap.clean("world change") end
        return
    end
    if not worldSince then
        -- The state lines guests still in the old world sent while the title
        -- screen loaded: kept since net.worldLeft above, they are not for this
        -- world. A guest keeps its own: what the host sent since is.
        if role == "host" then net.worldLeft() end
        worldSince = realTime()
        require("chat").here()
    end
    if not worldState and realTime() - worldStateAt >= 1 then
        worldStateAt = realTime()
        local native = require("native")
        local gs = native.first("GameStateBase")
        worldState = gs and native.hold(gs) or nil
    end
    updateSettle()
    timed("notice", notice.tick, realTime(), settledAt ~= nil and curLevel == "VoyageWorld2")
    timed("rapportnot", reportstate.tick)
    if role == "guest" and curLevel == "VoyageWorld2" then
        local since = realTime() - worldSince
        local p = localPC().Pawn
        -- Six seconds after settling (was a fixed 36 s), with the host's position in.
        local ready = (settledAt ~= nil and realTime() - settledAt >= 6 and peers.hostSeen() and p ~= nil and p:IsValid()
            and require("spot").ready()) or since >= 120
        local okL, errL = timed("loading screen", loading.tick, realTime(), ready)
        if not okL then faults.fold("loading screen", "loading view error", errL) end
    end
    -- The Esc menu every tick and from the start of the world, not in the
    -- round of world modules once it has settled: its rows came seconds
    -- after the menu opened, and not at all in the first 15-30 s (user
    -- 2026-12-09). Parked like a world module when it keeps failing.
    if curLevel == "VoyageWorld2" and faults.due("pausemenu") then
        local okPm, errPm = timed("pausemenu", pausemenu.tick)
        faults.result("pausemenu", "pause menu error", okPm, errPm)
    end
    if not settledAt then return end
    timed("host check", hostlost.tick, true)
    local kept = inbox.release()
    if kept > 0 then log.debug("guest: %d messages from loading are now handled", kept) end
    props.arm()
    boat.arm()
    pcall(build.arm)
    armFallGuard()
    doors.flush()
    timed("stegar", ladders.tick, realTime())
    timed("container doors", require("cdoors").tick)
    timed("quests", quests.tick, realTime())
    timed("scans", require("scans").tick, realTime())
    timed("questlogic", require("questlogic").tick, realTime())
    timed("questskills", require("questskills").tick)
    timed("gameev", require("gameev").tick, realTime())
    timed("uplink", require("uplink").tick, realTime())
    timed("gone", require("gone").tick, realTime())
    timed("mapicons", require("mapicons").tick, realTime())
    timed("mapmarks", require("mapmarks").tick, realTime())
    timed("codelocks", require("codelocks").tick, realTime())
    timed("seedvaults", require("seedvaults").tick, realTime())
    timed("compbag", require("compbag").tick, realTime())
    timed("portals", require("portals").tick, realTime())
    timed("questopen", require("questopen").tick, realTime())
    timed("worldlogic", require("worldlogic").tick, realTime())
    timed("committee", require("committee").tick, realTime())
    timed("growth", require("growth").tick, realTime())
    timed("thrown", require("thrown").tick, realTime())
    timed("mods", mods.tick)
    timed("deck", refreshDeck)
    -- A guest sends its place only once spot.lua has put it back where it
    -- last stood: before, the others saw it beside the host for some seconds
    -- and then jump away (user 2026-12-08).
    posReady = role ~= "guest" or require("spot").ready()
    -- Sent from the frame hook; here only when that has stopped running.
    if posReady and realTime() - lastPosSent > math.max(0.1, 2 * POS_INTERVAL * posStep) then timed("pos", sendOwnPosition) end
    local laneT = realTime()
    if curLevel == "VoyageWorld2" and (laneT - lane.last >= lane.EVERY or laneT < lane.last) then
        local t = laneT
        if lane.last > 0 and t - lane.last > lane.gapMax then lane.gapMax = t - lane.last end
        lane.last, lane.runs = t, lane.runs + 1
        -- These and the parts below are folded (faults.lua) but never parked:
        -- they carry the core of the sync, and one that fails late in its
        -- run has still done its work before the error.
        local o1, e1 = timed("npc stream", npc.sendStreams)
        if not o1 then faults.fold("npc stream", "npc error", e1) end
        local o2, e2 = timed("vehicle stream", vehicles.sendOwned)
        if not o2 then faults.fold("vehicle stream", "vehicle error", e2) end
    end
    local okProps, errProps = timed("props", props.tick)
    if not okProps then faults.fold("props", "props error", errProps) end
    local okDrops, errDrops = true, nil
    if curLevel == "VoyageWorld2" then okDrops, errDrops = timed("drops", drops.tick) end
    if not okDrops then faults.fold("drops", "drops error", errDrops) end
    local okPower, errPower = true, nil
    if curLevel == "VoyageWorld2" then
        okPower, errPower = timed("power", power.tick)
        timed("cableload", cableload.tick, realTime())
    end
    if not okPower then faults.fold("power", "power error", errPower) end
    timed("puppet", peers.tick)
    if curLevel == "VoyageWorld2" then
        -- The world modules run in turn, as many as fit in WORLD_BUDGET ms
        -- this tick, starting where the last tick stopped. All in one tick,
        -- their scans coincided and the guest's frame stood still for 20-57 ms
        -- several times every 5 s (2026-11-17); now each waits a tick or two.
        -- The boat's state goes out every tick.
        local okBoat, errBoat = timed("boat", boat.tick)
        if not okBoat then faults.fold("boat", "boat error", errBoat) end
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
        timed("echo", latency.hostTick)
        -- The host settings' kick limits (ping, silence): numbers only.
        timed("host selection", hostset.hostTick)
    end
end

net.init(ioName)
peers.init(log, localPC, realTime, console, ioName)
require("marks").init(log)
peers.infoOf = function(id) return lobby.players[id] end
-- What "the other player's puppet" was while there was one: any one puppet
-- (the lowest slot). Modules reach every player through their .peers field.
local function anyPuppet() return (peers.any()) end
for _, m in ipairs({ doors, ladders, props, drops, power, lobby, friends, hostlost, menu, death, pausemenu, prog, inv, build, boat,
    weather, ocean, swarms, npc, loading, boxes, machines, repair, vehicles, lamp, phone, paint, gear, zap, drone, anim, mapicons,
    terminals, peerinv, peerpower, bugreport, shots }) do
    m.peers = peers
end
mods.init(net, log, props, ioName)
log("loaded (%s), role %s, save slot %s, connecting %s", ioName, tostring(cmdRole), tostring(slot), tostring(join))
doors.init(net, log)
ladders.init(net, log)
require("hoop").init(net, log)
require("cdoors").init(net, log, localPC)
require("placed").init(net, log, localPC)
require("mounted").init(net, log)
require("layview").init(net, log, localPC)
require("sigsync").init(net, log, localPC)
require("scans").init(net, log, localPC)
require("questlogic").init(net, log, localPC)
require("questskills").init(log)
require("questopen").init(require("store"), lobby, require("notice"), log)
require("gameev").init(log)
require("uplink").init(net, require("store"), lobby, log)
require("gone").init(log)
require("mapicons").init(net, lobby, log)
require("mapmarks").init(net, lobby, log)
require("pingmark").init(net, lobby, log, localPC, realTime, function(id) return lobby.players[id] end)
require("worldchat").init(net, log)
require("chat").init(net, lobby, log, localPC, realTime, function(id) return lobby.players[id] end)
require("codelocks").init(net, lobby, log)
require("seedvaults").init(net, lobby, log)
require("compbag").init(net, lobby, log)
require("portals").init(net, lobby, log)
require("worldlogic").init(net, lobby, log)
require("committee").init(net, lobby, log, localPC)
require("growth").init(net, lobby, log, peers)
require("thrown").init(net, log, localPC, realTime, peers, props)
quests.init(net, log, localPC)
props.init(net, log, localPC, realTime)
drops.init(net, log, localPC, realTime, props)
local npcFrameAdded = false
local function setRole(r)
    role = r
    grafik.enter()
    bugreport.inWorld = true
    props.isHost = r == "host"
    props.isGuest = r == "guest"
    require("pending").isHost = r == "host"
    mods.setRole(r)
    power.init(net, log, localPC, realTime, props, console, r == "host", anyPuppet)
    boat.init(net, log, localPC, realTime, r == "host")
    vehicles.init(net, log, localPC, realTime, boat)
    if not npcFrameAdded then npcFrameAdded = true boat.addFrame(function() timed("net", pumpNet, true) end) boat.addFrame(function()
        if posReady and realTime() - lastPosSent >= POS_INTERVAL * posStep then timed("pos", sendOwnPosition) end
        peers.frame()
    end) boat.addFrame(function()
        -- A part of its own in boat.lua's per-frame log (P19): the drone's
        -- cost shows apart from the puppets'.
        local okDf, errDf = pcall(drone.frame)
        if not okDf then faults.fold("drone", "drone error", errDf) end
    end) boat.addFrame(npc.frame) boat.addFrame(props.frame) boat.addFrame(vehicles.frame) boat.addFrame(power.frame) boat.addFrame(rocket.frame) boat.addFrame(require("waves").frame) end
    weather.init(net, log, localPC, realTime, props, console, r == "host")
    require("waves").init(net, realTime, function() return r == "host" end)
    require("bolts").init(net, localPC, realTime, function() return r == "host" end)
    require("seamines").init(net, localPC, realTime, props, peers)
    ocean.init(net, log, localPC, realTime, props, r == "host")
    swarms.init(net, log, localPC, realTime, r == "host", anyPuppet)
    npc.init(net, log, localPC, realTime, console, r == "host")
    boxes.init(net, log, localPC, realTime, props, r == "host")
    machines.init(net, log, localPC, realTime, props, boxes, r == "host")
    drops.machines = machines
    repair.init(net, log, localPC, realTime, props, boxes)
    terminals.init(net, log, realTime, boxes, props)
    rocket.init(net, log, realTime, r == "host")
    npcfx.init(net, realTime, function() return npc.leads() end)
    -- Recording (F7) is a test bench tool: only with a role from the command line.
    log("role: %s", r)
end
grafik.init(log, cmdline)
require("modsync").init(net, log)
lobby.init(net, log, levelName, setRole, ioName, function() return curLevel end)
lobby.maySave = function() return cableload.ready() and not power.copying() end
-- modsync: a guest's world goes out once that guest has answered (per slot);
-- after installing the host's mods the guest's join ends (it restarts).
require("modsync").onReady = function(slot) lobby.guestReadyNow(slot) end
require("modsync").onDone = function() pcall(lobby.cancelJoin) end
hostupdate.init(net, lobby, log)
hostupdate.onAsk = menu.showMods
hostupdate.onRestart = menu.restartGame
-- A boat jump (docking, a quest change) drags every cable on it: they are
-- held still for a moment (upstream 0.2.45), in each player's own game.
boat.onJump = function() pcall(power.boatJump) end
-- Back on the title screen after a session: the sync stops (a guest role left
-- on would, among other things, stop the swarm spawners in a singleplayer world).
-- Parked modules (faults.lua) run again in the next session's world: with the
-- role gone the tick no longer reaches the world-left reset.
lobby.onLeave = function() role = nil ocean.sessionEnd() mods.setRole(nil) require("modsync").forget() hostupdate.forget() notice.reset() peers.clear() grafik.leave() faults.reset() latency.reset() overview.reset() drift.reset() hostset.reset() boxes.forget() slots.reset() heap.clean("end of session") end
-- The session's players as lobby learns of them (the host from coopnet, a
-- guest from the host's roster). The overview takes the time it first saw
-- each one (by epoch: a new player in a freed slot starts at zero).
lobby.onPlayer = function(id, name, epoch) peers.ensure(id) peers.setName(id, name) overview.saw(id, epoch) drift.saw(id) end
-- What a player who has gone still has waiting here (a guest loading the
-- world, or the tick's backlog) is dropped before the modules forget it
-- (inbox.dropFrom).
lobby.onPlayerLeft = function(id)
    id = tonumber(id)
    if id then
        inbox.dropFrom(id)
        latency.forget(id)
        overview.forget(id)
        drift.forget(id)
        hostset.forget(id)
        boxes.forget(id)
        require("modsync").forgetSlot(id)
        hostupdate.forgetSlot(id)
    end
    peers.remove(id)
end
-- The host's save for this guest is being made (lobby.lua savecut): what
-- was kept while waiting for the world is in it. Replayed after loading, a
-- drop made a second copy and a socket switched twice. Emptied whole, the
-- poses too: one kept without the rest or letgo before it never ends.
lobby.onSaveCut = function()
    local n = inbox.saveCut()
    log("guest: the host's save for us begins, %d kept messages dropped (they are in the world file)", n)
end
lobby.onDropped = function() hostlost.hostBye() end
lobby.onLinkLost = function() hostlost.linkLost() end
lobby.onLinkEvent = function(slot, why) overview.linkLost(slot, why) end
friends.init(net, log, lobby, ioName)
hostlost.init(log, localPC, lobby)
menu.init(lobby, log, localPC, friends)
death.init(log, localPC, anyPuppet)
pausemenu.init(log, localPC, lobby)
mpwindow.init(log, localPC, lobby)
notice.init(log, localPC)
bugreport.init(log)
faults.init(log)
inbox.init(log)
latency.init(net, log)
-- The host's link states and times in the session go out with its round
-- trip table; a guest's own link is judged by how long the host is silent.
overview.init(net, lobby, function() return hostlost.since() end)
latency.extra = overview.wire
-- The ledgers drift.lua folds; it makes no game call of its own.
drift.init(net, log, {
    -- Doors are compared through the shared store (net.lua's "doorstate").
    build = build.ledger, machines = machines.ledger,
    idsReady = function() return props.idsReady() end,
    heal = { build = build.heal, machines = machines.heal },
    -- The store's repair: the host's word for an object, as a line from it.
    handle = function(fields) handle(fields, true) end,
})
-- After lobby (it sets lobby.playerLimit) and drift (it sets drift.hints).
hostset.init(net, log, lobby, ioName)
reportstate.init(localPC, peers, function() return role end, levelName)
prog.init(net, log, localPC, realTime, lobby, ioName)
inv.init(log, localPC, lobby, ioName, props)
require("spot").init(log, localPC, lobby, ioName, props)
require("resync").init(log, localPC, lobby)
-- Zones (zone.lua): which game runs the creatures, swarms, floating loot for
-- whom. The modules hear when this game's part changes; the listeners stay
-- for the whole run.
require("zone").init(log, localPC, function() return role end, peers, net, function() return hostset.get("zone") end)
if not require("zone").hooked then
    require("zone").hooked = true
    require("zone").onRole(function(leader, slot)
        npc.setRole(leader, slot)
        swarms.setRole(leader, slot)
        ocean.setRole(leader)
    end)
    require("zone").onJoin(function(slot) swarms.joined(slot) end)
end
build.init(net, log, realTime, props, console, localPC)
npc.peer = anyPuppet
npc.boats = boat.list
loading.init(log, localPC)
peerinv.init(net, log, localPC, realTime, boxes, console, anyPuppet)
boxes.skip = peerinv.isPuppetBox
peerpower.init(net, log, localPC, realTime, anyPuppet, peerinv, text, console)
lamp.init(net, log, localPC, realTime, console, anyPuppet)
phone.init(net, log, realTime, function() return role == "host" end)
anim.init(net, log, realTime)
anim.stateOf = function(id) local q = peers.find(id) return q and q.anim end
peers.seated = function(id) return vehicles.peerSeated(id) end
peers.seatOf = function(id) return vehicles.seatOf(id) end
paint.init(net, log, realTime, function() return role == "host" end)
gear.init(net, log, localPC, realTime, anyPuppet)
shots.init(net, localPC, realTime, gear)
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
-- Test engine: testbank2.ps1 drops io/<role>/cmd.lua into the running game
-- and waits for io/<role>/reply.txt. Runs in the live Lua state instead of
-- reloading the mod, which crashes once global hooks are registered.
local CMD_FILE = "ue4ss/Mods/CoopSync/io/" .. ioName .. "/cmd.lua"
local REPLY_FILE = "ue4ss/Mods/CoopSync/io/" .. ioName .. "/reply.txt"
local cmd = nil
local cmdCheck = 0
function Coop.say(fmt, ...)
    if not cmd then return end
    local line = select("#", ...) > 0 and string.format(fmt, ...) or tostring(fmt)
    cmd.out[#cmd.out + 1] = line
    log.debug("run: %s", line)
end
function Coop.done(err)
    if not cmd then return end
    cmd.out[#cmd.out + 1] = err and ("DONE error: " .. tostring(err)) or "DONE ok"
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
        if cmd.waiting and os.clock() > cmd.deadline then Coop.done("timeout") end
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
    if ok then log.debug("test_%s.lua: %s", ioName, "ok") else log.error("test_%s.lua: %s", ioName, tostring(err)) end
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
        if not okc then log.error("run error: %s", tostring(errc)) cmd = nil end
    end
    local c0 = os.clock()
    -- Named in the crumb file's in-place line while it runs, as the hooks are:
    -- a crash in a part without a crumb of its own looked like no part of the
    -- tick at all (2026-12-13, 2026-12-15).
    crumb.hookIn("tick")
    local ok, err = pcall(tick)
    crumb.hookOut("tick")
    -- What the tick sent out to coopnet now (net.lua buffers the lines),
    -- and what it logged to disk.
    timed("write", net.flush)
    timed("log file", flushLog)
    -- The tick got through: its crumbs (crumb.lua) are closed with an "ok".
    pcall(crumb.done, "tick")
    local ms = (os.clock() - c0) * 1000
    tickCost.n, tickCost.sum = tickCost.n + 1, tickCost.sum + ms
    if ms > tickCost.max then tickCost.max = ms end
    heap.step()
    if os.time() - tickCost.at >= 5 then
        -- The heavy-scan slots (slots.lua): how many ran, waited and ran
        -- beside another; nil when none asked (not in a world). Asked either
        -- way: it starts its counters over.
        local slotDiag = slots.diag()
        -- The routine lines below only with debug output on (log.lua): no
        -- formatting for nothing; the counters start over either way.
        if log.debugOn then
            local parts = {}
            for name, e in pairs(sectionCost) do
                if e.sum / tickCost.n > 0.3 or e.max > 5 then parts[#parts + 1] = string.format("%s %.1f/%.0f", name, e.sum / tickCost.n, e.max) end
            end
            if slotDiag then parts[#parts + 1] = slotDiag end
            log.debug("diagnostics: mod tick %.1f ms avg, %.1f ms max (%d ticks) %s", tickCost.sum / tickCost.n, tickCost.max, tickCost.n, table.concat(parts, ", "))
            local slowFinds = require("native").lookupReport()
            if slowFinds then log.debug("diagnostics: slow lookups by path: %s", slowFinds) end
            local heard = require("native").hookReport()
            if heard then log.debug("diagnostics: %s", heard) end
        end
        sectionCost = {}
        -- The errors counted, not logged, in these 5 s (faults.lua).
        local reps = faults.repeats()
        if reps then log.error("diagnostics: repeated errors: %s", reps) end
        -- The stream lane (P13): how often it ran, its longest gap, the lines it sent.
        if log.debugOn and lane.runs > 0 then
            -- glesade: steps the distance tiers (tiers.lua) skipped for far objects.
            log.debug("diagnostics: streams %d runs, longest gap %.0f ms, %d npc and %d vehicle rows, thinned %d npc and %d vehicles",
                lane.runs, lane.gapMax * 1000, npc.lines or 0, vehicles.lines or 0, npc.thinned or 0, vehicles.thinned or 0)
        end
        lane.runs, lane.gapMax = 0, 0
        npc.lines, vehicles.lines, npc.thinned, vehicles.thinned = 0, 0, 0, 0
        tickCost = { at = os.time(), n = 0, sum = 0, max = 0 }
        heap.log(net.coalesced)
        net.coalesced = 0
        if os.time() - hookLogAt >= 60 then
            if log.debugOn then
                local list = {}
                for name, n in pairs(hookCalls) do list[#list + 1] = { name = name, n = n } end
                table.sort(list, function(a, b) return a.n > b.n end)
                local top = {}
                for i = 1, math.min(8, #list) do top[i] = string.format("%s %d", list[i].name, list[i].n) end
                if #top > 0 then log.debug("diagnostics: hooks last %d s: %s", os.time() - hookLogAt, table.concat(top, ", ")) end
            end
            hookCalls, hookLogAt = {}, os.time()
        end
    end
    if not ok then
        tickErrors = tickErrors + 1
        if tickErrors <= 5 or tickErrors % 1000 == 0 then log.error("tick error #%d: %s", tickErrors, tostring(err)) end
    end
end)

if not cmdRole then lobby.startCoopnet() end
lobby.fromCommandLine(cmdRole, slot, join, hostWorld)
-- The game was closed for the host's CoopSync: back to that host, unless the
-- command line names something else to do. Read either way: a note left
-- behind would be followed at a later start.
do
    local ok, peer = pcall(hostupdate.afterStart, "ue4ss/Mods/CoopSync/io/" .. ioName .. "/after_update.txt")
    if not ok then log.error("update: %s", tostring(peer))
    elseif peer and not (cmdRole or join or hostWorld) then lobby.fromCommandLine(nil, nil, peer, nil) end
end
