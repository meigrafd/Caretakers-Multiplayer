-- Round trip per player (needle idea 3). The host pings every 0.5 s (main.lua)
-- and each guest answers; the host keeps a smoothed value per guest slot and
-- sends the whole table to everyone every SEND_EVERY s ("pings|<seq>|2=45,3=120",
-- followed by overview.lua's link states and times in the session).
-- Before this the host averaged all guests' answers together: with seven
-- guests that number said nothing about who lags, and a guest's bug report
-- had no round trip at all. Now the player list shows each player's value and
-- every report carries all of them.
--
-- A guest's value is its round trip to the host, which is also its path to
-- every other guest (star topology); the host has none of its own.
local M = {}
local T = require("text")
local MAX_PLAYERS = require("maxplayers")

-- Weight of a new answer: smooth enough that one late frame does not jump the
-- list, quick enough that a link going bad shows within a few seconds.
M.ALPHA = 0.3
-- An answer this late is no measure of the link: a world load or a stall of
-- either game held it (and realTime starts over with each world, which makes
-- an old stamp look seconds old). Dropped, not averaged in.
M.OUTLIER_MS = 5000
M.SEND_EVERY = 2
M.LOG_EVERY = 10
-- A value not refreshed for this long is not shown: the guest stopped
-- answering (loading a world) or the host stopped sending (left the world).
M.STALE = 10
-- From here the list marks the player as lagging.
M.WARN_MS = 250

local log = require("log")
local net
-- The per-guest line is debug output (log.lua).
-- Host: slot -> { ms (smoothed), max, n (answers since the last log), at }
local est = {}
-- Guest: slot -> ms from the host's last table, and when it came.
local heard, heardAt = {}, -100
local sentAt, loggedAt = -100, nil

function M.init(netModule, logFn)
    net, log = netModule, log.of(logFn)
end

-- Host: a guest's answer, rtt in ms.
function M.pong(slot, ms)
    slot = slot and tonumber(slot)
    if not slot or slot < 2 or slot > MAX_PLAYERS or type(ms) ~= "number" or ms ~= ms then return end
    if ms < 0 or ms > M.OUTLIER_MS then return end
    local e = est[slot]
    if not e then
        e = { ms = ms, max = ms, n = 0 }
        est[slot] = e
    else
        e.ms = e.ms + M.ALPHA * (ms - e.ms)
        if ms > e.max then e.max = ms end
    end
    -- The raw value too: overview.lua must tell a healthy answer from a late
    -- one that waited in a backlog, and the smoothed value hides that.
    e.n, e.at, e.last = e.n + 1, os.clock(), ms
end

local function fresh(at) return at ~= nil and os.clock() - at <= M.STALE end

-- The round trip of the player in slot as whole ms, or nil when not known.
function M.of(slot)
    slot = slot and tonumber(slot)
    if not slot then return nil end
    local e = est[slot]
    if e and fresh(e.at) then return math.floor(e.ms + 0.5) end
    if heard[slot] and fresh(heardAt) then return heard[slot] end
    return nil
end

-- The known values in slot order: { {slot, ms}, ... }.
local function known()
    local out = {}
    for slot = 2, MAX_PLAYERS do
        local ms = M.of(slot)
        if ms then out[#out + 1] = { slot, ms } end
    end
    return out
end

-- The host's table as it goes on the wire: "2=45,3=120", "-" when empty (a
-- field must not be empty, and the guests must hear that the table emptied).
function M.line()
    local parts = {}
    for _, k in ipairs(known()) do parts[#parts + 1] = k[1] .. "=" .. k[2] end
    return #parts > 0 and table.concat(parts, ",") or "-"
end

-- Host: when the guest in slot last answered (os.clock) and that answer's raw
-- round trip in ms, nil when never. overview.lua takes a quick answer after a
-- linklost as the link being back.
function M.answeredAt(slot)
    local e = est[tonumber(slot) or -1]
    if not e then return nil end
    return e.at, e.last
end

-- Set by main.lua: overview.wire, the host's link states and times in the
-- session, which ride along in the same line (two more fields after the table).
M.extra = nil

-- Host, every tick in the world: the table out every SEND_EVERY s and a log
-- line per LOG_EVERY s with each guest's value.
function M.hostTick()
    local now = os.clock()
    if now - sentAt >= M.SEND_EVERY or now < sentAt then
        sentAt = now
        local states, ages = "-", "-"
        if M.extra then
            local ok, s, a = pcall(M.extra)
            if ok then states, ages = s or "-", a or "-" end
        end
        -- The last field: net.lua's state number, for a guest just come in.
        net.send("pings", M.line(), states, ages, net.stateTop())
    end
    loggedAt = loggedAt or now
    if now - loggedAt < M.LOG_EVERY and now >= loggedAt then return end
    loggedAt = now
    -- The counters start over either way; the line is built only for debug.
    local parts = log.debugOn and {} or nil
    for slot = 2, MAX_PLAYERS do
        local e = est[slot]
        if e and e.n > 0 then
            if parts then parts[#parts + 1] = string.format("%d: %.0f ms (max %.0f, %d replies)", slot, e.ms, e.max, e.n) end
            e.n, e.max = 0, e.ms
        end
    end
    if parts and #parts > 0 then log.debug("echo: %s", table.concat(parts, ", ")) end
end

-- Guest: the host's table. It replaces the last one whole, so a player who
-- left goes from the list with the next table.
function M.apply(msg)
    if msg.from ~= net.HOST or net.isHost() then return end
    net.heardTop(tonumber(msg[6]))
    local t = {}
    for slot, ms in (msg[3] or ""):gmatch("(%d+)=(%d+)") do
        slot, ms = tonumber(slot), tonumber(ms)
        if slot >= 2 and slot <= MAX_PLAYERS and ms <= M.OUTLIER_MS then t[slot] = ms end
    end
    heard, heardAt = t, os.clock()
end

-- A player left (or another took the slot): its value goes with it.
function M.forget(slot)
    slot = slot and tonumber(slot)
    if not slot then return end
    est[slot], heard[slot] = nil, nil
end

-- The session is over.
function M.reset()
    est, heard, heardAt, sentAt, loggedAt = {}, {}, -100, -100, nil
end

-- A row of the player list with the player's round trip added, when known.
function M.label(row, slot)
    local ms = M.of(slot)
    if not ms then return row end
    return T(ms >= M.WARN_MS and "player_lag" or "player_ping", row, ms)
end

-- For the bug report header: "2:45,3:120ms", nil with nothing known.
function M.describe()
    local parts = {}
    for _, k in ipairs(known()) do parts[#parts + 1] = k[1] .. ":" .. k[2] end
    return #parts > 0 and (table.concat(parts, ",") .. "ms") or nil
end

return M
