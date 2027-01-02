-- Grenades the other players throw, their decoys, and the burning shots of
-- their flame weapons.
--
-- A thrown grenade is an actor of its own (a child of
-- BP_Grenade_Projectile_Base_C), made by the throwing ability in the game of
-- the player who throws: it flies with physics, beeps and blinks for its
-- fuse, explodes (effect, sound, the attack) and, with a lasting attack such
-- as petrol, stays hidden for as long as that burns. No other game had
-- anything of it: the others saw the arm move and nothing else (report
-- 20261221-231817, a big petrol grenade beside the host).
--
-- The thrower's game tells two things, both heard from the game through the
-- DLL (no polling for them):
--   thrown  the grenade's OnSpawn: its class, place, turn and speed;
--   boom    its OnPlayEffectSystem, which every explosion runs: the place,
--           and whether the grenade is still there after it (a lasting
--           attack) or went with it. A grenade that ends without exploding
--           (the swarm grenade, which breaks at what it hits) is told as
--           gone.
--
-- Every other game makes the same actor at that place with that speed, so
-- flight, beeping and light are the game's own. The copy must deal no
-- damage: what a copy of a creature takes in a guest's game goes to the
-- host as a hit (npc.lua), so three games would deal one grenade three
-- times, and a player would be hurt by another's grenade, which no other
-- weapon does. So bIsExploded is set on the copy as soon as it is made: the
-- game's own Explode then does nothing at the end of the fuse
-- (BP_Grenade_Projectile_Base, "if not bIsExploded"; its BeginPlay only
-- starts the fuse). At the thrower's boom
-- the copy is set to the place told and runs what Explode runs, without the
-- attack: OnPlaySFX, OnPlayEffectSystem and, for a lasting attack,
-- SetupIfDurationAttack (hides it and ends it when the burning ends).
--
-- A flame weapon's shot is an actor too, and its fire is a part of it, so
-- nobody else saw it. The copy only flies and burns: its blueprint's tick,
-- which hits, damages and ends it, is off and it touches nothing. It lives as
-- long as the real one would; one that ends sooner, at what it hits, is told.
--
-- The decoy (BP_Grenade_Decoy_C, a pawn) draws creatures, which run in the
-- host's game: a guest's drew none. Its copy draws them as the real one does,
-- and goes when that one is spent, which the thrower's game alone turns into
-- an item (spentAt, for drops.lua: wherever it lies).
--
-- What a swarm grenade lets out in a guest's game is that guest's doing
-- (swarmAt, for swarms.lua), however far it flew.
local M = {}
local log = require("log")
local alive = require("alive")

local BASE = "/Game/Blueprints/Weapon/Projectiles/BP_Grenade_Projectile_Base.BP_Grenade_Projectile_Base_C"
local CFG = {
    BASE = BASE,
    SPAWNED = BASE .. ":OnSpawn",
    BLAST = BASE .. ":OnPlayEffectSystem",
    -- The swarm grenade lets its swarm out where it hits, in every game that
    -- has one: a copy lets out none.
    SWARM = "/Game/Blueprints/Weapon/Projectiles/BP_Grenade_Swarm.BP_Grenade_Swarm_C",
    DECOY = "/Game/Blueprints/Weapon/Projectiles/BP_Grenade_Decoy.BP_Grenade_Decoy_C",
    -- Every shot that flies; the flame weapons' have ApplyHeat, the game's own mark.
    FLAME = "/Game/Blueprints/Weapon/Projectiles/BP_Weapon_Projectile.BP_Weapon_Projectile_C",
    FLAME_LIFE = 5,     -- s at most; the game's two flames live 1.0 and 0.5 s
    -- Where a thing thrown here ended is known for ENDED s. NEAR_SWARM: what came out
    -- has the grenade's speed, up to 1200 cm/s, and is seen up to 0.5 s later.
    ENDED = 5, NEAR_SWARM = 1000, NEAR_DECOY = 200,
    HOOK_EVERY = 10,    -- s between tries: the blueprint is in the game once the first grenade is held
    -- A copy waits for its thrower's boom. It lives its fuse and LATE s more:
    -- a boom that late is from a game that stood still for as long, and the
    -- copy of a thrower who left goes with the player (M.left). NO_FUSE when
    -- the fuse cannot be read.
    LATE = 20, NO_FUSE = 60,
    CLASS_WAIT = 10,    -- s a grenade's class may take to load before the copy is given up
}
M.CFG = CFG

