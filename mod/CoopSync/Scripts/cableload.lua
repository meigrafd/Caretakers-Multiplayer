-- When may a world just loaded be saved? The game plugs the cables of a save
-- in again about 14 s after the load, all within a second. A save before that
-- (a guest who joined at once: the world is saved to be sent) broke it: 183
-- cables plugged in, then 132 of them out again at one end, and the next load
-- lost them (two copies on one PC, 2026-12-19; without the early save all 183
-- stayed). So the saves this mod asks for wait until the game is done.
local log = require("log")
local native = require("native")

local M = {}

local CFG = {
    EVERY = 1,      -- s between two counts (only until the game is done)
    CALM = 2,       -- s without another cable plugged in: done (measured: all within 1 s)
    -- s after the world settled. Cables whose sockets are gone never go in, and
    -- in a world that has only those nothing ever starts: not waited for longer
    -- than this. The game began 7 s after the world had settled.
    LONGEST = 40,
}
M.CFG = CFG

local done, since, lookAt, owedLast, beganAt, failed

function M.reset() done, since, lookAt, owedLast, beganAt, failed = false, nil, nil, nil, nil, false end
M.reset()

-- Has the cable an end that the save has in a socket and that is out? Those
-- the game plugs in by itself after a load, and only those: an end saved loose
-- has the socket number 0 and stays loose until a player takes it.
function M.owes(c)
    return ((c.SocketIDA or 0) ~= 0 and c.bDisconnectedA == true) or ((c.SocketIDB or 0) ~= 0 and c.bDisconnectedB == true)
end

local function owed()
    local n = 0
    for _, c in ipairs(native.all("ModulesConnectCable", 0x30)) do
        if c:IsValid() and M.owes(c) then n = n + 1 end
    end
    return n
end

local function finish(why, n, t)
    done = true
    log("cables of the save: %s after %.0f s, %d still out; the world may be saved", why, t - since, n)
end

-- Every tick in a settled world.
function M.tick(t)
    if done then return end
    since = since or t
    if lookAt and t - lookAt < CFG.EVERY then return end
    lookAt = t
    local ok, n = pcall(owed)
    if not ok then
        if not failed then failed = true log.error("cables of the save: the count failed: %s", tostring(n)) end
        n = owedLast or 0
    end
    if n == 0 and not failed then return finish("all plugged in", 0, t) end
    if owedLast and n < owedLast then beganAt = t end
    owedLast = n
    if beganAt and t - beganAt >= CFG.CALM then return finish("plugged in", n, t) end
    if t - since >= CFG.LONGEST then return finish("no longer waited for", n, t) end
end

function M.ready() return done end

return M
