-- The head lamp. The game toggles it in C++ (no hookable function on the
-- key), so the own lamp's SpotLight is polled and its state sent (lamp); the
-- other game shows a spot light on the puppet's head, with the lamp's own
-- intensity, cone, reach and colour.
--
-- Up to eight players: the state goes to every other player, and each sender
-- has its own light on its own puppet (shown[msg.from]).
local M = {}

local POLL_EVERY = 0.25
-- Without a lamp the search went through every spot light in the world four
-- times a second; a lamp found is now only checked (still there, still on the
-- own pawn) and a new search made at most this often (2026-11-21).
local FIND_EVERY = 1
local HEAD_UP, HEAD_AHEAD, PITCH = 160, 20, -10

local dlog = require("dbg").log
local anim = require("anim")
local net, log, localPC, now, console, puppetFn
local lampPath, lastFind, lastPoll = nil, -100, -100
local sentState
-- What was last sent, to say it again to a player who comes later.
local sentOn, sentParams = false, {}
-- slot -> { path, on, params, dirty, puppetAddr }: that player's lamp as it
-- last said, and the SpotLight actor that shows it here.
local shown = {}
-- The one summon under way: { id, before, t }. "summon" gives no handle on
-- what it made, so the new light is the SpotLight that was not there before;
-- with two asked for at once, both players would take the same one.
local summoning

local function pathOf(obj)
    return obj:GetFullName():match("%S+%s+(%S+)")
end

-- The own lamp: a SpotLightComponent on a headlight actor fastened to the
-- own pawn.
local function onPawn(c, pawn)
    local o = c:GetOwner()
    if not (o and o:IsValid()) then return false end
    local pa = o:GetAttachParentActor()
    return pa and pa:IsValid() and pa:GetAddress() == pawn:GetAddress()
end

