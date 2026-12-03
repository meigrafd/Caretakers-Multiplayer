-- Adaptive interpolation delay for the npc and veh receivers. They show an
-- object a fixed delay behind the sender's clock, between the two samples
-- around that moment. The delay was made for lines 20-25 a second; with the
-- distance tiers (tiers.lua) a far object comes 2-12 a second, the show
-- moment ran past the newest sample and the copy stood, then jumped. So the
-- delay follows the gaps seen: delay = clamp(gap * GAP_FACTOR, base, MAX).
--
-- Which gaps count: only one between two moving samples (a run of motion).
-- The npc lines go through a change gate (gate.lua): a slow NPC sends a
-- moving line every 0.1-0.4 s with still trail lines between, and those gaps
-- are the gate's, not a thinned rate; counted they put a crab next to the
-- player half a second behind. A keepalive, the rest lines, a pause longer
-- than COUNT_MAX are planned silences, not the stream's rate either. Of the
-- last RING counted gaps the shortest is taken: a lost unreliable line makes
-- one gap double, and the stream's real step is the short one.
--
-- A new motion (a moving sample after a still one or a pause) starts the
-- gaps over: what was counted belonged to an earlier motion, maybe in another
-- tier or with this player elsewhere. When the copy is standing anyway (the
-- show moment is past the end of the last motion for the old and the new
-- delay) the delay is set at once to the base: nobody sees it change. A far
-- thinned motion then widens again from its first counted gaps (eased up:
-- the copy plays slower for a moment, it does not jump).
--
-- Near this player (tiers.lua's first tier) the sender sends every step, as
-- it counts this player too: the delay is then the base whatever the gaps
-- say, so two players near each other see what they saw before.
--
-- Otherwise the delay is eased toward its target (as peers.lua's puppet lag):
-- set at once mid-motion, a shrinking delay jumped the copy forward. Up
-- EASE_UP, down EASE_DOWN seconds of delay per second of real time (the copy
-- plays that much slower or faster while it catches up).
-- Pure Lua: tested offline (luatests/test_interp.py).
local M = {}

M.GAP_FACTOR = 1.6
M.MAX = 0.9
M.COUNT_MAX = 0.75
M.RING = 4
M.EASE_UP, M.EASE_DOWN = 0.3, 0.15

function M.new(base)
    return { base = base, gaps = {}, gi = 0, gap = nil, lastSt = nil, lastMoved = false, motionSt = nil,
        delay = base, at = nil, near = false }
end

-- The sender's clock started over (its world reloaded): the gaps mean nothing.
function M.reset(s)
    s.gaps, s.gi, s.gap, s.lastSt, s.lastMoved, s.motionSt = {}, 0, nil, nil, false, nil
    s.delay, s.at = s.base, nil
end

local function count(s, g)
    s.gi = s.gi % M.RING + 1
    s.gaps[s.gi] = g
    local best
    for i = 1, #s.gaps do
        if not best or s.gaps[i] < best then best = s.gaps[i] end
    end
    s.gap = best
end

-- What the delay should be now (no easing).
function M.target(s)
    if s.near then return s.base end
    local want = (s.gap or 0) * M.GAP_FACTOR
    if want < s.base then return s.base end
    if want > M.MAX then return M.MAX end
    return want
end

-- A sample accepted into the buffer: st its sender stamp, moved whether it
-- differs from the sample before it, near whether it is within the first tier
-- of this player (nil: unknown, not near).
function M.note(s, st, moved, near)
    s.near = near and true or false
    local last, wasMoving = s.lastSt, s.lastMoved
    s.lastSt, s.lastMoved = st, moved
    if not last then
        s.motionSt = st
        return
    end
    if not moved then return end
    local g = st - last
    if g <= 0 then return end
    local restFrom = s.motionSt or last
    s.motionSt = st
    if wasMoving and g <= M.COUNT_MAX then
        count(s, g)
        return
    end
    -- A new motion: the copy stands at the pose of restFrom. Its own gap is
    -- not counted: after a gate's pre-roll it is the sender's step, but after
    -- trail lines or a keepalive it is the gate's silence, and the receiver
    -- cannot tell the two apart.
    s.gaps, s.gi, s.gap = {}, 0, nil
    local want = M.target(s)
    if st - math.max(s.delay, want) >= restFrom then s.delay = want end
end

-- The delay to show with at real time t, eased from the last call. near as
-- for note (this player may have walked up to a copy between its lines).
function M.delay(s, t, near)
    if near ~= nil then s.near = near and true or false end
    local want = M.target(s)
    local dt = s.at and math.max(0, t - s.at) or 0
    s.at = t
    local d = s.delay
    if want > d then
        d = d + math.min(want - d, M.EASE_UP * dt)
    elseif want < d then
        d = d - math.min(d - want, M.EASE_DOWN * dt)
    end
    s.delay = d
    return d
end

return M
