-- The electric pistol's lightning. A shot shows the weapon's ray spline meshes
-- (RaysCyl) for about 0.1 s, with start and end in world space (from the
-- muzzle to where the bolts strike; tested 2026-11-18). The firing game polls
-- them every frame and sends the rays of each shot; the other game draws the
-- same rays from spline meshes of its own for as long.
--
-- Up to eight players: everything goes to every other player (net.send), and
-- what is drawn is kept per sender (rx[msg.from]): each player has its own
-- rays and its own effects on its own puppet.
local M = {}
local crumb = require("crumb")
local log = require("log")
local assets = require("assets")
local anim = require("anim")
local net, localPC, now

local SPLINE_CLASS = "/Script/Engine.SplineMeshComponent"
-- The sender says when its rays went out (a zap without rays), so SHOW_SECONDS
-- is only what a beam lasts when that never comes. It was 0.12 with the next
-- zap due after 0.10-0.13 s: a held beam blinked whenever one came a little
-- late, which through the host to another guest is most of the time. Rays
-- that stand still now go out only with the header (HEADER_EVERY, 0.5 s), so
-- a steady beam must last past that with room for a late line.
local REFRESH_SECONDS, SHOW_SECONDS = 2, 0.8

local rays, lastRefresh = {}, -100   -- the held weapon's ray component paths
local raysFor = nil                  -- address of the weapon they are of
local wasVisible = false
local lastSentAt = 0
-- The rays of the last zap line sent (geometry only): the same again goes out
-- only with the next header. Rays that stood still were sent 10 times a
-- second all the same: 21 % of a host's lines, alone in the world (2026-12-03).
local lastGeo = nil

local function pathOf(o) return o:GetFullName():match("%S+%s+(%S+)") end
local UEHelpers = require("UEHelpers")
local function v3(v) return string.format("%.0f,%.0f,%.0f", v.X, v.Y, v.Z) end

-- Class objects, looked up once (and again when no longer valid), P25.
local classes = {}
local function classOf(path)
    local c = classes[path]
    if c and c:IsValid() then return c end
    c = StaticFindObject(path)
    classes[path] = c
    return c
end

