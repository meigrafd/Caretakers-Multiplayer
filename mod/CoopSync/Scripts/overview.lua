-- The player overview of the pause menu's Players page: per player its slot,
-- name (host / you marked), round trip (latency.lua), the state of its link
-- (ok / backed up / link lost) and how long it has been in the session.
--
-- Star topology: every guest's link is its link to the host, so the host is
-- the one game that knows every link. It sends its view along with the round
-- trip table ("pings|<seq>|<rtt>|<states>|<ages>", latency.lua) and the guests
-- show that, merged with what they see of their own link. Before, a guest saw
-- a number for each player but not that one of them was backed up, and the
-- time in session only the host could know (a guest that joined later saw
-- everyone as arrived with itself).
--
-- Only the pause menu shows it: the mod has no proven way to draw a HUD text
-- or to read a key from Lua (coopnet's mouse line is the only input), so no
-- toggle overlay.
local M = {}
local T = require("text")
local MAX_PLAYERS = require("maxplayers")
local latency = require("latency")
local drift = require("drift")

-- Rows are built at most this often: the menu asks every tick, a row only
-- changes with a new table (2 s), an event, or the minute of the time.
M.REFRESH = 1
-- coopnet says when a link broke or backed up, never that it is well again
-- (session.py tells linklost once per episode, and only again after the held
-- queue fully drained). It tells "congested" when the oldest held line is 5 s
-- old (HOLD_LOST_AFTER) and lets the guest go at 30 s (HOLD_DROP_AFTER), so a
-- mark lasts 30 s: longer than the 25 s a backed-up link can still stand
-- before the drop, so it does not read "ok" in between. The host clears it
-- sooner on a quick round trip (localMark), the guest only by time.
M.MARK_SECONDS = 30
-- Guest: the host not heard for this long is shown as a lost link. hostlost's
-- dialog waits 10 s; the overview may say it sooner, the host sends every 0.5 s.
M.SILENT_SECONDS = 5

local RANK = { ok = 0, slow = 1, lost = 2 }
-- On the wire: one letter per state that is not ok.
local CODE = { slow = "s", lost = "l" }
local FROM_CODE = { s = "slow", l = "lost" }

local net, lobby, silence
-- coopnet's linklost per slot it named: { state, at }. On the host the slot is
-- a guest's; on a guest it is the host's (1), which is this game's own link.
local marks = {}
-- slot -> { epoch, at }: when this game first saw the player in that slot (a
-- new epoch is a new player in a slot that became free).
local seen = {}
-- Guest: the host's view from its last table, and when it came.
local heardStates, heardAges, heardAt = {}, {}, -100
local rows, builtAt = {}, -100

function M.init(netModule, lobbyModule, silenceFn)
    net, lobby, silence = netModule, lobbyModule, silenceFn
end

local function now() return os.clock() end

local function heardFresh() return now() - heardAt <= latency.STALE end

-- lobby: coopnet's linklost (why: "congested" or "session").
function M.linkLost(slot, why)
    slot = tonumber(slot)
    if not slot or slot < 1 or slot > MAX_PLAYERS then return end
    -- Guest, its broken session to the host: no mark. lobby hands it to
    -- hostlost.linkLost, which counts it as full silence and is undone by the
    -- host's next line (a Steam session may come back by itself); the silence
    -- path in M.state shows exactly that. A mark would say "link lost" for
    -- MARK_SECONDS while the host's row already read ok again.
    if why ~= "congested" and net and slot == net.HOST and not net.isHost() then return end
    marks[slot] = { state = why == "congested" and "slow" or "lost", at = now() }
end

-- The player in slot as lobby knows it (epoch from the host's roster).
function M.saw(slot, epoch)
    slot = tonumber(slot)
    if not slot then return end
    epoch = tonumber(epoch) or 0
    local s = seen[slot]
    if not s or s.epoch ~= epoch then seen[slot] = { epoch = epoch, at = now() } end
end

-- The roster as it is now: new players get their first-seen time, gone ones
-- lose it (a later player in the slot starts at zero).
local function scan()
    if not lobby then return end
    for slot = 1, MAX_PLAYERS do
        local p = lobby.players[slot]
        if p then M.saw(slot, p.epoch) else seen[slot] = nil end
    end
end

-- The mark of the link in slot, while it counts. The host also takes a quick
-- round trip answered after the mark as the link being back. Only a quick
-- one: pings are reliable and wait in the same held queue in order, so while
-- a backlog moves but never empties they still come back, seconds late (and
-- only answers over latency.OUTLIER_MS are dropped). One under WARN_MS went
-- through a queue that has drained.
local function localMark(slot)
    local m = marks[slot]
    if not m then return nil end
    if now() - m.at > M.MARK_SECONDS then marks[slot] = nil return nil end
    if net.isHost() then
        local at, ms = latency.answeredAt(slot)
        if at and at > m.at + 1 and ms and ms < latency.WARN_MS then marks[slot] = nil return nil end
    end
    return m.state
end

-- "ok", "slow" (backed up) or "lost" for the player in slot.
function M.state(slot)
    slot = tonumber(slot)
    local s = "ok"
    local function worse(w) if w and RANK[w] > RANK[s] then s = w end end
    if not slot then return s end
    if net.isHost() then
        if slot ~= net.HOST then worse(localMark(slot)) end
        return s
    end
    -- A guest's own link is the one to the host: coopnet names the host's slot.
    if slot == net.me then worse(localMark(net.HOST)) end
    if heardFresh() then worse(heardStates[slot]) end
    if (slot == net.HOST or slot == net.me) and silence then
        local ok, quiet = pcall(silence)
        if ok and type(quiet) == "number" and quiet >= M.SILENT_SECONDS then worse("lost") end
    end
    return s
end

-- Seconds the player in slot has been in the session, nil when not known.
function M.age(slot)
    slot = tonumber(slot)
    if not slot then return nil end
    if not net.isHost() and heardFresh() and heardAges[slot] then
        return heardAges[slot] + (now() - heardAt)
    end
    local s = seen[slot]
    -- The own record on a guest comes with the roster, not through onPlayer.
    local p = not s and lobby and lobby.players[slot]
    if p then
        M.saw(slot, p.epoch)
        s = seen[slot]
    end
    return s and (now() - s.at) or nil
end

-- Host: its view for the pings line, (states, ages): "3=s,5=l" and
-- "1=600,2=340", "-" for an empty field (a field must not be empty).
function M.wire()
    scan()
    local st, ag = {}, {}
    for slot = 1, MAX_PLAYERS do
        if lobby.players[slot] then
            local code = CODE[M.state(slot)]
            if code then st[#st + 1] = slot .. "=" .. code end
            local a = M.age(slot)
            if a then ag[#ag + 1] = slot .. "=" .. math.floor(a) end
        end
    end
    return #st > 0 and table.concat(st, ",") or "-", #ag > 0 and table.concat(ag, ",") or "-"
end

-- Guest: the host's pings line; its view replaces the last one whole, as the
-- round trip table does.
function M.apply(msg)
    if msg.from ~= net.HOST or net.isHost() then return end
    local st, ag = {}, {}
    for slot, code in (msg[4] or ""):gmatch("(%d+)=(%a)") do
        slot = tonumber(slot)
        if slot >= 1 and slot <= MAX_PLAYERS and FROM_CODE[code] then st[slot] = FROM_CODE[code] end
    end
    for slot, a in (msg[5] or ""):gmatch("(%d+)=(%d+)") do
        slot, a = tonumber(slot), tonumber(a)
        if slot >= 1 and slot <= MAX_PLAYERS and a <= 1e7 then ag[slot] = a end
    end
    heardStates, heardAges, heardAt = st, ag, now()
    builtAt = -100
end

local function duration(sec)
    local m = math.floor(sec / 60)
    if m < 60 then return T("in_session_m", m) end
    return T("in_session_h", m // 60, m % 60)
end

local function build(slot)
    local name = lobby.nameOf(slot)
    if not name or name == "" then name = T("player_n", slot) end
    local row
    if slot == net.me then
        row = latency.label(T("player_you", name), slot)
    elseif slot == net.HOST then
        -- The host has no round trip of its own.
        row = T("player_host", name)
    else
        row = latency.label(name, slot)
    end
    local parts = { T("player_slot", slot, row), T("link_" .. M.state(slot)) }
    local a = M.age(slot)
    if a then parts[#parts + 1] = duration(a) end
    -- This game's world no longer agrees with the host's (drift.lua): only a
    -- guest compares, so only its own row can say it. Shown whatever
    -- drift.hints says: the list is opened on purpose, the hint is not.
    if slot == net.me and #drift.status().drifting > 0 then parts[#parts + 1] = T("drift_mark") end
    return table.concat(parts, "  ")
end

-- The row of the player in slot, rebuilt at most every REFRESH s (the menu
-- writes a label only when its text changed).
function M.row(slot)
    slot = tonumber(slot)
    if not slot then return "" end
    if now() - builtAt >= M.REFRESH or now() < builtAt then
        builtAt = now()
        rows = {}
        scan()
        for s = 1, MAX_PLAYERS do
            if lobby.players[s] then rows[s] = build(s) end
        end
    end
    rows[slot] = rows[slot] or build(slot)
    return rows[slot]
end

-- A player left: its marks and times go with it.
function M.forget(slot)
    slot = tonumber(slot)
    if not slot then return end
    marks[slot], seen[slot], rows[slot] = nil, nil, nil
    heardStates[slot], heardAges[slot] = nil, nil
end

-- The session is over. A world change within a session keeps everything: the
-- players and their time in the session carry over, and the marks run out.
function M.reset()
    marks, seen, heardStates, heardAges, heardAt = {}, {}, {}, {}, -100
    rows, builtAt = {}, -100
end

return M
