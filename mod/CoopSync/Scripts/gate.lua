-- Change gate for state streams (pos, npc, boat): a line goes out only when
-- what it says changed, plus a keepalive. Sent unconditionally they were most
-- of the traffic while nothing moved: pos 30 a second from every player, a
-- boat line 20 a second for a moored boat, one npc line per NPC per tick, and
-- through the host every line went to every other player (P12, P14, P16).
--
-- Two things keep the receivers' playback as it was:
--   hold/trail: after the last change the line goes out every time for a
--     while (seconds or ticks), so the receiver gets the still pose after the
--     motion and its interpolation stops there instead of overshooting.
--   pre-roll: the first changed line after skipped ones is preceded by the
--     skipped line just before it, with its own stamp. Without it the receiver
--     interpolated from the last keepalive (up to a keepalive back) to the
--     first moving pose, and the motion started early and slow.
-- The caller decides what "changed" means (thresholds per stream) and sends;
-- the gate only keeps the timing and the last two lines' fields.
-- A gate that was not stepped for a while (npc.lua and boat.lua step it only
-- while this game owns the thing) has an old line in prev: it is no pre-roll
-- (PREROLL_GAP), and the owners drop the gate when the thing changes hands.
-- Pure Lua: tested offline (luatests/test_gate.py).
local M = {}

local BIG = 1e9
-- Frame times are not exact: 3 frames at 30 a second are 0.0999 s.
local EPS = 0.002
-- The previous step longer ago than this: its line is no longer the one just
-- before the motion (a pose, stamp and boat round from before a hand-over
-- pulled the receivers' copy back toward it). Steps are 1/30-1/20 s apart.
M.PREROLL_GAP = 0.2

function M.new()
    return {
        sentAt = -BIG, changedAt = -BIG, quiet = BIG, skipped = false, stepAt = -BIG,
        -- The fields of this step's line and of the one before (reused tables:
        -- these run every frame, garbage per line was the cost of P4).
        cur = { n = 0 }, prev = { n = 0 },
    }
end

-- This step's fields; the previous step's stay in g.prev for a pre-roll.
function M.put(g, ...)
    local prev = g.cur
    local cur = g.prev
    g.prev, g.cur = prev, cur
    local n = select("#", ...)
    for i = 1, n do cur[i] = (select(i, ...)) end
    for i = n + 1, cur.n do cur[i] = nil end
    cur.n = n
end

