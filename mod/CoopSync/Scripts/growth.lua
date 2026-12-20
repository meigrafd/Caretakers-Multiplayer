-- A human grown in a Lazarus rack, the same for everyone (user 2026-12-19: one
-- player started a growth and the others did not see it).
--
-- Each game ran the rack for itself: a growth started in one game was not
-- started in the others, and had it been, every game would have eaten the
-- food out of the shared rack (boxes.lua) and made a human of its own. Now a
-- pod grows in one game only and the others show that game's state.
--
-- Which game: the one that runs the machines at the rack's place
-- (zone.authorityAt, as machines.lua does), so the bio waste the rack makes
-- while it grows comes from the same game (machines.lua empties the output of
-- every other). In the other games the pod's FeedHuman is held by the DLL
-- (native.gate, native/src/gate.hpp): its blueprint calls it every frame, and
-- for the length of that call the rack reads as paused, where FeedHuman
-- returns at once. The rack's own pause stays what the players set.
--
-- What is shared is the game's saved state of the growth, as the game's own
-- text (native.text): the rack's pause, and of the pod the target, the
-- timers, what it eats, the properties and traits, the human (CFG.FIELDS). The
-- DLL tells in the tick it happens when a rack or pod changes in what a
-- player sets or the game switches (native.fields, CFG.WATCH); a pod that
-- grows here is looked at once a second, the growth's own step. Sent are the
-- fields that changed. Whoever changes something says so (pause, target,
-- cancel: the game's own functions ran in that player's game, the items a
-- cancel gives back went into the shared rack there); the game that grows
-- answers another's change with the whole state, so changes that cross end
-- the same everywhere. What is said of a rack or pod not loaded here is kept
-- and put onto it when it loads. A newcomer asks the host once.
--
-- One rule guards the game from itself: a pod's GrowTimer is above 0 only
-- while its seed is there. The preview (Simulate, run by the game whenever
-- the rack's contents change) steps until the timer is at 0, and FeedHuman
-- leaves the timer alone without a seed: it would never end (read in the
-- game's program, 2026-12-19). So a timer above 0 is only written with the
-- seed in the pod, and the DLL sets it to 0 inside the call that destroys the
-- seed (native.gate.ward); what it should be waits here for a seed.
--
-- The screens are told with the game's own events (the rack's screen listens
-- to them); the human appears the way the game shows one it loads from a save
-- (OnPersistentActorPostLoad, which also destroys the seed).
-- The seed, the pod in the rack and the food are other modules' (props.lua,
-- boxes.lua), the grown human in the player state is committee.lua's.
local M = {}

local CFG = {
    SCRIPT = "/Script/Voyage.",
    RACK = "VoyageLazarusRack",
    POD = "VoyageLazarusPOD",
    FEED = "/Script/Voyage.VoyageLazarusPOD:FeedHuman",
    BANNED = 0x30,      -- class defaults and templates left out (boxes.lua)
    -- What the DLL compares every tick. HumanPodCurrent and bHasSeedCurrent
    -- are not shared: they say that the holds and wards must be set anew.
    WATCH = {
        r = "bPaused;HumanPodCurrent",
        p = "bHasSeedCurrent;bHasGrowingStarted;bHasHumanCurrent;TargetProfession;GrowSeed;TraitRandomState",
    },
    -- What is shared: all the game saves of a growth. Left out is what each
    -- game works out itself (bHasSeedCurrent, bIsSeedRefrigeratedCurrent,
    -- bHasRackCurrent, GrowSpeed; the rack's bFinishedPodReleased and
    -- FinishedHumanId) and the forecast (the ...Simulated fields).
    FIELDS = {
        r = { "bPaused" },
        p = { "TargetProfession", "bHasGrowingStarted", "TotalGrowTimer", "GrowTimer", "HumanProgressTimerCurrent",
              "ProcessingItemsCurrent", "HumanPropertiesCurrent", "HumanPropertyMultipliersCurrent", "TraitsCurrent",
              "ConsumedItems", "TraitRandomState", "GrowSeed", "bHasHumanCurrent", "HumanId" },
    },
    -- Changes of these alone are the growth going on: sent, not logged.
    QUIET = { GrowTimer = true, TotalGrowTimer = true, HumanProgressTimerCurrent = true, HumanPropertiesCurrent = true,
              HumanPropertyMultipliersCurrent = true, TraitRandomState = true },
    EVERY = 1,          -- s: the game's growth makes one step a second (FeedHuman)
    ASK_EVERY = 5,      -- s between a guest's questions until the host has answered
}
M.CFG = CFG

