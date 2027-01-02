-- The lines that wait before they are handled (moved here from main.lua so
-- they can be tested outside the game, audit #58; no game calls):
--   early: a guest keeps the other players' lines until its own world has
--     settled (the same 30 s the modules wait). Handled while the world was
--     still loading, the host's first burst (boat, weather, swarms) crashed the
--     guest inside UE4SS a few seconds later, every time the guest joined a
--     world the host had just made (LAN, 2026-11-17). Positions are dropped,
--     the rest is replayed (release).
--   backlog: lines the tick handles: those the frame hook leaves for it
--     (split), and those over the tick's time budget (putBack).
-- main.lua decides when (handle, pumpNet, the world change, a player leaving,
-- the host's save cut); this file keeps the lines and their order.
local M = {}
local net = require("net")

local log = require("log")

M.EARLY_MAX = 20000
-- Only what is always sent again is not kept: with seven other players the
-- streams filled EARLY_MAX and pushed out the one-off events.
local EARLY_SKIP = {
    pos = true, boat = true, bctl = true, npc = true, npcs = true, dron = true,
    anim = true, amon = true, swp = true, wvol = true, wvols = true, wtime = true, sea = true, seam = true, zap = true, fx = true, wfx = true, wfxv = true,
    ping = true, pong = true, sum = true,
}
-- A crate's, vehicle's or door's last pose goes out once, at the end of the
-- movement: these are kept, but only the newest per sender and object. The
-- older line is blanked (false) and the new one goes to the end, so it stays
-- behind any letgo/rest/weld that came between the two. Which kinds carry
-- their whole state in each line is net.STREAM_KEEP's (the ones kept to one
-- line; bctl and dron are in EARLY_SKIP above): prop, veh, doorpos.
-- A crate's movement is over with these: a later carry must not take away
-- the pose its rest stands on. (net.STREAM_FENCE also has gone and
-- doorstate; kept as before here.)
local EARLY_ENDS = { rest = true, letgo = true, weld = true }

-- Messages are read every rendered frame once the world runs (boat.lua's
-- frame hook) and every tick otherwise; read only per tick they waited up to
-- 50 ms in each game. The frame hook runs inside an actor's tick, where a
-- handler's LoadAsset flushed async loading and the guest died with "Loading
-- is stuck, flush will never finish" (a drop of unloaded loot). There only
-- the timing-critical kinds are handled; the rest wait for the tick, which
-- UE4SS runs at the top of the engine tick.
-- doorstate goes with doorpos (in wire order); dron only stores numbers. Not
-- dronm: its handler loads assets.
local FRAME_KINDS = { pos = true, prop = true, boat = true, bctl = true, npc = true, doorpos = true, doorstate = true, veh = true, dron = true, ping = true, pong = true }
-- The number streams outside FRAME_KINDS (coopnet session.py STATE_KINDS and
-- the other lines sent again and again): only counted by the crash crumbs,
-- like FRAME_KINDS (anim too: a state kind no game sends any more; wvol only
-- stores numbers, weather.lua places the volumes in its tick). Not all of
-- EARLY_SKIP: fx, wfx and amon are sent again but are one-off work here (an
-- effect spawned or attached, a montage played on a puppet), among the
-- likeliest hard crashes, so they get a crumb line. zap is counted except its
-- header line ("H"), which sets mesh and material; a new ray component on
-- the lines between is crumbed in zap.lua.
-- pings: the host's round trip table every 2 s, only stored (latency.lua).
-- sum: the host's ledger digests every 10 s, only compared (drift.lua).
local COUNTED = { swp = true, cflow = true, charge = true, npcs = true, wvols = true, wtime = true, wvol = true, sea = true, seam = true, bctl = true, dron = true, anim = true, pings = true, sum = true }
M.EARLY_SKIP, M.EARLY_ENDS, M.FRAME_KINDS, M.COUNTED = EARLY_SKIP, EARLY_ENDS, FRAME_KINDS, COUNTED

-- Blanked in place (false), never removed: earlyLast holds indices into it.
local early = {}
local earlyLast = {}
local earlyFullLogged = false
local backlog = {}
-- A save cut (lobby.lua savecut) went to the backlog in the frame hook: from
-- it on every line waits there for the tick, in wire order. Handled in the
-- frame hook, a pose that came after the cut went into early before the cut
-- emptied it, and was lost.
local cutQueued = false

function M.init(logFn) log = log.of(logFn) end

-- A guest whose world has not settled: the line waits (or is dropped, see above).
function M.keepEarly(msg)
    local kind = msg[1]
    if EARLY_SKIP[kind] then return end
    if #early >= M.EARLY_MAX then
        if not earlyFullLogged then
            earlyFullLogged = true
            log.warn("guest: buffer during loading is full (%d), later messages are dropped", M.EARLY_MAX)
        end
        return
    end
    local key = msg[3] and (tostring(msg.from) .. "|" .. kind .. "|" .. msg[3])
    if key and net.STREAM_KEEP[kind] == 1 then
        local old = earlyLast[key]
        if old then early[old] = false end
        earlyLast[key] = #early + 1
    elseif EARLY_ENDS[kind] and msg[3] then
        earlyLast[tostring(msg.from) .. "|prop|" .. msg[3]] = nil
    end
    early[#early + 1] = msg
end

-- Only counted by the crash crumbs, not one line each.
function M.counted(msg)
    local kind = msg[1]
    if FRAME_KINDS[kind] or COUNTED[kind] then return true end
    return kind == "zap" and msg[3] ~= "H"
end

-- The frame hook's lines: the timing-critical ones to handle now; the rest,
-- and everything from a save cut on, wait for the tick.
function M.split(msgs)
    local fast = {}
    for _, msg in ipairs(msgs) do
        if msg[1] == "savecut" then cutQueued = true end
        if FRAME_KINDS[msg[1]] and not cutQueued then fast[#fast + 1] = msg else backlog[#backlog + 1] = msg end
    end
    return fast
end

-- The tick's lines: what waited first, then msgs (read now).
function M.take(msgs)
    if #backlog == 0 then return msgs end
    for _, msg in ipairs(msgs) do backlog[#backlog + 1] = msg end
    local all = backlog
    backlog = {}
    return all
end

-- Over the tick's budget: msgs[i] on wait, ahead of what waits already. Put
-- back in one pass: inserted one by one at the front, a backlog of thousands
-- (loose items of a new area) cost 300 ms a tick and never drained, only for
-- the guest (2026-11-21).
function M.putBack(msgs, i)
    local rest = {}
    for j = i, #msgs do rest[#rest + 1] = msgs[j] end
    for _, m in ipairs(backlog) do rest[#rest + 1] = m end
    backlog = rest
end

-- A line was handled (the save cut ends the frame hook's hold).
function M.handled(kind)
    if kind == "savecut" then cutQueued = false end
end

function M.backlogEmpty() return #backlog == 0 end

-- The world has settled: what was kept goes to the backlog, in order. Returns
-- how many entries early had (blanked ones too, as main.lua logged it).
function M.release()
    local n = #early
    if n == 0 then return 0 end
    for _, msg in ipairs(early) do
        if msg then backlog[#backlog + 1] = msg end
    end
    early, earlyLast = {}, {}
    return n
end

-- Left a world: nothing of the old world carries over into the next one.
function M.worldLeft()
    early, earlyLast, earlyFullLogged, cutQueued = {}, {}, false, false
end

-- What a player who has gone still has waiting here (a guest loading the
-- world, or the tick's backlog) is dropped before the modules forget it:
-- replayed afterwards it built that player's state up again, for an empty
-- slot or for the next one in it. The host's word that a crate is on that
-- player's back goes too.
-- Not the states of the shared store (net.lua): they are a world object's,
-- not the player's, and this game's store took the line's word when it came.
-- Dropped here, the switch a player flipped just before leaving stayed as it
-- was in the world of a guest still loading, for good: the stores agreed, so
-- the comparison (drift.lua) saw nothing to mend (audit 2026-12-15).
local function fromLeaver(m, id)
    if not m then return false end
    if m.from == id then return not net.isState(m[1]) end
    return m[1] == "onback" and m.from == net.HOST and tonumber(m[4]) == id
end
function M.dropFrom(id)
    for i, m in ipairs(early) do
        if fromLeaver(m, id) then early[i] = false end
    end
    local keep = {}
    for _, m in ipairs(backlog) do
        if not fromLeaver(m, id) then keep[#keep + 1] = m end
    end
    backlog = keep
end

-- The host's save for this guest is being made: what was kept is in it.
-- Emptied whole, the poses too. Returns how many lines were dropped.
function M.saveCut()
    local n = 0
    for _, m in ipairs(early) do if m then n = n + 1 end end
    early, earlyLast, earlyFullLogged = {}, {}, false
    return n
end

return M