local net, localPC, now, peers, props
local native, assets

local function f1(x) return string.format("%.1f", x) end

-- This game's own grenades in the air: actor address -> { n, h, x, y, z, kind }.
local own, count = {}, 0
local ended = {}        -- own swarm grenades and decoys that are over: { kind, x, y, z, at }
-- The others': slot -> n -> { h } of the copies, and those not made yet.
local copies, waiting = {}, {}
local H = { done = false, at = -100 }      -- the two hooks; their addresses stay over worlds

local function fault(key, err) require("faults").fold("thrown-" .. key, "thrown grenade error", err) end

-- ---------------------------------------------------------------- thrower

local function isA(a, path)
    local c = StaticFindObject(path)
    return alive.of(c) and a:IsA(c)
end

local function onSpawned(a, flame)
    if not alive.of(a) or peers.count() == 0 then return end
    local path = a:GetClass():GetFullName():match("%S+%s+(%S+)")
    if not path then return end
    local l, r, v = a:K2_GetActorLocation(), a:K2_GetActorRotation(), a:GetVelocity()
    count = count + 1
    local kind = flame and "flame" or isA(a, CFG.DECOY) and "decoy" or isA(a, CFG.SWARM) and "swarm" or nil
    own[a:GetAddress()] = { n = count, h = native.hold(a), x = l.X, y = l.Y, z = l.Z, kind = kind, untilT = flame and now() + flame.life }
    -- Its end is told as "boom", not as a thing that is gone (props.lua).
    props.endIsQuiet(a)
    net.sendSure("thrown", count, path, f1(l.X), f1(l.Y), f1(l.Z), f1(RotP(r) or 0), f1(r.Yaw or 0), f1(r.Roll or 0),
        f1(v.X), f1(v.Y), f1(v.Z), flame and flame.effect or "", flame and string.format("%.2f", flame.life) or "",
        flame and string.format("%.3f", flame.gravity) or "")
    if log.debugOn then
        log.debug("thrown: own %s (%d) at %.0f %.0f %.0f with %.0f %.0f %.0f cm/s, sent", path:match("([^.]+)$") or path, count,
            l.X, l.Y, l.Z, v.X, v.Y, v.Z)
    end
end

-- A shot of this player's flame weapon. Creatures and turrets shoot the same
-- class, and theirs go their own way (npcfx.lua).
local function onShot(a)
    if not alive.of(a) or a.ApplyHeat ~= true then return end
    local pawn, by = localPC().Pawn, a.OwnerPawn
    if not (alive.of(pawn) and alive.of(by) and by:GetAddress() == pawn:GetAddress()) then return end
    local effect = a.ParticleSystem
    if not alive.of(effect) then return end
    local life = tonumber(a.WeaponData.ProjectileMaxLifetime) or 0
    onSpawned(a, { effect = effect:GetFullName():match("%S+%s+(%S+)") or "", gravity = a.ProjectileMovement.ProjectileGravityScale,
        life = math.min(life > 0 and life or 1, CFG.FLAME_LIFE) })
end

