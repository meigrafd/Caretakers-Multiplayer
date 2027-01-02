-- A sea mine floats at the same place for everybody.
--
-- A mine is told once, as it comes into the world (ocean.lua), and from then on every game let it
-- drift on its own waves: 8 to 16 m apart after a while. The boat hits the mines of the game that
-- moves it: a friend at the wheel steered clear of the one on their screen and ran onto one ten
-- metres beside it.
--
-- The game that decides about the place (zone.ownsAt) says every EVERY s where the mines near a
-- player are:
--   seam | name=x,y;name=x,y;...
-- The others put theirs there: at once while it is out of this player's sight, otherwise it drifts
-- there, no faster than a walk. Never when this player is close to it (CLEAR): a mine that is moved
-- into a hull goes off. Its height is each game's own, the waves are the same (waves.lua). Nothing is
-- made or taken away here: a mine that only one game has is ocean.lua's.
local M = {}
M.CFG = {
    CLASS = "BP_SeaMine_C",
    EVERY = 4, STEP = 0.5,      -- s
    NEAR = 25000,               -- cm from any player: those are told
    EYES = 10000,               -- cm from this player: further off it is simply put there
    CLEAR = 2500,
    OFF = 150,                  -- cm that do not matter
    WAY = 20000,                -- cm: further apart than that it is left alone
    SLOW = 100, PULL = 3,       -- cm/s at most, and the seconds it would take
    LINE = 10,                  -- mines in one line
    KEEP = 10,                  -- s a word holds
}
local CFG = M.CFG
local native = require("native")
local alive = require("alive")
local net, localPC, now, props, peers
local want = {}         -- name -> { h = the mine (held), X, Y, at }
local saidAt, stepAt = -100, -100
M.stat = { told = 0, put = 0, pulled = 0 }

function M.init(netModule, localPCFn, nowFn, propsModule, peersModule)
    net, localPC, now, props, peers = netModule, localPCFn, nowFn, propsModule, peersModule
end

local function drop(w)
    local e = want[w]
    if e then native.unhold(e.h) want[w] = nil end
end
function M.reset()
    for w in pairs(want) do drop(w) end
    saidAt, stepAt = -100, -100
end

local function me()
    local pc = localPC()
    local pawn = alive.of(pc) and pc.Pawn
    return alive.of(pawn) and pawn:K2_GetActorLocation() or nil
end
local function apart(a, x, y) return math.sqrt((a.X - x) ^ 2 + (a.Y - y) ^ 2) end

local function say()
    local at, others = {}, 0
    at[1] = me()
    peers.each(function(_, p)
        others = others + 1
        if alive.of(p) then at[#at + 1] = p:K2_GetActorLocation() end
    end)
    if others == 0 or #at == 0 then return end
    local zone, parts = require("zone"), {}
    local function out()
        if #parts > 0 then net.send("seam", table.concat(parts, ";")) M.stat.told = M.stat.told + #parts end
        parts = {}
    end
    for _, a in ipairs(native.all(CFG.CLASS, 0x30) or {}) do
        if alive.of(a) and not a:IsActorBeingDestroyed() then
            local l = a:K2_GetActorLocation()
            local near = false
            for _, p in ipairs(at) do near = near or apart(p, l.X, l.Y) <= CFG.NEAR end
            if near and zone.ownsAt(l) then
                local id = require("boxes").idOfActor(a)
                local w = id and props.wire(id)
                if w then
                    parts[#parts + 1] = string.format("%s=%.0f,%.0f", w, l.X, l.Y)
                    if #parts >= CFG.LINE then out() end
                end
            end
        end
    end
    out()
end

local function step(t)
    local here
    for w, e in pairs(want) do
        local a = t - e.at <= CFG.KEEP and native.held(e.h) or nil
        if not alive.of(a) or a:IsActorBeingDestroyed() then drop(w)
        else
            local l = a:K2_GetActorLocation()
            local d = apart(l, e.X, e.Y)
            here = here or me()
            if d <= CFG.OFF or d > CFG.WAY or props.taken(w) then drop(w)
            elseif not here or apart(here, l.X, l.Y) > CFG.EYES and apart(here, e.X, e.Y) > CFG.EYES then
                a:K2_SetActorLocation({ X = e.X, Y = e.Y, Z = l.Z }, false, {}, true)
                M.stat.put = M.stat.put + 1
                drop(w)
            elseif apart(here, l.X, l.Y) > CFG.CLEAR and apart(here, e.X, e.Y) > CFG.CLEAR then
                local root = a.RootComponent
                local none = FName("None")
                local v, s = root:GetPhysicsLinearVelocity(none), math.min(CFG.SLOW, d / CFG.PULL) / d
                root:SetPhysicsLinearVelocity({ X = (e.X - l.X) * s, Y = (e.Y - l.Y) * s, Z = v.Z }, false, none)
                M.stat.pulled = M.stat.pulled + 1
            end
        end
    end
end

function M.tick()
    local t = now()
    if t - saidAt >= CFG.EVERY or t < saidAt then saidAt = t say() end
    if next(want) and (t - stepAt >= CFG.STEP or t < stepAt) then stepAt = t step(t) end
end

function M.handle(msg)
    if msg[1] ~= "seam" then return false end
    local zone = require("zone")
    for w, x, y in (msg[3] or ""):gmatch("([^=;]+)=(-?%d+),(-?%d+)") do
        local pc = props.findById(w)
        local a = alive.of(pc) and pc:GetOwner()
        if alive.of(a) and a:GetClass():GetFName():ToString() == CFG.CLASS and not zone.ownsAt(a:K2_GetActorLocation()) then
            drop(w)
            want[w] = { h = native.hold(a), X = tonumber(x), Y = tonumber(y), at = now() }
        end
    end
    return true
end

return M