-- Only the weapon in the hand has rays to send (P25): the stowed electric
-- pistol's rays were read every frame, and the component list fetched anew
-- every REFRESH_SECONDS whatever was held.
local function refresh(weapon)
    lastRefresh = now()
    rays, raysFor = {}, nil
    if not weapon then return end
    raysFor = weapon:GetAddress()
    for _, e in ipairs(weapon:K2_GetComponentsByClass(classOf(SPLINE_CLASS)) or {}) do
        local c = e.get and e:get() or e
        rays[#rays + 1] = pathOf(c)
    end
end

-- The zap line (P15). A shot was about 450 bytes 10 times a second per
-- shooter, the mesh and material paths and every ray's scales in each line
-- although they stay the same for the whole shot. Now:
--   zap|H|<mesh>|<material>|<header per ray>|<rays>   at a shot's start and
--                                                     every HEADER_EVERY s
--   zap|-|<rays>                                      in between
--   zap|0                                             the shot is over
-- A header is "ssX,ssY,esX,esY,axis,wsX,wsY,wsZ" (start and end scale, the
-- forward axis, the component's world scale), a ray "sx,sy,sz,stx,sty,stz,
-- dx,dy,dz,etx,ety,etz" in whole cm: start, start tangent, end minus start,
-- end tangent. Rays and headers are separated by ";".
-- Every line of the first HEADER_START s of a shot carries the header: the
-- first one goes reliably, and resent (about 0.2 s later) it comes after the
-- unreliable lines sent since and net.lua drops it as older. Without a header
-- in those, a receiver that had none drew nothing until HEADER_EVERY.
local HEADER_EVERY, HEADER_START = 0.5, 0.3
local lastHeaderAt, shotAt = -100, -100
local visibleNow = {}       -- reused: the ray components visible in this poll

local function rayLine(c)
    local s, st, e, et = c:GetStartPosition(), c:GetStartTangent(), c:GetEndPosition(), c:GetEndTangent()
    return string.format("%.0f,%.0f,%.0f,%.0f,%.0f,%.0f,%.0f,%.0f,%.0f,%.0f,%.0f,%.0f", s.X, s.Y, s.Z, st.X, st.Y, st.Z,
        e.X - s.X, e.Y - s.Y, e.Z - s.Z, et.X, et.Y, et.Z)
end

-- The rays' thickness and axis: without them the copies were drawn at scale
-- 1, a broad sheet out of the puppet (2026-11-18).
local function rayHeader(c)
    local ss, es, ws = c:GetStartScale(), c:GetEndScale(), c:K2_GetComponentScale()
    return string.format("%.4f,%.4f,%.4f,%.4f,%d,%.4f,%.4f,%.4f", ss.X, ss.Y, es.X, es.Y, c:GetForwardAxis(), ws.X, ws.Y, ws.Z)
end

-- Sending: every frame, cheap (a visibility read per ray); the geometry only
-- when a line is due.
local function poll(weapon)
    local addr = weapon and weapon:GetAddress() or nil
    if addr ~= raysFor or now() - lastRefresh >= REFRESH_SECONDS then refresh(weapon) end
    if #rays == 0 then
        -- The end of a shot goes reliably: zap lines go unreliable, and a
        -- lost last one left the rays drawn at the others.
        if wasVisible then net.sendSure("zap", "0") end
        wasVisible = false
        return
    end
    local vis = visibleNow
    local n = 0
    for _, path in ipairs(rays) do
        local c = StaticFindObject(path)
        if c and c:IsValid() and c:IsVisible() then
            n = n + 1
            vis[n] = c
        end
    end
    for i = n + 1, #vis do vis[i] = nil end
    local visible = n > 0
    -- A new shot, or the rays moved while the trigger is held.
    if visible and (not wasVisible or now() - lastSentAt >= 0.1) then
        lastSentAt = now()
        local geo = {}
        for i = 1, n do geo[i] = rayLine(vis[i]) end
        local geoLine = table.concat(geo, ";")
        if not wasVisible then shotAt = now() end
        if not wasVisible or now() - shotAt < HEADER_START or now() - lastHeaderAt >= HEADER_EVERY then
            lastHeaderAt = now()
            local hdr = {}
            for i = 1, n do hdr[i] = rayHeader(vis[i]) end
            local c = vis[1]
            local mesh = c.StaticMesh and c.StaticMesh:IsValid() and pathOf(c.StaticMesh)
            local m = c:GetMaterial(0)
            local material = m and m:IsValid() and pathOf(m)
            -- The first line of a shot goes reliably: a short shot (one poll)
            -- is that line alone, and nothing repeats it, and it carries the
            -- header every later line needs. The 10 Hz refresh while the
            -- trigger is held may be lost (the next one replaces it).
            local send = wasVisible and net.send or net.sendSure
            send("zap", "H", mesh or "-", material or "-", table.concat(hdr, ";"), geoLine)
            lastGeo = geoLine
        elseif geoLine ~= lastGeo then
            net.send("zap", "-", geoLine)
            lastGeo = geoLine
        end
    elseif wasVisible and not visible then
        -- The shot is over: the others hide the rays now, as here (reliably).
        net.sendSure("zap", "0")
    end
    wasVisible = visible
    -- No game object is kept to a later frame (they crashed UE4SS, boat.lua).
    for i = 1, n do vis[i] = nil end
end

-- Muzzle flashes of the projectile weapons. A shot is the ammunition going
-- down (ballistic guns), else a sound component added to the held weapon
-- (bolt sniper, 2026-11-18); the flash itself is a Niagara
-- system spawned loose in the world, so at a shot the effect next to the
-- weapon is looked for once per weapon class and remembered with its place
-- relative to the weapon (fixed by the weapon's mesh): one search per gun
-- type for the whole session.
--
-- Where: the C++ part hears from the engine of every Niagara component made
-- (native.watchNew, from the moment a gun is drawn), and at the shot only the
-- newest of those are looked at, a few microseconds. Without the DLL the walk
-- over every Niagara component in the world is left, 60 to 110 ms in one
-- frame (host alone, 2026-12-14), so then:
--  * a class with nothing found at two shots FX_RETRY s apart is not searched
--    again. Two, not one, for a first shot whose flash was not yet spawned.
-- Either way only weapons that fire ammunition: the others have no muzzle
-- flash (a flamethrower's flame goes by "wfx").
local AUDIO_CLASS = "/Script/Engine.AudioComponent"
local NIAGARA_CLASS = "/Script/Niagara.NiagaraComponent"
local FX_RETRY = 20
local MAX_MISSES = 2
local native = require("native")
local flashMark = nil      -- mark of the new Niagara components (native), nil: no DLL / not watching
local held = nil
local flashOf = {}         -- weapon class -> { path, loc, rot (relative to the weapon), t }
local noFlashUntil = {}    -- weapon class -> time before which no new search
local misses = {}          -- weapon class -> searches that found nothing
-- Flashes spawned here for other players' shots (component path -> time): one
-- of those next to the own weapon must not be learnt as the own flash.
local othersFlash = {}

-- The weapon in the hand, worked out by zap itself HAND_EVERY s apart and
-- reused in between (P25): gear.lua's own look (weaponInHand) is a second
-- apart, and a weapon drawn and fired within it sent no rays. The weapons
-- are gear's list (every POLL_SECONDS), their actors kept until it changes.
local HAND_EVERY = 0.1
-- The weapon and the actors are holds (native.hold): a weapon put away or
-- dropped is freed, and IsValid on it then is an access violation past every
-- pcall. hand.has: a weapon was found (hand.weapon nil then means gone).
local hand = { at = -100, has = false, list = nil, actors = native.heldMap() }
native.heldFields("weapon")(hand)
local function heldWeapon()
    local t = now()
    if t - hand.at < HAND_EVERY then
        local w = hand.weapon
        if w or not hand.has then return w end
    end
    hand.at = t
    local okG, gear = pcall(require, "gear")
    if not okG then hand.weapon, hand.has = nil, false return nil end
    local paths = gear.weaponPaths or {}
    if paths ~= hand.list then
        hand.list, hand.actors = paths, native.heldMap()
    end
    hand.weapon, hand.has = nil, false
    for i, path in ipairs(paths) do
        local a = hand.actors[i]
        if not a then
            -- Gone from gear's holds: not looked up by path (13 ms a miss).
            a = gear.weaponActors and gear.weaponActors[i]
            if a == nil and not gear.weaponActors then a = StaticFindObject(path) end
            hand.actors[i] = a
        end
        if a and a:IsValid() and a.RootComponent:GetAttachSocketName():ToString():find("hand", 1, true) then
            hand.weapon, hand.has = a, true
            return a
        end
    end
end

local function learnFlash(a, cls)
    local kml = UEHelpers.GetKismetMathLibrary()
    local wt = a:GetTransform()
    local wl = a:K2_GetActorLocation()
    local best, bestD
    local candidates
    if flashMark then
        flashMark, candidates = native.newSince(flashMark, 12)
    else
        candidates = FindObjects(0, "NiagaraComponent", "", 0, 0x10, false) or {}
    end
    for _, c in ipairs(candidates) do
        pcall(function()
            if not c:IsValid() then return end
            local sys = c:GetAsset()
            local name = sys and sys:IsValid() and sys:GetFName():ToString() or ""
            if not (name:find("Muzzle", 1, true)) then return end
            if othersFlash[pathOf(c)] then return end
            local l = c:K2_GetComponentLocation()
            local d = math.sqrt((l.X - wl.X) ^ 2 + (l.Y - wl.Y) ^ 2 + (l.Z - wl.Z) ^ 2)
            if d < 300 and (not bestD or d < bestD) then
                best = { path = pathOf(sys), loc = kml:InverseTransformLocation(wt, l),
                    rot = kml:InverseTransformRotation(wt, c:K2_GetComponentRotation()), t = now() }
                bestD = d
            end
        end)
    end
    if best then
        flashOf[cls] = best
        log.debug("lightning: %s muzzle %s", cls, best.path:match("[^.]+$"))
    end
end

-- A ballistic gun's shot is its ammunition going down (CurrentAmmoCount, one
-- read a frame): the bolt gun plays its shots on one MetaSound that stays on
-- the weapon, and no new sound component came per shot, so no flash went out
-- (user 2026-12-14). A drop by
-- more than this in one frame is no shot (shots.lua MAX_SHOTS).
local BALLISTIC_CLASS = "/Script/Voyage.VoyageWeaponBallistic"
local MAX_AMMO_DROP = 10
local heldAmmo = nil  -- the held ballistic gun's ammunition last frame, nil: not ballistic

local function isBallistic(a)
    local cls = classOf(BALLISTIC_CLASS)
    local ok, yes = pcall(function() return cls ~= nil and cls:IsValid() and a:IsA(cls) end)
    return ok and yes == true
end

-- Every frame while a ballistic gun is held: no closure per call.
local function readAmmo(a) return a.CurrentAmmoCount end
local function ammoOf(a)
    local ok, n = pcall(readAmmo, a)
    return ok and type(n) == "number" and n or nil
end

-- Class name of the held weapon when it fires ammunition, false otherwise. The
-- game's own class says it (AVoyageWeaponBallistic). By name it was every
-- BP_Weapon_*: the Rhino dismantle tool is BP_Weapon_Petrol_Grinder, a weapon
-- run on fuel (AVoyageWeaponResource, like the flamethrowers and the electric
-- guns), so its sounds were left to the shots, which have none (2026-12-16).
local heldGun = nil
local function pollShots(a)
    if not a then held, heldGun, heldAmmo = nil, nil, nil return end
    local addr = a:GetAddress()
    if held ~= addr then
        held = addr
        heldGun = isBallistic(a) and require("alive").class(a) or false
        heldAmmo = heldGun and ammoOf(a) or nil
        -- A gun whose flash is not known yet: hear of new effects from now on.
        if heldGun and not flashOf[heldGun] and not flashMark then flashMark = native.watchNew(classOf(NIAGARA_CLASS)) end
        return
    end
    if not heldGun then return end
    local n = ammoOf(a)
    if not n then return end
    local was = heldAmmo or n
    heldAmmo = n
    if n >= was or was - n > MAX_AMMO_DROP then return end
    local cls = heldGun
    local f = flashOf[cls]
    local fast = flashMark ~= nil
    if not f and (fast or ((misses[cls] or 0) < MAX_MISSES and now() >= (noFlashUntil[cls] or 0))) then
        learnFlash(a, cls)
        if not flashOf[cls] and not fast then
            misses[cls] = (misses[cls] or 0) + 1
            noFlashUntil[cls] = now() + FX_RETRY
            if misses[cls] >= MAX_MISSES then log.debug("lightning: %s has no muzzle flash, not searched again", cls) end
        end
        f = flashOf[cls]
    end
    if not f then return end
    local kml = UEHelpers.GetKismetMathLibrary()
    local wt = a:GetTransform()
    local l = kml:TransformLocation(wt, f.loc)
    local r = kml:TransformRotation(wt, f.rot)
    -- UE4SS 4.0 returns a rotator's pitch as "pitch" (Yaw and Roll as named).
    local function rot(x) return string.format("%.1f,%.1f,%.1f", x.pitch or RotP(x) or 0, x.Yaw or 0, x.Roll or 0) end
    -- Also relative to the bone the weapon hangs on (as wfx): the other game
    -- fastens the flash to the puppet's weapon there. In world space alone it
    -- flashed where the shooter stood, ahead of the puppet shown behind it
    -- (user 2026-12-14). An older game reads only the world place.
    local okS, socket, sl, sr = pcall(function()
        local root = a.RootComponent
        local sock = root:GetAttachSocketName():ToString()
        local st = root:GetAttachParent():GetSocketTransform(FName(sock), 0)
        return sock, kml:InverseTransformLocation(st, l), kml:InverseTransformRotation(st, r)
    end)
    if okS and socket and sl and sr then
        net.send("fx", f.path, v3(l), rot(r), socket, v3(sl), rot(sr))
    else
        net.send("fx", f.path, v3(l), rot(r))
    end
end

-- Effects on the held weapon (the flamethrower's flame, smoke and heat haze
-- are Niagara components on it, 2026-11-20): each one switching on or off
-- is sent with its place relative to the hand bone; the other game runs the
-- same system attached to the puppet's hand.
-- Firing adds components of its own (the flame jet was not among those on the
-- weapon when drawn, 2026-11-20), so the list is read again now and then.
local FX_RESCAN = 0.3
-- fxOn: key -> the fields sent with "on" (true when there was nothing to send),
-- kept so that a player who comes later can be told what is running.
local fxHeld, fxComps, fxOn, fxScanAt = nil, {}, {}, -100

-- An effect component of the held weapon: by its DLL handle (native.keep),
-- by path only without the DLL. The path lookup of a spent effect took about
-- 5 ms each, and every frame looked up every one (169 ms, 2026-12-14).
local function fxComp(f)
    if f.h then return native.get(f.h) end
    return StaticFindObject(f.path)
end

local function releaseFx()
    for _, f in ipairs(fxComps) do native.release(f.h) end
end

-- The sounds of whatever is held (user 2026-12-16: the others did not hear the
-- Rhino dismantle tool). The shots of a weapon with ammunition go by
-- shots.lua; everything else plays on audio components of its own, which the
-- other games never have. No tool or sound is named here: each component's
-- sound goes over with the state the game gives it (soundState). The Rhino's
-- engine and blade play from the moment it is drawn, silent until the game
-- sends them "ToolStart" (read from its blueprint, 2026-12-16): those
-- triggers go over as well, heard through the DLL (native.onName).
-- The DLL tells of every sound component the game makes, as it makes it
-- (native.follow); those of the held tool are kept by handle. The
-- tool's component list is read once, when it is drawn, for the ones it was
-- made with: read every frame it cost 60-130 ms frames while grinding
-- (2026-12-14). That a sound ended is not told by the engine (a stopped
-- component lives on until the next garbage collection), so the few kept ones
-- are asked every SND_EVERY s. A sound starting or stopping is sent (wsnd),
-- and the other game plays it at the puppet's hand for as long. A sound still
-- on is said again every SND_AGAIN s, and the other game lets one go that was
-- not said for SND_LOST s: a lost "off" or a sender that crashed leaves no
-- grinding without end.
local SND_EVERY, SND_AGAIN, SND_LOST = 0.1, 2, 5
local sndOn, sndAt, sndHeld = {}, -100, nil   -- sndOn: sound path -> { socket, at (last sent), state }
local sndKept, sndNew = {}, nil               -- handles of the tool's sound components; the follower
local sndOthers = {}                          -- sounds of other owners, each logged once
local function dropSounds()
    for _, h in ipairs(sndKept) do native.release(h) end
    sndKept = {}
end
local function keepToolSound(c)
    local h = native.keep(c)
    if h then sndKept[#sndKept + 1] = h end
end
-- EAudioParameterType -> how a parameter is written.
local PARAM = {
    [1] = { "b", function(p) return p.BoolParam and "1" or "0" end },
    [2] = { "i", function(p) return tostring(p.IntParam) end },
    [3] = { "f", function(p) return string.format("%.3g", p.FloatParam) end },
}
-- The triggers the game sent to the sounds of held things (a trigger is not
-- kept on the component, unlike a parameter): component address -> { { name,
-- number } ... }, each name once, the latest last. The number grows with every
-- trigger, so the other game fires each one once, however often it is told.
local TRIGGER_FN = "/Script/AudioExtensions.AudioParameterControllerInterface:SetTriggerParameter"
local HELD_CLASS = "/Script/Voyage.VoyageEquipmentActor"
local trigs, trigN, trigsHeard = {}, 0, false
local function onTrigger(c, name)
    if not (c and c:IsValid()) or name:find("[;=|]") then return end
    -- The engine's interface gives any sound source here; only a component has an owner.
    local audio, heldCls = classOf(AUDIO_CLASS), classOf(HELD_CLASS)
    if not (audio and heldCls and c:IsA(audio)) then return end
    local o = c:GetOwner()
    if not (o and o:IsValid() and o:IsA(heldCls)) then return end
    local addr = c:GetAddress()
    local list = trigs[addr] or {}
    trigs[addr] = list
    for i = #list, 1, -1 do if list[i][1] == name then table.remove(list, i) end end
    trigN = trigN + 1
    list[#list + 1] = { name, trigN }
end
local function listenTriggers()
    if trigsHeard then return end
    trigsHeard = native.onName(TRIGGER_FN, onTrigger)
    if not trigsHeard then log.debug("tool sounds: the game's triggers are not heard (no DLL)") end
end

-- What the game has set on a sound component: volume, pitch, the range it is
-- heard in, and the parameters that steer a MetaSound (a later one of the same
-- name stands), and the triggers it was sent, in their order.
-- "v=1;p=1;a=<path>;f:Speed=0.5;b:On=1;i:Gear=2;t:Start=17".
local function soundState(c)
    local s = { string.format("v=%.3g;p=%.3g", c.VolumeMultiplier, c.PitchMultiplier) }
    local att = c.AttenuationSettings
    if att and att:IsValid() then s[2] = "a=" .. pathOf(att) end
    local at = {}
    for _, list in ipairs({ c.DefaultParameters, c.InstanceParameters }) do
        for i = 1, #list do
            local p = list[i]
            local how, name = PARAM[tonumber(p.ParamType)], p.ParamName:ToString()
            if how and not name:find("[;=|]") then
                at[name] = at[name] or #s + 1
                s[at[name]] = how[1] .. ":" .. name .. "=" .. how[2](p)
            end
        end
    end
    for _, t in ipairs(trigs[c:GetAddress()] or {}) do s[#s + 1] = "t:" .. t[1] .. "=" .. t[2] end
    return table.concat(s, ";")
end

local function pollToolSounds(a)
    local addr = a and a:GetAddress()
    native.pumpNames()
    if addr ~= sndHeld then
        for path in pairs(sndOn) do net.send("wsnd", path, "0") end
        dropSounds()
        sndOn, sndHeld, sndAt, sndNew = {}, addr, -100, nil
        if a and not heldGun then
            sndNew = native.follow("AudioComponent")
            for _, e in ipairs(sndNew and a:K2_GetComponentsByClass(classOf(AUDIO_CLASS)) or {}) do
                pcall(function() keepToolSound(e.get and e:get() or e) end)
            end
        end
        -- The triggers of what was held before go; the new one's may have come
        -- before it was seen in the hand.
        local old = trigs
        trigs = {}
        for _, h in ipairs(sndKept) do
            local c = native.get(h)
            local at = c and c:IsValid() and c:GetAddress()
            if at then trigs[at] = old[at] end
        end
    end
    if not a or not sndNew then return end
    for _, c in ipairs(native.made(sndNew)) do
        -- One odd component does not stop the look at the others.
        pcall(function()
            local o = c:GetOwner()
            if o and o:IsValid() and o:GetAddress() == addr then
                keepToolSound(c)
                sndAt = -100
            elseif log.debugOn then
                local s = c.Sound
                local path = s and s:IsValid() and pathOf(s)
                if path and not sndOthers[path] then
                    sndOthers[path] = true
                    log.debug("tool sound: not the tool's own: %s, of %s", path,
                        o and o:IsValid() and o:GetClass():GetFName():ToString() or "nobody")
                end
            end
        end)
    end
    local t = now()
    if t - sndAt < SND_EVERY then return end
    sndAt = t
    local playing, kept = {}, {}
    for _, h in ipairs(sndKept) do
        local c = native.get(h)
        if c and c:IsValid() then
            kept[#kept + 1] = h
            pcall(function()
                if c:IsPlaying() then
                    local s = c.Sound
                    if s and s:IsValid() then playing[pathOf(s)] = soundState(c) end
                end
            end)
        else
            native.release(h)
        end
    end
    sndKept = kept
    M.parts.toolSounds = #kept
    for path, state in pairs(playing) do
        local on = sndOn[path]
        if not on or on.state ~= state or t - on.at >= SND_AGAIN then
            local socket = on and on.socket
            if not socket then
                socket = "None"
                pcall(function() socket = a.RootComponent:GetAttachSocketName():ToString() end)
            end
            if not on and log.debugOn then log.debug("tool sound on: %s (%s)", path, state) end
            sndOn[path] = { socket = socket, at = t, state = state }
            net.send("wsnd", path, "1", socket, state)
        end
    end
    for path in pairs(sndOn) do
        if not playing[path] then
            sndOn[path] = nil
            net.send("wsnd", path, "0")
        end
    end
end

-- The game drives its effects by float values of the component: the flame pistol's fire
-- has Multiplier 0 of itself, so a copy without them ran and showed nothing. Read from the
-- component's own store and told while it runs. Found by Bemno (upstream 2026-12-21).
local FXV = { NAMES = { ["User.Multiplier"] = "Multiplier", ["User.Charge"] = "Charge", ["User.Amount"] = "Amount",
    ["User.RefractionPower"] = "RefractionPower" }, EVERY = 0.1, at = -100, sent = {} }
function FXV.read(c)
    local store, out = c.OverrideParameters, {}
    local offsets, data = store.SortedParameterOffsets, store.ParameterData
    for i = 1, #offsets do
        local name = FXV.NAMES[offsets[i].Name:ToString()]
        if name then
            local o = offsets[i].Offset
            out[#out + 1] = string.format("%s:%.2f", name, (string.unpack("<f", string.char(data[o + 1], data[o + 2], data[o + 3], data[o + 4]))))
        end
    end
    return table.concat(out, ",")
end
function FXV.write(c, s)
    for name, v in (s or ""):gmatch("(%a+):(%-?[%d%.]+)") do c:SetVariableFloat(FName(name), tonumber(v) or 0) end
end
M.fxValues = FXV     -- tests

local function pollWeaponFx(a)
    local addr = a and a:GetAddress()
    if addr ~= fxHeld then
        for key in pairs(fxOn) do net.send("wfx", key, "0") end
        releaseFx()
        fxHeld, fxComps, fxOn, fxScanAt, FXV.sent = addr, {}, {}, -100, {}
        if not a then return end
    end
    if not a then return end
    local r0 = os.clock()
    if now() - fxScanAt >= FX_RESCAN then
        fxScanAt = now()
        -- Grinding makes new effect components and drops old ones; the list grew
        -- without end while the dismantle tool was used (2026-11-20).
        local alive = {}
        for _, f in ipairs(fxComps) do
            local c = fxComp(f)
            if c and c:IsValid() then alive[#alive + 1] = f
            else
                native.release(f.h)
                if fxOn[f.key] then net.send("wfx", f.key, "0") fxOn[f.key] = nil end
            end
        end
        fxComps = alive
        local seen = {}
        for _, f in ipairs(fxComps) do seen[f.path] = true end
        for _, e in ipairs(a:K2_GetComponentsByClass(classOf(NIAGARA_CLASS)) or {}) do
            local c = e.get and e:get() or e
            local p = pathOf(c)
            if not seen[p] then
                fxComps[#fxComps + 1] = { key = c:GetFName():ToString(), path = p, h = native.keep(c) }
                log.debug("weapon effects: %s gets %s", a:GetClass():GetFName():ToString(), c:GetFName():ToString())
            end
        end
    end
    M.parts.fxScan = (os.clock() - r0) * 1000
    local values = now() - FXV.at >= FXV.EVERY
    if values then FXV.at = now() end
    for _, f in ipairs(fxComps) do
        local c = fxComp(f)
        local on = c and c:IsValid() and c:IsActive() and c:IsVisible()
        if on and not fxOn[f.key] then
            local sys = c:GetAsset()
            local fields
            if sys and sys:IsValid() then
                local root = a.RootComponent
                local socket = root:GetAttachSocketName():ToString()
                local body = root:GetAttachParent()
                local kml = UEHelpers.GetKismetMathLibrary()
                local st = body:GetSocketTransform(FName(socket), 0)
                local l = kml:InverseTransformLocation(st, c:K2_GetComponentLocation())
                local r = kml:InverseTransformRotation(st, c:K2_GetComponentRotation())
                fields = { pathOf(sys), socket, v3(l), string.format("%.1f,%.1f,%.1f", r.pitch or r.Pitch or 0, r.Yaw or 0, r.Roll or 0) }
                net.send("wfx", f.key, "1", table.unpack(fields))
                if log.debugOn then log.debug("weapon effect on: %s", sys:GetFName():ToString()) end
            end
            fxOn[f.key] = fields or true
        elseif not on and fxOn[f.key] then
            net.send("wfx", f.key, "0")
            fxOn[f.key], FXV.sent[f.key] = nil, nil
        end
        if on and values then
            local v = FXV.read(c)
            if v ~= (FXV.sent[f.key] or "") then
                FXV.sent[f.key] = v
                net.send("wfxv", f.key, v)
            end
        end
    end
end

-- Drawing at the other games. Kept per sender (rx[slot]): with one pool and
-- one hide time for all, two players firing at once drew over each other's
-- rays, and one player's "off" put out another's flame.
--   drawn     ray component paths, 1..n
--   drawnFor  address of the puppet they were added to
--   hideAt    when the rays are hidden unless more come (0: nothing shown)
--   fx        effect key -> component path on that player's puppet
--   fxFor     address of the puppet they are attached to
--   want      effect key -> the fields of an effect that is on, kept so that
--             it can be shown again on a new puppet
--   waiting   effect key -> true while its effect is being loaded (showWaiting)
local rx = {}
local cache = {}

local function stateOf(id)
    local st = rx[id]
    if not st then
        st = { drawn = {}, obj = native.heldMap(), geo = {}, drawnFor = nil, hideAt = 0, fx = {}, fxFor = nil, want = {}, applied = {},
            vis = {}, hdr = nil, pending = nil, snd = {}, waiting = {}, values = {}, id = id }
        rx[id] = st
    end
    return st
end

local function puppetOf(id)
    return M.peers and M.peers.puppet(id) or nil
end

local function destroyAll(paths)
    for _, path in pairs(paths) do
        local c = StaticFindObject(path)
        -- The owner as the argument: given anything else UE refuses ("May not destroy component").
        if c and c:IsValid() then pcall(function() c:K2_DestroyComponent(c:GetOwner()) end) end
    end
end

local function hide(path)
    local c = path and StaticFindObject(path)
    if c and c:IsValid() then pcall(function() c:SetVisibility(false, false) end) end
end

-- A path that would not load is not tried again for LOAD_RETRY seconds: a
-- sender's material made at run time (no asset) cost a LoadAsset per drawn
-- line, 24 ms each, 739 ms in 5 s while a guest fired (2026-12-12).
local LOAD_RETRY = 30
local loadFailed = {}
local function load(path)
    if not path or path == "-" then return nil end
    -- Held (native.hold): nothing keeps a loaded effect or sound in memory, the
    -- game's collector frees it after use; asked IsValid then, freed memory.
    local o = native.held(cache[path])
    if o then return o end
    if loadFailed[path] and now() - loadFailed[path] < LOAD_RETRY then return nil end
    -- In the background (assets.lua): nil until it is in, the line or effect
    -- drawn meanwhile goes without it.
    o = assets.want(path)
    if o and o:IsValid() then cache[path], loadFailed[path] = native.hold(o), nil return o end
    if assets.pending(path) then return nil end
    loadFailed[path] = now()
    log.debug("lightning: %s does not load", path)
end

local IDENTITY = { Translation = { X = 0, Y = 0, Z = 0 }, Rotation = { X = 0, Y = 0, Z = 0, W = 1 }, Scale3D = { X = 1, Y = 1, Z = 1 } }

local function rayComponent(st, puppet, i, mesh, material)
    -- The component itself is kept (st.obj): a path lookup per ray per line
    -- was part of the 20 ms a guest's held beam cost here (2026-12-11). Held
    -- (native.hold): it goes with its puppet, and IsValid on it then is an
    -- access violation past every pcall.
    local c = st.obj[i]
    if c then return c end
    c = st.drawn[i] and StaticFindObject(st.drawn[i])
    if c and c:IsValid() then st.obj[i] = c return c end
    -- A crash crumb (crumb.lua): main.lua only counts the ray lines between
    -- headers, and a new component on a ray line (a puppet made again, one
    -- more ray lit) is engine work all the same.
    local crumbed = crumb.at("lightning: new bolt " .. i)
    local okC, made = pcall(function()
        return puppet:AddComponentByClass(StaticFindObject(SPLINE_CLASS), true, IDENTITY, false)
    end)
    if crumbed then crumb.close() end
    if not okC then error(made, 0) end
    c = made
    pcall(function() c:SetMobility(2) end)
    pcall(function() c:SetCollisionEnabled(0) end)
    if mesh then c:SetStaticMesh(mesh) end
    if material then c:SetMaterial(0, material) end
    st.drawn[i], st.obj[i] = pathOf(c), c
    -- A new component: header, place and visibility are set on it anew.
    if st.applied then st.applied[i] = nil end
    if st.vis then st.vis[i] = nil end
    st.geo[i] = nil
    return c
end

local function nums(s)
    local t = {}
    for n in s:gmatch("[^,]+") do t[#t + 1] = tonumber(n) or 0 end
    return t
end

local function playFx(msg)
    local sys = load(msg[3])
    if not sys then return end
    local l, r = {}, {}
    for n in (msg[4] or ""):gmatch("[^,]+") do l[#l + 1] = tonumber(n) or 0 end
    for n in (msg[5] or ""):gmatch("[^,]+") do r[#r + 1] = tonumber(n) or 0 end
    if #l < 3 or #r < 3 then return end
    local lib = StaticFindObject("/Script/Niagara.Default__NiagaraFunctionLibrary")
    -- On the shooter's puppet, at its weapon's bone (fields 6-8), as showFx
    -- does for the flame: the flash goes with the puppet shown, not where the
    -- shooter stood when the line left. Without them (an older game) or a
    -- puppet, in the world as before.
    local c
    local puppet = msg[6] and msg.from and puppetOf(msg.from)
    if puppet then
        local sl, sr = nums(msg[7] or ""), nums(msg[8] or "")
        if #sl >= 3 and #sr >= 3 then
            c = lib:SpawnSystemAttached(sys, anim.mesh(puppet), FName(msg[6]), { X = sl[1], Y = sl[2], Z = sl[3] },
                { pitch = sr[1], Pitch = sr[1], Yaw = sr[2], Roll = sr[3] }, 0, true, true, 0, true)
        end
    end
    if not c then
        c = lib:SpawnSystemAtLocation(localPC(), sys,
            { X = l[1], Y = l[2], Z = l[3] }, { pitch = r[1], Pitch = r[1], Yaw = r[2], Roll = r[3] }, { X = 1, Y = 1, Z = 1 }, true, true, 0, false)
    end
    -- Remembered for a few seconds: learnFlash must not take it for the own
    -- weapon's flash when the two players stand close together.
    pcall(function()
        local t = now()
        for path, at in pairs(othersFlash) do
            if t - at > 5 then othersFlash[path] = nil end
        end
        if c and c:IsValid() then othersFlash[pathOf(c)] = t end
    end)
end

-- One effect of one player, as wanted (st.want[key]): the old component goes,
-- and a new one is attached to that player's puppet when the effect is on.
-- An effect not loaded here yet is asked for in the background (load) and
-- shown when it is in (showWaiting): it was dropped, so the first flame of a
-- weapon not seen before in a session never showed, however long it burned
-- (report 20261220-223921: a guest's flame pistol, the host's game loaded
-- NS_Fire_FlamePistol 66 ms after the flame's line came).
-- What was done is logged: until 2026-12-20 this side wrote nothing, and a
-- report could not tell whether an effect was made here at all.
local function showFx(st, puppet, key)
    local addr = puppet:GetAddress()
    if st.fxFor ~= addr then
        -- A new puppet: whatever still runs on the old one is ended.
        destroyAll(st.fx)
        st.fx, st.fxFor = {}, addr
    end
    local old = st.fx[key] and StaticFindObject(st.fx[key])
    if old and old:IsValid() then pcall(function() old:K2_DestroyComponent(old:GetOwner()) end) end
    st.fx[key] = nil
    st.waiting[key] = nil
    local w = st.want[key]
    if not w then return end
    local name = tostring(w[1]):match("[^.]+$") or tostring(w[1])
    local sys = load(w[1])
    if not sys then
        if assets.pending(w[1]) then
            st.waiting[key] = true
            if log.debugOn then log.debug("weapon effect of player %s: %s is being loaded, shown when it is in", tostring(st.id), name) end
        elseif log.debugOn then
            log.debug("weapon effect of player %s: %s does not load, not shown", tostring(st.id), name)
        end
        return
    end
    local l, r = nums(w[3] or ""), nums(w[4] or "")
    if #l < 3 or #r < 3 then return end
    local c = StaticFindObject("/Script/Niagara.Default__NiagaraFunctionLibrary"):SpawnSystemAttached(sys,
        anim.mesh(puppet), FName(w[2]), { X = l[1], Y = l[2], Z = l[3] }, { pitch = r[1], Pitch = r[1], Yaw = r[2], Roll = r[3] },
        0, false, true, 0, true)
    if c and c:IsValid() then
        st.fx[key] = pathOf(c)
        FXV.write(c, st.values[key])
        if log.debugOn then
            log.debug("weapon effect of player %s: %s on its puppet (%s at %s, turned %s)", tostring(st.id), name, tostring(w[2]),
                tostring(w[3]), tostring(w[4]))
        end
    elseif log.debugOn then
        -- The engine may refuse an effect before it is made (its own cull check).
        log.debug("weapon effect of player %s: %s: the engine made no component (%s at %s)", tostring(st.id), name, tostring(w[2]),
            tostring(w[3]))
    end
end

-- The effects that waited for their load (showFx), once a tick: shown when the
-- effect is in, forgotten when it went off meanwhile. Without a puppet they
-- stay in st.want, and puppetMade shows them.
local function showWaiting()
    for id, st in pairs(rx) do
        if next(st.waiting) then
            local puppet = puppetOf(id)
            for key in pairs(st.waiting) do
                local w = st.want[key]
                if not (w and puppet) then
                    st.waiting[key] = nil
                elseif not assets.pending(w[1]) then
                    local ok, err = pcall(showFx, st, puppet, key)
                    if not ok then
                        st.waiting[key] = nil
                        log.error("weapon effect error: %s", tostring(err))
                    end
                end
            end
        end
    end
end

local function handleWeaponFx(msg)
    local from = msg.from
    if not from then return end
    local st = stateOf(from)
    local key = msg[3]
    local puppet = puppetOf(from)
    local w = (msg[4] == "1") and { msg[5], msg[6], msg[7], msg[8] } or nil
    -- Said again for a player who came later (resendFx): what already runs
    -- here is left alone.
    local had = st.want[key]
    if w and had and puppet and st.fxFor == puppet:GetAddress()
        and had[1] == w[1] and had[2] == w[2] and had[3] == w[3] and had[4] == w[4] then
        local c = st.fx[key] and StaticFindObject(st.fx[key])
        if c and c:IsValid() then return end
    end
    st.want[key] = w
    if not w then st.values[key] = nil end
    -- Without a puppet yet the effect waits in st.want (puppetMade).
    if puppet then showFx(st, puppet, key) end
end

-- A tool sound of another player (pollToolSounds): played at its puppet's
-- hand while wanted, started again when it ended (a grinding sound may be a
-- short one played over and over). In the tick only, never in the frame hook
-- (see M.tick).
local STATICS = "/Script/Engine.Default__GameplayStatics"
local SND_REPLAY = 0.3
local function soundComp(v)
    if v.h then return native.get(v.h) end
    return v.obj and StaticFindObject(v.obj)
end
-- The range for a sound that brings none, neither the asset nor the sender's
-- component: without one it is as loud everywhere on the map.
local SND_RANGE = "/Game/Audio/Shares/Attenuations/SAT_Sys_Tools.SAT_Sys_Tools"
local SET = {
    v = function(c, x) c:SetVolumeMultiplier(x) end,
    p = function(c, x) c:SetPitchMultiplier(x) end,
}
local SET_PARAM = {
    b = function(c, n, x) c:SetBoolParameter(n, x ~= 0) end,
    i = function(c, n, x) c:SetIntParameter(n, math.floor(x)) end,
    f = function(c, n, x) c:SetFloatParameter(n, x) end,
}
-- The sender's state (soundState) onto the copy c: what changed since the last.
-- A copy just started takes no trigger yet (its sound is made on the audio
-- thread), so its state is set at the start and once more SND_EVERY s later,
-- then with the triggers.
local function applyState(v, c)
    local ready = now() - (v.born or -100) >= SND_EVERY
    if ready and not v.ready then v.ready, v.applied, v.set = true, nil, nil end
    if v.state == v.applied then return end
    v.applied, v.set = v.state, v.set or { v = 1, p = 1 }
    for key, value in (v.state or ""):gmatch("([^;=]+)=([^;]*)") do
        local x = tonumber(value)
        local kind, name = key:match("^(%a):(.+)$")
        if x and v.set[key] ~= x and (ready or kind ~= "t") then
            v.set[key] = x
            if kind == "t" then require("shots").fire(c, name)
            elseif kind and SET_PARAM[kind] then SET_PARAM[kind](c, FName(name), x)
            elseif SET[key] then SET[key](c, x) end
        end
    end
end
local function stopSound(v)
    local c = soundComp(v)
    if c and c:IsValid() then
        pcall(function()
            c:Stop()
            c:K2_DestroyComponent(c:GetOwner())
        end)
    end
    native.release(v.h)
    v.h, v.obj = nil, nil
end
local function keepSound(from, v, path)
    local c = soundComp(v)
    if c and c:IsValid() then
        -- Ended here: a short sound ends in the other game at about the same
        -- time, and its "off" is on the way. Played again at once it began a
        -- second time for a moment; one still wanted after SND_REPLAY s is.
        applyState(v, c)
        if c:IsPlaying() then v.ended = nil
        elseif not v.ended then v.ended = now()
        elseif now() - v.ended >= SND_REPLAY then
            v.ended = nil
            c:Play(0.0)
            v.born, v.ready = now(), false
        end
        return
    end
    native.release(v.h)
    v.h, v.obj = nil, nil
    local puppet = puppetOf(from)
    if not (puppet and puppet:IsValid()) then return end
    local s = load(path)
    if not s then return end
    local range = (v.state or ""):match("a=([^;]+)")
    local own = s.AttenuationSettings
    if not range and not (own and own:IsValid()) then range = SND_RANGE end
    local att = range and load(range)
    if range and not att and not assets.failed(range) then return end
    -- Not destroyed when it ends: one out of hearing ends at once, and was
    -- made anew at every look. stopSound takes it away.
    c = StaticFindObject(STATICS):SpawnSoundAttached(s, anim.mesh(puppet), FName(v.socket or "None"),
        { X = 0, Y = 0, Z = 0 }, { Pitch = 0, Yaw = 0, Roll = 0 }, 2, true, 1.0, 1.0, 0.0, att, nil, false)
    if c and c:IsValid() then
        v.h = native.keep(c)
        v.obj = (not v.h) and pathOf(c) or nil
        v.applied, v.set, v.born, v.ready = nil, nil, now(), false
        applyState(v, c)
    end
end
local function handleToolSound(msg)
    local from = msg.from
    if not from then return end
    local st = stateOf(from)
    local path = msg[3]
    if not path or path == "" then return end
    local v = st.snd[path]
    if msg[4] == "1" then
        if not v then
            v = {}
            st.snd[path] = v
            if log.debugOn then log.debug("tool sound of player %d: %s (%s)", from, path, tostring(msg[6])) end
        end
        v.socket, v.at = (msg[5] and msg[5] ~= "") and msg[5] or "None", now()
        v.state = msg[6]
        keepSound(from, v, path)
    elseif v then
        stopSound(v)
        st.snd[path] = nil
    end
end
local soundsAt = -100
local function keepSounds()
    local t = now()
    if t - soundsAt < SND_EVERY then return end
    soundsAt = t
    for from, st in pairs(rx) do
        for path, v in pairs(st.snd) do
            if t - v.at > SND_LOST then
                stopSound(v)
                st.snd[path] = nil
            else
                local ok, err = pcall(keepSound, from, v, path)
                if not ok then log.error("tool sound error: %s", tostring(err)) end
            end
        end
    end
end

local function handleZap(msg)
    local from = msg.from
    if not from then return end
    local st = stateOf(from)
    -- The rays lie in world space; the sender's puppet only owns the
    -- components (they go with it when the player leaves).
    -- See poll for the format. The header (mesh, material, per-ray scales)
    -- is kept per sender and set on a component only when it changed or the
    -- component is new; a line between headers moves the rays only. It is
    -- read before the puppet is asked for: a header that came while the
    -- puppet was being made again is still there for the ray lines after it.
    local mode, rayField = msg[3], ""
    if mode == "H" then
        st.mesh, st.material = msg[4], msg[5]
        local hdr = {}
        for h in (msg[6] or ""):gmatch("[^;]+") do hdr[#hdr + 1] = h end
        st.hdr = hdr
        rayField = msg[7] or ""
    elseif mode == "-" then
        -- Without a header yet (its line was lost, or this game came mid-shot)
        -- nothing is drawn until the next one, at most HEADER_EVERY later.
        if not st.hdr then return end
        rayField = msg[4] or ""
    elseif mode == "0" then
        -- The shot is over: the next one brings its own header, and one left
        -- from this shot would draw the next with this one's mesh and scales.
        st.hdr = nil
    else
        return
    end
    -- Drawn at the end of the tick (drawPending), the newest line only:
    -- several lines of one player coming in one tick were each drawn in full.
    st.pending = rayField
end

-- Draw cost, for the debug line every 5 s (drawPending).
-- find/head/move/vis split the ms: which engine call it is (2026-12-12).
local Z = { rays = 0, same = 0, ms = 0, lines = 0, at = 0, find = 0, head = 0, move = 0, vis = 0 }
local clock = os.clock

local function drawZap(from, st, rayField)
    local puppet = puppetOf(from)
    if not puppet then return end
    local addr = puppet:GetAddress()
    if st.drawnFor ~= addr then
        destroyAll(st.drawn)
        st.drawn, st.obj, st.geo, st.drawnFor, st.applied, st.vis = {}, native.heldMap(), {}, addr, {}, {}
    end
    st.applied, st.vis = st.applied or {}, st.vis or {}
    local mesh, material = load(st.mesh), load(st.material)
    local i = 0
    for ray in rayField:gmatch("[^;]+") do
        local n = nums(ray)
        if #n >= 12 then
            i = i + 1
            local ok, err = pcall(function()
                local t0 = clock()
                local c = rayComponent(st, puppet, i, mesh, material)
                local t1 = clock()
                Z.find = Z.find + (t1 - t0) * 1000
                -- A ray past the header's count (one more lit since) is drawn like the last.
                local h = st.hdr[i] or st.hdr[#st.hdr]
                -- With what is in of the two: a mesh or material still loading
                -- (assets.lua) is set by the first line drawn after it came.
                local want = h and (h .. "|" .. tostring(st.mesh) .. "|" .. tostring(st.material)
                    .. (mesh and "|m" or "|-") .. (material and "m" or "-"))
                if want and st.applied[i] ~= want then
                    local s = nums(h)
                    if mesh then c:SetStaticMesh(mesh) end
                    if material then c:SetMaterial(0, material) end
                    if #s >= 8 then
                        c:SetWorldScale3D({ X = s[6], Y = s[7], Z = s[8] })
                        c:SetForwardAxis(math.floor(s[5]), false)
                        c:SetStartScale({ X = s[1], Y = s[2] }, false)
                        c:SetEndScale({ X = s[3], Y = s[4] }, false)
                    end
                    st.applied[i] = want
                end
                local t2 = clock()
                Z.head = Z.head + (t2 - t1) * 1000
                -- A ray where it was: the spline mesh is not rebuilt.
                if st.geo[i] == ray then
                    Z.same = Z.same + 1
                else
                    c:SetStartAndEnd({ X = n[1], Y = n[2], Z = n[3] }, { X = n[4], Y = n[5], Z = n[6] },
                        { X = n[1] + n[7], Y = n[2] + n[8], Z = n[3] + n[9] }, { X = n[10], Y = n[11], Z = n[12] }, true)
                    st.geo[i] = ray
                    Z.rays = Z.rays + 1
                end
                local t3 = clock()
                Z.move = Z.move + (t3 - t2) * 1000
                if not st.vis[i] then
                    c:SetVisibility(true, false)
                    st.vis[i] = true
                end
                Z.vis = Z.vis + (clock() - t3) * 1000
            end)
            if not ok then log.error("lightning error: %s", tostring(err)) end
        end
    end
    -- Fewer rays than last time: the rest kept their old place and stayed
    -- lit while the trigger was held. None at all: the shot is over.
    for j = i + 1, #st.drawn do
        if st.vis[j] ~= false then hide(st.drawn[j]) end
        st.vis[j] = false
    end
    st.hideAt = (i > 0) and (now() + SHOW_SECONDS) or 0
end

local function drawPending()
    for from, st in pairs(rx) do
        local field = st.pending
        if field then
            st.pending = nil
            local t0 = os.clock()
            local ok, err = pcall(drawZap, from, st, field)
            if not ok then log.error("lightning error: %s", tostring(err)) end
            Z.ms, Z.lines = Z.ms + (os.clock() - t0) * 1000, Z.lines + 1
        end
    end
    if log.debugOn and Z.lines > 0 and now() - Z.at >= 5 then
        log.debug("lightning: %d lines drawn, %d rays moved, %d in the same place, %.1f ms (find %.1f, header %.1f, move %.1f, visible %.1f)",
            Z.lines, Z.rays, Z.same, Z.ms, Z.find, Z.head, Z.move, Z.vis)
        Z.rays, Z.same, Z.ms, Z.lines, Z.at = 0, 0, 0, 0, now()
        Z.find, Z.head, Z.move, Z.vis = 0, 0, 0, 0
    end
end

-- The effects running on the own weapon, said again to one player: it joined
-- or loaded a world after they were switched on.
local function resendFx(id)
    if not id then return end
    for key, fields in pairs(fxOn) do
        if type(fields) == "table" then
            net.sendTo(id, "wfx", key, "1", table.unpack(fields))
            if FXV.sent[key] then net.sendTo(id, "wfxv", key, FXV.sent[key]) end
        end
    end
    for path, on in pairs(sndOn) do net.sendTo(id, "wsnd", path, "1", on.socket, on.state) end
end

-- A player's puppet has been made: its running effects go onto it, and that
-- player is told about the ones running here.
local function puppetMade(id, actor)
    local st = rx[id]
    if st and actor and actor:IsValid() then
        for key in pairs(st.want) do
            local ok, err = pcall(showFx, st, actor, key)
            if not ok then log.error("weapon effect error: %s", tostring(err)) end
        end
    end
    resendFx(id)
end

-- A player left: its rays and effects go (before its puppet does).
local function peerLeft(id)
    local st = rx[id]
    if not st then return end
    pcall(destroyAll, st.drawn)
    pcall(destroyAll, st.fx)
    for _, v in pairs(st.snd) do pcall(stopSound, v) end
    rx[id] = nil
end

local listening = false

function M.init(netModule, logFn, localPCFn, nowFn)
    net, log, localPC, now = netModule, log.of(logFn), localPCFn, nowFn
    -- init runs again for every session; the listeners are added once.
    if not listening and M.peers then
        listening = true
        M.peers.onLeave(function(id) peerLeft(id) end)
        M.peers.onPuppet(function(id, _, actor) puppetMade(id, actor) end)
    end
    listenTriggers()
end

function M.handle(msg)
    if msg[1] == "ready" then
        -- A guest's world has settled (power.lua answers it; not consumed here).
        pcall(resendFx, msg.from)
        return false
    end
    if msg[1] == "wsnd" then
        local ok, err = pcall(handleToolSound, msg)
        if not ok then log.error("tool sound error: %s", tostring(err)) end
        return true
    end
    if msg[1] == "wfxv" then
        local ok, err = pcall(function()
            local st = msg.from and msg[3] and stateOf(msg.from)
            if not st then return end
            st.values[msg[3]] = msg[4]
            local c = st.fx[msg[3]] and StaticFindObject(st.fx[msg[3]])
            if c and c:IsValid() then FXV.write(c, msg[4]) end
        end)
        if not ok then log.error("weapon effect error: %s", tostring(err)) end
        return true
    end
    if msg[1] == "wfx" then
        local ok, err = pcall(handleWeaponFx, msg)
        if not ok then log.error("weapon effect error: %s", tostring(err)) end
        return true
    end
    if msg[1] == "fx" then
        local ok, err = pcall(playFx, msg)
        if not ok then log.error("muzzle error: %s", tostring(err)) end
        return true
    end
    if msg[1] ~= "zap" then return false end
    local ok, err = pcall(handleZap, msg)
    if not ok then log.error("lightning error: %s", tostring(err)) end
    return true
end

-- Called every frame from the position sending.
M.parts = {}
function M.slowInfo()
    local p = M.parts
    return string.format("hand %.0f, rays %.0f, shots %.0f, fx %.0f (rescan %.0f); %d effects, %d sounds, %d rays",
        p.hand or 0, p.rays or 0, p.shots or 0, p.fx or 0, p.fxScan or 0, p.fxComps or 0, p.sounds or 0, p.rayCount or 0)
end

function M.frame()
    -- The held weapon is looked up once for all three polls. With nothing in
    -- the hand and nothing shown, none of them has anything to do; with a
    -- weapon just put away each runs once more to send its end (zap 0,
    -- wfx 0) and to forget the weapon.
    -- Errors are folded (faults.lua), each poll under its own key: this runs
    -- every frame, and a lasting error was a log line each time.
    local faults = require("faults")
    local c0 = os.clock()
    M.parts.fxScan = 0
    local okH, weapon = pcall(heldWeapon)
    local c1 = os.clock()
    local c2, c3, c4 = c1, c1, c1
    if not okH then
        faults.fold("zap:hand", "shot error", weapon)
        weapon = nil
    end
    if weapon or wasVisible or raysFor then
        local ok, err = pcall(poll, weapon)
        if not ok then faults.fold("zap:rays", "lightning error", err) rays, raysFor = {}, nil end
    end
    c2 = os.clock()
    c3, c4 = c2, c2
    if okH then
        if weapon or held ~= nil then
            local okS, errS = pcall(pollShots, weapon)
            if not okS then faults.fold("zap:shots", "shot error", errS) held = nil end
        end
        c3 = os.clock()
        if weapon or fxHeld ~= nil then
            local okF, errF = pcall(pollWeaponFx, weapon)
            if not okF then faults.fold("zap:fx", "weapon effect error", errF) fxHeld = nil end
        end
        if weapon or sndHeld ~= nil then
            local okT, errT = pcall(pollToolSounds, weapon)
            -- sndHeld stays: a failing look is not made again every frame.
            if not okT then faults.fold("zap:sound", "tool sound error", errT) end
        end
        c4 = os.clock()
    else
        held, fxHeld = nil, nil
    end
    -- Where a slow frame went (main.lua logs it with "pos slow"): the 60 to
    -- 130 ms frames with the dismantle tool (2026-12-14) came on with the
    -- muzzle flash search left out for tools, so it was not that search.
    local p = M.parts
    p.hand, p.rays, p.shots, p.fx = (c1 - c0) * 1000, (c2 - c1) * 1000, (c3 - c2) * 1000, (c4 - c3) * 1000
    p.fxComps, p.sounds, p.rayCount = #fxComps, #sndKept, #rays
    local t = now()
    for _, st in pairs(rx) do
        if st.hideAt > 0 and t >= st.hideAt then
            st.hideAt = 0
            for _, path in pairs(st.drawn) do hide(path) end
            st.vis = {}
        end
    end
end

-- The rays are drawn in the tick, never in the frame hook: M.frame runs inside
-- an actor's tick (BP_PersistentWorldTime ReceiveTick), and a new ray
-- component added there froze the game for good (user 2026-12-12, 0.3.29 test
-- build: the process blocked, no CPU, last crumb "bildruta: inne").
function M.tick()
    drawPending()
    keepSounds()
    showWaiting()
end
M.drawPending = drawPending

function M.reset()
    rays, lastRefresh, wasVisible, raysFor, lastGeo = {}, -100, false, nil, nil
    hand.at, hand.weapon, hand.has, hand.list, hand.actors = -100, nil, false, nil, native.heldMap()
    held, flashMark, heldGun, heldAmmo = nil, nil, nil, nil
    releaseFx()
    fxHeld, fxComps, fxOn, fxScanAt = nil, {}, {}, -100
    dropSounds()
    sndOn, sndAt, sndHeld, sndNew, soundsAt, trigs = {}, -100, nil, nil, -100, {}
    -- What was drawn went with the world.
    rx, othersFlash = {}, {}
end

return M