local function tellEnd(o, flag)
    if o.kind == "swarm" or o.kind == "decoy" then ended[#ended + 1] = { kind = o.kind, x = o.x, y = o.y, z = o.z, at = now() } end
    if o.untilT and now() >= o.untilT then return end      -- the copies go by themselves then
    net.sendSure("boom", o.n, flag, f1(o.x), f1(o.y), f1(o.z))
    if log.debugOn then
        log.debug("thrown: own grenade %d %s at %.0f %.0f %.0f, sent", o.n,
            flag == "1" and "exploded and burns on" or flag == "2" and "exploded" or "ended without exploding", o.x, o.y, o.z)
    end
end

-- The game ran an explosion's effects on the actor at addr (gone or not).
local function onBlast(addr)
    local o = own[addr]
    if not o then return end
    own[addr] = nil
    local a = native.held(o.h)
    if a then
        local l = a:K2_GetActorLocation()
        o.x, o.y, o.z = l.X, l.Y, l.Z
    end
    native.unhold(o.h)
    tellEnd(o, a and "1" or "2")
end

-- Where each own grenade is now, for one that explodes as it is destroyed
-- (nothing to read then). One that is gone and has not exploded by the next
-- tick, when the DLL's calls of this tick are in, ended without exploding.
-- Over before they are gone: a flame burns out where it hit, and a spent decoy
-- stays 10 s, hidden.
local function follow()
    for addr, o in pairs(own) do
        local a = native.held(o.h)
        if a and (o.kind == "flame" and a.StartedToDestroy == true or o.kind == "decoy" and a.bHidden == true) then a = nil end
        if a then
            local l = a:K2_GetActorLocation()
            o.x, o.y, o.z = l.X, l.Y, l.Z
        elseif not o.gone then
            o.gone = true
        else
            own[addr] = nil
            native.unhold(o.h)
            tellEnd(o, "0")
        end
    end
end

local function near(l, x, y, z, r) return (l.x - x) ^ 2 + (l.y - y) ^ 2 + (l.z - z) ^ 2 <= r * r end
local function endedAt(kind, x, y, z, r)
    for i = #ended, 1, -1 do
        local e = ended[i]
        if now() - e.at > CFG.ENDED then table.remove(ended, i)
        elseif e.kind == kind and near(e, x, y, z, r) then return i end
    end
end

-- Did an own swarm grenade let this out? Each lets out one: asked once for it.
function M.swarmAt(x, y, z)
    for _, o in pairs(own) do
        if o.kind == "swarm" and not o.used and near(o, x, y, z, CFG.NEAR_SWARM) then o.used = true return true end
    end
    local i = endedAt("swarm", x, y, z, CFG.NEAR_SWARM)
    if i then table.remove(ended, i) end
    return i ~= nil
end

-- Did an own decoy end here just now?
function M.spentAt(l) return endedAt("decoy", l.X, l.Y, l.Z, CFG.NEAR_DECOY) ~= nil end

-- --------------------------------------------------------------- the others

local function remove(a)
    if alive.of(a) then a:K2_DestroyActor() end
end

-- What Explode runs, without the attack (see the top). flag: "1" it burns on,
-- "2" it went with the explosion, "0" it ended without one.
local function blast(a, b)
    if b.flag == "0" then remove(a) return end
    if b.x and b.y and b.z then a:K2_SetActorLocation({ X = b.x, Y = b.y, Z = b.z }, false, {}, true) end
    local ability = a.DetonationAbility
    if not alive.of(ability) then
        log("thrown: a copy of %s has no detonation ability, removed without its effects", a:GetClass():GetFName():ToString())
        remove(a)
        return
    end
    local data = ability.Data
    a:OnPlaySFX(data)
    a:OnPlayEffectSystem(data)
    if b.flag ~= "1" then remove(a) return end
    a:SetupIfDurationAttack()
    -- Explode also stops the fuse's blinking, inside the blueprint where it
    -- cannot be reached: the light would blink on for as long as it burns.
    local light = a.PointLight
    if alive.of(light) then light:SetVisibility(false, false) end
end

-- A flame: see the top. Collision goes first, in the tick it is made in.
local function burn(a, e, effect)
    a.CollisionComp:SetCollisionEnabled(0)
    a:SetActorTickEnabled(false)
    props.endIsQuiet(a)
    a:SetLifeSpan(math.max(0.1, math.min(e.life, CFG.FLAME_LIFE)))
    local m = a.ProjectileMovement
    m.bIgnoreSwarm = true
    m.ProjectileGravityScale = e.gravity
    m.Velocity = { X = e.v[1], Y = e.v[2], Z = e.v[3] }
    StaticFindObject("/Script/Niagara.Default__NiagaraFunctionLibrary"):SpawnSystemAttached(effect, a.RootComponent, FName("None"),
        { X = 0, Y = 0, Z = 0 }, { pitch = 0, Pitch = 0, Yaw = 0, Roll = 0 }, 0, false, true, 0, true)
    copies[e.from] = copies[e.from] or {}
    copies[e.from][e.n] = { h = native.hold(a) }
end

local function make(e, cls, effect)
    local l = e.boom and e.boom.x and e.boom or e.l
    local a, why = native.spawn(localPC().Pawn, cls, { X = l.x, Y = l.y, Z = l.z }, Rot(e.r[1], e.r[2], e.r[3]), "")
    if not alive.of(a) then
        log("thrown: no copy of player %d's %s (%s)", e.from, e.path:match("([^.]+)$") or e.path, tostring(why))
        return
    end
    if effect and isA(a, CFG.FLAME) then return burn(a, e, effect) end
    local decoy = isA(a, CFG.DECOY)
    if effect or not (decoy or isA(a, CFG.BASE)) then
        log("thrown: player %d's %s is no grenade, removed", e.from, e.path)
        remove(a)
        return
    end
    props.endIsQuiet(a)
    local okF, fuse = false, nil
    if decoy then
        -- Its own count never runs out: the thrower's tells the end.
        a.LifeSpan = CFG.NO_FUSE + 2 * CFG.LATE
        require("persist").keepOut(a)
    else
        a.bIsExploded = true      -- its own Explode does nothing (see the top)
        if isA(a, CFG.SWARM) then a.ToSpawn = 0 end
        okF, fuse = pcall(function() return a.DetonationAbility.Data.ProjectileMaxLifetime end)
    end
    a:SetLifeSpan(((okF and type(fuse) == "number" and fuse > 0) and fuse or CFG.NO_FUSE) + CFG.LATE)
    if log.debugOn then
        log.debug("thrown: copy of player %d's %s (%d) at %.0f %.0f %.0f", e.from, e.path:match("([^.]+)$") or e.path, e.n, l.x, l.y, l.z)
    end
    if e.boom then blast(a, e.boom) return end
    -- As the throwing ability does it (BP_Weapon_Ability_Throw, ApplyThrowForce).
    local root = a.RootComponent
    if alive.of(root) then
        root:SetSimulatePhysics(true)
        root:SetPhysicsLinearVelocity({ X = e.v[1], Y = e.v[2], Z = e.v[3] }, false, FName("None"))
    end
    copies[e.from] = copies[e.from] or {}
    copies[e.from][e.n] = { h = native.hold(a) }
end

-- The copies whose class is in now, in the order they were thrown; a class is
-- loaded in the background.
local function makeWaiting(t)
    local left = {}
    for _, e in ipairs(waiting) do
        local cls = assets.want(e.path)
        local effect = e.effect and assets.want(e.effect)
        if alive.of(cls) and (not e.effect or alive.of(effect)) then
            local ok, err = pcall(make, e, cls, effect)
            if not ok then fault("make", err) end
        elseif e.effect and t - e.at > e.life then
            -- Burnt out at the other before its effect was in.
        elseif assets.failed(e.path) or t - e.at > CFG.CLASS_WAIT then
            log("thrown: player %d's %s does not load, no copy", e.from, e.path)
        else
            left[#left + 1] = e
        end
    end
    waiting = left
end

local function num3(a, b, c)
    local x, y, z = tonumber(a), tonumber(b), tonumber(c)
    if x and y and z then return x, y, z end
end

function M.handle(msg)
    local kind = msg[1]
    if kind ~= "thrown" and kind ~= "boom" then return false end
    local from, n = msg.from, tonumber(msg[3])
    if not (from and n) then return true end
    if kind == "thrown" then
        local x, y, z = num3(msg[5], msg[6], msg[7])
        local vx, vy, vz = num3(msg[11], msg[12], msg[13])
        if not (type(msg[4]) == "string" and x and vx) then return true end
        if not native.spawnOn then
            if not H.saidNoDll then
                H.saidNoDll = true
                log("thrown: no copies of the others' grenades without the DLL")
            end
            return true
        end
        waiting[#waiting + 1] = { from = from, n = n, path = msg[4], l = { x = x, y = y, z = z },
            r = { tonumber(msg[8]) or 0, tonumber(msg[9]) or 0, tonumber(msg[10]) or 0 }, v = { vx, vy, vz }, at = now(),
            effect = (msg[14] or "") ~= "" and msg[14] or nil, life = tonumber(msg[15]) or 1, gravity = tonumber(msg[16]) or 1 }
        return true
    end
    local x, y, z = num3(msg[5], msg[6], msg[7])
    local b = { flag = msg[4], x = x, y = y, z = z }
    -- Told before its class was in: made at the place of the explosion, for it.
    for i = #waiting, 1, -1 do
        local e = waiting[i]
        if e.from == from and e.n == n then
            if b.flag == "0" then table.remove(waiting, i) else e.boom = b end
            return true
        end
    end
    local c = copies[from] and copies[from][n]
    if not c then return true end
    copies[from][n] = nil
    local a = native.held(c.h)
    if not a then
        log.debug("thrown: player %d's grenade %d ended, its copy was gone already", from, n)
        return true
    end
    local ok, err = pcall(blast, a, b)
    if not ok then
        fault("blast", err)
        pcall(remove, a)
    end
    native.unhold(c.h)
    return true
end

-- ------------------------------------------------------------------ wiring

local function listen(t)
    if H.done or t - H.at < CFG.HOOK_EVERY then return end
    H.at = t
    if not native.hooks() or type(native.onCallSelf) ~= "function" then H.done = true return end
    local all = true
    for _, h in ipairs({ { "spawnedAt", CFG.SPAWNED, native.onCall, onSpawned }, { "blastAt", CFG.BLAST, native.onCallSelf, onBlast },
        { "decoyAt", CFG.DECOY .. ":OnSpawn", native.onCall, onSpawned }, { "shotAt", CFG.FLAME .. ":OnSpawn", native.onCall, onShot } }) do
        local f = StaticFindObject(h[2])
        local addr = alive.of(f) and f:GetAddress()
        if addr and (H[h[1]] == addr or h[3](h[2], h[4])) then H[h[1]] = addr else all = false end
    end
    if all then
        H.done = true
        log.debug("thrown: grenades thrown here are heard through the DLL")
    end
end

function M.tick(t)
    if not net then return end
    listen(t)
    if next(own) ~= nil then
        local ok, err = pcall(follow)
        if not ok then fault("follow", err) end
    end
    if #waiting > 0 then makeWaiting(t) end
end

-- A player left: its grenades go, the slot may be the next player's.
function M.left(slot)
    for i = #waiting, 1, -1 do if waiting[i].from == slot then table.remove(waiting, i) end end
    for _, c in pairs(copies[slot] or {}) do
        local a = native.held(c.h)
        if a then pcall(remove, a) end
        native.unhold(c.h)
    end
    copies[slot] = nil
end

-- The world is left: its actors are gone with it.
function M.reset()
    for _, o in pairs(own) do native.unhold(o.h) end
    for _, list in pairs(copies) do for _, c in pairs(list) do native.unhold(c.h) end end
    own, copies, waiting, ended = {}, {}, {}, {}
    H.done, H.at = false, -100
end

function M.init(netModule, logFn, localPCFn, nowFn, peersModule, propsModule)
    net, log, localPC, now, peers, props = netModule, log.of(logFn), localPCFn, nowFn, peersModule, propsModule
    native, assets = require("native"), require("assets")
    if not H.leaveHooked then
        H.leaveHooked = true
        peers.onLeave(function(slot) M.left(slot) end)
    end
end

return M
