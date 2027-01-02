-- A guest whose world has gone out of date with the host's fetches it again
-- (user 2026-12-08). The world a guest plays is the host's save from when it
-- joined. A boat the host had left far out at sea in that save, and then
-- brought home, was in the guest's world still out at sea: the game loads a
-- boat only near where it lies, so it was not loaded at the guest, the boat
-- lines moved nothing, and the guest saw the host stand in the air in the
-- hangar while the boat lay 2 km off.
--
-- boat.lua notes the boat lines for a boat that is not here; when such a
-- boat stays within NEAR of this guest for WAIT s it should be loaded here,
-- and the world is behind. The guest then goes through the title screen and
-- joins again, as after a lost host (hostlost.lua): the host saves before it
-- sends the world, so the boat comes where it is now, and spot.lua puts the
-- guest back where it stood. That is for a boat this world never had loaded;
-- one it had is fetched from where it was then (bring). At most once every EVERY s, so a boat that
-- still does not come cannot send the guest round and round.
local M = { NEAR = 30000, WAIT = 20, EVERY = 600, FORGET = 300, lastAt = nil }

local log = require("log")
local localPC, lobby
local missing = {}         -- boat key -> { since, at }
local far = {}             -- boat key -> its last told place, kept while it lies still

function M.init(logFn, localPCFn, lobbyModule)
    log, localPC, lobby = log.of(logFn), localPCFn, lobbyModule
end

-- boat.lua: a line from another game for a boat that is not here, at x y z.
function M.boatMissing(key, x, y, z)
    if not (x and y and z) then return end
    local t = os.clock()
    far[key] = { X = x, Y = y, Z = z }
    local m = missing[key]
    if m then
        m.at, m.seen = { X = x, Y = y, Z = z }, t
    else
        missing[key] = { since = t, seen = t, at = { X = x, Y = y, Z = z } }
    end
end

-- boat.lua: the boat is here (again).
function M.boatHere(key) missing[key], far[key] = nil, nil end

local function near(at)
    local p = localPC().Pawn
    if not (p and p:IsValid()) then return false end
    local l = p:K2_GetActorLocation()
    local dx, dy = l.X - at.X, l.Y - at.Y
    return dx * dx + dy * dy <= M.NEAR * M.NEAR
end

local function fetch(t)
    M.lastAt = t
    missing, far = {}, {}
    lobby.rejoinFromTitle()
    pcall(function() require("inv").flush("resync") end)
    pcall(function() require("props").pause() require("drops").pause() end)
    -- The Multiplayer window goes first: its widgets must not outlive the
    -- world they belong to (a load from the window crashed, 2026-12-09).
    pcall(function() require("mpwindow").beforeTravel() end)
    pcall(function() require("UEHelpers").GetGameInstance():GotoInitialState() end)
end

-- The game loads a boat only near where it last was in this world. Told to be
-- elsewhere since, it never came: the host, revived beside a friend 1 km
-- further on, swam where the friend stood on deck, for good (rig 2027-01-02).
-- So the player goes to that place for a moment (half a second there), the
-- boat comes, follows its owner's place at once (boat.lua), and the player
-- goes onto its deck, or back to where it stood. HOP s at most: then a guest
-- fetches the world, and the host is back where it was.
-- ABOARD: the barge reaches 35 m from its origin, a boat under way moves on.
M.HOP, M.ABOARD = 15, 6000
local hop                  -- { key, at, from, rot, deck, untilT }
local function put(l, rot)
    local p = localPC().Pawn
    if p and p:IsValid() then p:K2_TeleportTo(l, rot or p:K2_GetActorRotation()) end
end
local function within(a, b, r) return (a.X - b.X) ^ 2 + (a.Y - b.Y) ^ 2 <= r * r end

local function bring(key, at, t)
    local p = localPC().Pawn
    local k, seen = require("boat").lastSeen(key)
    -- In a vehicle the pawn is the vehicle: it stays where it is.
    if not (k == key and seen and p and p:IsValid() and p:IsA(StaticFindObject("/Script/Engine.Character"))) then return false end
    local l, r = p:K2_GetActorLocation(), p:K2_GetActorRotation()
    hop = { key = key, at = at, from = { X = l.X, Y = l.Y, Z = l.Z }, rot = Rot(0, r.Yaw, 0), deck = within(l, at, M.ABOARD), untilT = t + M.HOP }
    log("boat %s is not here, fetching it from %.0f %.0f, where it last was in this world", key, seen.X, seen.Y)
    put({ X = seen.X, Y = seen.Y, Z = seen.Z + 400 })
    return true
end

local function hopTick(t)
    local h, boat = hop, require("boat")
    if boat.find(h.key) and boat.followed(h.key) then
        hop, M.lastAt = nil, nil
        log("boat %s is here and follows, %s", h.key, h.deck and "onto its deck" or "back again")
        if h.deck then require("spot").board(h.key) else put(h.from, h.rot) end
    elseif t > h.untilT then
        hop = nil
        log.warn("boat %s did not come within %d s", h.key, M.HOP)
        put(h.from, h.rot)
        if lobby.role() == "guest" then
            if h.deck then require("spot").startOn(h.key, h.at) end
            fetch(t)
        end
    else
        boat.rescan()
    end
end

-- Where a boat that is not loaded here lies, this one or any: by its owner's
-- last line, else where this world last had it.
function M.farBoat(key)
    if not far[key or ""] then key = next(far) or key end
    if far[key or ""] then return far[key] end
    local _, at = require("boat").lastSeen(key)
    return at
end

-- death.lua has revived the player at a place. On a boat that is not loaded
-- here there is no deck yet.
function M.revivedAt(at)
    local t, boat = os.clock(), require("boat")
    for key, l in pairs(far) do
        if within(l, at, M.ABOARD) then
            if not bring(key, l, t) and lobby.role() == "guest" then
                log("revived on boat %s, which never was in this world: fetching the world", key)
                require("spot").startOn(key, l)
                fetch(t)
            end
            return
        end
    end
    local key, l = boat.lastSeen(package.loaded.spot and package.loaded.spot.lastBoat)
    if l and not boat.find(key) and within(l, at, M.ABOARD) then
        boat.rescan()
        require("spot").board(key)
    else
        require("spot").aboard(at)
    end
end

-- t: the time on the same clock as boatMissing (os.clock, also across worlds).
function M.tick(t)
    t = t or os.clock()
    local role = lobby and lobby.role()
    if role ~= "guest" and role ~= "host" then return end
    if hop then return hopTick(t) end
    for key, m in pairs(missing) do
        -- A boat at rest is not sent: its last place stands for a while.
        if t - m.seen > M.FORGET then
            missing[key] = nil
        elseif not near(m.at) then
            m.since = t
        elseif t - m.since >= M.WAIT and (not M.lastAt or t - M.lastAt >= M.EVERY) then
            M.lastAt = t
            if bring(key, m.at, t) then return end
            if role == "guest" then
                log.warn("world behind: boat %s is not here although it lies close by, fetching the world again", key)
                fetch(t)
                return
            end
        end
    end
end

function M.reset() missing, far, hop = {}, {}, nil end

return M
