-- Host settings: what the host can see and change during the game, on the
-- Settings page of the Multiplayer window (mpwindow.lua). Guests see the same
-- page read only.
--
--   debuglog debug output (log.lua): the routine debug lines in the UE4SS
--            console and the log file, and the work done only for them. Off
--            by default (user 2026-12-03: with eight players performance
--            comes first); errors and events are always written and shown.
--            Until 0.3.0 this field was "debug", the echo of every line to
--            the console; it is the first hset field either way, and the
--            file key changed so an old file's debug=1 does not turn it on.
--   hints    drift.hints, the pause menu's row when the worlds drift apart.
--   ping     kick a guest whose round trip (latency.lua) stays at or over
--            this many ms for LAG_SECONDS; 0 = never.
--   silence  kick a guest that has not answered the host's pings for this
--            many s; 0 = never.
--   max      players coopnet lets in from now on (2..maxplayers.lua); who is in stays.
--   skills   skills and enhancers shared by all (on, as before) or each
--            player's own (off; prog.lua). Last in the hset line: a host
--            without it sends one field less, and a guest takes the default.
--   autosave the host's periodic save of the world, in minutes (0 = off),
--            without the game's save notice (user 2026-12-04; before, every
--            10 min with the notice). Host only; sent along so a guest's
--            page shows it.
--   savenote a small "Saved" in the top right corner when such a save is
--            written (notice.lua), so the host can see it works. On by default.
--   zone     how far, in metres, a player may be from a zone's leader and still
--            share its creatures (zone.lua); farther off a player leads a zone
--            of its own, for itself and those near it.
--   autokeep how many autosaves are kept, of all worlds together (lobby.lua);
--            older ones go, with the game's backups of them.
--   respawn  how far, in metres, from where a player died a backup station
--            may be and still be offered on the death screen (death.lua).
--            Its own setting since 2026-12-09; before, the zone range was used
--            for it too. Last in the hset line: a host without it sends one
--            field less, and a guest takes the default.
--   boatsafe protect the boat at rest (boat.lua; user 2026-12-14): while it lies
--            at anchor or moored, it takes no damage at all (the damage guard,
--            mines and creatures included) and its
--            rocking is damped (calmHull). On by default (user 2026-12-14,
--            after it rocked a lot). Last in the hset line: a host without it
--            sends one field less, and a guest takes the default. File key
--            "protectBoatAtRest"; the first test build's "noBoatDamageAtRest"
--            (default off) is not read, so every host starts with it on.
--   friendspawn the death screen offers to come back beside another player
--            (death.lua). On by default, as it was before the setting; off,
--            only the boat (or the world's start without one) and a backup
--            station in range are offered (user 2026-12-20). File key
--            "respawnAtPlayers".
--   solid    players block each other (peers.lua). On by default, as it was
--            before the setting; off, each walks through the others (user
--            2027-01-01). Last in the hset line. File key "playersCollide".
--   hostboat the host's game runs the boat, whoever steers (boat.lua, own.HR). On by
--            default; off, as it was before the setting: the game of whoever is at the
--            wheel. Last in the hset line: a host without it sends one field less, and a
--            guest takes the default (it goes by what the boat's state says, field 24).
--            File key "hostRunsBoat".
--
-- The host keeps its values in its state.json ("hostSettings", store.lua), like the
-- player name (lobby.lua). They go to the guests as "hset" when one changes
-- and to each guest when it says hello. A guest applies what concerns its
-- own game (debug, hints, the limit for its player count) for the session
-- only: when the session ends its own values (its file, the defaults) are
-- back. The defaults are what the mod did before this page existed.
--
-- The kick itself is coopnet's (session.py kick: the guest hears !kicked,
-- reliably, and leaves without a rejoin, lobby.lua); here only when.
local M = {}
local T = require("text")
local MAX_PLAYERS = require("maxplayers")
local latency = require("latency")
local faults = require("faults")
local drift = require("drift")
local store = require("store")

M.PING_STEPS = { 0, 500, 1000, 2000 }
M.SILENCE_STEPS = { 0, 30, 60, 120 }
M.AUTOSAVE_STEPS = { 0, 2, 5, 10, 30 }
M.ZONE_STEPS = { 150, 200, 300, 500, 1000 }
M.AUTOKEEP_STEPS = { 3, 5, 10, 20, 50 }
M.RESPAWN_STEPS = { 150, 300, 500, 1000, 2000 }
M.MAX_MIN, M.MAX_MAX = 2, MAX_PLAYERS
-- How long the round trip must stay over the limit: a single save or a
-- world streaming in on the guest lifts it for a few seconds, which is no
-- reason to throw anyone out.
M.LAG_SECONDS = 20
-- An answer this recent counts as the guest answering (the host pings every
-- 0.5 s, main.lua).
M.FRESH = 2
-- The longest step one tick adds to a guest's count. The host's own stall (a
-- save, a hitch) is not the guest's silence: a 10 s freeze counts as 1 s.
M.STEP_MAX = 1

M.DEFAULTS = { debuglog = false, hints = true, ping = 0, silence = 0, max = MAX_PLAYERS, skills = true, autosave = 10, savenote = true, zone = 300, autokeep = 5, respawn = 300, boatsafe = true, friendspawn = true, solid = true, hostboat = true }
-- The order of the hset fields and of the page's rows.
local KEYS = { "debuglog", "hints", "ping", "silence", "max", "skills", "autosave", "savenote", "zone", "autokeep", "respawn", "boatsafe", "friendspawn", "solid", "hostboat" }
local function isBool(key)
    return key == "debuglog" or key == "hints" or key == "skills" or key == "savenote" or key == "boatsafe" or key == "friendspawn" or key == "solid" or key == "hostboat"
end
-- The names in state.json ("hostSettings", store.lua); the short keys stay the
-- code's and the hset line's.
M.FILE_KEYS = {
    debuglog = "debugOutput",
    hints = "driftHints",
    ping = "kickPingMs",
    silence = "kickSilenceSeconds",
    max = "maxPlayers",
    skills = "sharedSkills",
    autosave = "autosaveMinutes",
    savenote = "saveNotice",
    zone = "zoneRangeMeters",
    autokeep = "autosavesKept",
    respawn = "respawnRangeMeters",
    boatsafe = "protectBoatAtRest",
    friendspawn = "respawnAtPlayers",
    solid = "playersCollide",
    hostboat = "hostRunsBoat",
}

local log = require("log")
local net, lobby
local persist          -- false without an io folder (tests that only need the values)
-- What this game's file (or the defaults) says; changed only by this game as host.
local own = {}
-- What is in effect: own, or the host's while a guest is in a session.
local cur = {}
local fromHost = false
-- Host: slot -> { armed (os.clock), answered, lag (s over the limit), quiet (s silent) }
local watch = {}
local kicked = {}            -- slot -> true once a kick went out for it
local lastTick

local function now() return os.clock() end
local function noop() end

local function copy(t)
    local out = {}
    for k, v in pairs(t) do out[k] = v end
    return out
end

local function inSteps(steps, v)
    for _, s in ipairs(steps) do if s == v then return true end end
    return false
end

-- One value from text (the file, a hset field); nil when it is not one this
-- setting can take (an edited file, a newer host).
local function parse(key, s)
    if isBool(key) then
        if s == "1" then return true elseif s == "0" then return false end
        return nil
    end
    local n = tonumber(s)
    if not n or n ~= math.floor(n) then return nil end
    if key == "ping" then return inSteps(M.PING_STEPS, n) and n or nil end
    if key == "silence" then return inSteps(M.SILENCE_STEPS, n) and n or nil end
    if key == "autosave" then return inSteps(M.AUTOSAVE_STEPS, n) and n or nil end
    if key == "zone" then return inSteps(M.ZONE_STEPS, n) and n or nil end
    if key == "autokeep" then return inSteps(M.AUTOKEEP_STEPS, n) and n or nil end
    if key == "respawn" then return inSteps(M.RESPAWN_STEPS, n) and n or nil end
    if key == "max" then return (n >= M.MAX_MIN and n <= M.MAX_MAX) and n or nil end
end

local function text(v)
    if type(v) == "boolean" then return v and "1" or "0" end
    return string.format("%d", v)
end

-- What the values do in this game.
local function apply()
    drift.hints = cur.hints
    log.debugOn = cur.debuglog
    if not lobby then return end
    -- The limit coopnet gets when this game hosts (lobby's host command):
    -- always this game's own, also before it hosts.
    lobby.playerLimit = own.max
    -- Hosting already: the player list shows it at once (coopnet's slot line
    -- that set net.max is not sent again for a running session).
    if lobby.role and lobby.role() == "host" then net.max = own.max end
end

-- The old file (until 0.3.27): "key=value" lines with the short keys.
local function migrateOld(s)
    local t = {}
    for line in s:gmatch("[^\r\n]+") do
        local k, v = line:match("^%s*([%w_]+)%s*=%s*(%S+)")
        if k and M.DEFAULTS[k] ~= nil then
            local val = parse(k, v)
            if val ~= nil then t[M.FILE_KEYS[k]] = val end
        end
    end
    store.set("hostSettings", t)
end

local function load()
    own = copy(M.DEFAULTS)
    if not persist then return end
    store.migrate("vardinstallningar.txt", migrateOld)
    local t = store.get("hostSettings")
    if type(t) ~= "table" then return end
    for _, k in ipairs(KEYS) do
        local v = t[M.FILE_KEYS[k]]
        if v ~= nil then
            -- Through the same check as a hset field: an edited file may hold anything.
            local val = parse(k, type(v) == "boolean" and (v and "1" or "0") or tostring(v))
            if val ~= nil then own[k] = val end
        end
    end
end

local function save()
    if not persist then return end
    local t = {}
    for _, k in ipairs(KEYS) do t[M.FILE_KEYS[k]] = own[k] end
    store.set("hostSettings", t)
end

-- The fields of a hset line, in KEYS order.
local function fields()
    local out = {}
    for i, k in ipairs(KEYS) do out[i] = text(cur[k]) end
    return table.unpack(out)
end

-- ioName: the game's io folder (main, or the bench's host/guest).
function M.init(netModule, logFn, lobbyModule, ioName)
    net, log, lobby = netModule, log.of(logFn), lobbyModule
    persist = ioName ~= nil
    if ioName then store.init(ioName, log) end
    load()
    cur, fromHost = copy(own), false
    apply()
end

function M.get(key) return cur[key] end
function M.fromHost() return fromHost end

-- Host: the values to every guest.
local function broadcast()
    net.send("hset", fields())
end

-- The values a setting can take, in the order the page shows them.
function M.steps(key)
    if isBool(key) then return { true, false } end
    if key == "ping" then return M.PING_STEPS end
    if key == "silence" then return M.SILENCE_STEPS end
    if key == "autosave" then return M.AUTOSAVE_STEPS end
    if key == "zone" then return M.ZONE_STEPS end
    if key == "autokeep" then return M.AUTOKEEP_STEPS end
    if key == "respawn" then return M.RESPAWN_STEPS end
    if key == "max" then
        local out = {}
        for n = M.MAX_MIN, M.MAX_MAX do out[#out + 1] = n end
        return out
    end
end

-- Host: several settings at once (the Multiplayer window's Apply). Values
-- that a setting cannot take are left out; the file is written and the
-- guests get the values once. The keys that changed, in KEYS order.
function M.setMany(values)
    if not (lobby and lobby.role() == "host") then return {} end
    local changed = {}
    for _, key in ipairs(KEYS) do
        local v = values[key]
        local kind = isBool(key) and "boolean" or "number"
        if type(v) == kind and v ~= cur[key] and parse(key, text(v)) == v then
            own[key], cur[key] = v, v
            changed[#changed + 1] = key
        end
    end
    if #changed == 0 then return changed end
    for _, key in ipairs(changed) do
        -- A limit switched on starts counting from now, not from what the
        -- counters saw while it was off.
        if key == "ping" or key == "silence" then
            for _, w in pairs(watch) do w.lag, w.quiet = 0, 0 end
        end
        log("host setting %s = %s", key, text(cur[key]))
    end
    save()
    apply()
    for _, key in ipairs(changed) do
        if key == "max" and lobby.resendHost then lobby.resendHost() end
    end
    broadcast()
    return changed
end

-- Outside a session (the title screen's Multiplayer window): this game's own
-- values, saved and used when it hosts next. The changed keys, as setMany.
function M.setOwnMany(values)
    if fromHost or (lobby and lobby.role and lobby.role()) then return {} end
    local changed = {}
    for _, key in ipairs(KEYS) do
        local v = values[key]
        local kind = isBool(key) and "boolean" or "number"
        if type(v) == kind and v ~= own[key] and parse(key, text(v)) == v then
            own[key], cur[key] = v, v
            changed[#changed + 1] = key
            log("own setting %s = %s", key, text(v))
        end
    end
    if #changed > 0 then
        save()
        apply()
    end
    return changed
end

-- Host: one setting stepped to its next value. True when something changed.
function M.cycle(key)
    if not (lobby and lobby.role() == "host") then return false end
    local steps = M.steps(key)
    if not steps then return false end
    local nextV = steps[1]
    for i, s in ipairs(steps) do
        if s == cur[key] then nextV = steps[i % #steps + 1] break end
    end
    return #M.setMany({ [key] = nextV }) > 0
end

-- Outside a session (the Multiplayer menu): this game's own debug output,
-- kept like the host's values. In a session the host's page decides.
function M.cycleOwn(key)
    if key ~= "debuglog" or fromHost or (lobby and lobby.role and lobby.role()) then return false end
    own[key] = not own[key]
    cur[key] = own[key]
    save()
    apply()
    log("own setting %s = %s", key, text(own[key]))
    return true
end

-- Host: a guest said hello (lobby.lua). It gets the values, and its counters
-- start over: it is on its way through a world load, where it answers no ping.
function M.hello(slot)
    slot = tonumber(slot)
    if not slot or slot < 2 or slot > MAX_PLAYERS then return end
    watch[slot] = nil
    if lobby and lobby.role() == "host" then net.sendTo(slot, "hset", fields()) end
end

-- Guest: the host's values.
function M.apply(msg)
    if msg.from ~= net.HOST or net.isHost() then return end
    local got = {}
    for i, k in ipairs(KEYS) do
        local raw = msg[2 + i]
        -- A host of an older version sends fewer fields: the rest as before.
        local v
        if raw == nil or raw == "" then v = M.DEFAULTS[k] else v = parse(k, raw) end
        if v == nil then return end
        got[k] = v
    end
    local changed = not fromHost
    for k, v in pairs(got) do
        if cur[k] ~= v then changed = true end
        cur[k] = v
    end
    fromHost = true
    -- The host's limit is this session's (the player list shows n of max).
    net.max = got.max
    apply()
    if changed then
        log("host settings from host: debugging %s, hints %s, ping %d, silence %d, max %d, skills %s, autosave %d min",
            got.debuglog and "on" or "off", got.hints and "on" or "off", got.ping, got.silence, got.max,
            got.skills and "shared" or "own", got.autosave)
    end
end

local function kick(slot, why)
    kicked[slot] = true
    watch[slot] = nil
    log("player %d is kicked: %s", slot, why)
    pcall(function() require("bugreport").note(string.format("player %d kicked (%s)", slot, why)) end)
    net.send("steam", "kick", slot)
end

-- Host: the Multiplayer window's Kick, after its question. True when it kicked.
function M.kickNow(slot)
    slot = tonumber(slot)
    if not (lobby and lobby.role() == "host") or not slot or slot < 2 or slot > MAX_PLAYERS then return false end
    if not lobby.players[slot] or kicked[slot] then return false end
    kick(slot, "the host chose it in the window")
    return true
end

-- Host, every tick in a settled world (main.lua, beside the pings): counts
-- how long each guest has been over the ping limit and silent, and kicks one
-- over a limit. A guest counts as silent only once it has answered in this
-- world (or since its last hello): one still loading answers nothing.
function M.hostTick()
    local t = now()
    local dt = lastTick and t - lastTick or 0
    lastTick = t
    if dt < 0 then dt = 0 end
    if dt > M.STEP_MAX then dt = M.STEP_MAX end
    local limit, silence = cur.ping, cur.silence
    for slot = 2, MAX_PLAYERS do
        local w = watch[slot]
        if not lobby.players[slot] or kicked[slot] then
            if w then watch[slot] = nil end
        else
            if not w then
                w = { armed = t, answered = false, lag = 0, quiet = 0 }
                watch[slot] = w
            end
            local at = latency.answeredAt(slot)
            if at and at >= w.armed then w.answered = true end
            if silence > 0 and w.answered and not (at and t - at <= M.FRESH) then
                w.quiet = w.quiet + dt
            else
                w.quiet = 0
            end
            local ms = limit > 0 and latency.of(slot)
            if ms and ms >= limit then w.lag = w.lag + dt else w.lag = 0 end
            if silence > 0 and w.quiet >= silence then
                kick(slot, string.format("no response for %d s", silence))
            elseif limit > 0 and w.lag >= M.LAG_SECONDS then
                kick(slot, string.format("ping %d ms over %d ms for %d s", ms or 0, limit, M.LAG_SECONDS))
            end
        end
    end
end

-- The host left its world: the counters start over in the next one (the
-- guests reload too, and the pings stop meanwhile).
function M.worldLeft()
    watch, lastTick = {}, nil
end

-- A player left (or the slot was taken anew).
function M.forget(slot)
    slot = tonumber(slot)
    if not slot then return end
    watch[slot], kicked[slot] = nil, nil
end

-- The session is over: this game's own values again.
function M.reset()
    watch, kicked, lastTick = {}, {}, nil
    cur, fromHost = copy(own), false
    apply()
end

-- A setting's label with its value (the title screen's debug row, menu.lua).
local function onOff(v) return T(v and "hs_on" or "hs_off") end

local function driftWord()
    local s = drift.status()
    if s.state == "host" then return T("hs_drift_host", s.guests or 0) end
    if s.state == "drift" then
        local names = {}
        for i, d in ipairs(s.drifting) do names[i] = T("drift_" .. d) end
        return T("drift_mark") .. ": " .. table.concat(names, ", ")
    end
    if s.state == "ok" then return T("link_ok") end
    if s.state == "wait" then return T("hs_drift_wait") end
    return T("hs_drift_none")
end

local PARKED_SHOWN = 4
local function parkedWord()
    local names = faults.parkedNames()
    if #names == 0 then return T("hs_none") end
    local shown = {}
    for i = 1, math.min(PARKED_SHOWN, #names) do shown[i] = names[i] end
    local s = table.concat(shown, ", ")
    if #names > PARKED_SHOWN then s = s .. string.format(" +%d", #names - PARKED_SHOWN) end
    return s
end

function M.label(key)
    if key == "debuglog" then return T("hs_debug", onOff(cur.debuglog)) end
    if key == "hints" then return T("hs_hints", onOff(cur.hints)) end
    if key == "ping" then
        return T("hs_ping", cur.ping == 0 and T("hs_off") or T("hs_ms_for", cur.ping, M.LAG_SECONDS))
    end
    if key == "silence" then
        return T("hs_silence", cur.silence == 0 and T("hs_off") or T("hs_seconds", cur.silence))
    end
    if key == "max" then return T("hs_max", cur.max) end
    if key == "skills" then return T("hs_skills", T(cur.skills and "hs_shared" or "hs_separate")) end
    if key == "autosave" then
        return T("hs_autosave", cur.autosave == 0 and T("hs_off") or T("hs_every_min", cur.autosave))
    end
    if key == "savenote" then return T("hs_savenote", onOff(cur.savenote)) end
    if key == "zone" then return T("hs_zone", cur.zone) end
    if key == "autokeep" then return T("hs_autokeep", cur.autokeep) end
    if key == "respawn" then return T("hs_respawn", cur.respawn) end
    if key == "boatsafe" then return T("hs_boatsafe", onOff(cur.boatsafe)) end
    if key == "friendspawn" then return T("hs_friendspawn", onOff(cur.friendspawn)) end
    if key == "solid" then return T("hs_solid", onOff(cur.solid)) end
    if key == "hostboat" then return T("hs_hostboat", onOff(cur.hostboat)) end
    if key == "drift" then return T("hs_drift", driftWord()) end
    if key == "parked" then return T("hs_parked", parkedWord()) end
    if key == "retry" then return T("hs_retry") end
    if key == "ro" then return T("hs_readonly") end
    return key
end

M.KEYS = KEYS
-- The info rows' values alone, for the Multiplayer window (mpwindow.lua).
M.driftWord, M.parkedWord = driftWord, parkedWord

-- For the bug report: one line.
function M.describe()
    return string.format("debug %s, hints %s, ping %s, silence %s, max %d, skills %s, autosave %s, zone %d m, %d autosaves kept, respawn %d m, boat protected at rest %s, respawn at players %s, players collide %s, host runs the boat %s%s",
        cur.debuglog and "on" or "off", cur.hints and "on" or "off",
        cur.ping == 0 and "off" or (cur.ping .. " ms"), cur.silence == 0 and "off" or (cur.silence .. " s"),
        cur.max, cur.skills and "shared" or "own", cur.autosave == 0 and "off" or (cur.autosave .. " min"),
        cur.zone, cur.autokeep, cur.respawn, cur.boatsafe and "on" or "off", cur.friendspawn and "on" or "off", cur.solid and "on" or "off", cur.hostboat and "on" or "off", fromHost and " (from the host)" or "")
end

return M
