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

-- Muzzle flashes of the projectile weapons. Each shot adds a sound component
-- to the held weapon (bolt sniper, 2026-11-18); the flash itself is a Niagara
-- system spawned loose in the world, so at a shot the effect next to the
-- weapon is looked up once per weapon class (a walk over all objects) and
-- remembered with its place relative to the weapon.
local AUDIO_CLASS = "/Script/Engine.AudioComponent"
local FX_RELEARN = 20
local held, heldSounds = nil, -1
local flashOf = {}         -- weapon class -> { path, loc, rot (relative to the weapon), t }
-- A tool without a muzzle (the dismantle tool) adds sounds all the time it grinds,
-- each taken for a shot, and the search through every Niagara component in the
-- world ran almost every frame: 60 ms per frame at the host (2026-11-20).
local noFlashUntil = {}    -- weapon class -> time before which no new search
-- Flashes spawned here for other players' shots (component path -> time): one
-- of those next to the own weapon must not be learnt as the own flash.
local othersFlash = {}

-- The weapon in the hand, worked out by zap itself HAND_EVERY s apart and
-- reused in between (P25): gear.lua's own look (weaponInHand) is a second
-- apart, and a weapon drawn and fired within it sent no rays. The weapons
-- are gear's list (every POLL_SECONDS), their actors kept until it changes.
local HAND_EVERY = 0.1
local hand = { at = -100, weapon = nil, list = nil, actors = {} }
local function heldWeapon()
    local t = now()
    if t - hand.at < HAND_EVERY then
        local w = hand.weapon
        if w == nil or w:IsValid() then return w end
    end
    hand.at = t
    local okG, gear = pcall(require, "gear")
    if not okG then hand.weapon = nil return nil end
    local paths = gear.weaponPaths or {}
    if paths ~= hand.list then
        hand.list, hand.actors = paths, {}
    end
    hand.weapon = nil
    for i, path in ipairs(paths) do
        local a = hand.actors[i]
        if not (a and a:IsValid()) then
            a = StaticFindObject(path)
            hand.actors[i] = a
        end
        if a and a:IsValid() and a.RootComponent:GetAttachSocketName():ToString():find("hand", 1, true) then
            hand.weapon = a
            return a
        end
    end
end

local function learnFlash(a, cls)
    local kml = UEHelpers.GetKismetMathLibrary()
    local wt = a:GetTransform()
    local wl = a:K2_GetActorLocation()
    local best, bestD
    for _, c in ipairs(FindObjects(0, "NiagaraComponent", "", 0, 0x10, false) or {}) do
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

local function pollShots(a)
    if not a then held, heldSounds = nil, -1 return end
    local n = #(a:K2_GetComponentsByClass(classOf(AUDIO_CLASS)) or {})
    local addr = a:GetAddress()
    if held ~= addr then held, heldSounds = addr, n return end
    if n <= heldSounds then heldSounds = n return end
    heldSounds = n
    local cls = a:GetClass():GetFName():ToString()
    if cls:find("Electric", 1, true) then return end
    local f = flashOf[cls]
    if (not f or now() - f.t > FX_RELEARN) and now() >= (noFlashUntil[cls] or 0) then
        learnFlash(a, cls)
        if not flashOf[cls] then noFlashUntil[cls] = now() + FX_RELEARN end
        f = flashOf[cls]
    end
    if not f then return end
    local kml = UEHelpers.GetKismetMathLibrary()
    local wt = a:GetTransform()
    local l = kml:TransformLocation(wt, f.loc)
    local r = kml:TransformRotation(wt, f.rot)
    -- UE4SS 4.0 returns a rotator's pitch as "pitch" (Yaw and Roll as named).
    net.send("fx", f.path, v3(l), string.format("%.1f,%.1f,%.1f", r.pitch or RotP(r) or 0, r.Yaw or 0, r.Roll or 0))
end

-- Effects on the held weapon (the flamethrower's flame, smoke and heat haze
-- are Niagara components on it, 2026-11-20): each one switching on or off
-- is sent with its place relative to the hand bone; the other game runs the
-- same system attached to the puppet's hand.
local NIAGARA_CLASS = "/Script/Niagara.NiagaraComponent"
-- Firing adds components of its own (the flame jet was not among those on the
-- weapon when drawn, 2026-11-20), so the list is read again now and then.
local FX_RESCAN = 0.3
-- fxOn: key -> the fields sent with "on" (true when there was nothing to send),
-- kept so that a player who comes later can be told what is running.
local fxHeld, fxComps, fxOn, fxScanAt = nil, {}, {}, -100

