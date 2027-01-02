-- The same sea and the same clouds for everybody.
--
-- The boat is where the game that moves it has it (boat.lua), riding that game's waves; the
-- waves themselves were each game's own. In a storm the boat hung metres over the water or
-- went under it on a friend's screen (0.8 m below to 7.6 m above the sea round it, 2.4 to
-- 4.4 m in the game that moves it), and with every change of who steers it came into another
-- sea and was thrown up or down by 3 m in the first second.
--
-- The sea is a function of the place, the weather (weather.lua) and two more things, both
-- told by the host now (sea: clock, the two directions, the fade between them and which way
-- it goes):
--   its clock: the seconds since that game loaded its world. Set in a guest's game through
--   the DLL (native.seaClock), every frame; without the DLL the sea stays each game's own.
--   the direction: the game keeps two and fades to the other one when the wind has turned by
--   more than 10 degrees from the one in use. Which it is in depended on when each game had
--   started.
-- The weather's tick builds the waves anew only when the wind turns, the weather's waves
-- change or the fade moves. So a direction set here is set with the fade a little off its
-- end: the next tick brings it there and builds the waves.
--
-- The clouds the same way: the sky adds up where they are and a time of their own from the
-- moment that game loads, another formation in every game. Both, and where the fog is, go
-- along in the host's word; the sky moves over to them in half a second.
local M = {}
local log = require("log")
local native = require("native")

M.CFG = {
    SAY = 2,            -- s between two words of the host
    BEHIND = 0.13,      -- s: a guest sees the boat 0.18 s after the host does, the word takes the rest
    KEEP = 3,           -- words the clock is taken from: the soonest one counts
    JUMP = 2,           -- s: farther ahead of the host's than this it is set at once (behind it: LATE)
    LATE = 0.6,         -- s: this far behind, the same: this game hung, and its clock stood still meanwhile
    RATE = 0.25,        -- else it is drawn there, s a second
    TURN = 10,          -- degrees, the game's own
    OFF = 0.01,         -- of the fade
    LOOK = 30,          -- s the generator is kept
    GEN = "VoyageGerstnerWaterWaveGenerator",
    OCEAN = "Ocean",
    SKY = "Ultra_Dynamic_Sky_C",
    CLOUDS = 1000,      -- cm: the clouds are left where they are when no farther off than this
    AGE = 0.02,         -- the same for their time (it goes on by 0.01 to 0.05 a second)
}
local CFG = M.CFG
local net, now, isHost, setClock
local saidAt, sea, gen, genAt = -100, nil, nil, -100
local offs, want, off, frameAt = {}, nil, nil, nil
local told, noClock = nil, false
local clouds, sky = nil, nil

function M.init(netModule, nowFn, host, clockFn)
    net, now, isHost = netModule, nowFn, host
    setClock = clockFn or native.seaClock
end
function M.reset()
    if off and setClock then setClock(-1) end
    saidAt, sea, gen, genAt = -100, nil, nil, -100
    offs, want, off, frameAt, told = {}, nil, nil, nil, nil
    clouds, sky = nil, nil
end

