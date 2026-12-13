-- The sound of another player's shot (user 2026-12-12: "when a guest fires
-- their weapon I do not hear it"). The puppet plays the shooter's montage
-- (anim.lua, amon), but the game plays a shot's sound from the weapon's
-- ability data (FVoyageAbilitySfxData.AbilityActivationSound) in the shooter's
-- game only.
--
-- The shooter's game sees a shot as the ammunition in the weapon in its hand
-- going down (AVoyageWeaponBallistic.CurrentAmmoCount, read each tick) and
-- sends shot|<sound path>|<shots>. Every other game plays that sound at the
-- shooter's puppet, one shot after the other SPACING s apart. A reload raises
-- the count and is no shot. Weapons without ammunition (water jet, tools) are
-- not covered.
--
-- A sound not loaded here yet is asked for in the background (assets.lua);
-- the shots until it is in stay silent, a late bang would be wrong.
local log = require("log")
local assets = require("assets")

local M = {}

local CFG = {
    BALLISTIC = "/Script/Voyage.VoyageWeaponBallistic",
    ABILITY = "/Script/Voyage.EquipmentAbilityComponent",
    STATICS = "/Script/Engine.Default__GameplayStatics",
    MAX_SHOTS = 10,     -- per line; more in one tick is a refill, not shots
    SPACING = 0.06,     -- s between the shots of one line played here
}
M.CFG = CFG

local net, now
local localPC   -- kept for the same init as the other modules
local gear                  -- gear.lua: the equipment in the own hand
local own = { path = nil, obj = nil, count = nil }
local soundOf = {}          -- weapon actor path -> sound path or false (none found)
local sounds = {}           -- sound path -> loaded sound
local queue = {}            -- player -> { sound path, shots left, next time }
local missingLogged = {}

local function pathOf(o) return o:GetFullName():match("%S+%s+(%S+)") end

-- The weapon's shot sound: from its ability components, the melee one left out.
local function shotSound(w)
    local melee
    pcall(function()
        local m = w.MeleeAbilityComponent
        if m and m:IsValid() then melee = m:GetAddress() end
    end)
    for _, x in ipairs(w:K2_GetComponentsByClass(StaticFindObject(CFG.ABILITY)) or {}) do
        local c = x.get and x:get() or x
        local ok, s = pcall(function()
            if not c:IsValid() or c:GetAddress() == melee then return nil end
            local data = c.AbilityData
            if not (data and data:IsValid()) then return nil end
            local snd = data.Data.SfxData.AbilityActivationSound
            if snd and snd:IsValid() then return pathOf(snd) end
        end)
        if ok and s then return s end
    end
    return false
end

-- The own weapon in hand, its ammunition read; a drop is shots, sent.
local function watchOwn()
    local path = gear and gear.handPath
    if not path then own.path, own.obj, own.count = nil, nil, nil return end
    if path ~= own.path or not (own.obj and own.obj:IsValid()) then
        local w = StaticFindObject(path)
        own.path, own.count = path, nil
        local cls = StaticFindObject(CFG.BALLISTIC)
        own.obj = (w and w:IsValid() and cls and cls:IsValid() and w:IsA(cls)) and w or nil
    end
    local w = own.obj
    if not w then return end
    local n = w.CurrentAmmoCount
    if type(n) ~= "number" then return end
    local was = own.count
    own.count = n
    if not was or n >= was or was - n > CFG.MAX_SHOTS then return end
    local snd = soundOf[path]
    if snd == nil then
        snd = shotSound(w)
        soundOf[path] = snd
        log.debug("shots: weapon %s sounds %s", path:match("[^.]+$") or path, tostring(snd))
    end
    if snd then net.send("shot", snd, was - n) end
end

local function soundLoaded(path)
    local s = sounds[path]
    if s and s:IsValid() then return s end
    s = StaticFindObject(path)
    if s and s:IsValid() then sounds[path] = s return s end
    local loaded = assets.want(path)
    if loaded then sounds[path] = loaded return loaded end
    if not missingLogged[path] then
        missingLogged[path] = true
        log.debug("shots: sound %s not loaded yet, asked for", path)
    end
    return nil
end

local function play(id, path)
    local puppet = M.peers and M.peers.puppet(id)
    if not (puppet and puppet:IsValid()) then return end
    local s = soundLoaded(path)
    if not s then return end
    local at = (gear and gear.weaponSocketPoint and gear.weaponSocketPoint(puppet)) or puppet:K2_GetActorLocation()
    local gs = StaticFindObject(CFG.STATICS)
    gs:PlaySoundAtLocation(puppet, s, at, { Pitch = 0, Yaw = 0, Roll = 0 }, 1.0, 1.0, 0.0, nil, nil, puppet, nil)
end

function M.tick()
    local ok, err = pcall(watchOwn)
    if not ok then own.path, own.obj = nil, nil log.error("shots: own weapon: %s", tostring(err)) end
    local t = now()
    for id, q in pairs(queue) do
        if t >= q.at then
            local okP, errP = pcall(play, id, q.path)
            if not okP then log.error("shots: playing for player %s: %s", tostring(id), tostring(errP)) end
            q.left = q.left - 1
            if q.left <= 0 then queue[id] = nil else q.at = t + CFG.SPACING end
        end
    end
end

function M.handle(msg)
    if msg[1] ~= "shot" then return false end
    local id, path, n = msg.from, msg[3], math.floor(tonumber(msg[4]) or 1)
    if not (id and path) then return true end
    n = math.max(1, math.min(n, CFG.MAX_SHOTS))
    local q = queue[id]
    if q and q.path == path then q.left = q.left + n
    else queue[id] = { path = path, left = n, at = now() } end
    return true
end

function M.peerLeft(id) queue[id] = nil end

local listening = false
function M.init(netModule, localPCFn, nowFn, gearModule)
    net, localPC, now, gear = netModule, localPCFn, nowFn, gearModule
    if not listening and M.peers and M.peers.onLeave then
        listening = true
        M.peers.onLeave(function(id) M.peerLeft(id) end)
    end
end

function M.reset()
    own.path, own.obj, own.count = nil, nil, nil
    soundOf, queue, missingLogged = {}, {}, {}
end

return M