-- The headlight's spot light, if this attached actor is the headlight.
local multiLogged = false
local function headlightSpot(x, pawn)
    local a = x.get and x:get() or x
    if not (a and a:IsValid()) then return nil end
    if not a:GetClass():GetFName():ToString():find("Headlight", 1, true) then return nil end
    -- The same test as before: fastened to the own pawn itself.
    local pa = a:GetAttachParentActor()
    if not (pa and pa:IsValid() and pa:GetAddress() == pawn:GetAddress()) then return nil end
    local cs = a:K2_GetComponentsByClass(StaticFindObject("/Script/Engine.SpotLightComponent")) or {}
    if #cs > 1 and not multiLogged then
        multiLogged = true
        dlog("lampa: strålkastaren har %d spotljus, det första används", #cs)
    end
    for _, e in ipairs(cs) do
        local c = e.get and e:get() or e
        if c and c:IsValid() then return c end
    end
end

-- Among the actors fastened to the own pawn (P26): the search went through
-- every spot light of the world, about 1200 calls once a second whenever the
-- player has no lamp on, which is most of the time. A headlight on the pawn
-- is one of the actors attached to it, so this finds the same lamp.
local function findLamp()
    lastFind = now()
    lampPath = nil
    local pawn = localPC().Pawn
    if not (pawn and pawn:IsValid()) then return end
    local att = {}
    pawn:GetAttachedActors(att, true, false)
    for _, x in ipairs(att) do
        local ok, c = pcall(headlightSpot, x, pawn)
        if ok and c then lampPath = pathOf(c) return end
    end
end

local function f2(v) return string.format("%.2f", tonumber(v) or 0) end

local function poll()
    lastPoll = now()
    if lampPath then
        local found = StaticFindObject(lampPath)
        local pawn = localPC().Pawn
        local okM, mine = pcall(function() return found and found:IsValid() and pawn and pawn:IsValid() and onPawn(found, pawn) end)
        if not (okM and mine) then lampPath = nil end
    end
    if not lampPath and now() - lastFind >= FIND_EVERY then findLamp() end
    local c = lampPath and StaticFindObject(lampPath)
    local on, params = false, {}
    if c and c:IsValid() then
        local okV, v = pcall(function() return c:IsVisible() and (c.Intensity or 0) > 0 end)
        on = okV and v or false
        if on then
            pcall(function()
                local col = c.LightColor
                params = { f2(c.Intensity), f2(c.OuterConeAngle), f2(c.InnerConeAngle), f2(c.AttenuationRadius),
                    tostring(col.R or 255), tostring(col.G or 255), tostring(col.B or 255) }
            end)
        end
    end
    local state = on and ("1|" .. table.concat(params, "|")) or "0"
    if state ~= sentState then
        sentState, sentOn, sentParams = state, on, params
        if on then net.send("lamp", "1", table.unpack(params)) else net.send("lamp", "0") end
        dlog("lampa: %s", on and "på" or "av")
    end
end

-- The state is only sent when it changes, so a player who comes later (or
-- whose world was loaded anew) is told once, alone. A lamp that is off needs
-- no telling: that is what a player without a lamp message shows.
local function resendTo(id)
    if not id or sentState == nil or not sentOn then return end
    net.sendTo(id, "lamp", "1", table.unpack(sentParams))
end

-- The other players' lamps ---------------------------------------------------

-- keep: the actors themselves, else only which addresses there are (the
-- set from before a summon is kept over ticks, and no UObject is).
local function listSpots(keep)
    local set = {}
    local ok, found = pcall(FindObjects, 0, "SpotLight", "", 0, 0x10, false)
    for _, a in ipairs((ok and found) or {}) do pcall(function() set[a:GetAddress()] = keep and a or true end) end
    return set
end

-- The SpotLight that the summon under way has made, if it is there yet.
local function summoned()
    summoning.scanAt = now()
    for addr, s in pairs(listSpots(true)) do
        if not summoning.before[addr] and not s:GetFullName():find("Default__", 1, true) then return s end
    end
end

-- Looked for right after the summon (it is made inside the console call),
-- then at most this often until SUMMON_WAIT: each look walks every spot
-- light, and it was every tick before (P6).
local SUMMON_SCAN, SUMMON_WAIT = 1, 3
local function scanDue() return now() - (summoning.scanAt or -100) >= SUMMON_SCAN end

local function applyShown(id, s)
    local puppet = M.peers and M.peers.puppet(id)
    if not puppet then return end
    local a = s.path and StaticFindObject(s.path)
    if not (a and a:IsValid()) then
        s.path = nil
        if not s.on then s.dirty = false return end
        if summoning and now() - summoning.t < SUMMON_WAIT then
            -- One summon at a time: another player's light is on its way.
            if summoning.id ~= id or not scanDue() then return end
            a = summoned()
            if not a then return end
            s.path, summoning = pathOf(a), nil
        else
            summoning = { id = id, before = listSpots(false), t = now() }
            console("summon SpotLight")
            a = summoned()
            if not a then return end
            s.path, summoning = pathOf(a), nil
        end
    end
    local l = a.LightComponent or a.SpotLightComponent
    if not (l and l:IsValid()) then return end
    local pa
    pcall(function() pa = a:GetAttachParentActor() end)
    if not (pa and pa:IsValid() and pa:GetAddress() == puppet:GetAddress()) then
        pcall(function() l:SetMobility(2) end)
        pcall(function() a.RootComponent:SetMobility(2) end)
        -- On the body mesh (anim.mesh): its origin is at the feet and the
        -- character looks along its right vector, with either kind of puppet.
        a:K2_AttachToComponent(anim.mesh(puppet), FName("None"), 0, 0, 0, false)
        a.RootComponent:K2_SetRelativeLocationAndRotation({ X = 0, Y = HEAD_AHEAD, Z = HEAD_UP },
            Rot(PITCH, 90, 0), false, {}, true)
        dlog("lampa: lampan för spelare %d fäst vid dockan", id)
    end
    s.puppetAddr = puppet:GetAddress()
    local p = s.params
    if p then
        pcall(function() l:SetIntensity(p[1]) end)
        pcall(function() l:SetOuterConeAngle(p[2]) end)
        pcall(function() l:SetInnerConeAngle(p[3]) end)
        pcall(function() l:SetAttenuationRadius(p[4]) end)
        pcall(function() l:SetLightColor({ R = p[5] / 255, G = p[6] / 255, B = p[7] / 255, A = 1 }, true) end)
    end
    pcall(function() l:SetVisibility(s.on, false) end)
    s.dirty = false
end

-- A player left: its light is an actor of its own and would stay hanging in
-- the air where the puppet stood, so it is destroyed here.
local function peerLeft(id)
    local s = shown[id]
    shown[id] = nil
    if not s then return end
    local a = s.path and StaticFindObject(s.path)
    if a and a:IsValid() then pcall(function() a:K2_DestroyActor() end) end
    -- Its light may still be on its way (summoning.id): M.tick takes it away.
end

local listening = false

function M.init(netModule, logFn, localPCFn, nowFn, consoleFn, puppetFunction)
    net, log, localPC, now, console, puppetFn = netModule, logFn, localPCFn, nowFn, consoleFn, puppetFunction
    -- init runs again for every session; the listeners are added once.
    if not listening and M.peers then
        listening = true
        M.peers.onLeave(function(id) peerLeft(id) end)
        -- A puppet has been made: that player is in the world and listening.
        M.peers.onPuppet(function(id) resendTo(id) end)
    end
end

function M.reset()
    lampPath, lastFind, lastPoll, sentState = nil, -100, -100, nil
    sentOn, sentParams, summoning = false, {}, nil
    -- The lights went with the world. What the others said stands (they say
    -- it again only if their world was loaded anew too); those who leave are
    -- dropped in peerLeft.
    for _, s in pairs(shown) do
        s.path, s.puppetAddr, s.dirty = nil, nil, true
    end
end

function M.tick()
    if now() - lastPoll >= POLL_EVERY then poll() end
    -- A light summoned for a player who then left or switched the lamp off
    -- belongs to nobody: taken away when it shows up.
    if summoning then
        local s = shown[summoning.id]
        if not (s and s.on) then
            local ok, a = false, nil
            if scanDue() then ok, a = pcall(summoned) end
            if ok and a then
                pcall(function() a:K2_DestroyActor() end)
                summoning = nil
            elseif now() - summoning.t >= SUMMON_WAIT then
                summoning = nil
            end
        end
    end
    for id, s in pairs(shown) do
        -- A new puppet for the same player (after a world load): the light
        -- is fastened to it without waiting for the next lamp message.
        if s.path and not s.dirty then
            local puppet = M.peers and M.peers.puppet(id)
            if puppet and puppet:GetAddress() ~= s.puppetAddr then s.dirty = true end
        end
        if s.dirty or (s.on and not s.path) then
            local ok, err = pcall(applyShown, id, s)
            if not ok then log("lampa-fel: %s", tostring(err)) s.dirty = false end
        end
    end
end

function M.handle(msg)
    if msg[1] == "ready" then
        -- A guest's world has settled (power.lua answers it; not consumed here).
        pcall(resendTo, msg.from)
        return false
    end
    if msg[1] ~= "lamp" then return false end
    local id = msg.from
    if not id then return true end
    local s = shown[id]
    if not s then
        s = { path = nil, on = false, params = nil }
        shown[id] = s
    end
    s.on = msg[3] == "1"
    if s.on then
        s.params = {}
        for i = 4, 10 do s.params[#s.params + 1] = tonumber(msg[i]) or 0 end
    end
    s.dirty = true
    return true
end

return M
