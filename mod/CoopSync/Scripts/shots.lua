-- The sound of another player's shot (user 2026-12-12: "when a guest fires
-- their weapon I do not hear it"). The puppet plays the shooter's montage
-- (anim.lua, amon), but the game plays a shot's sound from the weapon's
-- ability data (FVoyageAbilitySfxData) in the shooter's game only.
--
-- The shooter's game sees a shot as the ammunition in the weapon in its hand
-- going down (AVoyageWeaponBallistic.CurrentAmmoCount, read each tick) and
-- sends shot|<sound path>|<shots>[|m|<trigger>]. Every other game plays that
-- sound at the shooter's puppet, one shot after the other SPACING s apart. A
-- reload raises the count and is no shot. Weapons without ammunition (water
-- jet, tools) are not covered.
--
-- Two kinds of sound (user 2026-12-14, the bolt gun was silent: "sounds
-- false"): a one-shot AbilityActivationSound, played at the puppet as before;
-- and the ballistic weapons' AbilityMetaSound, a MetaSound the game keeps
-- playing on the weapon and fires once per shot by a trigger parameter
-- (BP_WeaponAbility_Common.MetaTrigger_AbilityActivated). That one ("m") is
-- played as one voice per shooter attached to its puppet's hand, the trigger
-- set on it per shot, and stopped VOICE_IDLE s after the last shot.
--
-- A sound not loaded here yet is asked for in the background (assets.lua);
-- the shots until it is in stay silent, a late bang would be wrong.
local log = require("log")
local assets = require("assets")
local native = require("native")
-- Taken at load, before main.lua puts its logging pcall in place: the first
-- way of setting a trigger may fail by design (fire), no error line.
local rawPcall = pcall

local M = {}

local CFG = {
    BALLISTIC = "/Script/Voyage.VoyageWeaponBallistic",
    ABILITY = "/Script/Voyage.EquipmentAbilityComponent",
    STATICS = "/Script/Engine.Default__GameplayStatics",
    -- The ability class whose instance holds the weapon data the game fires
    -- with (ammunition and attachments applied) and the MetaSound's trigger.
    COMMON = "BP_WeaponAbility_Common_C",
    CLASS_DEPTH = 5,    -- classes looked up the chain for COMMON
    MAX_SHOTS = 10,     -- per line; more in one tick is a refill, not shots
    SPACING = 0.06,     -- s between the shots of one line played here
    HAND = "hand_r",    -- the puppet's bone the voice hangs on (the weapon's hand)
    -- A shooter's MetaSound voice is stopped this long after its last shot:
    -- a shot's echo is gone well within it, and a voice left playing holds
    -- one of the engine's voices for nothing. The next shot starts it again.
    VOICE_IDLE = 3,
}
M.CFG = CFG

local net, now
local localPC   -- kept for the same init as the other modules
local gear                  -- gear.lua: the equipment in the own hand
-- own.obj and the sounds are holds (native.hold): a weapon put away or a
-- sound the collector unloaded is freed, and IsValid on it then is an access
-- violation past every pcall. A held entry reads nil once it is gone.
local own = native.heldFields("obj")({ path = nil, count = nil })
-- weapon path .. "|" .. ammunition -> { path, meta, trigger } or false (none
-- found). Keyed by the ammunition too: another one can bring its own sound,
-- and a false is tried again with the next weapon or ammunition.
local soundOf = {}
local sounds = native.heldMap()   -- sound path -> loaded sound, held
local queue = {}            -- player -> { sound path, shots left, next time, meta, trigger }
local voices = {}           -- player -> { path, h (native handle), obj path, at }
local heard = {}            -- player -> true once a shot line of it came
local missingLogged = {}
local triggerWay = nil      -- "trigger" / "bool" once one worked on a voice

local function pathOf(o) return o:GetFullName():match("%S+%s+(%S+)") end

local function valid(o)
    local ok, v = pcall(function() return o ~= nil and o:IsValid() end)
    return ok and v
end

-- Is c of the ability class with the game's runtime weapon data? By the
-- class chain's names (its asset path is not known here).
local function isCommon(c)
    local ok, yes = pcall(function()
        local k = c:GetClass()
        for _ = 1, CFG.CLASS_DEPTH do
            if not (k and k:IsValid()) then return false end
            if k:GetFName():ToString() == CFG.COMMON then return true end
            k = k:GetSuperStruct()
        end
        return false
    end)
    return ok and yes
end

