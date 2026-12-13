-- Drift detection (needle idea 7): do the worlds still agree? Detection only,
-- nothing is repaired here. A repair would have to add what is missing for
-- one domain at a time and never delete; that is for later, once a report
-- shows which domain really drifts.
--
-- Each game folds the Lua ledgers that already exist into a cheap digest per
-- domain, "count:xor" of 32-bit FNV-1a hashes, with no game call at all:
--   build     the blueprint keys known here (build.lua: own blueprints and
--             real copies by key, ghosts of others' blueprints), in the
--             placer's or the host's names through props.wire;
--   doors     doors.lua's lastState, path = state;
--   machines  machines.lua's jobOwner, the machine's wire id = slot that runs it.
-- XOR makes the order of a Lua table walk irrelevant; the count catches the
-- one case XOR cannot (a key twice cancels out).
--
-- The host sends its digests to each guest every SEND_EVERY s
-- ("sum|<build>|<doors>|<machines>", per guest because of the cutoff below)
-- and the guest compares them with its own. A domain is not compared while it
-- is moving: the host writes "-" for a domain its own ledger changed in the
-- last QUIET s, and a guest skips a domain its ledger changed in that time
-- (its own changes, and others' still on their way). Only CONFIRM mismatches
-- in a row count as drift: a change of a third player can be on the wire to
-- one of the two for a moment.
--
-- doors' and machines' ledgers only know what changed since the world loaded
-- (the save carries the rest). A guest that joined later has no entry for a
-- door the host opened before it came, though the door stands the same in
-- both worlds. So the host leaves out, for each guest, the entries it last
-- changed before that guest joined (doors.ledger/machines.ledger keep the
-- time). The build ledger lists everything that is there, the save included,
-- and needs no cutoff.
local M = {}
local T = require("text")
local MAX_PLAYERS = require("maxplayers")
local log = require("log")

M.SEND_EVERY = 10
M.SAMPLE_EVERY = 1
M.QUIET = 5
M.CONFIRM = 3
-- A guest starts comparing this long after its world settled (main.lua calls
-- tick only then): the messages kept during the load are still being handled.
M.ARM_DELAY = 10
-- No digest from the host for this long: nothing is being compared.
M.STALE = 35
-- The pause menu's hint when the worlds drift apart (pausemenu.lua). On by
-- default; a host setting (hostset.lua sets it, on a guest from the host's hset).
M.hints = true

M.DOMAINS = { "build", "doors", "machines" }
local SHORT = { build = "builds", doors = "doors", machines = "machines" }

local net, src
local function noop() end

-- Hashes of the entry strings: a ledger is folded every second and mostly
-- holds the same entries, so each string is hashed once. Started over when
-- it grows (a long session, many doors opened and closed).
local cache, cacheN = {}, 0
local CACHE_MAX = 4096

local function fnv(s)
    local h = cache[s]
    if h then return h end
    h = 0x811c9dc5
    for i = 1, #s do
        h = ((h ~ s:byte(i)) * 0x01000193) & 0xffffffff
    end
    if cacheN >= CACHE_MAX then cache, cacheN = {}, 0 end
    cache[s], cacheN = h, cacheN + 1
    return h
end
M.fnv = fnv

local function fmt(n, x) return string.format("%d:%08x", n, x) end

-- A door's state as the hook saw it (tostring of a number) or as it came on
-- the wire (text): "1" either way.
local function norm(v)
    local n = tonumber(v)
    if n and n == math.floor(n) then return string.format("%d", n) end
    return tostring(v)
end

local seenKeys = {}
local function buildDigest()
    local fabs, ghosts = src.build()
    for k in pairs(seenKeys) do seenKeys[k] = nil end
    for _, f in pairs(fabs or {}) do
        if f.key and f.key ~= "" then seenKeys[f.key] = true end
    end
    for k in pairs(ghosts or {}) do seenKeys[k] = true end
    local n, x = 0, 0
    for k in pairs(seenKeys) do n, x = n + 1, x ~ fnv(k) end
    return fmt(n, x)
end

-- cutoff: leave out what was last changed before it (os.clock), nil for all.
local function doorsDigest(cutoff)
    local state, at = src.doors()
    local n, x = 0, 0
    for path, st in pairs(state or {}) do
        if not cutoff or (at and (at[path] or -math.huge) >= cutoff) then
            n, x = n + 1, x ~ fnv(path .. "=" .. norm(st))
        end
    end
    return fmt(n, x)
end

local function machinesDigest(cutoff)
    local owner, keyOf, at = src.machines()
    local me = net.me
    local n, x = 0, 0
    for path, slot in pairs(owner or {}) do
        if not cutoff or (at and (at[path] or -math.huge) >= cutoff) then
            -- machines.lua's mark for an own claim before the slot was known.
            if slot == "me" then slot = me or "?" end
            n, x = n + 1, x ~ fnv(((keyOf and keyOf[path]) or path) .. "=" .. tostring(slot))
        end
    end
    return fmt(n, x)
end

local DIGEST = { build = buildDigest, doors = doorsDigest, machines = machinesDigest }

-- This game's digests (all entries), and when each last changed.
local last, changedAt = {}, {}
local sampledAt, sentAt = -100, -100
-- Host: slot -> os.clock() when the guest came.
local joinedAt = {}
-- Guest: per domain { streak, drifting, host, here }; and the totals.
local dom = {}
local armedAt
local heardAt = -100
local checks, mismatches, episodes = 0, 0, 0

local function now() return os.clock() end

local function isHost() return net.isHost() end

-- Folds every ledger and notes which changed. Cheap: a table walk per
-- ledger with the hashes cached.
local function sample(t)
    for _, d in ipairs(M.DOMAINS) do
        local ok, v = pcall(DIGEST[d])
        if ok then
            if last[d] ~= nil and last[d] ~= v then changedAt[d] = t end
            last[d] = v
        end
    end
end

local function quiet(d, t)
    return t - (changedAt[d] or -math.huge) >= M.QUIET
end

-- sources: { build = fn -> fabs, ghosts; doors = fn -> lastState, stateAt;
-- machines = fn -> jobOwner, jobKey, jobAt; idsReady = fn -> bool }.
function M.init(netModule, logFn, sources)
    net, log, src = netModule, log.of(logFn), sources
end

-- Host: a player joined (lobby.onPlayer); the first time counts. On a first
-- join the guest keeps every line from then on (inbox.lua's early buffer) and
-- replays it after the load, so the moment it came is the right cutoff.
function M.saw(slot)
    slot = tonumber(slot)
    if slot and slot >= 2 and slot <= MAX_PLAYERS and not joinedAt[slot] then joinedAt[slot] = now() end
end

-- Host: when this guest's save was asked for (lobby.lua, with props.noteSave).
local savedAt = {}
function M.savedFor(slot)
    slot = tonumber(slot)
    if slot and slot >= 2 and slot <= MAX_PLAYERS then savedAt[slot] = now() end
end

-- A hello this long after the guest's last save is a new join round, not a
-- late copy of the hellos that led to that save (lobby repeats them every 3 s).
M.REJOIN_AFTER = 15

-- Host: a hello from a guest it already knows. After a host world change the
-- guest comes back through the title screen (rejoinFromTitle) with no leave
-- and no new peer, so saw() keeps the first cutoff; but on its way out the
-- guest dropped its old world's ledgers and its early buffer, so what changed
-- before now is in the save it is about to get and not in its ledger. The
-- cutoff starts over here, once per round: only when a save was made for it
-- before (a first join has none yet and keeps the moment it came).
function M.hello(slot)
    slot = tonumber(slot)
    local at = slot and savedAt[slot]
    if not at or now() - at < M.REJOIN_AFTER then return end
    savedAt[slot] = nil
    joinedAt[slot] = now()
    local say = log or noop
    say("drift: player %d reconnecting, comparison restarts from here", slot)
end

-- A player left: a new one in the slot starts with a new cutoff.
function M.forget(slot)
    slot = tonumber(slot)
    if slot then joinedAt[slot], savedAt[slot] = nil, nil end
end

local function sendAll(t)
    local b = quiet("build", t) and last.build or "-"
    local dq, mq = quiet("doors", t), quiet("machines", t)
    for slot, at in pairs(joinedAt) do
        local okD, d = true, "-"
        if dq then okD, d = pcall(doorsDigest, at) end
        local okM, m = true, "-"
        if mq then okM, m = pcall(machinesDigest, at) end
        net.sendTo(slot, "sum", b or "-", okD and d or "-", okM and m or "-")
    end
end

-- Every tick in a settled world, host and guest.
function M.tick()
    local t = now()
    armedAt = armedAt or t
    if t - sampledAt >= M.SAMPLE_EVERY or t < sampledAt then
        sampledAt = t
        sample(t)
    end
    if not isHost() then return end
    if t - sentAt >= M.SEND_EVERY or t < sentAt then
        sentAt = t
        sendAll(t)
    end
end

local function active(t)
    if not armedAt or t - armedAt < M.ARM_DELAY then return false end
    local ok, ready = pcall(src.idsReady or function() return true end)
    return ok and ready == true
end

local function compare(d, theirs, t)
    local e = dom[d]
    if not e then
        e = { streak = 0, drifting = false }
        dom[d] = e
    end
    -- The host's ledger was moving: no word on this domain this round. The
    -- streak stays where it was, so a drift that a busy host keeps hiding
    -- still shows once it is calm.
    if not theirs or theirs == "-" then return end
    local ok, mine = pcall(DIGEST[d])
    if not ok then return end
    -- Changed since the last sample: as if it changed now.
    if last[d] ~= nil and last[d] ~= mine then changedAt[d] = t end
    last[d] = mine
    if not quiet(d, t) then return end
    checks = checks + 1
    e.host, e.here = theirs, mine
    if theirs == mine then
        if e.drifting then
            log("drift: %s matches host again (%s)", SHORT[d], mine)
            pcall(require("bugreport").note, SHORT[d] .. " agrees with the host again")
        end
        e.streak, e.drifting = 0, false
        return
    end
    mismatches = mismatches + 1
    e.streak = e.streak + 1
    if e.drifting then return end
    log.debug("drift: %s differs from host (host %s, here %s), %d in a row", SHORT[d], theirs, mine, e.streak)
    if e.streak >= M.CONFIRM then
        e.drifting, e.since = true, t
        episodes = episodes + 1
        log.warn("drift: %s has drifted apart from host (%d comparisons in a row)", SHORT[d], e.streak)
        pcall(require("bugreport").note, SHORT[d] .. " has drifted apart from the host")
    end
end

-- Guest: the host's digests.
function M.apply(msg)
    if msg.from ~= net.HOST or isHost() then return end
    local t = now()
    heardAt = t
    if not active(t) then return end
    for i, d in ipairs(M.DOMAINS) do compare(d, msg[2 + i], t) end
end

-- A new world: the ledgers start over, and so does the comparison.
function M.worldLeft()
    last, changedAt, dom = {}, {}, {}
    sampledAt, sentAt, armedAt, heardAt = -100, -100, nil, -100
end

-- The session is over.
function M.reset()
    M.worldLeft()
    joinedAt, savedAt = {}, {}
    checks, mismatches, episodes = 0, 0, 0
    cache, cacheN = {}, 0
end

-- The domains drifting now, in DOMAINS order.
local function drifting()
    local out = {}
    for _, d in ipairs(M.DOMAINS) do
        if dom[d] and dom[d].drifting then out[#out + 1] = d end
    end
    return out
end

-- For the overview, the settings and the report:
-- { state = "host" | "wait" | "ok" | "drift" | "none", drifting = {domains},
--   checks, mismatches, episodes, guests (host) }.
-- "none": no digest heard for STALE s (the host is not sending, or this is
-- not a session); "wait": the world is too fresh or the id map not in yet.
function M.status()
    local t = now()
    local s = { drifting = drifting(), checks = checks, mismatches = mismatches, episodes = episodes }
    if net and isHost() then
        local n = 0
        for _ in pairs(joinedAt) do n = n + 1 end
        s.state, s.guests = "host", n
    elseif #s.drifting > 0 then
        s.state = "drift"
    elseif t - heardAt > M.STALE then
        s.state = "none"
    elseif not active(t) then
        s.state = "wait"
    else
        s.state = "ok"
    end
    return s
end

-- The localized names of the drifting domains ("doors, machines") when the
-- player is to be told (M.hints), else nil.
function M.hint()
    if not M.hints then return nil end
    local d = drifting()
    if #d == 0 then return nil end
    local names = {}
    for i, k in ipairs(d) do names[i] = T("drift_" .. k) end
    return table.concat(names, ", ")
end

-- For the bug report (reportstate.lua): one Swedish line.
function M.describe()
    local s = M.status()
    if s.state == "host" then
        return string.format("host, sending totals to %d guests every %d s; here %s", s.guests, M.SEND_EVERY,
            table.concat({ "builds " .. tostring(last.build), "doors " .. tostring(last.doors),
                "machines " .. tostring(last.machines) }, ", "))
    end
    local parts = {}
    for _, d in ipairs(M.DOMAINS) do
        local e = dom[d]
        if e and e.host then
            parts[#parts + 1] = string.format("%s %s (host %s, here %s, %d in a row)", SHORT[d],
                e.drifting and "DRIFTED" or (e.streak > 0 and "differs" or "ok"), e.host, e.here, e.streak)
        end
    end
    local head = string.format("%s, %d comparisons, %d deviations, %d times drifted", s.state, s.checks, s.mismatches, s.episodes)
    if #parts == 0 then return head end
    return head .. "; " .. table.concat(parts, "; ")
end

return M
