-- Drift detection (needle idea 7): do the worlds still agree? And the repair
-- when they do not (M.HEAL, further down): the guest asks, the host sends
-- what its ledger holds, and the guest takes it.
--
-- Each game folds the Lua ledgers that already exist into a cheap digest per
-- domain, "count:xor" of 32-bit FNV-1a hashes, with no game call at all:
--   build     the blueprint keys known here (build.lua: own blueprints and
--             real copies by key, ghosts of others' blueprints), in the
--             placer's or the host's names through props.wire;
--   doors     doors.lua's lastState, path = state;
--   machines  machines.lua's jobOwner, the machine's wire id = slot that runs it;
--   and one domain for each kind of net.lua's shared object store (switch,
--             doorstate, sockst, paint, ...): object = its fields and version.
--             These need no ledger in their module, and net.lua keeps their
--             digest as the entries change (no walk to fold them).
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
-- time). The build ledger lists what is loaded, and that differs with the
-- place a player is at: a blueprint from the save goes by its bare save id,
-- every game has it from the same save, and it is left out. What was placed
-- in the session needs no cutoff.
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

-- Set by M.init: "build", "doors" (when a doors ledger is given; the game
-- compares doors through the store's "doorstate"), "machines", then the
-- store's kinds. The same list in every game of one build, in this order on
-- the wire.
M.DOMAINS = { "build", "doors", "machines" }
local SHORT = setmetatable({ build = "builds", doors = "doors", machines = "machines" }, { __index = function(_, k) return k end })
-- The store's kinds among the domains.
local STATE = {}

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

-- A blueprint has nothing to compare but its key: every entry has this value,
-- so the digest folds "key=1" like every other entry (M.fold) and the repair
-- can send the keys as entries.
local HERE = "1"
-- key -> the hash of its entry: the digest is folded every second, and the
-- entry string would be put together anew for each key each time. Started
-- over when it grows, as the cache above.
local keyHash, keyHashN = {}, 0
local function buildHash(k)
    local h = keyHash[k]
    if h then return h end
    h = fnv(k .. "=" .. HERE)
    if keyHashN >= CACHE_MAX then keyHash, keyHashN = {}, 0 end
    keyHash[k], keyHashN = h, keyHashN + 1
    return h
end

local function compared(key) return key and key ~= "" and not tostring(key):match("^%-?%d+$") end

local seenKeys = {}
local function buildDigest()
    local fabs, ghosts = src.build()
    for k in pairs(seenKeys) do seenKeys[k] = nil end
    for _, f in pairs(fabs or {}) do
        if compared(f.key) then seenKeys[f.key] = true end
    end
    for k in pairs(ghosts or {}) do if compared(k) then seenKeys[k] = true end end
    local n, x = 0, 0
    for k in pairs(seenKeys) do n, x = n + 1, x ~ buildHash(k) end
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

-- The entries a digest folds, key -> value, for the repair: the same walk
-- as the digest's (luatests/test_drift_heal.py folds them and compares).
local ENTRIES = {
    -- No cutoff (see the top).
    build = function()
        local fabs, ghosts = src.build()
        local out = {}
        for _, f in pairs(fabs or {}) do
            if compared(f.key) then out[f.key] = HERE end
        end
        for k in pairs(ghosts or {}) do if compared(k) then out[k] = HERE end end
        return out
    end,
    doors = function(cutoff)
        local state, at = src.doors()
        local out = {}
        for path, st in pairs(state or {}) do
            if not cutoff or (at and (at[path] or -math.huge) >= cutoff) then out[path] = norm(st) end
        end
        return out
    end,
    machines = function(cutoff)
        local owner, keyOf, at = src.machines()
        local me = net.me
        local out = {}
        for path, slot in pairs(owner or {}) do
            if not cutoff or (at and (at[path] or -math.huge) >= cutoff) then
                if slot == "me" then slot = me or "?" end
                out[(keyOf and keyOf[path]) or path] = tostring(slot)
            end
        end
        return out
    end,
}
function M.entries(d, cutoff) return ENTRIES[d] and ENTRIES[d](cutoff) end

-- A kind of net.lua's store as a domain: its digest, its entries, and its
-- repair, which is the store's own rule (net.stateTake): the host's word is
-- handed to the modules as a line from the host when it counts, and this
-- game's is said again when it is the newer one or the host has none.
local stateHeal = {}
local function addState(kind)
    STATE[kind] = true
    DIGEST[kind] = function(cutoff) return fmt(net.stateDigest(kind, cutoff)) end
    ENTRIES[kind] = function(cutoff) return net.stateEntries(kind, cutoff) end
    stateHeal[kind] = {
        take = function(key, text)
            local r = net.stateTake(kind, key, text)
            if r == "newer" then
                net.stateResend(kind, key)
            elseif type(r) == "table" then
                if not src.handle then error("no handler") end
                src.handle(r)
            elseif r == nil then
                error("not an entry")
            end
        end,
        extra = function(key) net.stateResend(kind, key) end,
    }
end

-- Who repairs a domain here, nil for one that is not repaired.
local function healer(d)
    if not M.HEAL.on then return nil end
    if STATE[d] then return stateHeal[d] end
    return M.HEAL.DOMAINS[d] and src.heal and src.heal[d] or nil
end

-- An entry's key and value in a line of entries ("k=v;k=v" in one field).
local function esc(x)
    return (x:gsub("[%%;|=\r\n]", function(c) return string.format("%%%02X", c:byte()) end))
end
local function unesc(x)
    return (x:gsub("%%(%x%x)", function(h) return string.char(tonumber(h, 16)) end))
end
function M.fold(entries)
    local n, x = 0, 0
    for k, v in pairs(entries) do n, x = n + 1, x ~ fnv(k .. "=" .. v) end
    return fmt(n, x)
end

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

-- The repair (analysis 2026-12-14: "the checksums only detect").
--
-- A guest whose domain has drifted (CONFIRM comparisons in a row, both sides
-- at rest) asks the host: "heal|<domain>". The host answers with the entries
-- its digest for that guest folds, "healset|<domain>|<part>|<parts>|k=v;k=v",
-- when its own ledger is at rest (else not at all: the guest asks again).
-- The guest compares them with its own entries, one rule for every domain:
--   an entry the host has, missing or different here: the host's is taken
--     (src.heal[domain].take), as if its line had just come;
--   an entry only this game has: this game's change never reached the host,
--     and is handed to the domain again (src.heal[domain].extra).
-- Then the comparison goes on as before and says "matches host again".
-- A domain may also give ready() (a text when it cannot be repaired right
-- now: nothing is taken, the next ask tries again) and done() (called after
-- the last entry of one repair: build.lua asks for all its keys in one line).
--   EVERY: between two asks for one domain. An answer is applied within a
--     second, and the next comparison that counts comes after QUIET and
--     SEND_EVERY at most (15 s): asked sooner, the result of the repair
--     before would not be known yet.
--   TRIES: asks per drift. What a repair cannot mend (an object that is not
--     loaded here) would be asked for ever; after these the warning stands
--     as it did before the repair, with the entries that differ in the log.
--   PART: characters of entries in one line; more go in several lines.
--     coopnet takes no line above 256 KB (session.LINE_MAX); this is a
--     sixteenth of it, about a hundred doors.
--   DOMAINS: the ledger domains repaired (the store's kinds always are).
--     The builds too: a blueprint cannot be made from its key alone, so
--     build.lua asks the host for the blueprint behind each key it lacks.
--
-- The store's kinds are compared whole, with no cutoff for a guest that came
-- later: once its world has settled, a guest asks for the host's store as it
-- stands ("heal|*", answered per kind with "healset|...|p"), and from then on
-- both have every entry. Asked again every EVERY s until it has come; a kind
-- is not compared before.
M.HEAL = { on = true, EVERY = 30, TRIES = 3, PART = 16000, DOMAINS = { build = true, doors = true, machines = true } }
local healAt, healTries, healParts = {}, {}, {}
local heals = 0
local active    -- defined further down, next to compare
-- Guest: the store's kinds that have come from the host, and when it was last asked.
local primed, primeAt = {}, -math.huge

local function primeAsk(t)
    if not M.HEAL.on or t - primeAt < M.HEAL.EVERY then return end
    for _, d in ipairs(M.DOMAINS) do
        if STATE[d] and not primed[d] then
            primeAt = t
            log.debug("drift: asking the host for its object store")
            net.sendHost("heal", "*")
            return
        end
    end
end

local function healAsk(d, t)
    local H = M.HEAL
    if not healer(d) then return end
    if (healTries[d] or 0) >= H.TRIES or t - (healAt[d] or -math.huge) < H.EVERY then return end
    healAt[d], healTries[d] = t, (healTries[d] or 0) + 1
    healParts[d] = nil
    log("drift: asking the host for its %s (repair %d of %d)", SHORT[d], healTries[d], H.TRIES)
    net.sendHost("heal", d)
end

-- Host: a guest asks for a domain's entries.
-- prime: the store as it stands for a guest that has just come (see below).
local function sendEntries(slot, d, prime)
    -- The store's kinds whole: the guest has them whole too. A ledger from
    -- when the guest came (see the top).
    local ok, entries = pcall(ENTRIES[d], (not STATE[d]) and joinedAt[slot] or nil)
    if not ok then return end
    local parts, cur, len, n = {}, {}, 0, 0
    for k, v in pairs(entries) do
        local e = esc(k) .. "=" .. esc(v)
        if len > 0 and len + #e + 1 > M.HEAL.PART then
            parts[#parts + 1] = table.concat(cur, ";")
            cur, len = {}, 0
        end
        cur[#cur + 1] = e
        len = len + #e + 1
        n = n + 1
    end
    parts[#parts + 1] = table.concat(cur, ";")
    for i, p in ipairs(parts) do net.sendTo(slot, "healset", d, i, #parts, p, prime and "p" or nil) end
    return n
end

function M.healAsked(msg)
    local slot, d = tonumber(msg.from), msg[3]
    if not (isHost() and slot and joinedAt[slot] and M.HEAL.on) then return end
    if d == "*" then
        local n = 0
        for _, kind in ipairs(M.DOMAINS) do
            if STATE[kind] then n = n + (sendEntries(slot, kind, true) or 0) end
        end
        log("drift: sent player %d the object store as it stands (%d entries)", slot, n)
        return
    end
    if not ((STATE[d] or M.HEAL.DOMAINS[d]) and ENTRIES[d]) then return end
    local t = now()
    sample(t)
    -- A ledger is sent at rest only. The store's entries carry their version:
    -- whatever is on its way still counts by the same rule when it comes.
    if not STATE[d] and not quiet(d, t) then
        log.debug("drift: player %d asks for %s while they change here, not answered", slot, SHORT[d])
        return
    end
    local n = sendEntries(slot, d)
    if n then log("drift: sent player %d the %d %s entries for a repair", slot, n, SHORT[d]) end
end

-- Guest: a part of the host's entries; applied when all have come.
function M.healSet(msg)
    if msg.from ~= net.HOST or isHost() then return end
    local d, i, n = msg[3], tonumber(msg[4]), tonumber(msg[5])
    local h = healer(d)
    if not (h and ENTRIES[d] and i and n and i >= 1 and i <= n) then return end
    local p = healParts[d]
    if i == 1 or not p or p.n ~= n then
        p = { n = n, got = 0, host = {} }
        healParts[d] = p
    end
    for e in (msg[6] or ""):gmatch("[^;]+") do
        local k, v = e:match("^([^=]*)=(.*)$")
        if k then p.host[unesc(k)] = unesc(v) end
    end
    p.got = p.got + 1
    if p.got < n then return end
    healParts[d] = nil
    local t = now()
    -- Asked when the names here were final (compare runs only then), but the
    -- answer may find a world that has just been left and loaded anew: on
    -- keys the host's id map will still change, every entry would look wrong.
    if not active(t) then
        log.debug("drift: the host's %s came before this world compares, not taken", SHORT[d])
        return
    end
    local ok, mine = pcall(ENTRIES[d])
    if not ok then return end
    if msg[7] == "p" then
        if not STATE[d] then return end
        -- The store as it stood when this game came: what is not here is in
        -- the save this world was loaded from, so it is only noted, with its
        -- version, and not done again (a level said an hour ago would be set
        -- back). What is here and differs was missed since: taken by the rule.
        local noted, taken = 0, 0
        for k, v in pairs(p.host) do
            if mine[k] == nil then
                if net.statePrime(d, k, v) then noted = noted + 1 end
            elseif mine[k] ~= v then
                if pcall(h.take, k, v) then taken = taken + 1 end
            end
        end
        local again = 0
        for k in pairs(mine) do
            if p.host[k] == nil and pcall(h.extra, k) then again = again + 1 end
        end
        primed[d] = true
        changedAt[d] = t
        if noted + taken + again > 0 then
            log("drift: %s from the host's store: %d noted, %d taken, %d only here and said again", SHORT[d], noted, taken, again)
        end
        return
    end
    -- Changing here right now: the next ask takes it up.
    if last[d] ~= nil and last[d] ~= M.fold(mine) then changedAt[d] = t end
    if not STATE[d] and not quiet(d, t) then
        log.debug("drift: the host's %s came while they change here, left for the next round", SHORT[d])
        healTries[d] = math.max((healTries[d] or 1) - 1, 0)
        return
    end
    -- The try counts: a domain that is never ready is not asked for ever.
    if h.ready then
        local okR, why = pcall(h.ready)
        if not okR or why then
            log("drift: %s cannot be repaired now (%s), left for the next round", SHORT[d], tostring(why))
            return
        end
    end
    local taken, again, failed = 0, 0, 0
    for k, v in pairs(p.host) do
        if mine[k] ~= v then
            local okT, err = pcall(h.take, k, v)
            if okT then taken = taken + 1 else failed = failed + 1 log.error("drift: %s entry %s=%s not taken: %s", SHORT[d], k, v, tostring(err)) end
            log.debug("drift: %s %s is %s at the host, %s here", SHORT[d], k, v, tostring(mine[k]))
        end
    end
    for k, v in pairs(mine) do
        if p.host[k] == nil then
            local okE, err = pcall(h.extra, k, v)
            if okE then again = again + 1 else failed = failed + 1 log.error("drift: %s entry %s=%s not handed on: %s", SHORT[d], k, v, tostring(err)) end
            log.debug("drift: %s %s=%s is only here", SHORT[d], k, v)
        end
    end
    if h.done then
        local okD, err = pcall(h.done)
        if not okD then log.error("drift: %s repair not finished: %s", SHORT[d], tostring(err)) end
    end
    heals = heals + 1
    changedAt[d] = t
    log("drift: %s repaired from the host: %d taken, %d only here and handed on again, %d failed", SHORT[d], taken, again, failed)
    pcall(require("bugreport").note, string.format("%s repaired from the host (%d taken, %d only here)", SHORT[d], taken, again))
end

-- sources: { build = fn -> fabs, ghosts; doors = fn -> lastState, stateAt;
-- machines = fn -> jobOwner, jobKey, jobAt; idsReady = fn -> bool;
-- heal = { <domain> = { take = fn(key, value), extra = fn(key, value),
-- ready = fn -> nil or why not, done = fn } } }.
-- handle = fn(fields): a line from the host handed to the modules (the
-- store's repair). The store's kinds come from the net module.
function M.init(netModule, logFn, sources)
    net, log, src = netModule, log.of(logFn), sources
    local d = { "build" }
    if src.doors then d[#d + 1] = "doors" end
    d[#d + 1] = "machines"
    if net.stateDigest then
        for _, kind in ipairs(net.STATE_KINDS or {}) do
            d[#d + 1] = kind
            addState(kind)
        end
    end
    M.DOMAINS = d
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

local sums = {}
local function sendAll(t)
    local n = #M.DOMAINS
    for slot, at in pairs(joinedAt) do
        for i, d in ipairs(M.DOMAINS) do
            local v = "-"
            if quiet(d, t) then
                if d == "build" then
                    v = last.build or "-"
                else
                    local ok, x = pcall(DIGEST[d], (not STATE[d]) and at or nil)
                    if ok then v = x end
                end
            end
            sums[i] = v
        end
        net.sendTo(slot, "sum", table.unpack(sums, 1, n))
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

function active(t)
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
    -- The store's kinds are compared once the host's store has come (M.HEAL).
    if STATE[d] and not primed[d] then return end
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
        healTries[d], healAt[d] = nil, nil
        return
    end
    mismatches = mismatches + 1
    e.streak = e.streak + 1
    if e.drifting then healAsk(d, t) return end
    log.debug("drift: %s differs from host (host %s, here %s), %d in a row", SHORT[d], theirs, mine, e.streak)
    if e.streak >= M.CONFIRM then
        e.drifting, e.since = true, t
        episodes = episodes + 1
        log.warn("drift: %s has drifted apart from host (%d comparisons in a row)", SHORT[d], e.streak)
        pcall(require("bugreport").note, SHORT[d] .. " has drifted apart from the host")
        healAsk(d, t)
    end
end

-- Guest: the host's digests.
function M.apply(msg)
    if msg.from ~= net.HOST or isHost() then return end
    local t = now()
    heardAt = t
    if not active(t) then return end
    primeAsk(t)
    for i, d in ipairs(M.DOMAINS) do compare(d, msg[2 + i], t) end
end

-- A new world: the ledgers start over, and so does the comparison.
function M.worldLeft()
    last, changedAt, dom = {}, {}, {}
    sampledAt, sentAt, armedAt, heardAt = -100, -100, nil, -100
    healAt, healTries, healParts = {}, {}, {}
    primed, primeAt = {}, -math.huge
end

-- The session is over.
function M.reset()
    M.worldLeft()
    joinedAt, savedAt = {}, {}
    checks, mismatches, episodes, heals = 0, 0, 0, 0
    cache, cacheN = {}, 0
    keyHash, keyHashN = {}, 0
end

-- The domains drifting now, in DOMAINS order.
local function drifting()
    local out = {}
    for _, d in ipairs(M.DOMAINS) do
        if dom[d] and dom[d].drifting then out[#out + 1] = d end
    end
    return out
end

-- The drifting domains the player is told about: those no repair is under
-- way for (not repaired at all, or every try used up). A drift that is being
-- mended is gone within half a minute, and a hint for it would only alarm.
local function stuck()
    local out = {}
    for _, d in ipairs(drifting()) do
        if not healer(d) or (healTries[d] or 0) >= M.HEAL.TRIES then out[#out + 1] = d end
    end
    return out
end

-- For the overview, the settings and the report:
-- { state = "host" | "wait" | "ok" | "drift" | "none", drifting = {domains},
--   stuck = {the drifting domains shown to the player},
--   checks, mismatches, episodes, guests (host) }.
-- "none": no digest heard for STALE s (the host is not sending, or this is
-- not a session); "wait": the world is too fresh or the id map not in yet.
function M.status()
    local t = now()
    local s = { drifting = drifting(), stuck = stuck(), checks = checks, mismatches = mismatches, episodes = episodes }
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
    local d = stuck()
    if #d == 0 then return nil end
    local names = {}
    local said = {}
    for _, k in ipairs(d) do
        -- The store's kinds are not named one by one: doors, or "switches and devices".
        local key = (k == "doorstate" and "drift_doors") or (STATE[k] and "drift_states") or ("drift_" .. k)
        if not said[key] then
            said[key] = true
            names[#names + 1] = T(key)
        end
    end
    return table.concat(names, ", ")
end

-- For the bug report (reportstate.lua): one Swedish line.
function M.describe()
    local s = M.status()
    if s.state == "host" then
        local here = {}
        for i, d in ipairs(M.DOMAINS) do here[i] = SHORT[d] .. " " .. tostring(last[d]) end
        return string.format("host, sending totals to %d guests every %d s; here %s", s.guests, M.SEND_EVERY, table.concat(here, ", "))
    end
    local parts = {}
    for _, d in ipairs(M.DOMAINS) do
        local e = dom[d]
        if e and e.host then
            parts[#parts + 1] = string.format("%s %s (host %s, here %s, %d in a row)", SHORT[d],
                e.drifting and "DRIFTED" or (e.streak > 0 and "differs" or "ok"), e.host, e.here, e.streak)
        end
    end
    local head = string.format("%s, %d comparisons, %d deviations, %d times drifted, %d repairs", s.state, s.checks, s.mismatches, s.episodes, heals)
    if #parts == 0 then return head end
    return head .. "; " .. table.concat(parts, "; ")
end

return M
