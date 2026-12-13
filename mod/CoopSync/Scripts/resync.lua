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
-- guest back where it stood. At most once every EVERY s, so a boat that
-- still does not come cannot send the guest round and round.
local M = { NEAR = 30000, WAIT = 20, EVERY = 600, FORGET = 300, lastAt = nil }

local log = require("log")
local localPC, lobby
local missing = {}         -- boat key -> { since, at }

function M.init(logFn, localPCFn, lobbyModule)
    log, localPC, lobby = log.of(logFn), localPCFn, lobbyModule
end

-- boat.lua: a line from another game for a boat that is not here, at x y z.
function M.boatMissing(key, x, y, z)
    if not (x and y and z) then return end
    local t = os.clock()
    local m = missing[key]
    if m then
        m.at, m.seen = { X = x, Y = y, Z = z }, t
    else
        missing[key] = { since = t, seen = t, at = { X = x, Y = y, Z = z } }
    end
end

-- boat.lua: the boat is here (again).
function M.boatHere(key) missing[key] = nil end

local function near(at)
    local p = localPC().Pawn
    if not (p and p:IsValid()) then return false end
    local l = p:K2_GetActorLocation()
    local dx, dy = l.X - at.X, l.Y - at.Y
    return dx * dx + dy * dy <= M.NEAR * M.NEAR
end

-- t: the time on the same clock as boatMissing (os.clock, also across worlds).
function M.tick(t)
    t = t or os.clock()
    if not (lobby and lobby.role() == "guest") then return end
    for key, m in pairs(missing) do
        -- A boat at rest is not sent: its last place stands for a while.
        if t - m.seen > M.FORGET then
            missing[key] = nil
        elseif not near(m.at) then
            m.since = t
        elseif t - m.since >= M.WAIT and (not M.lastAt or t - M.lastAt >= M.EVERY) then
            M.lastAt = t
            missing = {}
            log.warn("world behind: boat %s is not here although it lies close by, fetching the world again", key)
            lobby.rejoinFromTitle()
            pcall(function() require("inv").flush("resync") end)
            pcall(function() require("props").pause() require("drops").pause() end)
            -- The Multiplayer window goes first: its widgets must not outlive the
            -- world they belong to (a load from the window crashed, 2026-12-09).
            pcall(function() require("mpwindow").beforeTravel() end)
            pcall(function() require("UEHelpers").GetGameInstance():GotoInitialState() end)
            return
        end
    end
end

function M.reset() missing = {} end

return M
