-- What every received stream has in common (docs/realtime-protocol.md): which
-- line is the newest, and how far behind the sender's clock it is shown. Boat,
-- players, carried things, creatures and vehicles each had a clock, a delay and
-- an ordering rule of their own, and drifted apart on screen.
-- Plain Lua without game calls (luatests/test_rt.py).
local M = {}

-- Ordering --------------------------------------------------------------------
-- net.lua numbers each sender's lines (seq) and counts its starts (run). Newer
-- is told by those alone: told by the stamp and a second of silence, a boat
-- whose sender's stamps stepped back stood still until that second was over.
function M.newer(last, msg)
    if not last or not last.seq or not msg.seq then return true end
    if msg.run ~= last.run then return (msg.run or 0) > (last.run or 0) end
    return msg.seq > last.seq
end

-- Takes a sample into a buffer in stamp order. The line is newer than all that
-- is kept, so what is stamped later than it was stamped wrong and goes.
function M.keep(buf, e, most)
    while #buf > 0 and buf[#buf].st >= e.st do buf[#buf] = nil end
    buf[#buf + 1] = e
    if #buf > most then table.remove(buf, 1) end
end

-- One clock per sender ----------------------------------------------------------
-- Own time minus the sender's stamp is the clock difference plus the delay of
-- that line. The smallest one lately is the clock; what the others are above it
-- is jitter, and the playback stays far enough behind to cover it.
M.BASE, M.MAX = 0.16, 0.5       -- s behind the quickest line: at least, at most
M.MARGIN = 0.06                 -- s on top of the jitter seen
M.JITTER_HALF = 1.15            -- s until a jitter peak counts half
M.WINDOW = 5                    -- s the smallest difference is looked for in (one to two of these)
M.UP, M.DOWN = 0.10, 0.05       -- s of lag per s: slowed down or caught up, never jumped
M.JUMP = 1                      -- s: further off than this it is set at once
M.BACK = 5                      -- s: a stamp this far back is the sender's game started anew
M.STALL = 0.1                   -- s without an own frame: late lines are this game's doing

local clocks = {}

-- A stamped line from the player in slot was read at the own time t (msg.at:
-- when it came, not when a module got to it).
function M.heard(slot, st, t)
    local off = t - st
    local c = clocks[slot]
    -- A line kept while the world loaded and handed over now: the clock has
    -- heard later ones, and this one waited in a stall.
    if c and t < c.t then return end
    -- A line far quicker than any before is another clock. One far later is
    -- not: the link or a game stood still, and the next ones are quick again.
    if not c or st < c.st - M.BACK or off < c.off - M.JUMP then
        clocks[slot] = { off = off, win = off, prev = off, winAt = t, jitter = 0, before = 0, least = off, st = st, t = t }
        return
    end
    c.st = math.max(c.st, st)
    if t - c.t > M.WINDOW then
        -- Nothing for that long (a game that went and came back): looked at anew.
        c.prev, c.win, c.winAt, c.jitter = off, off, t, 0
    elseif t - c.winAt > M.WINDOW then
        c.prev, c.win, c.winAt = c.win, off, t
    end
    c.win = math.min(c.win, off)
    c.off = math.min(c.win, c.prev)
    -- Of the lines read together only the quickest says how late the link is:
    -- gate.lua sends a far creature's last still pose, up to 0.4 s old, along
    -- with its first moving one.
    if t > c.t then
        c.jitter = c.jitter * 0.5 ^ ((t - c.t) / M.JITTER_HALF)
        c.before, c.least, c.t = c.jitter, off, t
    else
        c.least = math.min(c.least, off)
    end
    if c.frameAt and t - c.frameAt > M.STALL then return end
    c.jitter = math.max(c.before, c.least - c.off)
end

-- How far behind the own frame time t the sender's things are shown now; nil
-- before its first line. Asked by every module each frame, moved once.
function M.lag(slot, t)
    local c = clocks[slot]
    if not c then return nil end
    local want = c.off + math.min(M.MAX, math.max(M.BASE, c.jitter + M.MARGIN))
    local dt = math.max(0, t - (c.frameAt or t))
    if not c.lag or math.abs(want - c.lag) > M.JUMP then
        c.lag = want
    elseif want > c.lag then
        c.lag = c.lag + math.min(want - c.lag, M.UP * dt)
    else
        c.lag = c.lag - math.min(c.lag - want, M.DOWN * dt)
    end
    c.frameAt = math.max(t, c.frameAt or t)
    return c.lag
end

-- The part of the lag that is delay, and the jitter in it (log, animation).
function M.delay(slot)
    local c = clocks[slot]
    return c and c.lag and c.lag - c.off or M.BASE
end
function M.jitter(slot)
    local c = clocks[slot]
    return c and c.jitter or 0
end

function M.forget(slot) clocks[slot] = nil end
function M.reset() clocks = {} end

-- Between two packets ---------------------------------------------------------------
-- A curve through the two around t that also follows the one before and the one
-- after. For what swings with the waves: straight pieces bent at every packet.
-- a, b, c, d: values; ta..td: their times, a and d may be missing.
function M.curve(ta, a, tb, b, tc, c, td, d, t)
    local h = tc - tb
    if h <= 0 then return c end
    local s = (c - b) / h
    local m1, m2 = s, s
    if a and tb > ta then
        local g = tb - ta
        m1 = ((b - a) / g * h + s * g) / (g + h)
    end
    if d and td > tc then
        local g = td - tc
        m2 = (s * g + (d - c) / g * h) / (h + g)
    end
    local u = (t - tb) / h
    local u2, u3 = u * u, u * u * u
    return (2 * u3 - 3 * u2 + 1) * b + (u3 - 2 * u2 + u) * h * m1 + (3 * u2 - 2 * u3) * c + (u3 - u2) * h * m2
end

return M
