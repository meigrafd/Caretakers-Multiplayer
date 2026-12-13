-- Zones: who runs the creatures for whom (user 2026-12-08).
--
-- Creatures (npc.lua), swarms and egg sacks (swarms.lua) and floating loot
-- (ocean.lua) are made in one game and copied to the others; the other games
-- stop their own. That one game was always the host's, and the host's game
-- has nothing loaded far from the host: a guest who sailed off met no
-- creature at all, and a broken egg sack let out no swarm.
--
-- Now the players are split into zones and each zone has a leader that runs
-- them for everyone in it, as the host did for all:
--   - the host leads its own zone: every player within RANGE of the host;
--   - players farther off form zones of their own: one within RANGE of a
--     zone's leader is in that zone; one near no leader leads a new zone,
--     and the others near it join it, so everyone there sees the same
--     creatures.
-- RANGE is the host's setting "zone" (hostset.lua), in metres. Joining needs
-- JOIN * RANGE and leaving more than RANGE, so a player at the edge does not
-- go back and forth; a zone leader that comes within JOIN * RANGE of the host
-- or of another leader (the lower slot stays) gives its zone up. A leader
-- stays leader while it leads: the slots do not decide anew every second.
--
-- The host decides (it sees every player's puppet) and sends the zones as
-- "zone" when they change and every RESEND s; a guest without that line
-- follows the host, as before. Every game tells its modules when it leads
-- or follows another (onRole), and a leader when a player joins its zone
-- (onJoin: it gets what the others there already have).
local M = { JOIN = 2 / 3, EVERY = 1, RESEND = 3, DEFAULT_M = 300 }

local log = require("log")
local localPC, roleFn, peers, net, rangeFn
local S = { map = {}, last = -100, sent = -100, line = nil, applied = nil, mates = {} }
local listeners = { role = {}, join = {} }

function M.init(logFn, localPCFn, roleFunction, peersModule, netModule, rangeFunction)
    log, localPC, roleFn, peers, net, rangeFn = log.of(logFn), localPCFn, roleFunction, peersModule, netModule, rangeFunction
end

-- Added once (main.lua at load), kept over sessions.
function M.onRole(fn) listeners.role[#listeners.role + 1] = fn end
function M.onJoin(fn) listeners.join[#listeners.join + 1] = fn end

local function hostSlot() return net.HOST or 1 end
local function mySlot()
    if roleFn() == "host" then return hostSlot() end
    return net.me
end

function M.leaderOf(slot)
    slot = tonumber(slot)
    if not slot or slot == hostSlot() then return hostSlot() end
    return S.map[slot] or hostSlot()
end
function M.leader()
    local me = mySlot()
    if not me then return hostSlot() end
    return M.leaderOf(me)
end
function M.isLeader() return mySlot() ~= nil and M.leader() == mySlot() end
-- Is the player in slot in this game's zone (this game itself included)?
function M.mate(slot) return M.leaderOf(slot) == M.leader() end

local function range()
    local m = rangeFn and rangeFn() or M.DEFAULT_M
    return (tonumber(m) or M.DEFAULT_M) * 100
end

local function dist(a, b)
    return math.sqrt((a.X - b.X) ^ 2 + (a.Y - b.Y) ^ 2 + (a.Z - b.Z) ^ 2)
end

-- pos: slot -> place (players seen now); prev: slot -> leader (last zones);
-- r: RANGE in cm. Returns slot -> leader for every slot in pos or prev.
function M.compute(pos, prev, r, host)
    local join = r * M.JOIN
    local out, leaders, isLeader = { [host] = host }, { host }, { [host] = true }
    local slots = {}
    for s in pairs(pos) do slots[#slots + 1] = s end
    for s in pairs(prev) do if not pos[s] then slots[#slots + 1] = s end end
    table.sort(slots)
    local function near(a, b, limit)
        return pos[a] and pos[b] and dist(pos[a], pos[b]) <= limit
    end
    -- The leaders of last time stay, unless near the host or a lower leader.
    for _, s in ipairs(slots) do
        if s ~= host and prev[s] == s then
            local merge = false
            for _, l in ipairs(leaders) do
                if near(s, l, join) then merge = true break end
            end
            if not merge then
                leaders[#leaders + 1], isLeader[s], out[s] = s, true, s
            end
        end
    end
    for _, s in ipairs(slots) do
        if not out[s] then
            local pick
            if not pos[s] then
                -- Not seen now (loading): where it was, if that zone is still there.
                pick = (prev[s] and isLeader[prev[s]]) and prev[s] or host
            elseif near(s, host, join) then
                pick = host
            elseif prev[s] and isLeader[prev[s]] and (near(s, prev[s], r) or not pos[prev[s]]) then
                pick = prev[s]
            else
                local best
                for _, l in ipairs(leaders) do
                    if near(s, l, r) and (not best or dist(pos[s], pos[l]) < dist(pos[s], pos[best])) then best = l end
                end
                pick = best
            end
            if not pick then
                pick = s
                leaders[#leaders + 1], isLeader[s] = s, true
            end
            out[s] = pick
        end
    end
    return out
end

local function encode(map)
    local parts = {}
    for s, l in pairs(map) do
        if s ~= hostSlot() then parts[#parts + 1] = string.format("%d:%d", s, l) end
    end
    table.sort(parts)
    return table.concat(parts, ",")
end

local function describe(map)
    local zones = {}
    for s, l in pairs(map) do
        if l ~= hostSlot() then
            zones[l] = zones[l] or {}
            zones[l][#zones[l] + 1] = s
        end
    end
    local parts = {}
    for l, members in pairs(zones) do
        table.sort(members)
        parts[#parts + 1] = string.format("%d: %s", l, table.concat(members, "+"))
    end
    table.sort(parts)
    return #parts > 0 and table.concat(parts, "; ") or "-"
end

-- Host: the zones from the players' places now.
local function hostDecide(now)
    local pos = {}
    local me = localPC().Pawn
    if not (me and me:IsValid()) then return end
    pos[hostSlot()] = me:K2_GetActorLocation()
    peers.each(function(slot, actor)
        pcall(function() pos[tonumber(slot)] = actor:K2_GetActorLocation() end)
    end)
    -- Players that left are not kept.
    local prev = {}
    for s, l in pairs(S.map) do
        if peers.find and peers.find(s) then prev[s] = l elseif not peers.find then prev[s] = l end
    end
    local map = M.compute(pos, prev, range(), hostSlot())
    map[hostSlot()] = nil
    local line = encode(map)
    if line ~= S.line then
        S.map, S.line = map, line
        log("zones (leader: players): %s", describe(map))
        net.send("zone", line)
        S.sent = now
    elseif now - S.sent >= M.RESEND then
        net.send("zone", line)
        S.sent = now
    end
end

-- Every game: its modules hear when this game's part changes.
local function applyRole()
    local leader, me = M.leader(), mySlot()
    local key = string.format("%s:%d", tostring(leader == me), leader)
    if key ~= S.applied then
        S.applied = key
        for _, fn in ipairs(listeners.role) do
            local ok, err = pcall(fn, leader == me, leader)
            if not ok then log.error("zone role error: %s", tostring(err)) end
        end
    end
    if leader ~= me then S.mates = {} return end
    local mates = {}
    for s in pairs(S.map) do
        if S.map[s] == me and s ~= me then
            mates[s] = true
            if not S.mates[s] then
                for _, fn in ipairs(listeners.join) do pcall(fn, s) end
            end
        end
    end
    S.mates = mates
end

function M.tick(now)
    if roleFn() == "host" then
        if now - S.last >= M.EVERY then
            S.last = now
            local ok, err = pcall(hostDecide, now)
            if not ok then log.error("zone error: %s", tostring(err)) end
        end
    end
    applyRole()
end

-- Guest: the host's zones.
function M.handle(msg)
    if msg[1] ~= "zone" then return false end
    if roleFn() == "host" or msg.from ~= hostSlot() then return true end
    local map = {}
    for s, l in (msg[3] or ""):gmatch("(%d+):(%d+)") do map[tonumber(s)] = tonumber(l) end
    local line = msg[3] or ""
    if line ~= S.line then
        S.line = line
        log("zones from the host (leader: players): %s", describe(map))
    end
    S.map = map
    return true
end

-- Which game decides about a place in the world: the leader of the zone of
-- the player nearest to it. The host's game also loads the world around a far
-- zone's leader (peers.lua, so the boat there is saved where it lies), and
-- there it acted as the host of everything: it moved the guest's boat, sent
-- the loose things and machine outputs it loaded there as new drops, and the
-- crates welded on the guest's boat fell into the water (user 2026-12-08).
-- Without zones (no line from the host yet) this is the host, as before.
-- The places are read at most every AUTH_EVERY s.
M.AUTH_EVERY = 0.5
local auth = { at = -100, pos = {} }
local function places()
    local t = os.clock()
    if t - auth.at < M.AUTH_EVERY then return auth.pos end
    auth.at = t
    local pos = {}
    pcall(function()
        local me = localPC().Pawn
        local slot = mySlot()
        if slot and me and me:IsValid() then pos[slot] = me:K2_GetActorLocation() end
    end)
    pcall(function()
        peers.each(function(slot, actor)
            pcall(function() pos[tonumber(slot)] = actor:K2_GetActorLocation() end)
        end)
    end)
    auth.pos = pos
    return pos
end
function M.authorityAt(l)
    if not (l and next(S.map)) then return hostSlot() end
    local best, bestD
    for slot, p in pairs(places()) do
        local d = (p.X - l.X) ^ 2 + (p.Y - l.Y) ^ 2
        if not bestD or d < bestD then best, bestD = slot, d end
    end
    if not best then return hostSlot() end
    return M.leaderOf(best)
end
-- Does this game decide about the place l?
function M.ownsAt(l) return mySlot() ~= nil and M.authorityAt(l) == mySlot() end

-- The session is over: every guest follows the host again.
function M.reset()
    S.map, S.last, S.sent, S.line, S.applied, S.mates = {}, -100, -100, nil, nil, {}
    auth.at, auth.pos = -100, {}
end

return M
