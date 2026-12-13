-- Lua's garbage collector, run by the mod in small portions.
--
-- The mod makes 1.5-3.5 MB of short-lived garbage a second, most of it wrapped
-- game objects with a finalizer. Incremental collection stalled whichever module
-- was running 30-50 ms in most 5 s windows; generational was better (bench
-- 2026-11-24). Left alone it collects only once the heap has grown by 20 %: with
-- the 10-20 MB of a long session that is 2-4 MB in one go, about twice a second,
-- in the middle of whatever was running. A portion costs by what has come since
-- the last one, so it is run here after PORTION_KB already, after a tick or a
-- frame. What lives through two portions is kept until the next full collection,
-- and a full one costs by the size of the heap: it comes once the heap has grown
-- by GROWN % since the last (Lua's own rule is 100). Measured offline on a heap
-- of this shape (2026-12-11): a portion 0.7 ms instead of 1.6-2.2, the longest
-- stop 9 ms instead of 14, less time in all, 12 MB at the most instead of 20.
-- The collector's own 20 % stays on behind it, for a burst within one tick.
--
-- Timed here, so the log says what the collector itself took; until 2026-12-11
-- only long ticks in which the heap had shrunk were counted.
local log = require("log")
local M = { PORTION_KB = 1024, GROWN = 50 }

local last                      -- KB after the last look
local floor                     -- KB after the last portion
local low, high, runs, full, sum, max

local function clear()
    low, high, runs, full, sum, max = math.huge, 0, 0, 0, 0, 0
end
clear()

function M.start()
    collectgarbage("generational", 20, M.GROWN)
    floor = collectgarbage("count")
    last = floor
end

-- After every tick and every frame.
function M.step()
    local kb = collectgarbage("count")
    if kb > high then high = kb end
    if not floor or kb < floor then floor = kb end    -- the collector's own rule ran
    if kb - floor >= M.PORTION_KB then
        local c0 = os.clock()
        -- A step this large always means "one collection now": a young one, or a
        -- full one when the heap has grown by GROWN %.
        collectgarbage("step", 100000)
        local ms = (os.clock() - c0) * 1000
        local after = collectgarbage("count")
        runs, sum = runs + 1, sum + ms
        if ms > max then max = ms end
        -- More gone than came since the last portion by far: a full one.
        if kb - after > 2 * (kb - floor) then full = full + 1 end
        kb, floor = after, after
    end
    if kb < low then low = kb end
    last = kb
end

-- A full collection where the game stalls anyway (P4): a world left (the
-- loading screen) and the session over (back on the title screen). Never in
-- the join snapshot's handling, which already stalls the frame (P6).
function M.clean(why)
    local c0 = os.clock()
    local before = collectgarbage("count")
    collectgarbage("collect")
    floor = collectgarbage("count")
    last = floor
    log.debug("memory: cleaned up at %s, %.1f -> %.1f MB in %.0f ms", why, before / 1024, floor / 1024, (os.clock() - c0) * 1000)
end

-- With main.lua's 5 s diagnosis. merged: the stream lines coalesced away after
-- a hitch (P10); a pos gap in peers.lua's log right after such a burst is no loss.
function M.log(merged)
    if log.debugOn then
        log.debug("memory: %.1f MB now, lowest %.1f, highest %.1f, %d collections (%d full), %.1f ms on average, longest %.1f ms, %d rows merged",
            (last or 0) / 1024, (low < math.huge and low or 0) / 1024, high / 1024, runs, full, runs > 0 and sum / runs or 0, max, merged)
    end
    clear()
end

return M