local function pollWeaponFx(a)
    local addr = a and a:GetAddress()
    if addr ~= fxHeld then
        for key in pairs(fxOn) do net.send("wfx", key, "0") end
        fxHeld, fxComps, fxOn, fxScanAt = addr, {}, {}, -100
        if not a then return end
    end
    if not a then return end
    if now() - fxScanAt >= FX_RESCAN then
        fxScanAt = now()
        -- Grinding makes new effect components and drops old ones; the list grew
        -- without end while the dismantle tool was used (2026-11-20).
        local alive = {}
        for _, f in ipairs(fxComps) do
            local c = StaticFindObject(f.path)
            if c and c:IsValid() then alive[#alive + 1] = f
            elseif fxOn[f.key] then net.send("wfx", f.key, "0") fxOn[f.key] = nil end
        end
        fxComps = alive
        local seen = {}
        for _, f in ipairs(fxComps) do seen[f.path] = true end
        for _, e in ipairs(a:K2_GetComponentsByClass(classOf(NIAGARA_CLASS)) or {}) do
            local c = e.get and e:get() or e
            local p = pathOf(c)
            if not seen[p] then
                fxComps[#fxComps + 1] = { key = c:GetFName():ToString(), path = p }
                log.debug("weapon effects: %s gets %s", a:GetClass():GetFName():ToString(), c:GetFName():ToString())
            end
        end
    end
    for _, f in ipairs(fxComps) do
        local c = StaticFindObject(f.path)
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
            fxOn[f.key] = nil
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
local rx = {}
local cache = {}

local function stateOf(id)
    local st = rx[id]
    if not st then
        st = { drawn = {}, obj = {}, geo = {}, drawnFor = nil, hideAt = 0, fx = {}, fxFor = nil, want = {}, applied = {},
            vis = {}, hdr = nil, pending = nil }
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
        if c and c:IsValid() then pcall(function() c:K2_DestroyComponent(c) end) end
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
    local o = cache[path]
    if o and o:IsValid() then return o end
    if loadFailed[path] and now() - loadFailed[path] < LOAD_RETRY then return nil end
    -- In the background (assets.lua): nil until it is in, the line or effect
    -- drawn meanwhile goes without it.
    o = assets.want(path)
    if o and o:IsValid() then cache[path], loadFailed[path] = o, nil return o end
    if assets.pending(path) then return nil end
    loadFailed[path] = now()
    log.debug("lightning: %s does not load", path)
end

local IDENTITY = { Translation = { X = 0, Y = 0, Z = 0 }, Rotation = { X = 0, Y = 0, Z = 0, W = 1 }, Scale3D = { X = 1, Y = 1, Z = 1 } }

local function rayComponent(st, puppet, i, mesh, material)
    -- The component itself is kept (st.obj): a path lookup per ray per line
    -- was part of the 20 ms a guest's held beam cost here (2026-12-11).
    local c = st.obj[i]
    if c and c:IsValid() then return c end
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
    local c = StaticFindObject("/Script/Niagara.Default__NiagaraFunctionLibrary"):SpawnSystemAtLocation(localPC(), sys,
        { X = l[1], Y = l[2], Z = l[3] }, { pitch = r[1], Pitch = r[1], Yaw = r[2], Roll = r[3] }, { X = 1, Y = 1, Z = 1 }, true, true, 0, false)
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
local function showFx(st, puppet, key)
    local addr = puppet:GetAddress()
    if st.fxFor ~= addr then
        -- A new puppet: whatever still runs on the old one is ended.
        destroyAll(st.fx)
        st.fx, st.fxFor = {}, addr
    end
    local old = st.fx[key] and StaticFindObject(st.fx[key])
    if old and old:IsValid() then pcall(function() old:K2_DestroyComponent(old) end) end
    st.fx[key] = nil
    local w = st.want[key]
    if not w then return end
    local sys = load(w[1])
    if not sys then return end
    local l, r = nums(w[3] or ""), nums(w[4] or "")
    if #l < 3 or #r < 3 then return end
    local c = StaticFindObject("/Script/Niagara.Default__NiagaraFunctionLibrary"):SpawnSystemAttached(sys,
        anim.mesh(puppet), FName(w[2]), { X = l[1], Y = l[2], Z = l[3] }, { pitch = r[1], Pitch = r[1], Yaw = r[2], Roll = r[3] },
        0, false, true, 0, true)
    if c and c:IsValid() then st.fx[key] = pathOf(c) end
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
    -- Without a puppet yet the effect waits in st.want (puppetMade).
    if puppet then showFx(st, puppet, key) end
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
        st.drawn, st.obj, st.geo, st.drawnFor, st.applied, st.vis = {}, {}, {}, addr, {}, {}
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
        if type(fields) == "table" then net.sendTo(id, "wfx", key, "1", table.unpack(fields)) end
    end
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
end

function M.handle(msg)
    if msg[1] == "ready" then
        -- A guest's world has settled (power.lua answers it; not consumed here).
        pcall(resendFx, msg.from)
        return false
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
function M.frame()
    -- The held weapon is looked up once for all three polls. With nothing in
    -- the hand and nothing shown, none of them has anything to do; with a
    -- weapon just put away each runs once more to send its end (zap 0,
    -- wfx 0) and to forget the weapon.
    -- Errors are folded (faults.lua), each poll under its own key: this runs
    -- every frame, and a lasting error was a log line each time.
    local faults = require("faults")
    local okH, weapon = pcall(heldWeapon)
    if not okH then
        faults.fold("zap:hand", "shot error", weapon)
        weapon = nil
    end
    if weapon or wasVisible or raysFor then
        local ok, err = pcall(poll, weapon)
        if not ok then faults.fold("zap:rays", "lightning error", err) rays, raysFor = {}, nil end
    end
    if okH then
        if weapon or held ~= nil then
            local okS, errS = pcall(pollShots, weapon)
            if not okS then faults.fold("zap:shots", "shot error", errS) held = nil end
        end
        if weapon or fxHeld ~= nil then
            local okF, errF = pcall(pollWeaponFx, weapon)
            if not okF then faults.fold("zap:fx", "weapon effect error", errF) fxHeld = nil end
        end
    else
        held, fxHeld = nil, nil
    end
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
function M.tick() drawPending() end
M.drawPending = drawPending

function M.reset()
    rays, lastRefresh, wasVisible, raysFor, lastGeo = {}, -100, false, nil, nil
    hand.at, hand.weapon, hand.list, hand.actors = -100, nil, nil, {}
    held, heldSounds = nil, -1
    fxHeld, fxComps, fxOn, fxScanAt = nil, {}, {}, -100
    -- What was drawn went with the world.
    rx, othersFlash = {}, {}
end

return M