local log = require("log")
local net, lobby, peers

local SET = {}
for kind, names in pairs(CFG.FIELDS) do
    SET[kind] = {}
    for _, n in ipairs(names) do SET[kind][n] = true end
end

local watch = {}        -- kind -> the DLL's watch; kept over worlds, the classes stay
local known = { r = {}, p = {} }    -- kind -> id -> { addr, f = { field -> text }, at } as last read here
local heard = { r = {}, p = {} }    -- kind -> id -> { f, order }: said of one that is not loaded here
local kept = {}         -- pod id -> the GrowTimer it should have, waiting for a seed
local complained = {}   -- id .. field -> true: a value this game does not take, logged once
local S = { at = -100, askAt = -100, now = 0, sig = nil, mine = {}, podMine = {} }
local asked, off = false, false

local function valid(o) return o ~= nil and o:IsValid() end
local function native() return package.loaded.native or require("native") end
local function text() return native().text end
local function gate() return native().gate end

-- The game's text in one field of a message: no separator, no line end, and
-- never empty (a pod without a human has an empty HumanId).
local function esc(x)
    return "=" .. x:gsub("[%%|\r\n]", function(c) return string.format("%%%02X", c:byte()) end)
end
local function unesc(x)
    return (x:sub(2):gsub("%%(%x%x)", function(h) return string.char(tonumber(h, 16)) end))
end

local function unhold()
    local g = gate()
    if g and S.sig ~= nil then g.clear() end
    S.sig, S.mine, S.podMine = nil, {}, {}
end

local function fail(what, why)
    off = true
    unhold()
    log.error("growth: %s: %s; the Lazarus racks are not shared in this game any more", what, tostring(why))
end

-- How a rack or pod is named to the others, and found by that name.
local function idOf(actor)
    local ok, id = pcall(function()
        local id = require("boxes").idOfActor(actor)
        return id and require("props").wire(id)
    end)
    return ok and id and tostring(id) or nil
end
local function actorOf(id)
    local ok, a = pcall(require("boxes").actorOf, id)
    return ok and valid(a) and a or nil
end

local function seedOf(pod)
    local ok, seed = pcall(function() return pod:GetSeed() end)
    return ok and valid(seed) and seed or nil
end

local function read(kind, obj)
    local f, t = {}, text()
    for _, name in ipairs(CFG.FIELDS[kind]) do
        local s, why = t.get(obj, name)
        if not s then return nil, name .. ": " .. tostring(why) end
        f[name] = s
    end
    return f
end

-- The rack or pod as last read here. first: it was not known, or is another
-- object than the one known (loaded again): then it is taken as it is.
local function seen(kind, obj, id, made)
    local rec, addr = known[kind][id], obj:GetAddress()
    if rec and rec.addr == addr and not made then return rec, false end
    local f, why = read(kind, obj)
    if not f then fail("reading " .. id, why) return nil end
    rec = { addr = addr, f = f, at = -100 }
    known[kind][id] = rec
    return rec, true
end

local function what(kind, id) return (kind == "r" and "rack " or "pod ") .. id end

