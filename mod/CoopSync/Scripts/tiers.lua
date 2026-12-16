-- Distance tiers for the state streams (npc lines, veh lines). Every line goes
-- to every other player, also for an NPC or a vehicle 300 m from all of them,
-- where nobody can tell 25 lines a second from 3. An object whose nearest
-- other player is far is stepped on every `every`-th run of the stream lane
-- only. Which runs is spread by a hash of the key, so eight far NPCs do not
-- all go out on the same run (the lane's cost and the host's relay burst stay
-- flat).
--
-- What is never thinned is the caller's to say (an NPC that hunts, a driven
-- vehicle, an end line); this only maps a distance to a rate. The receivers
-- widen their interpolation delay by the gaps they see (interp.lua), so a
-- thinned stream still plays smoothly, and the gates' keepalive / the reliable
-- end lines are kept: a thinned object still converges, only later.
-- Pure Lua: tested offline (luatests/test_tiers.py).
local M = {}

-- Nearest other player under d cm: a line every `every` lane runs (the lane
-- runs every 0.04-0.05 s). Up to 40 m full rate: a shark circling a swimmer,
-- a forklift someone walks beside. A thinned NPC's gate steps every every
-- runs (0.1-0.53 s), past gate.PREROLL_GAP: npc.lua widens its pre-roll
-- window by the tier, or a far NPC that starts to move would get no pre-roll.
M.TIERS = {
    { d = 4000, every = 1 },
    { d = 10000, every = 2 },
    { d = 25000, every = 4 },
    { d = math.huge, every = 8 },
}

-- The rate for a squared distance (minDist2's unit: no square root per object).
function M.every(d2)
    if not d2 or d2 ~= d2 then return 1 end         -- nil or NaN: unknown, full rate
    for _, t in ipairs(M.TIERS) do
        if d2 < t.d * t.d then return t.every end
    end
    return M.TIERS[#M.TIERS].every
end

-- Within the first tier (full rate) of a squared distance: the receivers keep
-- their base delay there (interp.lua). nil or NaN: unknown, not near.
function M.near(d2)
    return d2 ~= nil and d2 == d2 and d2 < M.TIERS[1].d * M.TIERS[1].d
end

-- For a sender paced by time instead of lane runs (the own body, a carried
-- crate, a boat): the factor on its interval, never above `cap`. The cap is
-- the sender's to give: what its receivers can take without a stream looking
-- dead to them (each caller says which of their limits it comes from).
function M.step(d2, cap)
    local e = M.every(d2)
    if cap and e > cap then return cap end
    return e
end

-- A small stable hash of a key (the same in every game and every session),
-- kept per key: the senders ask for it every lane run.
local hashes, nHashes = {}, 0
function M.hash(key)
    local h = hashes[key]
    if h then return h end
    h = 0
    local s = tostring(key)
    for i = 1, #s do h = (h * 31 + s:byte(i)) % 2147483647 end
    -- Keys are save ids, a few hundred per world at most; a bound all the same.
    if nHashes >= 4096 then hashes, nHashes = {}, 0 end
    hashes[key], nHashes = h, nHashes + 1
    return h
end

-- Does this lane run carry the object? run: the sender's lane run counter.
function M.due(run, key, every)
    if not every or every <= 1 then return true end
    return (run + M.hash(key)) % every == 0
end

return M
