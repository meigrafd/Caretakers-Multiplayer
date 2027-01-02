-- Lightning strikes at the same place at the same moment for everyone.
--
-- The storm clouds are the host's in every game (weather.lua), but each cloud
-- (BP_CloudMask_Object_Voyage) rolled its own strikes in each game: a timer
-- and a random place under it, where it makes a BP_Lightning_Object_Voyage.
-- That one is no mere effect: it does damage where it hits and charges a
-- lightning rod near it. Now the host's clouds strike; a guest's have their
-- timer put off, and the host's strikes are made there (wbolt: x, y).
--
-- A guest's strike charges no rod: the host's has, and the power is shared
-- (power.lua). What it hits it hurts in each game: its player, the things there.
-- The flicker inside the clouds stays each game's own.
local M = {}
local log = require("log")
local native = require("native")
local assets = require("assets")

M.CFG = {
    BOLT = "/Game/Blueprints/BP_Lightning_Object_Voyage.BP_Lightning_Object_Voyage_C",
    CLOUD = "BP_CloudMask_Object_Voyage_C",
    ASK = 5,        -- s between two tries to hook the strike: its class comes with the first cloud
    LOOK = 1,       -- s between two looks at a guest's clouds (a new one strikes within 5 s)
    OFF = 1e9,      -- s: the timer of a guest's cloud
    KEEP = 12,      -- s a strike lives (told twice by the DLL: once is enough)
    MOST = 20,      -- strikes waiting to be made here, more are old news
}
local CFG = M.CFG
local net, localPC, now, isHost
local hooked, askedAt, lookedAt = false, -100, -100
local seen = {}         -- host: strike's address -> when it was told
local todo = {}         -- guest: { x, y }
local making = false    -- a strike this game makes on the host's word

function M.init(netModule, localPCFn, nowFn, host)
    net, localPC, now, isHost = netModule, localPCFn, nowFn, host
end
function M.reset() seen, todo, lookedAt = {}, {}, -100 end

-- Host: a strike came to be. After its BeginPlay: it lies where it hit.
function M.struck(o)
    if making or not isHost() or not (o and o:IsValid()) then return end
    local addr, t = o:GetAddress(), now()
    if seen[addr] and t - seen[addr] < CFG.KEEP then return end
    for a, at in pairs(seen) do if t - at > CFG.KEEP then seen[a] = nil end end
    seen[addr] = t
    local l = o:K2_GetActorLocation()
    net.send("wbolt", string.format("%.0f", l.X), string.format("%.0f", l.Y))
end

local function hook()
    if hooked or now() - askedAt < CFG.ASK then return end
    askedAt = now()
    hooked = native.onCall(CFG.BOLT .. ":ReceiveBeginPlay", M.struck) == true
    if hooked then log.debug("lightning: the host's strikes are heard") end
end

local function quiet()
    if now() - lookedAt < CFG.LOOK then return end
    lookedAt = now()
    for _, c in ipairs(native.all(CFG.CLOUD, 0x30)) do
        pcall(function() if c:IsValid() and c.LightningTimer < CFG.OFF / 2 then c.LightningTimer = CFG.OFF end end)
    end
end

-- The game's own way for a cloud (deferred, so that the charge is off before it
-- looks for a rod). It finds the ground, or the rod, itself.
local function strike(b)
    local cls = StaticFindObject(CFG.BOLT)
    if not (cls and cls:IsValid()) then cls = assets.want(CFG.BOLT) end
    if not cls then return end
    local pawn = localPC().Pawn
    if not (pawn and pawn:IsValid()) then return end
    local gs = StaticFindObject("/Script/Engine.Default__GameplayStatics")
    local at = { Translation = { X = b[1], Y = b[2], Z = 0 }, Rotation = { X = 0, Y = 0, Z = 0, W = 1 }, Scale3D = { X = 1, Y = 1, Z = 1 } }
    making = true
    local ok, err = pcall(function()
        local a = gs:BeginDeferredActorSpawnFromClass(pawn, cls, at, 1, nil, 1)
        a.ElectricityAmount = 0
        gs:FinishSpawningActor(a, at, 1)
    end)
    making = false
    if not ok then require("faults").fold("lightning", "lightning error", err) end
end

function M.tick()
    if isHost() then hook() return end
    quiet()
    local b = table.remove(todo, 1)
    if b then strike(b) end
end

function M.handle(msg)
    if msg[1] ~= "wbolt" then return false end
    local x, y = tonumber(msg[3]), tonumber(msg[4])
    if x and y and not isHost() and msg.from == net.HOST and #todo < CFG.MOST then todo[#todo + 1] = { x, y } end
    return true
end

return M
