-- The head lamp. The game toggles it in C++ (no hookable function on the
-- key), so the own lamp's SpotLight is polled and its state sent (lamp); the
-- other game shows a light of the same kind on the puppet's head, with the lamp's
-- own intensity, cone, reach and colour. The Nebula head light is a point light, not
-- a spot light, and was never sent (found by Bemno, upstream 2026-12-23). The light
-- of a glowstick in the hand goes the same way ("stick").
--
-- Up to eight players: the state goes to every other player, and each sender
-- has its own light on its own puppet (shown[msg.from]).
local M = { POINT_CLASS = "/Script/Engine.PointLightComponent" }

local POLL_EVERY = 0.25
-- Without a lamp the search went through every spot light in the world four
-- times a second; a lamp found is now only checked (still there, still on the
-- own pawn) and a new search made at most this often (2026-11-21).
local FIND_EVERY = 1
-- Where the game itself has the light: every head light actor hangs at this socket of
-- the body, its light at this place beside the head, a spot light along the look (read
-- from the head lights' own files and in the game, 2027-01-01). A fixed place over the
-- feet was behind a head bent forward, which then shaded the light.
local HEAD, HEAD_AT = "headSocket", { X = -20, Y = 2, Z = -20 }

local log = require("log")
local anim = require("anim")
local net, localPC, now
local lampPath, lastFind, lastPoll = nil, -100, -100
local sentState
-- What was last sent, to say it again to a player who comes later.
local sentOn, sentParams = false, {}
local stickParams        -- what was last said of the glowstick in the hand, nil: none
-- slot -> { light, on, params, dirty, puppetAddr }: that player's lamp as it
-- last said, and the SpotLightComponent on its puppet that shows it here.
local shown = {}
local sticks = {}          -- the same for the glowstick in that player's hand
-- The light is a hold (native.hold): it goes with its puppet, and IsValid on
-- it once freed is an access violation past every pcall.
local lightEntry = require("native").heldFields("light")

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

-- Whether this actor's class, or a class it is made from, says "headlight"
-- (any case): the Nebula head light is "...Nebula_HeadLight_C" (a guest
-- wearing it never sent its lamp, user 2026-12-12); a head light whose own
-- class is named otherwise but made from the game's headlight counts too.
-- Not any worn thing with a spot light: the water jet has one and was sent as
-- the lamp (2026-12-12 18:33).
-- How far up the class chain is looked (the head lights are two or three deep).
local CLASS_DEPTH = 10
local function headlightClass(a)
    local c = a:GetClass()
    for _ = 1, CLASS_DEPTH do
        if not c then return false end
        local ok, name = pcall(function() return c:GetFName():ToString() end)
        if not ok then return false end
        if name:lower():find("headlight", 1, true) then return true end
        local okS, super = pcall(function() return c:GetSuperStruct() end)
        c = okS and super or nil
        if c and c.IsValid and not c:IsValid() then return false end
    end
    return false
end

local function lit(c)
    local ok, v = pcall(function() return c:IsVisible() and (c.Intensity or 0) > 0 end)
    return ok and v or false
end

-- The headlight's light, if this attached actor is the headlight.
local multiLogged = false
local function headlightSpot(x, pawn)
    local a = x.get and x:get() or x
    if not (a and a:IsValid()) then return nil end
    if not headlightClass(a) then return nil end
    -- The same test as before: fastened to the own pawn itself.
    local pa = a:GetAttachParentActor()
    if not (pa and pa:IsValid() and pa:GetAddress() == pawn:GetAddress()) then return nil end
    -- A spot light is a point light to the engine: both kinds are found.
    local cs = a:K2_GetComponentsByClass(StaticFindObject(M.POINT_CLASS)) or {}
    if #cs > 1 and not multiLogged then
        multiLogged = true
        log.debug("lamp: the flashlight has %d lights, a lit one is used, else the first", #cs)
    end
    local first
    for _, e in ipairs(cs) do
        local c = e.get and e:get() or e
        if c and c:IsValid() then
            if lit(c) then return c end
            first = first or c
        end
    end
    return first
end

-- Among the actors fastened to the own pawn (P26): the search went through
-- every spot light of the world, about 1200 calls once a second whenever the
-- player has no lamp on, which is most of the time. A headlight on the pawn
-- is one of the actors attached to it, so this finds the same lamp.
-- Several headlights can hang on the pawn at once, all but one dark for good
-- (2026-12-11 live: three, the lit one the last): the one that is on is
-- taken, else the first, and a dark one is looked for again (poll).
local function findLamp()
    lastFind = now()
    lampPath = nil
    local pawn = localPC().Pawn
    if not (pawn and pawn:IsValid()) then return end
    local att = {}
    pawn:GetAttachedActors(att, true, false)
    for _, x in ipairs(att) do
        local ok, c = pcall(headlightSpot, x, pawn)
        if ok and c then
            lampPath = lampPath or pathOf(c)
            if lit(c) then lampPath = pathOf(c) return end
        end
    end
end

local function f2(v) return string.format("%.2f", tonumber(v) or 0) end

-- The last field: the kind (POINT for a point light, which has no cone).
local function paramsOf(c)
    local col = c.LightColor
    local point = c:GetClass():GetFName():ToString() == "PointLightComponent"
    return { f2(c.Intensity), point and "0" or f2(c.OuterConeAngle), point and "0" or f2(c.InnerConeAngle), f2(c.AttenuationRadius),
        tostring(col.R or 255), tostring(col.G or 255), tostring(col.B or 255), point and "P" or "S" }
end

-- The weapon in the hand as gear.lua last read it; one put away hangs at another socket.
local function pollStick()
    local gear = require("gear")
    local params
    if gear.weaponInHand and (gear.handPath or ""):find("Glowstick", 1, true) then
        local a = StaticFindObject(gear.handPath)
        local c = a and a:IsValid() and a:GetComponentByClass(StaticFindObject(M.POINT_CLASS))
        if c and c:IsValid() and lit(c) then params = paramsOf(c) end
    end
    local state = params and table.concat(params, "|") or ""
    if state == (stickParams and table.concat(stickParams, "|") or "") then return end
    stickParams = params
    if params then net.send("stick", "1", table.unpack(params)) else net.send("stick", "0") end
    log.debug("glowstick: %s", params and "in the hand" or "gone")
end

local function poll()
    lastPoll = now()
    if lampPath then
        local found = StaticFindObject(lampPath)
        local pawn = localPC().Pawn
        local okM, mine = pcall(function() return found and found:IsValid() and pawn and pawn:IsValid() and onPawn(found, pawn) end)
        if not (okM and mine) then lampPath = nil end
    end
    -- None found, or the one found is dark: maybe another headlight is the lit one.
    if now() - lastFind >= FIND_EVERY then
        local cur = lampPath and StaticFindObject(lampPath)
        if not (cur and cur:IsValid() and lit(cur)) then findLamp() end
    end
    local c = lampPath and StaticFindObject(lampPath)
    local on, params = false, {}
    if c and c:IsValid() then
        on = lit(c)
        if on then
            pcall(function() params = paramsOf(c) end)
        end
    end
    local state = on and ("1|" .. table.concat(params, "|")) or "0"
    if state ~= sentState then
        sentState, sentOn, sentParams = state, on, params
        if on then net.send("lamp", "1", table.unpack(params)) else net.send("lamp", "0") end
        log.debug("lamp: %s", on and "on" or "off")
    end
end

-- The state is only sent when it changes, so a player who comes later (or
-- whose world was loaded anew) is told once, alone. A lamp that is off needs
-- no telling: that is what a player without a lamp message shows.
local function resendTo(id)
    if not id then return end
    if sentState ~= nil and sentOn then net.sendTo(id, "lamp", "1", table.unpack(sentParams)) end
    if stickParams then net.sendTo(id, "stick", "1", table.unpack(stickParams)) end
end

-- The other players' lamps ---------------------------------------------------

-- A SpotLightComponent made on the puppet itself, as gear.lua puts the worn
-- meshes there. Until 2026-12-12 a SpotLight actor was summoned through the
-- console and looked for among every spot light of the world afterwards; no
-- log ever showed one fastened to a puppet, and the others never saw a lamp.
local SPOT_CLASS = "/Script/Engine.SpotLightComponent"
local HAND = "hand_rSocket"
local IDENTITY = { Translation = { X = 0, Y = 0, Z = 0 }, Rotation = { X = 0, Y = 0, Z = 0, W = 1 }, Scale3D = { X = 1, Y = 1, Z = 1 } }

local function makeLight(puppet, point, inHand)
    local path = point and M.POINT_CLASS or SPOT_CLASS
    local cls = StaticFindObject(path)
    if not (cls and cls:IsValid()) then error("no " .. path, 0) end
    local l = puppet:AddComponentByClass(cls, true, IDENTITY, false)
    if not (l and l:IsValid()) then error("AddComponentByClass gave no light", 0) end
    pcall(function() l:SetMobility(2) end)
    l:K2_AttachToComponent(anim.mesh(puppet), FName(inHand and HAND or HEAD), 2, 2, 2, false)
    if not inHand then l:K2_SetRelativeLocationAndRotation(HEAD_AT, Rot(0, 90, 0), false, {}, true) end
    return l
end

local function takeOff(l)
    -- The owner as the argument: given anything else UE refuses ("May not destroy component").
    if l then pcall(function() l:K2_DestroyComponent(l:GetOwner()) end) end
end

local function applyShown(id, s, inHand)
    local puppet = M.peers and M.peers.puppet(id)
    if not (puppet and puppet:IsValid()) then return end
    local addr = puppet:GetAddress()
    local l = s.light
    if l and s.puppetAddr == addr and s.point ~= s.made then takeOff(l) l = nil end      -- another lamp, of the other kind
    if not (l and s.puppetAddr == addr) then
        s.light = nil
        -- Off and nothing made yet: nothing to show.
        if not s.on then s.dirty = false return end
        l = makeLight(puppet, s.point, inHand)
        s.light, s.puppetAddr, s.made = l, addr, s.point
        log.debug("lamp: %s for player %d on the puppet", inHand and "glowstick" or "lamp", id)
    end
    local p = s.params
    if p then
        pcall(function() l:SetIntensity(p[1]) end)
        if not s.point then
            pcall(function() l:SetOuterConeAngle(p[2]) end)
            pcall(function() l:SetInnerConeAngle(p[3]) end)
        end
        pcall(function() l:SetAttenuationRadius(p[4]) end)
        pcall(function() l:SetLightColor({ R = p[5] / 255, G = p[6] / 255, B = p[7] / 255, A = 1 }, true) end)
    end
    pcall(function() l:SetVisibility(s.on, false) end)
    s.dirty = false
end

-- A player left: the light goes with its puppet; one left on a puppet that
-- stays (the slot's next player) is taken off.
local function peerLeft(id)
    for _, set in ipairs({ shown, sticks }) do
        local s = set[id]
        set[id] = nil
        takeOff(s and s.light)
    end
end

local listening = false

-- consoleFn and puppetFunction are no longer used (the summon is gone); the
-- signature stays for main.lua.
function M.init(netModule, logFn, localPCFn, nowFn, _consoleFn, _puppetFunction)
    net, log, localPC, now = netModule, log.of(logFn), localPCFn, nowFn
    -- init runs again for every session; the listeners are added once.
    if not listening and M.peers then
        listening = true
        M.peers.onLeave(function(id) peerLeft(id) end)
        -- A puppet has been made: that player is in the world and listening.
        M.peers.onPuppet(function(id) resendTo(id) end)
    end
end

-- gameev.lua: the game's own call for what this module looks at was heard.
function M.soon() lastPoll = -100 end

function M.reset()
    lampPath, lastFind, lastPoll, sentState = nil, -100, -100, nil
    sentOn, sentParams, stickParams = false, {}, nil
    -- The lights went with the world's puppets. What the others said stands
    -- (they say it again only if their world was loaded anew too); those who
    -- leave are dropped in peerLeft.
    for _, set in ipairs({ shown, sticks }) do
        for _, s in pairs(set) do s.light, s.puppetAddr, s.dirty = nil, nil, true end
    end
end

function M.tick()
    if now() - lastPoll >= POLL_EVERY then
        poll()
        pcall(pollStick)
    end
    for id, s in pairs(shown) do M.keepUp(id, s) end
    for id, s in pairs(sticks) do M.keepUp(id, s, true) end
end

function M.keepUp(id, s, inHand)
    -- A new puppet for the same player (after a world load): the light
    -- is made on it without waiting for the next lamp message.
    if not s.dirty and s.on then
        local puppet = M.peers and M.peers.puppet(id)
        if puppet and puppet:IsValid() and puppet:GetAddress() ~= s.puppetAddr then s.dirty = true end
    end
    if s.dirty then
        local ok, err = pcall(applyShown, id, s, inHand)
        if not ok then log.error("lamp error: %s", tostring(err)) s.dirty = false end
    end
end

function M.handle(msg)
    if msg[1] == "ready" then
        -- A guest's world has settled (power.lua answers it; not consumed here).
        pcall(resendTo, msg.from)
        return false
    end
    local set = msg[1] == "lamp" and shown or msg[1] == "stick" and sticks
    if not set then return false end
    local id = msg.from
    if not id then return true end
    local s = set[id]
    if not s then
        s = lightEntry({ on = false, params = nil })
        set[id] = s
    end
    s.on = msg[3] == "1"
    if s.on then
        s.params, s.point = {}, msg[11] == "P"
        for i = 4, 10 do s.params[#s.params + 1] = tonumber(msg[i]) or 0 end
    end
    s.dirty = true
    return true
end

return M