-- Where the weapon's sound data lies, in the order it is searched: the
-- ability instances' own weapon data (what the game fires with), the front
-- override ability, the abilities' data assets, the loaded ammunition's data.
-- Each: { label, function returning FVoyageAbilitySfxData, ability component }.
local function sourcesOf(w)
    local melee
    pcall(function()
        local m = w.MeleeAbilityComponent
        if m and m:IsValid() then melee = m:GetAddress() end
    end)
    local comps = {}
    for _, x in ipairs(w:K2_GetComponentsByClass(StaticFindObject(CFG.ABILITY)) or {}) do
        local c = x.get and x:get() or x
        if valid(c) and c:GetAddress() ~= melee then comps[#comps + 1] = c end
    end
    local list = {}
    for _, c in ipairs(comps) do
        if isCommon(c) then
            list[#list + 1] = { "ability weapon data", function() return c.WeaponData.SfxData end, c }
        end
    end
    local front
    pcall(function()
        local f = w.FrontOverrideAbility
        if f and f:IsValid() then front = f end
    end)
    if front then
        list[#list + 1] = { "front ability", function() return front.AbilityData.Data.SfxData end, front }
    end
    for _, c in ipairs(comps) do
        list[#list + 1] = { "ability data", function() return c.AbilityData.Data.SfxData end, c }
    end
    list[#list + 1] = { "ammunition", function() return w.CurrentAmmo.WeaponData.SfxData end, nil }
    return list, comps
end

local function triggerOf(c)
    local ok, t = pcall(function()
        local n = c.MetaTrigger_AbilityActivated
        return n and n:ToString()
    end)
    if ok and type(t) == "string" and t ~= "" and t ~= "None" then return t end
end

-- The weapon's shot sound: the one-shot AbilityActivationSound of the first
-- source that has one, else its AbilityMetaSound with the trigger that fires
-- it. false when none has either.
local function shotSound(w, name)
    local list, comps = sourcesOf(w)
    for _, field in ipairs({ "AbilityActivationSound", "AbilityMetaSound" }) do
        for _, src in ipairs(list) do
            local ok, s = pcall(function()
                local sfx = src[2]()
                local snd = sfx and sfx[field]
                if snd and snd:IsValid() then return pathOf(snd) end
            end)
            if ok and s then
                local meta = field == "AbilityMetaSound"
                local trig
                if meta then
                    trig = src[3] and isCommon(src[3]) and triggerOf(src[3])
                    for _, c in ipairs(comps) do
                        if trig then break end
                        if isCommon(c) then trig = triggerOf(c) end
                    end
                end
                log.debug("shots: weapon %s sounds %s (%s of the %s%s)", name, s:match("[^.]+$") or s, field, src[1],
                    trig and (", trigger " .. trig) or "")
                return { path = s, meta = meta, trigger = trig or nil }
            end
        end
    end
    -- Last, what the weapon itself sounds with (user 2026-12-14: the bolt gun's
    -- shots were seen, not heard; its data has no shot sound in any of the
    -- places above, it plays them on a MetaSound of its own audio component).
    -- UAudioComponent.Sound, header-declared; a playing one first.
    local found
    pcall(function()
        for _, x in ipairs(w:K2_GetComponentsByClass(StaticFindObject("/Script/Engine.AudioComponent")) or {}) do
            local c = x.get and x:get() or x
            local snd = valid(c) and c.Sound
            if snd and snd:IsValid() then
                local playing = c:IsPlaying()
                -- The class is the full name's first word.
                local meta = (snd:GetFullName():match("^(%S+)") or ""):find("MetaSound", 1, true) ~= nil
                -- A plain sound only while it plays (at the shot): an idle hum
                -- played at the puppet as a one-shot would not end.
                if (meta or playing) and (not found or (playing and not found.playing)) then
                    found = { path = pathOf(snd), meta = meta, playing = playing }
                end
            end
        end
    end)
    if found then
        local trig
        for _, c in ipairs(comps) do
            if trig then break end
            if isCommon(c) then trig = triggerOf(c) end
        end
        log.debug("shots: weapon %s sounds %s (its own audio component%s%s)", name, found.path:match("[^.]+$") or found.path,
            found.meta and ", MetaSound" or "", trig and (", trigger " .. trig) or "")
        return { path = found.path, meta = found.meta, trigger = trig or nil }
    end
    log.debug("shots: weapon %s has no shot sound in %d places, nor an audio component with one", name, #list)
    return false
end

local function ammoKey(w)
    local ok, k = pcall(function()
        local a = w.CurrentAmmo
        return (a and a:IsValid()) and tostring(a:GetAddress()) or "-"
    end)
    return ok and k or "-"
end

-- The own weapon in hand, its ammunition read; a drop is shots, sent.
local function watchOwn()
    local path = gear and gear.handPath
    if not path then own.path, own.obj, own.count = nil, nil, nil return end
    if path ~= own.path or not own.obj then
        local w = gear.handActor
        -- Gone (gear's hold): not looked up by path, gear's next look has it.
        if w == nil and not gear.handHeld then w = StaticFindObject(path) end
        if path ~= own.path then
            -- Another weapon: what was found nothing in is searched again.
            for k, v in pairs(soundOf) do if v == false then soundOf[k] = nil end end
        end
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
    M.lastAt = now()        -- swarms.lua: whose shot a creature died of
    local key = path .. "|" .. ammoKey(w)
    local snd = soundOf[key]
    if snd == nil then
        snd = shotSound(w, path:match("[^.]+$") or path)
        soundOf[key] = snd
    end
    if not snd then return end
    if snd.meta then net.send("shot", snd.path, was - n, "m", snd.trigger or "-")
    else net.send("shot", snd.path, was - n) end
end

local function soundLoaded(path)
    local s = sounds[path]
    if s then return s end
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

-- A shooter's MetaSound voice: by DLL handle, by path without the DLL.
local function voiceComp(v)
    local c
    if v.h then c = native.get(v.h) elseif v.obj then c = StaticFindObject(v.obj) end
    if c and c:IsValid() then return c end
end

local function stopVoice(id)
    local v = voices[id]
    voices[id] = nil
    if not v then return end
    local c = voiceComp(v)
    if c then pcall(function() c:Stop() end) end
    native.release(v.h)
end

-- One shot on a voice: the trigger set (the interface's SetTriggerParameter;
-- where that cannot be called on the component, a bool of the same name,
-- which a MetaSound trigger input takes as a trigger).
local function fire(c, trig)
    if not trig then return end
    local name = FName(trig)
    if triggerWay ~= "bool" then
        local ok = rawPcall(function() c:SetTriggerParameter(name) end)
        if ok then
            if not triggerWay then triggerWay = "trigger" log.debug("shots: MetaSound trigger set as a trigger") end
            return
        end
        if triggerWay == "trigger" then return end
        triggerWay = "bool"
        log.debug("shots: MetaSound trigger set as a bool")
    end
    pcall(function() c:SetBoolParameter(name, true) end)
end

M.fire = fire      -- zap.lua: the triggers of a held tool's sounds

local function playMeta(id, puppet, s, path, trig)
    local v = voices[id]
    local c = v and v.path == path and voiceComp(v)
    if c then
        -- A voice that ended by itself (a MetaSound that finishes) is started again.
        if not c:IsPlaying() then c:Play(0.0) end
        fire(c, trig)
        v.at = now()
        return
    end
    stopVoice(id)
    local okM, mesh = pcall(function() return require("anim").mesh(puppet) end)
    if not (okM and mesh) then mesh = puppet.RootComponent end
    local gs = StaticFindObject(CFG.STATICS)
    -- Snapped to the hand bone, stopped with the puppet, gone when it ends.
    c = gs:SpawnSoundAttached(s, mesh, FName(CFG.HAND), { X = 0, Y = 0, Z = 0 }, { Pitch = 0, Yaw = 0, Roll = 0 }, 2,
        true, 1.0, 1.0, 0.0, nil, nil, true)
    if not (c and c:IsValid()) then return end
    local h = native.keep(c)
    voices[id] = { path = path, h = h, obj = (not h) and pathOf(c) or nil, at = now() }
    fire(c, trig)
end

local function play(id, q)
    local puppet = M.peers and M.peers.puppet(id)
    if not (puppet and puppet:IsValid()) then return end
    local s = soundLoaded(q.path)
    if not s then return end
    if q.meta then return playMeta(id, puppet, s, q.path, q.trigger) end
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
            local okP, errP = pcall(play, id, q)
            if not okP then log.error("shots: playing for player %s: %s", tostring(id), tostring(errP)) end
            q.left = q.left - 1
            if q.left <= 0 then queue[id] = nil else q.at = t + CFG.SPACING end
        end
    end
    for id, v in pairs(voices) do
        if t - v.at > CFG.VOICE_IDLE then pcall(stopVoice, id) end
    end
end

function M.handle(msg)
    if msg[1] ~= "shot" then return false end
    local id, path, n = msg.from, msg[3], math.floor(tonumber(msg[4]) or 1)
    if not (id and path) then return true end
    n = math.max(1, math.min(n, CFG.MAX_SHOTS))
    local meta = msg[5] == "m"
    local trig = meta and msg[6] ~= "-" and msg[6] or nil
    if not heard[id] then
        heard[id] = true
        log.debug("shots: first shot from player %s: %s%s", tostring(id), path:match("[^.]+$") or path,
            meta and (" (MetaSound, trigger " .. tostring(trig) .. ")") or "")
    end
    local q = queue[id]
    if q and q.path == path then q.left = q.left + n
    else queue[id] = { path = path, left = n, at = now(), meta = meta, trigger = trig } end
    return true
end

function M.peerLeft(id)
    queue[id], heard[id] = nil, nil
    pcall(stopVoice, id)
end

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
    -- The voices went with the world (their puppets); only the handles go here.
    for _, v in pairs(voices) do native.release(v.h) end
    soundOf, queue, missingLogged, voices, heard = {}, {}, {}, {}, {}
end

return M
