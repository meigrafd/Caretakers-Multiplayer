-- Frame slots (needle idea 14): at most one heavy scan per tick. The heavy
-- scans (a FindObjects walk over a whole class: boxes' inventories, the
-- machines, power's module census slices and its cable shape round, npc's
-- characters) each have their own interval or budget, but nothing kept two of
-- them out of the same tick, and two together are what made the 15-50 ms
-- ticks (power's cable poll walk too). A scan that is due asks take(name) first; refused, it keeps its old
-- result for one more tick and asks again next tick. The intervals stay the
-- modules' own: this only shifts a due scan by a tick or two.
--
-- Never starved: a scan refused for MAX_WAIT ticks gets its slot even when
-- another one holds it (two heavy in one tick then, counted as forced), and a
-- free slot goes to the scan that has waited longest, not to whichever module
-- runs first in the tick (power always runs before the world modules). A
-- scan that asks only every few ticks (main.lua's world-module rotation)
-- keeps its wait between asks and so runs on its first ask past MAX_WAIT.
--
-- Pure Lua, no game call; one table lookup or two per ask. main.lua calls
-- tick() at the top of every tick and logs diag() with the 5 s diagnosis.
-- Tested offline (luatests/test_slots.py).
local M = {}

M.MAX_WAIT = 3
-- A waiter keeps its seniority this many ticks between two asks. The world
-- modules (npc, boxes, machines) run in main.lua's budgeted rotation and may
-- ask only every few ticks: forgotten after MAX_WAIT, such a module started
-- waiting from zero on each ask and could be refused again and again.
M.FORGET = 20

local tickNo = 0
local holder = nil          -- the name that has this tick's slot
local waitSince = {}        -- name -> tick of its first refusal (still waiting)
local lastAsk = {}          -- name -> tick it last asked
local stats = { taken = 0, deferred = 0, forced = 0, waitMax = 0 }

-- A new tick: the slot is free again.
function M.tick()
    tickNo = tickNo + 1
    holder = nil
end

-- Another scan that waits longer than this one (since: this one's first
-- refusal, or nil) and asked in this tick or the last one, so it will most
-- likely ask again now. Two roles kept apart: only such a recent asker keeps
-- a free slot from the others (one asked from a hook, or whose rotation turn
-- has not come, would otherwise leave the slot empty for ticks), while its
-- seniority (waitSince) lasts FORGET ticks between asks. One that stopped
-- asking altogether (module reset, scan no longer due) is forgotten then.
local function olderWaiter(name, since)
    for other, s in pairs(waitSince) do
        if other ~= name then
            local gap = tickNo - (lastAsk[other] or -math.huge)
            if gap > M.FORGET then
                waitSince[other] = nil
            elseif gap <= 1 and (since == nil or s < since) then
                return true
            end
        end
    end
    return false
end

local function grant(name, forced)
    local since = waitSince[name]
    if since and tickNo - since > stats.waitMax then stats.waitMax = tickNo - since end
    waitSince[name] = nil
    -- A forced one runs beside the holder; the slot stays the holder's.
    if forced then stats.forced = stats.forced + 1 else holder = name end
    stats.taken = stats.taken + 1
    return true
end

-- May the scan `name` run in this tick? must: run it anyway (a module with no
-- result at all yet, whose callers cannot do with an empty list); counted as
-- forced when the slot was taken. The same name asking again in the tick it
-- holds the slot gets it again (power's census slice and a test's loop).
function M.take(name, must)
    local prev = lastAsk[name]
    lastAsk[name] = tickNo
    if holder == name then return true end
    local since = waitSince[name]
    -- Its own old wait, from before a long pause in asking: a new one starts
    -- (not overdue at once, which would run it beside the holder).
    if since and tickNo - (prev or -math.huge) > M.FORGET then
        since = nil
        waitSince[name] = nil
    end
    -- Waited MAX_WAIT ticks: runs on its next ask whatever else waits or holds.
    local overdue = must or (since ~= nil and tickNo - since >= M.MAX_WAIT)
    if holder == nil then
        if overdue or not olderWaiter(name, since) then return grant(name, false) end
    elseif overdue then
        return grant(name, true)
    end
    waitSince[name] = since or tickNo
    stats.deferred = stats.deferred + 1
    return false
end

-- For the 5 s diagnosis: nil when no scan asked, and the counters start over.
--   tagna        scans that ran
--   uppskjutna   refusals (a scan that waits two ticks counts twice)
--   tvingade     scans that ran beside another one (MAX_WAIT or must)
--   längst       the longest wait in ticks before a scan ran
function M.diag()
    local s = stats
    stats = { taken = 0, deferred = 0, forced = 0, waitMax = 0 }
    if s.taken == 0 and s.deferred == 0 then return nil end
    return string.format("tunga skanningar %d tagna, %d uppskjutna, %d tvingade, längst %d tick",
        s.taken, s.deferred, s.forced, s.waitMax)
end

-- World change and session end: nothing waits into the next world.
function M.reset()
    holder, waitSince, lastAsk = nil, {}, {}
end

-- For the tests.
function M.holder() return holder end
function M.waiting(name) return waitSince[name] end

return M