local function send(to, kind, id, flag, f, names)
    local out = {}
    for _, name in ipairs(names) do
        out[#out + 1] = name
        out[#out + 1] = esc(f[name])
    end
    if to then net.sendTo(to, "grow", kind, id, flag, table.unpack(out))
    else net.send("grow", kind, id, flag, table.unpack(out)) end
end

-- What differs here from what was last read goes to the others.
local function look(kind, obj, id, rec)
    local now, why = read(kind, obj)
    if not now then return fail("reading " .. id, why) end
    local was, names, loud = rec.f, {}, {}
    rec.f, rec.at = now, S.now
    for _, name in ipairs(CFG.FIELDS[kind]) do
        if now[name] ~= was[name] then
            names[#names + 1] = name
            if not CFG.QUIET[name] then loud[#loud + 1] = name end
        end
    end
    if #names == 0 then return end
    if #loud > 0 then log("growth: %s changed here (%s), sent", what(kind, id), table.concat(loud, ", ")) end
    send(nil, kind, id, "c", now, names)
end

-- The screens of this game are told as the game tells them.
local function tell(obj, event)
    local ok, err = pcall(function() obj[event]:Broadcast(obj) end)
    if not ok then log.debug("growth: %s not told: %s", event, tostring(err)) end
end

local function ward(pod)
    local seed = seedOf(pod)
    if not seed then return false end
    local ok, why = gate().ward(seed, pod, "GrowTimer")
    if not ok then fail("guarding a pod's timer", why) return false end
    return true
end

-- After another game's state was put onto a pod: what the game does itself
-- when it gets there on its own.
local function after(obj, id, was, now, changed)
    local started, human = now.bHasGrowingStarted == "True", now.bHasHumanCurrent == "True"
    local wasStarted = was.bHasGrowingStarted == "True"
    if human and was.bHasHumanCurrent ~= "True" then
        local ok, err = pcall(function() obj:OnPersistentActorPostLoad(0) end)
        if ok then log("growth: the human of pod %s is grown, shown here", id)
        else log.error("growth: the human of pod %s is not shown: %s", id, tostring(err)) end
    end
    if changed.TargetProfession then tell(obj, "OnTargetProfessionChanged") end
    if started and not wasStarted then tell(obj, "OnGrowingStarted") end
    if wasStarted and not started and not human then tell(obj, "OnGrowCancelled") end
    if changed.TraitsCurrent then tell(obj, "OnTraitsChanged") end
    if changed.HumanPropertiesCurrent or changed.HumanPropertyMultipliersCurrent then
        tell(obj, "OnPropertiesChanged")
        tell(obj, "OnPropertiesUpdated")
    end
    -- The forecast of a pod that does not grow yet depends on these; Simulate
    -- tells the screens itself. Only with a seed: see the top.
    if not started and not human and (changed.TargetProfession or changed.GrowSeed or changed.TraitRandomState or wasStarted)
        and seedOf(obj) then
        local ok, err = pcall(function() obj:Simulate() end)
        if not ok then log.debug("growth: no forecast for pod %s: %s", id, tostring(err)) end
    elseif changed.GrowTimer or changed.TotalGrowTimer then
        tell(obj, "OnGrowTimerChanged")
    end
end

-- A rack set running by another player in the game that grows: said when it
-- cannot begin here (no power or food in this game), or nothing would tell why
-- nothing grows.
local function canBegin(rack, id)
    pcall(function()
        local pod = rack:GetAttachedPOD()
        if valid(pod) and pod.bHasGrowingStarted ~= true and rack:CanBegin() ~= true then
            log.warn("growth: rack %s was set running by another player, but it cannot begin in this game, which grows it", id)
        end
    end)
end

-- Another game's state onto the rack or pod here. -> something was changed.
local function put(kind, obj, id, rec, got, order)
    local was, changed, n, t = rec.f, {}, 0, text()
    for _, name in ipairs(order) do
        local v = got[name]
        if v ~= was[name] then
            if name == "GrowTimer" and (tonumber(v) or 0) > 0 and not seedOf(obj) then
                if kept[id] == nil then log("growth: pod %s has no seed here, its timer waits for one", id) end
                kept[id] = v
            else
                local ok, why = t.set(obj, name, v)
                if ok then
                    changed[name], n = true, n + 1
                    if name == "GrowTimer" then
                        kept[id] = nil
                        if (tonumber(v) or 0) > 0 and not ward(obj) then return false end
                    end
                elseif not complained[id .. name] then
                    -- One value this game does not take is no reason to stop sharing the rest.
                    complained[id .. name] = true
                    log.error("growth: %s does not take %s here: %s", what(kind, id), name, tostring(why))
                end
            end
        end
    end
    if n == 0 then return false end
    -- Read back: the game may write it otherwise, and that is no change made here.
    rec.f, rec.at = read(kind, obj) or was, S.now
    if kind == "p" then after(obj, id, was, rec.f, changed)
    elseif changed.bPaused and rec.f.bPaused == "False" and S.mine[rec.addr] then canBegin(obj, id) end
    return true
end

-- Does this game have the last word about it: the game that grows it, and
-- the host for a pod that is in no rack.
local function lastWord(kind, addr)
    local mine
    if kind == "r" then mine = S.mine[addr] else mine = S.podMine[addr] end
    if mine == nil then return lobby.role() == "host" end
    return mine
end

-- Which racks this game grows, and the DLL's holds and wards set to match:
-- anew when a rack, its pod, a seed or who grows changed.
local function guard()
    local n, zone, g = native(), require("zone"), gate()
    local racks, pods = n.all(CFG.RACK, CFG.BANNED) or {}, n.all(CFG.POD, CFG.BANNED) or {}
    local mine, podMine, holds, wards, sig = {}, {}, {}, {}, {}
    for _, rack in ipairs(racks) do
        if valid(rack) then
            local ra = rack:GetAddress()
            local own = zone.ownsAt(rack:K2_GetActorLocation()) == true
            mine[ra] = own
            local pod = rack:GetAttachedPOD()
            if valid(pod) then
                podMine[pod:GetAddress()] = own
                if not own then
                    holds[#holds + 1] = { pod, rack }
                    sig[#sig + 1] = "h" .. pod:GetAddress() .. ":" .. ra
                end
            end
        end
    end
    for _, pod in ipairs(pods) do
        local seed = valid(pod) and seedOf(pod)
        if seed then
            wards[#wards + 1] = { seed, pod }
            sig[#sig + 1] = "w" .. seed:GetAddress() .. ":" .. pod:GetAddress()
        end
    end
    S.mine, S.podMine = mine, podMine
    sig = table.concat(sig, ";")
    if sig ~= S.sig then
        g.clear()
        S.sig = sig
        for _, h in ipairs(holds) do
            local ok, why = g.hold(CFG.FEED, h[1], h[2], "bPaused")
            if not ok then fail("holding a pod that grows in another game", why) return nil end
        end
        for _, w in ipairs(wards) do
            local ok, why = g.ward(w[1], w[2], "GrowTimer")
            if not ok then fail("guarding a pod's timer", why) return nil end
        end
        log.debug("growth: %d racks, %d pods; %d pods held, %d timers guarded", #racks, #pods, #holds, #wards)
    end
    return racks, pods
end

-- One rack or pod of this game. now: look at it whatever the time (the DLL
-- told of it).
local function visit(kind, obj, made, now)
    local id = idOf(obj)
    if not id then return end
    local rec, first = seen(kind, obj, id, made)
    if not rec then return end
    local h = heard[kind][id]
    if h then
        heard[kind][id] = nil
        if put(kind, obj, id, rec, h.f, h.order) then log("growth: %s is loaded here now, set to what was said of it", what(kind, id)) end
        return
    end
    if first then return end
    if not now then
        -- Without the DLL's word only a pod that grows here changes.
        if not (kind == "p" and S.podMine[rec.addr] and rec.f.bHasGrowingStarted == "True" and rec.f.bHasHumanCurrent ~= "True") then return end
        if S.now - rec.at < CFG.EVERY then return end
    end
    look(kind, obj, id, rec)
end

-- Timers the DLL set to 0 with their seed, and those that wait for one.
local function timers(t, ...)
    local n = select("#", ...)
    for i = 1, n do
        local pod = select(i, ...)
        local id = valid(pod) and idOf(pod)
        local rec = id and known.p[id]
        if rec and rec.addr == pod:GetAddress() then
            if (tonumber(rec.f.GrowTimer) or 0) > 0 then kept[id] = kept[id] or rec.f.GrowTimer end
            rec.f.GrowTimer = text().get(pod, "GrowTimer") or rec.f.GrowTimer
            log("growth: the seed of pod %s was destroyed while it grew, its timer waits for a seed", id)
        end
    end
    if not t then return end
    for id, want in pairs(kept) do
        local pod = actorOf(id)
        local rec = pod and known.p[id]
        if rec and rec.addr == pod:GetAddress() and seedOf(pod) then
            kept[id] = nil
            if text().set(pod, "GrowTimer", want) and ward(pod) then
                rec.f.GrowTimer = text().get(pod, "GrowTimer") or want
                tell(pod, "OnGrowTimerChanged")
                log("growth: pod %s has its seed, its timer is set again", id)
            end
        end
    end
end

local function ready()
    if watch.r and watch.p then return true end
    local n = native()
    if not (n.text and n.gate and n.fieldsOn and n.liveOn) then
        off = true
        log.warn("growth: the Lazarus racks are not shared without the DLL")
        return false
    end
    watch.r = watch.r or n.fields(CFG.SCRIPT .. CFG.RACK, CFG.WATCH.r)
    watch.p = watch.p or n.fields(CFG.SCRIPT .. CFG.POD, CFG.WATCH.p)
    if watch.r and watch.p then
        log.debug("growth: racks and pods are watched through the DLL")
        return true
    end
    fail("watching racks and pods", "the DLL does not know their fields")
    return false
end

function M.tick(t)
    if off then return end
    local role = lobby.role()
    if (role ~= "host" and role ~= "guest") or peers.count() == 0 then
        -- Nobody to share with: every rack grows in this game, as without the mod.
        if S.sig ~= nil then unhold() end
        return
    end
    if not ready() then return end
    S.now = t
    local due = t - S.at >= CFG.EVERY
    local told = table.pack(gate().told())
    if (told[2] or 0) > 0 then return fail("holding a pod that grows in another game", "the game did not tell the end of a held call") end
    if told.n > 2 or (due and next(kept) ~= nil) then timers(due, table.unpack(told, 3, told.n)) end
    local anew = false
    native().changed(watch.r, function(rack, made)
        anew = true
        if not off then visit("r", rack, made, true) end
    end)
    local pods = {}
    native().changed(watch.p, function(pod, made)
        anew = true
        pods[#pods + 1] = { pod, made }
    end)
    if off then return end
    local racks, all
    if due or anew then
        S.at = due and t or S.at
        racks, all = guard()
        if not racks then return end
    end
    for _, p in ipairs(pods) do
        if off then return end
        visit("p", p[1], p[2], true)
    end
    if not due then return end
    for _, rack in ipairs(racks) do if not off and valid(rack) then visit("r", rack, false, false) end end
    for _, pod in ipairs(all) do if not off and valid(pod) then visit("p", pod, false, false) end end
    if role == "guest" and not asked and t - S.askAt >= CFG.ASK_EVERY then
        S.askAt = t
        net.sendHost("growask")
    end
end

-- To a newcomer: every rack and pod this game has or was told of.
local function answer(to)
    local n, count = native(), 0
    for _, k in ipairs({ { "r", CFG.RACK }, { "p", CFG.POD } }) do
        local kind, class, done = k[1], k[2], {}
        for _, obj in ipairs(n.all(class, CFG.BANNED) or {}) do
            local id = valid(obj) and idOf(obj)
            local rec = id and seen(kind, obj, id)
            if off then return end
            if rec then
                look(kind, obj, id, rec)
                if off then return end
                send(to, kind, id, "f", rec.f, CFG.FIELDS[kind])
                done[id], count = true, count + 1
            end
        end
        for id, h in pairs(heard[kind]) do
            if not done[id] then
                send(to, kind, id, "f", h.f, h.order)
                count = count + 1
            end
        end
    end
    net.sendTo(to, "growall")
    log("growth: %d racks and pods sent to player %s, who asked", count, tostring(to))
end

local function take(kind, id, flag, from, got, order)
    local obj = watch.r and watch.p and actorOf(id)
    if not obj then
        -- Not loaded with this player: kept for when it is.
        local h = heard[kind][id] or { f = {}, order = {} }
        for _, name in ipairs(order) do
            if h.f[name] == nil then h.order[#h.order + 1] = name end
            h.f[name] = got[name]
        end
        heard[kind][id] = h
        return
    end
    local rec = seen(kind, obj, id)
    if not rec then return end
    -- Changes made here first: what comes from another game is put on top of them.
    look(kind, obj, id, rec)
    if off then return end
    local loud = {}
    for _, name in ipairs(order) do if not CFG.QUIET[name] and got[name] ~= rec.f[name] then loud[#loud + 1] = name end end
    local changed = put(kind, obj, id, rec, got, order)
    if off then return end
    if #loud > 0 then log("growth: %s from player %s (%s), %s", what(kind, id), tostring(from or "?"), table.concat(loud, ", "), changed and "set here" or "not taken") end
    -- The last word: only on a change someone made, never on another's last
    -- word (two games that both think they grow it would answer each other for ever).
    if changed and flag == "c" and lastWord(kind, rec.addr) then send(nil, kind, id, "f", rec.f, CFG.FIELDS[kind]) end
end

function M.handle(msg)
    local kind = msg[1]
    if kind ~= "grow" and kind ~= "growask" and kind ~= "growall" then return false end
    if off then return true end
    local role = lobby.role()
    if role ~= "host" and role ~= "guest" then return true end
    if kind == "growall" then
        if msg.from == (net.HOST or 1) then asked = true end
        return true
    end
    if kind == "growask" then
        if role == "host" and msg.from and watch.r and watch.p then
            local ok, err = pcall(answer, msg.from)
            if not ok then log.error("growth: answering player %s: %s", tostring(msg.from), tostring(err)) end
        end
        return true
    end
    local of, id, flag = msg[3], msg[4], msg[5]
    if not (SET[of] and id and id ~= "") then return true end
    local got, order = {}, {}
    for i = 6, #msg, 2 do
        local name, v = msg[i], msg[i + 1]
        if SET[of][name] and type(v) == "string" and v:sub(1, 1) == "=" and got[name] == nil then
            got[name], order[#order + 1] = unesc(v), name
        end
    end
    if #order == 0 then return true end
    local ok, err = pcall(take, of, id, flag, msg.from, got, order)
    if not ok then log.error("growth: %s from player %s: %s", what(of, id), tostring(msg.from or "?"), tostring(err)) end
    return true
end

function M.init(netModule, lobbyModule, logFn, peersModule)
    net, lobby, log, peers = netModule, lobbyModule, log.of(logFn), peersModule
end

-- The world is left: nothing of it is held or known any more.
function M.reset()
    unhold()
    known, heard, kept, complained = { r = {}, p = {} }, { r = {}, p = {} }, {}, {}
    S = { at = -100, askAt = -100, now = 0, sig = nil, mine = {}, podMine = {} }
    asked, off = false, false
end

return M