-- changed: this step differs from what was last sent. hold: seconds the line
-- keeps going out after a change; trail: the same in steps; keepalive: longest
-- time without a line (0: every step). Returns send, preroll.
-- A forced line (a take-over) gets no pre-roll: what came before it was
-- another owner's moment. maxGap: the pre-roll window when the caller steps
-- less often than every frame (npc.lua's distance tiers); PREROLL_GAP if nil.
function M.step(g, changed, now, hold, trail, keepalive, force, maxGap)
    if changed then
        g.changedAt, g.quiet = now, 0
    else
        g.quiet = g.quiet + 1
    end
    local recent = now - g.stepAt <= (maxGap or M.PREROLL_GAP) + EPS
    g.stepAt = now
    local send = changed or force or now - g.changedAt <= (hold or 0) or g.quiet <= (trail or 0)
        or now - g.sentAt >= (keepalive or 0) - EPS
    local preroll = send and changed and not force and recent and g.skipped and g.prev.n > 0
    if send then
        g.sentAt, g.skipped = now, false
    else
        g.skipped = true
    end
    return send, preroll
end

-- Sends what step decided: the pre-roll line first, then this step's line.
function M.emit(g, sendFn, kind, send, preroll)
    if preroll then sendFn(kind, table.unpack(g.prev, 1, g.prev.n)) end
    if send then sendFn(kind, table.unpack(g.cur, 1, g.cur.n)) end
end

-- Own position (main.lua). The pose the receiver uses: the deck pose while
-- on a deck, else the world pose; moved past 1 cm or 1 degree, or another
-- deck or gait, counts as a change. Idle physics wobbles by tenths of a cm.
M.POS_MOVE, M.POS_TURN = 1.0, 1.0
-- After the last change every line goes out this long: the stop pose then
-- reaches the receiver at full rate (a naive skip overshot 26 cm at a sprint stop).
M.POS_HOLD = 0.15
-- Still: one line every POS_KEEPALIVE; on a moving deck (the world pose moves
-- with the boat) every POS_DECK_KEEPALIVE, for a receiver that has not found
-- that boat and places by the world pose; every frame for POS_NEW_DECK s after
-- stepping onto or off a deck.
M.POS_KEEPALIVE, M.POS_DECK_KEEPALIVE, M.POS_NEW_DECK = 0.25, 0.1, 2.0

-- The gait speeds (whole units) wobble while still or on a deck: a change of
-- the rounded string every few frames put a still player back at 30 lines a
-- second. A change counts past GAIT_STEP, as anim.lua's own sender had it
-- (SPEED_STEP 5); the flags (g4) count at any change.
M.GAIT_STEP = 5

local function wrapYaw(a) return (a + 180) % 360 - 180 end

local function gaitMoved(a, b)
    if a == b then return false end
    local x, y = tonumber(a), tonumber(b)
    if not (x and y) then return true end
    return math.abs(x - y) > M.GAIT_STEP
end

-- The aim (fields 18-19) sends a line when it turned by AIM_STEP degrees.
M.AIM_STEP = 2
local function aimMoved(a, b)
    if a == b then return false end
    local x, y = tonumber(a), tonumber(b)
    if not (x and y) then return true end
    return math.abs(wrapYaw(x - y)) >= M.AIM_STEP
end

-- p: the gate state (M.newPos). e: this frame's pose { x, y, z, yaw, key,
-- wx, wy, wz, g1..g5 } (key "" off a deck, g* the gait strings or nil).
function M.newPos()
    local g = M.new()
    g.last, g.keyAt = nil, -BIG
    return g
end

function M.pos(g, e, now)
    local s = g.last
    local changed, keyChanged = true, true
    local deckMoving = false
    if s then
        keyChanged = s.key ~= e.key
        changed = keyChanged or math.abs(e.x - s.x) >= M.POS_MOVE or math.abs(e.y - s.y) >= M.POS_MOVE
            or math.abs(e.z - s.z) >= M.POS_MOVE or math.abs(wrapYaw(e.yaw - s.yaw)) >= M.POS_TURN
            or e.g4 ~= s.g4 or gaitMoved(e.g1, s.g1) or gaitMoved(e.g2, s.g2) or gaitMoved(e.g3, s.g3)
            or gaitMoved(e.g5, s.g5) or aimMoved(e.g6, s.g6) or aimMoved(e.g7, s.g7)
        deckMoving = e.key ~= "" and (math.abs(e.wx - s.wx) >= M.POS_MOVE or math.abs(e.wy - s.wy) >= M.POS_MOVE
            or math.abs(e.wz - s.wz) >= M.POS_MOVE)
    end
    if s and keyChanged then g.keyAt = now end
    local keepalive = M.POS_KEEPALIVE
    if now - g.keyAt < M.POS_NEW_DECK then
        keepalive = 0
    elseif deckMoving then
        keepalive = M.POS_DECK_KEEPALIVE
    end
    local send, preroll = M.step(g, changed, now, M.POS_HOLD, 0, keepalive)
    if send then
        s = s or {}
        s.x, s.y, s.z, s.yaw, s.key, s.wx, s.wy, s.wz = e.x, e.y, e.z, e.yaw, e.key, e.wx, e.wy, e.wz
        s.g1, s.g2, s.g3, s.g4, s.g5, s.g6, s.g7 = e.g1, e.g2, e.g3, e.g4, e.g5, e.g6, e.g7
        g.last = s
    end
    return send, preroll
end

return M