-- What has the clock of the waves (the host's word is asked of it) and stands for the world.
local function water()
    local w = sea and native.held(sea)
    if not w then sea = native.hold(native.first("WaterSubsystem")) w = sea and native.held(sea) end
    return w
end
-- This game's own clock: water():GetWaterTimeSeconds() is the set one here.
local function ownTime()
    local w = water()
    return w and StaticFindObject("/Script/Engine.Default__GameplayStatics"):GetTimeSeconds(w)
end
local function generator()
    local g = gen and now() - genAt < CFG.LOOK and native.held(gen)
    if g then return g end
    gen, genAt = nil, now()
    for _, x in ipairs(native.all(CFG.GEN, 0x30) or {}) do
        if x:IsValid() and x:GetFullName():find(CFG.OCEAN, 1, true) then gen = native.hold(x) return x end
    end
end

local function skyActor()
    local u = sky and native.held(sky)
    if not u then sky = native.hold((native.all(CFG.SKY, 0x30) or {})[1]) u = sky and native.held(sky) end
    return u
end

-- Pure: degrees between two directions, 0 to 180.
function M.apart(a, b) return math.abs((a - b + 180) % 360 - 180) end

-- Where the clouds are, their time, where the fog is: "x,y,z,time,x,y,z".
local function skyLine()
    local u = skyActor()
    if not u then return "" end
    local p, f = u["Clouds Position"], u["Fog Position"]
    return string.format("%.0f,%.0f,%.0f,%.4f,%.0f,%.0f,%.0f", p.X, p.Y, p.Z, u["Clouds B Time"], f.X, f.Y, f.Z)
end
local function move(c)
    local u = skyActor()
    if not u then return end
    local p, f = u["Clouds Position"], u["Fog Position"]
    if math.max(math.abs(p.X - c[1]), math.abs(p.Y - c[2]), math.abs(p.Z - c[3])) > CFG.CLOUDS then p.X, p.Y, p.Z = c[1], c[2], c[3] end
    if math.max(math.abs(f.X - c[5]), math.abs(f.Y - c[6]), math.abs(f.Z - c[7])) > CFG.CLOUDS then f.X, f.Y, f.Z = c[5], c[6], c[7] end
    if math.abs(u["Clouds B Time"] - c[4]) > CFG.AGE then u["Clouds B Time"] = c[4] end
end

local function say()
    local w, g = water(), generator()
    if not w then return end
    local d = g and { g.WindAnglePrev, g.WindAngleNext, g.WindLerp, g.WindLerpDir } or {}
    net.send("sea", string.format("%.3f", w:GetWaterTimeSeconds()), d[1] and string.format("%.3f", d[1]) or "", d[2] and string.format("%.3f", d[2]) or "",
        d[3] and string.format("%.4f", d[3]) or "", d[4] and (d[4] > 0 and "1" or "-1") or "", skyLine())
end

-- Guest: its waves come from where the host's do.
local function turn(d)
    local g = generator()
    if not g then return end
    if M.apart(g.WindAnglePrev, d[1]) < 0.01 and M.apart(g.WindAngleNext, d[2]) < 0.01
        and (g.WindLerpDir > 0) == (d[4] > 0) and math.abs(g.WindLerp - d[3]) < 0.05 then return end
    -- Another wind here (a guest far off): its game would turn them back at once.
    local ws = native.first("VoyageWeatherSubsystem")
    if not ws or M.apart(ws.CurrentWind.Direction, d[4] > 0 and d[2] or d[1]) > CFG.TURN then return end
    g.WindAnglePrev, g.WindAngleNext, g.WindLerpDir = d[1], d[2], d[4]
    g.WindLerp = d[4] > 0 and math.min(d[3], 1 - CFG.OFF) or math.max(d[3], CFG.OFF)
    log.debug("waves: they come from where the host's do (%.1f, %.1f, %.2f)", d[1], d[2], d[3])
end

function M.tick()
    if isHost() then
        if now() - saidAt >= CFG.SAY then saidAt = now() say() end
    else
        local d, c = told, clouds
        told, clouds = nil, nil
        if d then turn(d) end
        if c then move(c) end
    end
end

-- Every frame: the host's clock.
function M.frame()
    if not (want and setClock) or noClock or isHost() then return end
    local t = ownTime()
    if not t then return end
    if not off or want - off > CFG.LATE or off - want > CFG.JUMP then
        if not off then log("waves: the sea runs by the host's clock, %.1f s from this game's", want) end
        off = want
    else
        local step = CFG.RATE * math.max(0, math.min(t - (frameAt or t), 0.2))
        off = off + math.max(-step, math.min(step, want - off))
    end
    frameAt = t
    -- false: it is still looked for (a second or two, once).
    local ok, why = setClock(math.max(0, t + off))
    if ok == nil then noClock = true log("waves: the sea keeps this game's own clock (%s)", tostring(why)) end
end

function M.handle(msg)
    if msg[1] ~= "sea" then return false end
    if isHost() or msg.from ~= net.HOST then return true end
    local clock, t = tonumber(msg[3]), ownTime()
    if clock and t then
        offs[#offs + 1] = clock - CFG.BEHIND - t
        -- The host's world came anew.
        if want and math.abs(offs[#offs] - want) > CFG.JUMP then offs = { offs[#offs] } end
        while #offs > CFG.KEEP do table.remove(offs, 1) end
        want = math.max(table.unpack(offs))
    end
    local d = { tonumber(msg[4]), tonumber(msg[5]), tonumber(msg[6]), tonumber(msg[7]) }
    if #d == 4 then told = d end
    local c = {}
    for v in (msg[8] or ""):gmatch("[^,]+") do c[#c + 1] = tonumber(v) end
    if #c == 7 then clouds = c end
    return true
end

return M
