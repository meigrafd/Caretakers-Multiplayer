-- Engine sound and light of a vehicle another player rides (user 2026-12-15: a
-- guest's jet ski was silent and dark; forklift and gyrocopter alike). Each
-- vehicle's own Tick makes both, and without a driver in this game it sets the
-- throttle to 0 (game file: jet ski 5d3c730, forklift 5d3b9d0, gyro 5d3c000). The
-- driver's game sends what its Tick came to (field 16 of veh,
-- "engine:throttle:extra:light") and the copy here is given the same values
-- through the same sound inputs and the same light call.
--   jet ski, gyro: the copy's Tick is off meanwhile, or it would set the inputs
--     back to 0 every frame. Where the vehicle is and how its parts stand comes
--     from the driver anyway (vehicles.lua).
--   forklift: its Tick stays, it also places mast and fork. It hands the sound the
--     field Acceleration, which runs to 0 by 2 a second: written every frame. And
--     it tells the light every frame that there is no power: it is not shown its
--     light meanwhile.
local log = require("log")
local native = require("native")
local M = {}

-- The light's power swings with the module's small store: on if it was on within this.
M.HOLD = 0.5
-- The inputs get a new value once per line of the driver (vehicles.lua SEND_EVERY).
M.EVERY = 0.04
-- Tick and light are set again this often, whatever touched them meanwhile.
M.AGAIN = 2
-- Out of hearing the sound engine drops the running sound and starts it anew when
-- it is near again, without the start of the engine: looked at this often.
M.HEARD_EVERY = 0.5
-- The forklift's Tick starts the engine by itself when the copy has fuel, its own
-- delay (EngineStartupDelay) after the sound began: started from here only when it
-- has not done so by then and this much more.
M.START_AFTER = 0.5
-- Changes smaller than these are not heard: no call for them.
M.STEP = { throttle = 0.01, steering = 0.5, speed = 0.1, water = 2, rotor = 0.01 }
local PHYSICAL_ENERGY = 5   -- EModuleResourceType

local shown = {}            -- vehicle key -> { kind, a, addr, at, againAt, light, inputs, ... }
-- The copy and its taken lamp are held (native.heldFields): kept while the
-- driver drives, and a copy streamed out (or a world left: M.reset gives them
-- back) is freed without the game destroying it first.
local shownEntry = native.heldFields("a", "lampComp")
local litAt, ranAt = {}, {} -- vehicle key -> when its own light had power / engine energy

local function valid(o) return o ~= nil and o:IsValid() end

local function lampOf(comp)
    local l = valid(comp) and comp.ChildActor or nil
    return valid(l) and l or nil
end

-- Driver: on within the last HOLD s.
local function held(list, key, on, t)
    if on then list[key] = t end
    return list[key] ~= nil and t - list[key] < M.HOLD and t >= list[key]
end

local function input(s, what, snd, name, v)
    local last = s.inputs[what]
    if last and math.abs(last - v) < M.STEP[what:match("^%a+")] then return end
    s.inputs[what] = v
    snd:SetFloatParameter(name, v)
end

-- A trigger input takes a bool (shots.lua: the trigger call itself cannot be made
-- on a component).
local function trigger(s, a, on, why)
    a.EngineAudio:SetBoolParameter(on and a.EngineStartupAudioTrigger or a.EngineShutdownAudioTrigger, true)
    log.debug("ridden %s: engine %s%s", s.key, on and "on" or "off", why or "")
end

-- Near enough to be heard again since the last look?
local function backInHearing(s, snd, t)
    if t - s.heardAt < M.HEARD_EVERY and t >= s.heardAt then return false end
    s.heardAt = t
    local far = snd:IsVirtualized() or not snd:IsPlaying()
    local back = s.far == true and not far
    s.far = far
    return back
end

local jetski = { class = "/Script/Voyage.VoyageVehicleJetSkiPawn", tickOff = true }

-- The sound inputs as its Tick sets them: extra is the steering.
function jetski.state(_, a)
    local th = a.SmoothedThrottle
    if th < 0 then th = th * a.ReverseThrottleScale end
    local c = a.SteeringComp
    return a.bIsEnginePlaying, math.abs(th), valid(c) and c.RelativeRotation.Yaw * a.SteeringWheelYawScale or 0
end

function jetski.show(s, a, j, speed, t)
    local engine, water = a.EngineAudio, a.WaterAudio
    local div, sock = a.AudioSpeedDivisor, a.WaterLevelSocket
    local pace = div ~= 0 and speed / div or 0
    local level = valid(sock) and sock:K2_GetComponentLocation().Z or 0
    if valid(water) then
        input(s, "water2", water, a.WaterLevelAudioParameter, level)
        input(s, "speed2", water, a.SpeedAudioParameter, pace)
    end
    if not valid(engine) then return end
    input(s, "water", engine, a.WaterLevelAudioParameter, level)
    input(s, "steering", engine, a.SteeringAudioParameter, j.extra)
    input(s, "throttle", engine, a.ThrottleAudioParameter, j.throttle)
    input(s, "speed", engine, a.SpeedAudioParameter, pace)
    local back = backInHearing(s, engine, t) and j.engine
    if a.bIsEnginePlaying ~= j.engine or back then
        trigger(s, a, j.engine, back and " (in hearing again)")
        -- As its Tick would: given back, it stops the engine itself by this.
        a.bIsEnginePlaying = j.engine
    end
end

-- after: shown on when the driver has got out, until its lines end: the rotor runs down.
local gyro = { class = "/Script/Voyage.VoyageVehicleGyroCopter", tickOff = true, after = true }

