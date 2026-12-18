-- What a boat tows: the things that hang on it by mooring lines, straight or
-- through other things on lines (a jet ski on the barge, a dead shark on the
-- jet ski). Their physics must run in the game that moves the boat
-- (vehicles.lua takeTowed, npc.lua towedOwners): in any other game the thing
-- is a copy placed where its owner's game has it, with its physics off, and
-- the boat pulls on something that cannot move. It stood with full throttle
-- or swung round the thing (user 2026-12-17, towing a dead shark and a jet
-- ski; read live at the host: no part of the jet ski simulating, its owner
-- the guest who rode it last).
--
-- The lines are power.lua's list of mooring lines plugged at both ends
-- (boat.mooringLines: "sockA|sockB|length;..."), socket keys the same in
-- every game, so every game works out the same towing boat for each thing.
-- A node is a socket's owner key ("i-<id>" of a vehicle or a creature, or a
-- boat's key when boat.boatOfSocket says the socket is on a boat). The walk
-- does not go on through another boat: that one tows its own.
local M = {}

M.EVERY = 1   -- s a worked-out list is kept for the same lines

local cache = { lines = nil, at = -100, by = {} }

-- Pure: lines text, boatOf(socket) -> boat key or nil.
-- -> { [owner key] = boat key } for every thing a boat tows.
function M.graph(lines, boatOf)
    local adj = {}
    local function node(sock)
        local b = boatOf and boatOf(sock)
        if b then return "boat:" .. b end
        return sock:match("^([^#]+)#") or sock
    end
    for line in (lines or ""):gmatch("[^;]+") do
        local a, b = line:match("^(.-)|(.-)|")
        if a and b and a ~= "-" and b ~= "-" then
            local na, nb = node(a), node(b)
            adj[na] = adj[na] or {}
            adj[nb] = adj[nb] or {}
            table.insert(adj[na], nb)
            table.insert(adj[nb], na)
        end
    end
    local by = {}
    -- Boats in a fixed order, so that a thing on two boats' lines has the
    -- same towing boat in every game.
    local boats = {}
    for n in pairs(adj) do
        if n:find("^boat:") then boats[#boats + 1] = n end
    end
    table.sort(boats)
    for _, n in ipairs(boats) do
        local bkey = n:sub(6)
        local seen, q = { [n] = true }, { n }
        while #q > 0 do
            local x = table.remove(q, 1)
            for _, y in ipairs(adj[x]) do
                if not seen[y] and not y:find("^boat:") then
                    seen[y] = true
                    if not by[y] then by[y] = bkey end
                    q[#q + 1] = y
                end
            end
        end
    end
    return by
end

-- The towed things now, worked out at most every EVERY s while the lines
-- stay the same. boat: boat.lua (mooringLines, boatOfSocket).
function M.of(boat, t)
    local lines = boat and boat.mooringLines or ""
    if lines == cache.lines and t - cache.at < M.EVERY and t >= cache.at then return cache.by end
    cache.lines, cache.at = lines, t
    local ok, by = pcall(M.graph, lines, boat and boat.boatOfSocket)
    cache.by = ok and by or {}
    return cache.by
end

function M.reset()
    cache = { lines = nil, at = -100, by = {} }
end

return M