-- Its engine runs while its module has physical energy; extra is the rotor's input.
function gyro.state(key, a, t)
    local m = a.CustomModule
    local on = held(ranAt, key, valid(m) and m:GetResourceAmount(PHYSICAL_ENERGY) > 0, t)
    return on, on and a.CurrentThrottle or 0, a.PropellerVelocity * a.RotorAudioRPMScale
end

function gyro.show(s, a, j, _, _, again)
    local engine, rotor = a.EngineAudio, a.RotorAudio
    if valid(engine) then
        input(s, "throttle", engine, a.EngineThrottleAudioParameter, j.engine and j.throttle or 0)
        if j.engine and (again or not s.on) then engine:Activate(false) end
        if s.on ~= j.engine then log.debug("ridden %s: engine %s", s.key, j.engine and "on" or "off") end
        s.on = j.engine
    end
    if valid(rotor) then input(s, "rotor", rotor, a.RotorRPMAudioParameter, j.extra) end
end

local forklift = { class = "/Script/Voyage.VoyageVehicleForkliftPawn" }

-- extra is the horn.
function forklift.state(_, a)
    return a.bIsEnginePlaying, a.Acceleration, a.HornInput
end

function forklift.frame(a, j) a.Acceleration = j.throttle end

function forklift.show(s, a, j, _, t, again)
    if again then
        local c = a.LightChildActor
        if valid(c) then
            s.lampComp = c
            a.LightChildActor = nil
        end
    end
    if math.abs((s.horn or 0) - j.extra) >= 0.01 then
        s.horn = j.extra
        a:SetHornInput(j.extra)
    end
    local engine = a.EngineAudio
    if not valid(engine) then return end
    if a.bIsEnginePlaying then
        -- The copy's Tick has started it (and stops it).
        s.started, s.wantAt = false, nil
        return
    end
    if not j.engine then
        if s.started then trigger(s, a, false) end
        s.started, s.wantAt = false, nil
        return
    end
    s.wantAt = s.wantAt or t
    local back = backInHearing(s, engine, t)
    if s.started and back or not s.started and t - s.wantAt >= a.EngineStartupDelay + M.START_AFTER then
        trigger(s, a, true, s.started and " (in hearing again)")
        s.started = true
    end
end

function forklift.give(s, a)
    local lamp = s.lampComp
    if lamp then a.LightChildActor = lamp end
    a.Acceleration = 0
    if (s.horn or 0) ~= 0 then a:SetHornInput(0) end
    if s.started and not a.bIsEnginePlaying and valid(a.EngineAudio) then trigger(s, a, false) end
end

M.KINDS = { jetski, gyro, forklift }

-- The kind of a vehicle, or false; isA(a, class path) from vehicles.lua.
function M.kindOf(a, isA)
    for _, k in ipairs(M.KINDS) do
        if isA(a, k.class) then return k end
    end
    return false
end

function M.text(kind, key, a, t)
    local engine, throttle, extra = kind.state(key, a, t)
    local l = lampOf(a.LightChildActor)
    local lit = held(litAt, key, l ~= nil and l.HasPower, t)
    return string.format("%d:%.2f:%.2f:%d", engine and 1 or 0, throttle, extra, lit and 1 or 0)
end

function M.parse(txt)
    local e, th, x, l = (txt or ""):match("^([01]):(-?%d[%d.]*):(-?%d[%d.]*):([01])$")
    th, x = tonumber(th), tonumber(x)
    if not (e and th and x) then return nil end
    return { engine = e == "1", throttle = th, extra = x, light = l == "1" }
end

-- Every frame for a copy that follows its driver: j is the parsed field, speed the
-- shown one in cm/s.
function M.show(kind, key, a, j, speed, t)
    local addr = a:GetAddress()
    local s = shown[key]
    if not s or s.addr ~= addr then
        s = shownEntry({ key = key, kind = kind, a = a, addr = addr, at = -100, againAt = -100, heardAt = -100, inputs = {} })
        shown[key] = s
        log.debug("ridden %s: sound and light as its driver has them", key)
    end
    if kind.frame then kind.frame(a, j) end
    if t - s.at < M.EVERY and t >= s.at then return end
    s.at = t
    local again = t - s.againAt >= M.AGAIN or t < s.againAt
    if again then
        s.againAt = t
        if kind.tickOff then a:SetActorTickEnabled(false) end
    end
    kind.show(s, a, j, speed, t, again)
    if again or s.light ~= j.light then
        local l = lampOf(s.lampComp or a.LightChildActor)
        if l then
            if s.light ~= j.light then log.debug("ridden %s: light %s", key, j.light and "on" or "off") end
            s.light = j.light
            l:PowerStateChanged(j.light)
        end
    end
end

local function give(key, s)
    shown[key] = nil
    local a = s.a
    if not a then return end
    -- The Tick first: whatever fails after it, the vehicle drives.
    if s.kind.tickOff then a:SetActorTickEnabled(true) end
    if s.kind.give then s.kind.give(s, a) end
    log.debug("ridden %s: left to this game again", key)
end

-- Every frame: copies for which keep(key, kind) is false run by themselves again.
function M.release(keep)
    for key, s in pairs(shown) do
        if not (keep and keep(key, s.kind)) then
            local ok, err = pcall(give, key, s)
            if not ok then require("faults").fold("ridden-release", "ridden vehicle release error", err) end
        end
    end
end

function M.reset()
    M.release()
    shown, litAt, ranAt = {}, {}, {}
end

return M
